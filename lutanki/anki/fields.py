"""
Monta a nota do Anki a partir de um termo do Lute.
"""

import hashlib
import html
import json
import os
import re
from dataclasses import dataclass, field

from sqlalchemy import text

from lute.term.model import ReferencesRepository
from lutanki import chinese
from lutanki.anki.notetype import FIELDS
from lutanki.audio.service import term_audio_file
from lutanki.audio.store import AudioError, audio_path
from lutanki.settings import IGNORED, WELLKNOWN

ZWS = "\u200b"

# Etiquetas gerenciadas pelo Lutanki (substituídas a cada envio). As demais
# etiquetas que a nota tiver no Anki são preservadas.
MANAGED_TAG_PREFIXES = ("lutanki", "nivel::")


@dataclass
class NotePayload:
    "Conteúdo de uma nota pronta para o AnkiConnect."

    key: str
    deck: str
    fields: dict
    tags: list
    media: list = field(default_factory=list)  # [(nome no Anki, caminho local)]

    def digest(self):
        "Hash do conteúdo (campos, etiquetas, mídia e baralho)."
        data = json.dumps(
            [self.deck, self.fields, sorted(self.tags), self.media],
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha1(data.encode("utf-8")).hexdigest()


def plain_term_text(term):
    "Texto do termo sem os espaços invisíveis que o Lute põe entre tokens."
    return (term.text or "").replace(ZWS, "")


def _escape_multiline(s):
    return html.escape(s or "").replace("\r\n", "\n").replace("\n", "<br>")


def highlight(sentence, term_text, word_boundaries=True):
    """
    Escapa a frase (texto puro) e destaca a 1ª ocorrência do termo.
    """
    escaped = html.escape(sentence or "")
    needle = html.escape(term_text or "")
    if not needle:
        return escaped
    pattern = re.escape(needle)
    if word_boundaries:
        pattern = rf"(?<!\w){pattern}(?!\w)"
    return re.sub(
        pattern,
        lambda m: f'<b class="alvo">{m.group(0)}</b>',
        escaped,
        count=1,
        flags=re.IGNORECASE,
    )


def _uses_spaces(language):
    "Línguas com palavras separadas por espaço (destaque por palavra inteira)."
    # O coreano (plugin da fase 5) também separa palavras com espaço.
    return (language.parser_type or "") in ("spacedel", "turkish", "lute_korean")


def _book_source(session, book_id, page):
    if book_id is None:
        return ""
    row = session.execute(
        text("SELECT BkTitle FROM books WHERE BkID = :id"), {"id": book_id}
    ).fetchone()
    if row is None:
        return ""
    title = html.escape(row[0] or "")
    return f"{title}, p. {page}" if page else title


def get_context(session, term):
    """
    (frase em HTML, fonte) do termo.

    Usa a frase capturada na leitura; se não houver, a 1ª referência do
    termo nos livros (como a exportação do Lute faz).
    """
    row = session.execute(
        text(
            "SELECT TcSentence, TcBkID, TcPage FROM lutanki_term_context "
            "WHERE TcWoID = :id"
        ),
        {"id": term.id},
    ).fetchone()
    if row is not None:
        sentence = highlight(row[0], plain_term_text(term), _uses_spaces(term.language))
        return sentence, _book_source(session, row[1], row[2])

    repo = ReferencesRepository(session, limit=1, include_unread=True)
    refs = repo.find_references_by_id(term.id).get("term") or []
    if not refs:
        return "", ""
    ref = refs[0]
    title = html.escape(ref.title or "")
    source = f"{title}, p. {ref.page_number}" if ref.page_number else title
    return ref.sentence or "", source


def _status_tag(status):
    if status == WELLKNOWN:
        return "nivel::conhecida"
    if status == IGNORED:
        return "nivel::ignorada"
    return f"nivel::{status}"


def _tag_slug(s):
    return re.sub(r"\s+", "_", (s or "").strip())


def build_tags(term):
    "Etiquetas do Lutanki para o termo."
    tags = {"lutanki", f"lutanki::{_tag_slug(term.language.name)}"}
    tags.add(_status_tag(term.status))
    for t in [term] + list(term.parents):
        for tt in t.term_tags:
            if tt.text:
                tags.add(_tag_slug(tt.text))
    return sorted(tags)


def merge_tags(ours, existing):
    "Nossas etiquetas + as que o usuário pôs no Anki (não gerenciadas)."
    kept = {t for t in existing if not t.startswith(MANAGED_TAG_PREFIXES)}
    return sorted(set(ours) | kept)


def _image_media(term, datapath):
    "[(nome no Anki, caminho)] da imagem atual do termo, se o arquivo existir."
    source = term.get_current_image()
    if not source:
        return None
    filename = os.path.basename(source)
    path = os.path.join(datapath, "userimages", str(term.language.id), filename)
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        digest = hashlib.sha1(f.read()).hexdigest()[:20]
    ext = os.path.splitext(filename)[1].lower() or ".jpg"
    return (f"lutanki_{digest}{ext}", path)


def _audio_media(session, term, datapath):
    "[(nome no Anki, caminho)] do áudio do termo, se houver e o arquivo existir."
    filename = term_audio_file(session, term.id)
    if not filename:
        return None
    try:
        path = audio_path(datapath, term.language.id, filename)
    except AudioError:
        return None
    if not os.path.isfile(path):
        return None
    # O nome já vem do conteúdo (sha1).
    return (f"lutanki_{filename}", path)


def _parents_text(term):
    parts = []
    for p in term.parents:
        name = html.escape(plain_term_text(p))
        if p.translation:
            parts.append(f"{name}: {_escape_multiline(p.translation)}")
        else:
            parts.append(name)
    return "<br>".join(parts)


def _term_html(term):
    "Texto do termo; no chinês, cada caractere colorido pelo tom."
    plain = plain_term_text(term)
    if chinese.is_chinese(term.language):
        return chinese.color_hanzi(plain)
    return html.escape(plain)


def _reading_html(term):
    "Leitura (romanização); no chinês, cada sílaba do pinyin colorida pelo tom."
    reading = term.romanization or ""
    if chinese.is_chinese(term.language):
        return chinese.color_reading(reading)
    return html.escape(reading)


def build_note(session, term, lang_settings, datapath):
    "Monta a NotePayload de um termo."
    sentence, source = get_context(session, term)
    media = []
    image_html = ""
    image = _image_media(term, datapath)
    if image is not None:
        media.append(image)
        image_html = f'<img src="{image[0]}">'
    audio_field = ""
    audio = _audio_media(session, term, datapath)
    if audio is not None:
        media.append(audio)
        audio_field = f"[sound:{audio[0]}]"

    values = {
        "Key": f"lt{term.id}",
        "Termo": _term_html(term),
        "Leitura": _reading_html(term),
        "Traducao": _escape_multiline(term.translation),
        "Pai": _parents_text(term),
        "Frase": sentence,
        "Imagem": image_html,
        "Audio": audio_field,
        "AudioFrase": "",
        "Fonte": source,
        "Lingua": html.escape(term.language.name or ""),
        "Inverso": "1" if lang_settings.reverse else "",
    }
    fields = {name: values.get(name, "") for name in FIELDS}
    return NotePayload(
        key=values["Key"],
        deck=lang_settings.deck_name,
        fields=fields,
        tags=build_tags(term),
        media=media,
    )
