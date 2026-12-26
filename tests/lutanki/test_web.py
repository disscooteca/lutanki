"""
Rotas /lutanki.
"""

from sqlalchemy import text

from lute.db import db
from lutanki import settings as lsettings


def test_settings_page_and_save(client, spanish):
    "A página de configurações abre e salva os valores."
    lang_id = spanish.id
    resp = client.get("/lutanki/settings")
    assert resp.status_code == 200
    assert "Lutanki: configurações".encode() in resp.data
    assert b"Lutanki::Spanish" in resp.data
    assert b'placeholder="es-ES-ElviraNeural"' in resp.data

    resp = client.post(
        "/lutanki/settings",
        data={
            "anki_enabled": "on",
            "ankiconnect_url": "http://127.0.0.1:8766",
            f"lang_{lang_id}_enabled": "on",
            f"lang_{lang_id}_deck": "Meu::Baralho",
            f"lang_{lang_id}_min": "4",
            f"lang_{lang_id}_max": "2",
            f"lang_{lang_id}_voice": "es-MX-DaliaNeural",
        },
    )
    assert resp.status_code == 302

    db.session.expire_all()
    assert (
        lsettings.get_setting(db.session, "ankiconnect_url") == "http://127.0.0.1:8766"
    )
    assert lsettings.get_bool(db.session, "auto_ankiweb_sync") is False
    ls = lsettings.get_language_settings(db.session, spanish)
    assert (ls.deck_name, ls.min_status, ls.max_status) == ("Meu::Baralho", 2, 4)
    assert ls.tts_voice == "es-MX-DaliaNeural"


def test_context_route_saves_pending_sentence(client, app):
    "A frase enviada pela leitura fica guardada à espera do termo."
    resp = client.post(
        "/lutanki/context",
        json={
            "lang_id": 1,
            "text": "Gato",
            "sentence": "El gato duerme.",
            "book_id": None,
            "page": 2,
        },
    )
    assert resp.status_code == 200
    with app.app_context():
        row = db.session.execute(
            text("SELECT PcTextLC, PcSentence, PcPage FROM lutanki_pending_context")
        ).fetchone()
        assert tuple(row) == ("gato", "El gato duerme.", 2)

    assert client.post("/lutanki/context", json={"lang_id": 1}).status_code == 400


def test_status_without_worker(client):
    "Sem o app desktop, o status diz que o envio não está rodando."
    st = client.get("/lutanki/anki/status.json").get_json()
    assert st["state"] == "no_worker"
    assert st["pending"] >= 0
    assert client.get("/lutanki/anki").status_code == 200


def test_anki_test_route_when_offline(client):
    "Testar conexão com o Anki fechado dá uma mensagem clara."
    resp = client.post(
        "/lutanki/anki/test", json={"url": "http://127.0.0.1:9"}
    ).get_json()
    assert resp["ok"] is False
    assert "AnkiConnect" in resp["message"]
