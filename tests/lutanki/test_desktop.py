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


class _SiteServer:
    """
    Site de pronúncia falso: GET serve páginas e áudios; POST guarda o JSON e
    responde como o servidor do Lute (para a ponte do formulário).
    """

    def __init__(self, pages):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        self.pages = pages
        self.gets = []
        self.posts = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            "GET: páginas/áudios; POST: JSON."

            def do_GET(self):  # noqa: N802
                outer.gets.append(self.path)
                body, ctype = outer.pages.get(self.path.split("?")[0], (None, None))
                if body is None:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):  # noqa: N802
                size = int(self.headers.get("Content-Length", 0))
                outer.posts.append((self.path, json.loads(self.rfile.read(size))))
                body = json.dumps(
                    {"ok": True, "audio": {"url": "/a.mp3", "pending": True}}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        "Para o servidor."
        self.httpd.shutdown()
        self.httpd.server_close()


_MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 400


def test_side_page_detects_audio(qapp, tmp_path):
    "A aba da barra lateral vê os áudios que a página carrega (com e sem extensão)."
    from PySide6.QtCore import QUrl
    from lutanki.desktop.pages import SidePage, create_profile

    page_html = b"""<!DOCTYPE html><html><body>
      <button id="ouvir">ouvir</button>
      <script>
        fetch("/sons/hola.mp3").catch(() => {});
        const a = new Audio("/stream?id=7"); a.preload = "auto"; a.load();
      </script></body></html>"""
    site = _SiteServer(
        {
            "/word/hola/": (page_html, "text/html"),
            "/sons/hola.mp3": (_MP3, "audio/mpeg"),
            "/stream": (_MP3, "audio/mpeg"),
        }
    )
    profile = create_profile(str(tmp_path), None)
    page = SidePage(profile)
    detected = []
    page.audioDetected.connect(lambda url, ref: detected.append((url, ref)))
    page.setUrl(QUrl(site.url + "/word/hola/"))
    try:
        assert _wait_until(qapp, lambda: len({u for u, _ in detected}) >= 2), detected
        urls = {u for u, _ in detected}
        assert site.url + "/sons/hola.mp3" in urls
        assert site.url + "/stream?id=7" in urls
        assert all(ref == site.url + "/word/hola/" for _, ref in detected)
    finally:
        _dispose(page, profile)
        site.stop()


def test_lute_open_request_goes_to_audio_tab(qapp, server, tmp_path):
    "/lutanki/open?tab=audio&url=... (botão de pronúncia) abre o site na aba Áudio."
    from urllib.parse import quote
    from PySide6.QtCore import QUrl
    from lutanki.desktop.pages import LutePage, create_profile

    profile = create_profile(str(tmp_path), None)
    opened = []
    page = LutePage(
        profile, server.url, lambda url, tab: opened.append((url.toString(), tab))
    )
    target = "https://forvo.com/word/hola/#es"
    html = f"""<!DOCTYPE html><html><body>
      <iframe id="f" src="about:blank"></iframe>
      <script>document.getElementById("f").contentWindow.location.href =
        "/lutanki/open?tab=audio&url={quote(target, safe='')}";</script>
    </body></html>"""
    page.setHtml(html, QUrl(server.url + "/"))
    try:
        assert _wait_until(qapp, lambda: opened), opened
        assert opened[0] == (target, "audio")
    finally:
        _dispose(page, profile)


def test_term_bridge_finds_form_in_iframe_and_updates_it(qapp, tmp_path):
    """
    "Usar este": a ponte acha a palavra no formulário (dentro de um iframe),
    manda ao servidor e avisa o formulário.
    """
    from PySide6.QtCore import QUrl
    from lutanki.desktop.pages import LutePage, create_profile
    from lutanki.desktop.termbridge import NO_TERM_MESSAGE, TermBridge

    form_html = b"""<!DOCTYPE html><html><body>
      <div id="lutanki-term-extras"></div>
      <script>
        window.lutankiTermParams = () => ({term_id: null, lang_id: "3", text: "hola"});
        window.lutankiAudioUpdated = (audio, msg) => { window.got = [audio.url, msg]; };
      </script></body></html>"""
    site = _SiteServer(
        {
            "/form": (form_html, "text/html"),
            "/read": (
                b'<!DOCTYPE html><html><body><iframe name="wordframe" src="/form"></iframe></body></html>',
                "text/html",
            ),
            "/empty": (b"<!DOCTYPE html><html><body></body></html>", "text/html"),
        }
    )
    profile = create_profile(str(tmp_path), None)
    page = LutePage(profile, site.url, lambda url, tab: None)
    bridge = TermBridge(page, site.url)
    loaded = []
    page.loadFinished.connect(loaded.append)
    try:
        page.setUrl(QUrl(site.url + "/empty"))
        assert _wait_until(qapp, lambda: loaded)
        results = []
        bridge.use_audio(
            "https://a.exemplo/x.mp3",
            "https://a.exemplo/",
            lambda ok, m: results.append((ok, m)),
        )
        assert _wait_until(qapp, lambda: results)
        assert results[0] == (False, NO_TERM_MESSAGE)

        loaded.clear()
        page.setUrl(QUrl(site.url + "/read"))
        assert _wait_until(qapp, lambda: loaded and "/form" in site.gets)
        qapp.processEvents()
        results.clear()
        bridge.use_audio(
            "https://a.exemplo/x.mp3",
            "https://a.exemplo/",
            lambda ok, m: results.append((ok, m)),
        )
        assert _wait_until(qapp, lambda: results), "sem resposta"
        assert results[0][0] is True
        path, payload = site.posts[-1]
        assert path == "/lutanki/audio/attach_url"
        assert payload == {
            "term_id": None,
            "lang_id": "3",
            "text": "hola",
            "url": "https://a.exemplo/x.mp3",
            "referer": "https://a.exemplo/",
        }

        got = []
        js = "JSON.stringify(window.frames['wordframe'].got || null)"
        assert _wait_until(
            qapp,
            lambda: (page.runJavaScript(js, 0, got.append), got and got[-1] != "null")[
                1
            ],
        ), got
        audio_url, message = json.loads(got[-1])
        assert audio_url == "/a.mp3" and "«hola»" in message
    finally:
        _dispose(page, profile)
        site.stop()


def test_ocr_status_text():
    "Texto do OCR na barra de status."
    from lutanki.desktop.window import ocr_status_text

    class _Job:  # pylint: disable=too-few-public-methods
        def __init__(self, status, done, total):
            self._s = {"status": status, "done": done, "total": total}

        def status_dict(self):
            return self._s

    assert ocr_status_text(None) == ""
    assert ocr_status_text(_Job("queued", 0, 5)) == "OCR: na fila"
    assert ocr_status_text(_Job("running", 2, 5)) == "OCR: 2/5 páginas"
