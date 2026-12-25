"""
Janela principal: leitor do Lute à esquerda, barra lateral à direita.
"""

from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QLabel, QMainWindow, QSplitter

from lute import __version__ as lute_version
from lutanki import __version__ as lutanki_version
from lutanki.desktop.pages import LutePage
from lutanki.desktop.sidepanel import SidePanel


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

    # Janela --------------------------------------------------------------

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
