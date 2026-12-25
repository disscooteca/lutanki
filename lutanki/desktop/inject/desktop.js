// Injetado pelo Lutanki (casca desktop) nas páginas do Lute.
(function () {
  if (window.__lutankiDesktop) {
    return;
  }
  window.__lutankiDesktop = true;
  document.documentElement.classList.add("lutanki-desktop");

  // 1. Dicionários na barra lateral.
  //
  // A navegação do iframe para o dicionário é interceptada no Python e
  // cancelada. O Lute só recarrega um dicionário se "contentLoaded" for falso;
  // como o iframe fica vazio, zeramos essa marca antes de cada carga, para que
  // clicar de novo na aba reabra o dicionário na barra lateral.
  function patchDictButton() {
    if (typeof DictButton === "undefined" || DictButton.prototype.__lutankiPatched) {
      return;
    }
    const originalLoadFrame = DictButton.prototype._load_frame;
    DictButton.prototype._load_frame = function (dicturl, text) {
      // A busca de imagens do Bing é uma página do próprio Lute: continua
      // carregando no iframe e pode ficar em cache.
      const isLuteImageSearch = (dicturl || "").indexOf("www.bing.com/images") !== -1;
      if (!isLuteImageSearch) {
        this.contentLoaded = false;
      }
      return originalLoadFrame.call(this, dicturl, text);
    };
    DictButton.prototype.__lutankiPatched = true;
  }

  // 2. Frase de contexto para o Anki.
  //
  // Ao clicar numa palavra (ou selecionar várias) na leitura, envia a frase
  // ao servidor. Quando o termo for salvo, a frase vira o campo "Frase" do
  // cartão.
  function sentenceText(spans) {
    if (typeof _get_textitems_text === "function") {
      return _get_textitems_text(spans);
    }
    return spans.map((s) => s.textContent).join("");
  }

  function sentenceOf(el) {
    const sid = el.getAttribute("data-sentence-id");
    const pid = el.getAttribute("data-paragraph-id");
    const selector =
      `#thetext span.textitem[data-sentence-id="${sid}"][data-paragraph-id="${pid}"]`;
    return sentenceText(Array.from(document.querySelectorAll(selector)));
  }

  function inputValue(id) {
    const el = document.getElementById(id);
    return el ? el.value : null;
  }

  function captureContext(clicked) {
    const multi = Array.from(document.querySelectorAll("#thetext span.newmultiterm"));
    const els = multi.length > 1 ? multi : [clicked];
    const termText = els.map((e) => e.textContent).join("").trim();
    const sentence = sentenceOf(els[0]).trim();
    if (!termText || !sentence) {
      return;
    }
    fetch("/lutanki/context", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        lang_id: els[0].getAttribute("data-lang-id"),
        text: termText,
        sentence: sentence,
        book_id: inputValue("book_id"),
        page: inputValue("page_num"),
      }),
    }).catch(() => {});
  }

  function watchReading() {
    const thetext = document.getElementById("thetext");
    if (!thetext) {
      return;
    }
    thetext.addEventListener("mouseup", (e) => {
      const word = e.target.closest ? e.target.closest("span.word") : null;
      if (!word) {
        return;
      }
      // Depois do Lute tratar o clique (seleção de várias palavras).
      setTimeout(() => captureContext(word), 0);
    });
  }

  patchDictButton();
  watchReading();
})();
