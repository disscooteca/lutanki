"""
Limpeza do texto extraído de PDFs (com camada de texto ou por OCR).

- remove cabeçalhos e rodapés repetidos e números de página soltos;
- junta palavras hifenizadas na quebra de linha (exceto em CJK);
- junta as linhas em parágrafos (inclusive de uma página para a outra);
- em chinês/japonês, junta as linhas sem espaço e tira os espaços que o
  OCR põe entre os caracteres.

O resultado separa os parágrafos com uma linha em branco.
"""

import re
from collections import Counter

# Han, kana, pontuação CJK e formas de largura total (sem o hangul: o coreano
# separa as palavras com espaços).
_CJK = "\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef"
_CJK_RE = re.compile(f"[{_CJK}]")
_CJK_SPACES_RE = re.compile(f"(?<=[{_CJK}])[ \t]+(?=[{_CJK}])")
_PAGE_NUMBER_RE = re.compile(r"^[\W_]*\d{1,4}[\W_]*$")
_TERMINAL = '.!?…:;»"”’)]。！？」』）'
_DIALOGUE = ("—", "–", "―", "•", "·")
_HYPHENS = ("-", "\u00ad", "¬")
EDGE_LINES = 2  # linhas do topo e do pé de cada página que podem ser cabeçalho
# Só uma página com corpo além do cabeçalho/rodapé pode tê-los
# (senão uma página de uma linha só seria toda "cabeçalho").
MIN_LINES_FOR_HEADER = 3


def is_cjk_text(text):
    "O texto é majoritariamente chinês/japonês (sem espaços entre palavras)?"
    letters = sum(1 for ch in text if ch.isalpha())
    if letters == 0:
        return False
    cjk = len(_CJK_RE.findall(text))
    return cjk / letters > 0.3


def _page_lines(page_text):
    "Linhas limpas da página, com no máximo uma linha vazia seguida."
    lines = []
    for raw in page_text.replace("\r", "").replace("\x0c", "\n").split("\n"):
        line = re.sub(r"[ \t\u00a0]+", " ", raw).strip()
        if line == "" and (not lines or lines[-1] == ""):
            continue
        lines.append(line)
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def _edge_indexes(lines, min_lines=0):
    "Índices das primeiras e últimas linhas não vazias."
    filled = [i for i, line in enumerate(lines) if line]
    if len(filled) < min_lines:
        return set()
    return set(filled[:EDGE_LINES] + filled[-EDGE_LINES:])


def _header_key(line):
    "Chave para comparar cabeçalhos: sem números, maiúsculas e espaços."
    return re.sub(r"\s+", " ", re.sub(r"\d+", "#", line.lower())).strip()


def _remove_headers_footers(pages):
    "Tira números de página soltos e linhas repetidas no topo/pé das páginas."
    for lines in pages:
        for i in _edge_indexes(lines):
            if _PAGE_NUMBER_RE.match(lines[i]):
                lines[i] = ""
    n = len(pages)
    if n >= 3:
        counts = Counter()
        for lines in pages:
            edges = _edge_indexes(lines, MIN_LINES_FOR_HEADER)
            counts.update({_header_key(lines[i]) for i in edges})
        limit = max(3, n * 0.5)
        repeated = {k for k, c in counts.items() if k and c >= limit}
        for lines in pages:
            for i in _edge_indexes(lines, MIN_LINES_FOR_HEADER):
                if _header_key(lines[i]) in repeated:
                    lines[i] = ""
    for idx, lines in enumerate(pages):
        pages[idx] = _page_lines("\n".join(lines))


def _typical_length(pages):
    "Comprimento típico de uma linha cheia (percentil 75)."
    lengths = sorted(len(line) for lines in pages for line in lines if len(line) > 3)
    if not lengths:
        return 0
    return lengths[int(len(lengths) * 0.75) - (1 if len(lengths) > 1 else 0)]


def _ends_sentence(text):
    return text.rstrip().endswith(tuple(_TERMINAL))


def _join(a, b, cjk):
    "Junta duas linhas (ou parágrafos) que continuam um ao outro."
    if not a:
        return b
    if not b:
        return a
    if cjk and (_CJK_RE.match(a[-1]) or _CJK_RE.match(b[0])):
        return a + b
    if (
        not cjk
        and a.endswith(_HYPHENS)
        and len(a) >= 2
        and a[-2].isalpha()
        and b[0].islower()
    ):
        return a[:-1] + b
    return a + " " + b


def _breaks_between(prev, nxt, typical):
    "Começa um parágrafo novo entre a linha prev e a nxt?"
    if nxt.startswith(_DIALOGUE):
        return True
    if typical <= 0:
        return False
    if _ends_sentence(prev) and len(prev) < 0.85 * typical:
        return True
    # Título curto (ex. "Capítulo 2") seguido de uma frase.
    short = len(prev) < 0.5 * typical
    starts_new = nxt[0].isupper() or nxt[0].isdigit()
    return short and starts_new and not prev.endswith(_HYPHENS + (",",))


def _paragraphs(lines, typical, cjk):
    "Parágrafos de uma página."
    paras = []
    current = None
    prev = None
    for line in lines:
        if line == "":
            if current:
                paras.append(current)
            current = None
            prev = None
            continue
        if current is None:
            current = line
        elif _breaks_between(prev, line, typical):
            paras.append(current)
            current = line
        else:
            current = _join(current, line, cjk)
        prev = line
    if current:
        paras.append(current)
    return paras


def clean_pages(page_texts, cjk=None):
    """
    Junta e limpa o texto das páginas de um PDF. cjk=None detecta pela
    escrita do próprio texto.
    """
    if cjk is None:
        cjk = is_cjk_text("".join(page_texts))
    pages = [_page_lines(t or "") for t in page_texts]
    _remove_headers_footers(pages)
    typical = _typical_length(pages)

    result = []
    for lines in pages:
        paras = _paragraphs(lines, typical, cjk)
        if (
            result
            and paras
            and not _ends_sentence(result[-1])
            and not paras[0].startswith(_DIALOGUE)
        ):
            # O parágrafo continua da página anterior.
            result[-1] = _join(result[-1], paras[0], cjk)
            paras = paras[1:]
        result.extend(paras)

    text = "\n\n".join(result)
    if cjk:
        text = _CJK_SPACES_RE.sub("", text)
    return text.strip()
