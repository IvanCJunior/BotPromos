# Teste da nova IA visual

Este teste é isolado: não modifica o fluxo do bot, não publica no WhatsApp e não altera o rewriter atual.

## Pré-requisitos

- Ollama aberto no Windows.
- Modelos instalados: `moondream:latest` e `llama3.2:3b`.
- Dependências já usadas pelo projeto: `requests` e `Pillow`.

Confira os modelos com:

```powershell
ollama list
```

## Executar

Na pasta raiz do BotPromos:

```powershell
python -m ai.testar_nova_ia "C:\caminho\para\produto.jpg" --produto "Moletom preto com capuz e bolso frontal" --preco "R$ 40 no Pix"
```

Troque o caminho, o título e o preço pelos dados reais do produto testado.

O programa:
1. Redimensiona a imagem para reduzir o volume enviado ao modelo.
2. Pede ao Moondream uma descrição apenas do que está visível.
3. Descarrega o Moondream ao terminar a etapa.
4. Envia os dados do anúncio e a observação visual ao Llama 3.2.
5. Descarrega o Llama e mostra a legenda para avaliação.

Os modelos são chamados sequencialmente com `keep_alive: 0`, para evitar que permaneçam carregados após cada chamada. O resultado é apenas uma sugestão: revise antes de usar. Nenhuma mensagem é enviada ao Telegram ou WhatsApp.
