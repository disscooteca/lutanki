"""
Dados por língua usados pelo Lutanki: código ISO (Forvo), voz padrão do TTS
e idioma padrão do OCR (Tesseract).

A chave é o nome da língua no Lute (minúsculas). Línguas fora da tabela
funcionam igual, só sem os padrões (o usuário escolhe a voz).
"""

# nome no Lute: (código ISO 639-1, voz padrão do edge-tts)
_LANGS = {
    "afrikaans": ("af", "af-ZA-AdriNeural"),
    "albanian": ("sq", "sq-AL-AnilaNeural"),
    "basque": ("eu", None),
    "bosnian": ("bs", "bs-BA-VesnaNeural"),
    "bulgarian": ("bg", "bg-BG-KalinaNeural"),
    "catalan": ("ca", "ca-ES-JoanaNeural"),
    "chinese": ("zh", "zh-CN-XiaoxiaoNeural"),
    "mandarin chinese": ("zh", "zh-CN-XiaoxiaoNeural"),
    "classical chinese": ("zh", "zh-CN-XiaoxiaoNeural"),
    "croatian": ("hr", "hr-HR-GabrijelaNeural"),
    "czech": ("cs", "cs-CZ-VlastaNeural"),
    "danish": ("da", "da-DK-ChristelNeural"),
    "dutch": ("nl", "nl-NL-ColetteNeural"),
    "english": ("en", "en-US-AriaNeural"),
    "esperanto": ("eo", None),
    "estonian": ("et", "et-EE-AnuNeural"),
    "finnish": ("fi", "fi-FI-NooraNeural"),
    "french": ("fr", "fr-FR-DeniseNeural"),
    "galician": ("gl", "gl-ES-SabelaNeural"),
    "german": ("de", "de-DE-KatjaNeural"),
    "greek": ("el", "el-GR-AthinaNeural"),
    "hungarian": ("hu", "hu-HU-NoemiNeural"),
    "icelandic": ("is", "is-IS-GudrunNeural"),
    "irish": ("ga", "ga-IE-OrlaNeural"),
    "italian": ("it", "it-IT-ElsaNeural"),
    "japanese": ("ja", "ja-JP-NanamiNeural"),
    "korean": ("ko", "ko-KR-SunHiNeural"),
    "latin": ("la", None),
    "latvian": ("lv", "lv-LV-EveritaNeural"),
    "lithuanian": ("lt", "lt-LT-OnaNeural"),
    "macedonian": ("mk", "mk-MK-MarijaNeural"),
    "norwegian": ("no", "nb-NO-PernilleNeural"),
    "polish": ("pl", "pl-PL-ZofiaNeural"),
    "portuguese": ("pt", "pt-BR-FranciscaNeural"),
    "romanian": ("ro", "ro-RO-AlinaNeural"),
    "russian": ("ru", "ru-RU-SvetlanaNeural"),
    "serbian": ("sr", "sr-RS-SophieNeural"),
    "slovak": ("sk", "sk-SK-ViktoriaNeural"),
    "slovene": ("sl", "sl-SI-PetraNeural"),
    "spanish": ("es", "es-ES-ElviraNeural"),
    "swedish": ("sv", "sv-SE-SofieNeural"),
    "turkish": ("tr", "tr-TR-EmelNeural"),
    "ukrainian": ("uk", "uk-UA-PolinaNeural"),
    "welsh": ("cy", "cy-GB-NiaNeural"),
}


# nome no Lute: idioma do Tesseract (pacote apt tesseract-ocr-<código com hífen>)
_OCR = {
    "afrikaans": "afr",
    "albanian": "sqi",
    "basque": "eus",
    "bosnian": "bos",
    "bulgarian": "bul",
    "catalan": "cat",
    "chinese": "chi_sim",
    "mandarin chinese": "chi_sim",
    "classical chinese": "chi_tra",
    "croatian": "hrv",
    "czech": "ces",
    "danish": "dan",
    "dutch": "nld",
    "english": "eng",
    "esperanto": "epo",
    "estonian": "est",
    "finnish": "fin",
    "french": "fra",
    "galician": "glg",
    "german": "deu",
    "greek": "ell",
    "hungarian": "hun",
    "icelandic": "isl",
    "irish": "gle",
    "italian": "ita",
    "japanese": "jpn",
    "korean": "kor",
    "latin": "lat",
    "latvian": "lav",
    "lithuanian": "lit",
    "macedonian": "mkd",
    "norwegian": "nor",
    "polish": "pol",
    "portuguese": "por",
    "romanian": "ron",
    "russian": "rus",
    "serbian": "srp",
    "slovak": "slk",
    "slovene": "slv",
    "spanish": "spa",
    "swedish": "swe",
    "turkish": "tur",
    "ukrainian": "ukr",
    "welsh": "cym",
}


def _lookup(language_name):
    return _LANGS.get((language_name or "").strip().lower(), (None, None))


def iso_code(language_name):
    "Código ISO 639-1 da língua, ou None."
    return _lookup(language_name)[0]


def default_tts_voice(language_name):
    "Voz padrão do edge-tts para a língua, ou None."
    return _lookup(language_name)[1]


def default_audio_sites(language_name):
    """
    Sites de pronúncia usados quando a língua não tem nenhum dicionário
    marcado como "Audio".
    """
    code = iso_code(language_name)
    forvo = "https://forvo.com/word/[LUTE]/"
    if code:
        forvo += f"#{code}"
    return [forvo]


def default_ocr_lang(language_name):
    "Idioma padrão do Tesseract para a língua, ou None."
    return _OCR.get((language_name or "").strip().lower())
