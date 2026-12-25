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
- Menu **Lutanki**: configurações (Anki e áudio), status do Anki, "Enviar ao Anki agora".

## Ligar o Anki

1. Instale o [Anki Desktop](https://apps.ankiweb.net/) e entre na sua conta do AnkiWeb (Sincronizar).
2. No Anki: *Ferramentas → Complementos → Obter complementos…* → código **2055492159** (AnkiConnect). Reinicie o Anki.
3. Deixe o Anki aberto e abra o Lutanki. A barra de status deve mostrar "Anki: conectado". Em *Lutanki → Configurações (Anki e áudio)*, o botão "Testar conexão" confirma.
4. Salve uma palavra durante a leitura. Em poucos segundos ela aparece no baralho `Lutanki::<Língua>` do Anki, que sincroniza com o AnkiWeb (no máximo a cada 10 min).

- O Lutanki não precisa da configuração de CORS do AnkiConnect: o envio sai do servidor Python, não do navegador.
- **Não ative** a exportação para o Anki do próprio Lute (*Settings → Anki exports*): ela criaria notas duplicadas.
- Com o Anki fechado, as palavras ficam na fila ("Anki: fechado · N na fila") e são enviadas quando ele abrir.

## Áudio da pronúncia

No formulário da palavra (painel da direita do Lute), abaixo dos níveis, fica a linha 🔊:

- **Botão de um site** (padrão: **Forvo**): abre a pronúncia da palavra na aba **Áudio** da barra lateral. Toque um áudio no site: ele aparece na lista **Áudios detectados**, no topo da aba, com ▶ (ouvir de novo) e **Usar este**. "Usar este" baixa o áudio e liga à palavra; o player do formulário atualiza na hora. Funciona em qualquer aba: um áudio tocado no Wiktionary, na aba Dicionário, também aparece na lista.
- **Gerar voz**: voz sintética (edge-tts, precisa de internet), com a voz da língua escolhida em *Lutanki → Configurações*.
- **Arquivo…**: usa um arquivo de áudio do computador. **✕** tira o áudio.
- O áudio vai para o campo `Audio` do cartão do Anki (`[sound:…]`); trocar o áudio atualiza a nota.
- **Outros sites de pronúncia:** em *Languages → (língua) → Edit*, adicione um dicionário com *Use dictionary for* = **Audio** e a URL com `[LUTE]` no lugar da palavra (ex.: `https://forvo.com/word/[LUTE]/#es`, `https://en.wiktionary.org/wiki/[LUTE]#Spanish`). Cada um vira um botão; sem nenhum, aparece o Forvo.
- **Imagens:** clique direito numa imagem em qualquer aba da barra lateral → **Usar esta imagem no termo**. Ou cole uma imagem (Ctrl+V) no formulário. Nos dois casos, salve a palavra para gravar (igual à busca de imagens do Lute).
- Os arquivos ficam em `<DATAPATH>/lutanki_audio/<id da língua>/`.

## Testes

```bash
.venv/bin/pytest -p no:warnings tests/lutanki             # só o Lutanki (rápido)
.venv/bin/pytest -p no:warnings tests/unit tests/orm tests/lutanki
```

- Os testes da casca desktop usam o QtWebEngine de verdade, sem janela (`QT_QPA_PLATFORM=offscreen`).
- Os testes do Anki usam um AnkiConnect falso em memória (`tests/lutanki/fake_anki.py`).
- **Falhas esperadas:** 7 testes de japonês, porque o MeCab não está instalado. O japonês não está nos planos; para fazê-los passar, instale `mecab` e `libmecab-dev`.

## Acompanhar o Lute original

```bash
git fetch upstream
git merge upstream/master      # versões estáveis do Lute
```

As alterações no núcleo do Lute estão listadas na seção 12 da [ESPECIFICACAO.md](ESPECIFICACAO.md). Mantenha essa lista atualizada.

## Estado

- **Fase 1 (base): concluída.** Janela desktop, servidor em thread, perfil persistente, barra lateral com abas, dicionários (embutidos e pop-up) e links externos abrindo na barra lateral.
- **Fase 2 (Anki automático): implementada.** Fila alimentada pelo salvamento de termos, worker com AnkiConnect, um baralho por língua, tipo de nota `Lutanki`, frase de contexto, imagem, páginas de configuração e status. Testada contra um AnkiConnect falso (`tests/lutanki/fake_anki.py`); falta o teste com o Anki real.
- **Fase 3 (áudio): implementada.** Áudios detectados nas abas da barra lateral com "Usar este", botões de sites de pronúncia no formulário (dicionários "Audio" do Lute, Forvo por padrão), voz sintética (edge-tts), envio de arquivo, áudio no cartão do Anki; imagem por clique direito e por colar. Testada com sites e Anki falsos e de ponta a ponta na janela (sem tela); falta usar com o Forvo e o Anki reais.
- Próxima: **fase 4 (OCR de PDF escaneado)**. Ficaram para depois, da fase 3: busca automática no Wikimedia Commons/Lingua Libre e o áudio da frase inteira (`AudioFrase`).
