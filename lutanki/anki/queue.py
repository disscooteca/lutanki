"""
Fila de envio ao Anki, alimentada por listeners do SQLAlchemy.

Qualquer caminho do Lute que salve termos (formulário, edição em massa,
mudança de status durante a leitura, importação de CSV) passa pelo flush da
sessão, sem alterar o código do Lute.
"""

import logging
import time

from sqlalchemy import event, text

from lute.db import db
from lute.models.term import Term, TermImage

log = logging.getLogger(__name__)

ZWS = "\u200b"
UPSERT = "upsert"
REMOVED = "removed"

# Espera antes de enviar, para juntar edições seguidas do mesmo termo.
DEBOUNCE_SECONDS = 3.0
# Frase do clique vale por este tempo, à espera de o termo ser salvo.
PENDING_CONTEXT_MAX_AGE = 3600
# Áudio escolhido para uma palavra ainda não salva vale por este tempo.
PENDING_AUDIO_MAX_AGE = 3600

_installed = False


def normalize_text_lc(s):
    "Chave de comparação de textos de termo: minúsculas, sem espaços invisíveis."
    return (s or "").replace(ZWS, "").strip().lower()


def enqueue(conn_or_session, term_ids, action=UPSERT, delay=DEBOUNCE_SECONDS):
    "Põe termos na fila (o item existente é substituído e reiniciado)."
    if not term_ids:
        return
    due = time.time() + delay
    conn_or_session.execute(
        text(
            "INSERT INTO lutanki_sync_queue (SqWoID, SqAction, SqDueAt, SqAttempts) "
            "VALUES (:id, :action, :due, 0) "
            "ON CONFLICT(SqWoID) DO UPDATE SET SqAction = excluded.SqAction, "
            "SqDueAt = excluded.SqDueAt, SqAttempts = 0, SqError = NULL"
        ),
        [{"id": i, "action": action, "due": due} for i in sorted(term_ids)],
    )


def save_pending_context(session, language_id, term_text, sentence, book_id, page):
    "Guarda a frase do último clique numa palavra (sem commit)."
    session.execute(
        text(
            "INSERT INTO lutanki_pending_context "
            "(PcLgID, PcTextLC, PcSentence, PcBkID, PcPage, PcCreated) "
            "VALUES (:lg, :lc, :s, :bk, :pg, :t) "
            "ON CONFLICT(PcLgID, PcTextLC) DO UPDATE SET PcSentence = excluded.PcSentence, "
            "PcBkID = excluded.PcBkID, PcPage = excluded.PcPage, PcCreated = excluded.PcCreated"
        ),
        {
            "lg": language_id,
            "lc": normalize_text_lc(term_text),
            "s": sentence.strip(),
            "bk": book_id,
            "pg": page,
            "t": time.time(),
        },
    )


def _attach_pending_context(conn, terms):
    "Copia a frase pendente para os termos que ainda não têm frase."
    oldest = time.time() - PENDING_CONTEXT_MAX_AGE
    for t in terms:
        conn.execute(
            text(
                "INSERT OR IGNORE INTO lutanki_term_context "
                "(TcWoID, TcSentence, TcBkID, TcPage) "
                "SELECT :id, PcSentence, PcBkID, PcPage FROM lutanki_pending_context "
                "WHERE PcLgID = :lg AND PcTextLC = :lc AND PcCreated >= :oldest"
            ),
            {
                "id": t.id,
                "lg": t.language_id,
                "lc": normalize_text_lc(t.text_lc),
                "oldest": oldest,
            },
        )


def attach_pending_audio(conn, terms):
    """
    Passa o áudio pendente para os termos recém-salvos que não têm áudio.

    Chamado pelo listener after_flush, na mesma transação.
    """
    oldest = time.time() - PENDING_AUDIO_MAX_AGE
    for t in terms:
        params = {
            "id": t.id,
            "lg": t.language_id,
            "lc": normalize_text_lc(t.text_lc),
            "oldest": oldest,
        }
        result = conn.execute(
            text(
                "INSERT OR IGNORE INTO lutanki_term_audio "
                "(TaWoID, TaFile, TaSource, TaCreated) "
                "SELECT :id, PaFile, PaSource, PaCreated FROM lutanki_pending_audio "
                "WHERE PaLgID = :lg AND PaTextLC = :lc AND PaCreated >= :oldest"
            ),
            params,
        )
        if result.rowcount:
            conn.execute(
                text(
                    "DELETE FROM lutanki_pending_audio "
                    "WHERE PaLgID = :lg AND PaTextLC = :lc"
                ),
                params,
            )


def _children_of(conn, parent_ids):
    "IDs dos filhos (o campo Pai deles depende do pai)."
    if not parent_ids:
        return set()
    placeholders = ",".join(str(int(i)) for i in parent_ids)
    rows = conn.execute(
        text(f"SELECT WpWoID FROM wordparents WHERE WpParentWoID IN ({placeholders})")
    ).fetchall()
    return {r[0] for r in rows}


def _collect(session):
    "Termos novos/alterados (com o objeto) e IDs de termos apagados."
    changed_terms = []
    changed_ids = set()
    removed_ids = set()

    for obj in session.new:
        if isinstance(obj, Term) and obj.id is not None:
            changed_terms.append(obj)
            changed_ids.add(obj.id)
        elif isinstance(obj, TermImage) and obj.term_id is not None:
            changed_ids.add(obj.term_id)

    for obj in session.dirty:
        if isinstance(obj, Term) and obj.id is not None:
            if session.is_modified(obj):
                changed_terms.append(obj)
                changed_ids.add(obj.id)
        elif isinstance(obj, TermImage) and obj.term_id is not None:
            changed_ids.add(obj.term_id)

    for obj in session.deleted:
        if isinstance(obj, Term) and obj.id is not None:
            removed_ids.add(obj.id)
        elif isinstance(obj, TermImage) and obj.term_id is not None:
            changed_ids.add(obj.term_id)

    return changed_terms, changed_ids - removed_ids, removed_ids


def _after_flush(session, _flush_context):
    """
    Enfileira os termos afetados pelo flush, na mesma transação.

    Nunca deixa uma falha aqui atrapalhar o salvamento do Lute.
    """
    try:
        changed_terms, changed_ids, removed_ids = _collect(session)
        if not (changed_ids or removed_ids):
            return
        conn = session.connection()
        _attach_pending_context(conn, changed_terms)
        attach_pending_audio(conn, changed_terms)
        changed_ids |= _children_of(conn, changed_ids) - removed_ids
        enqueue(conn, changed_ids, UPSERT)
        enqueue(conn, removed_ids, REMOVED)
    except Exception:  # pylint: disable=broad-exception-caught
        log.exception("Lutanki: falha ao enfileirar termos para o Anki")


def install_listeners():
    "Registra os listeners uma única vez por processo."
    global _installed  # pylint: disable=global-statement
    if _installed:
        return
    event.listen(db.session, "after_flush", _after_flush)
    _installed = True


def pending_count(session):
    "Quantos termos estão na fila."
    return session.execute(text("SELECT COUNT(*) FROM lutanki_sync_queue")).scalar()


def enqueue_language(session, language_id):
    "Põe na fila todos os termos de uma língua (reenvio completo)."
    rows = session.execute(
        text("SELECT WoID FROM words WHERE WoLgID = :lg"), {"lg": language_id}
    ).fetchall()
    enqueue(session, {r[0] for r in rows}, UPSERT, delay=0)
    return len(rows)
