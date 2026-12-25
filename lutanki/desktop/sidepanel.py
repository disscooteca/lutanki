"""
Barra lateral: navegador de verdade com abas Dicionário | Imagens | Áudio.

Seletor de áudio: cada aba observa os áudios que a página carrega (ao clicar
em "ouvir" no site) e lista os detectados com ▶ (ouvir de novo) e "Usar
este". Clique direito numa imagem ou num áudio: "Usar ... no termo".
"""

import json
import posixpath
from urllib.parse import unquote, urlsplit

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWebEngineCore import QWebEngineContextMenuRequest, QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QToolBar,
    QToolButton,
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
    routing.TAB_IMAGE: (
        "Buscas de imagem em sites externos abrem aqui.<br><br>"
        "Clique direito numa imagem → <b>Usar esta imagem no termo</b>."
    ),
    routing.TAB_AUDIO: (
        "No formulário da palavra, clique no botão de um site de pronúncia "
        "(ex.: <b>Forvo</b>).<br><br>Toque o áudio no site: ele aparece numa "
        "lista acima, com o botão <b>Usar este</b>."
    ),
}

_EMPTY_HTML = """<!DOCTYPE html><html><body style="font-family: sans-serif;
color: #666; display: flex; align-items: center; justify-content: center;
height: 90vh; text-align: center; padding: 1em;"><div>{hint}</div></body></html>"""

MAX_DETECTED = 6

_MT = QWebEngineContextMenuRequest.MediaType


def audio_label(url):
    "Rótulo curto de um áudio detectado: arquivo + site."
    parts = urlsplit(url)
    name = unquote(posixpath.basename(parts.path)) or parts.path
    if len(name) > 32:
        name = name[:14] + "…" + name[-14:]
    host = (parts.hostname or "").removeprefix("www.")
    return f"{name}  ·  {host}"


class SideView(QWebEngineView):
    "QWebEngineView com 'Usar ... no termo' no menu do clique direito."

    useImage = Signal(str, str)  # url da imagem, url da página
    useAudio = Signal(str, str)  # url do áudio, url da página

    def contextMenuEvent(self, event):  # noqa: N802
        menu = self.createStandardContextMenu()
        req = self.lastContextMenuRequest()
        page_url = self.url().toString()
        actions = []
        if req is not None:
            media = req.mediaUrl().toString()
            link = req.linkUrl().toString()
            if req.mediaType() == _MT.MediaTypeImage and media:
                actions.append(("Usar esta imagem no termo", self.useImage, media))
            elif req.mediaType() in (_MT.MediaTypeAudio, _MT.MediaTypeVideo) and media:
                actions.append(("Usar este áudio no termo", self.useAudio, media))
            if link and routing.looks_like_audio_url(link):
                actions.append(
                    ("Usar o áudio deste link no termo", self.useAudio, link)
                )
        if actions:
            # As ações do Lutanki vão para o topo do menu.
            first = menu.actions()[0] if menu.actions() else None
            for label, signal, url in actions:
                action = QAction(label, menu)
                action.triggered.connect(
                    lambda _=False, s=signal, u=url: s.emit(u, page_url)
                )
                menu.insertAction(first, action)
            if first is not None:
                menu.insertSeparator(first)
        menu.popup(event.globalPos())


class AudioRow(QWidget):
    "Um áudio detectado: rótulo, ▶ e 'Usar este'."

    def __init__(self, url, page_url, number, strip):
        super().__init__(strip)
        self.url = url
        self.page_url = page_url
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 1, 4, 1)
        label = QLabel(f"{number}. {audio_label(url)}", self)
        label.setToolTip(url)
        self.play = QToolButton(self)
        self.play.setText("▶")
        self.play.setToolTip("Ouvir de novo")
        self.play.clicked.connect(lambda: strip.playRequested.emit(url))
        self.use = QPushButton("Usar este", self)
        self.use.setToolTip("Usar este áudio na palavra aberta no formulário")
        self.use.clicked.connect(self._use)
        layout.addWidget(label, 1)
        layout.addWidget(self.play)
        layout.addWidget(self.use)
        self._strip = strip

    def _use(self):
        self.set_state("Usando…", enabled=False)
        self._strip.useRequested.emit(self.url, self.page_url)

    def set_state(self, text, enabled=True, tooltip=None):
        "Atualiza o botão 'Usar este' (ex.: '✓ Usado', 'Falhou')."
        self.use.setText(text)
        self.use.setEnabled(enabled)
        if tooltip is not None:
            self.use.setToolTip(tooltip)


class AudioStrip(QFrame):
    "Lista dos áudios detectados na página da aba (oculta se vazia)."

    useRequested = Signal(str, str)
    playRequested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(2, 2, 2, 2)
        self._layout.setSpacing(0)
        header = QHBoxLayout()
        title = QLabel("<b>Áudios detectados</b> (o mais recente no topo)", self)
        clear = QToolButton(self)
        clear.setText("✕")
        clear.setToolTip("Limpar a lista")
        clear.clicked.connect(self.clear)
        header.addWidget(title, 1)
        header.addWidget(clear)
        self._layout.addLayout(header)
        self.rows = []
        self._count = 0
        self.hide()

    def add(self, url, page_url):
        "Acrescenta um áudio (ignora repetidos)."
        if any(r.url == url for r in self.rows):
            return
        self._count += 1
        row = AudioRow(url, page_url, self._count, self)
        self.rows.insert(0, row)
        self._layout.insertWidget(1, row)
        while len(self.rows) > MAX_DETECTED:
            old = self.rows.pop()
            old.setParent(None)
            old.deleteLater()
        self.show()

    def clear(self):
        "Esvazia e esconde a lista."
        for row in self.rows:
            row.setParent(None)
            row.deleteLater()
        self.rows = []
        self._count = 0
        self.hide()

    def set_result(self, url, ok, message):
        "Mostra o resultado de 'Usar este' na linha do áudio."
        for row in self.rows:
            if row.url == url:
                if ok:
                    row.set_state("✓ Usado", enabled=True, tooltip=message)
                else:
                    row.set_state("Falhou", enabled=True, tooltip=message)


class BrowserTab(QWidget):
    "Uma aba: barra de navegação + áudios detectados + QWebEngineView."

    def __init__(self, profile, hint, parent=None):
        super().__init__(parent)
        self.view = SideView(self)
        self.page = SidePage(profile, self.view)
        self.view.setPage(self.page)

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

        self.audio_strip = AudioStrip(self)
        self.audio_strip.playRequested.connect(self.play_audio)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(toolbar)
        layout.addWidget(self.audio_strip)
        layout.addWidget(self.view)

        self._page_key = None
        self.view.urlChanged.connect(self._url_changed)
        self.page.audioDetected.connect(self.audio_strip.add)
        self.view.setHtml(_EMPTY_HTML.format(hint=hint))

    def load(self, url):
        "Carrega uma URL (QUrl)."
        self.view.setUrl(url)

    def play_audio(self, url):
        "Toca o áudio dentro da página (mesmos cookies e Referer do site)."
        self.page.runJavaScript(
            f"new Audio({json.dumps(url)}).play().catch(() => {{}});", 0
        )

    def _url_changed(self, url):
        if url.scheme() in ("http", "https"):
            self.address.setText(url.toString())
        else:
            self.address.clear()
        # Página nova (sem contar a âncora): a lista recomeça.
        key = url.toString().split("#", 1)[0]
        if key != self._page_key:
            self._page_key = key
            self.audio_strip.clear()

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
    useAudio = Signal(str, str)  # url do áudio, url da página
    useImage = Signal(str, str)  # url da imagem, url da página

    def __init__(self, profile, parent=None):
        super().__init__(parent)
        self.setDocumentMode(True)
        self.tabs = {}
        for key, label in _TAB_LABELS.items():
            tab = BrowserTab(profile, _EMPTY_HINTS[key], self)
            tab.audio_strip.useRequested.connect(self.useAudio)
            tab.view.useAudio.connect(self.useAudio)
            tab.view.useImage.connect(self.useImage)
            self.tabs[key] = tab
            self.addTab(tab, label)

    def open(self, url, tab=routing.TAB_DICT):
        "Abre a URL (QUrl) na aba pedida e a mostra."
        target = self.tabs.get(tab, self.tabs[routing.TAB_DICT])
        self.setCurrentWidget(target)
        target.load(url)
        self.opened.emit(tab)

    def audio_result(self, url, ok, message):
        "Resultado de 'Usar este áudio' (atualiza o botão nas listas)."
        for tab in self.tabs.values():
            tab.audio_strip.set_result(url, ok, message)

    def pages(self):
        "Páginas das abas (para liberar antes do perfil)."
        return [t.view.page() for t in self.tabs.values()]
