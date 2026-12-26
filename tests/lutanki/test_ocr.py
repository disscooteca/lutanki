"""
OCR de PDFs escaneados: limpeza do texto, análise das páginas, tarefas em
segundo plano, rotas e o "Novo livro" do Lute.

Os testes usam um Tesseract falso (monkeypatch); o teste com o Tesseract de
verdade só roda se ele estiver instalado com o idioma spa (ou com a variável
LUTANKI_TESSERACT apontando para ele).
"""

import io
import os
import re
import time

import pytest

from lute.db import db
from lute.models.book import Book as DBBook
from lutanki import settings as lsettings
from lutanki.ocr import OcrError, cleanup, jobs, pdf, tesseract
from tests.lutanki import pdfmaker

STORY = [
    [
        "El Libro de Prueba",
        "Capítulo uno",
        "Había una vez un niño que vivía en una casa",
        "muy pequeña cerca del río. Todos los días sa-",
        "lía a caminar por el bosque con su perro.",
        "",
        "3",
    ],
    [
        "El Libro de Prueba",
        "La piedra era azul y tenía un brillo extraño que",
        "le recordaba al mar. El niño la guardó en su bol-",
        "sillo y volvió corriendo a su casa para",
        "mostrársela a su madre.",
        "— ¿Qué es eso? —preguntó ella.",
        "",
        "4",
    ],
    [
        "El Libro de Prueba",
        "Ella la miró con atención durante largo rato y",
        "después sonrió sin decir nada más.",
        "",
        "5",
    ],
]


# Limpeza ---------------------------------------------------------------


def test_cleanup_removes_headers_page_numbers_and_joins_lines():
    "Cabeçalho repetido e números de página somem; hifenização e linhas se juntam."
    pages = ["\n".join(lines) for lines in STORY]
    text = cleanup.clean_pages(pages)
    assert "El Libro de Prueba" not in text
    assert not re.search(r"^\d+$", text, re.M)
    assert "Todos los días salía a caminar" in text
    assert "en su bolsillo y volvió" in text
    paras = text.split("\n\n")
    assert paras[0] == "Capítulo uno"
    # O parágrafo da página 1 não termina em ponto? Aqui termina: não junta.
    assert paras[1].endswith("con su perro.")
    assert paras[2].startswith("La piedra era azul")
    assert "— ¿Qué es eso? —preguntó ella." in paras


def test_cleanup_short_pages_are_not_headers():
    "Páginas de uma linha parecidas entre si não são cabeçalho."
    pages = [f"Texto da página {i}, com várias palavras." for i in range(1, 5)]
    assert cleanup.clean_pages(pages).count("Texto da página") == 4


def test_cleanup_joins_paragraph_across_pages():
    "Uma frase cortada na virada da página continua no mesmo parágrafo."
    pages = [
        "Era uma noite escura e fria quando o viajante chegou à cida-",
        "de pela estrada do norte, cansado da longa viagem.",
    ]
    assert cleanup.clean_pages(pages) == (
        "Era uma noite escura e fria quando o viajante chegou à cidade "
        "pela estrada do norte, cansado da longa viagem."
    )


def test_cleanup_keeps_hyphen_before_uppercase():
    "Hífen antes de maiúscula (ex. nome composto) não é hifenização."
    text = cleanup.clean_pages(["Ele falou com o franco-\nAlemão sobre o tratado."])
    assert "franco- Alemão" in text


def test_cleanup_cjk():
    "Chinês: sem espaços entre os caracteres e linhas juntadas sem espaço."
    pages = ["从 前 有 一 个 小 男 孩 ，他 住 在\n河 边 。", "有 一 天 ，他 发 现 了 石 头 。"]
    assert cleanup.is_cjk_text("".join(pages))
    assert cleanup.clean_pages(pages) == "从前有一个小男孩，他住在河边。\n\n有一天，他发现了石头。"


def test_cleanup_korean_keeps_spaces():
    "Coreano separa palavras com espaços: eles ficam."
    text = cleanup.clean_pages(["옛날에 강가의 아주 작은 집에\n한 소년이 살았습니다."])
    assert not cleanup.is_cjk_text(text)
    assert text == "옛날에 강가의 아주 작은 집에 한 소년이 살았습니다."


# Análise do PDF -------------------------------------------------------


def test_text_pdf_needs_no_ocr_and_is_cleaned():
    "PDF com texto: sem OCR, texto já limpo."
    data = pdfmaker.text_pdf(STORY)
    analysis = pdf.analyze(data)
    assert not analysis.needs_ocr
    assert analysis.ocr_pages == []
    text = pdf.extract_text(data)
    assert text.startswith("Capítulo uno\n\nHabía una vez")
    assert "salía" in text


def test_scanned_pdf_needs_ocr():
    "PDF escaneado: todas as páginas pedem OCR."
    data = pdfmaker.scanned_pdf(pdfmaker.text_pdf(STORY), dpi=72)
    analysis = pdf.analyze(data)
    assert analysis.ocr_pages == [0, 1, 2]
    assert analysis.needs_ocr
    with pytest.raises(pdf.OcrNeeded) as info:
        pdf.extract_text(data)
    assert "3 página(s) escaneada(s)" in info.value.message


def test_few_illustrations_do_not_need_ocr():
    "Um livro com texto e uma ilustração de página inteira não pede OCR."
    lines = ["Uma linha de texto comum, com palavras suficientes."] * 5
    data = pdfmaker.mixed_pdf([lines] * 9 + [None])
    analysis = pdf.analyze(data)
    assert analysis.ocr_pages == [9]
    assert not analysis.needs_ocr


def test_invalid_pdf_is_lute_error(app_context):
    "PDF inválido continua dando a mensagem do Lute."
    # pylint: disable=import-outside-toplevel
    from lute.book.service import BookImportException, FileTextExtraction

    with pytest.raises(BookImportException) as info:
        FileTextExtraction()._get_pdf_content(  # pylint: disable=protected-access
            "x.pdf", io.BytesIO(b"isto nao e um pdf")
        )
    assert "Could not parse x.pdf" in info.value.message


# Tesseract ------------------------------------------------------------


def _fake_tesseract_bin(tmp_path, langs):
    script = tmp_path / "tesseract"
    listing = "\\n".join(["List of available languages in /x/ (2):"] + langs)
    script.write_text(f'#!/bin/sh\nprintf "{listing}\\n"\n')
    script.chmod(0o755)
    return str(script)


def test_tesseract_check_messages(tmp_path, monkeypatch):
    "Sem tesseract ou sem idioma: mensagem com o comando apt."
    monkeypatch.setenv("LUTANKI_TESSERACT", str(tmp_path / "nao-existe"))
    with pytest.raises(OcrError) as info:
        tesseract.check("chi_sim")
    assert "sudo apt install tesseract-ocr tesseract-ocr-chi-sim" in str(info.value)

    monkeypatch.setenv("LUTANKI_TESSERACT", _fake_tesseract_bin(tmp_path, ["eng"]))
    assert tesseract.installed_langs() == {"eng"}
    tesseract.check("eng")
    with pytest.raises(OcrError) as info:
        tesseract.check("deu+eng")
    assert "Falta o idioma deu" in str(info.value)
    assert "sudo apt install tesseract-ocr-deu" in str(info.value)
    with pytest.raises(OcrError):
        tesseract.check("spa; rm -rf /")
    with pytest.raises(OcrError):
        tesseract.check(None)


# Tarefas ----------------------------------------------------------------


class FakeOcr:
    "Substitui o tesseract: devolve um texto com o número da página."

    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on

    def __call__(self, image, lang, dpi=300, single_thread=False, layout="single"):
        index = int(os.path.basename(image).split(".")[0])
        with open(image, "rb") as f:
            assert f.read(2) == b"P5"
        self.calls.append((index, lang, layout))
        if index == self.fail_on:
            raise OcrError("falha simulada")
        return f"Texto lido na página {index + 1}, com várias palavras.\n"


@pytest.fixture(name="fake_ocr")
def fixture_fake_ocr(monkeypatch):
    fake = FakeOcr()
    monkeypatch.setattr(tesseract, "ocr_image", fake)
    monkeypatch.setattr(tesseract, "check", lambda lang: None)
    return fake


def _book(title="Livro"):
    return {"title": title, "language_id": 1, "filename": "x.pdf"}


def test_job_ocr_only_scanned_pages(tmp_path, fake_ocr):
    "Só as páginas escaneadas passam pelo OCR; o resto usa o texto do PDF."
    lines = ["Uma frase com texto de verdade na página."] * 3
    data = pdfmaker.mixed_pdf([lines, None, lines, None])
    manager = jobs.OcrManager(str(tmp_path), workers=2)
    job = manager.create(data, _book(), "spa")
    assert manager.wait_idle(30)
    assert job.status == jobs.DONE
    assert sorted(c[0] for c in fake_ocr.calls) == [1, 3]
    assert job.status_dict()["percent"] == 100
    text = job.text()
    assert "Texto lido na página 2" in text and "Texto lido na página 4" in text
    assert "texto de verdade" in text


def test_job_page_range_force_and_layout(tmp_path, fake_ocr):
    "Faixa de páginas, OCR forçado e layout escolhido."
    data = pdfmaker.text_pdf(STORY)
    manager = jobs.OcrManager(str(tmp_path), workers=1)
    job = manager.create(
        data, _book(), "spa", force=True, first_page=2, last_page=9, layout="auto"
    )
    assert manager.wait_idle(30)
    assert [c[0] for c in fake_ocr.calls] == [1, 2]
    assert {c[2] for c in fake_ocr.calls} == {"auto"}
    assert "página 1" not in job.text()


def test_job_error_then_resume_reads_only_missing_pages(tmp_path, monkeypatch):
    "Depois de uma falha, Continuar lê só as páginas que faltam."
    monkeypatch.setattr(tesseract, "check", lambda lang: None)
    failing = FakeOcr(fail_on=2)
    monkeypatch.setattr(tesseract, "ocr_image", failing)
    data = pdfmaker.blank_image_pdf(4)
    manager = jobs.OcrManager(str(tmp_path), workers=1)
    job = manager.create(data, _book(), "spa")
    assert manager.wait_idle(30)
    assert job.status == jobs.ERROR
    assert job.error == "falha simulada"
    assert job.done_count() == 2

    # Outro processo (app reaberto) acha a tarefa no disco.
    again = jobs.OcrManager(str(tmp_path), workers=1)
    loaded = again.get(job.id)
    assert loaded.status == jobs.INTERRUPTED
    good = FakeOcr()
    monkeypatch.setattr(tesseract, "ocr_image", good)
    again.start(loaded)
    assert again.wait_idle(30)
    assert loaded.status == jobs.DONE
    assert [c[0] for c in good.calls] == [2, 3]

    assert [j.id for j in again.list_jobs()] == [job.id]
    again.discard(loaded)
    assert again.list_jobs() == []
    assert not os.path.exists(loaded.path)
    assert again.get(job.id) is None
    assert again.get("../../etc") is None


def test_job_missing_tesseract_is_error(tmp_path, monkeypatch):
    "Sem tesseract a tarefa termina em erro com o comando de instalação."
    monkeypatch.setenv("LUTANKI_TESSERACT", str(tmp_path / "nao-existe"))
    manager = jobs.OcrManager(str(tmp_path / "data"), workers=1)
    job = manager.create(pdfmaker.blank_image_pdf(1), _book(), "kor")
    assert manager.wait_idle(30)
    assert job.status == jobs.ERROR
    assert "tesseract-ocr-kor" in job.error


def test_old_jobs_are_purged(tmp_path, fake_ocr):
    "Tarefas esquecidas há mais de 14 dias são apagadas."
    manager = jobs.OcrManager(str(tmp_path), workers=1)
    job = manager.create(pdfmaker.text_pdf(STORY), _book(), "spa")
    manager.wait_idle(30)
    old = time.time() - 15 * 86400
    os.utime(os.path.join(job.path, "meta.json"), (old, old))
    jobs.OcrManager(str(tmp_path))
    assert not os.path.exists(job.path)
    assert fake_ocr.calls == []


# Rotas ----------------------------------------------------------------


def _wait_job(app):
    manager = jobs.get_manager(app.config["DATAPATH"])
    assert manager.wait_idle(30)


def test_ocr_page_and_full_flow(client, app, spanish, fake_ocr):
    "Formulário → progresso → revisão → livro criado."
    resp = client.get("/lutanki/ocr")
    assert resp.status_code == 200
    assert b"Importar PDF escaneado" in resp.data
    assert b'data-ocr="spa"' in resp.data

    data = pdfmaker.blank_image_pdf(2)
    resp = client.post(
        "/lutanki/ocr",
        data={
            "pdf": (io.BytesIO(data), "meu livro.pdf"),
            "language_id": str(spanish.id),
            "title": "",
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 302
    job_url = resp.headers["Location"]
    assert re.match(r"^/lutanki/ocr/[0-9a-f]{12}$", job_url)
    _wait_job(app)
    assert {c[1] for c in fake_ocr.calls} == {"spa"}

    status = client.get(job_url + "/status").get_json()
    assert (status["status"], status["done"], status["total"]) == ("done", 2, 2)
    resp = client.get(job_url)
    assert b'value="meu livro"' in resp.data
    assert "Texto lido na página 2".encode() in resp.data

    resp = client.post(
        job_url + "/create",
        data={
            "title": "Livro do OCR",
            "language_id": str(spanish.id),
            "book_tags": "ocr, teste",
            "text": "Texto revisado.\n\nSegundo parágrafo.",
        },
    )
    assert resp.status_code == 302
    assert re.match(r"^/read/\d+/page/1$", resp.headers["Location"])
    book_id = int(resp.headers["Location"].split("/")[2])
    db.session.expire_all()
    book = db.session.get(DBBook, book_id)
    assert book.title == "Livro do OCR"
    assert "Segundo parágrafo." in book.texts[0].text
    assert sorted(t.text for t in book.book_tags) == ["ocr", "teste"]
    assert client.get(job_url).status_code == 404


def test_ocr_job_error_page_and_resume_uses_new_language(
    client, app, spanish, monkeypatch, tmp_path
):
    "Erro mostra a mensagem; Continuar usa o idioma configurado agora."
    monkeypatch.setenv("LUTANKI_TESSERACT", str(tmp_path / "nao-existe"))
    resp = client.post(
        "/lutanki/ocr",
        data={
            "pdf": (io.BytesIO(pdfmaker.blank_image_pdf(1)), "x.pdf"),
            "language_id": str(spanish.id),
        },
        content_type="multipart/form-data",
    )
    job_url = resp.headers["Location"]
    _wait_job(app)
    page = client.get(job_url).data.decode()
    assert "sudo apt install tesseract-ocr tesseract-ocr-spa" in page
    assert "Continuar" in page
    listing = client.get("/lutanki/ocr").data.decode()
    assert "Importações em aberto" in listing and job_url in listing

    ls = lsettings.get_language_settings(db.session, spanish)
    lsettings.save_language_settings(
        db.session,
        lsettings.LanguageSettings(
            spanish.id, spanish.name, ocr_lang_override="spa+eng"
        ),
    )
    db.session.commit()
    assert ls.ocr_lang == "spa"
    fake = FakeOcr()
    monkeypatch.setattr(tesseract, "ocr_image", fake)
    monkeypatch.setattr(tesseract, "check", lambda lang: None)
    client.post(job_url + "/resume")
    _wait_job(app)
    assert [c[1] for c in fake.calls] == ["spa+eng"]
    client.post(job_url + "/discard")


def test_ocr_rejects_bad_input(client, spanish):
    "Sem arquivo, arquivo que não é PDF ou PDF inválido: volta ao formulário."
    for data in (
        {"language_id": str(spanish.id)},
        {"pdf": (io.BytesIO(b"oi"), "x.txt"), "language_id": str(spanish.id)},
        {"pdf": (io.BytesIO(b"oi"), "x.pdf"), "language_id": str(spanish.id)},
        {"pdf": (io.BytesIO(b"oi"), "x.pdf"), "language_id": "99999"},
    ):
        resp = client.post(
            "/lutanki/ocr", data=data, content_type="multipart/form-data"
        )
        assert resp.status_code == 302
        assert resp.headers["Location"] == "/lutanki/ocr"


def test_lute_new_book_sends_scanned_pdf_to_ocr(client, app, spanish, fake_ocr):
    "O Novo livro do Lute manda um PDF escaneado para o OCR."
    data = pdfmaker.blank_image_pdf(3)
    resp = client.post(
        "/book/new",
        data={
            "language_id": str(spanish.id),
            "title": "Escaneado",
            "textfile": (io.BytesIO(data), "escaneado.pdf"),
            "book_tags": "",
            "threshold_page_tokens": "250",
            "split_by": "paragraphs",
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 302, resp.data.decode()[:500]
    job_url = resp.headers["Location"]
    assert job_url.startswith("/lutanki/ocr/")
    _wait_job(app)
    page = client.get(job_url).data.decode()
    assert 'value="Escaneado"' in page
    assert "Texto lido na página 3" in page
    client.post(job_url + "/discard")


def test_lute_new_book_text_pdf_is_cleaned(client, spanish):
    "Um PDF com texto entra direto, já limpo."
    resp = client.post(
        "/book/new",
        data={
            "language_id": str(spanish.id),
            "title": "Com texto",
            "textfile": (io.BytesIO(pdfmaker.text_pdf(STORY)), "texto.pdf"),
            "book_tags": "",
            "threshold_page_tokens": "250",
            "split_by": "paragraphs",
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 302
    assert resp.headers["Location"].startswith("/read/")
    book_id = int(resp.headers["Location"].split("/")[2])
    db.session.expire_all()
    full = " ".join(t.text for t in db.session.get(DBBook, book_id).texts)
    assert "El Libro de Prueba" not in full
    assert "salía" in full


def test_settings_save_ocr_lang(client, spanish):
    "A coluna OCR das configurações é salva."
    resp = client.get("/lutanki/settings")
    assert b'placeholder="spa"' in resp.data
    client.post(
        "/lutanki/settings",
        data={f"lang_{spanish.id}_ocr": "spa+eng", f"lang_{spanish.id}_min": "1"},
    )
    db.session.expire_all()
    assert lsettings.get_language_settings(db.session, spanish).ocr_lang == "spa+eng"


# Tesseract de verdade ------------------------------------------------


def _real_tesseract_with(lang):
    return tesseract.command() is not None and lang in tesseract.installed_langs()


@pytest.mark.skipif(
    not _real_tesseract_with("spa"), reason="tesseract com o idioma spa não instalado"
)
def test_real_tesseract_reads_scanned_spanish(tmp_path):
    "OCR de verdade de um PDF escaneado em espanhol."
    data = pdfmaker.scanned_pdf(pdfmaker.text_pdf(STORY), dpi=200)
    manager = jobs.OcrManager(str(tmp_path))
    job = manager.create(data, _book(), "spa")
    assert manager.wait_idle(120)
    assert job.status == jobs.DONE, job.error
    text = job.text()
    assert "Había una vez un niño" in text
    assert "salía a caminar por el bosque" in text
    assert "El Libro de Prueba" not in text
