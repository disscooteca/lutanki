"""
Rotas do chinês: correção da segmentação (fase 5).

- /lutanki/zh: as listas "sempre juntar" e "separar" para editar à mão;
- /lutanki/zh/join e /lutanki/zh/split: botões do formulário do termo.
"""

from flask import flash, jsonify, redirect, render_template, request
from markupsafe import escape

from lute.db import db
from lute.models.language import Language
from lutanki import chinese, settings as lsettings
from lutanki.web.routes import bp

REOPEN = "Vale ao reabrir a página."


def _segmentation():
    "Segmentation da pasta do plugin, ou None se o plugin não estiver ativo."
    data_dir = chinese.mandarin_data_dir()
    return chinese.Segmentation(data_dir) if data_dir else None


def _no_plugin():
    return jsonify(
        {
            "ok": False,
            "message": "O plugin do mandarim (lute-mandarin) não está instalado.",
        }
    )


@bp.route("/zh", methods=["GET"])
def zh_page():
    "Listas de correção da segmentação."
    seg = _segmentation()
    languages = [
        (lang, lsettings.get_language_settings(db.session, lang))
        for lang in db.session.query(Language).order_by(Language.name).all()
        if chinese.is_chinese(lang)
    ]
    labels = dict(chinese.SCRIPT_LABELS)
    return render_template(
        "lutanki/chinese.html",
        plugin_ok=seg is not None,
        words="\n".join(seg.user_words()) if seg else "",
        rules="\n".join(",".join(p) for p in seg.split_rules()) if seg else "",
        languages=[
            (lang, ls, labels.get(ls.script, ls.script)) for lang, ls in languages
        ],
        opencc_ok=chinese.opencc_available(),
    )


@bp.route("/zh", methods=["POST"])
def zh_save():
    "Grava as duas listas."
    seg = _segmentation()
    if seg is None:
        flash("O plugin do mandarim (lute-mandarin) não está instalado.", "notice")
        return redirect("/lutanki/zh", 302)
    words, bad_words = chinese.parse_word_lines(request.form.get("words"))
    rules, bad_rules = chinese.parse_rule_lines(request.form.get("rules"))
    # Uma palavra não pode estar nas duas listas: a de juntar ganha.
    joined = set(words)
    rules = [p for p in rules if "".join(p) not in joined]
    seg.save(words, rules)
    bad = bad_words + bad_rules
    if bad:
        flash(
            escape("Linhas ignoradas (só caracteres chineses; separar com vírgulas): ")
            + escape(" · ".join(bad)),
            "notice",
        )
    flash(f"Listas salvas. {REOPEN}")
    return redirect("/lutanki/zh", 302)


@bp.route("/zh/join", methods=["POST"])
def zh_join():
    "Juntar sempre a palavra."
    seg = _segmentation()
    if seg is None:
        return _no_plugin()
    word = ((request.get_json(silent=True) or {}).get("text") or "").strip()
    word = word.replace(chinese.ZWS, "")
    try:
        seg.join(word)
    except ValueError as ex:
        return jsonify({"ok": False, "message": str(ex)})
    return jsonify(
        {"ok": True, "message": f"«{word}» vai ficar sempre junta. {REOPEN}"}
    )


@bp.route("/zh/split", methods=["POST"])
def zh_split():
    "Separar a palavra nas partes dadas ('学,习')."
    seg = _segmentation()
    if seg is None:
        return _no_plugin()
    data = request.get_json(silent=True) or {}
    word = (data.get("text") or "").strip().replace(chinese.ZWS, "")
    parts = (data.get("parts") or "").replace("，", ",").split(",")
    try:
        seg.split(word, parts)
    except ValueError as ex:
        return jsonify({"ok": False, "message": str(ex)})
    shown = " / ".join(p.strip() for p in parts if p.strip())
    return jsonify(
        {"ok": True, "message": f"«{word}» vai ser separada: {shown}. {REOPEN}"}
    )
