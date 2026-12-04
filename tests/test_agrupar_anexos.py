"""Um e-mail, uma nota por boleto: anexos do mesmo e-mail juntos (casos reais de 41 e-mails divididos, com valores fictícios)."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reportlab.pdfgen import canvas

from backend import agrupar_anexos
from backend import app as app_module
from backend import database


def item(i, nome, valor=None, linha="", tipo="", status="AGUARDANDO_ASSOCIACAO", entidade=""):
    return {"id": i, "nome_arquivo": nome, "status": status, "entidade_id": entidade, "nota_lancada_id": "", "nota_disponivel_id": "",
            "created_at": i, "dados": {"valorTotal": valor, "linhaDigitavel": linha, "tipoDocumento": tipo}}


LINHA = "0019000009030541150050032121017161651000005000"


class PlanoTests(unittest.TestCase):
    def test_boleto_e_nota_do_mesmo_valor_viram_uma_nota(self):
        p = agrupar_anexos.plano([item("1", "boleto.pdf", 6178.02, LINHA), item("2", "danfe.pdf", 6178.02)], {})
        self.assertEqual(p, {"1": [("2", "mesmo valor")]})

    def test_boleto_que_paga_duas_notas_pela_soma(self):  # padrão Brisanet: R$ 150 = 135 + 15
        itens = [item("1", "NF-Nov-a.pdf", 135, tipo="fatura_e_nota"), item("2", "Boleto-Nov.pdf", 150, tipo="boleto_fatura"),
                 item("3", "NF-Nov-b.pdf", 15, tipo="fatura_e_nota")]
        p = agrupar_anexos.plano(itens, {})
        self.assertEqual(sorted(a for a, _ in p["2"]), ["1", "3"])
        self.assertTrue(all(m == "soma igual ao boleto" for _, m in p["2"]))

    def test_o_que_nao_casa_fica_separado(self):  # padrão Vox: boleto 599,99 + NF 599,99; NFs de 59,99 e 300 sem boleto
        itens = [item("1", "Boleto_a.pdf", 599.99, tipo="boleto_fatura"), item("2", "NF_b.pdf", 59.99), item("3", "NF_c.pdf", 300),
                 item("4", "NF_d.pdf", 599.99)]
        self.assertEqual(agrupar_anexos.plano(itens, {}), {"1": [("4", "mesmo valor")]})

    def test_arquivo_repetido_entra_uma_vez(self):
        p = agrupar_anexos.plano([item("1", "Fatura.pdf", 119.99, LINHA), item("2", "Fatura.pdf", 119.99, LINHA)], {"1": "x", "2": "x"})
        self.assertEqual(p, {"1": [("2", "arquivo repetido")]})

    def test_nota_sem_valor_entra_no_unico_boleto(self):
        p = agrupar_anexos.plano([item("1", "cliente_19414.pdf", 2445.84, LINHA), item("2", "nfse_dominio.pdf")], {})
        self.assertEqual(p, {"1": [("2", "sem valor, único boleto do e-mail")]})

    def test_nota_ja_tratada_nao_entra(self):
        itens = [item("1", "boleto.pdf", 100, LINHA, status="ASSOCIADA", entidade="a1"), item("2", "nf.pdf", 100)]
        self.assertEqual(agrupar_anexos.plano(itens, {}), {})

    def test_nfcom_com_codigo_de_barras_e_boleto_da_mesma_linha_viram_uma_nota(self):
        # Caso real (Infornet, 23/11): a NFCom traz o código de barras do boleto; os dois tinham linha digitável e valor iguais.
        itens = [item("1", "BOLETO_-20.12_-_EXPRESSO_BRASILEIRO.pdf", 141.26, LINHA, "fatura_e_nota"),
                 item("2", "NF_-_20.12_-_EXPRESSO_BRASILEIRO.pdf", 141.26, LINHA, "fatura_e_nota")]
        self.assertEqual(agrupar_anexos.plano(itens, {}), {"1": [("2", "mesma linha digitável")]})
        self.assertEqual(agrupar_anexos.papel(itens[1]), "nota")

    def test_dois_boletos_de_mesmo_valor_e_linhas_diferentes_ficam_separados(self):
        outra = LINHA[:-1] + "9"
        itens = [item("1", "Boleto_a.pdf", 100, LINHA), item("2", "Boleto_b.pdf", 100, outra)]
        self.assertEqual(agrupar_anexos.plano(itens, {}), {})

    def test_papel_do_anexo(self):
        self.assertEqual(agrupar_anexos.papel(item("1", "qualquer.pdf", 10, LINHA)), "boleto")
        self.assertEqual(agrupar_anexos.papel(item("1", "nfse_dominio.pdf")), "nota")
        self.assertEqual(agrupar_anexos.papel(item("1", "11_-_Nf-e_EmpresaExemplo.pdf", 10, tipo="nota_fiscal")), "nota")
        self.assertEqual(agrupar_anexos.papel(item("1", "Boleto_7794.pdf", 10)), "boleto")


def pdf_protegido(paginas=1, texto="x", senha=""):
    """Como boleto e nota de verdade: criptografado (AES-256), com senha de abertura vazia ou com o começo do CNPJ."""
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter()
    for p in PdfReader(io.BytesIO(pdf(paginas, texto))).pages:
        w.add_page(p)
    w.encrypt(user_password=senha, owner_password="dono-do-boleto", algorithm="AES-256-R5")
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def pdf(paginas=1, texto="x"):
    b = io.BytesIO()
    c = canvas.Canvas(b)
    for n in range(paginas):
        c.drawString(72, 720, f"{texto} {n + 1}")
        c.showPage()
    c.save()
    return b.getvalue()


class AgruparRotasTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        temp = Path(self.temp_dir.name)
        self.patches = [patch.object(database, "DB_PATH", temp / "test.db"), patch.object(app_module, "FATURAS_DIR", temp),
                        patch.object(app_module, "NOTAS_RECEBIDAS_DIR", temp), patch.object(app_module, "API_KEY", "")]
        for p in self.patches:
            p.start()
        database.init_db()
        self.client = app_module.app.test_client()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.temp_dir.cleanup()

    def enviar(self, msg, nome, dados, conteudo=None, anexo=None):
        r = self.client.post("/api/notas-recebidas", data={
            "gmailMessageId": msg, "gmailAttachmentId": anexo or f"att:{nome}", "remetente": "Brisanet <naoresponda@brisanet.example>",
            "assunto": "Sua fatura", "recebidaEm": "2026-11-20T10:00:00Z", "dadosExtracao": json.dumps(dados),
            "arquivo": (io.BytesIO(conteudo or pdf(texto=nome)), nome)}, content_type="multipart/form-data")
        self.assertIn(r.status_code, (200, 201), r.json)
        return r.json["item"]

    def caixa(self):
        return self.client.get("/api/notas-recebidas").json["items"]

    def test_email_com_tres_anexos_vira_uma_nota_com_os_tres(self):
        # A NF chega antes do boleto (ordem dos anexos no e-mail): quando o boleto chega, as notas entram nele.
        self.enviar("m1", "NF-Nov-a.pdf", {"valorTotal": 135, "tipoDocumento": "fatura_e_nota"}, pdf(2, "nfcom"))
        self.enviar("m1", "Boleto-Nov.pdf", {"valorTotal": 150, "tipoDocumento": "boleto_fatura", "dataVencimento": "2026-11-30",
                                             "linhaDigitavel": LINHA}, pdf(1, "boleto"))
        self.enviar("m1", "NF-Nov-b.pdf", {"valorTotal": 15, "tipoDocumento": "fatura_e_nota"}, pdf(1, "nfse"))
        caixa = self.caixa()
        self.assertEqual(len(caixa), 1, [c["nome_arquivo"] for c in caixa])
        nota = caixa[0]
        self.assertEqual(nota["nome_arquivo"], "Boleto-Nov.pdf")
        self.assertEqual([a["nome"] for a in nota["anexos"]], ["Boleto-Nov.pdf", "NF-Nov-a.pdf", "NF-Nov-b.pdf"])
        impresso = self.client.get(nota["imprimirUrl"])
        self.assertEqual(impresso.status_code, 200)
        from pypdf import PdfReader
        self.assertEqual(len(PdfReader(io.BytesIO(impresso.data)).pages), 4)  # 1 do boleto + 2 + 1 das notas
        for a in nota["anexos"]:
            self.assertEqual(self.client.get(a["url"]).status_code, 200)
        # Os anexos agrupados continuam guardados e podem ser vistos pelo filtro próprio.
        self.assertEqual(len(self.client.get("/api/notas-recebidas?status=AGRUPADA").json["items"]), 2)

    def test_imprimir_todos_abre_pdf_protegido_com_senha_vazia(self):
        # Caso real (Brisanet, 28/11): os três PDFs vinham criptografados e o "Imprimir todos" devolvia 404.
        # Senha de abertura = começo do CNPJ da empresa do grupo (CNPJ fictício), como os PDFs da Brisanet.
        self.enviar("m5", "Boleto-Nov.pdf", {"valorTotal": 150, "linhaDigitavel": LINHA}, pdf_protegido(1, "boleto", "12345"))
        self.enviar("m5", "NF-Nov-a.pdf", {"valorTotal": 135}, pdf_protegido(2, "nfcom", "12345"))
        self.enviar("m5", "NF-Nov-b.pdf", {"valorTotal": 15}, pdf_protegido(1, "nfse"))
        nota = self.caixa()[0]
        with patch.dict("os.environ", {"SIGP_PDF_SENHA_CNPJS": "12.345.678/0001-00"}):
            impresso = self.client.get(nota["imprimirUrl"])
        self.assertEqual(impresso.status_code, 200, impresso.data[:200])
        from pypdf import PdfReader
        self.assertEqual(len(PdfReader(io.BytesIO(impresso.data)).pages), 4)
        # Sem a regra de senha, imprime o que abre (o PDF de senha vazia) e não trava.
        with patch.dict("os.environ", {"SIGP_PDF_SENHA_CNPJS": ""}):
            parcial = self.client.get(nota["imprimirUrl"])
        self.assertEqual(len(PdfReader(io.BytesIO(parcial.data)).pages), 1)

    def test_reenvio_do_mesmo_anexo_nao_duplica(self):
        self.enviar("m2", "boleto.pdf", {"valorTotal": 99, "linhaDigitavel": LINHA}, pdf(1, "b"))
        self.enviar("m2", "danfe.pdf", {"valorTotal": 99}, pdf(1, "d"))
        self.enviar("m2", "danfe.pdf", {"valorTotal": 99}, pdf(1, "d"))
        caixa = self.caixa()
        self.assertEqual(len(caixa), 1)
        self.assertEqual(len(caixa[0]["anexos"]), 2)

    def test_nota_que_nao_casa_continua_separada(self):
        self.enviar("m3", "Boleto_a.pdf", {"valorTotal": 599.99, "tipoDocumento": "boleto_fatura"})
        self.enviar("m3", "NF_b.pdf", {"valorTotal": 59.99})
        self.assertEqual(len(self.caixa()), 2)
        self.assertFalse(any(c.get("anexos") for c in self.caixa()))

    def test_associar_a_nota_leva_os_anexos_para_a_fatura_do_local(self):
        local = self.client.post("/api/locais/agencia/item", json={"nome": "Agência Teste Anexos", "cidade": "Itabuna"}).json["item"]
        self.enviar("m6", "Boleto-Nov.pdf", {"emissorNome": "FIBRA TESTE LTDA", "valorTotal": 150, "dataVencimento": "2026-12-10",
                                             "numero": "777", "linhaDigitavel": LINHA}, pdf(1, "boleto"))
        self.enviar("m6", "NF-Nov-a.pdf", {"emissorNome": "FIBRA TESTE LTDA", "valorTotal": 135}, pdf(2, "nfcom"))
        self.enviar("m6", "NF-Nov-b.pdf", {"emissorNome": "FIBRA TESTE LTDA", "valorTotal": 15}, pdf(1, "nfse"))
        nota = self.caixa()[0]
        r = self.client.patch(f"/api/notas-recebidas/{nota['id']}/associar",
                              json={"entidadeTipo": "agencia", "entidadeId": local["id"], "dados": nota["dados"]})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json["anexosAssociados"], 2)
        docs = r.json["notaDisponivel"].get("documentos") or self.client.get(
            f"/api/notas-disponiveis?entidadeTipo=agencia&entidadeId={local['id']}").json["items"][0]["documentos"]
        self.assertEqual(sorted(d["nome"] for d in docs), ["Boleto-Nov.pdf", "NF-Nov-a.pdf", "NF-Nov-b.pdf"])
        for d in docs:
            self.assertEqual(self.client.get(d["url"]).status_code, 200)
        # Os anexos continuam fora da caixa e agora levam o local.
        agrupadas = self.client.get("/api/notas-recebidas?status=AGRUPADA").json["items"]
        self.assertTrue(agrupadas and all(a["entidade_id"] == local["id"] for a in agrupadas))

    def test_grupo_de_nota_ja_associada_nao_muda(self):
        self.enviar("m4", "boleto.pdf", {"valorTotal": 80, "linhaDigitavel": LINHA})
        self.enviar("m4", "nf.pdf", {"valorTotal": 80})
        principal = self.caixa()[0]
        database.vincular_aviso_nota_recebida(principal["id"], principal["dados"], status="ASSOCIADA", entidade_tipo="agencia",
                                              entidade_id="a1")
        self.enviar("m4", "outro.pdf", {"valorTotal": 80})
        guardado = database.get_nota_recebida(principal["id"])
        self.assertEqual(len(guardado["dados"]["anexos"]), 2)


if __name__ == "__main__":
    unittest.main()
