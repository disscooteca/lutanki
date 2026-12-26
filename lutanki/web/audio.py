"""
Rotas de áudio e imagem do formulário do termo.

O formulário (template lutanki/term_extras.html, incluído no formulário do
Lute) mostra o áudio atual e os botões. O app desktop usa as rotas
attach_url para "Usar este áudio" / "Usar esta imagem" da barra lateral.
"""

import base64
import binascii
import hashlib
import os
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from flask import (
    abort,
    current_app,
    jsonify,
    redirect,
    request,
    send_from_directory,
)

from sqlalchemy import text

from lute.db import db
from lute.models.language import Language
from lutanki import chinese, settings as lsettings
from lutanki.audio import service, store, tts
from lutanki.languages import default_audio_sites
from lutanki.web.routes import bp

ZWS = "\u200b"
IMAGE_MAX_BYTES = 10 * 1024 * 1024


def _int_or_none(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _params():
    "Parâmetros do pedido (JSON, formulário ou query string)."
    data = request.get_json(silent=True)
    if data is None:
        data = request.form.to_dict() or request.args.to_dict()
    return data


def _target(data):
    return service.Target(
        db.session,
        term_id=_int_or_none(data.get("term_id")),
        language_id=_int_or_none(data.get("lang_id")),
        term_text=(data.get("text") or "").replace(ZWS, "").strip(),
    )


def _audio_json(target):
    audio = service.get_audio(db.session, target)
    if audio is None:
        return None
    audio["url"] = f"/lutanki/audio/file/{audio['language_id']}/{audio['file']}"
    return audio


def _error(message, status=400):
    return jsonify({"ok": False, "message": message}), status


def _store_and_link(target, data, content_type, url, source):
    datapath = current_app.config["DATAPATH"]
    filename = store.save_audio(datapath, target.language_id, data, content_type, url)
    service.set_audio(db.session, target, filename, source)
    db.session.commit()
    return jsonify({"ok": True, "audio": _audio_json(target)})


@bp.route("/audio/term", methods=["GET"])
def audio_term():
    "Áudio atual de um termo (ou de uma palavra ainda não salva)."
    target = _target(request.args)
    if not target.valid:
        return _error("Termo não informado.")
    return jsonify({"ok": True, "audio": _audio_json(target)})


@bp.route("/audio/attach_url", methods=["POST"])
def audio_attach_url():
    "Baixa um áudio (URL vista na barra lateral) e liga ao termo."
    data = _params()
    target = _target(data)
    if not target.valid:
        return _error("Abra uma palavra antes de escolher o áudio.")
    url = (data.get("url") or "").strip()
    try:
        content, ctype = store.download(url, data.get("referer"))
        return _store_and_link(target, content, ctype, url, url)
    except store.AudioError as ex:
        return _error(str(ex))


@bp.route("/audio/upload", methods=["POST"])
def audio_upload():
    "Liga um arquivo de áudio enviado pelo formulário."
    target = _target(request.form)
    if not target.valid:
        return _error("Termo não informado.")
    f = request.files.get("file")
    if f is None:
        return _error("Nenhum arquivo enviado.")
    try:
        content = f.read(store.MAX_BYTES + 1)
        return _store_and_link(target, content, f.mimetype, f.filename, "upload")
    except store.AudioError as ex:
        return _error(str(ex))


@bp.route("/audio/tts", methods=["POST"])
def audio_tts():
    "Gera a pronúncia com voz sintética e liga ao termo."
    data = _params()
    target = _target(data)
    if not target.valid:
        return _error("Termo não informado.")
    language = db.session.get(Language, target.language_id)
    if language is None:
        return _error("Língua não encontrada.")
    words = (data.get("text") or "").replace(ZWS, "").strip()
    if not words and target.term_id is not None:
        row = db.session.execute(
            text("SELECT WoText FROM words WHERE WoID = :id"),
            {"id": target.term_id},
        ).fetchone()
        words = (row[0] if row else "").replace(ZWS, "")
    voice = lsettings.get_language_settings(db.session, language).tts_voice
    try:
        content = tts.synthesize(words, voice)
        return _store_and_link(target, content, "audio/mpeg", None, f"tts:{voice}")
    except store.AudioError as ex:
        return _error(str(ex))


@bp.route("/audio/remove", methods=["POST"])
def audio_remove():
    "Tira o áudio do termo."
    target = _target(_params())
    if not target.valid:
        return _error("Termo não informado.")
    service.remove_audio(db.session, target)
    db.session.commit()
    return jsonify({"ok": True, "audio": None})


@bp.route("/audio/file/<int:langid>/<filename>", methods=["GET"])
def audio_file(langid, filename):
    "Serve um arquivo de áudio."
    datapath = current_app.config["DATAPATH"]
    try:
        path = store.audio_path(datapath, langid, filename)
    except store.AudioError:
        abort(404)
    return send_from_directory(os.path.dirname(path), os.path.basename(path))


# Imagem -------------------------------------------------------------------

_IMAGE_TYPES = {
    "image/jpeg": ".jpeg",
    "image/jpg": ".jpeg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
    "image/avif": ".avif",
}


def _image_extension(data, content_type):
    head = data[:16]
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpeg"
    if head.startswith(b"\x89PNG"):
        return ".png"
    if head[:4] == b"GIF8":
        return ".gif"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return ".webp"
    return _IMAGE_TYPES.get((content_type or "").split(";")[0].strip().lower())


def _decode_data_url(url):
    "(bytes, content-type) de uma URL data:image/...;base64,..."
    header, _, payload = url.partition(",")
    if ";base64" not in header:
        raise ValueError("Formato de imagem embutida não suportado.")
    try:
        content = base64.b64decode(payload, validate=False)
    except (binascii.Error, ValueError) as ex:
        raise ValueError("Imagem embutida inválida.") from ex
    return content, header[5:].split(";")[0]


def _download_image(url, referer):
    "(bytes, content-type) de uma imagem http(s). ValueError com a mensagem."
    if urlsplit(url).scheme not in ("http", "https"):
        raise ValueError("Só dá para baixar imagens de endereços http(s).")
    headers = {
        "User-Agent": store.USER_AGENT,
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }
    if urlsplit(referer).scheme in ("http", "https"):
        headers["Referer"] = referer
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.read(IMAGE_MAX_BYTES + 1), resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as ex:
        raise ValueError(f"O site recusou o download (HTTP {ex.code}).") from ex
    except (urllib.error.URLError, OSError) as ex:
        raise ValueError(
            f"Não consegui baixar a imagem: {getattr(ex, 'reason', ex)}"
        ) from ex


@bp.route("/image/attach_url", methods=["POST"])
def image_attach_url():
    """
    Baixa uma imagem (clique direito → "Usar esta imagem" na barra lateral)
    para userimages/<língua>/, como a busca de imagens do Lute faz.

    Devolve o nome do arquivo: o formulário o põe no campo de imagem e ela é
    gravada quando o termo for salvo.
    """
    data = _params()
    lang_id = _int_or_none(data.get("lang_id"))
    url = (data.get("url") or "").strip()
    if lang_id is None:
        return _error("Abra uma palavra antes de escolher a imagem.")
    try:
        if url.startswith("data:image/"):
            content, ctype = _decode_data_url(url)
        else:
            content, ctype = _download_image(url, data.get("referer") or "")
    except ValueError as ex:
        return _error(str(ex))
    if len(content) > IMAGE_MAX_BYTES:
        return _error("A imagem é grande demais (máximo 10 MB).")
    ext = _image_extension(content, ctype)
    if ext is None:
        return _error("O arquivo não parece ser uma imagem.")

    folder = os.path.join(current_app.config["DATAPATH"], "userimages", str(lang_id))
    os.makedirs(folder, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    filename = f"{stamp}_{hashlib.sha1(content).hexdigest()[:8]}{ext}"
    with open(os.path.join(folder, filename), "wb") as f:
        f.write(content)
    return jsonify(
        {"ok": True, "filename": filename, "url": f"/userimages/{lang_id}/{filename}"}
    )


# Abrir na barra lateral ------------------------------------------------------


@bp.route("/open", methods=["GET"])
def open_url():
    """
    Pede para abrir uma URL externa numa aba da barra lateral.

    No app desktop a navegação para cá é interceptada (nunca chega aqui). No
    navegador comum, só redireciona para o site.
    """
    url = request.args.get("url", "")
    if urlsplit(url).scheme not in ("http", "https"):
        abort(400)
    return redirect(url, 302)


# Dados do formulário do termo -------------------------------------------------


def _audio_sites(language):
    "[{'label', 'url'}] dos sites de pronúncia da língua."
    urls = language.active_dict_uris("audio")
    raw = [d["url"] for d in urls] or default_audio_sites(language.name)
    return [{"label": site_label(u), "url": u} for u in raw]


def site_label(url):
    "Nome curto do site: en.wiktionary.org → Wiktionary, dle.rae.es → Rae."
    host = urlsplit(url.replace("[LUTE]", "x").replace("###", "x")).hostname or ""
    parts = host.split(".")
    if len(parts) < 2:
        return host or url
    name = parts[-2]
    if name in ("co", "com", "org", "net", "ac", "gov") and len(parts) >= 3:
        name = parts[-3]
    return name.capitalize()


def term_extras(term):
    """
    Dados do bloco de áudio do formulário do termo (função global dos
    templates). None se a língua do termo ainda não estiver definida.
    """
    language_id = getattr(term, "language_id", None)
    if not language_id:
        return None
    language = db.session.get(Language, language_id)
    if language is None:
        return None
    term_text = (getattr(term, "text", None) or "").replace(ZWS, "")
    target = service.Target(
        db.session,
        term_id=getattr(term, "id", None),
        language_id=language_id,
        term_text=term_text,
    )
    return {
        "term_id": target.term_id,
        "language_id": language_id,
        "text": term_text,
        "audio": _audio_json(target),
        "sites": _audio_sites(language),
        "tts_voice": lsettings.get_language_settings(db.session, language).tts_voice,
        "tts_available": tts.available(),
        # Chinês: botões "Juntar sempre" / "Separar…" (só com o parser jieba).
        "zh": (
            chinese.form_actions(getattr(term, "text", None))
            if chinese.uses_mandarin_parser(language)
            else {}
        ),
    }
