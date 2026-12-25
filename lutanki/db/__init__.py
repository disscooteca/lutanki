"""
Banco do Lutanki: migrações próprias, aplicadas com o migrador do Lute.

As tabelas do Lutanki têm o prefixo lutanki_ e nenhuma tabela do Lute é
alterada. O controle das migrações aplicadas fica na tabela _migrations do
Lute (os nomes dos arquivos têm o prefixo lutanki_, sem colisão).
"""

import os
import sqlite3

from lute.db.setup.migrator import SqliteMigrator

_HERE = os.path.dirname(__file__)
MIGRATIONS_DIR = os.path.join(_HERE, "migrations")
REPEATABLE_DIR = os.path.join(_HERE, "repeatable")


def run_migrations(dbfilename):
    "Aplica as migrações pendentes do Lutanki ao banco."
    migrator = SqliteMigrator(MIGRATIONS_DIR, REPEATABLE_DIR)
    conn = sqlite3.connect(dbfilename)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS _migrations "
            "(filename VARCHAR(255) NOT NULL, PRIMARY KEY (filename))"
        )
        if migrator.has_migrations(conn):
            migrator.do_migration(conn)
    finally:
        conn.close()
