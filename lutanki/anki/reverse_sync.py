"""
Sincronização de volta: o intervalo do cartão no Anki sobe o nível da
palavra no Lute (ESPECIFICACAO.md §7.6).

- Lê o cartão "Reconhecer" (o 1º modelo) de cada nota Lutanki.
- Intervalo ≥ limite → nível (padrão: 3 dias → 3, 7 → 4, 21 → 5; "conhecida"
  desligado). Só sobe, nunca desce, e nunca mexe em "ignorar" (98) nem em
  "conhecida" (99).
- A mudança vai por SQL (sem disparar o listener da fila), fica registrada em
  lutanki_status_log e põe o termo na fila, para a etiqueta nivel::N da nota
  acompanhar. Não há ciclo: a nota atualizada não muda o intervalo.
"""

import re
import time
from dataclasses import dataclass, field

from sqlalchemy import text

from lutanki import settings as lsettings
from lutanki.anki.notetype import MODEL_NAME
from lutanki.anki.queue import enqueue

CARDS_CHUNK = 500
_KEY_RE = re.compile(r"^lt(\d+)$")

WELLKNOWN = lsettings.WELLKNOWN
IGNORED = lsettings.IGNORED


@dataclass
class Thresholds:
    "Dias de intervalo para cada nível (0 = não usa)."

    level3: int = 3
    level4: int = 7
    level5: int = 21
    known: int = 0

    def level_for(self, interval_days):
        "Nível alvo para o intervalo, ou None."
        steps = [(self.known, WELLKNOWN), (self.level5, 5), (self.level4, 4)]
        steps.append((self.level3, 3))
        for days, level in steps:
            if days and interval_days >= days:
                return level
        return None


def thresholds_from_settings(session):
    "Limites configurados em lutanki_settings."

    def _int(key):
        try:
            return max(0, int(lsettings.get_setting(session, key) or 0))
        except ValueError:
            return 0

    return Thresholds(
        level3=_int("reverse_level3_days"),
        level4=_int("reverse_level4_days"),
        level5=_int("reverse_level5_days"),
        known=_int("reverse_known_days"),
    )


def _rank(status):
    "Ordem dos níveis para 'só sobe' (99 acima de 5)."
    return 6 if status == WELLKNOWN else status


@dataclass
class ReverseResult:
    "Resultado de uma rodada."

    cards: int = 0
    raised: list = field(default_factory=list)  # (woid, antes, depois)


def _card_intervals(client):
    "{woid: intervalo em dias} dos cartões Reconhecer das notas Lutanki."
    card_ids = client.find_cards(f'"note:{MODEL_NAME}" card:1')
    intervals = {}
    for start in range(0, len(card_ids), CARDS_CHUNK):
        for info in client.cards_info(card_ids[start : start + CARDS_CHUNK]):
            key = ((info.get("fields") or {}).get("Key") or {}).get("value", "")
            m = _KEY_RE.match(key.strip())
            if not m:
                continue
            # Intervalo negativo = segundos (cartão em aprendizado).
            days = max(0, int(info.get("interval") or 0))
            woid = int(m.group(1))
            intervals[woid] = max(days, intervals.get(woid, 0))
    return intervals


def run_reverse_sync(session, client, thresholds, clock=time.time):
    """
    Uma rodada: lê os intervalos e sobe os níveis (com commit). Devolve um
    ReverseResult.
    """
    intervals = _card_intervals(client)
    result = ReverseResult(cards=len(intervals))
    targets = {}
    for woid, days in intervals.items():
        level = thresholds.level_for(days)
        if level is not None:
            targets[woid] = level
    if not targets:
        return result

    ids = sorted(targets)
    current = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        params = {f"i{n}": woid for n, woid in enumerate(chunk)}
        placeholders = ", ".join(f":i{n}" for n in range(len(chunk)))
        rows = session.execute(
            text(f"SELECT WoID, WoStatus FROM words WHERE WoID IN ({placeholders})"),
            params,
        ).fetchall()
        current.update({r[0]: r[1] for r in rows})

    now = clock()
    for woid, level in targets.items():
        old = current.get(woid)
        if old is None or old in (0, IGNORED, WELLKNOWN):
            continue
        if _rank(level) <= _rank(old):
            continue
        updated = session.execute(
            text(
                "UPDATE words SET WoStatus = :new WHERE WoID = :id AND WoStatus = :old"
            ),
            {"new": level, "id": woid, "old": old},
        ).rowcount
        if not updated:
            continue
        session.execute(
            text(
                "INSERT INTO lutanki_status_log (SlWoID, SlOld, SlNew, SlSource, SlAt) "
                "VALUES (:id, :old, :new, 'anki', :at)"
            ),
            {"id": woid, "old": old, "new": level, "at": now},
        )
        result.raised.append((woid, old, level))
    if result.raised:
        enqueue(session, [r[0] for r in result.raised])
    session.commit()
    return result
