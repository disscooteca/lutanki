"""
Ponte entre a barra lateral e o formulário do termo aberto no Lute.

"Usar este áudio/imagem" na barra lateral:
1. pergunta à página do Lute qual palavra está aberta no formulário (o
   formulário fica num iframe; o bloco lutanki/term_extras.html expõe
   window.lutankiTermParams);
2. pede ao servidor para baixar e ligar o áudio (ou baixar a imagem), numa
   thread para não travar a janela;
3. avisa o formulário (window.lutankiAudioUpdated / lutankiImageSelected), que
   atualiza o player ou a imagem sem recarregar.

Sem QWebChannel: o formulário é do mesmo domínio, então runJavaScript na
página principal alcança os iframes.
"""

import json
import logging
import threading
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, Signal

log = logging.getLogger(__name__)

NO_TERM_MESSAGE = (
    "Abra uma palavra (clique nela no texto) antes de escolher o áudio ou a imagem."
)

# Procura, na página e nos iframes, o formulário com o bloco do Lutanki.
_FIND_FORM_JS = """
function lutankiFindForm(win) {
  try {
    if (win.lutankiTermParams && win.document.getElementById("lutanki-term-extras")) {
      return win;
    }
  } catch (e) {
    return null;
  }
  for (let i = 0; i < win.frames.length; i++) {
    const found = lutankiFindForm(win.frames[i]);
    if (found) {
      return found;
    }
  }
  return null;
}
"""

CURRENT_TERM_JS = (
    "(function () {"
    + _FIND_FORM_JS
    + "const w = lutankiFindForm(window);"
    + 'return w ? JSON.stringify(w.lutankiTermParams()) : "";'
    + "})()"
)


def call_in_form_js(func, args):
    "JS que chama window.<func>(...args) no formulário, se ele estiver aberto."
    return (
        "(function () {"
        + _FIND_FORM_JS
        + "const w = lutankiFindForm(window);"
        + f"if (w && typeof w.{func} === 'function') {{"
        + f"w.{func}.apply(null, {json.dumps(args)}); return true; }}"
        + "return false;"
        + "})()"
    )


class TermBridge(QObject):
    "Liga áudios e imagens da barra lateral à palavra aberta no formulário."

    _finished = Signal(object, object)  # callback, resultado

    def __init__(self, lute_page, base_url, parent=None):
        super().__init__(parent)
        self._page = lute_page
        self._base_url = base_url
        self._finished.connect(lambda callback, result: callback(result))

    # Blocos básicos -------------------------------------------------------

    def current_term(self, callback):
        "callback({'term_id', 'lang_id', 'text'} ou None)."

        def parse(result):
            try:
                callback(json.loads(result) if result else None)
            except (TypeError, ValueError):
                callback(None)

        self._page.runJavaScript(CURRENT_TERM_JS, 0, parse)

    def post_json(self, path, payload, callback):
        "POST JSON ao servidor do Lute numa thread; callback(dict) na thread da GUI."

        def work():
            try:
                req = urllib.request.Request(
                    self._base_url + path,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=90) as resp:
                    result = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as ex:
                try:
                    result = json.loads(ex.read().decode("utf-8"))
                except ValueError:
                    result = {"ok": False, "message": f"Erro HTTP {ex.code}."}
            except Exception as ex:  # pylint: disable=broad-exception-caught
                log.exception("Falha no POST %s", path)
                result = {"ok": False, "message": str(ex)}
            self._finished.emit(callback, result)

        threading.Thread(target=work, daemon=True).start()

    def call_in_form(self, func, *args):
        "Chama uma função do bloco do Lutanki no formulário aberto."
        self._page.runJavaScript(call_in_form_js(func, list(args)), 0)

    # Ações ---------------------------------------------------------------------

    def use_audio(self, url, referer, on_result):
        "Liga o áudio à palavra aberta. on_result(ok, mensagem)."

        def with_term(term):
            if not term:
                on_result(False, NO_TERM_MESSAGE)
                return

            def done(result):
                if not result.get("ok"):
                    message = result.get("message") or "Falhou."
                    self.call_in_form("lutankiShowMessage", message, False)
                    on_result(False, message)
                    return
                audio = result.get("audio") or {}
                message = f"Áudio ligado a «{term.get('text', '')}»."
                if audio.get("pending"):
                    message += " Ele vai junto quando você salvar a palavra."
                self.call_in_form("lutankiAudioUpdated", audio, message)
                on_result(True, message)

            payload = dict(term, url=url, referer=referer)
            self.post_json("/lutanki/audio/attach_url", payload, done)

        self.current_term(with_term)

    def use_image(self, url, referer, on_result):
        "Põe a imagem no formulário da palavra aberta. on_result(ok, mensagem)."

        def with_term(term):
            if not term:
                on_result(False, NO_TERM_MESSAGE)
                return

            def done(result):
                if not result.get("ok"):
                    message = result.get("message") or "Falhou."
                    self.call_in_form("lutankiShowMessage", message, False)
                    on_result(False, message)
                    return
                self.call_in_form(
                    "lutankiImageSelected", result["filename"], result["url"]
                )
                on_result(
                    True,
                    f"Imagem escolhida para «{term.get('text', '')}»: salve a palavra.",
                )

            payload = {"lang_id": term.get("lang_id"), "url": url, "referer": referer}
            self.post_json("/lutanki/image/attach_url", payload, done)

        self.current_term(with_term)
