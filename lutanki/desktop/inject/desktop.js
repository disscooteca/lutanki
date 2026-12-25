// Injetado pelo Lutanki (casca desktop) nas páginas do Lute.
//
// Os dicionários externos abrem na barra lateral: a navegação do iframe é
// interceptada no Python e cancelada. O Lute só recarrega um dicionário se
// "contentLoaded" for falso; como o iframe fica vazio, zeramos essa marca
// antes de cada carga, para que clicar de novo na aba reabra o dicionário na
// barra lateral.
(function () {
  if (window.__lutankiDesktop) {
    return;
  }
  window.__lutankiDesktop = true;
  document.documentElement.classList.add("lutanki-desktop");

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
})();
