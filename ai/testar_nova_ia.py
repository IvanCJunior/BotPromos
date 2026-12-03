"""Teste isolado da nova IA visual do BotPromos.

Não altera o fluxo de produção. Executa Moondream e depois Llama 3.2,
descarregando cada modelo após a chamada para reduzir o uso de memória.
"""
from __future__ import annotations

import argparse
import base64
import io
import sys
from pathlib import Path

import requests
from PIL import Image, ImageOps

OLLAMA_URL = "http://localhost:11434/api/generate"
MODELO_VISAO = "moondream:latest"
MODELO_TEXTO = "llama3.2:3b"
TIMEOUT = (5, 180)
MAX_DIMENSAO_IMAGEM = 1024


def preparar_imagem(caminho: Path) -> str:
    """Redimensiona e converte a imagem para JPEG antes de enviar ao Ollama."""
    with Image.open(caminho) as original:
        imagem = ImageOps.exif_transpose(original).convert("RGB")
        imagem.thumbnail((MAX_DIMENSAO_IMAGEM, MAX_DIMENSAO_IMAGEM))
        buffer = io.BytesIO()
        imagem.save(buffer, format="JPEG", quality=85, optimize=True)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def consultar_ollama(payload: dict, etapa: str) -> str:
    try:
        resposta = requests.post(
            OLLAMA_URL,
            json=payload,
            timeout=TIMEOUT,
        )
        resposta.raise_for_status()
        texto = (resposta.json().get("response") or "").strip()
        if not texto:
            raise RuntimeError("O Ollama retornou uma resposta vazia.")
        return texto
    except requests.exceptions.ConnectionError as erro:
        raise RuntimeError(
            "O Ollama não respondeu. Abra o Ollama e tente novamente."
        ) from erro
    except requests.exceptions.Timeout as erro:
        raise RuntimeError(
            f"Tempo limite excedido durante a etapa: {etapa}."
        ) from erro
    except requests.exceptions.HTTPError as erro:
        detalhe = ""
        try:
            detalhe = resposta.json().get("error", "")
        except Exception:
            pass
        raise RuntimeError(
            f"Erro do Ollama em {etapa}: {detalhe or erro}"
        ) from erro


def analisar_imagem(imagem_base64: str) -> str:
    print("\n[1/2] Analisando a imagem com Moondream...")
    return consultar_ollama(
        {
            "model": MODELO_VISAO,
            "prompt": (
                "Describe only what is clearly visible in this product photo. "
                "Identify the main object, visible color, shape and visible details. "
                "Do not guess brand, model, material, gender, purpose or hidden features. "
                "If uncertain, say so. Keep the description short."
            ),
            "images": [imagem_base64],
            "stream": False,
            "keep_alive": 0,
            "options": {"temperature": 0.1, "num_predict": 100},
        },
        "análise visual",
    )


def criar_legenda(produto: str, preco: str, observacao_visual: str) -> str:
    print("[2/2] Criando a legenda com Llama 3.2...")
    prompt = f"""
Você é redator de ofertas para WhatsApp. Escreva em português brasileiro.

DADOS DO ANÚNCIO (fonte principal):
{produto}

PREÇO INFORMADO:
{preco or "Não informado"}

OBSERVAÇÃO DA IMAGEM (fonte auxiliar; pode conter erros):
{observacao_visual}

REGRAS:
- Crie uma chamada comercial criativa e específica para este produto.
- Não faça simples troca de sinônimos da chamada original, se houver uma.
- Use a imagem para contextualizar, mas não trate suposições visuais como fatos.
- Em caso de divergência, priorize o título/dados do anúncio e não afirme o detalhe visual duvidoso.
- Não invente gênero, material, marca, modelo, benefícios, funções ou características.
- Não invente nem altere preço, desconto, cupom ou forma de pagamento.
- Se houver preço, preserve-o exatamente como informado.
- Estruture em até 3 linhas: chamada criativa, produto/preço e fechamento curto.
- Evite clichês vazios e exageros.
- Retorne somente a legenda, sem explicações.
"""
    texto = consultar_ollama(
        {
            "model": MODELO_TEXTO,
            "prompt": prompt,
            "stream": False,
            "keep_alive": 0,
            "options": {
                "temperature": 0.55,
                "top_p": 0.85,
                "num_predict": 110,
                "repeat_penalty": 1.15,
            },
        },
        "geração da legenda",
    )
    return "\n".join(linha.strip() for linha in texto.splitlines() if linha.strip())


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Testa Moondream + Llama sem alterar o robô de produção."
    )
    parser.add_argument("imagem", help="Caminho da imagem do produto.")
    parser.add_argument(
        "--produto",
        required=True,
        help="Título e informações confirmadas do anúncio.",
    )
    parser.add_argument(
        "--preco",
        default="",
        help="Preço exatamente como deve aparecer na legenda.",
    )
    args = parser.parse_args()

    caminho = Path(args.imagem).expanduser()
    if not caminho.is_file():
        print(f"ERRO: imagem não encontrada: {caminho}", file=sys.stderr)
        return 2

    try:
        imagem_base64 = preparar_imagem(caminho)
        descricao_visual = analisar_imagem(imagem_base64)
        print("\nObservação visual:")
        print(descricao_visual)

        legenda = criar_legenda(args.produto, args.preco, descricao_visual)
        print("\n" + "=" * 60)
        print("LEGENDA GERADA PARA AVALIAÇÃO — NÃO PUBLICADA")
        print("=" * 60)
        print(legenda)
        print("=" * 60)
        print("\nTeste concluído. Nenhuma mensagem foi enviada ao WhatsApp.")
        return 0
    except (OSError, RuntimeError, requests.RequestException) as erro:
        print(f"\nERRO: {erro}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
