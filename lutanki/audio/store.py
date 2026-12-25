"""
Arquivos de áudio: validação, download e gravação em disco.

Os arquivos ficam em <DATAPATH>/lutanki_audio/<LgID>/<sha1[:20]><ext>: o
nome vem do conteúdo, então o mesmo áudio nunca é gravado duas vezes.
"""

import hashlib
import os
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit

AUDIO_DIRNAME = "lutanki_audio"
MAX_BYTES = 15 * 1024 * 1024

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

AUDIO_URL_RE = re.compile(r"\.(mp3|ogg|oga|opus|wav|m4a|webm|flac|aac)(\?|#|$)", re.I)

_CONTENT_TYPES = {
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/ogg": ".ogg",
    "audio/opus": ".opus",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/webm": ".webm",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/aac": ".aac",
    "audio/flac": ".flac",
    "audio/x-flac": ".flac",
    "video/webm": ".webm",
    "application/ogg": ".ogg",
}


class AudioError(Exception):
    "Falha ao obter ou gravar um áudio (mensagem para o usuário)."


def _sniff(data):
    "Extensão pelo conteúdo (bytes mágicos), ou None."
    head = data[:16]
    if head.startswith(b"ID3"):
        return ".mp3"
    if len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0:
        # Frame MPEG (mp3) ou ADTS (aac).
        return ".aac" if (head[1] & 0x06) == 0 else ".mp3"
    if head.startswith(b"OggS"):
        return ".ogg"
    if head.startswith(b"RIFF") and head[8:12] == b"WAVE":
        return ".wav"
    if head.startswith(b"fLaC"):
        return ".flac"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return ".webm"
    if head[4:8] == b"ftyp":
        return ".m4a"
    return None


def guess_extension(data, content_type=None, url=None):
    """
    Extensão do áudio, ou None se não parecer áudio.

    O conteúdo manda; o tipo e a URL só servem quando o conteúdo é ambíguo.
    """
    sniffed = _sniff(data)
    if sniffed:
        return sniffed
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype.startswith("text/") or ctype in ("application/json",):
        return None
    if ctype in _CONTENT_TYPES:
        return _CONTENT_TYPES[ctype]
    m = AUDIO_URL_RE.search(urlsplit(url or "").path + "?")
    if m and ctype in ("", "application/octet-stream", "binary/octet-stream"):
        return "." + m.group(1).lower()
    return None


def audio_dir(datapath, language_id):
    "Pasta dos áudios de uma língua."
    return os.path.join(datapath, AUDIO_DIRNAME, str(int(language_id)))


def audio_path(datapath, language_id, filename):
    "Caminho de um arquivo de áudio (o nome é validado)."
    if not re.fullmatch(r"[0-9a-f]{20}\.[a-z0-9]{2,5}", filename or ""):
        raise AudioError("Nome de arquivo de áudio inválido.")
    return os.path.join(audio_dir(datapath, language_id), filename)


def save_audio(datapath, language_id, data, content_type=None, url=None):
    "Grava o áudio e devolve o nome do arquivo."
    if not data:
        raise AudioError("O áudio veio vazio.")
    if len(data) > MAX_BYTES:
        raise AudioError("O áudio é grande demais (máximo 15 MB).")
    ext = guess_extension(data, content_type, url)
    if ext is None:
        raise AudioError("O arquivo não parece ser um áudio.")
    filename = hashlib.sha1(data).hexdigest()[:20] + ext
    folder = audio_dir(datapath, language_id)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, filename)
    if not os.path.exists(path):
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    return filename


def download(url, referer=None, timeout=20):
    "Baixa uma URL de áudio. Devolve (bytes, content-type)."
    if urlsplit(url or "").scheme not in ("http", "https"):
        raise AudioError("Só dá para baixar áudios de endereços http(s).")
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "audio/*,*/*;q=0.8",
    }
    if referer and urlsplit(referer).scheme in ("http", "https"):
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read(MAX_BYTES + 1)
            ctype = resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as ex:
        raise AudioError(f"O site recusou o download (HTTP {ex.code}).") from ex
    except (urllib.error.URLError, OSError) as ex:
        reason = getattr(ex, "reason", ex)
        raise AudioError(f"Não consegui baixar o áudio: {reason}") from ex
    return data, ctype
