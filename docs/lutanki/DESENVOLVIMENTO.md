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
.venv/bin/pip install -e ".[dev,desktop,chinese]" -e plugins/lute-mandarin

# OCR de PDF escaneado: o Tesseract e os idiomas que você usa
sudo apt install tesseract-ocr tesseract-ocr-spa tesseract-ocr-deu tesseract-ocr-chi-sim tesseract-ocr-chi-tra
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
- Menu **Lutanki**: configurações, status do Anki, "Enviar ao Anki agora", "Importar PDF escaneado (OCR)", "Chinês: segmentação".

## Ligar o Anki

1. Instale o [Anki Desktop](https://apps.ankiweb.net/) e entre na sua conta do AnkiWeb (Sincronizar).
2. No Anki: *Ferramentas → Complementos → Obter complementos…* → código **2055492159** (AnkiConnect). Reinicie o Anki.
3. Deixe o Anki aberto e abra o Lutanki. A barra de status deve mostrar "Anki: conectado". Em *Lutanki → Configurações*, o botão "Testar conexão" confirma.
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

## PDF escaneado (OCR)

Para livros digitalizados, em que cada página é uma foto e não há texto para o Lute ler.

1. Instale o Tesseract e o pacote de cada idioma: `sudo apt install tesseract-ocr tesseract-ocr-spa` (o código de cada língua aparece na coluna **OCR** de *Lutanki → Configurações*; `chi_sim` vira o pacote `tesseract-ocr-chi-sim`).
2. Menu **Lutanki → Importar PDF escaneado (OCR)**: escolha o PDF, a língua e, se quiser, só um trecho das páginas. Ou use o **New book** normal do Lute: se o PDF tiver páginas escaneadas, ele manda para o OCR sozinho.
3. O OCR roda em segundo plano (alguns segundos por página, várias páginas ao mesmo tempo). A barra de status mostra "OCR: 12/80 páginas"; dá para continuar lendo enquanto isso.
4. No fim aparece o texto para revisar: corte o sumário ou o índice e corrija o que estiver errado. **Criar o livro** abre a leitura.

- **Limpeza automática** (também nos PDFs com texto normal): tira cabeçalhos e rodapés repetidos e os números de página, junta as palavras cortadas por hífen no fim da linha e refaz os parágrafos. Em chinês e japonês, tira os espaços que o OCR põe entre os caracteres.
- **Layout:** "Uma coluna" (padrão) serve para livros. "Automático" detecta colunas (revistas), mas às vezes lê bem menos.
- **"Fazer OCR em todas as páginas"**: para PDFs escaneados que já vêm com um texto embutido ruim.
- Uma importação interrompida (app fechado, erro, idioma faltando) fica em *Importações em aberto*, na mesma página. **Continuar** lê só as páginas que faltam. Importações esquecidas são apagadas depois de 14 dias.
- Os arquivos de trabalho ficam em `<DATAPATH>/lutanki_ocr/` e são apagados quando o livro é criado.
- Outro Tesseract (ex. compilado à mão): `LUTANKI_TESSERACT=/caminho/do/tesseract`.

## Chinês

1. Instale o parser (já incluso no comando de preparação acima): `.venv/bin/pip install -e ".[chinese]" -e plugins/lute-mandarin`. Reabra o app.
2. Em *Languages → Load predefined language*, escolha **Mandarin Chinese** (separa as palavras com o jieba e mostra o pinyin). **Classical Chinese** lê caractere a caractere.
3. Em *Lutanki → Configurações*, coluna **Escrita**: escolha se os livros devem virar **simplificado** ou **tradicional** ao importar (ou "manter como está"). Escolha antes de importar: palavras já salvas não são convertidas. Com tradicional, o OCR padrão vira `chi_tra`.

- **Palavra cortada errado** pelo separador: selecione os pedaços na leitura (arraste por cima) para criar um termo único e clique em **Juntar sempre «…»** no formulário. Para o contrário, numa palavra que não deveria estar junta, **Separar…** pede as partes (ex. `清华,大学`). Vale ao reabrir a página.
- As duas listas ficam em *Lutanki → Chinês: segmentação*, para editar à mão.
- **Pinyin:** o Lute preenche sozinho (com os acentos de tom). No cartão do Anki, o pinyin e os caracteres saem coloridos pelo tom: 1 vermelho, 2 laranja, 3 verde, 4 azul, neutro cinza. O estilo é acrescentado ao tipo de nota `Lutanki` sem apagar o seu.
- **Dicionário:** a definição pronta usa o Yabla, que às vezes mostra uma verificação do Cloudflare antes de abrir. O [MDBG](https://www.mdbg.net/chinese/dictionary?page=worddict&wdqb=[LUTE]) é uma boa alternativa: troque a URL em *Languages → Mandarin Chinese → Edit*.

## Níveis pelo Anki

O Lutanki lê no Anki o intervalo do cartão **Reconhecer** de cada palavra e sobe o nível no Lute: por padrão, intervalo de 3 dias ou mais → nível 3, 7 → nível 4, 21 → nível 5. "Conhecida" pelo intervalo fica desligada (0); ligue com um número de dias em *Lutanki → Configurações → Níveis pelo Anki*.

- Roda ao conectar com o Anki e depois a cada 30 min, logo após sincronizar com o AnkiWeb (para pegar as revisões feitas no celular). *Status do Anki → Atualizar níveis agora* roda na hora e lista as últimas palavras que subiram.
- **Só sobe:** nunca desce um nível, e não mexe em palavras "conhecidas" ou ignoradas. A etiqueta `nivel::N` da nota no Anki acompanha.

## Estatísticas

*Lutanki → Estatísticas*: por língua, quantas palavras há em cada nível, quantas viraram nota no Anki, palavras novas por dia e níveis subidos pelo Anki por dia (últimos 30 dias). Passe o mouse numa barra para ver o número, ou abra "Ver como tabela". O tempo de leitura por dia continua no *Stats* do Lute.

## Backup

Uma vez por dia o Lutanki grava um `.zip` com o banco (livros, palavras, níveis, frases) e as mídias: imagens, áudios das palavras e as listas do chinês. Configure em *Lutanki → Backup...*:

- **Pasta:** vazia = `<pasta de dados>/backups`. Melhor uma pasta fora deste disco ou sincronizada com a nuvem (Dropbox, Google Drive, Nextcloud…).
- Guarda os 7 automáticos mais recentes (mudável). Os feitos com **Fazer backup agora** (`manual_…`) nunca são apagados.
- O áudio dos livros fica de fora, por padrão, porque pode ser grande.
- O backup do próprio Lute (só o banco) vem desligado, para não haver dois backups. Dá para religá-lo nas configurações do Lute.

**Restaurar:** feche o Lutanki e rode

```bash
.venv/bin/lutanki --restore /caminho/lutanki_backup_AAAA-MM-DD_HHMMSS.zip
```

O banco e as pastas atuais não são apagados: vão para `<pasta de dados>/antes_da_restauracao_<data>`. A página *Backup* mostra o comando pronto para o arquivo mais recente.

## Testes

```bash
.venv/bin/pytest -p no:warnings tests/lutanki             # só o Lutanki (rápido)
.venv/bin/pytest -p no:warnings tests/unit tests/orm tests/integration tests/lutanki
```

Os testes em `tests/features` e `tests/acceptance` (pytest-bdd, navegador) não fazem parte dessa conta: o pytest-bdd instalado não é compatível com o pytest atual.

- Os testes da casca desktop usam o QtWebEngine de verdade, sem janela (`QT_QPA_PLATFORM=offscreen`).
- Os testes do Anki usam um AnkiConnect falso em memória (`tests/lutanki/fake_anki.py`).
- Os testes do OCR usam um Tesseract falso e PDFs gerados na hora (`tests/lutanki/pdfmaker.py`). O teste com o Tesseract de verdade roda só se ele estiver instalado com o idioma `spa`; senão aparece como *skipped*.
- Os testes da fase 6 (`test_extras.py`) cobrem os níveis pelo Anki (com intervalos no Anki falso), as estatísticas, o backup (criar, limpar os antigos, restaurar, `--restore`) e as páginas.
- Os testes do chinês (`test_chinese.py`) precisam do plugin `lute-mandarin` instalado. Testes do próprio plugin: `cd plugins/lute-mandarin && ../../.venv/bin/pytest tests`.
- **Falhas esperadas:** 7 testes que usam o japonês, porque o MeCab não está instalado. O japonês não está nos planos; para fazê-los passar, instale `mecab` e `libmecab-dev`.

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
- **Fase 4 (OCR): implementada.** Detecção de páginas escaneadas, OCR em segundo plano com o Tesseract (retomável), revisão do texto antes de criar o livro, limpeza do texto de qualquer PDF, idioma do OCR por língua, desvio automático a partir do "New book" do Lute. Testada com o Tesseract 5.3.4 real (espanhol, alemão e chinês em PDFs gerados) e de ponta a ponta na janela; falta usar com livros escaneados de verdade.
- **Fase 5 (chinês): implementada.** Plugin do mandarim instalado, escrita simplificada/tradicional na importação (opencc), segmentação corrigível ("Juntar sempre" / "Separar…" no formulário e a página de listas), pinyin colorido pelo tom no cartão do Anki. Testada com o jieba e o opencc reais e de ponta a ponta na janela; as cores no Anki, só contra o Anki falso.
- **Fase 6 (extras): implementada.** Níveis subidos pelo intervalo do Anki (com histórico), página de estatísticas, backup diário em zip com restauração por `lutanki --restore`. Testada contra o Anki falso e de ponta a ponta na janela (sem tela); os níveis pelo Anki, falta com o Anki real.
- Todas as fases do plano estão feitas. Ficaram para depois, da fase 3: busca automática no Wikimedia Commons/Lingua Libre e o áudio da frase inteira (`AudioFrase`).
