# Lutanki: plano geral (fork do Lute v3 + Anki + áudio, desktop, local)

## Contexto
Você usava o **Lute** (Learning Using Texts) para ler livros em outras línguas: clicar numa palavra, dar nível 1–5, escrever notas, achar imagem e consultar um dicionário online na barra lateral. Agora quer:
1. que tudo o que registrar vá **automaticamente para o Anki**, com **um baralho por língua**;
2. um **seletor de áudio**, como o do dicionário: abrir um site com a pronúncia, clicar no áudio certo e ele vir junto para o cartão;
3. ler também **PDFs escaneados** (páginas que são foto), que o Lute não lê.

Decisões tomadas: **fork do Lute v3** (código aberto, licença MIT, Python/Flask), **app desktop**, línguas **europeias + chinês**, **sem importar dados antigos**. As escolhas técnicas finas (bibliotecas, versões) ficam para a fase de especificação.

## Dá para fazer? Sim, com uma ressalva
| Desejo | Viável? | Como |
|---|---|---|
| Ir para o AnkiWeb | **Sim, de forma indireta** | O AnkiWeb **não tem API pública**. O caminho padrão é o add-on **AnkiConnect** no Anki Desktop (servidor local `localhost:8765`): o app cria baralhos, notas e mídia nele, e o próprio Anki sincroniza com o AnkiWeb e o celular. **Ressalva:** o Anki Desktop precisa estar aberto na hora do envio (por isso o plano tem uma fila de pendências). |
| Um baralho por língua | Sim | AnkiConnect `createDeck` (ex.: `Lutanki::Espanhol`, `Lutanki::Chinês`). |
| Imagem sem ir ao Google | Sim (o Lute já faz) | Mantém a busca do Lute e adiciona colar da área de transferência e clique direito → "usar esta imagem" na barra lateral. |
| Dicionário na barra lateral | Sim, e melhor que no Lute | No Lute o dicionário abre num *iframe*, e muitos sites bloqueiam isso (cabeçalho `X-Frame-Options`); **era por isso que alguns não funcionavam**. No desktop, a barra lateral é uma janela de navegador de verdade, e qualquer site abre. |
| Seletor de áudio | Sim | O site de pronúncia (Forvo, Wiktionary etc.) abre na barra lateral; o app **observa os arquivos de áudio que a página carrega** (.mp3/.ogg) quando você clica em ouvir e mostra um botão "usar este áudio". Também terá TTS (voz sintética) como plano B. |
| PDF escaneado | Sim | OCR (Tesseract, com pacotes de idioma, incluindo chinês) quando o PDF não tem camada de texto. |

**O que o Lute v3 já tem** (reaproveitar, não refazer): leitor com níveis 1–5 / "conhecida" / "ignorar", notas, termo-pai (ligar conjugações à raiz), expressões de várias palavras, dicionários por URL com `###`, busca de imagem, importação de txt/epub/pdf/srt, plugin para mandarim, e **exportação para o Anki via AnkiConnect** ([manual](https://luteorg.github.io/lute-manual/usage/ankiexport/index.html)). Só que essa exportação é manual, exige baralho e tipo de nota já criados no Anki e não tem campo de áudio. O fork automatiza e completa isso.

## Arquitetura geral
```
┌──────────────── App desktop (casca) ─────────────────┐
│  Janela principal: leitor do Lute (Flask local)      │
│  Barra lateral: navegador de verdade (abas):         │
│     Dicionário | Imagens | Áudio                     │
│     └─ observa as requisições de mídia → "usar este" │
└───────────────┬──────────────────────────────────────┘
                │ HTTP local
        Lute v3 (Python/Flask + SQLite)  ← fork
          ├─ módulo anki_sync  ──►  AnkiConnect ──► Anki Desktop ──► AnkiWeb ──► celular
          ├─ módulo audio      (salva o áudio escolhido / TTS)
          └─ módulo ocr        (PDF escaneado → texto)
```
- **Casca desktop:** sobe o servidor do Lute em segundo plano e abre uma janela. Candidata recomendada: **PySide6 (QtWebEngine)**, por manter tudo em Python como o Lute e permitir interceptar requisições para capturar áudio. Alternativa: Electron. Decide-se na especificação.
- **Fork sustentável:** colocar o código novo em módulos/plugins separados e mexer o mínimo no núcleo, para conseguir puxar as atualizações do Lute original (e talvez contribuir de volta).

## Como o app funciona (fluxo do usuário)
1. **Configurar a língua** (uma vez): dicionários (URLs com `###`), sites de áudio e voz do TTS. O app cria sozinho no Anki o baralho `Lutanki::<Língua>` e o tipo de nota `Lutanki`.
2. **Importar o livro:** PDF, EPUB, TXT. Se o PDF não tiver texto, oferece OCR (com aviso de que demora) e permite revisar/limpar cabeçalhos e números de página.
3. **Ler:** as palavras aparecem coloridas por nível; passar o mouse mostra a nota, a imagem e o nível (como no Lute).
4. **Clicar numa palavra:** abre o formulário (tradução, notas, nível 1–5, termo-pai, imagem, áudio) e a barra lateral já pesquisa no dicionário principal. Abas **Imagens** e **Áudio** ao lado.
5. **Escolher áudio:** na aba Áudio, clicar no play da pronúncia desejada → botão "usar este áudio" → o arquivo é salvo localmente e ligado ao termo.
6. **Salvar:** grava no banco local e **envia ou atualiza a nota no Anki** com palavra, frase de contexto, tradução, imagem e áudio. Se o Anki estiver fechado, a nota entra numa **fila de pendências**, enviada quando ele abrir (indicador "3 pendentes").
7. **No Anki/celular:** sincronizar e estudar. O cartão chega com tudo.

### Modelo do cartão (tipo de nota `Lutanki`)
Campos: `LuteID` (identificador estável, para **atualizar** em vez de duplicar), `Termo`, `Leitura` (pinyin no chinês), `Tradução`, `Notas`, `Frase` (frase do livro com a palavra destacada), `Imagem`, `Áudio`, `ÁudioFrase` (opcional), `Fonte` (livro/página), `Tags`.
- Frente: frase com a palavra destacada + palavra. Verso: tradução, imagem, áudio, notas.
- Opcional: segundo cartão inverso (tradução → palavra).

## Funcionalidades que recomendo (além do que você pediu)
**Prioridade alta**
- **Frase de contexto no cartão** ("sentence mining"): captura automática da frase em que a palavra apareceu. É o que mais aumenta a retenção no Anki.
- **Sincronização de volta (Anki → leitor):** ler os intervalos de revisão no Anki e subir o nível da palavra no leitor (ex.: intervalo ≥ 21 dias → nível 5). Assim o leitor reflete o que você de fato sabe.
- **Regras de envio:** escolher quais níveis vão para o Anki (ex.: só 1–3; "conhecida"/"ignorar" nunca).
- **Chinês:** pinyin automático com tons, segmentação de palavras corrigível (juntar/separar quando o separador errar) e opção simplificado/tradicional.

**Prioridade média**
- **Fontes de áudio em camadas:** 1) seletor no site (Forvo, Wiktionary); 2) busca automática no Wikimedia Commons/Lingua Libre (gratuito, com API); 3) TTS como último recurso.
- **Áudio da frase inteira** via TTS, para treinar a escuta.
- **Estatísticas:** palavras novas por dia, % de palavras conhecidas por livro.
- **Backup automático** do banco SQLite e da pasta de mídia.

**Opcional / futuro**
- Explicação por IA da palavra no contexto da frase (precisa de internet e de chave de API).
- Importar legendas de vídeo (.srt já é suportado pelo Lute).

## Riscos e limitações
- **Anki precisa estar aberto** para receber as notas (a fila de pendências resolve). Não existe envio direto ao AnkiWeb sem o Anki Desktop.
- **Sites de áudio/dicionário mudam:** a captura por observação de requisições é genérica (não depende do layout do site), mas alguns sites podem dificultar. O Forvo tem API paga e termos de uso; para uso pessoal, o seletor manual é o caminho mais seguro.
- **Qualidade do OCR** varia com a digitalização; chinês exige o pacote de idioma certo e revisão.
- **Mídia no AnkiWeb:** há relatos recentes no fórum do Anki de mídia que não sincroniza em certas versões. Verificar no teste ponta a ponta.
- **Acompanhar o Lute original:** quanto mais o núcleo for alterado, mais difícil puxar atualizações.

## Fases sugeridas
1. **Base:** fork do `LuteOrg/lute-v3` rodando no Linux e a casca desktop abrindo o leitor + barra lateral de dicionário (já resolve os dicionários que não abriam).
2. **Anki automático:** criar baralho por língua e tipo de nota, enviar/atualizar ao salvar, fila de pendências, frase de contexto.
3. **Áudio:** aba de áudio com captura do clique, armazenamento local, envio ao Anki, TTS de reserva.
4. **OCR:** detectar PDF sem texto, aplicar OCR, tela de revisão.
5. **Chinês:** pinyin com tons (colorido no cartão), segmentação corrigível, simplificado/tradicional.
6. **Extras:** sincronização de volta do Anki, estatísticas, backup.

## Verificação (critérios de pronto por fase)
- Fase 1: abrir num dicionário que falhava no Lute (ex.: um site com `X-Frame-Options`) e ele carregar na barra lateral.
- Fase 2: salvar uma palavra em espanhol e outra em chinês → aparecem em `Lutanki::Espanhol` e `Lutanki::Chinês`. Editar a palavra → a nota é atualizada, não duplicada. Com o Anki fechado → entra na fila; ao abrir → é enviada.
- Fase 3: escolher um áudio no Forvo/Wiktionary → toca no Anki Desktop e, depois de sincronizar, no AnkiDroid/AnkiMobile.
- Fase 4: importar um PDF escaneado em alemão e outro em chinês → texto legível e clicável.
- Fase 5: um livro chinês em tradicional importado como simplificado (ou o contrário); uma palavra que o jieba cortou errado, corrigida com "Juntar sempre", aparece inteira ao reabrir a página; o cartão do Anki mostra o pinyin com tons, colorido.
- Fase 6: revisar no Anki um cartão até o intervalo passar de 7 dias → a palavra sobe para o nível 4 no Lute; a página de estatísticas mostra as palavras do dia; um backup restaurado com `lutanki --restore` devolve livros, palavras, imagens e áudios.
- Ponta a ponta: ler uma página, registrar 5 palavras com imagem e áudio, sincronizar o Anki e estudar no celular.

## Próximo passo
Fase de especificação: escolher a casca (PySide6 ou Electron), definir o esquema das tabelas novas (fila, áudio), o mapeamento exato dos campos e o empacotamento para Linux.
