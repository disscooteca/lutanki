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


def test_side_request():
    "/lutanki/open no próprio Lute pede para abrir um site numa aba."
    base = "http://127.0.0.1:5101"
    url = (
        base + "/lutanki/open?tab=audio&url=https%3A%2F%2Fforvo.com%2Fword%2Fx%2F%23es"
    )
    assert routing.side_request(url, base) == ("https://forvo.com/word/x/#es", "audio")
    assert routing.side_request(base + "/lutanki/open?url=https://a.b/", base) == (
        "https://a.b/",
        "dict",
    )
    assert routing.side_request(base + "/lutanki/open?url=javascript:x", base) is None
    assert (
        routing.side_request("https://outro.site/lutanki/open?url=https://a", base)
        is None
    )
    assert routing.side_request(base + "/read/1", base) is None


def test_looks_like_audio_url():
    "Áudios reconhecidos pela extensão."
    assert routing.looks_like_audio_url("https://audio.forvo.com/mp3/a/b/x_1.mp3")
    assert routing.looks_like_audio_url(
        "https://upload.wikimedia.org/x/Es-hola.OGG?x=1"
    )
    assert not routing.looks_like_audio_url("https://forvo.com/word/hola/")
    assert not routing.looks_like_audio_url("data:audio/mp3;base64,AAAA")
