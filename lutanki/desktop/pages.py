"""
Páginas web (QWebEnginePage) da janela principal e da barra lateral.
"""

import logging
import os

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineScript,
    QWebEngineSettings,
    QWebEngineUrlRequestInfo,
    QWebEngineUrlRequestInterceptor,
)

from lutanki.desktop import routing

log = logging.getLogger(__name__)

_INJECT_DIR = os.path.join(os.path.dirname(__file__), "inject")


def create_profile(datapath, parent):
    """
    Perfil persistente compartilhado pelas páginas: guarda cookies e logins
    dos dicionários entre sessões.
    """
    profile = QWebEngineProfile("lutanki", parent)
    base = os.path.join(datapath, "webengine")
    profile.setPersistentStoragePath(os.path.join(base, "storage"))
    profile.setCachePath(os.path.join(base, "cache"))
    profile.setPersistentCookiesPolicy(
        QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
    )
    settings = profile.settings()
    settings.setAttribute(
        QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, True
    )
    settings.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
    settings.setAttribute(
        QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, True
    )
    return profile


def _inject_script(page, filename):
    "Injeta um JS de inject/ em todos os frames da página, no DocumentReady."
    with open(os.path.join(_INJECT_DIR, filename), "r", encoding="utf-8") as f:
        source = f.read()
    script = QWebEngineScript()
    script.setName(f"lutanki-{filename}")
    script.setSourceCode(source)
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
    script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    script.setRunsOnSubFrames(True)
    page.scripts().insert(script)


class ForwardingPage(QWebEnginePage):
    """
    Página temporária para pedidos de nova janela (window.open, target=_blank).

    Assim que recebe a URL, entrega ao callback e se autodestrói.
    """

    def __init__(self, profile, callback, parent=None):
        super().__init__(profile, parent)
        self._callback = callback
        self._done = False
        self.urlChanged.connect(self._forward)

    def _forward(self, url):
        if self._done or url.isEmpty() or url.toString() == "about:blank":
            return
        self._done = True
        self._callback(url)
        self.deleteLater()


class LutePage(QWebEnginePage):
    """
    Página do Lute. Navegações para sites externos (em qualquer frame) são
    canceladas e enviadas para a barra lateral.
    """

    def __init__(self, profile, base_url, open_external, parent=None):
        """
        open_external(url: QUrl, tab: str) abre a URL na barra lateral.
        """
        super().__init__(profile, parent)
        self._base_url = base_url
        self._open_external = open_external
        _inject_script(self, "desktop.js")

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):  # noqa: N802
        side = routing.side_request(url.toString(), self._base_url)
        if side is not None:
            self._open_external(QUrl(side[0]), side[1])
            return False
        target = routing.classify(url.toString(), self._base_url)
        if target == routing.INTERNAL:
            return super().acceptNavigationRequest(url, nav_type, is_main_frame)
        if target == routing.WEB:
            log.debug("Externo → barra lateral: %s", url.toString())
            self._open_external(url, routing.tab_for(url.toString()))
            return False
        QDesktopServices.openUrl(url)
        return False

    def createWindow(self, _window_type):  # noqa: N802
        def forward(url):
            side = routing.side_request(url.toString(), self._base_url)
            if side is not None:
                self._open_external(QUrl(side[0]), side[1])
            elif routing.classify(url.toString(), self._base_url) == routing.INTERNAL:
                self.setUrl(url)
            else:
                self._open_external(url, routing.tab_for(url.toString()))

        return ForwardingPage(self.profile(), forward, self)


class MediaInterceptor(QWebEngineUrlRequestInterceptor):
    """
    Observa as requisições de uma página e avisa quando uma delas é um áudio
    (tipo "media" ou URL de arquivo de áudio). Não bloqueia nada.
    """

    detected = Signal(str, str)  # url do áudio, url da página

    _MEDIA = QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMedia

    def interceptRequest(self, info):  # noqa: N802
        url = info.requestUrl()
        if url.scheme() not in ("http", "https"):
            return
        url_text = url.toString()
        is_media = info.resourceType() == self._MEDIA
        if not (is_media or routing.looks_like_audio_url(url_text)):
            return
        # Segmentos de vídeo (YouTube etc.) não interessam.
        if "videoplayback" in url_text:
            return
        self.detected.emit(url_text, info.firstPartyUrl().toString())


class SidePage(QWebEnginePage):
    """
    Página de uma aba da barra lateral. Novas janelas abrem na mesma aba.

    Emite audioDetected(url, url da página) para cada áudio que a página
    carregar (ex.: ao clicar em "ouvir" no Forvo ou no Wiktionary).
    """

    audioDetected = Signal(str, str)

    def __init__(self, profile, parent=None):
        super().__init__(profile, parent)
        self._interceptor = MediaInterceptor(self)
        self._interceptor.detected.connect(self.audioDetected)
        self.setUrlRequestInterceptor(self._interceptor)

    def createWindow(self, _window_type):  # noqa: N802
        return ForwardingPage(self.profile(), self.setUrl, self)

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):  # noqa: N802
        scheme = url.scheme().lower()
        if scheme in ("http", "https", "about", "data", "blob", "javascript"):
            return super().acceptNavigationRequest(url, nav_type, is_main_frame)
        QDesktopServices.openUrl(QUrl(url))
        return False
