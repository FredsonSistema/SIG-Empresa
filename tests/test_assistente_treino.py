"""Conversa real de 28/11 que falhou (IA lenta e "não entendi"): vencimentos próximos com erro de digitação, relatório que
continua o assunto anterior, escolher colunas, "o que você aprendeu" e pergunta aprovada (👍) respondida na hora, sem a IA."""
import unittest
from unittest.mock import patch

import test_assistente_consultas as base

from backend import assistente


ADMIN = base.ADMIN


class AssistenteTreinoTests(base.AssistenteConsultasTests):
    def conversar(self, pergunta, conversa=None):
        r = self.client.post("/api/assistente/perguntar", headers=ADMIN, json={"pergunta": pergunta, "conversaId": conversa})
        self.assertEqual(r.status_code, 200, r.json)
        return r.json

    def test_vencimentos_proximos_com_erro_de_digitacao(self):
        for pergunta in ("quais faturas estão proximas do venciment?", "vencimentos proximos?", "vencimentos"):
            r = self.conversar(pergunta)
            self.assertEqual((r["origem"], r["ferramenta"], r["parametros"].get("situacao")), ("regra", "listar_contas", "vence_em_breve"), pergunta)
            # Os boletos recebidos que vencem nos próximos dias entram (ITS +7 e Brisanet +3; o de +20 dias fica fora).
            self.assertEqual(r["total"], 2, pergunta)
            self.assertIn("ITS", r["resposta"])

    def test_relatorio_continua_o_assunto_e_escolhe_colunas(self):
        r = self.conversar("contas vencidas?")
        conversa = r["conversaId"]
        r = self.conversar("relatorio em pdf pra imprimir", conversa)
        self.assertEqual((r["ferramenta"], r["parametros"].get("base"), r["parametros"].get("situacao"), r["total"]),
                         ("gerar_relatorio", "contas", "vencida", 2))
        r = self.conversar("quero apenas o nome e a data de vencimento", conversa)
        self.assertEqual((r["ferramenta"], r["parametros"].get("colunas")), ("gerar_relatorio", "local,vencimento"))
        self.assertEqual([c["id"] for c in r["artefato"]["colunas"]], ["local", "vencimento"])
        csv = self.client.get(next(a["url"] for a in r["arquivos"] if a["formato"] == "csv"), headers=ADMIN).data.decode("utf-8-sig")
        self.assertTrue(csv.startswith("Local;Vencimento"), csv[:60])
        self.assertIn("SAPEAÇU", csv)

    def test_o_que_voce_aprendeu(self):
        self.client.post("/api/assistente/termos", headers=ADMIN, json={"termo": "matriz", "significa": "Agência ITACARÉ"})
        r = self.conversar("oque você aprendeu hoje?")
        self.assertEqual((r["origem"], r["ferramenta"]), ("regra", "o_que_aprendi"))
        self.assertIn("matriz", r["resposta"])

    def test_historico_reprovado_e_nao_entendido(self):
        # Perguntas reais do histórico (👎 ou "não entendi") até 28/11.
        r = self.conversar("quais as agências que já tem provedores de internet?")
        self.assertEqual((r["ferramenta"], r["parametros"].get("tipo"), r["parametros"].get("com_provedor"), r["total"]),
                         ("listar_locais", "agencia", "sim", 4))
        r = self.conversar("quais locais não têm provedor?")
        self.assertEqual((r["ferramenta"], r["parametros"].get("com_provedor"), r["total"]), ("listar_locais", "nao", 1))
        self.assertIn("Rodoviária JEQUIÉ", r["resposta"])
        self.assertEqual(self.conversar("como está a qualidade dos cadastros?")["ferramenta"], "qualidade_cadastro")
        self.assertEqual(self.conversar("aprendeu alguma coisa nova?")["ferramenta"], "o_que_aprendi")
        # "qual valor total?" depois da lista: a soma em R$ das contas vencidas (89,90 + 174,00).
        conversa = self.conversar("contas vencidas?")["conversaId"]
        r = self.conversar("qual valor total?", conversa)
        self.assertEqual((r["ferramenta"], r["parametros"].get("somar")), ("listar_contas", "sim"))
        self.assertIn("R$ 263,90", r["resposta"])
        self.assertIn("R$ 263,90", self.conversar("valor total das contas vencidas")["resposta"])

    def test_cabecalho_de_planilha_nao_e_local(self):
        locais = [{"id": "x", "nome": "AGENCIAS", "tipo": "agencia", "cidade": ""},
                  {"id": "y", "nome": "Agência Ipiaú", "tipo": "agencia", "cidade": "Ipiaú"}]
        self.assertEqual(assistente.achar_locais("quais as agências que já tem provedores?", locais), [])

    def test_pergunta_aprovada_responde_na_hora_sem_a_ia(self):
        pergunta = "me mostra o pessoal das garagens"
        with patch.object(assistente, "entender_por_llm", lambda p: (("listar_locais", {"tipo": "garagem"}), "")):
            r = self.conversar(pergunta)
        self.assertEqual(r["origem"], "ia local")
        self.client.post("/api/assistente/avaliar", headers=ADMIN, json={"id": r["id"], "util": True})
        chamou = []
        with patch.object(assistente, "entender_por_llm", lambda p: (chamou.append(p), (None, ""))[1]):
            r = self.conversar("Me mostra o pessoal das garagens!")
        self.assertEqual((r["origem"], r["ferramenta"], r["parametros"]), ("aprendido", "listar_locais", {"tipo": "garagem"}))
        self.assertEqual(chamou, [])


# Os testes herdados da classe base já rodam no arquivo deles.
for nome in [n for n in dir(base.AssistenteConsultasTests) if n.startswith("test_")]:
    setattr(AssistenteTreinoTests, nome, None)

if __name__ == "__main__":
    unittest.main()
