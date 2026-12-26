"""
Estatísticas do vocabulário (fase 6): palavras por nível, palavras novas por
dia e níveis subidos pelo Anki, por língua.

"Palavra nova no dia X" = WoCreated em X para termos com nível ≠ 0: o Lute
reinicia o WoCreated quando a palavra deixa de ser desconhecida (gatilho
trig_words_update_WoCreated_if_no_longer_unknown).
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import text

STATUS_COLUMNS = [(1, "1"), (2, "2"), (3, "3"), (4, "4"), (5, "5"), (99, "Conhecida")]
IGNORED = 98


@dataclass
class DayBar:
    "Uma coluna do gráfico."

    day: date
    count: int
    height: float = 0.0  # 0 a 100 (%)


@dataclass
class LanguageStats:
    "Números de uma língua."

    language_id: int
    name: str
    by_status: dict = field(default_factory=dict)
    ignored: int = 0
    anki_notes: int = 0
    new_days: list = field(default_factory=list)
    raised_days: list = field(default_factory=list)

    @property
    def total(self):
        "Palavras registradas (níveis 1–5 e conhecida)."
        return sum(self.by_status.values())

    @property
    def learned(self):
        "Nível 5 + conhecida."
        return self.by_status.get(5, 0) + self.by_status.get(99, 0)

    @property
    def new_total(self):
        "Palavras novas no período."
        return sum(b.count for b in self.new_days)

    @property
    def raised_total(self):
        "Níveis subidos pelo Anki no período."
        return sum(b.count for b in self.raised_days)


def _days(today, ndays):
    return [today - timedelta(days=ndays - 1 - i) for i in range(ndays)]


def _bars(counts, days):
    "Colunas para os dias, com altura relativa ao maior valor."
    bars = [DayBar(d, counts.get(d.isoformat(), 0)) for d in days]
    top = max((b.count for b in bars), default=0)
    for b in bars:
        b.height = round(100 * b.count / top, 1) if top else 0.0
    return bars


def _per_language_day(session, sql, params):
    "{lgid: {yyyy-mm-dd: n}}"
    result = {}
    for lgid, day, count in session.execute(text(sql), params).fetchall():
        result.setdefault(lgid, {})[day] = count
    return result


def language_stats(session, ndays=30, today=None):
    "Lista de LanguageStats (só línguas com algum termo), por nome."
    today = today or date.today()
    days = _days(today, ndays)
    since = days[0].isoformat()

    langs = session.execute(
        text("SELECT LgID, LgName FROM languages ORDER BY LgName")
    ).fetchall()
    counts = {}
    for lgid, status, n in session.execute(
        text(
            "SELECT WoLgID, WoStatus, COUNT(*) FROM words WHERE WoStatus <> 0 "
            "GROUP BY WoLgID, WoStatus"
        )
    ).fetchall():
        counts.setdefault(lgid, {})[status] = n
    notes = dict(
        session.execute(
            text(
                "SELECT w.WoLgID, COUNT(*) FROM lutanki_anki_notes a "
                "JOIN words w ON w.WoID = a.AnWoID GROUP BY w.WoLgID"
            )
        ).fetchall()
    )
    new = _per_language_day(
        session,
        "SELECT WoLgID, date(WoCreated, 'localtime') AS d, COUNT(*) FROM words "
        "WHERE WoStatus NOT IN (0, 98) AND date(WoCreated, 'localtime') >= :since "
        "GROUP BY WoLgID, d",
        {"since": since},
    )
    raised = _per_language_day(
        session,
        "SELECT w.WoLgID, date(s.SlAt, 'unixepoch', 'localtime') AS d, COUNT(*) "
        "FROM lutanki_status_log s JOIN words w ON w.WoID = s.SlWoID "
        "WHERE s.SlSource = 'anki' AND date(s.SlAt, 'unixepoch', 'localtime') >= :since "
        "GROUP BY w.WoLgID, d",
        {"since": since},
    )

    result = []
    for lgid, name in langs:
        c = counts.get(lgid, {})
        if not c:
            continue
        result.append(
            LanguageStats(
                language_id=lgid,
                name=name,
                by_status={s: c.get(s, 0) for s, _ in STATUS_COLUMNS},
                ignored=c.get(IGNORED, 0),
                anki_notes=notes.get(lgid, 0),
                new_days=_bars(new.get(lgid, {}), days),
                raised_days=_bars(raised.get(lgid, {}), days),
            )
        )
    return result
