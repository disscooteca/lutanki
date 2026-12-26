"""
Ponto de entrada do app desktop: `lutanki` (ou `python -m lutanki.desktop.main`).
"""

import argparse
import logging
import os
import sys

from lutanki.desktop.config import APP_NAME, ensure_config
from lutanki.desktop.server import DEFAULT_PORT

log = logging.getLogger("lutanki")


def _parse_args(argv):
    parser = argparse.ArgumentParser(description="Lutanki: Lute + Anki, no desktop.")
    parser.add_argument(
        "--config",
        help="config.yml a usar (padrão: o do usuário, criado na 1ª execução)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"porta local do servidor (padrão: {DEFAULT_PORT})",
    )
    parser.add_argument("--debug", action="store_true", help="logs detalhados")
    parser.add_argument(
        "--restore",
        metavar="BACKUP.zip",
        help="restaura um backup do Lutanki (com o app fechado) e sai",
    )
    return parser.parse_args(argv)


def restore(zip_path, config_arg=None, out=print):
    """
    Restaura um backup com o app fechado. Devolve o código de saída.
    """
    # pylint: disable=import-outside-toplevel
    from PySide6.QtCore import QLockFile

    from lute.config.app_config import AppConfig
    from lutanki.backup import BackupError, restore_backup

    config = AppConfig(ensure_config(config_arg))
    os.makedirs(config.datapath, exist_ok=True)
    lock = QLockFile(os.path.join(config.datapath, "lutanki.lock"))
    if not lock.tryLock(200):
        out("Feche o Lutanki antes de restaurar um backup.")
        return 1
    try:
        saved = restore_backup(zip_path, config)
    except BackupError as ex:
        out(f"Não restaurado: {ex}")
        return 1
    finally:
        lock.unlock()
    out(f"Backup restaurado em {config.datapath}.")
    out(f"O que havia antes foi guardado em {saved}.")
    return 0


def main(argv=None):
    "Inicia o app desktop."
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if args.restore:
        return restore(args.restore, args.config)

    # O QtWebEngine precisa ser importado antes de criar a QApplication.
    # pylint: disable=import-outside-toplevel
    from PySide6 import QtWebEngineWidgets  # noqa: F401  pylint: disable=unused-import
    from PySide6.QtCore import QCoreApplication, QLockFile
    from PySide6.QtWidgets import QApplication, QMessageBox

    from lute.config.app_config import AppConfig
    from lutanki.desktop.pages import create_profile
    from lutanki.desktop.server import start_server
    from lutanki.desktop.window import MainWindow

    QCoreApplication.setOrganizationName(APP_NAME)
    QCoreApplication.setApplicationName(APP_NAME)
    app = QApplication(sys.argv[:1])

    config_path = ensure_config(args.config)
    datapath = AppConfig(config_path).datapath
    os.makedirs(datapath, exist_ok=True)
    log.info("Configuração: %s", config_path)
    log.info("Dados: %s", datapath)

    lock = QLockFile(os.path.join(datapath, "lutanki.lock"))
    if not lock.tryLock(200):
        QMessageBox.information(None, APP_NAME, "O Lutanki já está aberto.")
        return 1

    try:
        server = start_server(config_path, args.port)
    except Exception as ex:  # pylint: disable=broad-exception-caught
        log.exception("Falha ao iniciar o Lute")
        QMessageBox.critical(
            None, APP_NAME, f"Não foi possível iniciar o Lute:\n\n{ex}"
        )
        lock.unlock()
        return 1

    profile = create_profile(datapath, app)
    window = MainWindow(server, profile)
    window.show()

    code = app.exec()

    from shiboken6 import delete

    window.release_pages()
    delete(window)
    delete(profile)
    server.stop()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
