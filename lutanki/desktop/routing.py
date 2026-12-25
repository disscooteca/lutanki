"""
Decide para onde vai cada navegação das páginas do Lute.

Sem dependência do Qt, para poder testar.

- INTERNAL: páginas do próprio Lute (e about:, data:, blob:, javascript:).
  Ficam onde estão.
- WEB: sites externos (dicionários, tradutores, busca de imagens). Vão para a
  barra lateral, que é uma página de nível superior: assim o X-Frame-Options
  dos sites não se aplica e qualquer dicionário abre.
- SYSTEM: outros esquemas (mailto:, etc.). Vão para o app padrão do sistema.
"""

from urllib.parse import urlsplit, parse_qs

INTERNAL = "internal"
WEB = "web"
SYSTEM = "system"

# Abas da barra lateral.
TAB_DICT = "dict"
TAB_IMAGE = "image"
TAB_AUDIO = "audio"

_INNOCUOUS_SCHEMES = {"about", "data", "blob", "javascript", "qrc"}
_LOCAL_HOSTS = {"127.0.0.1", "localhost"}


def _port(parts):
    "Porta da URL, com o padrão do esquema."
    if parts.port is not None:
        return parts.port
    return {"http": 80, "https": 443}.get(parts.scheme)


def classify(url, base_url):
    """
    Classifica a URL em INTERNAL, WEB ou SYSTEM.

    base_url é a URL do servidor do Lute (ex. http://127.0.0.1:5101).
    """
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme == "" or scheme in _INNOCUOUS_SCHEMES:
        return INTERNAL
    if scheme not in ("http", "https"):
        return SYSTEM

    base = urlsplit(base_url)
    same_host = (parts.hostname or "").lower() in _LOCAL_HOSTS
    if same_host and _port(parts) == _port(base):
        return INTERNAL
    return WEB


def tab_for(url):
    "Escolhe a aba da barra lateral para uma URL externa."
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    path = parts.path.lower()
    query = parse_qs(parts.query)

    if host.endswith("bing.com") and path.startswith("/images"):
        return TAB_IMAGE
    if host.endswith("google.com") and (
        query.get("tbm") == ["isch"] or query.get("udm") == ["2"]
    ):
        return TAB_IMAGE
    if host.endswith("images.google.com"):
        return TAB_IMAGE
    if host.endswith("forvo.com"):
        return TAB_AUDIO
    return TAB_DICT
