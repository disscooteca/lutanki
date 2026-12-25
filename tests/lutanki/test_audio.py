"""
Áudio da pronúncia (fase 3): arquivos, rotas, palavra ainda não salva, voz
sintética, imagem da barra lateral e envio ao Anki.
"""

import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import text

from lute.db import db
from lute.models.language import LanguageDictionary
from lute.models.term import Term
from lutanki import settings as lsettings
from lutanki.anki.worker import AnkiSync
from lutanki.audio import store
from tests.lutanki.fake_anki import FakeAnkiServer

MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 200
MP3_B = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x01" * 200
OGG = b"OggS" + b"\x00" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class FileServer:
    "Servidor HTTP mínimo: caminho -> (bytes, content-type). Guarda os cabeçalhos."

    def __init__(self, files):
        self.files = files
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            "Serve os arquivos."

            def do_GET(self):  # noqa: N802
                outer.requests.append((self.path, dict(self.headers)))
                path = self.path.split("?")[0]
                if path not in outer.files:
                    self.send_error(404)
                    return
                body, ctype = outer.files[path]
                self.send_response(200)
                self.send_header("Content-Type", ctype)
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


@pytest.fixture(name="files")
def fixture_files():
    "Servidor com um mp3, um ogg sem extensão, uma página e uma imagem."
    server = FileServer(
        {
            "/hola.mp3": (MP3, "audio/mpeg"),
            "/hola2.mp3": (MP3_B, "audio/mpeg"),
            "/stream": (OGG, "application/octet-stream"),
            "/page.html": (b"<html>not audio</html>", "text/html"),
            "/gato.png": (PNG, "image/png"),
        }
    )
    yield server
    server.stop()


def _add_term(lang, text_, status=1):
    t = Term(lang, text_)
    t.status = status
    db.session.add(t)
    db.session.commit()
    return t


def _term_audio(term_id):
    return db.session.execute(
        text("SELECT TaFile, TaSource FROM lutanki_term_audio WHERE TaWoID = :id"),
        {"id": term_id},
    ).fetchone()


def _queue_ids():
    return [
        r[0] for r in db.session.execute(text("SELECT SqWoID FROM lutanki_sync_queue"))
    ]


# Arquivos -------------------------------------------------------------------


def test_guess_extension():
    "O tipo do áudio vem do conteúdo; páginas HTML são recusadas."
    assert store.guess_extension(MP3) == ".mp3"
    assert store.guess_extension(OGG, "application/octet-stream") == ".ogg"
    assert store.guess_extension(b"RIFF\x00\x00\x00\x00WAVEfmt ") == ".wav"
    assert store.guess_extension(b"<html>", "text/html", "https://x/a.mp3") is None
    assert store.guess_extension(b"????", "audio/mpeg") == ".mp3"
    assert store.guess_extension(b"????", "", "https://x/som.ogg?v=2") == ".ogg"
    assert store.guess_extension(b"????", "image/png") is None


def test_save_audio_names_by_content(tmp_path):
    "O nome do arquivo vem do conteúdo: o mesmo áudio não é gravado duas vezes."
    a = store.save_audio(str(tmp_path), 3, MP3)
    b = store.save_audio(str(tmp_path), 3, MP3)
    assert a == b and a.endswith(".mp3")
    assert os.path.isfile(store.audio_path(str(tmp_path), 3, a))
    with pytest.raises(store.AudioError):
        store.save_audio(str(tmp_path), 3, b"<html></html>", "text/html")
    with pytest.raises(store.AudioError):
        store.audio_path(str(tmp_path), 3, "../../etc/passwd")


# Rotas ------------------------------------------------------------------------


def test_attach_url_links_saved_term_and_enqueues(
    empty_db, spanish, client, files
):  # pylint: disable=unused-argument
    "Usar um áudio da barra lateral num termo salvo: baixa, liga e põe na fila."
    t = _add_term(spanish, "hola")
    db.session.execute(text("DELETE FROM lutanki_sync_queue"))
    db.session.commit()

    resp = client.post(
        "/lutanki/audio/attach_url",
        json={
            "term_id": t.id,
            "url": files.url + "/hola.mp3",
            "referer": "https://forvo.com/word/hola/",
        },
    )
    data = resp.get_json()
    assert data["ok"], data
    assert data["audio"]["url"].startswith(f"/lutanki/audio/file/{spanish.id}/")
    assert files.requests[-1][1].get("Referer") == "https://forvo.com/word/hola/"

    row = _term_audio(t.id)
    assert row[0].endswith(".mp3") and row[1] == files.url + "/hola.mp3"
    assert _queue_ids() == [t.id]

    served = client.get(data["audio"]["url"])
    assert served.status_code == 200 and served.data == MP3
    assert client.get(f"/lutanki/audio/file/{spanish.id}/x.mp3").status_code == 404

    # Trocar o áudio substitui o anterior.
    client.post(
        "/lutanki/audio/attach_url",
        json={"term_id": t.id, "url": files.url + "/stream"},
    )
    assert _term_audio(t.id)[0].endswith(".ogg")


def test_attach_url_finds_saved_term_by_text(
    empty_db, spanish, client, files
):  # pylint: disable=unused-argument
    "Sem ID, mas com texto de um termo já salvo: liga ao termo."
    t = _add_term(spanish, "Hola")
    resp = client.post(
        "/lutanki/audio/attach_url",
        json={"lang_id": spanish.id, "text": "hola", "url": files.url + "/hola.mp3"},
    )
    assert resp.get_json()["ok"]
    assert _term_audio(t.id) is not None


def test_pending_audio_goes_to_term_when_saved(
    empty_db, spanish, client, files
):  # pylint: disable=unused-argument
    "Palavra nova (formulário sem ID): o áudio espera e vai para o termo ao salvar."
    resp = client.post(
        "/lutanki/audio/attach_url",
        json={"lang_id": spanish.id, "text": "Perro", "url": files.url + "/hola.mp3"},
    )
    data = resp.get_json()
    assert data["ok"] and data["audio"]["pending"] is True

    got = client.get(f"/lutanki/audio/term?lang_id={spanish.id}&text=perro").get_json()
    assert got["audio"]["file"] == data["audio"]["file"]

    t = _add_term(spanish, "perro")
    assert _term_audio(t.id)[0] == data["audio"]["file"]
    pending = db.session.execute(
        text("SELECT COUNT(*) FROM lutanki_pending_audio")
    ).scalar()
    assert pending == 0


def test_attach_url_rejects_non_audio(
    empty_db, spanish, client, files
):  # pylint: disable=unused-argument
    "Uma página HTML não vira áudio; a mensagem explica."
    t = _add_term(spanish, "hola")
    resp = client.post(
        "/lutanki/audio/attach_url",
        json={"term_id": t.id, "url": files.url + "/page.html"},
    )
    assert resp.status_code == 400
    assert "não parece ser um áudio" in resp.get_json()["message"]
    resp = client.post(
        "/lutanki/audio/attach_url",
        json={"term_id": t.id, "url": files.url + "/nada.mp3"},
    )
    assert "HTTP 404" in resp.get_json()["message"]
    assert client.post("/lutanki/audio/attach_url", json={}).status_code == 400
    assert _term_audio(t.id) is None


def test_upload_and_remove(
    empty_db, spanish, client
):  # pylint: disable=unused-argument
    "Enviar um arquivo do computador e depois remover."
    import io  # pylint: disable=import-outside-toplevel

    t = _add_term(spanish, "hola")
    resp = client.post(
        "/lutanki/audio/upload",
        data={"term_id": str(t.id), "file": (io.BytesIO(OGG), "hola.ogg")},
        content_type="multipart/form-data",
    )
    assert resp.get_json()["ok"]
    assert _term_audio(t.id)[1] == "upload"

    db.session.execute(text("DELETE FROM lutanki_sync_queue"))
    db.session.commit()
    assert client.post("/lutanki/audio/remove", json={"term_id": t.id}).get_json()["ok"]
    assert _term_audio(t.id) is None
    assert _queue_ids() == [t.id]


def test_tts_uses_language_voice(
    empty_db, spanish, client, monkeypatch
):  # pylint: disable=unused-argument
    "Gerar voz: usa a voz padrão da língua (ou a escolhida) e liga o mp3."
    calls = []

    def fake_synthesize(words, voice):
        calls.append((words, voice))
        return MP3

    monkeypatch.setattr("lutanki.audio.tts.synthesize", fake_synthesize)
    t = _add_term(spanish, "buenos días")
    resp = client.post("/lutanki/audio/tts", json={"term_id": t.id})
    assert resp.get_json()["ok"], resp.get_json()
    assert calls == [("buenos días", "es-ES-ElviraNeural")]
    assert _term_audio(t.id)[1] == "tts:es-ES-ElviraNeural"

    ls = lsettings.get_language_settings(db.session, spanish)
    lsettings.save_language_settings(
        db.session,
        lsettings.LanguageSettings(
            ls.language_id, ls.language_name, tts_voice_override="es-MX-DaliaNeural"
        ),
    )
    db.session.commit()
    client.post("/lutanki/audio/tts", json={"lang_id": spanish.id, "text": "nuevo"})
    assert calls[-1] == ("nuevo", "es-MX-DaliaNeural")


def test_term_form_shows_audio_block(
    empty_db, spanish, client
):  # pylint: disable=unused-argument
    "O formulário do termo tem o bloco de áudio, com o Forvo como padrão."
    resp = client.get(f"/read/termform/{spanish.id}/gato")
    assert resp.status_code == 200
    html = resp.data.decode()
    assert 'id="lutanki-term-extras"' in html
    assert f'data-lang-id="{spanish.id}"' in html
    assert 'data-url="https://forvo.com/word/[LUTE]/#es"' in html
    assert "sem áudio" in html


def test_audio_sites_come_from_audio_dictionaries(
    empty_db, spanish, client
):  # pylint: disable=unused-argument
    "Dicionários marcados como Audio viram os botões de pronúncia."
    d = LanguageDictionary()
    d.usefor = "audio"
    d.dicttype = "popuphtml"
    d.dicturi = "https://es.wiktionary.org/wiki/[LUTE]"
    d.is_active = True
    d.sort_order = 99
    spanish.dictionaries.append(d)
    db.session.add(spanish)
    db.session.commit()

    t = _add_term(spanish, "gato")
    html = client.get(f"/read/edit_term/{t.id}").data.decode()
    assert ">Wiktionary</button>" in html
    assert "forvo.com" not in html
    # O Lute não usa dicionários de áudio nas abas de dicionário.
    assert all(x["url"] != d.dicturi for x in spanish.active_dict_uris("terms"))


def test_image_attach_url(
    empty_db, spanish, client, files, app
):  # pylint: disable=unused-argument
    "Usar esta imagem: baixa para userimages/<língua>/ e devolve o nome."
    resp = client.post(
        "/lutanki/image/attach_url",
        json={"lang_id": spanish.id, "url": files.url + "/gato.png"},
    )
    data = resp.get_json()
    assert data["ok"], data
    assert data["filename"].endswith(".png")
    path = os.path.join(
        app.config["DATAPATH"], "userimages", str(spanish.id), data["filename"]
    )
    with open(path, "rb") as f:
        assert f.read() == PNG
    resp = client.post(
        "/lutanki/image/attach_url",
        json={"lang_id": spanish.id, "url": files.url + "/page.html"},
    )
    assert resp.status_code == 400


def test_open_route_redirects_in_browser(client):
    "Fora do app desktop, /lutanki/open só redireciona para o site."
    resp = client.get(
        "/lutanki/open?tab=audio&url=https%3A%2F%2Fforvo.com%2Fword%2Fx%2F"
    )
    assert resp.status_code == 302
    assert resp.headers["Location"] == "https://forvo.com/word/x/"
    assert client.get("/lutanki/open?url=javascript:alert(1)").status_code == 400


# Anki -----------------------------------------------------------------------------


def test_audio_is_sent_to_anki(
    empty_db, spanish, client, files, app
):  # pylint: disable=unused-argument
    "O áudio vai para a mídia do Anki e para o campo Audio; trocar reenvia."
    server = FakeAnkiServer().start()
    try:
        lsettings.set_setting(db.session, "ankiconnect_url", server.url)
        db.session.commit()
        now = [time.time() + 100]
        sync = AnkiSync(app.config["DATAPATH"], clock=lambda: now[0])

        t = _add_term(spanish, "hola")
        client.post(
            "/lutanki/audio/attach_url",
            json={"term_id": t.id, "url": files.url + "/hola.mp3"},
        )
        sync.run_once()
        anki = server.state
        filename = _term_audio(t.id)[0]
        assert list(anki.media) == [f"lutanki_{filename}"]
        note = anki.notes_by_key()[f"lt{t.id}"]
        assert note["fields"]["Audio"] == f"[sound:lutanki_{filename}]"

        client.post(
            "/lutanki/audio/attach_url",
            json={"term_id": t.id, "url": files.url + "/hola2.mp3"},
        )
        now[0] += 100
        sync.run_once()
        new_file = _term_audio(t.id)[0]
        assert new_file != filename
        note = anki.notes_by_key()[f"lt{t.id}"]
        assert note["fields"]["Audio"] == f"[sound:lutanki_{new_file}]"
        assert anki.count("addNote") == 1
    finally:
        server.stop()
