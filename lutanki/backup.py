"""
Backup do Lutanki (fase 6): um .zip por dia com o banco e as mídias.

Conteúdo do zip:
- lutanki.db (o nome do banco da configuração): cópia consistente pela API
  de backup do SQLite, segura com o app aberto;
- userimages/, lutanki_audio/, plugins/ (listas do chinês);
- useraudio/ (áudio dos livros), só se pedido: costuma ser grande;
- manifest.json.

Não entram: o perfil do navegador (logins dos dicionários) nem os arquivos
temporários do OCR.

O backup automático roda numa thread do app desktop, uma vez por dia; os
manuais (botão) começam com "manual_" e não são apagados na limpeza.
Restaurar: com o app fechado, `lutanki --restore <arquivo.zip>`.
"""

import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime

from lutanki import settings as lsettings

log = logging.getLogger(__name__)

PREFIX = "lutanki_backup_"
_NAME_RE = re.compile(r"^(manual_)?lutanki_backup_\d{4}-\d{2}-\d{2}_\d{6}\.zip$")
MEDIA_DIRS = ("userimages", "lutanki_audio", "plugins")
BOOK_AUDIO_DIR = "useraudio"
DAY = 24 * 3600
# Já comprimidos: guardar sem recomprimir.
_STORED_EXT = {
    ".mp3",
    ".ogg",
    ".m4a",
    ".webm",
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
}


class BackupError(Exception):
    "Erro de backup com mensagem para o usuário."


def _lutanki_version():
    # Importado aqui: lutanki/__init__.py importa as rotas, que importam este módulo.
    from lutanki import __version__  # pylint: disable=import-outside-toplevel

    return __version__


@dataclass
class BackupFile:
    "Um backup na pasta."

    path: str

    @property
    def name(self):
        "Nome do arquivo."
        return os.path.basename(self.path)

    @property
    def is_manual(self):
        "Feito pelo botão (não entra na limpeza)."
        return self.name.startswith("manual_")

    @property
    def created(self):
        "Data e hora pelo nome."
        stamp = self.name[len("manual_") if self.is_manual else 0 :][len(PREFIX) : -4]
        return datetime.strptime(stamp, "%Y-%m-%d_%H%M%S")

    @property
    def size(self):
        "Tamanho legível."
        n = os.path.getsize(self.path)
        for unit in ("bytes", "KB", "MB", "GB"):
            if n < 1024 or unit == "GB":
                return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
            n /= 1024
        return ""


def valid_name(name):
    "Nome gerado por create_backup?"
    return bool(_NAME_RE.match(name or ""))


def backup_dir(session, app_config):
    "Pasta dos backups (configurada, ou <DATAPATH>/backups)."
    custom = (lsettings.get_setting(session, "backup_dir") or "").strip()
    return os.path.expanduser(custom) if custom else app_config.default_user_backup_path


def list_backups(folder):
    "Backups da pasta, do mais novo para o mais velho."
    if not os.path.isdir(folder):
        return []
    files = [
        BackupFile(os.path.join(folder, n)) for n in os.listdir(folder) if valid_name(n)
    ]
    return sorted(files, key=lambda f: f.created, reverse=True)


def _sqlite_copy(dbfile, dest):
    "Cópia consistente do banco (API de backup do SQLite)."
    src = sqlite3.connect(dbfile)
    try:
        out = sqlite3.connect(dest)
        try:
            src.backup(out)
        finally:
            out.close()
    finally:
        src.close()


def _add_dir(zf, root, arcroot):
    count = 0
    for dirpath, _dirs, files in os.walk(root):
        for fname in files:
            full = os.path.join(dirpath, fname)
            rel = os.path.relpath(full, root)
            ext = os.path.splitext(fname)[1].lower()
            mode = zipfile.ZIP_STORED if ext in _STORED_EXT else zipfile.ZIP_DEFLATED
            zf.write(full, os.path.join(arcroot, rel), compress_type=mode)
            count += 1
    return count


def create_backup(app_config, folder, manual=False, book_audio=False, now=None):
    """
    Cria o zip na pasta e devolve o BackupFile. Não apaga backups antigos
    (ver prune).
    """
    if not folder or not os.path.isabs(folder):
        raise BackupError(
            f"A pasta de backup precisa ser um caminho completo: {folder}"
        )
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError as ex:
        raise BackupError(f"Não foi possível criar a pasta {folder}: {ex}") from ex

    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    name = f"{'manual_' if manual else ''}{PREFIX}{stamp}.zip"
    final = os.path.join(folder, name)
    dbname = os.path.basename(app_config.dbfilename)
    contents = {"database": dbname, "files": {}}

    fd, tmp_zip = tempfile.mkstemp(prefix=".lutanki_backup_", suffix=".zip", dir=folder)
    os.close(fd)
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_copy = os.path.join(tmpdir, dbname)
            _sqlite_copy(app_config.dbfilename, db_copy)
            with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.write(db_copy, dbname)
                dirs = list(MEDIA_DIRS) + ([BOOK_AUDIO_DIR] if book_audio else [])
                for d in dirs:
                    path = os.path.join(app_config.datapath, d)
                    if os.path.isdir(path):
                        contents["files"][d] = _add_dir(zf, path, d)
                manifest = {
                    "app": "Lutanki",
                    "version": _lutanki_version(),
                    "created": stamp,
                    "manual": manual,
                    "contents": contents,
                }
                zf.writestr("manifest.json", json.dumps(manifest, indent=1))
        os.replace(tmp_zip, final)
    except Exception:
        if os.path.exists(tmp_zip):
            os.remove(tmp_zip)
        raise
    return BackupFile(final)


def prune(folder, keep):
    "Apaga os backups automáticos além dos `keep` mais novos."
    autos = [f for f in list_backups(folder) if not f.is_manual]
    removed = []
    for f in autos[max(1, keep) :]:
        os.remove(f.path)
        removed.append(f.name)
    return removed


def run_backup(session, app_config, manual=False, clock=time.time):
    """
    Faz o backup com as configurações (pasta, quantos guardar, áudio dos
    livros), apaga os antigos e grava a hora (inclusive no Lute, para ele não
    avisar "nunca fez backup"). Devolve o BackupFile.
    """
    # pylint: disable=import-outside-toplevel
    from lute.models.repositories import UserSettingRepository

    folder = backup_dir(session, app_config)
    result = create_backup(
        app_config,
        folder,
        manual=manual,
        book_audio=lsettings.get_bool(session, "backup_book_audio"),
    )
    try:
        keep = int(lsettings.get_setting(session, "backup_keep") or 7)
    except ValueError:
        keep = 7
    prune(folder, keep)
    now = int(clock())
    lsettings.set_setting(session, "backup_last", now)
    UserSettingRepository(session).set_last_backup_datetime(now)
    session.commit()
    return result


def backup_due(session, clock=time.time):
    "O backup automático está ligado e o último tem mais de um dia?"
    if not lsettings.get_bool(session, "backup_enabled"):
        return False
    last = lsettings.get_setting(session, "backup_last")
    try:
        return last is None or clock() - float(last) >= DAY
    except ValueError:
        return True


# Restauração ------------------------------------------------------------


def restore_backup(zip_path, app_config, now=None):
    """
    Restaura um backup (com o app FECHADO). O banco e as pastas atuais vão
    antes para <DATAPATH>/antes_da_restauracao_<data>/. Devolve essa pasta.
    """
    if not os.path.isfile(zip_path):
        raise BackupError(f"Arquivo não encontrado: {zip_path}")
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as ex:
        raise BackupError(f"Não é um backup válido: {zip_path}") from ex
    with zf:
        try:
            manifest = json.loads(zf.read("manifest.json"))
        except KeyError as ex:
            raise BackupError(
                "O zip não tem manifest.json: não é um backup do Lutanki."
            ) from ex
        dbname = manifest["contents"]["database"]
        names = zf.namelist()
        if dbname not in names:
            raise BackupError("O backup não tem o banco de dados.")
        for n in names:
            # Nada fora da pasta de dados (caminhos absolutos ou com ..).
            if os.path.isabs(n) or ".." in n.replace("\\", "/").split("/"):
                raise BackupError(f"Caminho inválido no backup: {n}")

        datapath = app_config.datapath
        stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
        saved = os.path.join(datapath, f"antes_da_restauracao_{stamp}")
        os.makedirs(saved)
        current_db = app_config.dbfilename
        for suffix in ("", "-wal", "-shm", "-journal"):
            if os.path.exists(current_db + suffix):
                shutil.move(
                    current_db + suffix,
                    os.path.join(saved, os.path.basename(current_db) + suffix),
                )
        dirs = sorted({n.split("/")[0] for n in names if "/" in n})
        for d in dirs:
            path = os.path.join(datapath, d)
            if os.path.isdir(path):
                shutil.move(path, os.path.join(saved, d))
        for n in names:
            if n == "manifest.json" or n.endswith("/"):
                continue
            target = current_db if n == dbname else os.path.join(datapath, n)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(n) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
    return saved


# Thread do app desktop --------------------------------------------------


class BackupWorker(threading.Thread):
    "Confere a cada 30 min se está na hora do backup diário."

    CHECK_EVERY = 1800
    FIRST_DELAY = 60  # não atrasar a abertura do app

    def __init__(self, app, first_delay=None, check_every=None):
        super().__init__(name="lutanki-backup", daemon=True)
        self.app = app
        self.first_delay = self.FIRST_DELAY if first_delay is None else first_delay
        self.check_every = check_every or self.CHECK_EVERY
        self._stopping = threading.Event()
        self.last_result = None  # nome do último backup ou mensagem de erro
        self.last_error = None

    def run(self):
        if self._stopping.wait(self.first_delay):
            return
        while not self._stopping.is_set():
            self.check_once()
            self._stopping.wait(self.check_every)

    def check_once(self):
        "Faz o backup se estiver na hora. Devolve o BackupFile ou None."
        # pylint: disable=import-outside-toplevel
        from lute.db import db

        with self.app.app_context():
            try:
                if not backup_due(db.session):
                    return None
                result = run_backup(db.session, self.app.env_config)
                self.last_result = result.name
                self.last_error = None
                log.info("Backup criado: %s", result.path)
                return result
            except Exception as ex:  # pylint: disable=broad-exception-caught
                db.session.rollback()
                log.exception("Backup automático falhou")
                self.last_error = str(ex)
                return None
            finally:
                db.session.remove()

    def stop(self):
        "Para a thread."
        self._stopping.set()


_backup_worker = None  # pylint: disable=invalid-name


def start_backup_worker(app):
    "Inicia a thread de backup (uma por processo)."
    global _backup_worker  # pylint: disable=global-statement
    if _backup_worker is None or not _backup_worker.is_alive():
        _backup_worker = BackupWorker(app)
        _backup_worker.start()
    return _backup_worker


def get_backup_worker():
    "Thread de backup, ou None (Lute sem o app desktop)."
    return _backup_worker
