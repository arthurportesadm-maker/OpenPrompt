# OpenPrompt

Você fala, e o texto sai pronto no campo onde está o cursor.

| Atalho | O que faz |
|---|---|
| **Ctrl + F8** | **Ditar texto.** Escreve o que você falou no formato do lugar: e-mail, documento, conversa, notas, código. |
| **Ctrl + F9** | **Melhorar prompt.** Transforma a fala em um prompt com as práticas da Anthropic, ajustado à IA de destino. |
| **Esc** | Descarta a gravação (só funciona enquanto você grava). |

Um toque começa, outro toque termina. Também dá para clicar na barra flutuante, que fica pequena e cresce quando o mouse passa por cima. Para ficar só com o ícone perto do relógio, desligue a barra em Ajustes. Os atalhos podem ser trocados em Ajustes.

Enquanto você fala, as palavras aparecem junto da barra. Elas são uma prévia: as mais apagadas ainda podem mudar, e o app cola só o texto final. Dá para desligar em Ajustes, por exemplo ao compartilhar a tela.

## O que você pode dizer
- **No ditado:** "em tópicos", "tudo em um parágrafo só", "novo parágrafo", "título: ...", "mais formal", "resume isso", "escreve em inglês", "corrigindo, é João". O app aplica a instrução e não a escreve. Três ou mais itens viram lista mesmo sem você pedir. Perguntas e pedidos são escritos, nunca respondidos.
- **No prompt:** "faz um prompt pro Haiku que...", "manda pro ChatGPT...". A IA que você diz vale mais que a escolhida no app, e a escolhida vale mais que a janela.

## Instalar
1. Baixe o [openprompt.zip](https://github.com/arthurportesadm-maker/openprompt/releases/latest/download/openprompt.zip) e extraia.
2. Dê dois cliques em `instalar.bat`. Ele instala o que falta, cria o atalho "OpenPrompt" na área de trabalho e abre o app.
3. No app, clique em **Entrar com o ChatGPT** e aceite o uso do plano no navegador.

Na primeira abertura, o app baixa o modelo de voz (cerca de 490 MB). O Windows pode avisar que o arquivo veio da internet: escolha "Mais informações" e "Executar assim mesmo".

## Atualizar
O app avisa quando há versão nova: clique em **Atualizar agora**. Ele baixa, fecha, atualiza e abre de novo. Para procurar na hora, use Ajustes, "Procurar atualização". Se a versão nova não instalar, a anterior volta sozinha.

Versões até a 0.6.0 ainda não têm esse botão. Nesse caso, feche o app (ícone perto do relógio, botão direito, Sair) e siga os passos de instalação uma última vez.

Nos dois casos, sua conta, seus ajustes e seu histórico continuam, inclusive se você usava o app com um nome antigo (OpenProsa ou Whisper Arthur).

## O que sai do seu computador
- **Áudio:** nada. A transcrição é local (faster-whisper). O login do ChatGPT [não cobre transcrição](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations).
- **Para o ChatGPT:** a fala transcrita, o tipo de lugar (como "e-mail, Gmail") e o que você escreveu em Personalizar. O título da janela só vai se você ligar essa opção.
- **Tela:** o app não captura. Lê só o nome do programa e o título da janela.
- **Teclado:** o app não escuta o que você digita. O Windows avisa só quando um dos atalhos é apertado.
- **Para o GitHub:** ao abrir e de hora em hora, o app pergunta qual é a versão mais nova. Nada seu é enviado. Dá para desligar em Ajustes.
- **No disco**, em `%APPDATA%\OpenPrompt`: login e histórico ficam criptografados pelo Windows (DPAPI). O registro `app.log` não guarda falas, títulos nem senhas.
- **Bloqueio:** o app não grava em páginas de login, bancos e gerenciadores de senha. A lista está em Ajustes.

## Quando algo dá errado
- **A IA falhou ou o limite acabou:** sua fala fica guardada. A barra oferece tentar de novo ou colar sem IA.
- **Você trocou de janela durante a espera:** o app não cola no lugar errado. O texto fica copiado para você usar Ctrl + V.
- **O atalho não responde:** outro programa pode usar a mesma combinação. Ajustes mostra o conflito. Em programas abertos como administrador, o Windows impede o app de colar.
- **O login falhou:** a mensagem aparece no app e o detalhe em `app.log` (Ajustes, "Abrir a pasta de dados e registros").

## Limites
- No Plus, o limite de 5 horas é [compartilhado entre todos os apps](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions) que usam seu plano.
- A OpenAI libera esse uso para apps abertos ou locais. Para vender ou hospedar o app, é preciso [pedir acesso](https://developers.openai.com/siwc/token-sharing-open-source).
- Alguns sites não põem o próprio nome no título da aba. Nesse caso, o ditado usa um formato neutro e o prompt segue a "IA de destino" escolhida.

## Como o texto muda em cada lugar
| Lugar | Formato |
|---|---|
| Gmail e Google Docs (no navegador) | listas e títulos de verdade |
| Chats de IA, Notion, Obsidian, GitHub, VS Code | Markdown |
| Word, Outlook, WhatsApp, Slack e outros | texto simples, com "- " nas listas |
| Planilha, busca e terminal | uma linha só; no terminal, uma quebra colada poderia executar o comando |
| Overleaf | LaTeX |

## Regras do modo prompt
As regras vêm da skill "otimizar-prompt", do autor do app, e dos guias da Anthropic. O prompt diz só o que você disse, com mais clareza: o app não inventa requisito, papel, formato nem tamanho. O prompt sai organizado em tags XML, como `<contexto>`, `<tarefa>`, `<requisitos>` e `<formato>`, e só com as que você deu conteúdo. Ficam sem tags a pergunta solta, a continuação de uma conversa, a busca no Perplexity e a descrição de imagem. Se faltar algo sem o qual a tarefa não anda, aparece um espaço entre colchetes para você preencher.

Fontes: [boas práticas](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices), [Opus 5.6](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-6), [Sonnet 5.6](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-sonnet-5-6), [Haiku 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-haiku-5-5), [Fable 5.2](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5-2). As instruções completas estão em `openprompt/prompts.py`.

## Letras
Gabarito e Figtree, ambas de uso livre (licença OFL, em `openprompt/ui/fonts`). Vão junto com o app.

## Para desenvolver
- `engine.py`: gravação, transcrição e IA, sem interface. `streaming.py`: transcrição e prévia durante a fala. `ui/`: janela, barra, texto ao vivo e colagem. Cores e letras ficam em `ui/theme.py`. `win.py`: tudo que chama o Windows. `context.py`: reconhece o lugar e o formato que ele aceita. `prompts.py`: instruções para a IA. `output.py`: acabamento do texto. `voice_model.py`: download do modelo de voz. `auth.py` e `llm.py`: ChatGPT. `update.py`: atualização.
- Testes: `pip install pytest` e `python -m pytest tests`.
- Publicar uma versão: mude o número em `openprompt/__init__.py`, descreva a mudança em `MUDANCAS.md` e leve para a `main`. O GitHub testa no Windows e publica a versão; os apps abertos avisam em até uma hora.
- Diagnóstico no terminal, na pasta instalada: `ambiente\Scripts\python -m openprompt context` (ou `login`, `models`, `test-llm`, `log`).
