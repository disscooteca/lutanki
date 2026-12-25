"""
Áudio dos termos: ligar, consultar e remover.

O formulário de um termo novo ainda não tem ID. Nesse caso o áudio fica em
lutanki_pending_audio (língua + texto) e passa para o termo quando ele é
salvo (listener after_flush em lutanki.anki.queue, attach_pending_audio),
como a frase de contexto.
"""

import time

from sqlalchemy import text

from lutanki.anki.queue import PENDING_AUDIO_MAX_AGE, enqueue, normalize_text_lc

ZWS = "\u200b"


def find_term_id(session, language_id, term_text):
    "ID do termo salvo com este texto na língua, ou None."
    row = session.execute(
        text(
            "SELECT WoID FROM words WHERE WoLgID = :lg "
            "AND lower(replace(WoTextLC, :zws, '')) = :lc"
        ),
        {"lg": language_id, "zws": ZWS, "lc": normalize_text_lc(term_text)},
    ).fetchone()
    return row[0] if row else None


def _term_language(session, term_id):
    row = session.execute(
        text("SELECT WoLgID FROM words WHERE WoID = :id"), {"id": term_id}
    ).fetchone()
    return row[0] if row else None


class Target:
    """
    A quem o áudio pertence: um termo salvo (term_id) ou uma palavra ainda
    não salva (language_id + texto).
    """

    def __init__(self, session, term_id=None, language_id=None, term_text=None):
        self.term_id = term_id
        self.language_id = language_id
        self.text_lc = normalize_text_lc(term_text)
        if self.term_id is not None:
            self.language_id = _term_language(session, self.term_id)
            if self.language_id is None:
                self.term_id = None
                self.language_id = language_id
        if self.term_id is None and self.language_id is not None and self.text_lc:
            self.term_id = find_term_id(session, self.language_id, self.text_lc)

    @property
    def valid(self):
        "Tem termo, ou língua + texto."
        return self.term_id is not None or (
            self.language_id is not None and bool(self.text_lc)
        )


def get_audio(session, target):
    "{'file', 'source', 'language_id', 'pending'} ou None."
    if target.term_id is not None:
        row = session.execute(
            text("SELECT TaFile, TaSource FROM lutanki_term_audio WHERE TaWoID = :id"),
            {"id": target.term_id},
        ).fetchone()
        pending = False
    else:
        row = session.execute(
            text(
                "SELECT PaFile, PaSource FROM lutanki_pending_audio "
                "WHERE PaLgID = :lg AND PaTextLC = :lc AND PaCreated >= :oldest"
            ),
            {
                "lg": target.language_id,
                "lc": target.text_lc,
                "oldest": time.time() - PENDING_AUDIO_MAX_AGE,
            },
        ).fetchone()
        pending = True
    if row is None:
        return None
    return {
        "file": row[0],
        "source": row[1],
        "language_id": target.language_id,
        "pending": pending,
    }


def set_audio(session, target, filename, source):
    "Liga o áudio (sem commit). Termos salvos vão para a fila do Anki."
    now = time.time()
    if target.term_id is not None:
        session.execute(
            text(
                "INSERT INTO lutanki_term_audio (TaWoID, TaFile, TaSource, TaCreated) "
                "VALUES (:id, :f, :s, :t) "
                "ON CONFLICT(TaWoID) DO UPDATE SET TaFile = excluded.TaFile, "
                "TaSource = excluded.TaSource, TaCreated = excluded.TaCreated"
            ),
            {"id": target.term_id, "f": filename, "s": source, "t": now},
        )
        enqueue(session, {target.term_id})
        return
    session.execute(
        text(
            "INSERT INTO lutanki_pending_audio "
            "(PaLgID, PaTextLC, PaFile, PaSource, PaCreated) "
            "VALUES (:lg, :lc, :f, :s, :t) "
            "ON CONFLICT(PaLgID, PaTextLC) DO UPDATE SET PaFile = excluded.PaFile, "
            "PaSource = excluded.PaSource, PaCreated = excluded.PaCreated"
        ),
        {
            "lg": target.language_id,
            "lc": target.text_lc,
            "f": filename,
            "s": source,
            "t": now,
        },
    )


def remove_audio(session, target):
    "Tira o áudio do termo (o arquivo fica, pode ser de outro termo)."
    if target.term_id is not None:
        result = session.execute(
            text("DELETE FROM lutanki_term_audio WHERE TaWoID = :id"),
            {"id": target.term_id},
        )
        if result.rowcount:
            enqueue(session, {target.term_id})
    if target.language_id is not None and target.text_lc:
        session.execute(
            text(
                "DELETE FROM lutanki_pending_audio "
                "WHERE PaLgID = :lg AND PaTextLC = :lc"
            ),
            {"lg": target.language_id, "lc": target.text_lc},
        )


def term_audio_file(session, term_id):
    "Nome do arquivo de áudio do termo, ou None."
    row = session.execute(
        text("SELECT TaFile FROM lutanki_term_audio WHERE TaWoID = :id"),
        {"id": term_id},
    ).fetchone()
    return row[0] if row else None
