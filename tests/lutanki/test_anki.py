"""
Envio automático ao Anki: fila, worker e montagem das notas, contra um
AnkiConnect falso.
"""

import os
import time

import pytest
from sqlalchemy import text

from lute.db import db
from lute.models.term import Term, TermTag
from lutanki import settings as lsettings
from lutanki.anki.queue import save_pending_context
from lutanki.anki.worker import AnkiSync, FAILED_AFTER
from tests.lutanki.fake_anki import FakeAnkiServer


@pytest.fixture(name="anki")
def fixture_anki(app_context):  # pylint: disable=unused-argument
    "AnkiConnect falso configurado como destino."
    server = FakeAnkiServer().start()
    lsettings.set_setting(db.session, "ankiconnect_url", server.url)
    db.session.commit()
    yield server.state
    server.stop()


@pytest.fixture(name="sync")
def fixture_sync(app):
    "AnkiSync com relógio adiantado (ignora a espera de 3 s da fila)."
    now = [time.time() + 100]
    s = AnkiSync(app.config["DATAPATH"], clock=lambda: now[0])
    s.now = now
    return s


def _queue(session=None):
    session = session or db.session
    return session.execute(
        text(
            "SELECT SqWoID, SqAction, SqAttempts FROM lutanki_sync_queue ORDER BY SqWoID"
        )
    ).fetchall()


def _add_term(lang, text_, translation=None, status=1, parent=None):
    t = Term(lang, text_)
    t.translation = translation
    t.status = status
    if parent is not None:
        t.add_parent(parent)
    db.session.add(t)
    db.session.commit()
    return t


def _advance(sync, seconds=100):
    sync.now[0] += seconds


def test_migrations_create_tables(app_context):  # pylint: disable=unused-argument
    "As tabelas do Lutanki existem."
    names = {
        r[0]
        for r in db.session.execute(
            text("SELECT name FROM sqlite_master WHERE name LIKE 'lutanki_%'")
        )
    }
    assert {
        "lutanki_settings",
        "lutanki_language_settings",
        "lutanki_term_context",
        "lutanki_pending_context",
        "lutanki_anki_notes",
        "lutanki_sync_queue",
    } <= names


def test_saving_term_enqueues_it(empty_db, spanish):  # pylint: disable=unused-argument
    "Salvar um termo põe ele na fila, sem mudar nada no fluxo do Lute."
    t = _add_term(spanish, "gato", "cat")
    assert _queue() == [(t.id, "upsert", 0)]


def test_new_term_creates_note_in_language_deck(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Primeiro envio: cria o tipo de nota, o baralho da língua e a nota."
    t = _add_term(spanish, "gato", "cat\nfelino")
    assert sync.run_once() == "online"

    assert "Lutanki" in anki.models
    assert "Lutanki::Spanish" in anki.decks
    note = anki.notes_by_key()[f"lt{t.id}"]
    assert note["deck"] == "Lutanki::Spanish"
    assert note["fields"]["Termo"] == "gato"
    assert note["fields"]["Traducao"] == "cat<br>felino"
    assert note["fields"]["Lingua"] == "Spanish"
    assert "lutanki" in note["tags"] and "nivel::1" in note["tags"]
    assert _queue() == []


def test_editing_term_updates_same_note(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Editar o termo atualiza a nota existente, sem duplicar."
    t = _add_term(spanish, "gato", "cat")
    sync.run_once()
    t.translation = "cat (animal)"
    t.status = 3
    db.session.commit()
    _advance(sync)
    sync.run_once()

    assert len(anki.notes) == 1
    note = anki.notes_by_key()[f"lt{t.id}"]
    assert note["fields"]["Traducao"] == "cat (animal)"
    assert "nivel::3" in note["tags"] and "nivel::1" not in note["tags"]


def test_unchanged_term_is_not_resent(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Se nada mudou na nota, nada é enviado."
    t = _add_term(spanish, "gato", "cat")
    sync.run_once()
    db.session.execute(text("UPDATE lutanki_sync_queue SET SqDueAt = 0"))
    db.session.execute(
        text(
            "INSERT INTO lutanki_sync_queue (SqWoID, SqAction, SqDueAt) VALUES (:id, 'upsert', 0)"
        ),
        {"id": t.id},
    )
    db.session.commit()
    sync.run_once()
    assert anki.count("updateNote") == 0
    assert anki.count("addNote") == 1


def test_known_and_ignored_terms_do_not_create_notes(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Conhecida (99) e Ignorar (98) não criam notas."
    _add_term(spanish, "el", status=99)
    _add_term(spanish, "la", status=98)
    sync.run_once()
    assert not anki.notes
    assert _queue() == []


def test_existing_note_follows_status_to_known(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Uma nota existente continua sendo atualizada, mesmo se a palavra virar conhecida."
    t = _add_term(spanish, "gato", "cat")
    sync.run_once()
    t.status = 99
    db.session.commit()
    _advance(sync)
    sync.run_once()
    assert "nivel::conhecida" in anki.notes_by_key()[f"lt{t.id}"]["tags"]


def test_status_range_per_language(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Só termos com nível na faixa da língua criam notas."
    ls = lsettings.get_language_settings(db.session, spanish)
    lsettings.save_language_settings(
        db.session,
        lsettings.LanguageSettings(
            spanish.id, spanish.name, min_status=1, max_status=2
        ),
    )
    db.session.commit()
    assert ls.deck_name == "Lutanki::Spanish"
    _add_term(spanish, "gato", status=2)
    _add_term(spanish, "perro", status=4)
    sync.run_once()
    terms = {n["fields"]["Termo"] for n in anki.notes.values()}
    assert terms == {"gato"}


def test_deleted_term_tags_note_as_removed(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Apagar o termo não apaga a nota: ela ganha a etiqueta lutanki::removido."
    t = _add_term(spanish, "gato", "cat")
    tid = t.id
    sync.run_once()
    db.session.delete(t)
    db.session.commit()
    assert _queue() == [(tid, "removed", 0)]
    _advance(sync)
    sync.run_once()
    note = anki.notes_by_key()[f"lt{tid}"]
    assert "lutanki::removido" in note["tags"]
    assert (
        db.session.execute(text("SELECT COUNT(*) FROM lutanki_anki_notes")).scalar()
        == 0
    )


def test_anki_closed_keeps_queue(
    empty_db, spanish, app, anki
):  # pylint: disable=unused-argument
    "Com o Anki fechado, os termos ficam na fila; quando ele abre, são enviados."
    t = _add_term(spanish, "gato", "cat")
    real_url = lsettings.get_setting(db.session, "ankiconnect_url")
    lsettings.set_setting(db.session, "ankiconnect_url", "http://127.0.0.1:9")
    db.session.commit()

    sync = AnkiSync(app.config["DATAPATH"], clock=lambda: time.time() + 100)
    assert sync.run_once() == "offline"
    assert sync.status.pending == 1
    assert _queue() == [(t.id, "upsert", 0)]

    lsettings.set_setting(db.session, "ankiconnect_url", real_url)
    db.session.commit()
    assert sync.run_once() == "online"
    assert f"lt{t.id}" in anki.notes_by_key()
    assert sync.status.pending == 0


def test_deck_change_moves_cards(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Mudar o baralho da língua move os cartões no próximo envio."
    t = _add_term(spanish, "gato", "cat")
    sync.run_once()
    lsettings.save_language_settings(
        db.session,
        lsettings.LanguageSettings(
            spanish.id, spanish.name, deck_name_override="Espanhol"
        ),
    )
    t.translation = "cat!"
    db.session.commit()
    _advance(sync)
    sync.run_once()
    assert anki.notes_by_key()[f"lt{t.id}"]["deck"] == "Espanhol"
    assert anki.count("changeDeck") >= 1


def test_context_sentence_from_reading(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "A frase do clique vira o campo Frase, com a palavra destacada."
    save_pending_context(
        db.session, spanish.id, "Gato", "El gato <negro> duerme.", None, 3
    )
    db.session.commit()
    t = _add_term(spanish, "gato", "cat")
    sync.run_once()
    frase = anki.notes_by_key()[f"lt{t.id}"]["fields"]["Frase"]
    assert frase == 'El <b class="alvo">gato</b> &lt;negro&gt; duerme.'


def test_context_is_kept_from_first_encounter(
    empty_db, spanish
):  # pylint: disable=unused-argument
    "A primeira frase vale; um clique depois não a substitui."
    save_pending_context(
        db.session, spanish.id, "gato", "Primera frase con gato.", None, 1
    )
    db.session.commit()
    t = _add_term(spanish, "gato", "cat")
    save_pending_context(
        db.session, spanish.id, "gato", "Otra frase con gato.", None, 2
    )
    t.translation = "cat!"
    db.session.commit()
    row = db.session.execute(
        text("SELECT TcSentence, TcPage FROM lutanki_term_context WHERE TcWoID = :id"),
        {"id": t.id},
    ).fetchone()
    assert tuple(row) == ("Primera frase con gato.", 1)


def test_parent_field_and_parent_change_updates_child(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "O campo Pai mostra o pai; mudar o pai atualiza a nota do filho."
    parent = _add_term(spanish, "gato", "cat")
    child = _add_term(spanish, "gatos", "cats", parent=parent)
    sync.run_once()
    assert anki.notes_by_key()[f"lt{child.id}"]["fields"]["Pai"] == "gato: cat"

    parent.translation = "felino"
    db.session.commit()
    assert child.id in [r[0] for r in _queue()]
    _advance(sync)
    sync.run_once()
    assert anki.notes_by_key()[f"lt{child.id}"]["fields"]["Pai"] == "gato: felino"


def test_user_tags_in_anki_are_kept(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Etiquetas que o usuário pôs no Anki continuam; as do Lutanki são atualizadas."
    t = _add_term(spanish, "gato", "cat")
    t.add_term_tag(TermTag("animal"))
    db.session.commit()
    sync.run_once()
    note = anki.notes_by_key()[f"lt{t.id}"]
    note["tags"].append("minha_tag")
    t.status = 2
    db.session.commit()
    _advance(sync)
    sync.run_once()
    tags = anki.notes_by_key()[f"lt{t.id}"]["tags"]
    assert "minha_tag" in tags and "animal" in tags and "nivel::2" in tags


def test_image_is_sent_as_media(
    empty_db, spanish, anki, sync, app
):  # pylint: disable=unused-argument
    "A imagem do termo vai para a mídia do Anki e para o campo Imagem."
    imgdir = os.path.join(app.config["DATAPATH"], "userimages", str(spanish.id))
    os.makedirs(imgdir, exist_ok=True)
    with open(os.path.join(imgdir, "gato.jpeg"), "wb") as f:
        f.write(b"fake-jpeg")
    t = Term(spanish, "gato")
    t.set_current_image("gato.jpeg")
    db.session.add(t)
    db.session.commit()
    sync.run_once()
    (name,) = anki.media.keys()
    assert name.startswith("lutanki_") and name.endswith(".jpeg")
    assert anki.notes_by_key()[f"lt{t.id}"]["fields"]["Imagem"] == f'<img src="{name}">'


def test_ankiweb_sync_is_throttled(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "A sincronização com o AnkiWeb acontece no máximo a cada 10 minutos."
    _add_term(spanish, "gato")
    sync.run_once()
    _add_term(spanish, "perro")
    _advance(sync, 60)
    sync.run_once()
    assert anki.sync_calls == 1
    _add_term(spanish, "pez")
    _advance(sync, 700)
    sync.run_once()
    assert anki.sync_calls == 2


def test_ankiweb_sync_can_be_disabled(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Com a opção desligada, não pede sincronização."
    lsettings.set_setting(db.session, "auto_ankiweb_sync", False)
    db.session.commit()
    _add_term(spanish, "gato")
    sync.run_once()
    assert anki.sync_calls == 0


def test_errors_are_retried_and_counted(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Um erro do Anki deixa o termo na fila com nova tentativa mais tarde."
    t = _add_term(spanish, "gato")
    anki.fail_actions["addNote"] = "collection is not available"
    sync.run_once()
    assert _queue() == [(t.id, "upsert", 1)]
    for _ in range(FAILED_AFTER):
        _advance(sync, 1000)
        sync.run_once()
    assert sync.status.failed == 1

    del anki.fail_actions["addNote"]
    db.session.execute(
        text("UPDATE lutanki_sync_queue SET SqAttempts = 0, SqDueAt = 0")
    )
    db.session.commit()
    sync.run_once()
    assert _queue() == []
    assert f"lt{t.id}" in anki.notes_by_key()


def test_disabled_globally(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Desativado nas configurações: não fala com o Anki e mantém a fila."
    lsettings.set_setting(db.session, "anki_enabled", False)
    db.session.commit()
    _add_term(spanish, "gato")
    assert sync.run_once() == "disabled"
    assert not anki.actions
    assert len(_queue()) == 1


def test_existing_note_found_by_key_when_mapping_lost(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Se o vínculo local se perdeu, a nota é achada pelo campo Key (sem duplicar)."
    t = _add_term(spanish, "gato", "cat")
    sync.run_once()
    db.session.execute(text("DELETE FROM lutanki_anki_notes"))
    t.translation = "cat!"
    db.session.commit()
    _advance(sync)
    sync.run_once()
    assert len(anki.notes) == 1
    assert anki.notes_by_key()[f"lt{t.id}"]["fields"]["Traducao"] == "cat!"
