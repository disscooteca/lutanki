"""
PDFs de teste feitos à mão (sem dependências além do pypdfium2).

- text_pdf: páginas com texto de verdade (fonte Helvetica embutida no leitor);
- scanned_pdf: o mesmo PDF "escaneado": cada página vira uma imagem em tons
  de cinza, sem texto;
- blank_image_pdf: páginas cobertas por uma imagem cinza (sem texto nenhum).
"""

import zlib

import pypdfium2 as pdfium

PAGE_W, PAGE_H = 595, 842


def _build(objects):
    "Monta o PDF. objects[0] é o catálogo (objeto 1)."
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


def _stream(data, extra=b""):
    return b"<< /Length %d %s>>\nstream\n" % (len(data), extra) + data + b"\nendstream"


def _pdf_string(text):
    raw = text.encode("cp1252")
    raw = raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
    return b"(" + raw + b")"


def _pages_pdf(page_bodies):
    """
    page_bodies: lista de (conteúdo, recursos) por página. Objetos: 1
    catálogo, 2 árvore de páginas, depois página + conteúdo (+ extras).
    """
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", None]
    kids = []
    for content, resources_fn in page_bodies:
        page_num = len(objects) + 1
        kids.append(page_num)
        objects.append(None)  # a página, preenchida abaixo
        objects.append(_stream(content))
        resources = resources_fn(objects)
        objects[page_num - 1] = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] "
            b"/Contents %d 0 R /Resources %s >>"
            % (PAGE_W, PAGE_H, page_num + 1, resources)
        )
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % k for k in kids),
        len(kids),
    )
    return _build(objects)


def _font_resources(objects):
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding >>"
    )
    return b"<< /Font << /F1 %d 0 R >> >>" % len(objects)


def _text_page(lines, font_size=12):
    "Página com as linhas de texto, de cima para baixo."
    ops = [b"BT", b"/F1 %d Tf" % font_size, b"%.1f TL" % (font_size * 1.4)]
    ops.append(b"60 %d Td" % (PAGE_H - 70))
    for line in lines:
        ops.append(_pdf_string(line) + b" Tj T*")
    ops.append(b"ET")
    return (b"\n".join(ops), _font_resources)


def text_pdf(pages, font_size=12):
    "PDF com uma lista de linhas por página."
    return _pages_pdf([_text_page(lines, font_size) for lines in pages])


def _image_page(width, height, pixels):
    "Página coberta por uma imagem em tons de cinza (pixels: bytes)."

    def image_resources(objects):
        objects.append(
            _stream(
                zlib.compress(pixels),
                b"/Type /XObject /Subtype /Image /Width %d /Height %d "
                b"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode "
                % (width, height),
            )
        )
        return b"<< /XObject << /Im1 %d 0 R >> >>" % len(objects)

    content = b"q %d 0 0 %d 0 0 cm /Im1 Do Q" % (PAGE_W, PAGE_H)
    return (content, image_resources)


def scanned_pdf(source_pdf, dpi=200):
    "Cada página do PDF vira uma imagem (sem camada de texto)."
    doc = pdfium.PdfDocument(source_pdf)
    bodies = []
    try:
        for i in range(len(doc)):
            page = doc[i]
            bitmap = page.render(scale=dpi / 72, grayscale=True)
            w, h, stride = bitmap.width, bitmap.height, bitmap.stride
            buf = bytes(memoryview(bitmap.buffer).cast("B"))
            rows = b"".join(buf[r * stride : r * stride + w] for r in range(h))
            bodies.append(_image_page(w, h, rows))
            bitmap.close()
            page.close()
    finally:
        doc.close()
    return _pages_pdf(bodies)


def blank_image_pdf(n_pages):
    "Páginas cobertas por uma imagem cinza lisa."
    w, h = 60, 85
    return _pages_pdf(
        [_image_page(w, h, bytes([200]) * (w * h)) for _ in range(n_pages)]
    )


def mixed_pdf(pages):
    "pages: lista de linhas (página com texto) ou None (página-imagem cinza)."
    w, h = 60, 85
    gray = bytes([200]) * (w * h)
    return _pages_pdf(
        [
            _image_page(w, h, gray) if lines is None else _text_page(lines)
            for lines in pages
        ]
    )
