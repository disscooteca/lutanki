"""
Chamada ao Tesseract (programa do sistema, `apt install tesseract-ocr`).

O caminho pode ser trocado pela variável de ambiente LUTANKI_TESSERACT.
"""

import os
import re
import shutil
import subprocess

from lutanki.ocr import OcrError

TIMEOUT = 300  # segundos por página
# Segmentação da página: "single" = uma coluna (livros; --psm 4, que também
# acerta o coreano, onde o automático falha); "auto" = detecta colunas (--psm 3).
LAYOUTS = {"single": "4", "auto": "3"}
_LANG_RE = re.compile(r"^[A-Za-z0-9_]+(\+[A-Za-z0-9_]+)*$")
# Escritas sem espaço entre as palavras.
_CJK_LANGS = {"chi_sim", "chi_tra", "chi_sim_vert", "chi_tra_vert", "jpn", "jpn_vert"}


def command():
    "Caminho do tesseract, ou None se não estiver instalado."
    custom = os.environ.get("LUTANKI_TESSERACT", "").strip()
    if custom:
        return custom if os.path.exists(custom) else None
    return shutil.which("tesseract")


def apt_package(lang):
    "Pacote apt de um idioma do Tesseract (chi_sim → tesseract-ocr-chi-sim)."
    return "tesseract-ocr-" + lang.lower().replace("_", "-")


def install_hint(langs=()):
    "Comando apt para instalar o Tesseract e os idiomas."
    pkgs = ["tesseract-ocr"] + [apt_package(lg) for lg in langs]
    return "sudo apt install " + " ".join(pkgs)


def split_langs(lang_spec):
    "'deu+eng' → ['deu', 'eng']."
    return [p for p in (lang_spec or "").split("+") if p]


def valid_lang_spec(lang_spec):
    "O texto tem o formato de idiomas do Tesseract (ex. 'spa' ou 'deu+eng')?"
    return bool(lang_spec) and bool(_LANG_RE.match(lang_spec))


def is_cjk(lang_spec):
    "O idioma é de escrita sem espaços (chinês, japonês)?"
    return any(lg in _CJK_LANGS for lg in split_langs(lang_spec))


def installed_langs():
    "Idiomas instalados (conjunto); vazio se o tesseract não existir."
    cmd = command()
    if cmd is None:
        return set()
    try:
        out = subprocess.run(
            [cmd, "--list-langs"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    langs = set()
    for line in (out.stdout or "").splitlines():
        line = line.strip()
        if line and not line.startswith("List of") and " " not in line:
            langs.add(line)
    return langs


def check(lang_spec):
    """
    Confere se dá para fazer OCR com estes idiomas. Lança OcrError com o
    comando de instalação se faltar o tesseract ou algum idioma.
    """
    if not valid_lang_spec(lang_spec):
        raise OcrError(
            "Escolha o idioma do OCR da língua em Lutanki → Configurações "
            "(ex. spa, deu ou chi_sim)."
        )
    langs = split_langs(lang_spec)
    if command() is None:
        raise OcrError(
            "O Tesseract (programa de OCR) não está instalado. Instale com: "
            + install_hint(langs)
        )
    missing = [lg for lg in langs if lg not in installed_langs()]
    if missing:
        pkgs = " ".join(apt_package(lg) for lg in missing)
        raise OcrError(
            f"Falta o idioma {', '.join(missing)} do Tesseract. "
            f"Instale com: sudo apt install {pkgs}"
        )


def ocr_image(image_path, lang_spec, dpi=300, single_thread=False, layout="single"):
    "Texto de uma imagem (qualquer formato que o Tesseract leia)."
    cmd = command()
    if cmd is None:
        raise OcrError(
            "O Tesseract (programa de OCR) não está instalado. Instale com: "
            + install_hint(split_langs(lang_spec))
        )
    args = [cmd, str(image_path), "stdout", "-l", lang_spec, "--dpi", str(dpi)]
    args += ["--psm", LAYOUTS.get(layout, LAYOUTS["single"])]
    if is_cjk(lang_spec):
        args += ["-c", "preserve_interword_spaces=1"]
    env = dict(os.environ)
    if single_thread:
        # Várias páginas rodam em paralelo; cada tesseract usa um núcleo.
        env["OMP_THREAD_LIMIT"] = "1"
    try:
        out = subprocess.run(
            args, capture_output=True, timeout=TIMEOUT, check=False, env=env
        )
    except subprocess.TimeoutExpired as ex:
        raise OcrError("O OCR de uma página demorou demais.") from ex
    except OSError as ex:
        raise OcrError(f"Não foi possível rodar o Tesseract: {ex}") from ex
    if out.returncode != 0:
        err = out.stderr.decode("utf-8", "replace").strip().splitlines()
        detail = err[-1] if err else f"código {out.returncode}"
        raise OcrError(f"O Tesseract falhou: {detail}")
    return out.stdout.decode("utf-8", "replace")
