"""O código do SIGp empresa tem só as funções da empresa. As do SIGp particular (ordens de serviço, agendas, sistemas de TI,
quadro de demandas) não existem aqui: nem no catálogo de permissões, nem nas abas, nem nos dados da tela."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import acesso, database
from backend import app as app_module

ADMIN = {"X-API-Key": "chave-admin-teste"}
# Abas da empresa (o administrador vê todas; as outras dependem da permissão).
ABAS_EMPRESA = {"notas-recebidas", "faturas", "agencias", "rv", "gr", "ia", "assistente", "config", "sig", "sie", "geral"}
DO_PARTICULAR = {"os.usar", "agenda_servicos.usar", "agenda_pessoal.usar", "sistemas.usar"}
ABAS_DO_PARTICULAR = {"os", "agenda-servicos", "agenda-pessoal", "sys", "notas"}
DADOS_DO_PARTICULAR = ("sigp_notes_v1", "sigp_os_v1", "sigp_os_contador_v1", "sigp_os_empresa_v1", "sigp_eventos_v1",
                       "sigp_eventos_pessoal_v1", "ti_sistemas_v1", "ti_rederef_v1")


class SoAEmpresaTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        temp = Path(self.temp_dir.name)
        self.patches = [
            patch.object(database, "DB_PATH", temp / "test.db"),
            patch.object(app_module, "FATURAS_DIR", temp),
            patch.object(app_module, "NOTAS_RECEBIDAS_DIR", temp),
            patch.object(app_module, "API_KEY", ADMIN["X-API-Key"]),
        ]
        for item in self.patches:
            item.start()
        database.init_db()
        self.client = app_module.app.test_client()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp_dir.cleanup()

    def test_administrador_ve_as_abas_da_empresa_e_nenhuma_do_particular(self):
        eu = self.client.get("/api/acesso/eu", headers=ADMIN).json
        self.assertEqual(set(eu["abas"]), ABAS_EMPRESA)
        self.assertFalse(set(eu["abas"]) & ABAS_DO_PARTICULAR)
        self.assertTrue({"sig.decidir", "sie.ver", "assistente.ensinar"} <= set(eu["permissoes"]))
        self.assertFalse(DO_PARTICULAR & set(eu["permissoes"]))

    def test_catalogo_de_permissoes_sem_o_particular(self):
        areas = self.client.get("/api/acesso/catalogo", headers=ADMIN).json["areas"]
        ids = {f["id"] for a in areas for f in a["funcionalidades"]}
        self.assertFalse(ids & DO_PARTICULAR)
        self.assertTrue({"notas_recebidas.associar", "sig.decidir", "tela.basico", "bases.ver"} <= ids)
        self.assertNotIn("Operação do dia a dia", {a["area"] for a in areas})

    def test_dados_da_tela_so_os_da_empresa(self):
        for chave in DADOS_DO_PARTICULAR:
            self.assertEqual(self.client.put(f"/api/app-state/{chave}", headers=ADMIN, json={"value": []}).status_code, 400, chave)
            self.assertEqual(self.client.get(f"/api/app-state?keys={chave}", headers=ADMIN).status_code, 400, chave)
        self.assertEqual(self.client.put("/api/app-state/sigp_activity_log_v1", headers=ADMIN, json={"value": []}).status_code, 200)

    def test_fluxo_da_empresa_continua(self):
        for rota in ("/api/sig/resumo", "/api/sie/resumo", "/api/notas/lancadas", "/api/notas/pagas", "/api/faturas", "/api/notas-recebidas",
                     "/api/assistente/treinamento", "/api/configuracoes/email-faturas", "/api/alertas?dias=7&tipo=vencimento", "/api/analises",
                     "/api/integracao/cadastros"):
            self.assertEqual(self.client.get(rota, headers=ADMIN).status_code, 200, rota)
        self.assertEqual(self.client.get("/api/locais").status_code, 401)  # sem chave continua recusado

    def test_perfis_padrao_sem_o_particular(self):
        for g in acesso.listar_grupos():
            self.assertFalse(DO_PARTICULAR & set(g["permissoes"]), g["id"])

    def test_permissao_antiga_guardada_no_banco_e_ignorada(self):
        # Um grupo criado antes da limpeza pode ter "os.usar" gravado: não aparece nem quebra nada.
        conn = database.get_connection()
        try:
            conn.execute("UPDATE acesso_grupos SET permissoes_json = ? WHERE id = 'grp-operador'", ('["os.usar", "locais.ver"]',))
            conn.commit()
        finally:
            conn.close()
        operador = next(g for g in acesso.listar_grupos() if g["id"] == "grp-operador")
        self.assertEqual(operador["permissoes"], ["locais.ver"])


if __name__ == "__main__":
    unittest.main()
