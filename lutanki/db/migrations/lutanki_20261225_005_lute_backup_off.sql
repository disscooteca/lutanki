-- Lutanki, fase 6: o backup do Lutanki (zip com banco e mídias, em
-- /lutanki/backup) substitui o do Lute (só o banco). Desliga uma vez o
-- automático, o aviso e o menu do backup do Lute, para não haver dois backups
-- diários na mesma pasta nem o redirecionamento da página inicial para
-- /backup/backup. Quem quiser pode religar nas configurações do Lute.
UPDATE settings SET StValue = '0'
 WHERE StKeyType = 'user' AND StKey IN ('backup_enabled', 'backup_auto', 'backup_warn');
