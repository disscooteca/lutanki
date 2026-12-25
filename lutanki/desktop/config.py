"""
Arquivo de configuração e diretórios do app desktop.

O app desktop usa a própria configuração (não a lute/config/config.yml de
desenvolvimento), para que os dados de uso diário fiquem separados do banco de
testes do Lute.
"""

import os
from platformdirs import PlatformDirs

APP_NAME = "Lutanki"

_dirs = PlatformDirs(APP_NAME, appauthor=False)


def data_dir():
    "Diretório de dados do usuário (banco, mídias, perfil do navegador)."
    return _dirs.user_data_dir


def config_dir():
    "Diretório do config.yml do app desktop."
    return _dirs.user_config_dir


def default_config_content(datapath):
    "Conteúdo do config.yml criado na primeira execução."
    return "\n".join(
        [
            "# Configuração do Lutanki (gerada na primeira execução).",
            "ENV: prod",
            "DBNAME: lutanki.db",
            f"DATAPATH: {datapath}",
            "",
        ]
    )


def ensure_config(config_path=None):
    """
    Devolve o caminho do config.yml a usar.

    Se config_path for dado, ele precisa existir. Senão, usa (e cria se
    preciso) o config.yml no diretório de configuração do usuário.
    """
    if config_path is not None:
        if not os.path.exists(config_path):
            raise FileNotFoundError(f"Configuração não encontrada: {config_path}")
        return config_path

    path = os.path.join(config_dir(), "config.yml")
    if not os.path.exists(path):
        os.makedirs(config_dir(), exist_ok=True)
        os.makedirs(data_dir(), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(default_config_content(data_dir()))
    return path
