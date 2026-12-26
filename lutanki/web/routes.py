"""
Rotas do Lutanki: frase de contexto, configurações e status do Anki.
"""

import time

from flask import Blueprint, flash, jsonify, redirect, render_template, request
from sqlalchemy import text

from lute.db import db
from lute.models.language import Language
from lutanki import chinese, settings as lsettings
from lutanki.anki.client import AnkiConnectClient, AnkiError, AnkiOffline
from lutanki.anki.queue import enqueue_language, pending_count, save_pending_context
from lutanki.anki.worker import FAILED_AFTER, get_worker

bp = Blueprint(
    "lutanki",
    __name__,
    url_prefix="/lutanki",
    template_folder="templates",
)


def _int_or_none(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


@bp.route("/context", methods=["POST"])
def context():
    "Frase do clique numa palavra durante a leitura (enviada pelo app desktop)."
    data = request.get_json(silent=True) or {}
    lang_id = _int_or_none(data.get("lang_id"))
    term_text = (data.get("text") or "").strip()
    sentence = (data.get("sentence") or "").strip()
    if lang_id is None or not term_text or not sentence:
        return jsonify({"ok": False}), 400
    save_pending_context(
        db.session,
        lang_id,
        term_text,
        sentence[:2000],
        _int_or_none(data.get("book_id")),
        _int_or_none(data.get("page")),
    )
    db.session.commit()
    return jsonify({"ok": True})


# Status ------------------------------------------------------------------


def _status_dict():
    worker = get_worker()
    if worker is not None:
        st = worker.status()
    else:
        st = {"state": "no_worker", "message": "Envio ao Anki só roda no app desktop."}
    st["pending"] = pending_count(db.session)
    rows = db.session.execute(
        text(
            "SELECT q.SqWoID, q.SqAttempts, q.SqError, w.WoText, l.LgName "
            "FROM lutanki_sync_queue q LEFT JOIN words w ON w.WoID = q.SqWoID "
            "LEFT JOIN languages l ON l.LgID = w.WoLgID "
            "WHERE q.SqAttempts > 0 ORDER BY q.SqAttempts DESC LIMIT 50"
        )
    ).fetchall()
    st["errors"] = [
        {
            "term_id": r[0],
            "attempts": r[1],
            "error": r[2],
            "term": (r[3] or "").replace("\u200b", ""),
            "language": r[4] or "",
            "failed": r[1] >= FAILED_AFTER,
        }
        for r in rows
    ]
    st["failed"] = sum(1 for e in st["errors"] if e["failed"])
    st["reverse_enabled"] = lsettings.get_bool(db.session, "reverse_sync")
    log_rows = db.session.execute(
        text(
            "SELECT w.WoText, l.LgName, s.SlOld, s.SlNew, s.SlAt "
            "FROM lutanki_status_log s JOIN words w ON w.WoID = s.SlWoID "
            "JOIN languages l ON l.LgID = w.WoLgID "
            "ORDER BY s.SlAt DESC, s.SlID DESC LIMIT 20"
        )
    ).fetchall()
    st["raised_recent"] = [
        {
            "term": (r[0] or "").replace("\u200b", ""),
            "language": r[1],
            "old": r[2],
            "new": r[3],
            "at": r[4],
        }
        for r in log_rows
    ]
    return st


@bp.route("/anki/status.json", methods=["GET"])
def anki_status_json():
    "Estado do envio ao Anki (JSON)."
    return jsonify(_status_dict())


@bp.route("/anki", methods=["GET"])
def anki_status():
    "Página de status do envio ao Anki."
    languages = db.session.query(Language).order_by(Language.name).all()
    return render_template("lutanki/anki_status.html", languages=languages)


@bp.route("/anki/send_now", methods=["POST"])
def anki_send_now():
    "Processa a fila agora."
    db.session.execute(
        text("UPDATE lutanki_sync_queue SET SqDueAt = :now"), {"now": time.time()}
    )
    db.session.commit()
    worker = get_worker()
    if worker is not None:
        worker.wake()
    return jsonify({"ok": True})


@bp.route("/anki/reverse_now", methods=["POST"])
def anki_reverse_now():
    "Sincronização de volta (níveis pelo Anki) agora."
    worker = get_worker()
    if worker is None:
        return jsonify({"ok": False, "message": "Só roda no app desktop."})
    worker.request_reverse_sync()
    return jsonify({"ok": True})


@bp.route("/anki/retry", methods=["POST"])
def anki_retry():
    "Zera as falhas e tenta de novo."
    db.session.execute(
        text(
            "UPDATE lutanki_sync_queue SET SqAttempts = 0, SqError = NULL, SqDueAt = :now "
            "WHERE SqAttempts > 0"
        ),
        {"now": time.time()},
    )
    db.session.commit()
    worker = get_worker()
    if worker is not None:
        worker.wake()
    return jsonify({"ok": True})


@bp.route("/anki/resend/<int:langid>", methods=["POST"])
def anki_resend(langid):
    "Põe todos os termos da língua na fila (atualiza ou cria as notas)."
    count = enqueue_language(db.session, langid)
    db.session.commit()
    worker = get_worker()
    if worker is not None:
        worker.wake()
    return jsonify({"ok": True, "count": count})


@bp.route("/anki/test", methods=["POST"])
def anki_test():
    "Testa a conexão com o AnkiConnect (URL do formulário ou a salva)."
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip() or lsettings.get_setting(
        db.session, "ankiconnect_url"
    )
    try:
        version = AnkiConnectClient(url, timeout=5).version()
        return jsonify(
            {"ok": True, "message": f"Conectado (AnkiConnect versão {version})."}
        )
    except AnkiOffline:
        return jsonify(
            {
                "ok": False,
                "message": "Não conectou. O Anki Desktop está aberto, com o add-on AnkiConnect?",
            }
        )
    except AnkiError as ex:
        return jsonify({"ok": False, "message": str(ex)})


# Configurações -------------------------------------------------------------


REVERSE_DAY_KEYS = (
    "reverse_level3_days",
    "reverse_level4_days",
    "reverse_level5_days",
    "reverse_known_days",
)


def _script_value(value):
    "Valor do campo Escrita (só as chaves conhecidas)."
    value = (value or "").strip()
    return value if value in chinese.SCRIPTS else ""


def _status_options():
    return [(1, "1"), (2, "2"), (3, "3"), (4, "4"), (5, "5")]


@bp.route("/settings", methods=["GET", "POST"])
def lutanki_settings():
    "Configurações do Lutanki (Anki)."
    session = db.session
    languages = session.query(Language).order_by(Language.name).all()

    if request.method == "POST":
        f = request.form
        lsettings.set_setting(session, "anki_enabled", f.get("anki_enabled") == "on")
        url = (f.get("ankiconnect_url") or "").strip() or lsettings.DEFAULTS[
            "ankiconnect_url"
        ]
        lsettings.set_setting(session, "ankiconnect_url", url)
        lsettings.set_setting(
            session, "auto_ankiweb_sync", f.get("auto_ankiweb_sync") == "on"
        )
        lsettings.set_setting(session, "reverse_sync", f.get("reverse_sync") == "on")
        for key in REVERSE_DAY_KEYS:
            days = _int_or_none(f.get(key))
            if days is not None and 0 <= days <= 36500:
                lsettings.set_setting(session, key, days)
        for lang in languages:
            prefix = f"lang_{lang.id}_"
            mn = _int_or_none(f.get(prefix + "min")) or 1
            mx = _int_or_none(f.get(prefix + "max")) or 5
            if mn > mx:
                mn, mx = mx, mn
            ls = lsettings.LanguageSettings(
                language_id=lang.id,
                language_name=lang.name,
                anki_enabled=f.get(prefix + "enabled") == "on",
                deck_name_override=f.get(prefix + "deck"),
                min_status=mn,
                max_status=mx,
                reverse=f.get(prefix + "reverse") == "on",
                tts_voice_override=f.get(prefix + "voice"),
                ocr_lang_override=f.get(prefix + "ocr"),
                script=_script_value(f.get(prefix + "script")),
            )
            lsettings.save_language_settings(session, ls)
        session.commit()
        worker = get_worker()
        if worker is not None:
            worker.wake()
        flash("Configurações do Lutanki salvas.")
        return redirect("/lutanki/settings", 302)

    lang_settings = [
        (lang, lsettings.get_language_settings(session, lang)) for lang in languages
    ]
    chinese_ids = {lang.id for lang in languages if chinese.is_chinese(lang)}
    return render_template(
        "lutanki/settings.html",
        anki_enabled=lsettings.get_bool(session, "anki_enabled"),
        ankiconnect_url=lsettings.get_setting(session, "ankiconnect_url"),
        auto_ankiweb_sync=lsettings.get_bool(session, "auto_ankiweb_sync"),
        reverse_sync=lsettings.get_bool(session, "reverse_sync"),
        reverse_days={k: lsettings.get_setting(session, k) for k in REVERSE_DAY_KEYS},
        lang_settings=lang_settings,
        status_options=_status_options(),
        chinese_ids=chinese_ids,
        script_labels=chinese.SCRIPT_LABELS,
    )
