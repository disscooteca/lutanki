"""
Janela principal: leitor do Lute à esquerda, barra lateral à direita.
"""

import logging
import urllib.request

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QLabel, QMainWindow, QPushButton, QSplitter

from lute import __version__ as lute_version
from lutanki import __version__ as lutanki_version
from lutanki.desktop.pages import LutePage
from lutanki.desktop.sidepanel import SidePanel
from lutanki.desktop.termbridge import TermBridge
from lutanki.ocr import jobs as ocr_jobs

log = logging.getLogger(__name__)

_ANKI_STATES = {
    "starting": "iniciando",
    "online": "conectado",
    "offline": "fechado",
    "disabled": "desativado",
    "error": "erro",
}


def ocr_status_text(job):
    "Texto curto do OCR em andamento, ou '' se não houver."
    if job is None:
        return ""
    state = job.status_dict()
    if state["status"] == "queued":
        return "OCR: na fila"
    return f"OCR: {state['done']}/{state['total']} páginas"


def anki_status_text(status):
    "Texto curto do estado do Anki para a barra de status."
    if status is None:
        return "Anki: —"
    state = _ANKI_STATES.get(status.get("state"), status.get("state", "?"))
    parts = [f"Anki: {state}"]
    pending = status.get("pending") or 0
    failed = status.get("failed") or 0
    if pending:
        parts.append(f"{pending} na fila")
    if failed:
        parts.append(f"{failed} com falha")
    return " · ".join(parts)


class MainWindow(QMainWindow):
    "Janela do Lutanki."

    def __init__(self, server, profile, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Lutanki")
        self._server = server
        self._settings = QSettings()

        self.side = SidePanel(profile, self)

        self.lute_view = QWebEngineView(self)
        self.lute_page = LutePage(
            profile, server.url, self.open_external, self.lute_view
        )
        self.lute_view.setPage(self.lute_page)
        self.lute_view.titleChanged.connect(self._update_title)

        # "Usar este áudio/imagem" da barra lateral → formulário do termo.
        self.bridge = TermBridge(self.lute_page, server.url, self)
        self.side.useAudio.connect(self.use_audio)
        self.side.useImage.connect(self.use_image)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.addWidget(self.lute_view)
        self.splitter.addWidget(self.side)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        self.splitter.setChildrenCollapsible(True)
        self.setCentralWidget(self.splitter)

        status = QLabel(
            f"Lutanki {lutanki_version} · Lute {lute_version} · {server.url}", self
        )
        self.statusBar().addPermanentWidget(status)

        self.anki_button = QPushButton(anki_status_text(None), self)
        self.anki_button.setFlat(True)
        self.anki_button.setToolTip("Status do envio ao Anki")
        self.anki_button.clicked.connect(lambda: self.open_lute_path("/lutanki/anki"))
        self.statusBar().addWidget(self.anki_button)
        self.ocr_button = QPushButton("", self)
        self.ocr_button.setFlat(True)
        self.ocr_button.setToolTip("Ver o OCR em andamento")
        self.ocr_button.clicked.connect(self.open_ocr_job)
        self.ocr_button.hide()
        self.statusBar().addWidget(self.ocr_button)
        self._ocr_job_id = None
        self._anki_timer = QTimer(self)
        self._anki_timer.timeout.connect(self.refresh_anki_status)
        self._anki_timer.timeout.connect(self.refresh_ocr_status)
        self._anki_timer.start(2000)

        self._add_menu()
        self._add_shortcuts()
        self._restore_state()

        self.lute_view.setUrl(QUrl(server.url))

    # Barra lateral ------------------------------------------------------

    def open_external(self, url, tab):
        "Abre a URL externa (QUrl) na barra lateral, mostrando-a se recolhida."
        self._ensure_side_visible()
        self.side.open(url, tab)

    def _ensure_side_visible(self):
        sizes = self.splitter.sizes()
        if len(sizes) == 2 and sizes[1] == 0:
            total = sum(sizes)
            self.splitter.setSizes([int(total * 0.6), int(total * 0.4)])

    def toggle_side(self):
        "Mostra ou recolhe a barra lateral (F9)."
        sizes = self.splitter.sizes()
        if sizes[1] == 0:
            self._ensure_side_visible()
        else:
            self.splitter.setSizes([sum(sizes), 0])

    # Áudio e imagem -----------------------------------------------------

    def use_audio(self, url, referer):
        "Liga um áudio da barra lateral à palavra aberta no formulário."

        def done(ok, message):
            self.side.audio_result(url, ok, message)
            self.statusBar().showMessage(message, 8000)

        self.statusBar().showMessage("Baixando o áudio...", 3000)
        self.bridge.use_audio(url, referer, done)

    def use_image(self, url, referer):
        "Põe uma imagem da barra lateral no formulário da palavra aberta."

        def done(_ok, message):
            self.statusBar().showMessage(message, 8000)

        self.statusBar().showMessage("Baixando a imagem...", 3000)
        self.bridge.use_image(url, referer, done)

    # Anki ---------------------------------------------------------------

    def refresh_anki_status(self):
        "Atualiza o texto do estado do Anki na barra de status."
        worker = getattr(self._server, "worker", None)
        status = worker.status() if worker is not None else None
        self.anki_button.setText(anki_status_text(status))

    # OCR ----------------------------------------------------------------

    def refresh_ocr_status(self):
        "Mostra o progresso do OCR em andamento na barra de status."
        job = ocr_jobs.active_job()
        if job is not None:
            self._ocr_job_id = job.id
            self.ocr_button.setText(ocr_status_text(job))
            self.ocr_button.show()
        elif self._ocr_job_id is not None:
            # Terminou: o botão fica até o usuário abrir a página do OCR ou
            # a tarefa sumir (livro criado ou importação descartada).
            path = self.lute_view.url().path()
            if (
                ocr_jobs.find_job(self._ocr_job_id) is None
                or path == f"/lutanki/ocr/{self._ocr_job_id}"
            ):
                self._ocr_job_id = None
                self.ocr_button.hide()
            else:
                self.ocr_button.setText("OCR: terminou, clique para ver")
        else:
            self.ocr_button.hide()

    def open_ocr_job(self):
        "Abre a página do OCR (progresso ou revisão)."
        if self._ocr_job_id:
            self.open_lute_path(f"/lutanki/ocr/{self._ocr_job_id}")
        else:
            self.open_lute_path("/lutanki/ocr")

    def open_lute_path(self, path):
        "Abre uma página do Lute (ex. /lutanki/settings) na janela principal."
        self.lute_view.setUrl(QUrl(self._server.url + path))

    def send_to_anki_now(self):
        "Processa a fila do Anki agora, sem esperar."
        try:
            req = urllib.request.Request(
                self._server.url + "/lutanki/anki/send_now", data=b"", method="POST"
            )
            with urllib.request.urlopen(req, timeout=5):
                pass
        except OSError:
            log.exception("Falha ao pedir o envio ao Anki")
        self.statusBar().showMessage("Enviando ao Anki...", 3000)

    # Janela --------------------------------------------------------------

    def _add_menu(self):
        menu = self.menuBar().addMenu("&Lutanki")
        menu.addAction("Início do Lute", lambda: self.open_lute_path("/"))
        menu.addSeparator()
        menu.addAction(
            "Configurações...",
            lambda: self.open_lute_path("/lutanki/settings"),
        )
        menu.addAction("Status do Anki", lambda: self.open_lute_path("/lutanki/anki"))
        menu.addAction("Enviar ao Anki agora", self.send_to_anki_now)
        menu.addSeparator()
        menu.addAction(
            "Importar PDF escaneado (OCR)...",
            lambda: self.open_lute_path("/lutanki/ocr"),
        )
        menu.addAction(
            "Chinês: segmentação...", lambda: self.open_lute_path("/lutanki/zh")
        )
        menu.addSeparator()
        menu.addAction("Estatísticas", lambda: self.open_lute_path("/lutanki/stats"))
        menu.addAction("Backup...", lambda: self.open_lute_path("/lutanki/backup"))
        menu.addSeparator()
        menu.addAction("Mostrar/ocultar barra lateral (F9)", self.toggle_side)
        menu.addAction("Sair", self.close)

    def _add_shortcuts(self):
        toggle = QShortcut(QKeySequence(Qt.Key.Key_F9), self)
        toggle.setContext(Qt.ShortcutContext.ApplicationShortcut)
        toggle.activated.connect(self.toggle_side)

        reload_ = QShortcut(QKeySequence(Qt.Key.Key_F5), self)
        reload_.setContext(Qt.ShortcutContext.ApplicationShortcut)
        reload_.activated.connect(self.lute_view.reload)

    def _update_title(self, title):
        self.setWindowTitle(f"{title} — Lutanki" if title else "Lutanki")

    def _restore_state(self):
        geometry = self._settings.value("window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        else:
            self.resize(1500, 900)
        splitter = self._settings.value("window/splitter")
        if splitter is not None:
            self.splitter.restoreState(splitter)
        else:
            # Qt ajusta proporcionalmente à largura real: 62% Lute, 38% barra.
            self.splitter.setSizes([620, 380])

    def closeEvent(self, event):  # noqa: N802
        self._settings.setValue("window/geometry", self.saveGeometry())
        self._settings.setValue("window/splitter", self.splitter.saveState())
        super().closeEvent(event)

    def release_pages(self):
        """
        Apaga as páginas antes do perfil (o QtWebEngine avisa se o perfil
        for liberado com páginas vivas).
        """
        from shiboken6 import delete  # pylint: disable=import-outside-toplevel

        for page in [self.lute_page] + self.side.pages():
            delete(page)
