"""Remetentes que não são faturas de internet (backend/nao_fatura.py): o administrador ensina a lista; o e-mail novo
desses remetentes entra descartado (com os anexos), a triagem avisa, e os que já estão na caixa saem quando ele pede.
Associada e em análise não mudam; o descarte é reversível. Casos de exemplo (assinatura digital, software, uma pessoa que manda ofertas da Claro)."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import app as app_module
from backend import database, nao_fatura

ADMIN = {"X-API-Key": "chave-admin-teste"}
LISTA = ["Assinatura Exemplo", "SOFTWARE EXEMPLO", "Pessoa Exemplo da Silva", "EMPRESA OBVIA SOFTWARE E SERVICOS S.A", "cursos-exemplo.com.br"]


class NaoFaturaTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        temp = Path(self.temp_dir.name)
        (temp / "backups").mkdir()
        self.patches = [
            patch.object(database, "DB_PATH", temp / "test.db"),
            patch.object(app_module, "FATURAS_DIR", temp),
            patch.object(app_module, "NOTAS_RECEBIDAS_DIR", temp),
            patch.object(app_module, "API_KEY", ADMIN["X-API-Key"]),
            patch.object(app_module, "_backup_dir", lambda: temp / "backups"),
        ]
        for item in self.patches:
            item.start()
        database.init_db()
        self.client = app_module.app.test_client()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp_dir.cleanup()

    def receber(self, mensagem, remetente, emissor, anexo="default", assunto="Fatura"):
        r = self.client.post("/api/notas-recebidas", headers=ADMIN, data={
            "gmailMessageId": mensagem, "gmailAttachmentId": anexo, "assunto": assunto, "remetente": remetente,
            "recebidaEm": "2026-11-30T10:00:00-03:00",
            "dadosExtracao": json.dumps({"emissorNome": emissor, "valorTotal": 99.9, "dataVencimento": "2026-12-10", "numero": f"{mensagem}-{anexo}"}),
            "arquivo": (io.BytesIO(b"%PDF-1.4 " + f"{mensagem}{anexo}".encode()), f"{anexo}.pdf"),
        }, content_type="multipart/form-data")
        self.assertIn(r.status_code, (200, 201), r.json)
        return r.json["item"]

    def salvar_lista(self, itens=LISTA):
        r = self.client.put("/api/configuracoes/nao-fatura", headers=ADMIN, json={"itens": itens})
        self.assertEqual(r.status_code, 200, r.json)
        return r.json

    def test_casa_pelo_remetente_ou_pelo_emissor_e_nao_pega_a_claro(self):
        self.assertEqual(nao_fatura.corresponde('"Assinatura Exemplo" <faturamento@assinatura-exemplo.com>', "Assinatura Exemplo", LISTA), "Assinatura Exemplo")
        self.assertEqual(nao_fatura.corresponde("financeiro@software-exemplo.com", "SOFTWARE EXEMPLO", LISTA), "SOFTWARE EXEMPLO")
        self.assertEqual(nao_fatura.corresponde('"Empresa Obvia" <noreply.fin@portal-exemplo.com.br>', "EMPRESA OBVIA SOFTWARE E SERVIÇOS S.A", LISTA),
                         "EMPRESA OBVIA SOFTWARE E SERVICOS S.A")
        self.assertEqual(nao_fatura.corresponde("financeiro@cursos-exemplo.com.br", "FRETES EXEMPLO", LISTA), "cursos-exemplo.com.br")
        # Uma pessoa de atendimento manda ofertas da Claro: casa pelo nome de quem envia; a Claro de verdade não.
        self.assertEqual(nao_fatura.corresponde('"Pessoa Exemplo da Silva" <pessoa@atendimento-exemplo.com>', "CLARO S/A", LISTA),
                         "Pessoa Exemplo da Silva")
        self.assertEqual(nao_fatura.corresponde('"Claro" <fatura@minhaclaro.com.br>', "CLARO S/A", LISTA), "")
        # Palavra inteira: "SOFTWARE EXEMPLO" não pega "SOFTWARE EXEMPLOS AVANCADAS"? pega só a sequência exata de palavras.
        self.assertEqual(nao_fatura.corresponde("x@y.com", "SOFTWAREEXEMPLO LTDA", LISTA), "")

    def test_validacao_da_lista(self):
        self.assertEqual(nao_fatura.validar(["  Assinatura Exemplo ", "assinatura exemplo", "@Assinatura-Exemplo.com", "assinatura-exemplo.com"]), ["Assinatura Exemplo", "assinatura-exemplo.com"])
        with self.assertRaises(ValueError):
            nao_fatura.validar(["Ab"])  # curto demais para identificar alguém
        self.assertEqual(nao_fatura.validar("Assinatura Exemplo\nSOFTWARE EXEMPLO"), ["Assinatura Exemplo", "SOFTWARE EXEMPLO"])

    def test_email_novo_entra_descartado_com_os_anexos(self):
        self.salvar_lista()
        boleto = self.receber("m-click", '"Assinatura Exemplo" <faturamento@assinatura-exemplo.com>', "Assinatura Exemplo", "boleto")
        nota = self.receber("m-click", '"Assinatura Exemplo" <faturamento@assinatura-exemplo.com>', "Assinatura Exemplo", "nota")
        for item in (boleto, nota):
            atual = database.get_nota_recebida(item["id"])
            self.assertEqual(atual["status"], "DESCARTADA")
            self.assertEqual(atual["dados"]["descarte"]["motivo"], "nao_cobranca")
            self.assertEqual(atual["dados"]["descarte"]["operador"], nao_fatura.OPERADOR)
        # A Claro de verdade continua entrando normalmente.
        claro = self.receber("m-claro", '"Claro" <fatura@minhaclaro.com.br>', "CLARO S/A")
        self.assertNotEqual(database.get_nota_recebida(claro["id"])["status"], "DESCARTADA")
        # A triagem do WF-08 também é avisada.
        c = self.client.post("/api/notas-recebidas/classificar", headers=ADMIN, json={"remetente": '"Assinatura Exemplo" <faturamento@assinatura-exemplo.com>', "assunto": "Fatura"})
        self.assertEqual(c.json["classificacao"]["naoFatura"], "Assinatura Exemplo")

    def test_aplicar_na_caixa_respeita_decisoes_e_e_reversivel(self):
        soft = self.receber("m-soft", "financeiro@software-exemplo.com", "SOFTWARE EXEMPLO")
        pessoa = self.receber("m-fer", '"Pessoa Exemplo da Silva" <pessoa@atendimento-exemplo.com>', "CLARO S/A")
        analise = self.receber("m-soft2", "financeiro@software-exemplo.com", "SOFTWARE EXEMPLO")
        self.client.patch(f"/api/notas-recebidas/{analise['id']}/analise", headers=ADMIN, json={"operador": "teste", "motivo": "conferir"})
        claro = self.receber("m-claro", '"Claro" <fatura@minhaclaro.com.br>', "CLARO S/A")
        dados = self.salvar_lista()
        self.assertEqual(dados["pendentesNaCaixa"], 2)
        r = self.client.post("/api/configuracoes/nao-fatura/aplicar", headers=ADMIN)
        self.assertEqual((r.status_code, r.json["descartados"]), (200, 2), r.json)
        self.assertEqual(r.json["porRemetente"], {"SOFTWARE EXEMPLO": 1, "Pessoa Exemplo da Silva": 1})
        self.assertTrue(r.json["backup"])
        status = {i: database.get_nota_recebida(i)["status"] for i in (soft["id"], pessoa["id"], analise["id"], claro["id"])}
        self.assertEqual(status[soft["id"]], "DESCARTADA")
        self.assertEqual(status[pessoa["id"]], "DESCARTADA")
        self.assertEqual(status[analise["id"]], "EM_ANALISE")  # decisão em andamento: não muda
        self.assertNotEqual(status[claro["id"]], "DESCARTADA")
        # Reversível: restaurar devolve à caixa.
        self.assertEqual(self.client.patch(f"/api/notas-recebidas/{soft['id']}/restaurar", headers=ADMIN, json={"operador": "teste"}).status_code, 200)
        self.assertNotEqual(database.get_nota_recebida(soft["id"])["status"], "DESCARTADA")
        # Conta como "confirmado que não é cobrança" no histórico do remetente (a triagem aprende).
        self.assertEqual(database.historico_remetente("pessoa@atendimento-exemplo.com")["confirmadosNaoCobranca"], 1)

    def test_so_quem_configura_os_emails_altera_a_lista(self):
        g = self.client.post("/api/acesso/grupos", headers=ADMIN, json={"nome": "Operação", "permissoes": ["notas_recebidas.ver"]}).json["item"]
        chave = {"X-API-Key": self.client.post("/api/acesso/usuarios", headers=ADMIN, json={"nome": "Op", "grupoId": g["id"]}).json["chave"]}
        self.assertEqual(self.client.put("/api/configuracoes/nao-fatura", headers=chave, json={"itens": LISTA}).status_code, 403)
        self.assertEqual(self.client.post("/api/configuracoes/nao-fatura/aplicar", headers=chave).status_code, 403)


if __name__ == "__main__":
    unittest.main()
