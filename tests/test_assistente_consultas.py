"""Perguntas reais do perfil de consulta (28/11): relatórios por tipo e regional, impressão de boletos (próximos dias,
vencidas, por provedor, de um local), tipo + cidade ("garagem de Jequié" ≠ "rodoviária de Jequié") e quantos provedores
um local tem. Tudo por regra (sem a IA) e nunca "tudo" quando um filtro citado não é reconhecido."""
import json
import tempfile
import unittest
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter

from backend import app as app_module
from backend import assistente, database

ADMIN = {"X-API-Key": "chave-admin-teste"}
HOJE = date.today()


def _dia(n: int) -> str:
    return (HOJE + timedelta(days=n)).isoformat()


def _pdf(paginas: int = 1, marca: str = "") -> bytes:
    w = PdfWriter()
    w.add_metadata({"/Title": marca or "boleto"})
    for _ in range(paginas):
        w.add_blank_page(width=200, height=200)
    buf = BytesIO()
    w.write(buf)
    return buf.getvalue()


ALERTAS = [
    {"status": "VENCIDO", "entidadeTipo": "agencia", "entidadeId": "a-sap", "local": "Agência SAPEAÇU", "provedor": "LARYNET",
     "valor": 89.9, "vencimento": _dia(-18), "dias": -18, "mensagem": "Agência SAPEAÇU · LARYNET: vencido"},
    {"status": "VENCIDO", "entidadeTipo": "agencia", "entidadeId": "a-ita", "local": "Agência ITACARÉ", "provedor": "ITS TELECOM",
     "valor": 174, "vencimento": _dia(-20), "dias": -20, "mensagem": "Agência ITACARÉ · ITS TELECOM: vencido"},
]


class AssistenteConsultasTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        temp = Path(self.temp_dir.name)
        (temp / "faturas").mkdir()
        (temp / "recebidas").mkdir()
        self.patches = [
            patch.object(database, "DB_PATH", temp / "test.db"),
            patch.object(app_module, "FATURAS_DIR", temp / "faturas"),
            patch.object(app_module, "NOTAS_RECEBIDAS_DIR", temp / "recebidas"),
            patch.object(app_module, "API_KEY", ADMIN["X-API-Key"]),
            patch.object(app_module, "_lista_alertas", lambda hoje, janela, tipos=None: [dict(a) for a in ALERTAS]),
            patch.object(assistente, "entender_por_llm", lambda pergunta: (None, "")),
        ]
        for item in self.patches:
            item.start()
        assistente._PROVEDORES_CONHECIDOS.clear()
        database.init_db()
        self.client = app_module.app.test_client()
        locais = {
            "agencia": [
                {"id": "a-sap", "nome": "Agência SAPEAÇU", "cidade": "Sapeaçu", "marcadores": ["CS"], "provedores": [{"nome": "LARYNET"}]},
                {"id": "a-ita", "nome": "Agência ITACARÉ", "cidade": "Itacaré", "marcadores": ["RT"], "provedores": [{"nome": "ITS TELECOM"}]},
                {"id": "a-ipi", "nome": "Agência IPIAÚ", "cidade": "Ipiaú", "marcadores": ["EB"], "provedores": [{"nome": "BRISANET"}]},
                {"id": "a-ubt", "nome": "Agência UBATÃ", "cidade": "Ubatã", "provedores": [{"nome": "EXPRESS"}]},
            ],
            "rodoviaria": [{"id": "r-jeq", "nome": "Rodoviária JEQUIÉ", "cidade": "Jequié", "provedores": []}],
            "garagem": [{"id": "g-jeq", "nome": "GRG Jequié CIDADE SOL", "cidade": "Jequié", "marcadores": ["CS"],
                         "provedores": [{"nome": "HE-NET"}, {"nome": "SUDOESTE TELECOM"}]}],
        }
        for tipo, itens in locais.items():
            r = self.client.put(f"/api/locais/{tipo}", headers=ADMIN, json={"items": itens})
            self.assertEqual(r.status_code, 200, r.json)
        # Boletos: dois associados ao local (notas disponíveis) e dois ainda na caixa (sem local).
        self.boleto("m-sap", "LARYNET", 89.9, _dia(-18), local=("agencia", "a-sap"))
        self.boleto("m-ipi", "BRISANET SERVICOS DE TELECOMUNICACOES S.A.", 120, _dia(20), local=("agencia", "a-ipi"))
        self.boleto("m-its", "ITS TELECOMUNICACOES LTDA", 500, _dia(7))
        self.boleto("m-bri", "BRISANET SERVICOS DE TELECOMUNICACOES S.A.", 150, _dia(3), paginas=2)
        self.boleto("m-out", "CONFIRME ON LINE SERVICOS", 2246.76, _dia(2))  # não é provedor de internet: fica de fora

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        assistente._PROVEDORES_CONHECIDOS.clear()
        self.temp_dir.cleanup()

    def boleto(self, message_id, emissor, valor, vencimento, local=None, paginas=1):
        r = self.client.post("/api/notas-recebidas", headers=ADMIN, data={
            "gmailMessageId": message_id, "assunto": f"Fatura {emissor}", "remetente": "cobranca@example.com",
            "recebidaEm": f"{HOJE.isoformat()}T10:00:00-03:00",
            "dadosExtracao": json.dumps({"emissorNome": emissor, "valorTotal": valor, "dataVencimento": vencimento, "numero": message_id}),
            "arquivo": (BytesIO(_pdf(paginas, message_id)), f"boleto-{message_id}.pdf"),
        }, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 201, r.json)
        if local:
            a = self.client.patch(f"/api/notas-recebidas/{r.json['item']['id']}/associar", headers=ADMIN,
                                  json={"entidadeTipo": local[0], "entidadeId": local[1], "operador": "teste"})
            self.assertEqual(a.status_code, 200, a.json)

    def perguntar(self, pergunta, headers=ADMIN):
        r = self.client.post("/api/assistente/perguntar", headers=headers, json={"pergunta": pergunta})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json["origem"], "regra", f"{pergunta!r} foi para a IA: {r.json['ferramenta']}")
        return r.json

    def paginas_do_pdf(self, r):
        url = next(a["url"] for a in r["arquivos"] if a["formato"] == "pdf")
        resp = self.client.get(url, headers=ADMIN)
        self.assertEqual(resp.status_code, 200)
        return len(PdfReader(BytesIO(resp.data)).pages)

    def test_imprimir_faturas_dos_proximos_dias(self):
        r = self.perguntar("quero imprimir todas as faturas que vem nos proximos dias")
        self.assertEqual(r["ferramenta"], "imprimir_boletos")
        self.assertEqual(r["total"], 2)  # ITS (+7) e Brisanet (+3); Brisanet de Ipiaú (+20) fica fora; "Confirme" não é provedor
        self.assertEqual(self.paginas_do_pdf(r), 3)
        self.assertIn("ITS", r["resposta"])
        self.assertIn("sem local", r["resposta"])
        self.assertEqual(r["artefato"]["tipo"], "relatorio")

    def test_imprimir_somente_contas_vencidas(self):
        r = self.perguntar("quero impressão somente das contas vencidas")
        self.assertEqual((r["ferramenta"], r["parametros"]["situacao"]), ("imprimir_boletos", "vencida"))
        self.assertEqual(r["total"], 1)
        self.assertEqual(self.paginas_do_pdf(r), 1)
        self.assertIn("SAPEAÇU", r["resposta"])
        # Itacaré está vencida, mas o boleto dessa conta não está no sistema: a resposta diz, não esconde.
        self.assertRegex(r["resposta"], r"sem boleto[^\n]*ITACARÉ")

    def test_imprimir_boletos_de_dois_provedores(self):
        r = self.perguntar("imprimir todos os boletos da brisanet ou da its")
        self.assertEqual(r["ferramenta"], "imprimir_boletos")
        self.assertEqual(r["parametros"]["provedor"], "BRISANET, ITS TELECOM")
        self.assertEqual(r["total"], 3)
        self.assertEqual(self.paginas_do_pdf(r), 4)

    def test_boleto_do_provedor_de_um_local(self):
        r = self.perguntar("quero o boleto do provedor da agencia de sapeaçu")
        self.assertEqual((r["ferramenta"], r["parametros"]["local"]), ("imprimir_boletos", "Agência SAPEAÇU"))
        self.assertEqual(r["total"], 1)
        self.assertIn("LARYNET", r["resposta"])

    def test_provedor_sem_boleto_nao_imprime_tudo(self):
        r = self.perguntar("imprimir os boletos da he-net")
        self.assertEqual((r["ferramenta"], r["total"]), ("imprimir_boletos", 0))
        self.assertIn("HE-NET", r["resposta"])
        self.assertEqual(r["arquivos"], [])

    def test_nome_nao_reconhecido_nao_vira_todos(self):
        r = self.perguntar("imprimir os boletos da zetanet")
        self.assertEqual((r["ferramenta"], r["total"]), ("imprimir_boletos", 0))
        self.assertIn("zetanet", r["resposta"])
        self.assertEqual(r["arquivos"], [])

    def test_relatorio_de_todas_as_agencias(self):
        r = self.perguntar("quero relatorios de todas as agencias")
        self.assertEqual((r["ferramenta"], r["parametros"]["base"], r["parametros"]["tipo"]), ("gerar_relatorio", "locais", "agencia"))
        self.assertEqual(r["total"], 4)

    def test_relatorio_de_tres_regionais(self):
        r = self.perguntar("relatorios de agencias da regional rota ou cidade sol ou expresso")
        self.assertEqual(r["ferramenta"], "gerar_relatorio")
        self.assertEqual(r["parametros"]["marcador"], "RT, CS, EB")
        self.assertFalse(r["parametros"].get("provedor"))  # "Expresso" é a EB, não o provedor EXPRESS
        self.assertEqual(r["total"], 3)
        self.assertEqual({l["nome"] for l in r["artefato"]["linhas"]}, {"Agência SAPEAÇU", "Agência ITACARÉ", "Agência IPIAÚ"})

    def test_conta_da_rodoviaria_de_jequie(self):
        r = self.perguntar("consultar conra da rodoviaria de jequie")
        self.assertEqual((r["ferramenta"], r["parametros"]["local"]), ("buscar_local", "Rodoviária JEQUIÉ"))
        self.assertIn("Nenhum provedor", r["resposta"])

    def test_quantos_provedores_tem_a_garagem_de_jequie(self):
        r = self.perguntar("quantos provedores tem a garagem de jequie")
        self.assertEqual((r["ferramenta"], r["parametros"]["local"], r["parametros"]["assunto"]),
                         ("buscar_local", "GRG Jequié CIDADE SOL", "provedor"))
        self.assertIn("2 provedores: HE-NET e SUDOESTE TELECOM", r["resposta"])

    def test_perfil_prompt_ia_consulta_tudo_so_pelo_assistente(self):
        # Perfil "Prompt IA": só o assistente; as telas do SIG, da caixa e das faturas continuam fechadas para ele.
        g = self.client.post("/api/acesso/grupos", headers=ADMIN, json={
            "nome": "Prompt IA", "permissoes": ["assistente.usar", "tela.basico"]}).json["item"]
        u = self.client.post("/api/acesso/usuarios", headers=ADMIN, json={"nome": "Relatório", "grupoId": g["id"]})
        chave = {"X-API-Key": u.json["chave"]}
        r = self.perguntar("Gere um relatório das contas vencidas", headers=chave)
        self.assertIn("Consultar dados pelo assistente", r["resposta"])  # diz qual permissão falta
        self.assertEqual(r["arquivos"], [])
        self.client.put(f"/api/acesso/usuarios/{u.json['item']['id']}", headers=ADMIN,
                        json={"nome": "Relatório", "grupoId": g["id"], "ajustes": {"assistente.dados": True}})
        r = self.perguntar("Gere um relatório das contas vencidas", headers=chave)
        self.assertEqual(r["total"], 2)
        self.assertEqual(self.client.get(r["arquivos"][0]["url"], headers=chave).status_code, 200)
        r = self.perguntar("quero impressão somente das contas vencidas", headers=chave)
        self.assertEqual(r["total"], 1)
        self.assertEqual(self.client.get(r["arquivos"][0]["url"], headers=chave).status_code, 200)
        self.assertIn("2 provedores", self.perguntar("quantos provedores tem a garagem de jequie", headers=chave)["resposta"])
        # As telas continuam fechadas: só o assistente consulta.
        self.assertEqual(self.client.get("/api/alertas", headers=chave).status_code, 403)
        self.assertEqual(self.client.get("/api/notas-recebidas", headers=chave).status_code, 403)
        self.assertEqual(self.client.get("/api/faturas", headers=chave).status_code, 403)

    def test_mesmo_arquivo_duas_vezes_imprime_uma(self):
        from backend import pdf_imprimir
        pasta = Path(self.temp_dir.name)
        (pasta / "a.pdf").write_bytes(_pdf(1, "x"))
        (pasta / "b.pdf").write_bytes(_pdf(1, "x"))
        (pasta / "c.pdf").write_bytes(_pdf(2, "y"))
        conteudo, incluidos, paginas, ilegiveis = pdf_imprimir.juntar([(pasta / n, n) for n in ("a.pdf", "b.pdf", "c.pdf")])
        self.assertEqual((incluidos, paginas, ilegiveis), (2, 3, []))
        self.assertEqual(len(PdfReader(BytesIO(conteudo)).pages), 3)

    def test_imprimir_exige_permissao_de_faturas(self):
        g = self.client.post("/api/acesso/grupos", headers=ADMIN, json={
            "nome": "Só locais", "permissoes": ["locais.ver", "assistente.usar", "tela.basico"]}).json["item"]
        u = self.client.post("/api/acesso/usuarios", headers=ADMIN, json={"nome": "Consulta", "grupoId": g["id"]})
        self.assertEqual(u.status_code, 201, u.json)
        chave = {"X-API-Key": u.json["chave"]}
        r = self.perguntar("imprimir os boletos da brisanet", headers=chave)
        self.assertEqual(r["arquivos"], [])
        self.assertIn("permissão", r["resposta"])
        # O administrador libera só a funcionalidade a mais para esse usuário (ajuste individual), sem mudar o perfil.
        ajuste = self.client.put(f"/api/acesso/usuarios/{u.json['item']['id']}", headers=ADMIN,
                                 json={"nome": "Consulta", "grupoId": g["id"], "ajustes": {"faturas.ver": True, "notas_recebidas.ver": True}})
        self.assertEqual(ajuste.status_code, 200, ajuste.json)
        r = self.perguntar("imprimir os boletos da brisanet", headers=chave)
        self.assertEqual(r["total"], 2)
        self.assertEqual(self.client.get(r["arquivos"][0]["url"], headers=chave).status_code, 200)


if __name__ == "__main__":
    unittest.main()
