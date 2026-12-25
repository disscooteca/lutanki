"""
Testes da casca desktop com o QtWebEngine de verdade, sem janela na tela
(plataforma "offscreen"). Pulados se o PySide6 não estiver instalado.
"""

import json
import os
import urllib.request

import pytest

pytest.importorskip("PySide6.QtWebEngineWidgets")

# pylint: disable=wrong-import-position,import-outside-toplevel
from lute.config.app_config import AppConfig
from lutanki.desktop.server import start_server


@pytest.fixture(name="qapp", scope="module")
def fixture_qapp():
    "QApplication única para o módulo."
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
    from PySide6 import QtWebEngineWidgets  # noqa: F401 pylint: disable=unused-import
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(name="server", scope="module")
def fixture_server():
    "Servidor do Lute com a configuração de testes, numa porta livre."
    srv = start_server(AppConfig.default_config_filename(), port=0, anki_worker=False)
    yield srv
    srv.stop()


def _wait_until(qapp, predicate, timeout_ms=10000):
    "Processa eventos do Qt até a condição valer ou o tempo acabar."
    from PySide6.QtCore import QDeadlineTimer, QEventLoop

    deadline = QDeadlineTimer(timeout_ms)
    while not predicate() and not deadline.hasExpired():
        qapp.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
    return predicate()


def _dispose(page, profile):
    "Apaga a página antes do perfil, como o QtWebEngine exige."
    from shiboken6 import delete

    delete(page)
    delete(profile)


def test_server_serves_lute(server):
    "O servidor em thread responde."
    with urllib.request.urlopen(server.url + "/", timeout=10) as resp:
        assert resp.status == 200


def test_external_iframe_and_popup_go_to_side_panel(qapp, server, tmp_path):
    """
    Um iframe e um window.open para sites externos não carregam na página do
    Lute: são entregues à barra lateral.
    """
    from PySide6.QtCore import QUrl
    from lutanki.desktop.pages import LutePage, create_profile

    profile = create_profile(str(tmp_path), None)
    opened = []
    page = LutePage(
        profile, server.url, lambda url, tab: opened.append((url.toString(), tab))
    )

    html = """<!DOCTYPE html><html><body>
      <iframe src="https://dicionario.exemplo/buscar?q=hola"></iframe>
      <script>window.open("https://www.bing.com/images/search?q=gato", "dictwin");</script>
    </body></html>"""
    page.setHtml(html, QUrl(server.url + "/"))

    assert _wait_until(qapp, lambda: len(opened) >= 2), f"abertos: {opened}"
    assert ("https://dicionario.exemplo/buscar?q=hola", "dict") in opened
    assert ("https://www.bing.com/images/search?q=gato", "image") in opened

    _dispose(page, profile)


def test_desktop_js_patches_dict_button(qapp, server, tmp_path):
    "O script injetado zera contentLoaded para reabrir dicionários na barra lateral."
    from PySide6.QtCore import QUrl
    from lutanki.desktop.pages import LutePage, create_profile

    profile = create_profile(str(tmp_path), None)
    page = LutePage(profile, server.url, lambda url, tab: None)
    loaded = []
    page.loadFinished.connect(loaded.append)

    html = """<!DOCTYPE html><html><body><script>
      class DictButton { _load_frame(u, t) {
        if (this.contentLoaded) return;
        this.calls = (this.calls || 0) + 1; this.contentLoaded = true; } }
    </script></body></html>"""
    page.setHtml(html, QUrl(server.url + "/"))
    assert _wait_until(qapp, lambda: loaded)

    result = []
    js = """(function () {
      const b = new DictButton();
      b._load_frame("https://x.exemplo/[LUTE]", "a");
      b._load_frame("https://x.exemplo/[LUTE]", "a");
      return JSON.stringify([DictButton.prototype.__lutankiPatched === true, b.calls,
              document.documentElement.classList.contains("lutanki-desktop")]);
    })()"""
    page.runJavaScript(js, 0, result.append)
    assert _wait_until(qapp, lambda: result)
    assert json.loads(result[0]) == [True, 2, True]

    _dispose(page, profile)
