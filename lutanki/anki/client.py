"""
Cliente do AnkiConnect (add-on do Anki Desktop, servidor em localhost:8765).

Roda no Python do servidor, então não precisa configurar CORS no AnkiConnect.
"""

import requests

API_VERSION = 6


class AnkiOffline(Exception):
    "Anki Desktop fechado ou AnkiConnect não instalado."


class AnkiError(Exception):
    "O AnkiConnect respondeu com erro."


class AnkiConnectClient:
    "Chamadas ao AnkiConnect."

    def __init__(self, url="http://127.0.0.1:8765", timeout=10):
        self.url = url
        self.timeout = timeout

    def invoke(self, action, **params):
        "Executa uma ação e devolve o 'result'."
        payload = {"action": action, "version": API_VERSION, "params": params}
        try:
            resp = requests.post(self.url, json=payload, timeout=self.timeout)
        except (requests.ConnectionError, requests.Timeout) as ex:
            raise AnkiOffline(str(ex)) from ex
        try:
            body = resp.json()
        except ValueError as ex:
            raise AnkiError(
                f"Resposta inválida do AnkiConnect: {resp.text[:200]}"
            ) from ex
        if not isinstance(body, dict) or "result" not in body:
            raise AnkiError(f"Resposta inesperada do AnkiConnect: {body!r}"[:300])
        if body.get("error"):
            raise AnkiError(f"{action}: {body['error']}")
        return body["result"]

    # Ações usadas pelo Lutanki ----------------------------------------

    def version(self):
        "Versão da API do AnkiConnect."
        return self.invoke("version")

    def deck_names(self):
        "Nomes dos baralhos."
        return self.invoke("deckNames")

    def create_deck(self, name):
        "Cria o baralho (não faz nada se já existir)."
        return self.invoke("createDeck", deck=name)

    def model_names(self):
        "Nomes dos tipos de nota."
        return self.invoke("modelNames")

    def model_field_names(self, model):
        "Campos de um tipo de nota."
        return self.invoke("modelFieldNames", modelName=model)

    def create_model(self, model, fields, css, templates):
        "Cria um tipo de nota."
        return self.invoke(
            "createModel",
            modelName=model,
            inOrderFields=fields,
            css=css,
            isCloze=False,
            cardTemplates=templates,
        )

    def model_field_add(self, model, field, index):
        "Acrescenta um campo ao tipo de nota."
        return self.invoke(
            "modelFieldAdd", modelName=model, fieldName=field, index=index
        )

    def model_styling(self, model):
        "CSS do tipo de nota."
        return (self.invoke("modelStyling", modelName=model) or {}).get("css", "")

    def update_model_styling(self, model, css):
        "Troca o CSS do tipo de nota."
        return self.invoke("updateModelStyling", model={"name": model, "css": css})

    def find_cards(self, query):
        "IDs dos cartões que casam com a busca."
        return self.invoke("findCards", query=query)

    def cards_info(self, card_ids):
        "Dados dos cartões (intervalo, nota, campos)."
        return self.invoke("cardsInfo", cards=card_ids)

    def find_notes(self, query):
        "IDs das notas que casam com a busca."
        return self.invoke("findNotes", query=query)

    def notes_info(self, note_ids):
        "Detalhes das notas (dicionário vazio para IDs inexistentes)."
        return self.invoke("notesInfo", notes=note_ids)

    def add_note(self, deck, model, fields, tags):
        "Cria uma nota e devolve o ID."
        note = {
            "deckName": deck,
            "modelName": model,
            "fields": fields,
            "tags": tags,
            "options": {"allowDuplicate": False, "duplicateScope": "deck"},
        }
        return self.invoke("addNote", note=note)

    def update_note(self, note_id, fields, tags):
        "Atualiza campos e substitui as etiquetas da nota."
        return self.invoke(
            "updateNote", note={"id": note_id, "fields": fields, "tags": tags}
        )

    def change_deck(self, card_ids, deck):
        "Move cartões para outro baralho."
        return self.invoke("changeDeck", cards=card_ids, deck=deck)

    def add_tags(self, note_ids, tags):
        "Acrescenta etiquetas (separadas por espaço)."
        return self.invoke("addTags", notes=note_ids, tags=tags)

    def store_media_file(self, filename, path):
        "Copia um arquivo local para a pasta de mídia do Anki."
        return self.invoke("storeMediaFile", filename=filename, path=path)

    def sync(self):
        "Pede ao Anki para sincronizar com o AnkiWeb."
        return self.invoke("sync")
