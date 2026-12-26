"""
Análise e extração de texto de PDFs.

O texto de cada página sai do pdfium (o leitor de PDF do Chrome), que acerta
os espaços em mais casos que o pypdf usado antes pelo Lute (ex. coreano).
Uma página com quase nenhum texto e coberta por uma imagem é uma página
escaneada: só dá para lê-la com OCR. Ela é renderizada com o pdfium e passa
pelo Tesseract (jobs.py).

O pdfium não aceita chamadas simultâneas de várias threads: todo uso passa
por PDFIUM_LOCK.
"""

import re
import threading
from dataclasses import dataclass, field

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from lutanki.ocr import cleanup

PDFIUM_LOCK = threading.Lock()
_PDFIUM_HYPHEN_RE = re.compile("\x02(\r?\n)?")

MIN_TEXT_CHARS = 20  # menos que isso numa página = página sem texto
MIN_IMAGE_COVERAGE = 0.25  # fração da página coberta por imagens
OCR_SHARE = 0.2  # fração de páginas escaneadas que pede OCR
MIN_DOC_TEXT = 200  # um PDF inteiro com menos texto que isso pede OCR
DPI = 300
MAX_SIDE_PX = 7000


def useful_chars(text):
    "Quantos caracteres de letras e números o texto tem."
    return sum(1 for ch in text or "" if ch.isalnum())


@dataclass
class PageInfo:
    "Uma página do PDF."

    index: int  # começa em 0
    text: str
    image_coverage: float = 0.0

    @property
    def needs_ocr(self):
        "A página é uma imagem sem texto?"
        return (
            useful_chars(self.text) < MIN_TEXT_CHARS
            and self.image_coverage >= MIN_IMAGE_COVERAGE
        )


@dataclass
class PdfAnalysis:
    "Resultado da análise de um PDF."

    pages: list = field(default_factory=list)

    @property
    def ocr_pages(self):
        "Índices (a partir de 0) das páginas escaneadas."
        return [p.index for p in self.pages if p.needs_ocr]

    @property
    def needs_ocr(self):
        "O PDF tem páginas escaneadas o bastante para pedir OCR?"
        scanned = len(self.ocr_pages)
        if scanned == 0:
            return False
        text_chars = sum(useful_chars(p.text) for p in self.pages if not p.needs_ocr)
        return scanned >= OCR_SHARE * len(self.pages) or text_chars < MIN_DOC_TEXT

    def text_pages(self):
        "Texto de cada página (vazio nas escaneadas)."
        return [p.text for p in self.pages]


class OcrNeeded(Exception):
    "O PDF tem páginas escaneadas: a importação precisa de OCR."

    def __init__(self, data, analysis):
        self.data = data
        self.analysis = analysis
        n = len(analysis.ocr_pages)
        self.message = (
            f"Este PDF tem {n} página(s) escaneada(s) (imagens sem texto): "
            "é preciso fazer OCR. Use Lutanki → Importar PDF escaneado (OCR)."
        )
        super().__init__(self.message)


def _page_text(page):
    textpage = page.get_textpage()
    try:
        text = textpage.get_text_bounded() or ""
    finally:
        textpage.close()
    # O pdfium marca o hífen de fim de linha com \x02 (às vezes sem a quebra):
    # volta a ser hífen + quebra, e a limpeza decide se junta a palavra.
    return _PDFIUM_HYPHEN_RE.sub("-\n", text)


def _image_coverage(page):
    "Fração da página coberta por imagens (0 a 1)."
    width, height = page.get_size()
    area = width * height
    if area <= 0:
        return 0.0
    covered = 0.0
    for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
        left, bottom, right, top = obj.get_bounds()
        w = max(0.0, min(right, width) - max(left, 0.0))
        h = max(0.0, min(top, height) - max(bottom, 0.0))
        covered += w * h
    return min(1.0, covered / area)


def analyze(data):
    "Analisa o PDF (bytes): texto e cobertura de imagem de cada página."
    pages = []
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(data)
        try:
            for i in range(len(doc)):
                page = doc[i]
                try:
                    try:
                        text = _page_text(page)
                    except pdfium.PdfiumError:
                        # Uma página estragada não impede o resto do livro.
                        text = ""
                    pages.append(PageInfo(i, text, _image_coverage(page)))
                finally:
                    page.close()
        finally:
            doc.close()
    return PdfAnalysis(pages)


def extract_text(data):
    """
    Texto limpo de um PDF com camada de texto. Lança OcrNeeded se ele tiver
    páginas escaneadas.
    """
    analysis = analyze(data)
    if analysis.needs_ocr:
        raise OcrNeeded(data, analysis)
    return cleanup.clean_pages(analysis.text_pages())


def page_count(path):
    "Número de páginas do PDF."
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(path)
        try:
            return len(doc)
        finally:
            doc.close()


def _write_pgm(bitmap, out_path):
    "Grava um bitmap em tons de cinza como PGM (o Tesseract lê direto)."
    width, height, stride = bitmap.width, bitmap.height, bitmap.stride
    buf = memoryview(bitmap.buffer).cast("B")
    with open(out_path, "wb") as f:
        f.write(f"P5\n{width} {height}\n255\n".encode("ascii"))
        if stride == width:
            f.write(buf[: width * height])
        else:
            for row in range(height):
                start = row * stride
                f.write(buf[start : start + width])


def render_page(doc, index, out_path, dpi=DPI):
    """
    Renderiza a página (de um pdfium.PdfDocument aberto) em tons de cinza.
    Devolve o dpi usado (menor que o pedido em páginas enormes).
    """
    with PDFIUM_LOCK:
        page = doc[index]
        width, height = page.get_size()
        scale = dpi / 72
        longest = max(width, height) * scale
        if longest > MAX_SIDE_PX:
            scale *= MAX_SIDE_PX / longest
        bitmap = page.render(scale=scale, grayscale=True)
        try:
            if bitmap.n_channels != 1:
                raise ValueError("bitmap não está em tons de cinza")
            _write_pgm(bitmap, out_path)
        finally:
            bitmap.close()
            page.close()
    return max(70, int(round(scale * 72)))


def open_document(path):
    "Abre o PDF com o pdfium (feche com close_document)."
    with PDFIUM_LOCK:
        return pdfium.PdfDocument(path)


def close_document(doc):
    "Fecha um documento aberto com open_document."
    with PDFIUM_LOCK:
        doc.close()
