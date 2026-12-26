"""
Fase 6: sincronização de volta do Anki, estatísticas e backup.
"""

import json
import os
import sqlite3
import time
import zipfile
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from lute.db import db
from lute.models.repositories import UserSettingRepository
from lute.models.term import Term
from lutanki import backup, settings as lsettings, stats
from lutanki.anki.reverse_sync import Thresholds, run_reverse_sync
from lutanki.anki.worker import AnkiSync, REVERSE_INTERVAL
from lutanki.anki.client import AnkiConnectClient
from tests.lutanki.fake_anki import FakeAnkiServer

# Sincronização de volta -------------------------------------------------


@pytest.fixture(name="anki")
def fixture_anki(app_context):  # pylint: disable=unused-argument
    server = FakeAnkiServer().start()
    lsettings.set_setting(db.session, "ankiconnect_url", server.url)
    db.session.commit()
    yield server
    server.stop()


class Clock:
    "Relógio controlável (começa adiantado para vencer a espera da fila)."

    def __init__(self):
        self.now = time.time() + 100

    def __call__(self):
        return self.now


@pytest.fixture(name="sync")
def fixture_sync(app):
    clock = Clock()
    s = AnkiSync(app.config["DATAPATH"], clock=clock)
    s.clock = clock
    return s


def _term(lang, text_, status):
    t = Term(lang, text_)
    t.status = status
    t.translation = "x"
    db.session.add(t)
    db.session.commit()
    return t


def _status(term_id):
    return db.session.execute(
        text("SELECT WoStatus FROM words WHERE WoID = :id"), {"id": term_id}
    ).scalar()


def test_thresholds():
    "Intervalo → nível."
    th = Thresholds()
    assert [th.level_for(d) for d in (0, 2, 3, 6, 7, 20, 21, 400)] == [
        None,
        None,
        3,
        3,
        4,
        4,
        5,
        5,
    ]
    assert Thresholds(known=100).level_for(150) == 99
    assert Thresholds(level3=0, level4=0, level5=10).level_for(5) is None


def test_reverse_sync_only_raises(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Sobe níveis pelo intervalo; nunca desce, nunca mexe em 98/99."
    t1 = _term(spanish, "gato", 1)
    t2 = _term(spanish, "perro", 2)
    t3 = _term(spanish, "casa", 3)
    t4 = _term(spanish, "mesa", 5)
    t5 = _term(spanish, "libro", 4)
    assert sync.run_once() == "online"
    state = anki.state
    for t in (t1, t2, t3, t4, t5):
        assert f"lt{t.id}" in state.notes_by_key()

    t3.status = 99  # virou "conhecida" no Lute
    db.session.commit()
    state.set_interval(f"lt{t1.id}", 4)
    state.set_interval(f"lt{t2.id}", 30)
    state.set_interval(f"lt{t3.id}", 30)
    state.set_interval(f"lt{t4.id}", 3)  # 5 não desce para 3
    state.set_interval(f"lt{t5.id}", 200)

    client = AnkiConnectClient(anki.url)
    result = run_reverse_sync(
        db.session, client, Thresholds(known=150), clock=sync.clock
    )
    assert result.cards == 5
    assert sorted(result.raised) == sorted(
        [(t1.id, 1, 3), (t2.id, 2, 5), (t5.id, 4, 99)]
    )
    db.session.expire_all()
    assert [_status(t.id) for t in (t1, t2, t3, t4, t5)] == [3, 5, 99, 5, 99]
    log_rows = db.session.execute(
        text("SELECT SlWoID, SlOld, SlNew, SlSource FROM lutanki_status_log")
    ).fetchall()
    assert {(r[0], r[3]) for r in log_rows} == {
        (t1.id, "anki"),
        (t2.id, "anki"),
        (t5.id, "anki"),
    }

    # A etiqueta nivel::N da nota acompanha, e não há ciclo.
    sync.clock.now += 100
    sync.run_once()
    assert "nivel::5" in state.notes_by_key()[f"lt{t2.id}"]["tags"]
    again = run_reverse_sync(
        db.session, client, Thresholds(known=150), clock=sync.clock
    )
    assert not again.raised


def test_worker_runs_reverse_sync_on_schedule(
    empty_db, spanish, anki, sync
):  # pylint: disable=unused-argument
    "Roda ao conectar, depois a cada 30 min; o botão força; antes sincroniza o AnkiWeb."
    t = _term(spanish, "gato", 1)
    assert sync.run_once() == "online"  # cria a nota e já lê os cartões
    first = sync.status.last_reverse_at
    assert first is not None and sync.status.last_reverse_cards == 1
    assert anki.state.sync_calls >= 1

    anki.state.set_interval(f"lt{t.id}", 10)
    sync.clock.now += 60
    sync.run_once()
    assert _status(t.id) == 1  # ainda não deu 30 min

    sync.request_reverse_sync()
    sync.run_once()
    db.session.expire_all()
    assert _status(t.id) == 4
    assert sync.status.last_reverse_raised == 1
    assert sync.status.reverse_raised_total == 1

    lsettings.set_setting(db.session, "reverse_sync", False)
    db.session.commit()
    anki.state.set_interval(f"lt{t.id}", 40)
    sync.clock.now += REVERSE_INTERVAL + 1
    sync.run_once()
    db.session.expire_all()
    assert _status(t.id) == 4  # desligado


def test_settings_and_status_page(
    client, spanish, anki
):  # pylint: disable=unused-argument
    "Configurações dos limites e a lista de níveis subidos no status."
    page = client.get("/lutanki/settings").data.decode()
    assert 'name="reverse_level5_days" value="21"' in page
    client.post(
        "/lutanki/settings",
        data={
            "reverse_sync": "on",
            "reverse_level3_days": "2",
            "reverse_level4_days": "5",
            "reverse_level5_days": "15",
            "reverse_known_days": "-3",
        },
    )
    db.session.expire_all()
    th = __import__(
        "lutanki.anki.reverse_sync", fromlist=["x"]
    ).thresholds_from_settings(db.session)
    assert (th.level3, th.level4, th.level5, th.known) == (2, 5, 15, 0)

    t = _term(spanish, "árbol", 1)
    db.session.execute(
        text(
            "INSERT INTO lutanki_status_log (SlWoID, SlOld, SlNew, SlSource, SlAt) "
            "VALUES (:id, 1, 4, 'anki', :at)"
        ),
        {"id": t.id, "at": time.time()},
    )
    db.session.commit()
    st = client.get("/lutanki/anki/status.json").get_json()
    assert st["raised_recent"][0]["term"] == "árbol"
    assert (st["raised_recent"][0]["old"], st["raised_recent"][0]["new"]) == (1, 4)
    assert "Atualizar níveis agora" in client.get("/lutanki/anki").data.decode()


# Estatísticas -----------------------------------------------------------


def test_stats(empty_db, client, spanish, english):  # pylint: disable=unused-argument
    "Contagem por nível, novas por dia e níveis subidos pelo Anki."
    a = _term(spanish, "uno", 1)
    _term(spanish, "dos", 5)
    _term(spanish, "tres", 99)
    _term(spanish, "cuatro", 98)
    _term(spanish, "desconocida", 0)  # nível 0 não conta
    yesterday = (datetime.utcnow() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    db.session.execute(
        text("UPDATE words SET WoCreated = :d WHERE WoID = :id"),
        {"d": yesterday, "id": a.id},
    )
    db.session.execute(
        text(
            "INSERT INTO lutanki_status_log (SlWoID, SlOld, SlNew, SlSource, SlAt) "
            "VALUES (:id, 1, 3, 'anki', :at)"
        ),
        {"id": a.id, "at": time.time()},
    )
    db.session.commit()

    langs = stats.language_stats(db.session)
    assert [lg.name for lg in langs] == ["Spanish"]  # inglês sem palavras some
    es = langs[0]
    assert es.by_status == {1: 1, 2: 0, 3: 0, 4: 0, 5: 1, 99: 1}
    assert (es.total, es.learned, es.ignored) == (3, 2, 1)
    assert len(es.new_days) == 30
    assert es.new_days[-1].count == 2 and es.new_days[-2].count == 1
    assert es.new_days[-1].height == 100.0 and es.new_days[-2].height == 50.0
    assert es.raised_total == 1 and es.raised_days[-1].count == 1

    page = client.get("/lutanki/stats").data.decode()
    assert "Palavras novas por dia" in page and "Spanish" in page
    assert "Ver como tabela" in page and "Nenhum ainda" not in page
    db.session.execute(text("DELETE FROM lutanki_status_log"))
    db.session.commit()
    assert "Nenhum ainda" in client.get("/lutanki/stats").data.decode()


def test_lute_backup_turned_off(app_context):  # pylint: disable=unused-argument
    "O backup do Lute fica desligado (o do Lutanki o substitui)."
    bs = UserSettingRepository(db.session).get_backup_settings()
    assert (bs.backup_enabled, bs.backup_auto, bs.backup_warn) == (False, False, False)


# Backup -----------------------------------------------------------------


def _config(app):
    return app.env_config


def test_create_backup_contents(
    app, app_context, tmp_path
):  # pylint: disable=unused-argument
    "O zip tem o banco (consistente), as mídias e o manifest."
    cfg = _config(app)
    img_dir = os.path.join(cfg.datapath, "userimages", "999")
    os.makedirs(img_dir, exist_ok=True)
    with open(os.path.join(img_dir, "teste.jpg"), "wb") as f:
        f.write(b"\xff\xd8\xff jpg")
    try:
        result = backup.create_backup(cfg, str(tmp_path), manual=True)
    finally:
        os.remove(os.path.join(img_dir, "teste.jpg"))
        os.rmdir(img_dir)
    assert result.is_manual and backup.valid_name(result.name)
    with zipfile.ZipFile(result.path) as zf:
        names = zf.namelist()
        dbname = os.path.basename(cfg.dbfilename)
        assert dbname in names and "userimages/999/teste.jpg" in names
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["contents"]["database"] == dbname
        zf.extract(dbname, tmp_path / "x")
    con = sqlite3.connect(tmp_path / "x" / dbname)
    assert con.execute("SELECT COUNT(*) FROM languages").fetchone()[0] >= 0
    con.close()
    assert not [n for n in os.listdir(tmp_path) if n.startswith(".lutanki_backup_")]


def test_prune_and_due(app, app_context, tmp_path):  # pylint: disable=unused-argument
    "Guarda só os N automáticos mais novos; os manuais ficam."
    cfg = _config(app)
    base = datetime(2026, 1, 1, 12, 0, 0)
    for i in range(4):
        backup.create_backup(cfg, str(tmp_path), now=base + timedelta(days=i))
    backup.create_backup(cfg, str(tmp_path), manual=True, now=base)
    removed = backup.prune(str(tmp_path), 2)
    assert len(removed) == 2
    left = [b.name for b in backup.list_backups(str(tmp_path))]
    assert left == [
        "lutanki_backup_2026-01-04_120000.zip",
        "lutanki_backup_2026-01-03_120000.zip",
        "manual_lutanki_backup_2026-01-01_120000.zip",
    ]

    lsettings.set_setting(db.session, "backup_dir", str(tmp_path / "auto"))
    lsettings.set_setting(db.session, "backup_keep", 3)
    db.session.execute(text("DELETE FROM lutanki_settings WHERE StKey = 'backup_last'"))
    db.session.commit()
    assert backup.backup_due(db.session)
    backup.run_backup(db.session, cfg, clock=lambda: 1_000_000)
    assert not backup.backup_due(db.session, clock=lambda: 1_000_000 + 3600)
    assert backup.backup_due(db.session, clock=lambda: 1_000_000 + 86400)
    assert UserSettingRepository(db.session).get_last_backup_datetime() == 1_000_000
    assert len(backup.list_backups(str(tmp_path / "auto"))) == 1
    lsettings.set_setting(db.session, "backup_enabled", False)
    assert not backup.backup_due(db.session, clock=lambda: 9e9)
    lsettings.set_setting(db.session, "backup_enabled", True)
    lsettings.set_setting(db.session, "backup_dir", "")
    db.session.commit()


def test_restore(app, app_context, tmp_path):  # pylint: disable=unused-argument
    "Restaura num diretório de dados, guardando o que havia antes."
    zip_path = backup.create_backup(_config(app), str(tmp_path / "bk")).path
    datapath = tmp_path / "data"
    os.makedirs(datapath / "userimages" / "1")
    (datapath / "userimages" / "1" / "antiga.jpg").write_bytes(b"old")
    (datapath / "lutanki.db").write_bytes(b"banco antigo")
    (datapath / "lutanki.db-wal").write_bytes(b"wal")
    cfg = SimpleNamespace(
        datapath=str(datapath), dbfilename=str(datapath / "lutanki.db")
    )

    saved = backup.restore_backup(zip_path, cfg)
    con = sqlite3.connect(datapath / "lutanki.db")
    assert con.execute("SELECT COUNT(*) FROM languages").fetchone() is not None
    con.close()
    assert not (datapath / "lutanki.db-wal").exists()
    assert (open(os.path.join(saved, "lutanki.db"), "rb").read()) == b"banco antigo"
    assert os.path.exists(os.path.join(saved, "userimages", "1", "antiga.jpg"))
    assert not (datapath / "userimages" / "1" / "antiga.jpg").exists()

    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"contents": {"database": "x.db"}}))
        zf.writestr("x.db", "x")
        zf.writestr("../fora.txt", "x")
    with pytest.raises(backup.BackupError):
        backup.restore_backup(str(evil), cfg)
    with pytest.raises(backup.BackupError):
        backup.restore_backup(str(tmp_path / "nao-existe.zip"), cfg)


def test_restore_cli(app, app_context, tmp_path):  # pylint: disable=unused-argument
    "lutanki --restore com o app fechado."
    # pylint: disable=import-outside-toplevel
    from lutanki.desktop.main import restore

    zip_path = backup.create_backup(_config(app), str(tmp_path / "bk")).path
    data = tmp_path / "data"
    cfg_file = tmp_path / "config.yml"
    cfg_file.write_text(f"ENV: prod\nDBNAME: lutanki.db\nDATAPATH: {data}\n")
    out = []
    assert restore(zip_path, str(cfg_file), out=out.append) == 0
    assert (data / "lutanki.db").exists()
    assert "restaurado" in out[0]
    out.clear()
    assert restore(str(tmp_path / "x.zip"), str(cfg_file), out=out.append) == 1
    assert "Não restaurado" in out[0]


def test_backup_routes(app, client, tmp_path):
    "Página, configurações, backup manual e download."
    resp = client.post("/lutanki/backup", data={"backup_dir": "relativa/pasta"})
    assert resp.status_code == 302
    with app.app_context():
        assert lsettings.get_setting(db.session, "backup_dir") == ""
    client.post(
        "/lutanki/backup",
        data={"backup_enabled": "on", "backup_dir": str(tmp_path), "backup_keep": "5"},
    )
    page = client.get("/lutanki/backup").data.decode()
    assert str(tmp_path) in page and "Nenhum backup ainda" in page

    resp = client.post("/lutanki/backup/now", follow_redirects=True)
    assert "Backup criado: manual_lutanki_backup_" in resp.data.decode()
    name = backup.list_backups(str(tmp_path))[0].name
    resp = client.get(f"/lutanki/backup/download/{name}")
    assert resp.status_code == 200 and resp.data[:2] == b"PK"
    assert client.get("/lutanki/backup/download/..%2Fconfig.yml").status_code == 404
    assert client.get("/lutanki/backup/download/qualquer.zip").status_code == 404
    with app.app_context():
        lsettings.set_setting(db.session, "backup_dir", "")
        db.session.commit()


def test_backup_worker_check_once(app, tmp_path):
    "A thread faz o backup quando está na hora, e só então."
    with app.app_context():
        lsettings.set_setting(db.session, "backup_dir", str(tmp_path))
        lsettings.set_setting(db.session, "backup_enabled", True)
        db.session.execute(
            text("DELETE FROM lutanki_settings WHERE StKey = 'backup_last'")
        )
        db.session.commit()
    worker = backup.BackupWorker(app)
    first = worker.check_once()
    assert first is not None and not first.is_manual
    assert worker.check_once() is None  # já fez hoje
    with app.app_context():
        lsettings.set_setting(db.session, "backup_dir", "")
        db.session.commit()
