"""
Tarefas de OCR em segundo plano.

Cada tarefa fica numa pasta <datapath>/lutanki_ocr/<id>/:
- source.pdf: o PDF enviado;
- meta.json: dados do livro (título, língua, ...) e páginas a ler;
- pages/0001.txt ...: o texto de cada página, gravado assim que fica pronto.

Por isso uma tarefa interrompida (app fechado) continua de onde parou, e o
texto sobrevive até o livro ser criado. Uma thread processa uma tarefa por
vez; dentro dela, várias páginas passam pelo Tesseract em paralelo (o pdfium
renderiza uma por vez).
"""

import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from lutanki.ocr import OcrError, cleanup, pdf, tesseract

log = logging.getLogger(__name__)

JOBS_DIRNAME = "lutanki_ocr"
MAX_AGE_DAYS = 14
_ID_RE = re.compile(r"^[0-9a-f]{12}$")

QUEUED, RUNNING, DONE, ERROR, CANCELLED, INTERRUPTED = (
    "queued",
    "running",
    "done",
    "error",
    "cancelled",
    "interrupted",
)
ACTIVE = (QUEUED, RUNNING)
STATUS_LABELS = {
    QUEUED: "na fila",
    RUNNING: "lendo",
    DONE: "pronta para revisar",
    ERROR: "com erro",
    CANCELLED: "parada",
    INTERRUPTED: "interrompida",
}


def valid_job_id(job_id):
    "O id tem o formato gerado por create()?"
    return bool(_ID_RE.match(job_id or ""))


def default_workers():
    "Quantos tesseracts rodam ao mesmo tempo."
    return max(1, min(4, (os.cpu_count() or 2) // 2))


def _write_atomic(path, content):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp, path)


class Job:
    "Uma tarefa de OCR."

    def __init__(self, job_id, path, meta):
        self.id = job_id
        self.path = path
        self.meta = meta
        self.status = QUEUED
        self.error = None
        self.cancel_event = threading.Event()

    # Arquivos ------------------------------------------------------------

    @property
    def source_path(self):
        "PDF original."
        return os.path.join(self.path, "source.pdf")

    def page_file(self, index):
        "Arquivo do texto da página (índice a partir de 0)."
        return os.path.join(self.path, "pages", f"{index + 1:04d}.txt")

    def save_meta(self):
        "Grava meta.json."
        _write_atomic(
            os.path.join(self.path, "meta.json"),
            json.dumps(self.meta, ensure_ascii=False, indent=1),
        )

    # Progresso -----------------------------------------------------------

    @property
    def page_range(self):
        "Índices das páginas do livro (a partir de 0)."
        return range(self.meta["first"], self.meta["last"] + 1)

    @property
    def ocr_pages(self):
        "Índices das páginas que passam pelo OCR."
        return self.meta["ocr_pages"]

    def pending_pages(self):
        "Páginas do OCR ainda sem texto."
        return [i for i in self.ocr_pages if not os.path.exists(self.page_file(i))]

    def done_count(self):
        "Páginas do OCR já lidas."
        return len(self.ocr_pages) - len(self.pending_pages())

    def status_dict(self):
        "Estado para a página de progresso."
        total = len(self.ocr_pages)
        done = self.done_count()
        return {
            "id": self.id,
            "status": self.status,
            "done": done,
            "total": total,
            "percent": int(100 * done / total) if total else 100,
            "error": self.error,
            "title": self.meta.get("title"),
        }

    # Resultado -----------------------------------------------------------

    def page_texts(self):
        "Texto de cada página do livro, em ordem (vazio se faltar)."
        texts = []
        for i in self.page_range:
            try:
                with open(self.page_file(i), encoding="utf-8") as f:
                    texts.append(f.read())
            except FileNotFoundError:
                texts.append("")
        return texts

    def empty_ocr_pages(self):
        "Páginas (numeradas a partir de 1) em que o OCR não achou texto."
        empty = []
        for i in self.ocr_pages:
            try:
                with open(self.page_file(i), encoding="utf-8") as f:
                    if pdf.useful_chars(f.read()) == 0:
                        empty.append(i + 1)
            except FileNotFoundError:
                pass
        return empty

    def text(self):
        "Texto limpo do livro inteiro."
        cjk = True if tesseract.is_cjk(self.meta.get("ocr_lang")) else None
        return cleanup.clean_pages(self.page_texts(), cjk=cjk)


class OcrManager:
    "Cria, guarda e processa as tarefas de OCR de um datapath."

    def __init__(self, datapath, workers=None):
        self.root = os.path.join(datapath, JOBS_DIRNAME)
        self.workers = workers or default_workers()
        self._jobs = {}
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._queue = []
        self._thread = None
        os.makedirs(self.root, exist_ok=True)
        self._purge_old()

    # Criação e consulta --------------------------------------------------

    def create(
        self,
        data,
        book,
        ocr_lang,
        force=False,
        first_page=None,
        last_page=None,
        analysis=None,
        layout="single",
    ):
        """
        Cria e enfileira uma tarefa para o PDF (bytes). book: dict com
        title, language_id, filename e opcionais (source_uri, book_tags,
        audio_filename, threshold_page_tokens, split_by). As páginas vão de
        first_page a last_page (numeradas a partir de 1; None = todas).
        layout: "single" (uma coluna) ou "auto" (ver tesseract.LAYOUTS).
        """
        analysis = analysis or pdf.analyze(data)
        n = len(analysis.pages)
        if n == 0:
            raise OcrError("O PDF não tem nenhuma página.")
        first = min(max((first_page or 1) - 1, 0), n - 1)
        last = min(max((last_page or n) - 1, 0), n - 1)
        if first > last:
            first, last = last, first
        pages = [analysis.pages[i] for i in range(first, last + 1)]
        ocr_pages = [p.index for p in pages if force or p.needs_ocr]

        job_id = uuid.uuid4().hex[:12]
        path = os.path.join(self.root, job_id)
        os.makedirs(os.path.join(path, "pages"))
        meta = dict(book)
        meta.update(
            {
                "ocr_lang": ocr_lang,
                "force": bool(force),
                "layout": layout if layout in tesseract.LAYOUTS else "single",
                "first": first,
                "last": last,
                "page_count": n,
                "ocr_pages": ocr_pages,
                "created": time.time(),
            }
        )
        job = Job(job_id, path, meta)
        with open(job.source_path, "wb") as f:
            f.write(data)
        for p in pages:
            if p.index not in ocr_pages:
                _write_atomic(job.page_file(p.index), p.text)
        job.save_meta()
        with self._lock:
            self._jobs[job_id] = job
        self.start(job)
        return job

    def get(self, job_id):
        "A tarefa (da memória ou do disco), ou None."
        if not valid_job_id(job_id):
            return None
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                return job
        path = os.path.join(self.root, job_id)
        try:
            with open(os.path.join(path, "meta.json"), encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            return None
        job = Job(job_id, path, meta)
        job.status = DONE if not job.pending_pages() else INTERRUPTED
        with self._lock:
            return self._jobs.setdefault(job_id, job)

    def list_jobs(self):
        "Todas as tarefas guardadas, da mais nova para a mais velha."
        found = []
        for name in os.listdir(self.root):
            job = self.get(name)
            if job is not None:
                found.append(job)
        return sorted(found, key=lambda j: j.meta.get("created", 0), reverse=True)

    def active(self):
        "A tarefa em andamento ou na fila (para a barra de status), ou None."
        with self._lock:
            for job in self._jobs.values():
                if job.status == RUNNING:
                    return job
            for job in self._jobs.values():
                if job.status == QUEUED:
                    return job
        return None

    # Controle ------------------------------------------------------------

    def start(self, job):
        "Põe (ou devolve) a tarefa na fila."
        with self._lock:
            if job.status == RUNNING or job in self._queue:
                return
            job.status = QUEUED
            job.error = None
            job.cancel_event.clear()
            self._queue.append(job)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._run, name="lutanki-ocr", daemon=True
                )
                self._thread.start()
            self._wake.notify()

    def cancel(self, job):
        "Para a tarefa (as páginas prontas ficam)."
        job.cancel_event.set()
        with self._lock:
            if job in self._queue:
                self._queue.remove(job)
                job.status = CANCELLED

    def discard(self, job):
        "Cancela e apaga a tarefa."
        self.cancel(job)
        deadline = time.time() + 30
        while job.status == RUNNING and time.time() < deadline:
            time.sleep(0.1)
        with self._lock:
            self._jobs.pop(job.id, None)
        shutil.rmtree(job.path, ignore_errors=True)

    def wait_idle(self, timeout=60):
        "Espera a fila esvaziar (para testes). Devolve True se esvaziou."
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                busy = self._queue or any(
                    j.status == RUNNING for j in self._jobs.values()
                )
            if not busy:
                return True
            time.sleep(0.05)
        return False

    # Processamento -------------------------------------------------------

    def _run(self):
        while True:
            with self._lock:
                while not self._queue:
                    if not self._wake.wait(timeout=60):
                        if not self._queue:
                            self._thread = None
                            return
                job = self._queue.pop(0)
                job.status = RUNNING
            try:
                self._process(job)
                status = CANCELLED if job.cancel_event.is_set() else DONE
                if job.pending_pages() and status == DONE:
                    status = INTERRUPTED
                job.status = status
            except OcrError as ex:
                job.error = str(ex)
                job.status = ERROR
            except Exception as ex:  # pylint: disable=broad-exception-caught
                log.exception("OCR %s falhou", job.id)
                job.error = f"Erro inesperado no OCR: {ex}"
                job.status = ERROR

    def _process(self, job):
        todo = job.pending_pages()
        if not todo:
            return
        lang = job.meta.get("ocr_lang")
        layout = job.meta.get("layout", "single")
        tesseract.check(lang)
        doc = pdf.open_document(job.source_path)
        parallel = self.workers > 1
        try:
            with tempfile.TemporaryDirectory(dir=job.path) as tmp, ThreadPoolExecutor(
                self.workers
            ) as pool:
                running = set()
                for index in todo:
                    if job.cancel_event.is_set():
                        break
                    image = os.path.join(tmp, f"{index}.pgm")
                    dpi = pdf.render_page(doc, index, image)
                    running.add(
                        pool.submit(
                            self._ocr_page,
                            job,
                            index,
                            image,
                            lang,
                            dpi,
                            parallel,
                            layout,
                        )
                    )
                    if len(running) >= self.workers:
                        finished, running = wait(running, return_when=FIRST_COMPLETED)
                        self._raise_failures(job, finished)
                finished, _ = wait(running)
                self._raise_failures(job, finished)
        finally:
            pdf.close_document(doc)

    @staticmethod
    def _raise_failures(job, futures):
        for fut in futures:
            ex = fut.exception()
            if ex is not None:
                job.cancel_event.set()  # para as outras páginas
                raise ex

    @staticmethod
    def _ocr_page(
        job, index, image, lang, dpi, parallel, layout
    ):  # pylint: disable=too-many-arguments,too-many-positional-arguments
        try:
            if job.cancel_event.is_set():
                return
            text = tesseract.ocr_image(
                image, lang, dpi=dpi, single_thread=parallel, layout=layout
            )
            _write_atomic(job.page_file(index), text)
        finally:
            if os.path.exists(image):
                os.remove(image)

    def _purge_old(self):
        "Apaga tarefas esquecidas há mais de MAX_AGE_DAYS."
        limit = time.time() - MAX_AGE_DAYS * 86400
        for name in os.listdir(self.root):
            path = os.path.join(self.root, name)
            if not (valid_job_id(name) and os.path.isdir(path)):
                continue
            meta = os.path.join(path, "meta.json")
            try:
                mtime = os.path.getmtime(meta)
            except OSError:
                mtime = os.path.getmtime(path)
            if mtime < limit:
                shutil.rmtree(path, ignore_errors=True)


_managers = {}
_managers_lock = threading.Lock()


def get_manager(datapath):
    "O gerenciador de tarefas do datapath (um por processo)."
    key = os.path.abspath(datapath)
    with _managers_lock:
        manager = _managers.get(key)
        if manager is None:
            manager = OcrManager(key)
            _managers[key] = manager
        return manager


def active_job():
    "Uma tarefa em andamento em qualquer datapath (para o app desktop), ou None."
    with _managers_lock:
        managers = list(_managers.values())
    for manager in managers:
        job = manager.active()
        if job is not None:
            return job
    return None


def find_job(job_id):
    "A tarefa com este id em qualquer datapath já aberto, ou None."
    with _managers_lock:
        managers = list(_managers.values())
    for manager in managers:
        job = manager.get(job_id)
        if job is not None:
            return job
    return None
