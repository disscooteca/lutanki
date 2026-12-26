-- Lutanki, fase 6: histórico das mudanças de nível feitas pelo Lutanki
-- (sincronização de volta do Anki), para as estatísticas.
CREATE TABLE lutanki_status_log (
  SlID     INTEGER PRIMARY KEY AUTOINCREMENT,
  SlWoID   INTEGER NOT NULL REFERENCES words(WoID) ON DELETE CASCADE,
  SlOld    INTEGER NOT NULL,
  SlNew    INTEGER NOT NULL,
  SlSource TEXT NOT NULL,                  -- 'anki'
  SlAt     REAL NOT NULL                   -- epoch (s)
);
CREATE INDEX lutanki_status_log_at ON lutanki_status_log (SlAt);
