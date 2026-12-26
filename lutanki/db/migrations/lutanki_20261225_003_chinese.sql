-- Lutanki, fase 5: escrita do chinês (simplificado/tradicional) por língua.
-- NULL ou '' = manter; 's', 't', 'tw', 'hk' (ver lutanki/chinese.py).
ALTER TABLE lutanki_language_settings ADD COLUMN LsScript TEXT;
