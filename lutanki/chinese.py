"""
Chinês (fase 5): escrita simplificada/tradicional, correção da segmentação
do jieba e cores dos tons no cartão do Anki.

- Escrita: convertida com o opencc na importação do livro
  (convert_book_text, chamada por lute/book/service.py).
- Segmentação: duas listas na pasta de dados do plugin lute-mandarin:
  user_words.txt ("sempre juntar", lida pelo plugin) e parser_exceptions.txt
  ("separar", formato do plugin: 清华,大学).
- Tons: o tom de cada sílaba do pinyin (pelo acento) e de cada caractere
  (pelo pypinyin), para colorir o cartão.
"""

import html
import os
import re
import threading
import unicodedata

from lute.models.language import Language

MANDARIN_PARSER = "lute_mandarin"
CHINESE_PARSERS = (MANDARIN_PARSER, "classicalchinese")
ZWS = "\u200b"

# LsScript → configuração do opencc. Só caracteres, sem trocar vocabulário.
SCRIPTS = {
    "": None,
    "s": "t2s",
    "t": "s2t",
    "tw": "s2tw",
    "hk": "s2hk",
}
SCRIPT_LABELS = [
    ("", "manter como está"),
    ("s", "simplificado"),
    ("t", "tradicional"),
    ("tw", "tradicional (Taiwan)"),
    ("hk", "tradicional (Hong Kong)"),
]
TRADITIONAL = ("t", "tw", "hk")

_HAN = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_HAN_WORD_RE = re.compile(f"^[{_HAN}]{{2,20}}$")
_HAN_RUN_RE = re.compile(f"[{_HAN}]+|[^{_HAN}]+")
# Acento combinante (depois de NFD) → tom.
_TONE_MARKS = {"\u0304": 1, "\u0301": 2, "\u030c": 3, "\u0300": 4}
_PINYIN_LETTERS_RE = re.compile(r"[a-zA-ZüÜvV\u0300-\u036f]+[1-5]?")

USER_WORDS_FILE = "user_words.txt"
SPLIT_RULES_FILE = "parser_exceptions.txt"
_files_lock = threading.Lock()


def is_chinese(language):
    "A língua é chinesa (parser do mandarim ou do chinês clássico)?"
    if language is None:
        return False
    if (language.parser_type or "") in CHINESE_PARSERS:
        return True
    return "chinese" in (language.name or "").lower()


def uses_mandarin_parser(language):
    "A língua usa o jieba (dá para corrigir a segmentação)?"
    return language is not None and language.parser_type == MANDARIN_PARSER


# Escrita --------------------------------------------------------------

_converters = {}


def opencc_available():
    "O pacote opencc está instalado?"
    try:
        import opencc  # pylint: disable=import-outside-toplevel,unused-import
    except ImportError:
        return False
    return True


def convert_text(text, script):
    "Converte o texto para a escrita (chave de SCRIPTS). Sem opencc: igual."
    config = SCRIPTS.get(script or "")
    if not config or not text:
        return text
    converter = _converters.get(config)
    if converter is None:
        try:
            import opencc  # pylint: disable=import-outside-toplevel
        except ImportError:
            return text
        converter = opencc.OpenCC(config)
        _converters[config] = converter
    return converter.convert(text)


def convert_book_text(session, book):
    """
    Converte o texto de um livro (lute.book.model.Book) para a escrita
    configurada da língua, se ela for chinesa. Chamada pelo import_book do
    Lute antes de gravar.
    """
    # pylint: disable=import-outside-toplevel
    from lutanki import settings as lsettings

    if not book.text:
        return
    language = None
    if book.language_id:
        language = session.get(Language, book.language_id)
    elif book.language_name:
        language = (
            session.query(Language).filter(Language.name == book.language_name).first()
        )
    if not is_chinese(language):
        return
    script = lsettings.get_language_settings(session, language).script
    if script:
        book.text = convert_text(book.text, script)


# Segmentação ----------------------------------------------------------


def mandarin_data_dir():
    "Pasta de dados do plugin lute-mandarin, ou None se ele não estiver ativo."
    # pylint: disable=import-outside-toplevel
    from lute.parse.registry import get_parser, is_supported

    if not is_supported(MANDARIN_PARSER):
        return None
    return getattr(get_parser(MANDARIN_PARSER), "data_directory", None)


def valid_word(word):
    "Só caracteres chineses, de 2 a 20."
    return bool(_HAN_WORD_RE.match(word or ""))


def _read_lines(path):
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        return []
    return [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]


def _write_lines(path, header, lines):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(header)
        for line in lines:
            f.write(line + "\n")
    os.replace(tmp, path)


_USER_WORDS_HEADER = (
    "# Lutanki: palavras que o jieba nunca deve separar, uma por linha.\n"
    "# Linhas com # são ignoradas.\n"
)
_SPLIT_HEADER = (
    "# Parsing exceptions.\n"
    "# Place each rule on a separate line. e.g.:\n"
    "# 清华,大学\n"
    "# Lines preceded with # are ignored.\n"
)


class Segmentation:
    "As listas de correção da segmentação numa pasta de dados."

    def __init__(self, data_dir):
        self.data_dir = data_dir

    @property
    def user_words_path(self):
        "Arquivo 'sempre juntar'."
        return os.path.join(self.data_dir, USER_WORDS_FILE)

    @property
    def split_rules_path(self):
        "Arquivo 'separar' (do plugin)."
        return os.path.join(self.data_dir, SPLIT_RULES_FILE)

    def user_words(self):
        "Palavras de 'sempre juntar'."
        return [ln.split()[0] for ln in _read_lines(self.user_words_path)]

    def split_rules(self):
        "Regras de 'separar': listas de partes."
        rules = []
        for line in _read_lines(self.split_rules_path):
            parts = [p.strip() for p in line.split(",") if p.strip()]
            if len(parts) >= 2:
                rules.append(parts)
        return rules

    def save(self, words, rules):
        "Grava as duas listas (sem duplicatas, na ordem dada)."
        words = list(dict.fromkeys(words))
        seen = set()
        unique_rules = []
        for parts in rules:
            whole = "".join(parts)
            if whole not in seen:
                seen.add(whole)
                unique_rules.append(parts)
        with _files_lock:
            _write_lines(self.user_words_path, _USER_WORDS_HEADER, words)
            _write_lines(
                self.split_rules_path,
                _SPLIT_HEADER,
                [",".join(p) for p in unique_rules],
            )

    def join(self, word):
        "Passa a juntar sempre a palavra (e tira a regra de separar dela)."
        if not valid_word(word):
            raise ValueError("Só dá para juntar 2 a 20 caracteres chineses.")
        words = [w for w in self.user_words() if w != word] + [word]
        rules = [p for p in self.split_rules() if "".join(p) != word]
        self.save(words, rules)

    def split(self, word, parts):
        "Passa a separar a palavra nas partes (e tira de 'sempre juntar')."
        parts = [p.strip() for p in parts if p.strip()]
        if not valid_word(word) or len(parts) < 2 or "".join(parts) != word:
            raise ValueError(
                f"Separe «{word}» com vírgulas, ex. {','.join(word)} "
                "(as partes juntas precisam dar a palavra)."
            )
        words = [w for w in self.user_words() if w != word]
        rules = [p for p in self.split_rules() if "".join(p) != word] + [parts]
        self.save(words, rules)


def parse_word_lines(text):
    "Texto da caixa 'sempre juntar' → (palavras válidas, linhas inválidas)."
    words, bad = [], []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        word = line.split()[0]
        (words if valid_word(word) else bad).append(line)
    return words, bad


def parse_rule_lines(text):
    "Texto da caixa 'separar' → (regras válidas, linhas inválidas)."
    rules, bad = [], []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in re.split(r"[,，]", line) if p.strip()]
        if len(parts) >= 2 and valid_word("".join(parts)):
            rules.append(parts)
        else:
            bad.append(line)
    return rules, bad


def form_actions(term_text):
    """
    Correções de segmentação oferecidas no formulário de um termo:
    {"join": palavra} para um termo de várias palavras (com ZWS),
    {"split": palavra} para uma palavra só de 2+ caracteres.
    """
    text = term_text or ""
    plain = text.replace(ZWS, "")
    if not valid_word(plain):
        return {}
    if ZWS in text:
        return {"join": plain}
    return {"split": plain}


# Tons -----------------------------------------------------------------


def syllable_tone(syllable):
    "Tom (1-5) de uma sílaba de pinyin com acento ou número; None se não for."
    s = syllable.strip()
    if not s or not _PINYIN_LETTERS_RE.fullmatch(unicodedata.normalize("NFD", s)):
        return None
    if s[-1] in "12345":
        return int(s[-1])
    tones = [
        _TONE_MARKS[ch] for ch in unicodedata.normalize("NFD", s) if ch in _TONE_MARKS
    ]
    if len(tones) > 1:
        return None  # várias sílabas juntas: não dá para colorir uma só
    return tones[0] if tones else 5


def color_reading(reading):
    "Pinyin (ex. 'xué xí') → HTML com cada sílaba em <span class='tomN'>."
    out = []
    for piece in re.split(r"(\s+)", reading or ""):
        tone = syllable_tone(piece) if piece and not piece.isspace() else None
        if tone is None:
            out.append(html.escape(piece))
        else:
            out.append(f'<span class="tom{tone}">{html.escape(piece)}</span>')
    return "".join(out)


def hanzi_tones(text):
    "[(caractere ou trecho, tom ou None)] pelo pypinyin (contexto da palavra)."
    try:
        from pypinyin import (  # pylint: disable=import-outside-toplevel
            Style,
            pinyin,
        )
    except ImportError:
        return [(text, None)]
    result = []
    for run in _HAN_RUN_RE.findall(text or ""):
        if not re.match(f"[{_HAN}]", run):
            result.append((run, None))
            continue
        readings = pinyin(run, style=Style.TONE3, neutral_tone_with_five=True)
        if len(readings) != len(run):
            result.append((run, None))
            continue
        for ch, items in zip(run, readings):
            syl = items[0] if items else ""
            result.append((ch, int(syl[-1]) if syl[-1:].isdigit() else None))
    return result


def color_hanzi(text):
    "Caracteres → HTML com cada um em <span class='tomN'>."
    out = []
    for piece, tone in hanzi_tones(text):
        if tone is None:
            out.append(html.escape(piece))
        else:
            out.append(f'<span class="tom{tone}">{html.escape(piece)}</span>')
    return "".join(out)
