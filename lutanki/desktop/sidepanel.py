"""
Barra lateral: navegador de verdade com abas Dicionário | Imagens | Áudio.
"""

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QLineEdit,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from lutanki.desktop import routing
from lutanki.desktop.pages import SidePage

_TAB_LABELS = {
    routing.TAB_DICT: "Dicionário",
    routing.TAB_IMAGE: "Imagens",
    routing.TAB_AUDIO: "Áudio",
}

_EMPTY_HINTS = {
    routing.TAB_DICT: "Clique numa palavra do texto: o dicionário abre aqui.",
    routing.TAB_IMAGE: "Buscas de imagem em sites externos abrem aqui.",
    routing.TAB_AUDIO: "Sites de pronúncia abrem aqui (seletor de áudio na fase 3).",
}

_EMPTY_HTML = """<!DOCTYPE html><html><body style="font-family: sans-serif;
color: #666; display: flex; align-items: center; justify-content: center;
height: 90vh; text-align: center; padding: 1em;">{hint}</body></html>"""


class BrowserTab(QWidget):
    "Uma aba: barra de navegação + QWebEngineView."

    def __init__(self, profile, hint, parent=None):
        super().__init__(parent)
        self.view = QWebEngineView(self)
        self.view.setPage(SidePage(profile, self.view))

        toolbar = QToolBar(self)
        toolbar.setMovable(False)
        for action in (
            QWebEnginePage.WebAction.Back,
            QWebEnginePage.WebAction.Forward,
            QWebEnginePage.WebAction.Reload,
        ):
            toolbar.addAction(self.view.pageAction(action))

        self.address = QLineEdit(self)
        self.address.setPlaceholderText("Endereço")
        self.address.returnPressed.connect(self._load_typed)
        toolbar.addWidget(self.address)

        external = toolbar.addAction("↗")
        external.setToolTip("Abrir no navegador do sistema")
        external.triggered.connect(self._open_in_system_browser)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(toolbar)
        layout.addWidget(self.view)

        self.view.urlChanged.connect(self._show_url)
        self.view.setHtml(_EMPTY_HTML.format(hint=hint))

    def load(self, url):
        "Carrega uma URL (QUrl)."
        self.view.setUrl(url)

    def _show_url(self, url):
        if url.scheme() in ("http", "https"):
            self.address.setText(url.toString())
        else:
            self.address.clear()

    def _load_typed(self):
        text = self.address.text().strip()
        if text:
            self.view.setUrl(QUrl.fromUserInput(text))

    def _open_in_system_browser(self):
        url = self.view.url()
        if url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)


class SidePanel(QTabWidget):
    "As abas da barra lateral."

    opened = Signal(str)  # aba que recebeu uma URL

    def __init__(self, profile, parent=None):
        super().__init__(parent)
        self.setDocumentMode(True)
        self.tabs = {}
        for key, label in _TAB_LABELS.items():
            tab = BrowserTab(profile, _EMPTY_HINTS[key], self)
            self.tabs[key] = tab
            self.addTab(tab, label)

    def open(self, url, tab=routing.TAB_DICT):
        "Abre a URL (QUrl) na aba pedida e a mostra."
        target = self.tabs.get(tab, self.tabs[routing.TAB_DICT])
        self.setCurrentWidget(target)
        target.load(url)
        self.opened.emit(tab)

    def pages(self):
        "Páginas das abas (para liberar antes do perfil)."
        return [t.view.page() for t in self.tabs.values()]
