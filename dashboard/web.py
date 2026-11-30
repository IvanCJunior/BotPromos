import json
import os
import csv
import io
import zipfile
from xml.sax.saxutils import escape as xml_escape
import sqlite3
import secrets
import time
from http.cookies import SimpleCookie
from threading import RLock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from dashboard import auth_store
if os.getenv("BOTPROMOS_MODO_PRIVADO", "0") == "1":
    from dashboard import bot_controller_PRIVADO as bot_controller
else:
    from dashboard import bot_controller_publico as bot_controller

BASE_DIR = Path(__file__).resolve().parent.parent
BANCO = Path(os.getenv("BOTPROMOS_DB_PATH", str(BASE_DIR / "promocoes.db"))).resolve()
PASTA_SITE = Path(__file__).resolve().parent / "static"


def abrir_banco():
    conexao = sqlite3.connect(BANCO)
    conexao.row_factory = sqlite3.Row
    return conexao


def buscar_resumo():
    conexao = abrir_banco()

    total = conexao.execute(
        "SELECT COUNT(*) FROM promocoes"
    ).fetchone()[0]

    cupons = conexao.execute(
        "SELECT COUNT(*) FROM promocoes "
        "WHERE cupom IS NOT NULL AND TRIM(cupom) <> ''"
    ).fetchone()[0]

    lojas = conexao.execute(
        "SELECT DISTINCT loja FROM promocoes "
        "WHERE loja IS NOT NULL AND TRIM(loja) <> '' "
        "ORDER BY loja"
    ).fetchall()

    conexao.close()

    return {
        "total": total,
        "cupons": cupons,
        "lojas": len(lojas),
        "opcoes_lojas": [item["loja"] for item in lojas],
    }


def buscar_promocoes(busca="", loja="", cupom="todos",
                     data_inicio="", data_fim="",
                     preco_min="", preco_max="", limite=200):
    """Busca promoções com os filtros do painel. limite=None retorna todos."""
    conexao = abrir_banco()
    try:
        consulta = """
            SELECT id, canal, data, mensagem, link, preco, cupom, loja
            FROM promocoes
            WHERE 1 = 1
        """
        parametros = []
        if busca:
            termo = f"%{busca}%"
            consulta += """
                AND (mensagem LIKE ? OR canal LIKE ? OR loja LIKE ? OR cupom LIKE ?)
            """
            parametros.extend([termo, termo, termo, termo])
        if loja:
            consulta += " AND loja = ?"
            parametros.append(loja)
        if cupom == "com":
            consulta += " AND cupom IS NOT NULL AND TRIM(cupom) <> ''"
        elif cupom == "sem":
            consulta += " AND (cupom IS NULL OR TRIM(cupom) = '')"
        data_sql = (
            "substr(data, 7, 4) || '-' || "
            "substr(data, 4, 2) || '-' || substr(data, 1, 2)"
        )
        if data_inicio:
            consulta += f" AND {data_sql} >= ?"
            parametros.append(data_inicio)
        if data_fim:
            consulta += f" AND {data_sql} <= ?"
            parametros.append(data_fim)
        preco_sql = (
            "CAST(REPLACE(REPLACE(REPLACE(REPLACE("
            "preco, 'R$', ''), '.', ''), ',', '.'), ' ', '') AS REAL)"
        )
        if preco_min:
            consulta += f" AND {preco_sql} >= ?"
            parametros.append(float(preco_min))
        if preco_max:
            consulta += f" AND {preco_sql} <= ?"
            parametros.append(float(preco_max))
        consulta += " ORDER BY id DESC"
        if limite is not None:
            consulta += " LIMIT ?"
            parametros.append(int(limite))
        resultados = conexao.execute(consulta, parametros).fetchall()
        return [dict(item) for item in resultados]
    finally:
        conexao.close()


def gerar_xlsx_promocoes(itens):
    """Gera XLSX sem dependências externas."""
    colunas = ["ID", "Data", "Canal", "Promoção", "Link", "Preço", "Cupom", "Loja"]
    linhas = [colunas]
    for item in itens:
        linhas.append([item.get(k, "") for k in
                       ("id", "data", "canal", "mensagem", "link", "preco", "cupom", "loja")])

    def letra(n):
        s = ""
        while n:
            n, r = divmod(n - 1, 26)
            s = chr(65 + r) + s
        return s

    xml_rows = []
    for ri, row in enumerate(linhas, 1):
        cells = []
        for ci, value in enumerate(row, 1):
            ref = f"{letra(ci)}{ri}"
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            else:
                value = xml_escape("" if value is None else str(value))
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{value}</t></is></c>')
        xml_rows.append(f'<row r="{ri}">{"".join(cells)}</row>')

    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             f'<sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets><sheet name="Promocoes" sheetId="1" r:id="rId1"/></sheets></workbook>')
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                 'Target="xl/workbook.xml"/></Relationships>')
    book_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                 'Target="worksheets/sheet1.xml"/></Relationships>')
    types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>'
             '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
             '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
             '</Types>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", book_rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return out.getvalue()


def buscar_promocao_detalhe(promocao_id):
    conexao = abrir_banco()
    try:
        item = conexao.execute(
            "SELECT * FROM promocoes WHERE id = ?",
            (promocao_id,)
        ).fetchone()
        return dict(item) if item else None
    finally:
        conexao.close()


# Sessões locais: identificadores aleatórios mantidos apenas em memória.
_SESSOES = {}
_SESSOES_LOCK = RLock()
_TENTATIVAS_LOGIN = {}
_TENTATIVAS_LOCK = RLock()
_TEMPO_SESSAO = 30 * 60


def _cookie_valor(cabecalho, nome):
    cookie = SimpleCookie()
    try:
        cookie.load(cabecalho or "")
        return cookie[nome].value if nome in cookie else ""
    except Exception:
        return ""


class Servidor(BaseHTTPRequestHandler):
    def _sessao(self):
        token = _cookie_valor(self.headers.get("Cookie"), "botpromos_session")
        agora = time.time()
        with _SESSOES_LOCK:
            sessao = _SESSOES.get(token)
            if not sessao:
                return None, ""
            if sessao["expira"] < agora:
                _SESSOES.pop(token, None)
                return None, ""
            sessao["expira"] = agora + _TEMPO_SESSAO
            return sessao, token

    def _usuario(self):
        sessao, _ = self._sessao()
        return (sessao.get("usuario") if sessao else None), sessao

    def _json_body(self):
        try:
            tamanho = int(self.headers.get("Content-Length", "0"))
            if tamanho > 64 * 1024:
                raise ValueError("Requisição muito grande.")
            bruto = self.rfile.read(tamanho) if tamanho else b"{}"
            dados = json.loads(bruto.decode("utf-8"))
            return dados if isinstance(dados, dict) else {}
        except Exception:
            raise ValueError("Corpo JSON inválido.")

    def _csrf_valido(self, sessao):
        return bool(sessao and secrets.compare_digest(
            str(self.headers.get("X-CSRF-Token", "")), str(sessao.get("csrf", ""))
        ))

    def responder_json(self, dados, status=200, headers=None):
        conteudo = json.dumps(dados, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(conteudo)))
        self.send_header("Cache-Control", "no-store")
        for chave, valor in (headers or {}).items():
            self.send_header(chave, valor)
        self.end_headers()
        self.wfile.write(conteudo)

    def _servir_arquivo(self, arquivo, tipo=None):
        if not arquivo.exists() or not arquivo.is_file():
            self.responder_json({"erro": "Página não encontrada."}, 404)
            return
        conteudo = arquivo.read_bytes()
        tipo = tipo or {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".svg": "image/svg+xml",
            ".ico": "image/x-icon",
        }.get(arquivo.suffix.lower(), "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(conteudo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(conteudo)

    def responder_arquivo(self, conteudo, tipo, nome):
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(conteudo)))
        self.send_header("Content-Disposition", f'attachment; filename="{nome}"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(conteudo)

    def _redirecionar(self, destino):
        self.send_response(303)
        self.send_header("Location", destino)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def do_GET(self):
        pagina = urlparse(self.path)
        usuario, sessao = self._usuario()

        if pagina.path == "/login":
            if usuario:
                self._redirecionar("/")
            else:
                self._servir_arquivo(PASTA_SITE / "login.html")
            return

        # Recursos necess?rios para exibir a tela p?blica de login.
        # Somente estes arquivos ficam liberados sem autentica??o.
        if pagina.path in ("/login.css", "/logo.png"):
            recurso = (PASTA_SITE / pagina.path.lstrip("/")).resolve()
            if not recurso.is_relative_to(PASTA_SITE.resolve()):
                self.responder_json({"erro": "P?gina n?o encontrada."}, 404)
                return
            self._servir_arquivo(recurso)
            return

        if pagina.path == "/api/me":
            if not usuario:
                self.responder_json({"autenticado": False}, 401)
            else:
                self.responder_json({"autenticado": True, "usuario": usuario, "csrf": sessao["csrf"]})
            return

        if not usuario:
            if pagina.path.startswith("/api/"):
                self.responder_json({"erro": "Não autenticado."}, 401)
            else:
                self._redirecionar("/login")
            return

        if pagina.path == "/api/admin/bot/logs":
            if usuario["papel"] != "admin":
                self.responder_json({"erro": "Acesso negado."}, 403)
            else:
                self.responder_json(bot_controller.logs_recentes())
            return

        if pagina.path == "/api/admin/bot/status":
            if usuario["papel"] != "admin":
                self.responder_json({"erro": "Acesso negado."}, 403)
            else:
                self.responder_json(bot_controller.status())
            return

        if pagina.path in ("/admin", "/admin.html"):
            if usuario["papel"] != "admin":
                self.responder_json({"erro": "Acesso permitido somente ao administrador."}, 403)
                return
            self._servir_arquivo(PASTA_SITE / "admin.html")
            return

        if pagina.path == "/api/admin/usuarios":
            if usuario["papel"] != "admin":
                self.responder_json({"erro": "Acesso negado."}, 403)
            else:
                self.responder_json({"items": auth_store.listar_usuarios()})
            return

        if pagina.path == "/api/admin/canais":
            if usuario["papel"] != "admin":
                self.responder_json({"erro": "Acesso negado."}, 403)
            else:
                self.responder_json({"items": auth_store.listar_canais()})
            return

        if pagina.path in ("/api/exportar/csv", "/api/exportar/xlsx"):
            filtros = parse_qs(pagina.query)
            busca = filtros.get("busca", [""])[0].strip()
            loja = filtros.get("loja", [""])[0].strip()
            cupom = filtros.get("cupom", ["todos"])[0].strip()
            data_inicio = filtros.get("data_inicio", [""])[0].strip()
            data_fim = filtros.get("data_fim", [""])[0].strip()
            preco_min = filtros.get("preco_min", [""])[0].strip()
            preco_max = filtros.get("preco_max", [""])[0].strip()
            try:
                if preco_min and float(preco_min) < 0:
                    raise ValueError()
                if preco_max and float(preco_max) < 0:
                    raise ValueError()
                if preco_min and preco_max and float(preco_min) > float(preco_max):
                    raise ValueError()
                itens = buscar_promocoes(
                    busca, loja, cupom, data_inicio, data_fim,
                    preco_min, preco_max, limite=None
                )
            except ValueError:
                self.responder_json({"erro": "Informe uma faixa de preço válida."}, 400)
                return

            if pagina.path.endswith("/csv"):
                buffer = io.StringIO(newline="")
                writer = csv.writer(buffer, delimiter=";")
                writer.writerow(["ID", "Data", "Canal", "Promoção", "Link", "Preço", "Cupom", "Loja"])
                for item in itens:
                    writer.writerow([item.get(k, "") for k in
                                     ("id", "data", "canal", "mensagem", "link", "preco", "cupom", "loja")])
                conteudo = ("\\ufeff" + buffer.getvalue()).encode("utf-8")
                self.responder_arquivo(conteudo, "text/csv; charset=utf-8", "botpromos_relatorio.csv")
            else:
                self.responder_arquivo(
                    gerar_xlsx_promocoes(itens),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "botpromos_relatorio.xlsx"
                )
            return

        if pagina.path == "/api/estatisticas":
            self.responder_json(buscar_estatisticas())
            return
        if pagina.path == "/api/resumo":
            self.responder_json(buscar_resumo())
            return
        if pagina.path.startswith("/api/promocoes/"):
            identificador = pagina.path.removeprefix("/api/promocoes/").strip("/")
            try:
                if not identificador.isdigit():
                    raise ValueError()
                promocao = buscar_promocao_detalhe(int(identificador))
            except ValueError:
                self.responder_json({"erro": "ID de promoção inválido."}, 400)
                return
            if promocao is None:
                self.responder_json({"erro": "Promoção não encontrada."}, 404)
                return
            self.responder_json({"item": promocao})
            return
        if pagina.path == "/api/promocoes":
            filtros = parse_qs(pagina.query)
            busca = filtros.get("busca", [""])[0].strip()
            loja = filtros.get("loja", [""])[0].strip()
            cupom = filtros.get("cupom", ["todos"])[0].strip()
            data_inicio = filtros.get("data_inicio", [""])[0].strip()
            data_fim = filtros.get("data_fim", [""])[0].strip()
            preco_min = filtros.get("preco_min", [""])[0].strip()
            preco_max = filtros.get("preco_max", [""])[0].strip()
            try:
                if preco_min and float(preco_min) < 0: raise ValueError()
                if preco_max and float(preco_max) < 0: raise ValueError()
                if preco_min and preco_max and float(preco_min) > float(preco_max): raise ValueError()
            except ValueError:
                self.responder_json({"erro": "Informe uma faixa de preço válida."}, 400)
                return
            try:
                pagina_num = max(1, int(filtros.get("pagina", ["1"])[0]))
                por_pagina = int(filtros.get("por_pagina", ["25"])[0])
                if por_pagina not in (10, 25, 50, 100):
                    por_pagina = 25
            except (ValueError, TypeError):
                pagina_num, por_pagina = 1, 25

            todos = buscar_promocoes(
                busca, loja, cupom, data_inicio, data_fim,
                preco_min, preco_max, limite=None
            )
            total = len(todos)
            total_paginas = max(1, (total + por_pagina - 1) // por_pagina)
            pagina_num = min(pagina_num, total_paginas)
            inicio = (pagina_num - 1) * por_pagina
            itens_pagina = todos[inicio:inicio + por_pagina]
            self.responder_json({
                "items": itens_pagina,
                "total": total,
                "pagina": pagina_num,
                "por_pagina": por_pagina,
                "total_paginas": total_paginas
            })
            return
        if pagina.path == "/":
            self._servir_arquivo(PASTA_SITE / "index.html")
            return
        candidato = (PASTA_SITE / pagina.path.lstrip("/")).resolve()
        if not candidato.is_relative_to(PASTA_SITE.resolve()):
            self.responder_json({"erro": "Página não encontrada."}, 404)
            return
        self._servir_arquivo(candidato)

    def do_POST(self):
        pagina = urlparse(self.path)
        try:
            dados = self._json_body()
        except ValueError as erro:
            self.responder_json({"erro": str(erro)}, 400)
            return

        if pagina.path == "/api/login":
            ip = self.client_address[0]
            agora = time.time()
            with _TENTATIVAS_LOCK:
                tentativas = [t for t in _TENTATIVAS_LOGIN.get(ip, []) if agora - t < 600]
                _TENTATIVAS_LOGIN[ip] = tentativas
                if len(tentativas) >= 5:
                    self.responder_json({"erro": "Muitas tentativas. Aguarde 10 minutos."}, 429)
                    return
            usuario = auth_store.autenticar(str(dados.get("usuario", "")), str(dados.get("senha", "")))
            if not usuario:
                with _TENTATIVAS_LOCK:
                    _TENTATIVAS_LOGIN.setdefault(ip, []).append(agora)
                self.responder_json({"erro": "Usuário ou senha inválidos, ou conta desativada."}, 401)
                return
            with _TENTATIVAS_LOCK:
                _TENTATIVAS_LOGIN.pop(ip, None)
            token = secrets.token_urlsafe(32)
            csrf = secrets.token_urlsafe(32)
            with _SESSOES_LOCK:
                _SESSOES[token] = {"usuario": usuario, "csrf": csrf, "expira": agora + _TEMPO_SESSAO}
            self.responder_json({"ok": True, "usuario": usuario}, headers={"Set-Cookie": f"botpromos_session={token}; HttpOnly; SameSite=Lax; Path=/; Max-Age={_TEMPO_SESSAO}"})
            return

        sessao, token = self._sessao()
        if not sessao:
            self.responder_json({"erro": "Sessão expirada. Entre novamente."}, 401)
            return
        if not self._csrf_valido(sessao):
            self.responder_json({"erro": "Token de segurança inválido. Atualize a página."}, 403)
            return
        usuario = sessao["usuario"]
        if pagina.path == "/api/logout":
            with _SESSOES_LOCK:
                _SESSOES.pop(token, None)
            self.responder_json({"ok": True}, headers={"Set-Cookie": "botpromos_session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"})
            return
        if usuario["papel"] != "admin":
            self.responder_json({"erro": "Acesso permitido somente ao administrador."}, 403)
            return
        try:
            if pagina.path == "/api/admin/bot/iniciar":
                resultado = bot_controller.iniciar()
                self.responder_json(resultado)
                return

            if pagina.path == "/api/admin/bot/desligar":
                resultado = bot_controller.desligar()
                self.responder_json(resultado)
                return

            if pagina.path == "/api/admin/usuarios":
                auth_store.criar_funcionario(str(dados.get("usuario", "")), str(dados.get("nome", "")), str(dados.get("senha", "")))
                self.responder_json({"ok": True}, 201)
                return
            if pagina.path == "/api/admin/canais":
                auth_store.salvar_canal(int(dados.get("chat_id")), str(dados.get("nome", "")))
                self.responder_json({"ok": True}, 201)
                return
            if pagina.path.startswith("/api/admin/usuarios/") and pagina.path.endswith("/status"):
                uid = int(pagina.path.split("/")[4])
                auth_store.alterar_usuario(uid, bool(dados.get("ativo")))
                self.responder_json({"ok": True})
                return
            if pagina.path.startswith("/api/admin/canais/") and pagina.path.endswith("/status"):
                cid = int(pagina.path.split("/")[4])
                auth_store.alterar_canal(cid, bool(dados.get("ativo")))
                self.responder_json({"ok": True})
                return

        except RuntimeError as erro:
            self.responder_json({"erro": str(erro)}, 409)
            return
        except (ValueError, TypeError) as erro:
            self.responder_json({"erro": str(erro)}, 400)
            return
        except sqlite3.IntegrityError:
            self.responder_json({"erro": "Já existe um usuário com esse login."}, 409)
            return
        self.responder_json({"erro": "Rota não encontrada."}, 404)

    def do_DELETE(self):
        pagina = urlparse(self.path)
        sessao, _ = self._sessao()
        if not sessao:
            self.responder_json({"erro": "Não autenticado."}, 401)
            return
        if not self._csrf_valido(sessao):
            self.responder_json({"erro": "Token de segurança inválido."}, 403)
            return
        if sessao["usuario"]["papel"] != "admin":
            self.responder_json({"erro": "Acesso negado."}, 403)
            return
        try:
            if pagina.path.startswith("/api/admin/canais/"):
                auth_store.remover_canal(int(pagina.path.rsplit("/", 1)[1]))
                self.responder_json({"ok": True})
                return
        except (ValueError, TypeError) as erro:
            self.responder_json({"erro": str(erro)}, 400)
            return
        self.responder_json({"erro": "Rota não encontrada."}, 404)

    def log_message(self, formato, *args):
        return


def iniciar():
    servidor = ThreadingHTTPServer(("127.0.0.1", 8000), Servidor)
    print("Dashboard BotPromos: http://127.0.0.1:8000")
    print("Pressione CTRL+C para encerrar.")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        servidor.server_close()

def buscar_estatisticas():
    conexao = abrir_banco()

    try:
        por_dia = conexao.execute("""
            SELECT
                substr(data, 7, 4) || '-' ||
                substr(data, 4, 2) || '-' ||
                substr(data, 1, 2) AS dia,
                COUNT(*) AS quantidade
            FROM promocoes
            WHERE data IS NOT NULL AND TRIM(data) <> ''
            GROUP BY dia
            ORDER BY dia DESC
            LIMIT 14
        """).fetchall()

        por_loja = conexao.execute("""
            SELECT
                COALESCE(NULLIF(TRIM(loja), ''), 'Desconhecida') AS nome,
                COUNT(*) AS quantidade
            FROM promocoes
            GROUP BY nome
            ORDER BY quantidade DESC, nome
            LIMIT 8
        """).fetchall()

        cupons = conexao.execute("""
            SELECT
                CASE
                    WHEN cupom IS NOT NULL AND TRIM(cupom) <> ''
                    THEN 'Com cupom'
                    ELSE 'Sem cupom'
                END AS categoria,
                COUNT(*) AS quantidade
            FROM promocoes
            GROUP BY categoria
        """).fetchall()

        return {
            "por_dia": [
                {"dia": item["dia"], "quantidade": item["quantidade"]}
                for item in reversed(por_dia)
            ],
            "por_loja": [
                {"loja": item["nome"], "quantidade": item["quantidade"]}
                for item in por_loja
            ],
            "cupons": [
                {"categoria": item["categoria"], "quantidade": item["quantidade"]}
                for item in cupons
            ],
        }
    finally:
        conexao.close()


if __name__ == "__main__":
    iniciar()

