"""
Lutanki: extensões do Lute v3 (casca desktop, Anki automático, áudio, OCR).

Ver docs/lutanki/PLANO.md e docs/lutanki/ESPECIFICACAO.md.
"""

__version__ = "0.6.0"


def init_app(app):
    """
    Liga o Lutanki ao app Flask do Lute (chamado por lute/app_factory.py).

    Aplica as migrações próprias, registra os listeners da fila do Anki, as
    rotas /lutanki (Anki, áudio, OCR, chinês, estatísticas, backup) e a função de template do bloco de áudio do formulário.
    O worker que envia ao Anki é iniciado só pelo app desktop
    (lutanki.anki.worker.start_worker).
    """
    # pylint: disable=import-outside-toplevel
    from lutanki.db import run_migrations
    from lutanki.anki.queue import install_listeners
    from lutanki.web.routes import bp
    from lutanki.web.audio import term_extras  # registra as rotas de áudio em bp

    # Módulos que só registram rotas em bp: OCR, chinês, estatísticas, backup.
    # pylint: disable=unused-import
    import lutanki.web.ocr  # noqa: F401
    import lutanki.web.chinese  # noqa: F401
    import lutanki.web.stats  # noqa: F401
    import lutanki.web.backup  # noqa: F401

    run_migrations(app.config["DATABASE"])
    install_listeners()
    app.register_blueprint(bp)
    # Bloco de áudio do formulário do termo (lutanki/term_extras.html).
    app.add_template_global(term_extras, "lutanki_term_extras")
