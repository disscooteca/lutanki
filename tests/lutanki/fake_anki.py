"""
AnkiConnect falso: servidor HTTP mínimo que guarda baralhos, tipos de nota,
notas e mídia em memória e registra as ações recebidas.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeAnkiState:
    "Estado em memória do Anki falso."

    def __init__(self):
        self.decks = {"Default"}
        self.models = {}  # nome -> campos
        self.styles = {}  # nome -> css
        self.intervals = {}  # id do cartão -> intervalo (dias; negativo = segundos)
        self.notes = {}  # id -> {deck, model, fields, tags, cards}
        self.media = {}  # nome -> caminho
        self.actions = []
        self.sync_calls = 0
        self._next_id = 1000
        self.fail_actions = {}  # ação -> mensagem de erro

    def _new_id(self):
        self._next_id += 1
        return self._next_id

    def handle(self, action, params):
        "Executa a ação e devolve o resultado (ou levanta ValueError)."
        self.actions.append((action, params))
        if action in self.fail_actions:
            raise ValueError(self.fail_actions[action])
        fn = getattr(self, "a_" + action, None)
        if fn is None:
            raise ValueError(f"unsupported action {action}")
        return fn(**params)

    # Ações -------------------------------------------------------------

    def a_version(self):
        return 6

    def a_deckNames(self):  # noqa: N802
        return sorted(self.decks)

    def a_createDeck(self, deck):  # noqa: N802
        self.decks.add(deck)
        return 1

    def a_modelNames(self):  # noqa: N802
        return sorted(self.models)

    def a_modelFieldNames(self, modelName):  # noqa: N802,N803
        return list(self.models[modelName])

    def a_createModel(self, modelName, inOrderFields, css="", **_):  # noqa: N802,N803
        self.models[modelName] = list(inOrderFields)
        self.styles[modelName] = css
        return {}

    def a_modelStyling(self, modelName):  # noqa: N802,N803
        return {"css": self.styles.get(modelName, "")}

    def a_updateModelStyling(self, model):  # noqa: N802
        self.styles[model["name"]] = model["css"]

    def a_modelFieldAdd(self, modelName, fieldName, index):  # noqa: N802,N803
        self.models[modelName].insert(index, fieldName)

    def a_addNote(self, note):  # noqa: N802
        if note["deckName"] not in self.decks:
            raise ValueError("deck was not found")
        model_fields = self.models[note["modelName"]]
        first = note["fields"][model_fields[0]]
        for n in self.notes.values():
            if (
                n["model"] == note["modelName"]
                and n["fields"][model_fields[0]] == first
            ):
                raise ValueError("cannot create note because it is a duplicate")
        nid = self._new_id()
        self.notes[nid] = {
            "deck": note["deckName"],
            "model": note["modelName"],
            "fields": dict(note["fields"]),
            "tags": list(note["tags"]),
            "cards": [nid * 10, nid * 10 + 1],
        }
        return nid

    def a_updateNote(self, note):  # noqa: N802
        n = self.notes[note["id"]]
        n["fields"].update(note["fields"])
        if "tags" in note:
            n["tags"] = list(note["tags"])

    def a_notesInfo(self, notes):  # noqa: N802
        ret = []
        for nid in notes:
            n = self.notes.get(nid)
            if n is None:
                ret.append({})
            else:
                ret.append(
                    {
                        "noteId": nid,
                        "modelName": n["model"],
                        "tags": list(n["tags"]),
                        "fields": {k: {"value": v} for k, v in n["fields"].items()},
                        "cards": list(n["cards"]),
                    }
                )
        return ret

    def a_findNotes(self, query):  # noqa: N802
        # Suporta só a busca usada pelo Lutanki: "note:X" "Key:ltN".
        key = query.split('"Key:')[1].rstrip('"')
        return [nid for nid, n in self.notes.items() if n["fields"].get("Key") == key]

    def a_findCards(self, query):  # noqa: N802
        # Suporta só a busca da sincronização de volta: "note:X" card:1.
        model = query.split('"note:')[1].split('"')[0]
        assert "card:1" in query
        return [n["cards"][0] for n in self.notes.values() if n["model"] == model]

    def a_cardsInfo(self, cards):  # noqa: N802
        ret = []
        for cid in cards:
            for nid, n in self.notes.items():
                if cid in n["cards"]:
                    ret.append(
                        {
                            "cardId": cid,
                            "note": nid,
                            "ord": n["cards"].index(cid),
                            "interval": self.intervals.get(cid, 0),
                            "fields": {
                                k: {"value": v, "order": i}
                                for i, (k, v) in enumerate(n["fields"].items())
                            },
                        }
                    )
        return ret

    def set_interval(self, key, days):
        "Define o intervalo do cartão Reconhecer da nota com esta Key."
        note = self.notes_by_key()[key]
        self.intervals[note["cards"][0]] = days

    def a_changeDeck(self, cards, deck):  # noqa: N802
        for n in self.notes.values():
            if set(n["cards"]) & set(cards):
                n["deck"] = deck

    def a_addTags(self, notes, tags):  # noqa: N802
        for nid in notes:
            for t in tags.split():
                if t not in self.notes[nid]["tags"]:
                    self.notes[nid]["tags"].append(t)

    def a_storeMediaFile(self, filename, path=None, **_):  # noqa: N802
        self.media[filename] = path
        return filename

    def a_sync(self):
        self.sync_calls += 1

    # Ajudas para os testes ------------------------------------------------

    def notes_by_key(self):
        "Notas indexadas pelo campo Key."
        return {n["fields"]["Key"]: n for n in self.notes.values()}

    def count(self, action):
        "Quantas vezes a ação foi chamada."
        return sum(1 for a, _ in self.actions if a == action)


class FakeAnkiServer:
    "Servidor HTTP do Anki falso, numa thread."

    def __init__(self):
        self.state = FakeAnkiState()
        state = self.state

        class Handler(BaseHTTPRequestHandler):
            "Trata POST no formato do AnkiConnect."

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(length))
                try:
                    result = state.handle(req["action"], req.get("params", {}))
                    body = {"result": result, "error": None}
                except Exception as ex:  # pylint: disable=broad-exception-caught
                    body = {"result": None, "error": str(ex)}
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_):
                pass

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def start(self):
        "Inicia o servidor."
        self._thread.start()
        return self

    def stop(self):
        "Para o servidor."
        self._httpd.shutdown()
        self._httpd.server_close()
