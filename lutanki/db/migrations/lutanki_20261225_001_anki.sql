-- Lutanki, fase 2: integração automática com o Anki.

-- Configurações globais do Lutanki (chave/valor).
CREATE TABLE lutanki_settings (
  StKey   TEXT PRIMARY KEY,
  StValue TEXT NOT NULL
);

-- Configuração do Anki por língua. Sem linha = valores padrão.
CREATE TABLE lutanki_language_settings (
  LsLgID        INTEGER PRIMARY KEY REFERENCES languages(LgID) ON DELETE CASCADE,
  LsAnkiEnabled INTEGER NOT NULL DEFAULT 1,
  LsDeckName    TEXT,                         -- NULL = "Lutanki::<LgName>"
  LsMinStatus   INTEGER NOT NULL DEFAULT 1,
  LsMaxStatus   INTEGER NOT NULL DEFAULT 5,
  LsReverse     INTEGER NOT NULL DEFAULT 0,
  LsTtsVoice    TEXT,
  LsOcrLang     TEXT
);

-- Frase de contexto do termo (a primeira em que foi encontrado).
CREATE TABLE lutanki_term_context (
  TcWoID     INTEGER PRIMARY KEY REFERENCES words(WoID) ON DELETE CASCADE,
  TcSentence TEXT NOT NULL,
  TcBkID     INTEGER REFERENCES books(BkID) ON DELETE SET NULL,
  TcPage     INTEGER
);

-- Frase do último clique numa palavra durante a leitura, à espera de o
-- termo ser salvo.
CREATE TABLE lutanki_pending_context (
  PcLgID     INTEGER NOT NULL,
  PcTextLC   TEXT NOT NULL,                 -- minúsculas, sem espaços invisíveis
  PcSentence TEXT NOT NULL,
  PcBkID     INTEGER,
  PcPage     INTEGER,
  PcCreated  REAL NOT NULL,                 -- epoch (s)
  PRIMARY KEY (PcLgID, PcTextLC)
);

-- Vínculo termo ↔ nota do Anki. Sem FK para words: a linha precisa
-- sobreviver à exclusão do termo, para marcar a nota como removida.
CREATE TABLE lutanki_anki_notes (
  AnWoID     INTEGER PRIMARY KEY,
  AnNoteID   INTEGER NOT NULL,
  AnDeck     TEXT NOT NULL,
  AnHash     TEXT NOT NULL,
  AnSyncedAt REAL NOT NULL
);

-- Fila de envio ao Anki: um item por termo.
CREATE TABLE lutanki_sync_queue (
  SqWoID     INTEGER PRIMARY KEY,
  SqAction   TEXT NOT NULL,                 -- 'upsert' | 'removed'
  SqDueAt    REAL NOT NULL,                 -- epoch (s)
  SqAttempts INTEGER NOT NULL DEFAULT 0,
  SqError    TEXT
);
