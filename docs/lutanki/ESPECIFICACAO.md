# Lutanki: especificação técnica (v0.1)

Complementa o [PLANO.md](PLANO.md). Decisões: fork do **Lute v3**, casca desktop em **PySide6 (QtWebEngine)**, línguas europeias + chinês + coreano, uso local no Linux.

Baseado no código do Lute v3 em `LuteOrg/lute-v3` (estudado no `develop` 933d084; o fork parte do `master`, versão 3.10.3).

---

## 1. Princípios

1. **Mexer o mínimo no núcleo do Lute.** O código novo fica no pacote `lutanki/`. As alterações no Lute são poucas, pequenas e estão listadas na seção 12, para dar para puxar as atualizações do Lute original (`git merge upstream/master`).
2. **Tudo que fala com o Anki roda no Python (servidor).** O Lute envia ao AnkiConnect pelo JavaScript do navegador, o que exige configurar CORS no AnkiConnect e não funciona com o Anki fechado. O Lutanki faz isso no servidor, com fila e novas tentativas.
3. **Nunca apagar nada no Anki automaticamente.** O histórico de revisões é do usuário.
4. **O app funciona sem o Anki aberto.** As notas acumulam na fila.

---

## 2. Estrutura do repositório

O repositório do projeto **é o fork** do lute-v3 (remoto `upstream` = LuteOrg/lute-v3).

```
lutanki/                      ← raiz do repo (fork do lute-v3)
├─ lute/                      núcleo do Lute (patches mínimos, ver §12)
├─ plugins/
│  ├─ lute-mandarin/          já existe (jieba + pypinyin)
│  └─ lute-korean/            NOVO: parser coreano (kiwipiepy)
├─ lutanki/                   NOVO: todo o código do Lutanki
│  ├─ __init__.py             init_app(app): registra blueprint, listeners e worker
│  ├─ desktop/
│  │  ├─ main.py              ponto de entrada `lutanki` (QApplication)
│  │  ├─ server.py            sobe o Flask/waitress numa thread
│  │  ├─ window.py            QMainWindow + QSplitter
│  │  ├─ sidepanel.py         abas Dicionário | Imagens | Áudio (QWebEngineView)
│  │  ├─ bridge.py            objeto QWebChannel exposto ao JS do Lute
│  │  ├─ interceptor.py       QWebEngineUrlRequestInterceptor (captura de áudio)
│  │  └─ inject/              JS/CSS injetados nas páginas do Lute
│  ├─ anki/
│  │  ├─ client.py            cliente AnkiConnect (requests)
│  │  ├─ notetype.py          criação/atualização do tipo de nota "Lutanki"
│  │  ├─ fields.py            monta os campos de um termo
│  │  ├─ queue.py             listeners do SQLAlchemy → fila
│  │  ├─ worker.py            thread que esvazia a fila
│  │  └─ reverse_sync.py      Anki → nível no Lute
│  ├─ audio/
│  │  ├─ store.py             salva o arquivo e o liga ao termo
│  │  ├─ tts.py               interface TtsProvider + edge-tts
│  │  └─ commons.py           busca no Wikimedia Commons / Lingua Libre (fase 3b)
│  ├─ ocr/
│  │  ├─ pdf.py               extração com detecção de páginas-imagem
│  │  └─ cleanup.py           cabeçalhos, rodapés, hifenização, parágrafos
│  ├─ web/                    blueprint Flask `/lutanki/*`, templates, static
│  └─ db/migrations/          SQL próprio (lutanki_*.sql)
├─ packaging/                 .desktop, ícone, script AppImage/PyInstaller
└─ tests/lutanki/             testes do Lutanki (+ AnkiConnect falso)
```

---

## 3. Stack e dependências

| Uso | Biblioteca | Observação |
|---|---|---|
| Base | Python 3.12, Lute v3 (Flask 2.3, SQLAlchemy 2, waitress) | já é o que o Lute usa |
| Casca desktop | **PySide6** (QtWebEngine, QtWebChannel) | wheel já traz o Chromium |
| HTTP | `requests` | já é dependência do Lute |
| Renderizar PDF | **pypdfium2** | licença permissiva (evita PyMuPDF, que é AGPL) |
| OCR | **pytesseract** + `tesseract-ocr` do sistema | pacotes: `por eng spa fra deu ita rus chi_sim chi_tra kor` |
| Chinês | plugin `lute-mandarin` (jieba + pypinyin) + **opencc** | opencc para simplificado ↔ tradicional |
| Coreano | **kiwipiepy** | lematização (먹었어요 → 먹다) |
| TTS | **edge-tts** (vozes neurais, online) | API não oficial: fica atrás de uma interface para trocar por Piper (offline) depois |

Dependências do sistema (apt): `tesseract-ocr`, os pacotes `tesseract-ocr-<lang>` acima. Nada mais.

---

## 4. Inicialização e processos

Um único processo:

1. `lutanki` (entry point) cria a `QApplication` e uma **trava de instância única** (`QLockFile` no diretório de dados).
2. Escolhe uma porta livre em `127.0.0.1` (preferência 5001).
3. Sobe `create_app()` do Lute + `lutanki.init_app(app)` com o **waitress numa thread daemon** (só localhost).
4. Espera o servidor responder e carrega `http://127.0.0.1:<porta>/` na view principal.
5. `lutanki.init_app` também inicia o **worker do Anki** (thread) e agenda a sincronização reversa.
6. Ao fechar a janela: o worker tenta esvaziar a fila por até 3 s e o app sai.

O diretório de dados é o do Lute (`platformdirs`, configurado em `config.yml`). As mídias novas ficam ao lado das do Lute:
- imagens: `<data>/userimages/<lgid>/` (padrão do Lute)
- áudios de termos: `<data>/lutanki/audio/<lgid>/<sha1>.<ext>`

---

## 5. Casca desktop (PySide6)

### 5.1 Layout
```
┌──────────────────────────────── QMainWindow ─────────────────────────────────┐
│ QSplitter (horizontal)                                                       │
│ ┌──────────── view principal (Lute) ─────────────┐ ┌──── SidePanel ────────┐ │
│ │ texto do livro │ painel direito do Lute         │ │ [Dicionário][Imagens] │ │
│ │                │  - formulário do termo         │ │ [Áudio]               │ │
│ │                │  - botões de dicionário        │ │  QWebEngineView real  │ │
│ │                │  (área dos iframes oculta)     │ │  + barra de ações     │ │
│ └────────────────┴────────────────────────────────┘ └───────────────────────┘ │
│ Barra de status: "Anki: conectado · 3 pendentes [Enviar agora]"  OCR: 40%    │
└──────────────────────────────────────────────────────────────────────────────┘
```
- O SidePanel pode ser recolhido (atalho), e a largura fica salva em `QSettings`.
- Um `QWebEngineProfile("lutanki")` **persistente** guarda cookies/logins dos dicionários entre sessões.

### 5.2 Ponte JS ↔ Python (QWebChannel)
Injeção via `QWebEngineScript`, sem alterar os templates do Lute:
- `qwebchannel.js` (do recurso `:/qtwebchannel/qwebchannel.js`) + `inject/bridge.js`, no *main world*, no `DocumentReady`, também em subframes.
- O formulário do termo roda num iframe do mesmo domínio (`wordframe`): os subframes usam `window.top.lutanki`.

Objeto `lutanki` exposto (métodos chamáveis do JS):

| Método | Faz |
|---|---|
| `lookup(url, kind)` | abre a URL na aba `kind` (`dict`, `image`, `audio`) do SidePanel |
| `openAudioSites(termId, langId, text)` | carrega o 1º site de áudio da língua na aba Áudio |
| `currentTerm(termId, langId, text)` | informa qual termo está aberto (para "usar este áudio/imagem") |

Sinais Python → JS: `audioAttached(termId, url)`, `imageAttached(termId, url)`, `ankiStatus(json)`; o formulário atualiza o player ou a imagem sem recarregar.

### 5.3 Dicionários na barra lateral (implementado na fase 1)
A `LutePage` (`lutanki/desktop/pages.py`) intercepta **toda navegação para um site externo**, em qualquer frame, em `acceptNavigationRequest`: cancela a navegação e abre a URL na barra lateral (regras em `lutanki/desktop/routing.py`). Os pop-ups (`window.open`, `target=_blank`) passam por `createWindow` e vão para o mesmo lugar. Um só mecanismo cobre os dicionários "embutidos", os "pop-up", a tradução de frases e os links externos, sem sobrescrever funções do Lute.
- Por quê: como o SidePanel é uma página de nível superior e não um iframe, o `X-Frame-Options` não se aplica e **qualquer dicionário abre**. Verificado com o Collins (`X-Frame-Options: SAMEORIGIN`).
- `inject/desktop.js` só zera o `contentLoaded` do `DictButton` antes de cada carga, para que clicar de novo numa aba reabra o dicionário (o iframe do Lute fica vazio, e sem isso o Lute acharia que já carregou).
- Páginas do próprio Lute (frases, busca de imagens `/bing/...`) continuam nos iframes do Lute.
- Aba escolhida pela URL: buscas de imagem (Bing/Google Imagens) → Imagens; Forvo → Áudio; o resto → Dicionário.
- **Bug encontrado no Lute (só no `develop`, não na 3.10.3):** `_load_popup` calcula `lookup_url`, mas passa `url` (sem a palavra) para `open_popup` (`dict-tabs.js:241`). Os dicionários "pop-up" abririam sem a palavra. Vale avisar o Lute original antes da próxima versão. No Lutanki, a interceptação recebe a URL que o Lute pedir.
- Pendente (polimento): a área de iframes de dicionário do Lute fica vazia quando o dicionário vai para a barra lateral. Dá para reaproveitar esse espaço com CSS injetado.

### 5.4 Captura de áudio
1. A aba Áudio usa um perfil com um `QWebEngineUrlRequestInterceptor`.
2. `interceptRequest(info)` marca como áudio se `info.resourceType() == ResourceTypeMedia` **ou** se a URL casar com `\.(mp3|ogg|oga|opus|wav|m4a|webm)(\?|$)`.
3. Emite o sinal (thread-safe) `audioDetected(url, pageUrl)` → a barra de ações mostra a lista "Áudios detectados" (mais recente no topo), cada um com ▶ (ouvir de novo) e **Usar este**.
4. "Usar este": o Python baixa com `requests` (mesmo `User-Agent`, `Referer` = página, e cookies do perfil se preciso) → `audio/store.py` salva `<sha1>.<ext>` → POST `/lutanki/term/<id>/audio`.
5. Limites conhecidos: áudio por `blob:`/MediaSource não é capturável. Nesse caso, o plano B é o TTS ou o Commons.

Os sites de áudio são configurados como "dicionários" do Lute com um novo `usefor = "audio"` (§12), com o mesmo marcador `[LUTE]` na URL. Exemplos: `https://forvo.com/word/[LUTE]/#es`, `https://en.wiktionary.org/wiki/[LUTE]`.

### 5.5 Imagens
- Mantém a busca do Lute (Bing → `/bing/...`), agora aberta no SidePanel.
- **Clique direito numa imagem** em qualquer aba → "Usar esta imagem no termo" (`lastContextMenuRequest().mediaUrl()`) → download → `userimages/<lgid>/` → cria `TermImage` (tabela `wordimages` do Lute).
- **Colar (Ctrl+V)** no formulário: um listener `paste` envia a imagem da área de transferência para `/lutanki/term/<id>/image`.

---

## 6. Dados (tabelas novas)

Migrações próprias em `lutanki/db/migrations/lutanki_YYYYMMDD_*.sql`, aplicadas com o `SqliteMigrator(location, repeatable)` do Lute (`lute/db/setup/migrator.py`). O controle fica na tabela `_migrations`, e o prefixo dos arquivos evita colisão com as migrações do Lute. Nenhuma tabela do Lute é alterada.

Esquema real em [`lutanki/db/migrations/lutanki_20261225_001_anki.sql`](../../lutanki/db/migrations/lutanki_20261225_001_anki.sql) (fase 2):

| Tabela | Para quê |
|---|---|
| `lutanki_settings` | configurações globais (chave/valor): `anki_enabled`, `ankiconnect_url`, `auto_ankiweb_sync` |
| `lutanki_language_settings` | por língua: envio ativo, baralho (vazio = `Lutanki::<Língua>`), faixa de níveis, cartão inverso, voz do TTS e idioma do OCR (fases 3–4) |
| `lutanki_term_context` | frase de contexto do termo (FK para `words`, apaga junto) |
| `lutanki_pending_context` | frase do último clique numa palavra, à espera de o termo ser salvo (vale por 1 h) |
| `lutanki_anki_notes` | vínculo termo ↔ nota do Anki + hash do último envio. **Sem FK para `words`**: precisa sobreviver à exclusão do termo, para marcar a nota como removida |
| `lutanki_sync_queue` | fila de envio, um item por termo (sem FK, pelo mesmo motivo) |

Mudanças em relação ao rascunho: as configurações globais ficam numa tabela própria (e não na `settings` do Lute, que vai inteira para o JavaScript das páginas); a frase pendente ganhou tabela própria; a tabela de áudio (`lutanki_term_audio`) entra na fase 3.

---

## 7. Integração com o Anki

### 7.1 Cliente
`AnkiConnectClient(url)`: `invoke(action, **params)` com `version: 6`, timeout de 5 s, `multi` para lotes. Exceções: `AnkiOffline` (conexão recusada) e `AnkiError` (resposta com `error`).

### 7.2 Preparação (na 1ª conexão e quando muda a configuração)
1. `modelNames`: se `Lutanki` não existir → `createModel` com os campos, templates e CSS abaixo. Se existir → `modelFieldNames` e `modelFieldAdd` para os campos que faltarem (nunca remove).
2. Para cada língua com o Anki ativo: `createDeck(LsDeckName)` (é idempotente).

### 7.3 Tipo de nota `Lutanki`
| Campo | Conteúdo |
|---|---|
| `Key` | `lt<WoID>` (1º campo: evita falso "duplicado" de palavras iguais em línguas diferentes, e é buscável) |
| `Termo` | texto do termo (sem os espaços invisíveis do Lute) |
| `Leitura` | `WoRomanization` (pinyin no chinês) |
| `Traducao` | `WoTranslation` (quebras de linha → `<br>`) |
| `Pai` | termo-pai + tradução dele (ex.: 먹다: comer) |
| `Frase` | frase de contexto com o termo em `<b class="alvo">…</b>` |
| `Imagem` | `<img src="lutanki_<sha1>.jpg">` |
| `Audio` | `[sound:lutanki_<sha1>.mp3]` |
| `AudioFrase` | TTS da frase (opcional, fase 3) |
| `Fonte` | título do livro, página |
| `Lingua` | nome da língua |
| `Inverso` | "1" se `LsReverse`, senão vazio |

- Cartão **Reconhecer**. Frente: `{{Frase}}` + `{{Termo}}` em destaque. Verso: `{{Leitura}}`, `{{Traducao}}`, `{{Pai}}`, `{{Imagem}}`, `{{Audio}}`.
- Cartão **Produzir**: frente envolta em `{{#Inverso}}…{{/Inverso}}`. Só é gerado quando o campo não está vazio.
- Tags: `lutanki`, `lutanki::<lingua>`, as tags do termo e dos pais no Lute, `nivel::<status>`.

### 7.4 Gatilho (sem tocar no código de salvar do Lute)
`anki/queue.py` registra listeners do SQLAlchemy na `db.session`:
- `after_flush` (onde os termos novos já têm ID e as listas new/dirty/deleted ainda valem): coleta os `Term` (`lute/models/term.py`) novos, alterados ou apagados, e as mudanças em `TermImage`; mudanças de etiquetas e pais aparecem como `Term` alterado.
- Grava na fila (`INSERT … ON CONFLICT DO UPDATE`, com `SqDueAt = agora + 3 s`) na mesma transação, e copia a frase pendente para `lutanki_term_context` se o termo ainda não tiver frase.
- Qualquer erro no listener é registrado no log e **nunca** interrompe o salvamento do Lute.
- Os filhos de um pai alterado também entram na fila, porque o campo `Pai` deles muda.

Assim, o formulário do termo, a edição em massa, a importação de CSV e a mudança de nível durante a leitura passam todos pelo mesmo caminho.

### 7.5 Worker (thread)
A cada 2 s (ou quando acordado por um evento):
1. `version` → se `AnkiOffline`, publica o status "Anki fechado · N pendentes" e dorme 15 s.
2. Pega os itens com `SqDueAt <= agora` (lote de até 25).
3. Para cada termo:
   - **Termo apagado** → se já existe nota: adiciona a tag `lutanki::removido` (não apaga). Remove o item da fila.
   - **Língua desativada** → nada é enviado.
   - **Sem nota ainda e status fora da faixa** (98/99 nunca) → nada é criado.
   - **Nota existente** → é sempre atualizada, inclusive quando a palavra vira "conhecida" (a etiqueta passa a `nivel::conhecida`). Mudou em relação ao rascunho, que marcava essas notas como removidas.
   - Monta os campos (`fields.py`). A frase vem de `lutanki_term_context`; se não houver, da 1ª referência do termo nos livros (`ReferencesRepository` do Lute).
   - Calcula o hash dos campos + mídia. Se for igual a `AnHash` → nada a fazer.
   - Mídia: `storeMediaFile` com `path` (caminho local absoluto) e nome `lutanki_<sha1>.<ext>` (o nome por conteúdo evita reenviar).
   - Se existe `AnNoteID` e `notesInfo` o encontra → `updateNote` (campos + etiquetas) e `changeDeck`. As etiquetas que o usuário pôs na nota no Anki são preservadas; as do Lutanki (`lutanki*`, `nivel::*`) são substituídas.
   - Senão → `findNotes "Key:lt<WoID>"` (recupera o vínculo se o banco local foi perdido); se não achar → `addNote`.
   - Grava em `lutanki_anki_notes` e remove da fila.
4. Erro → `SqAttempts += 1`, `SqError`, nova tentativa com espera crescente (até 10 min). Depois de 5 falhas o item aparece em destaque na página de status.
5. Depois de um lote com envios e `auto_ankiweb_sync` ativo → ação `sync` do AnkiConnect, **no máximo 1× a cada 10 min**, para o celular receber sem precisar sincronizar à mão.

### 7.6 Sincronização reversa (Anki → Lute)
Na inicialização e a cada 30 min, se ativa:
- `findCards "note:Lutanki card:Reconhecer"` → `cardsInfo` → intervalo por nota → `Key` → WoID.
- Mapeamento padrão: intervalo ≥ 21 d → 5; ≥ 7 d → 4; ≥ 3 d → 3.
- **Só sobe o nível**, nunca desce, e nunca mexe em 98/99. A mudança vai direto em SQL e não entra na fila, para não criar um ciclo.

---

## 8. Frase de contexto (implementado na fase 2)
- `inject/desktop.js`, na página de leitura: depois de cada `mouseup` numa palavra (e depois de o Lute tratar a seleção), pega a palavra clicada, ou as palavras selecionadas (`.newmultiterm`), e o texto da frase (`data-sentence-id` + `data-paragraph-id`, montado com o `_get_textitems_text` do próprio Lute). Envia `POST /lutanki/context` com língua, texto, frase, livro e página.
- O servidor guarda em `lutanki_pending_context`. Quando o termo é salvo, o listener copia a frase para `lutanki_term_context` **se ainda não houver frase**: a primeira frase em que você encontrou a palavra é a que vale.
- Não foi preciso mexer no formulário do termo. A troca manual da frase fica para depois.
- Só funciona no app desktop. No Lute pelo navegador, vale a 1ª referência do termo nos livros.

---

## 9. Áudio
- **Fontes, em ordem:** (1) seletor no site (§5.4); (2) **Commons/Lingua Libre** (fase 3b): API do Wikimedia Commons buscando arquivos `LL-*-<palavra>.wav` e `<Lc>-<palavra>.ogg`, com os resultados listados na aba Áudio; (3) **TTS**: botão "Gerar voz" → `edge-tts` com `LsTtsVoice` → mp3.
- O formulário do termo mostra um player com o áudio atual e os botões **Trocar** e **Remover**.
- `AudioFrase`: TTS da frase inteira, gerado quando a nota é enviada, se a opção estiver ligada na língua.

---

## 10. OCR de PDF
Ponto de entrada: `_get_pdf_content` em `lute/book/service.py` passa a chamar `lutanki.ocr.pdf.extract_text(stream, lang)` (patch, §12).

1. Para cada página, extrai o texto com `pypdf` (como o Lute faz hoje).
2. Uma página com menos de 20 caracteres úteis é tratada como **imagem**: é renderizada com `pypdfium2` a 300 dpi e passa por `pytesseract` com `LsOcrLang` (para o chinês, use `--psm 6` e `chi_sim` ou `chi_tra`).
3. Se o PDF tiver páginas-imagem, o processamento roda como **tarefa em segundo plano**: `POST /lutanki/ocr` devolve um job id, a página de progresso consulta `/lutanki/ocr/<job>`, e no fim abre o formulário de novo livro do Lute já preenchido para revisão.
4. `cleanup.py` (vale também para PDFs com texto, e melhora a importação atual):
   - remove linhas repetidas em mais de 50% das páginas (cabeçalhos e rodapés) e números de página isolados;
   - junta palavras hifenizadas na quebra de linha (`pala-\nvra` → `palavra`), exceto em CJK;
   - junta linhas em parágrafos; uma linha em branco separa parágrafos;
   - em CJK, remove os espaços espúrios que o OCR põe entre caracteres.
5. Se o `tesseract` não estiver instalado, mostra uma mensagem clara com o comando `apt`.

---

## 11. Línguas
- **Europeias:** o parser padrão do Lute (`space_delimited_parser.py`) e as definições prontas em `lute/db/language_defs`.
- **Chinês:** o plugin `lute-mandarin` (instalado em modo editável). Para **juntar palavras** que o jieba separou errado, o Lute já permite selecionar vários tokens e criar um termo de várias palavras. Novidades:
  - opção simplificado ↔ tradicional (opencc) na exibição;
  - **dicionário de usuário do jieba** editável (palavras que nunca devem ser separadas), relido ao reabrir o livro.
- **Coreano:** novo plugin `plugins/lute-korean` (entry point `lute.plugin.parse`, igual ao mandarim):
  - o token de leitura continua sendo o *eojeol* (palavra entre espaços), para o texto ficar natural;
  - `kiwipiepy` calcula a forma de dicionário, e o formulário sugere o **termo-pai** (학교에서 → 학교; 먹었어요 → 먹다) por `GET /lutanki/ko/lemma?text=`.

---

## 12. Alterações no núcleo do Lute (lista fechada)
| Arquivo | Alteração |
|---|---|
| `lute/app_factory.py` | chamar `lutanki.init_app(app)` no fim de `_create_app` (**feito na fase 2**) |
| `lute/language/forms.py` | adicionar `("audio", "Audio")` em `usefor` |
| `lute/book/service.py` | `_get_pdf_content` delega para `lutanki.ocr` |
| `lute/templates/read/term_form_base.html` (ou `term/_form.html`) | incluir `{% include "lutanki/term_extras.html" %}`: player de áudio, campo oculto da frase, área de colar imagem |
| `pyproject.toml` | extra `desktop` (PySide6) e comando `lutanki` (**feito na fase 1**) |

Os dicionários na barra lateral não precisaram de nenhuma alteração no Lute (§5.3).

A exportação manual do Lute para o Anki (`lute/ankiexport`) continua lá, intocada. A documentação recomenda deixá-la desativada para não duplicar notas.

---

## 13. Telas novas (blueprint `/lutanki`)
Fase 2: `/lutanki/settings` e `/lutanki/anki`, abertas pelo menu **Lutanki** da janela e pelo botão "Anki: …" da barra de status. Os itens de TTS, OCR e sincronização reversa entram nas fases seguintes.

- **Configurações → Lutanki:** URL do AnkiConnect + "Testar conexão", tipo de nota, sincronização automática com o AnkiWeb, sincronização reversa (limites), e uma tabela por língua (baralho, ativo, faixa de níveis, cartão inverso, voz do TTS, idioma do OCR).
- **Status do Anki:** pendentes, falhas (com a mensagem de erro e um botão de tentar de novo), último envio, botão "Reenviar tudo desta língua".
- **Progresso do OCR.**

---

## 14. Empacotamento (Linux)
- **Desenvolvimento:** `python -m venv .venv && pip install -e . -e plugins/lute-mandarin -e plugins/lute-korean` → o comando `lutanki` fica disponível.
- `pyproject.toml` do fork ganha: dependências do §3 e `[project.scripts] lutanki = "lutanki.desktop.main:main"` (o `lute` original continua funcionando no navegador).
- **Distribuição (depois):** PyInstaller *onedir*, com o arquivo `.desktop` e o ícone em `packaging/`. O tesseract continua vindo do sistema.
- **Atenção:** o Lute empacota com o `flit`, que inclui um único módulo (`lute`). Em modo editável o pacote `lutanki/` funciona porque a raiz do repositório entra no `sys.path`; para gerar um wheel/instalador será preciso trocar o build (ex.: hatchling com os dois pacotes) ou empacotar só pelo PyInstaller.

---

## 15. Testes
- **A suíte do Lute** (`pytest tests/unit`) deve continuar passando: é a garantia de que os patches não quebraram nada.
- **`tests/lutanki/`:**
  - AnkiConnect falso (servidor HTTP mínimo em thread, que grava as ações recebidas): preparação do tipo de nota, add, update sem duplicar, mudança de baralho, tag `removido`, fila com o Anki "desligado", e `sync` limitado a 1× a cada 10 min;
  - `fields.py`: termo com pai, sem frase (cai no `SentenceLookup`), chinês com pinyin;
  - `cleanup.py`: casos de cabeçalho, rodapé, hifenização e CJK;
  - parser coreano: lematização de exemplos.
- **Manual, ponta a ponta** (com o Anki real): o checklist de verificação do PLANO.md.

---

## 16. Ordem de implementação (detalhe das fases 1 e 2)
**Fase 1: base**
1. Fork no GitHub, clone em `~/Desktop/samuel/lutanki`, remoto `upstream`, venv, `lute` rodando e testes do Lute passando.
2. `lutanki/desktop`: janela, servidor em thread, perfil persistente, SidePanel com abas.
3. Interceptação das navegações externas → barra lateral; `desktop.js` para reabrir dicionários.
✔ Pronto quando: um dicionário que se recusava a abrir dentro do Lute carrega na barra lateral. **(Concluída: ver DESENVOLVIMENTO.md.)**
A ponte QWebChannel (§5.2) fica para a fase 3, quando o formulário do termo precisar conversar com o Python (áudio, imagem).

**Fase 2: Anki automático**
1. Migrações + `lutanki_language_settings` com valores padrão para cada língua existente.
2. `client.py`, `notetype.py`, `fields.py` (com testes no AnkiConnect falso).
3. Listeners → fila → worker; status na barra inferior.
4. Captura da frase de contexto.
5. Tela de configurações e de status.
✔ Pronto quando: os critérios da fase 2 no PLANO.md passam com o Anki real. **(Implementada e testada contra um AnkiConnect falso; falta o teste com o Anki real.)**

Fases 3–6 seguem o PLANO.md, com o detalhamento das seções 5.4–5.5 e 9–11.

---

## 17. Decisões padrão (mudáveis)
| Tema | Padrão escolhido |
|---|---|
| Quais níveis criam nota | 1 a 5 (98/99 nunca); nota existente é sempre atualizada |
| Termo apagado no Lute | tag `lutanki::removido` no Anki, não apaga |
| Frase de contexto | a primeira encontrada; troca manual |
| Sincronização com o AnkiWeb | automática, no máximo 1× a cada 10 min |
| Sincronização reversa | ligada, só sobe o nível |
| TTS | edge-tts (online); Piper offline como opção futura |
| Cartão inverso | desligado por padrão |
