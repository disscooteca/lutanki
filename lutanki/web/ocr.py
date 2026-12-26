"""
Rotas do OCR de PDFs escaneados.

- /lutanki/ocr: formulário "Importar PDF escaneado";
- /lutanki/ocr/<id>: progresso e, no fim, revisão do texto antes de criar
  o livro;
- start_from_import(): chamada pelo "Novo livro" do Lute quando o PDF
  enviado tem páginas escaneadas (lute/book/routes.py).
"""

import os

from flask import (
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
)

from markupsafe import escape

from lute.book.model import Book
from lute.book.service import BookImportException, Service as BookService
from lute.db import db
from lute.models.language import Language
from lute.models.repositories import UserSettingRepository
from lutanki import settings as lsettings
from lutanki.ocr import OcrError, jobs, tesseract
from lutanki.web.routes import bp

MAX_PDF_BYTES = 500 * 1024 * 1024


def _manager():
    return jobs.get_manager(current_app.config["DATAPATH"])


def _job_or_404(job_id):
    job = _manager().get(job_id)
    if job is None:
        abort(404)
    return job


def _int_or_none(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _ocr_lang(language_id):
    lang = db.session.get(Language, language_id)
    if lang is None:
        return None
    return lsettings.get_language_settings(db.session, lang).ocr_lang


def _job_url(job):
    return f"/lutanki/ocr/{job.id}"


def _title_from_filename(filename):
    return os.path.splitext(os.path.basename(filename or ""))[0] or "Livro"


def _language_rows():
    "Línguas com o idioma do OCR e se ele está instalado."
    installed = tesseract.installed_langs()
    rows = []
    for lang in db.session.query(Language).order_by(Language.name).all():
        ocr = lsettings.get_language_settings(db.session, lang).ocr_lang
        missing = [lg for lg in tesseract.split_langs(ocr) if lg not in installed]
        rows.append(
            {
                "id": lang.id,
                "name": lang.name,
                "ocr": ocr or "",
                "missing": missing,
                "hint": (
                    "sudo apt install "
                    + " ".join(tesseract.apt_package(lg) for lg in missing)
                    if missing
                    else ""
                ),
            }
        )
    return rows


@bp.route("/ocr", methods=["GET"])
def ocr_new():
    "Formulário de importação de PDF escaneado."
    current = _int_or_none(
        UserSettingRepository(db.session).get_value("current_language_id")
    )
    return render_template(
        "lutanki/ocr_new.html",
        languages=_language_rows(),
        current_language_id=current,
        tesseract_installed=tesseract.command() is not None,
        open_jobs=[
            (job, jobs.STATUS_LABELS.get(job.status, job.status))
            for job in _manager().list_jobs()
        ],
        install_hint=tesseract.install_hint(),
    )


@bp.route("/ocr", methods=["POST"])
def ocr_start():
    "Cria a tarefa de OCR a partir do formulário."
    f = request.form
    upload = request.files.get("pdf")
    language_id = _int_or_none(f.get("language_id"))
    if upload is None or not upload.filename:
        flash("Escolha um arquivo PDF.", "notice")
        return redirect("/lutanki/ocr", 302)
    if not upload.filename.lower().endswith(".pdf"):
        flash("O arquivo precisa ser um PDF.", "notice")
        return redirect("/lutanki/ocr", 302)
    if language_id is None or db.session.get(Language, language_id) is None:
        flash("Escolha a língua do livro.", "notice")
        return redirect("/lutanki/ocr", 302)
    data = upload.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES:
        flash("O PDF é grande demais (máximo 500 MB).", "notice")
        return redirect("/lutanki/ocr", 302)

    book = {
        "title": (f.get("title") or "").strip()
        or _title_from_filename(upload.filename),
        "language_id": language_id,
        "filename": os.path.basename(upload.filename),
        "source_uri": (f.get("source_uri") or "").strip() or None,
        "book_tags": [],
    }
    try:
        job = _manager().create(
            data,
            book,
            _ocr_lang(language_id),
            force=f.get("force") == "on",
            first_page=_int_or_none(f.get("first_page")),
            last_page=_int_or_none(f.get("last_page")),
            layout="auto" if f.get("layout") == "auto" else "single",
        )
    except OcrError as ex:
        flash(escape(str(ex)), "notice")
        return redirect("/lutanki/ocr", 302)
    except Exception as ex:  # pylint: disable=broad-exception-caught
        flash(escape(f"Não foi possível ler o PDF ({ex})."), "notice")
        return redirect("/lutanki/ocr", 302)
    return redirect(_job_url(job), 302)


def start_from_import(book, form, needed):
    """
    Chamada pelo "Novo livro" do Lute quando o PDF tem páginas escaneadas
    (needed: lutanki.ocr.pdf.OcrNeeded). Guarda o áudio do livro, se houver,
    cria a tarefa e devolve a URL da página de progresso.
    """
    audio_filename = None
    afd = getattr(form, "audiofile", None)
    if afd is not None and afd.data:
        afd.data.stream.seek(0)
        audio_filename = BookService().save_audio_file(afd.data)
    info = {
        "title": book.title or _title_from_filename(book.text_stream_filename),
        "language_id": book.language_id,
        "filename": os.path.basename(book.text_stream_filename or "livro.pdf"),
        "source_uri": book.source_uri,
        "book_tags": list(book.book_tags or []),
        "audio_filename": audio_filename,
        "threshold_page_tokens": book.threshold_page_tokens,
        "split_by": book.split_by,
    }
    job = _manager().create(
        needed.data,
        info,
        _ocr_lang(book.language_id),
        analysis=needed.analysis,
    )
    flash(
        f"O PDF tem {len(job.ocr_pages)} página(s) escaneada(s): o texto está "
        "sendo lido por OCR. Revise-o no fim para criar o livro."
    )
    return _job_url(job)


@bp.route("/ocr/<job_id>", methods=["GET"])
def ocr_job(job_id):
    "Progresso da tarefa; no fim, a revisão do texto."
    job = _job_or_404(job_id)
    languages = db.session.query(Language).order_by(Language.name).all()
    context = {
        "job": job,
        "state": job.status_dict(),
        "languages": languages,
        "text": None,
        "empty_pages": [],
    }
    if job.status == jobs.DONE:
        context["text"] = job.text()
        context["empty_pages"] = job.empty_ocr_pages()
    return render_template("lutanki/ocr_job.html", **context)


@bp.route("/ocr/<job_id>/status", methods=["GET"])
def ocr_job_status(job_id):
    "Estado da tarefa (JSON)."
    return jsonify(_job_or_404(job_id).status_dict())


@bp.route("/ocr/<job_id>/cancel", methods=["POST"])
def ocr_job_cancel(job_id):
    "Para o OCR."
    job = _job_or_404(job_id)
    _manager().cancel(job)
    return redirect(_job_url(job), 302)


@bp.route("/ocr/<job_id>/resume", methods=["POST"])
def ocr_job_resume(job_id):
    "Continua o OCR (com o idioma configurado agora para a língua)."
    job = _job_or_404(job_id)
    lang = _ocr_lang(job.meta.get("language_id"))
    if lang and lang != job.meta.get("ocr_lang"):
        job.meta["ocr_lang"] = lang
        job.save_meta()
    _manager().start(job)
    return redirect(_job_url(job), 302)


@bp.route("/ocr/<job_id>/discard", methods=["POST"])
def ocr_job_discard(job_id):
    "Apaga a tarefa."
    job = _job_or_404(job_id)
    _manager().discard(job)
    flash("Importação descartada.")
    return redirect("/lutanki/ocr", 302)


@bp.route("/ocr/<job_id>/create", methods=["POST"])
def ocr_job_create(job_id):
    "Cria o livro com o texto revisado."
    job = _job_or_404(job_id)
    f = request.form
    text_value = (f.get("text") or "").replace("\r\n", "\n").strip()
    title = (f.get("title") or "").strip()
    language_id = _int_or_none(f.get("language_id"))
    if not text_value or not title or language_id is None:
        flash("Preencha o título, a língua e o texto.", "notice")
        return redirect(_job_url(job), 302)

    meta = job.meta
    b = Book()
    b.title = title
    b.language_id = language_id
    b.text = text_value
    b.source_uri = (f.get("source_uri") or "").strip() or meta.get("source_uri")
    tags = [t.strip() for t in (f.get("book_tags") or "").split(",") if t.strip()]
    b.book_tags = tags
    b.audio_filename = meta.get("audio_filename")
    b.threshold_page_tokens = meta.get("threshold_page_tokens") or 250
    b.split_by = meta.get("split_by") or "paragraphs"
    try:
        dbbook = BookService().import_book(b, db.session)
    except BookImportException as ex:
        flash(escape(ex.message), "notice")
        return redirect(_job_url(job), 302)
    _manager().discard(job)
    return redirect(f"/read/{dbbook.id}/page/1", 302)
