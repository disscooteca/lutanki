"""
Tipo de nota "Lutanki" no Anki: campos, modelos de cartão e estilo.
"""

MODEL_NAME = "Lutanki"

# O 1º campo (Key) é o que o Anki usa para detectar duplicatas; usar o ID do
# termo evita falsos duplicados de palavras iguais em línguas diferentes.
FIELDS = [
    "Key",
    "Termo",
    "Leitura",
    "Traducao",
    "Pai",
    "Frase",
    "Imagem",
    "Audio",
    "AudioFrase",
    "Fonte",
    "Lingua",
    "Inverso",
]

_RECOGNIZE_FRONT = """<div class="frase">{{Frase}}</div>
<div class="termo">{{Termo}}</div>"""

_RECOGNIZE_BACK = """{{FrontSide}}
<hr id="answer">
{{#Leitura}}<div class="leitura">{{Leitura}}</div>{{/Leitura}}
<div class="traducao">{{Traducao}}</div>
{{#Pai}}<div class="pai">{{Pai}}</div>{{/Pai}}
{{#Imagem}}<div class="imagem">{{Imagem}}</div>{{/Imagem}}
{{Audio}}
{{#Fonte}}<div class="fonte">{{Fonte}}</div>{{/Fonte}}"""

# Só é gerado quando o campo Inverso não está vazio.
_PRODUCE_FRONT = """{{#Inverso}}
<div class="traducao">{{Traducao}}</div>
{{#Imagem}}<div class="imagem">{{Imagem}}</div>{{/Imagem}}
{{/Inverso}}"""

_PRODUCE_BACK = """{{FrontSide}}
<hr id="answer">
<div class="termo">{{Termo}}</div>
{{#Leitura}}<div class="leitura">{{Leitura}}</div>{{/Leitura}}
{{Audio}}
{{#Frase}}<div class="frase">{{Frase}}</div>{{/Frase}}"""

TEMPLATES = [
    {"Name": "Reconhecer", "Front": _RECOGNIZE_FRONT, "Back": _RECOGNIZE_BACK},
    {"Name": "Produzir", "Front": _PRODUCE_FRONT, "Back": _PRODUCE_BACK},
]

CSS = """.card {
  font-family: sans-serif;
  font-size: 22px;
  text-align: center;
  color: #222;
  background: #fff;
}
.nightMode .card, .card.nightMode { color: #eee; background: #2b2b2b; }
.frase { font-size: 20px; margin: 0.6em 0; line-height: 1.5; }
.frase b, .frase .alvo { color: #1565c0; }
.nightMode .frase b, .nightMode .frase .alvo { color: #64b5f6; }
.termo { font-size: 34px; font-weight: bold; margin-top: 0.4em; }
.leitura { font-size: 20px; color: #666; }
.traducao { margin: 0.5em 0; }
.pai { font-size: 18px; color: #555; }
.imagem img { max-width: 90%; max-height: 300px; margin-top: 0.5em; }
.fonte { font-size: 13px; color: #888; margin-top: 1em; }
"""

# Cores dos tons do chinês (as do Pleco). Acrescentado ao estilo de um tipo de
# nota que já existe, sem apagar personalizações.
TONE_CSS_MARKER = "/* lutanki: tons */"
TONE_CSS = f"""{TONE_CSS_MARKER}
.tom1 {{ color: #e30000; }}
.tom2 {{ color: #d89000; }}
.tom3 {{ color: #00a000; }}
.tom4 {{ color: #1565c0; }}
.tom5 {{ color: #888; }}
.nightMode .tom1 {{ color: #ff6b6b; }}
.nightMode .tom2 {{ color: #ffc048; }}
.nightMode .tom3 {{ color: #5fd35f; }}
.nightMode .tom4 {{ color: #64b5f6; }}
.nightMode .tom5 {{ color: #aaa; }}
"""


def ensure_model(client):
    """
    Cria o tipo de nota se não existir; se existir, acrescenta os campos e o
    estilo (cores dos tons) que faltarem (nunca remove nada).
    """
    if MODEL_NAME not in client.model_names():
        client.create_model(MODEL_NAME, FIELDS, CSS + "\n" + TONE_CSS, TEMPLATES)
        return
    existing = client.model_field_names(MODEL_NAME)
    for index, field in enumerate(FIELDS):
        if field not in existing:
            client.model_field_add(MODEL_NAME, field, index)
    css = client.model_styling(MODEL_NAME)
    if TONE_CSS_MARKER not in css:
        client.update_model_styling(MODEL_NAME, css.rstrip() + "\n\n" + TONE_CSS)
