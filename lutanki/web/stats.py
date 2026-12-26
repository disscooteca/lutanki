"""
Página de estatísticas do vocabulário (/lutanki/stats).
"""

from flask import render_template

from lute.db import db
from lutanki import stats
from lutanki.web.routes import bp


@bp.route("/stats", methods=["GET"])
def lutanki_stats():
    "Estatísticas por língua."
    return render_template(
        "lutanki/stats.html",
        languages=stats.language_stats(db.session),
        status_columns=stats.STATUS_COLUMNS,
    )
