"""Um e-mail, uma nota por boleto: os anexos do mesmo e-mail (boleto, NFS-e, NF-COM, DANFE, XML) ficam juntos.

O WF-08 manda um anexo por vez para a API. A cada anexo que chega, o plano é refeito para a mensagem inteira:
1. Arquivo repetido (mesmo conteúdo, SHA-256) entra uma vez só; documentos com a MESMA linha digitável são a mesma
   fatura (a NFCom "nota fiscal fatura" traz o código de barras do boleto).
2. Cada boleto (cobrança que se paga) é uma nota. Sem boleto, o primeiro documento com valor faz esse papel.
3. Outro anexo entra num boleto quando tem o mesmo valor; quando vários anexos SOMAM o valor do boleto (ex.: boleto de
   R$ 150 = NF-COM de R$ 135 + NFS-e de R$ 15); ou quando não tem valor e o e-mail tem um único boleto.
4. O que não casa fica separado, como antes (vai para a caixa e a pessoa decide).
Só entram no plano itens ainda na caixa (sem local, sem lançamento, não descartados): o que já foi tratado não muda.
"""
from __future__ import annotations

import itertools
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

ESTADOS_AGRUPAVEIS = ("AGUARDANDO_ASSOCIACAO", "REVISAO", "IGNORADA_IA", "AGRUPADA")
_NOTA_NO_NOME = re.compile(r"(^|[^a-z])(nf|nfs|nfse|nfs-e|nfcom|nf-com|danfe|nota)([^a-z]|$)", re.I)
_BOLETO_NO_NOME = re.compile(r"(^|[^a-z])(boleto|bol|fatura|fat|cobranca)([^a-z]|$)", re.I)


def _digitos(v: Any) -> str:
    return re.sub(r"\D", "", str(v or ""))


def valor(item: Dict[str, Any]) -> Optional[float]:
    try:
        v = float((item.get("dados") or {}).get("valorTotal") or 0)
    except (TypeError, ValueError):
        return None
    return round(v, 2) if v > 0 else None


def papel(item: Dict[str, Any]) -> str:
    """boleto (cobrança que se paga), nota (documento fiscal) ou outro."""
    dados = item.get("dados") or {}
    nome = str(item.get("nome_arquivo") or "")
    if dados.get("semPdf") or nome.lower().endswith(".xml"):
        return "nota"
    # O nome diz nota fiscal (NF, NFCom, DANFE): é nota, mesmo com código de barras impresso (caso Infornet, 23/11).
    if _NOTA_NO_NOME.search(nome) and not _BOLETO_NO_NOME.search(nome):
        return "nota"
    if len(_digitos(dados.get("linhaDigitavel"))) >= 44:
        return "boleto"
    tipo = str(dados.get("tipoDocumento") or "")
    if _BOLETO_NO_NOME.search(nome) or tipo == "boleto_fatura":
        return "boleto"
    if tipo == "nota_fiscal":
        return "nota"
    return "outro"


def agrupavel(item: Dict[str, Any]) -> bool:
    return (item.get("status") in ESTADOS_AGRUPAVEIS and not item.get("entidade_id")
            and not item.get("nota_lancada_id") and not item.get("nota_disponivel_id"))


def plano(itens: Iterable[Dict[str, Any]], sha: Dict[str, str]) -> Dict[str, List[Tuple[str, str]]]:
    """{id da nota principal: [(id do anexo, motivo), ...]} para os itens agrupáveis de UMA mensagem.
    sha: id do item → SHA-256 do arquivo (arquivos iguais entram uma vez)."""
    itens = sorted((i for i in itens if agrupavel(i)), key=lambda i: (str(i.get("created_at") or ""), str(i["id"])))
    if len(itens) < 2:
        return {}
    grupos: Dict[str, List[Tuple[str, str]]] = {}
    livres: List[Dict[str, Any]] = []
    vistos: Dict[str, str] = {}
    for it in itens:  # 1. repetidos
        h = sha.get(it["id"])
        if h and h in vistos:
            grupos.setdefault(vistos[h], []).append((it["id"], "arquivo repetido"))
        else:
            if h:
                vistos[h] = it["id"]
            livres.append(it)
    # 1b. mesma linha digitável = mesma fatura; fica como nota quem tem papel de boleto (o boleto, não a NFCom)
    por_linha: Dict[str, List[Dict[str, Any]]] = {}
    for it in livres:
        linha = _digitos((it.get("dados") or {}).get("linhaDigitavel"))
        if len(linha) >= 44:
            por_linha.setdefault(linha, []).append(it)
    for mesmos in por_linha.values():
        if len(mesmos) < 2:
            continue
        principal = next((i for i in mesmos if papel(i) == "boleto"), mesmos[0])
        for it in mesmos:
            if it is not principal:
                grupos.setdefault(principal["id"], []).append((it["id"], "mesma linha digitável"))
                livres.remove(it)
    ancoras = [i for i in livres if papel(i) == "boleto" and valor(i)]
    if not ancoras:
        com_valor = [i for i in livres if valor(i)]
        ancoras = com_valor[:1]
    if not ancoras:
        return {k: v for k, v in grupos.items() if v}
    resto = [i for i in livres if i not in ancoras]
    usados: set = set()
    for a in ancoras:  # 3a. mesmo valor
        for i in resto:
            if i["id"] not in usados and valor(i) is not None and abs(valor(i) - valor(a)) <= 0.01:
                grupos.setdefault(a["id"], []).append((i["id"], "mesmo valor"))
                usados.add(i["id"])
    for a in ancoras:  # 3b. soma das notas = valor do boleto (2 a 4 notas)
        if any(m == "mesmo valor" for _, m in grupos.get(a["id"], [])):
            continue
        candidatos = [i for i in resto if i["id"] not in usados and valor(i) is not None and valor(i) < valor(a) and papel(i) != "boleto"]
        achou = None
        for n in range(2, min(4, len(candidatos)) + 1):
            for combo in itertools.combinations(candidatos, n):
                if abs(sum(valor(i) for i in combo) - valor(a)) <= 0.01:
                    achou = combo
                    break
            if achou:
                break
        for i in achou or ():
            grupos.setdefault(a["id"], []).append((i["id"], "soma igual ao boleto"))
            usados.add(i["id"])
    if len(ancoras) == 1:  # 3c. sem valor, e o e-mail tem um único boleto
        for i in resto:
            if i["id"] not in usados and valor(i) is None:
                grupos.setdefault(ancoras[0]["id"], []).append((i["id"], "sem valor, único boleto do e-mail"))
                usados.add(i["id"])
    return {k: v for k, v in grupos.items() if v}
