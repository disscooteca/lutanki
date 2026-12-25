# Lutanki: desenvolvimento

## Preparar o ambiente (uma vez)

```bash
git clone https://github.com/disscooteca/lutanki.git
cd lutanki
git remote add upstream https://github.com/LuteOrg/lute-v3.git

# Definições de idiomas do Lute (submódulo). O .gitmodules usa SSH; sem
# chave SSH no GitHub, troque para HTTPS só na configuração local:
git config submodule.lute/db/language_defs.url https://github.com/LuteOrg/lute-language-defs.git
git submodule update --init

python3 -m venv .venv
.venv/bin/pip install -e ".[dev,desktop]"
```

Configuração de desenvolvimento/testes em `lute/config/config.yml` (não versionada):

```yaml
ENV: dev
DBNAME: test_lute.db          # os testes exigem o prefixo test_
DATAPATH: /caminho/para/lutanki/data
```

## Rodar o app

```bash
.venv/bin/lutanki                 # uso normal: dados em ~/.local/share/Lutanki
.venv/bin/lutanki --config lute/config/config.yml --debug   # com o banco de testes
```

- Na primeira execução, o Lutanki cria `~/.config/Lutanki/config.yml` (banco `lutanki.db` em `~/.local/share/Lutanki`). O banco de uso diário fica separado do banco de testes.
- Porta local padrão: 5101 (o Lute no navegador usa 5001). Se estiver ocupada, usa uma livre.
- **F9** mostra/recolhe a barra lateral; **F5** recarrega o Lute.
- O Lute original continua disponível no navegador: `.venv/bin/lute`.

## Testes

```bash
.venv/bin/pytest -p no:warnings tests/lutanki             # só o Lutanki (rápido)
.venv/bin/pytest -p no:warnings tests/unit tests/orm tests/lutanki
```

- Os testes da casca desktop usam o QtWebEngine de verdade, sem janela (`QT_QPA_PLATFORM=offscreen`).
- **Falhas esperadas:** 7 testes de japonês, porque o MeCab não está instalado. O japonês não está nos planos; para fazê-los passar, instale `mecab` e `libmecab-dev`.

## Acompanhar o Lute original

```bash
git fetch upstream
git merge upstream/master      # versões estáveis do Lute
```

As alterações no núcleo do Lute estão listadas na seção 12 da [ESPECIFICACAO.md](ESPECIFICACAO.md). Mantenha essa lista atualizada.

## Estado

- **Fase 1 (base): concluída.** Janela desktop, servidor em thread, perfil persistente, barra lateral com abas, dicionários (embutidos e pop-up) e links externos abrindo na barra lateral.
- Próxima: **fase 2 (Anki automático)**.
