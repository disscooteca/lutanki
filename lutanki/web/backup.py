"""
Página de backup (/lutanki/backup): configurações, "Fazer backup agora",
lista dos backups e como restaurar.
"""

import os

from flask import (
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
)
from markupsafe import escape

from lute.db import db
from lutanki import backup, settings as lsettings
from lutanki.web.routes import bp


def _int_or_none(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


@bp.route("/backup", methods=["GET"])
def backup_page():
    "Configurações e lista dos backups."
    session = db.session
    folder = backup.backup_dir(session, current_app.env_config)
    worker = backup.get_backup_worker()
    last = lsettings.get_setting(session, "backup_last")
    return render_template(
        "lutanki/backup.html",
        enabled=lsettings.get_bool(session, "backup_enabled"),
        custom_dir=lsettings.get_setting(session, "backup_dir") or "",
        default_dir=current_app.env_config.default_user_backup_path,
        folder=folder,
        keep=lsettings.get_setting(session, "backup_keep"),
        book_audio=lsettings.get_bool(session, "backup_book_audio"),
        backups=backup.list_backups(folder),
        last=float(last) if last else None,
        worker_error=worker.last_error if worker else None,
        has_worker=worker is not None,
    )


@bp.route("/backup", methods=["POST"])
def backup_save():
    "Grava as configurações."
    session = db.session
    f = request.form
    folder = (f.get("backup_dir") or "").strip()
    if folder and not os.path.isabs(os.path.expanduser(folder)):
        flash(
            "A pasta precisa ser um caminho completo (ex. /home/voce/Dropbox/lutanki).",
            "notice",
        )
        return redirect("/lutanki/backup", 302)
    keep = _int_or_none(f.get("backup_keep"))
    lsettings.set_setting(session, "backup_enabled", f.get("backup_enabled") == "on")
    lsettings.set_setting(session, "backup_dir", folder)
    lsettings.set_setting(session, "backup_keep", max(1, min(keep or 7, 365)))
    lsettings.set_setting(
        session, "backup_book_audio", f.get("backup_book_audio") == "on"
    )
    session.commit()
    flash("Configurações de backup salvas.")
    return redirect("/lutanki/backup", 302)


@bp.route("/backup/now", methods=["POST"])
def backup_now():
    "Faz um backup manual agora."
    try:
        result = backup.run_backup(db.session, current_app.env_config, manual=True)
    except (backup.BackupError, OSError) as ex:
        db.session.rollback()
        flash(escape(f"O backup falhou: {ex}"), "notice")
        return redirect("/lutanki/backup", 302)
    flash(escape(f"Backup criado: {result.name} ({result.size})."))
    return redirect("/lutanki/backup", 302)


@bp.route("/backup/download/<name>", methods=["GET"])
def backup_download(name):
    "Baixa um backup."
    if not backup.valid_name(name):
        abort(404)
    folder = backup.backup_dir(db.session, current_app.env_config)
    if not os.path.isfile(os.path.join(folder, name)):
        abort(404)
    return send_from_directory(folder, name, as_attachment=True)
