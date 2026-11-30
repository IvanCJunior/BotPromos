"""Controlador público de demonstração: não executa o robô."""
def status():
    return {
        "rodando": False,
        "pid": None,
        "estado": "bloqueado_publico"
    }

def logs_recentes(limite=150):
    return {
        "linhas": [
            "BOTPROMOS - MODO DE DEMONSTRAÇÃO",
            "Controlador operacional indisponível nesta versão pública.",
            "O robô permanece protegido e não pode ser iniciado por este painel."
        ],
        "atualizado_em": None
    }

def iniciar():
    raise RuntimeError(
        "Inicialização desabilitada na versão pública do BotPromos."
    )

def desligar():
    raise RuntimeError(
        "Controle operacional indisponível na versão pública do BotPromos."
    )
