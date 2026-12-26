"""
Configurações do Lutanki: globais (lutanki_settings) e por língua
(lutanki_language_settings).
"""

from dataclasses import dataclass, replace

from sqlalchemy import text

from lutanki.languages import default_ocr_lang, default_tts_voice

# Configurações globais e seus padrões.
DEFAULTS = {
    "anki_enabled": "1",
    "ankiconnect_url": "http://127.0.0.1:8765",
    "auto_ankiweb_sync": "1",
    # Sincronização de volta (Anki → nível no Lute), fase 6.
    "reverse_sync": "1",
    "reverse_level3_days": "3",
    "reverse_level4_days": "7",
    "reverse_level5_days": "21",
    "reverse_known_days": "0",
    # Backup automático, fase 6. backup_dir vazio = <DATAPATH>/backups.
    "backup_enabled": "1",
    "backup_dir": "",
    "backup_keep": "7",
    "backup_book_audio": "0",
}

WELLKNOWN = 99
IGNORED = 98


def get_setting(session, key):
    "Valor de uma configuração global (texto)."
    row = session.execute(
        text("SELECT StValue FROM lutanki_settings WHERE StKey = :k"), {"k": key}
    ).fetchone()
    if row is None:
        return DEFAULTS.get(key)
    return row[0]


def get_bool(session, key):
    "Configuração global booleana."
    return get_setting(session, key) == "1"


def set_setting(session, key, value):
    "Grava uma configuração global (sem commit)."
    if isinstance(value, bool):
        value = "1" if value else "0"
    session.execute(
        text(
            "INSERT INTO lutanki_settings (StKey, StValue) VALUES (:k, :v) "
            "ON CONFLICT(StKey) DO UPDATE SET StValue = excluded.StValue"
        ),
        {"k": key, "v": str(value)},
    )


@dataclass(frozen=True)
class LanguageSettings:
    "Configuração do Anki para uma língua."

    language_id: int
    language_name: str
    anki_enabled: bool = True
    deck_name_override: str = None
    min_status: int = 1
    max_status: int = 5
    reverse: bool = False
    tts_voice_override: str = None
    ocr_lang_override: str = None
    script: str = ""  # chinês: '' (manter), 's', 't', 'tw', 'hk'

    @property
    def ocr_lang(self):
        "Idioma(s) do Tesseract (ex. 'spa' ou 'deu+eng'); None se não houver."
        custom = (self.ocr_lang_override or "").strip()
        if custom:
            return custom
        default = default_ocr_lang(self.language_name)
        if default == "chi_sim" and self.script in ("t", "tw", "hk"):
            return "chi_tra"
        return default

    @property
    def tts_voice(self):
        "Voz do TTS (padrão pela língua; None se não houver)."
        custom = (self.tts_voice_override or "").strip()
        return custom or default_tts_voice(self.language_name)

    @property
    def deck_name(self):
        "Baralho do Anki (padrão Lutanki::<Língua>)."
        custom = (self.deck_name_override or "").strip()
        return custom or f"Lutanki::{self.language_name}"

    def wants_new_note(self, status):
        "Um termo com este status deve gerar nota nova?"
        if status in (WELLKNOWN, IGNORED):
            return False
        return self.min_status <= (status or 0) <= self.max_status


def get_language_settings(session, language):
    "Configuração da língua (padrões se não houver linha)."
    row = session.execute(
        text(
            "SELECT LsAnkiEnabled, LsDeckName, LsMinStatus, LsMaxStatus, LsReverse, "
            "LsTtsVoice, LsOcrLang, LsScript "
            "FROM lutanki_language_settings WHERE LsLgID = :id"
        ),
        {"id": language.id},
    ).fetchone()
    base = LanguageSettings(language.id, language.name)
    if row is None:
        return base
    return replace(
        base,
        anki_enabled=bool(row[0]),
        deck_name_override=row[1],
        min_status=row[2],
        max_status=row[3],
        reverse=bool(row[4]),
        tts_voice_override=row[5],
        ocr_lang_override=row[6],
        script=row[7] or "",
    )


def save_language_settings(session, ls):
    "Grava a configuração da língua (sem commit)."
    session.execute(
        text(
            "INSERT INTO lutanki_language_settings "
            "(LsLgID, LsAnkiEnabled, LsDeckName, LsMinStatus, LsMaxStatus, LsReverse, "
            "LsTtsVoice, LsOcrLang, LsScript) "
            "VALUES (:id, :en, :deck, :mn, :mx, :rev, :voice, :ocr, :script) "
            "ON CONFLICT(LsLgID) DO UPDATE SET LsAnkiEnabled = excluded.LsAnkiEnabled, "
            "LsDeckName = excluded.LsDeckName, LsMinStatus = excluded.LsMinStatus, "
            "LsMaxStatus = excluded.LsMaxStatus, LsReverse = excluded.LsReverse, "
            "LsTtsVoice = excluded.LsTtsVoice, LsOcrLang = excluded.LsOcrLang, "
            "LsScript = excluded.LsScript"
        ),
        {
            "id": ls.language_id,
            "en": int(ls.anki_enabled),
            "deck": (ls.deck_name_override or "").strip() or None,
            "mn": ls.min_status,
            "mx": ls.max_status,
            "rev": int(ls.reverse),
            "voice": (ls.tts_voice_override or "").strip() or None,
            "ocr": (ls.ocr_lang_override or "").strip() or None,
            "script": ls.script or None,
        },
    )
