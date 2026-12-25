-- Lutanki, fase 3: áudio da pronúncia.

-- Áudio do termo (um por termo). O arquivo fica em
-- <DATAPATH>/lutanki_audio/<LgID>/<TaFile>.
CREATE TABLE lutanki_term_audio (
  TaWoID    INTEGER PRIMARY KEY REFERENCES words(WoID) ON DELETE CASCADE,
  TaFile    TEXT NOT NULL,
  TaSource  TEXT,                 -- URL de origem, "tts:<voz>" ou "upload"
  TaCreated REAL NOT NULL
);

-- Áudio escolhido para uma palavra ainda não salva (formulário de termo
-- novo), à espera de o termo ser criado.
CREATE TABLE lutanki_pending_audio (
  PaLgID    INTEGER NOT NULL,
  PaTextLC  TEXT NOT NULL,
  PaFile    TEXT NOT NULL,
  PaSource  TEXT,
  PaCreated REAL NOT NULL,
  PRIMARY KEY (PaLgID, PaTextLC)
);
