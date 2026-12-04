"""Pedido de análise manual (botão da tela): vai pela API, com login e permissão, e a API repassa ao n8n (WF-05) pela
fila de eventos. Antes o navegador chamava o webhook do n8n direto, sem autenticação."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import app as app_module
from backend import database, events

ADMIN = {"X-API-Key": "chave-admin-teste"}


class AnaliseSolicitadaTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        temp = Path(self.temp_dir.name)
        self.enviados = []
        self.patches = [
            patch.object(database, "DB_PATH", temp / "test.db"),
            patch.object(app_module, "FATURAS_DIR", temp),
            patch.object(app_module, "NOTAS_RECEBIDAS_DIR", temp),
            patch.object(app_module, "API_KEY", ADMIN["X-API-Key"]),
            patch.object(events, "webhook_url", lambda: "http://n8n:5678/webhook/sigp-eventos"),
            patch.object(events, "_send", lambda evento: (self.enviados.append(evento), (True, ""))[1]),
        ]
        for item in self.patches:
            item.start()
        database.init_db()
        self.client = app_module.app.test_client()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp_dir.cleanup()

    def test_pedido_vai_pela_api_para_o_n8n(self):
        dados = {"status": "DIVERGENCIA", "notaLancada": {"numero": "NF-1"}, "local": {"tipo": "agencia", "nome": "Agência X"}}
        r = self.client.post("/api/analises/solicitar", headers=ADMIN, json={"dados": dados})
        self.assertEqual(r.status_code, 202, r.json)
        self.assertTrue(r.json["eventoId"])
        # A entrega roda em segundo plano: espera terminar (senão ela ainda grava no banco quando a pasta do teste é apagada).
        import time
        for _ in range(100):
            evento = next(e for e in database.list_eventos("", 10) if e["id"] == r.json["eventoId"])
            if evento["status"] != "PENDENTE":
                break
            time.sleep(0.05)
        time.sleep(0.1)
        self.assertEqual((evento["evento"], evento["payload"]["status"], evento["payload"]["origem"]), ("analise_manual", "DIVERGENCIA", "interface"))

    def test_exige_permissao_e_dados(self):
        g = self.client.post("/api/acesso/grupos", headers=ADMIN, json={"nome": "Só ver", "permissoes": ["locais.ver", "sig.ver"]}).json["item"]
        chave = {"X-API-Key": self.client.post("/api/acesso/usuarios", headers=ADMIN, json={"nome": "Leitor", "grupoId": g["id"]}).json["chave"]}
        self.assertEqual(self.client.post("/api/analises/solicitar", headers=chave, json={"dados": {"status": "MATCH"}}).status_code, 403)
        self.assertEqual(self.client.post("/api/analises/solicitar", json={"dados": {"status": "MATCH"}}).status_code, 401)
        self.assertEqual(self.client.post("/api/analises/solicitar", headers=ADMIN, json={"dados": "x"}).status_code, 400)

    def test_sem_n8n_configurado_avisa(self):
        with patch.object(events, "webhook_url", lambda: ""):
            r = self.client.post("/api/analises/solicitar", headers=ADMIN, json={"dados": {"status": "MATCH"}})
        self.assertEqual(r.status_code, 503)
        self.assertIn("análise automática", r.json["error"])


if __name__ == "__main__":
    unittest.main()
