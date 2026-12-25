"""
Lutanki: extensões do Lute v3 (casca desktop, Anki automático, áudio, OCR).

Ver docs/lutanki/PLANO.md e docs/lutanki/ESPECIFICACAO.md.
"""

__version__ = "0.2.0"


def init_app(app):
    """
    Liga o Lutanki ao app Flask do Lute (chamado por lute/app_factory.py).

    Aplica as migrações próprias, registra os listeners da fila do Anki e as
    rotas /lutanki. O worker que envia ao Anki é iniciado só pelo app desktop
    (lutanki.anki.worker.start_worker).
    """
    # pylint: disable=import-outside-toplevel
    from lutanki.db import run_migrations
    from lutanki.anki.queue import install_listeners
    from lutanki.web.routes import bp

    run_migrations(app.config["DATABASE"])
    install_listeners()
    app.register_blueprint(bp)
