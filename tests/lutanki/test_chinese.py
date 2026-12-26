"""
Chinês (fase 5): escrita simplificada/tradicional, segmentação corrigível e
tons no cartão do Anki.

Precisa do plugin lute-mandarin instalado (pip install -e plugins/lute-mandarin).
"""

import importlib.util
import io
import os
import re
import shutil
import time

import pytest

from lute.db import db
from lute.models.book import Book as DBBook
from lute.models.term import Term
from lutanki import chinese, settings as lsettings
from lutanki.anki import notetype
from lutanki.anki.worker import AnkiSync
from tests.conftest import _get_test_language
from tests.lutanki.fake_anki import FakeAnkiServer

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("lute_mandarin_parser") is None,
    reason="plugin lute-mandarin não instalado",
)


@pytest.fixture(name="mandarin")
def fixture_mandarin(app_context):  # pylint: disable=unused-argument
    return _get_test_language("Mandarin Chinese")


@pytest.fixture(name="seg")
def fixture_seg(app_context):  # pylint: disable=unused-argument
    "Listas de segmentação do plugin, restauradas no fim do teste."
    data_dir = chinese.mandarin_data_dir()
    seg = chinese.Segmentation(data_dir)
    backups = {}
    for path in (seg.user_words_path, seg.split_rules_path):
        backups[path] = path + ".bak-teste"
        if os.path.exists(path):
            shutil.copy(path, backups[path])
    seg.save([], [])
    yield seg
    for path, bak in backups.items():
        if os.path.exists(bak):
            os.replace(bak, path)
        elif os.path.exists(path):
            os.remove(path)


def _tokens(language, text_):
    return [
        t.token for t in language.parser.get_parsed_tokens(text_, language) if t.is_word
    ]


def _set_script(language, script):
    lsettings.save_language_settings(
        db.session,
        lsettings.LanguageSettings(language.id, language.name, script=script),
    )
    db.session.commit()


# Escrita --------------------------------------------------------------


def test_convert_text():
    "Conversões do opencc (só caracteres)."
    assert chinese.convert_text("头发后面", "t") == "頭髮後面"
    assert chinese.convert_text("頭髮後面", "s") == "头发后面"
    assert chinese.convert_text("头发", "") == "头发"
    assert chinese.convert_text("台湾", "tw") == "臺灣"


def test_is_chinese(mandarin, classical_chinese, spanish):
    "Línguas chinesas pelo parser."
    assert chinese.is_chinese(mandarin) and chinese.uses_mandarin_parser(mandarin)
    assert chinese.is_chinese(classical_chinese)
    assert not chinese.uses_mandarin_parser(classical_chinese)
    assert not chinese.is_chinese(spanish)


def test_settings_script_and_ocr_default(client, mandarin, spanish):
    "Coluna Escrita só no chinês; tradicional muda o OCR padrão para chi_tra."
    page = client.get("/lutanki/settings").data.decode()
    assert f'name="lang_{mandarin.id}_script"' in page
    assert f'name="lang_{spanish.id}_script"' not in page
    assert 'placeholder="chi_sim"' in page

    client.post(
        "/lutanki/settings",
        data={f"lang_{mandarin.id}_script": "tw", f"lang_{mandarin.id}_min": "1"},
    )
    db.session.expire_all()
    ls = lsettings.get_language_settings(db.session, mandarin)
    assert (ls.script, ls.ocr_lang) == ("tw", "chi_tra")

    client.post("/lutanki/settings", data={f"lang_{mandarin.id}_script": "xx"})
    db.session.expire_all()
    assert lsettings.get_language_settings(db.session, mandarin).script == ""


def _new_book(client, language, title, text_):
    resp = client.post(
        "/book/new",
        data={
            "language_id": str(language.id),
            "title": title,
            "text": text_,
            "book_tags": "",
            "threshold_page_tokens": "250",
            "split_by": "paragraphs",
        },
    )
    assert resp.status_code == 302, resp.data.decode()[:300]
    book_id = int(resp.headers["Location"].split("/")[2])
    db.session.expire_all()
    return db.session.get(DBBook, book_id)


def test_import_converts_to_configured_script(client, mandarin, spanish):
    "Livro importado vira a escrita da língua; outras línguas não mudam."
    _set_script(mandarin, "s")
    book = _new_book(client, mandarin, "Tradicional", "我的頭髮很長。後來他學習中文。")
    assert book.texts[0].text == "我的头发很长。后来他学习中文。"

    _set_script(mandarin, "")
    book = _new_book(client, mandarin, "Sem conversão", "頭髮")
    assert book.texts[0].text == "頭髮"

    book = _new_book(client, spanish, "Espanhol", "Hola, ¿qué tal?")
    assert book.texts[0].text == "Hola, ¿qué tal?"


def test_import_from_file_is_converted(client, mandarin):
    "Arquivo .txt também passa pela conversão."
    _set_script(mandarin, "t")
    resp = client.post(
        "/book/new",
        data={
            "language_id": str(mandarin.id),
            "title": "Arquivo",
            "textfile": (io.BytesIO("我学习中文。".encode()), "a.txt"),
            "book_tags": "",
            "threshold_page_tokens": "250",
            "split_by": "paragraphs",
        },
        content_type="multipart/form-data",
    )
    book_id = int(resp.headers["Location"].split("/")[2])
    db.session.expire_all()
    assert db.session.get(DBBook, book_id).texts[0].text == "我學習中文。"
    _set_script(mandarin, "")


# Segmentação ----------------------------------------------------------


def test_join_and_split_change_parsing(client, mandarin, seg):
    "Juntar sempre / separar mudam a segmentação na próxima leitura."
    sentence = "我在清华大学学习中文。"
    before = _tokens(mandarin, sentence)
    assert "学习" in before and "中文" in before and "清华大学" in before

    resp = client.post("/lutanki/zh/join", json={"text": "学习\u200b中文"})
    assert resp.get_json()["ok"], resp.get_json()
    assert seg.user_words() == ["学习中文"]
    time.sleep(0.01)
    assert "学习中文" in _tokens(mandarin, sentence)

    resp = client.post("/lutanki/zh/split", json={"text": "清华大学", "parts": "清华，大学"})
    assert resp.get_json()["ok"], resp.get_json()
    tokens = _tokens(mandarin, sentence)
    assert "清华" in tokens and "大学" in tokens and "清华大学" not in tokens

    # Separar o que estava em "juntar" tira da lista de juntar.
    resp = client.post("/lutanki/zh/split", json={"text": "学习中文", "parts": "学习,中文"})
    assert resp.get_json()["ok"]
    assert seg.user_words() == []
    time.sleep(0.01)
    assert "学习中文" not in _tokens(mandarin, sentence)

    # E juntar tira a regra de separar.
    client.post("/lutanki/zh/join", json={"text": "清华大学"})
    assert ["清华", "大学"] not in seg.split_rules()


def test_join_split_validation(client, seg):  # pylint: disable=unused-argument
    "Entradas inválidas são recusadas com mensagem."
    for path, body in (
        ("/lutanki/zh/join", {"text": "hola"}),
        ("/lutanki/zh/join", {"text": "学"}),
        ("/lutanki/zh/split", {"text": "学习", "parts": "学,学"}),
        ("/lutanki/zh/split", {"text": "学习", "parts": "学习"}),
    ):
        data = client.post(path, json=body).get_json()
        assert data["ok"] is False and data["message"]


def test_zh_page_edit_lists(client, mandarin, seg):  # pylint: disable=unused-argument
    "A página mostra e grava as duas listas; linhas ruins são avisadas."
    page = client.get("/lutanki/zh").data.decode()
    assert "Sempre juntar" in page and "Mandarin Chinese" in page

    resp = client.post(
        "/lutanki/zh",
        data={"words": "学习中文\nhello\n# comentário\n", "rules": "清华,大学\n学习中文,x\n"},
        follow_redirects=True,
    )
    page = resp.data.decode()
    assert "Linhas ignoradas" in page and "hello" in page
    assert seg.user_words() == ["学习中文"]
    assert seg.split_rules() == [["清华", "大学"]]


def test_term_form_buttons(
    client, mandarin, spanish, seg
):  # pylint: disable=unused-argument
    "Termo de várias palavras: Juntar sempre; palavra só: Separar…; espanhol: nada."
    page = client.get(f"/read/termform/{mandarin.id}/学习中文").data.decode()
    assert "Juntar sempre «学习中文»" in page
    page = client.get(f"/read/termform/{mandarin.id}/学习").data.decode()
    assert 'id="lutanki-zh-split"' in page and 'data-word="学习"' in page
    assert "Juntar sempre" not in page
    page = client.get(f"/read/termform/{spanish.id}/gato").data.decode()
    assert 'id="lutanki-zh-' not in page


def test_reading_ignores_zws(mandarin):
    "O pinyin de um termo de várias palavras não leva o espaço invisível."
    assert mandarin.parser.get_reading("学习\u200b中文") == "xué xí zhōng wén"


# Tons -----------------------------------------------------------------


def test_tones():
    "Tom pelo acento, pelo número e neutro."
    assert [
        chinese.syllable_tone(s) for s in ("mā", "má", "mǎ", "mà", "ma", "lǜ", "hao3")
    ] == [
        1,
        2,
        3,
        4,
        5,
        4,
        3,
    ]
    assert chinese.syllable_tone("xuéxí") is None
    assert chinese.syllable_tone("，") is None
    assert chinese.color_reading("nǐ hǎo") == (
        '<span class="tom3">nǐ</span> <span class="tom3">hǎo</span>'
    )
    assert chinese.color_hanzi("我的书!") == (
        '<span class="tom3">我</span><span class="tom5">的</span>'
        '<span class="tom1">书</span>!'
    )
    assert chinese.color_hanzi("<b>") == "&lt;b&gt;"


def test_anki_note_has_tone_colors(
    empty_db, app, mandarin
):  # pylint: disable=unused-argument
    "Nota de termo chinês: Termo e Leitura coloridos; CSS dos tons no tipo de nota."
    server = FakeAnkiServer().start()
    try:
        state = server.state
        # Tipo de nota antigo, sem as cores: o CSS é acrescentado, não trocado.
        state.models[notetype.MODEL_NAME] = list(notetype.FIELDS)
        state.styles[notetype.MODEL_NAME] = ".card { color: pink; }"
        lsettings.set_setting(db.session, "ankiconnect_url", server.url)
        db.session.commit()

        t = Term(mandarin, "你好")
        t.translation = "olá"
        t.status = 1
        db.session.add(t)
        db.session.commit()
        assert t.romanization == "nǐ hǎo"

        sync = AnkiSync(app.config["DATAPATH"], clock=lambda: time.time() + 100)
        assert sync.run_once() == "online"
        note = state.notes_by_key()[f"lt{t.id}"]
        assert note["fields"]["Termo"] == (
            '<span class="tom3">你</span><span class="tom3">好</span>'
        )
        assert note["fields"]["Leitura"].startswith('<span class="tom3">nǐ</span>')
        css = state.styles[notetype.MODEL_NAME]
        assert css.startswith(".card { color: pink; }")
        assert css.count(notetype.TONE_CSS_MARKER) == 1
        assert re.search(r"\.tom4 \{ color: #1565c0", css)

        # Na próxima preparação, o CSS não é duplicado.
        notetype.ensure_model(_client(server))
        assert state.styles[notetype.MODEL_NAME].count(notetype.TONE_CSS_MARKER) == 1
    finally:
        server.stop()


def _client(server):
    from lutanki.anki.client import (  # pylint: disable=import-outside-toplevel
        AnkiConnectClient,
    )

    return AnkiConnectClient(server.url)
