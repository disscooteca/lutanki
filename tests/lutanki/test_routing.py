"""
Roteamento das navegações da casca desktop.
"""

import pytest

from lutanki.desktop import routing

BASE = "http://127.0.0.1:5101"


@pytest.mark.parametrize(
    "url,expected",
    [
        ("http://127.0.0.1:5101/read/1", routing.INTERNAL),
        ("http://localhost:5101/term/sentences/1/x", routing.INTERNAL),
        ("/bing/search/1/x/y", routing.INTERNAL),
        ("about:blank", routing.INTERNAL),
        ("data:text/html,oi", routing.INTERNAL),
        ("javascript:void(0)", routing.INTERNAL),
        ("http://127.0.0.1:5001/", routing.WEB),  # outro servidor local
        ("https://www.wordreference.com/es/en/translation.asp?spen=hola", routing.WEB),
        ("http://dict.naver.com/", routing.WEB),
        ("mailto:alguem@exemplo.com", routing.SYSTEM),
    ],
)
def test_classify(url, expected):
    "Páginas do Lute ficam; sites externos vão para a barra lateral."
    assert routing.classify(url, BASE) == expected


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://www.bing.com/images/search?q=gato", routing.TAB_IMAGE),
        ("https://www.google.com/search?q=gato&tbm=isch", routing.TAB_IMAGE),
        ("https://www.google.com/search?q=gato&udm=2", routing.TAB_IMAGE),
        ("https://www.google.com/search?q=gato", routing.TAB_DICT),
        ("https://forvo.com/word/hola/#es", routing.TAB_AUDIO),
        ("https://en.wiktionary.org/wiki/hola", routing.TAB_DICT),
    ],
)
def test_tab_for(url, expected):
    "Escolha da aba da barra lateral."
    assert routing.tab_for(url) == expected
