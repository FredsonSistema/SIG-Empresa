"""Cadastros para o SIGp particular (GET /api/integracao/cadastros): só leitura, chave própria, sem dados financeiros,
rede e IPs só com "rede.ver", incremental pelo "agora" da resposta anterior e local desativado chega como ativo=false."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import app as app_module
from backend import database

ADMIN = {"X-API-Key": "chave-admin-teste"}
ROTA = "/api/integracao/cadastros"
LOCAL = {
    "id": "ag-1", "nome": "Agência Centro", "cidade": "Salvador", "endereco": "Rua A", "cep": "40000-000", "numero": "10",
    "obs": "portão azul", "responsaveis": [{"nome": "Ana", "telefone": "71 9999-0000"}], "marcadores": ["Regional Norte"],
    "vencimentoFatura": "10", "notasFiscais": [{"numero": "123", "valor": 99.9}],
    "redes": [{"ip": "10.0.0.1", "gateway": "10.0.0.254"}],
    "provedores": [{"id": "p1", "nome": "Claro", "contato": "0800", "email": "suporte@claro.com.br", "codigosCliente": ["777"],
                    "valor": 199.9, "diaVencimento": 10, "dataVencimento": "2026-12-10", "faturaAtualId": "f1", "pagoAte": "2026-11"}],
}


class IntegracaoCadastrosTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        temp = Path(self.temp_dir.name)
        self.patches = [
            patch.object(database, "DB_PATH", temp / "test.db"),
            patch.object(app_module, "API_KEY", ADMIN["X-API-Key"]),
        ]
        for item in self.patches:
            item.start()
        database.init_db()
        self.client = app_module.app.test_client()
        database.sync_locais("agencia", [LOCAL, {"id": "ag-2", "nome": "Agência Sul", "cidade": "Feira"}])

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp_dir.cleanup()

    def chave(self, permissoes):
        g = self.client.post("/api/acesso/grupos", headers=ADMIN, json={"nome": f"Particular {len(permissoes)}", "permissoes": permissoes}).json["item"]
        return {"X-API-Key": self.client.post("/api/acesso/usuarios", headers=ADMIN, json={"nome": "SIGp particular", "grupoId": g["id"]}).json["chave"]}

    def test_entrega_o_cadastro_sem_dados_financeiros(self):
        r = self.client.get(ROTA, headers=self.chave(["integracao.cadastros"]))
        self.assertEqual(r.status_code, 200, r.json)
        self.assertTrue(r.json["completo"])
        self.assertEqual(r.json["totalAtivos"], 2)
        item = next(i for i in r.json["items"] if i["id"] == "ag-1")
        self.assertEqual((item["nome"], item["cidade"], item["obs"], item["marcadores"]), ("Agência Centro", "Salvador", "portão azul", ["Regional Norte"]))
        self.assertEqual(item["responsaveis"][0]["nome"], "Ana")
        self.assertEqual(item["provedores"], [{"id": "p1", "nome": "Claro", "contato": "0800", "email": "suporte@claro.com.br", "codigosCliente": ["777"]}])
        for proibido in ("vencimentoFatura", "notasFiscais", "dados", "redes", "provedores_json"):
            self.assertNotIn(proibido, item)
        self.assertNotIn("199.9", r.get_data(as_text=True))
        self.assertNotIn("10.0.0.1", r.get_data(as_text=True))

    def test_rede_so_com_permissao_de_rede(self):
        r = self.client.get(ROTA, headers=self.chave(["integracao.cadastros", "rede.ver"]))
        item = next(i for i in r.json["items"] if i["id"] == "ag-1")
        self.assertEqual(item["redes"][0]["ip"], "10.0.0.1")
        self.assertTrue(r.json["comRede"])

    def test_incremental_e_desativado(self):
        chave = self.chave(["integracao.cadastros"])
        agora = self.client.get(ROTA, headers=chave).json["agora"]
        self.assertEqual(self.client.get(ROTA, headers=chave, query_string={"desde": agora}).json["items"], [])
        time.sleep(0.01)
        database.sync_locais("agencia", [{**LOCAL, "obs": "portão verde"}])  # ag-2 não veio: fica inativa
        r = self.client.get(ROTA, headers=chave, query_string={"desde": agora}).json
        self.assertFalse(r["completo"])
        por_id = {i["id"]: i for i in r["items"]}
        self.assertEqual(por_id["ag-1"]["obs"], "portão verde")
        self.assertFalse(por_id["ag-2"]["ativo"])
        self.assertEqual(r["totalAtivos"], 1)

    def test_acesso_recusado_e_parametro_invalido(self):
        self.assertEqual(self.client.get(ROTA).status_code, 401)
        self.assertEqual(self.client.get(ROTA, headers=self.chave(["locais.ver"])).status_code, 403)
        self.assertEqual(self.client.get(ROTA, headers={"X-API-Key": "errada"}).status_code, 401)
        r = self.client.get(ROTA, headers=self.chave(["integracao.cadastros"]), query_string={"desde": "ontem"})
        self.assertEqual(r.status_code, 400)
        for metodo in ("post", "put", "delete"):
            self.assertIn(getattr(self.client, metodo)(ROTA, headers=ADMIN).status_code, (404, 405))

    def test_catalogo_de_marcadores_vai_junto(self):
        self.client.post("/api/marcadores", headers=ADMIN, json={"nome": "Regional Norte", "cor": "#2dd4bf", "descricao": "Agências do norte"})
        self.client.post("/api/marcadores", headers=ADMIN, json={"nome": "Só Claro", "tipo": "grupo",
                                                                "regra": {"condicoes": [{"campo": "provedor", "valores": ["Claro"]}]}})
        r = self.client.get(ROTA, headers=self.chave(["integracao.cadastros"]), query_string={"desde": "2999-01-01T00:00:00+00:00"}).json
        self.assertEqual(r["items"], [])  # incremental sem mudanças: o catálogo vem mesmo assim
        por_nome = {m["nome"]: m for m in r["marcadores"]}
        self.assertEqual((por_nome["Regional Norte"]["cor"], por_nome["Regional Norte"]["descricao"]), ("#2dd4bf", "Agências do norte"))
        self.assertEqual(por_nome["Só Claro"]["tipo"], "grupo")
        self.assertTrue(por_nome["Só Claro"]["regra"]["condicoes"])

    def test_leitura_fica_na_auditoria(self):
        self.client.get(ROTA, headers=self.chave(["integracao.cadastros"]))
        itens = self.client.get("/api/acesso/auditoria", headers=ADMIN).json["items"]
        self.assertTrue(any(i.get("rota") == ROTA or ROTA in str(i) for i in itens))


if __name__ == "__main__":
    unittest.main()
