"""Remetentes que NÃO são faturas de internet (ensinados pelo administrador em Configurações > E-mail das faturas).

Cada item é um nome (de quem envia ou do emissor do documento: "Clicksign", "JRS TECNOLOGIA") ou um e-mail/domínio
("faturamento@assinatura-exemplo.com", "assinatura-exemplo.com"). O nome casa como palavras inteiras, sem acento e sem maiúsculas.
Vale na entrada (o e-mail novo desses remetentes entra descartado, com o motivo "não é cobrança"), na triagem do WF-08
(a classificação avisa) e, quando o administrador pede, nos que já estão na caixa. O descarte é reversível (Restaurar).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional

from backend import database

CHAVE = "config_nao_fatura_v1"
MAX_ITENS = 200
OPERADOR = "regra do administrador: não é fatura de internet"
# Só descarta o que ainda não teve decisão: associada, em análise e já descartada ficam como estão.
STATUS_DESCARTAVEIS = ("AGUARDANDO_ASSOCIACAO", "REVISAO", "IGNORADA_IA", "AGRUPADA")
_EMAIL_OU_DOMINIO = re.compile(r"^(?:[a-z0-9._+-]{1,64}@)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")


def chave(texto: Any) -> str:
    t = unicodedata.normalize("NFKD", str(texto or "").upper())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", t)).strip()


def _e_endereco(item: str) -> bool:
    return bool(_EMAIL_OU_DOMINIO.match(item.lower().lstrip("@")))


def validar(itens: Any) -> List[str]:
    if isinstance(itens, str):
        itens = re.split(r"[\n;]+", itens)
    if not isinstance(itens, list):
        raise ValueError("Envie a lista de remetentes (um por linha).")
    saida: List[str] = []
    vistos = set()
    for bruto in itens:
        item = re.sub(r"\s+", " ", str(bruto or "")).strip()[:120]
        if not item:
            continue
        if _e_endereco(item):
            item = item.lower().lstrip("@")
            k = item
        else:
            k = chave(item)
            if len(k.replace(" ", "")) < 4:
                raise ValueError(f"Nome curto demais para identificar o remetente com segurança: {item}")
        if k not in vistos:
            vistos.add(k)
            saida.append(item)
    if len(saida) > MAX_ITENS:
        raise ValueError(f"Use no máximo {MAX_ITENS} remetentes.")
    return saida


def ler() -> Dict[str, Any]:
    salvo = database.get_app_state([CHAVE]).get(CHAVE)
    dados = salvo if isinstance(salvo, dict) and isinstance(salvo.get("itens"), list) else {"itens": [], "atualizadoPor": "", "atualizadoEm": ""}
    return {**dados, "maximo": MAX_ITENS}


def salvar(itens: Any, quem: str, quando: str) -> Dict[str, Any]:
    database.save_app_state(CHAVE, {"itens": validar(itens), "atualizadoPor": quem, "atualizadoEm": quando})
    return ler()


def _endereco(remetente: str) -> str:
    m = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", str(remetente or ""))
    return m.group(0).lower() if m else ""


def corresponde(remetente: str, emissor: str = "", itens: Optional[List[str]] = None) -> str:
    """O item da lista que casa com este e-mail (nome de quem envia, endereço ou emissor), ou vazio."""
    itens = ler()["itens"] if itens is None else itens
    if not itens:
        return ""
    endereco = _endereco(remetente)
    dominio = endereco.split("@", 1)[1] if "@" in endereco else ""
    nomes = f" {chave(remetente)} | {chave(emissor)} "
    for item in itens:
        if _e_endereco(item):
            alvo = item.lower().lstrip("@")
            if endereco and (endereco == alvo or ("@" not in alvo and (dominio == alvo or dominio.endswith("." + alvo)))):
                return item
        elif f" {chave(item)} " in nomes:
            return item
    return ""


def item_corresponde(item: Dict[str, Any], itens: Optional[List[str]] = None) -> str:
    return corresponde(str(item.get("remetente") or ""), str((item.get("dados") or {}).get("emissorNome") or ""), itens)


def descartar_da_mensagem(item: Dict[str, Any], itens: Optional[List[str]] = None) -> int:
    """Se o remetente está na lista, descarta este e-mail inteiro (a nota e os anexos agrupados). Devolve quantos."""
    regra = item_corresponde(item, itens)
    if not regra:
        return 0
    feitos = 0
    mensagem = str(item.get("gmail_message_id") or "")
    alvos = database.list_notas_recebidas_da_mensagem(mensagem) if mensagem else [item]
    for alvo in alvos:
        if alvo.get("status") in STATUS_DESCARTAVEIS and not alvo.get("entidade_id"):
            database.descartar_nota_recebida(alvo["id"], "nao_cobranca", f"Remetente na lista de não faturas: {regra}", OPERADOR)
            feitos += 1
    return feitos


def aplicar() -> Dict[str, Any]:
    """Descarta os que já estão na caixa e são dos remetentes da lista (o que ainda não teve decisão)."""
    itens = ler()["itens"]
    por: Dict[str, int] = {}
    total = 0
    for item in database.list_notas_recebidas():
        if item.get("status") not in STATUS_DESCARTAVEIS or item.get("entidade_id"):
            continue
        regra = item_corresponde(item, itens)
        if regra:
            database.descartar_nota_recebida(item["id"], "nao_cobranca", f"Remetente na lista de não faturas: {regra}", OPERADOR)
            por[regra] = por.get(regra, 0) + 1
            total += 1
    return {"descartados": total, "porRemetente": por}


def pendentes() -> int:
    """Quantos da caixa seriam descartados por "aplicar" (para o botão da tela)."""
    itens = ler()["itens"]
    return sum(1 for i in database.list_notas_recebidas()
               if i.get("status") in STATUS_DESCARTAVEIS and not i.get("entidade_id") and item_corresponde(i, itens))
