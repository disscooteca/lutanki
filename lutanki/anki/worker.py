"""
Esvazia a fila de envio ao Anki numa thread.

Regras (ESPECIFICACAO.md §7.5):
- Nota nova só para termos com status na faixa da língua (98/99 nunca).
- Nota existente é sempre atualizada (inclusive a etiqueta de nível).
- Termo apagado: a nota ganha a etiqueta lutanki::removido; nada é apagado.
- Anki fechado: os itens ficam na fila.
- Sincronização de volta (reverse_sync.py): ao conectar e a cada 30 min,
  os intervalos dos cartões sobem os níveis no Lute.
"""

import logging
import threading
import time
from dataclasses import dataclass, field, asdict

from sqlalchemy import text

from lute.db import db
from lute.models.term import Term
from lutanki import settings as lsettings
from lutanki.anki.client import AnkiConnectClient, AnkiError, AnkiOffline
from lutanki.anki.fields import build_note, merge_tags
from lutanki.anki.notetype import MODEL_NAME, ensure_model
from lutanki.anki.queue import REMOVED, pending_count
from lutanki.anki.reverse_sync import run_reverse_sync, thresholds_from_settings

log = logging.getLogger(__name__)

BATCH_SIZE = 25
MAX_BACKOFF = 600
FAILED_AFTER = 5
AUTO_SYNC_MIN_INTERVAL = 600
REMOVED_TAG = "lutanki::removido"
REVERSE_INTERVAL = 1800


@dataclass
class SyncStatus:
    "Estado da integração, para a barra de status e a página de status."

    state: str = "starting"  # starting | online | offline | disabled | error
    pending: int = 0
    failed: int = 0
    sent_total: int = 0
    last_sent_at: float = None
    last_ankiweb_sync_at: float = None
    message: str = ""
    recent: list = field(default_factory=list)  # últimos envios
    last_reverse_at: float = None
    last_reverse_cards: int = 0
    last_reverse_raised: int = 0
    reverse_raised_total: int = 0
    reverse_message: str = ""

    def to_dict(self):
        "Cópia serializável."
        return asdict(self)


def _backoff(attempts):
    return min(MAX_BACKOFF, 5 * (2 ** max(0, attempts - 1)))


class AnkiSync:
    """
    Uma rodada de processamento da fila. Precisa de app context.
    Separada da thread para poder ser testada diretamente.
    """

    def __init__(self, datapath, client_factory=None, clock=time.time):
        self.datapath = datapath
        self._client_factory = client_factory or AnkiConnectClient
        self._clock = clock
        self._prepared_url = None
        self._decks_ok = set()
        self._reverse_requested = False
        self.status = SyncStatus()

    def request_reverse_sync(self):
        "Faz a sincronização de volta na próxima rodada (botão da página)."
        self._reverse_requested = True

    # Fila -----------------------------------------------------------------

    def _due_items(self, session):
        return session.execute(
            text(
                "SELECT SqWoID, SqAction, SqAttempts FROM lutanki_sync_queue "
                "WHERE SqDueAt <= :now ORDER BY SqDueAt LIMIT :n"
            ),
            {"now": self._clock(), "n": BATCH_SIZE},
        ).fetchall()

    def _done(self, session, woid):
        session.execute(
            text("DELETE FROM lutanki_sync_queue WHERE SqWoID = :id"), {"id": woid}
        )
        session.commit()

    def _failed(self, session, woid, attempts, error):
        session.execute(
            text(
                "UPDATE lutanki_sync_queue SET SqAttempts = :a, SqError = :e, "
                "SqDueAt = :due WHERE SqWoID = :id"
            ),
            {
                "a": attempts,
                "e": str(error)[:500],
                "due": self._clock() + _backoff(attempts),
                "id": woid,
            },
        )
        session.commit()

    # Vínculos termo ↔ nota -------------------------------------------------

    @staticmethod
    def _mapping(session, woid):
        return session.execute(
            text(
                "SELECT AnNoteID, AnDeck, AnHash FROM lutanki_anki_notes "
                "WHERE AnWoID = :id"
            ),
            {"id": woid},
        ).fetchone()

    def _save_mapping(self, session, woid, note_id, deck, digest):
        session.execute(
            text(
                "INSERT INTO lutanki_anki_notes (AnWoID, AnNoteID, AnDeck, AnHash, AnSyncedAt) "
                "VALUES (:w, :n, :d, :h, :t) ON CONFLICT(AnWoID) DO UPDATE SET "
                "AnNoteID = excluded.AnNoteID, AnDeck = excluded.AnDeck, "
                "AnHash = excluded.AnHash, AnSyncedAt = excluded.AnSyncedAt"
            ),
            {"w": woid, "n": note_id, "d": deck, "h": digest, "t": self._clock()},
        )

    # Processamento ---------------------------------------------------------

    def _prepare(self, client, url):
        if self._prepared_url != url:
            ensure_model(client)
            self._decks_ok = set()
            self._prepared_url = url

    def _ensure_deck(self, client, deck):
        if deck not in self._decks_ok:
            client.create_deck(deck)
            self._decks_ok.add(deck)

    def _mark_removed(self, session, client, woid, mapping):
        if mapping is not None:
            client.add_tags([mapping[0]], REMOVED_TAG)
            session.execute(
                text("DELETE FROM lutanki_anki_notes WHERE AnWoID = :id"), {"id": woid}
            )
        return mapping is not None

    def _find_existing(self, client, mapping, key):
        "(note_id, info) da nota existente, se houver."
        if mapping is not None:
            info = client.notes_info([mapping[0]])
            if info and info[0].get("noteId"):
                return mapping[0], info[0]
        found = client.find_notes(f'"note:{MODEL_NAME}" "Key:{key}"')
        if found:
            info = client.notes_info([found[0]])
            return found[0], (info[0] if info else {})
        return None, None

    def process_item(self, session, client, woid, action):
        """
        Processa um termo da fila. Devolve True se algo foi enviado ao Anki.
        """
        mapping = self._mapping(session, woid)
        term = None if action == REMOVED else db.session.get(Term, woid)
        if term is None:
            return self._mark_removed(session, client, woid, mapping)

        lang_settings = lsettings.get_language_settings(session, term.language)
        if not lang_settings.anki_enabled:
            return False
        if mapping is None and not lang_settings.wants_new_note(term.status):
            return False

        payload = build_note(session, term, lang_settings, self.datapath)
        digest = payload.digest()
        if mapping is not None and mapping[2] == digest:
            return False

        self._ensure_deck(client, payload.deck)
        for filename, path in payload.media:
            client.store_media_file(filename, path)

        note_id, info = self._find_existing(client, mapping, payload.key)
        if note_id is not None:
            tags = merge_tags(payload.tags, info.get("tags", []))
            client.update_note(note_id, payload.fields, tags)
            cards = info.get("cards") or []
            if cards:
                client.change_deck(cards, payload.deck)
        else:
            note_id = client.add_note(
                payload.deck, MODEL_NAME, payload.fields, payload.tags
            )

        self._save_mapping(session, woid, note_id, payload.deck, digest)
        self._remember(term, note_id)
        return True

    def _remember(self, term, note_id):
        self.status.recent.insert(
            0,
            {
                "term": (term.text or "").replace("\u200b", ""),
                "language": term.language.name,
                "note_id": note_id,
                "at": self._clock(),
            },
        )
        del self.status.recent[20:]

    def _refresh_counts(self, session):
        self.status.pending = pending_count(session)
        self.status.failed = session.execute(
            text("SELECT COUNT(*) FROM lutanki_sync_queue WHERE SqAttempts >= :n"),
            {"n": FAILED_AFTER},
        ).scalar()

    def run_once(self):
        """
        Uma rodada: verifica o Anki, envia até BATCH_SIZE termos vencidos e,
        se houve envio, pede a sincronização com o AnkiWeb (no máximo a cada
        10 min). Devolve o estado.
        """
        session = db.session
        try:
            if not lsettings.get_bool(session, "anki_enabled"):
                self.status.state = "disabled"
                self.status.message = "Envio ao Anki desativado"
                return self.status.state

            url = lsettings.get_setting(session, "ankiconnect_url")
            client = self._client_factory(url)
            try:
                client.version()
                self._prepare(client, url)
            except AnkiOffline:
                self._prepared_url = None
                self.status.state = "offline"
                self.status.message = "Anki fechado"
                return self.status.state

            self.status.state = "online"
            self.status.message = ""
            sent = 0
            for woid, action, attempts in self._due_items(session):
                try:
                    if self.process_item(session, client, woid, action):
                        sent += 1
                    self._done(session, woid)
                except AnkiOffline:
                    session.rollback()
                    self._prepared_url = None
                    self.status.state = "offline"
                    self.status.message = "Anki fechado"
                    break
                except Exception as ex:  # pylint: disable=broad-exception-caught
                    session.rollback()
                    log.warning("Falha ao enviar termo %s ao Anki: %s", woid, ex)
                    self._failed(session, woid, attempts + 1, ex)
                    self.status.message = str(ex)[:200]

            if sent:
                self.status.sent_total += sent
                self.status.last_sent_at = self._clock()
                self._maybe_ankiweb_sync(session, client)
            if self.status.state == "online":
                self._maybe_reverse_sync(session, client)
            return self.status.state
        except Exception as ex:  # pylint: disable=broad-exception-caught
            session.rollback()
            log.exception("Erro na sincronização com o Anki")
            self.status.state = "error"
            self.status.message = str(ex)[:200]
            return self.status.state
        finally:
            try:
                self._refresh_counts(session)
            except Exception:  # pylint: disable=broad-exception-caught
                session.rollback()

    def _maybe_reverse_sync(self, session, client):
        "Sobe os níveis pelos intervalos do Anki, se estiver na hora."
        last = self.status.last_reverse_at
        enabled = lsettings.get_bool(session, "reverse_sync")
        due = enabled and (last is None or self._clock() - last >= REVERSE_INTERVAL)
        if not (due or self._reverse_requested):
            return
        self._reverse_requested = False
        # Traz do AnkiWeb as revisões feitas no celular antes de ler.
        self._maybe_ankiweb_sync(session, client)
        try:
            result = run_reverse_sync(
                session, client, thresholds_from_settings(session), self._clock
            )
        except AnkiOffline:
            session.rollback()
            self._prepared_url = None
            self.status.state = "offline"
            self.status.message = "Anki fechado"
            self._reverse_requested = True  # tenta de novo quando voltar
            return
        except Exception as ex:  # pylint: disable=broad-exception-caught
            session.rollback()
            log.warning("Sincronização de volta falhou: %s", ex)
            self.status.reverse_message = str(ex)[:200]
            self.status.last_reverse_at = self._clock()
            return
        self.status.last_reverse_at = self._clock()
        self.status.last_reverse_cards = result.cards
        self.status.last_reverse_raised = len(result.raised)
        self.status.reverse_raised_total += len(result.raised)
        self.status.reverse_message = ""

    def _maybe_ankiweb_sync(self, session, client):
        if not lsettings.get_bool(session, "auto_ankiweb_sync"):
            return
        last = self.status.last_ankiweb_sync_at
        if last is not None and self._clock() - last < AUTO_SYNC_MIN_INTERVAL:
            return
        try:
            client.sync()
            self.status.last_ankiweb_sync_at = self._clock()
        except (AnkiError, AnkiOffline) as ex:
            # Ex.: não logado no AnkiWeb. Não impede os envios.
            log.info("Sincronização com o AnkiWeb não feita: %s", ex)
            self.status.last_ankiweb_sync_at = self._clock()


class AnkiWorker(threading.Thread):
    "Thread que roda AnkiSync.run_once periodicamente."

    INTERVAL_ONLINE = 2.0
    INTERVAL_OFFLINE = 15.0

    def __init__(self, app, sync=None):
        super().__init__(name="lutanki-anki", daemon=True)
        self.app = app
        self.sync = sync or AnkiSync(app.config["DATAPATH"])
        self._wake = threading.Event()
        self._stopping = threading.Event()
        self._lock = threading.Lock()
        self._status = self.sync.status.to_dict()

    def run(self):
        while not self._stopping.is_set():
            with self.app.app_context():
                state = self.sync.run_once()
                with self._lock:
                    self._status = self.sync.status.to_dict()
                db.session.remove()
            interval = (
                self.INTERVAL_OFFLINE if state == "offline" else self.INTERVAL_ONLINE
            )
            self._wake.wait(interval)
            self._wake.clear()

    def wake(self):
        "Processa a fila agora (ex.: botão Enviar agora)."
        self._wake.set()

    def request_reverse_sync(self):
        "Sincronização de volta agora (botão da página de status)."
        self.sync.request_reverse_sync()
        self._wake.set()

    def stop(self, timeout=3.0):
        "Pede para parar e espera um pouco a rodada atual terminar."
        self._stopping.set()
        self._wake.set()
        self.join(timeout)

    def status(self):
        "Cópia do último estado (thread-safe)."
        with self._lock:
            return dict(self._status)


_worker = None


def start_worker(app):
    "Inicia o worker (uma vez por processo)."
    global _worker  # pylint: disable=global-statement
    if _worker is None or not _worker.is_alive():
        _worker = AnkiWorker(app)
        _worker.start()
    return _worker


def get_worker():
    "Worker em execução, ou None (ex.: Lute rodando sem o app desktop)."
    return _worker
