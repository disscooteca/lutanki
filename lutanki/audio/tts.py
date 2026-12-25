"""
Voz sintética (TTS), plano B quando não há gravação humana.

Usa o edge-tts (vozes neurais do "Ler em voz alta" do Microsoft Edge): precisa
de internet, não precisa de chave. Fica isolado aqui para poder trocar de
motor depois.
"""

import asyncio

from lutanki.audio.store import AudioError


def available():
    "O edge-tts está instalado?"
    try:
        import edge_tts  # noqa: F401  pylint: disable=import-outside-toplevel,unused-import
    except ImportError:
        return False
    return True


async def _synthesize(text, voice):
    import edge_tts  # pylint: disable=import-outside-toplevel

    communicate = edge_tts.Communicate(text, voice)
    data = bytearray()
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio":
            data += chunk["data"]
    return bytes(data)


def synthesize(text, voice):
    "Gera o áudio (mp3) do texto com a voz pedida. Devolve os bytes."
    text = (text or "").strip()
    if not text:
        raise AudioError("Nada para falar.")
    if not voice:
        raise AudioError("Escolha uma voz para esta língua em Lutanki → Configurações.")
    if not available():
        raise AudioError(
            "A voz sintética precisa do pacote edge-tts (pip install edge-tts)."
        )
    try:
        data = asyncio.run(_synthesize(text, voice))
    except Exception as ex:  # pylint: disable=broad-exception-caught
        raise AudioError(f"Falha na voz sintética ({voice}): {ex}") from ex
    if not data:
        raise AudioError(f"A voz sintética não devolveu áudio (voz {voice} existe?).")
    return data
