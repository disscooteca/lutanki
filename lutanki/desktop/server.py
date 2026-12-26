"""
Servidor do Lute (Flask + waitress) rodando numa thread do app desktop.
"""

import errno
import logging
import threading
from dataclasses import dataclass

from waitress import create_server

from lute.app_factory import create_app, data_initialization
from lute.db import db
from lutanki.anki.worker import start_worker
from lutanki.backup import start_backup_worker

log = logging.getLogger(__name__)

HOST = "127.0.0.1"
# Porta diferente da padrão do Lute (5001), para não colidir com um Lute
# rodando no navegador. A porta é estável porque o armazenamento local do
# navegador (localStorage) é separado por porta.
DEFAULT_PORT = 5101


@dataclass
class RunningServer:
    "Servidor em execução."

    url: str
    port: int
    app: object
    _server: object
    _thread: threading.Thread
    worker: object = None
    backup_worker: object = None

    def stop(self):
        "Para os workers (Anki, backup) e fecha o socket (as threads são daemon)."
        if self.worker is not None:
            self.worker.stop()
        if self.backup_worker is not None:
            self.backup_worker.stop()
        try:
            self._server.close()
        except Exception:  # pylint: disable=broad-exception-caught
            log.exception("Erro ao fechar o servidor")


def _log_output(s):
    "Saída das mensagens de inicialização do Lute."
    lines = s if isinstance(s, list) else str(s).split("\n")
    for line in lines:
        if line.strip():
            log.info(line.strip())


def _bind(app, port):
    "Cria o servidor na porta pedida; se ocupada, numa porta livre qualquer."
    try:
        return create_server(app, host=HOST, port=port, threads=8)
    except OSError as err:
        if err.errno != errno.EADDRINUSE:
            raise
        log.warning("Porta %s ocupada; usando uma porta livre.", port)
        return create_server(app, host=HOST, port=0, threads=8)


def start_server(config_path, port=DEFAULT_PORT, anki_worker=True, backup_worker=True):
    """
    Cria o app do Lute, inicializa os dados e começa a servir numa thread.
    Também inicia o worker que envia as palavras ao Anki e o do backup diário.

    O socket já está escutando quando esta função retorna.
    """
    app = create_app(config_path, output_func=_log_output)
    with app.app_context():
        data_initialization(db.session, _log_output)

    server = _bind(app, port)
    actual_port = server.effective_port
    thread = threading.Thread(target=server.run, name="lute-server", daemon=True)
    thread.start()
    url = f"http://{HOST}:{actual_port}"
    log.info("Lute servindo em %s", url)
    worker = start_worker(app) if anki_worker else None
    bworker = start_backup_worker(app) if backup_worker else None
    return RunningServer(url, actual_port, app, server, thread, worker, bworker)
