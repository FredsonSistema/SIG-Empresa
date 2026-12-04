"""Cadastros para o SIGp particular (GET /api/integracao/cadastros, permissão "integracao.cadastros").
Só leitura e só o cadastro: identificação, endereço, responsáveis, observações, visitas, marcadores (e o catálogo deles) e os provedores
(nome, contato, e-mail e códigos de cliente). Valores, vencimentos, faturas e notas fiscais nunca saem daqui.
Rede e IPs só vão quando a chave também tem "rede.ver".
Incremental: `desde` devolve só o que mudou depois (local desativado vem com ativo=false, para o particular esconder).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from backend import database, marcadores

CAMPOS_LOCAL = ("id", "tipo", "nome", "cidade", "endereco", "cep", "numero", "obs", "responsaveis",
                "historicoVisitas", "ultimaVisita", "marcadores")
CAMPOS_PROVEDOR = ("id", "nome", "contato", "email", "codigosCliente")
CAMPOS_REDE = ("redes",)
VERSAO = 1


def validar_desde(valor: Any) -> str:
    """Data ISO (a "agora" da resposta anterior). Vazio = tudo. Formato inválido: ValueError."""
    texto = str(valor or "").strip()
    if not texto:
        return ""
    try:
        datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError as erro:
        raise ValueError("Parâmetro 'desde' inválido (use a data ISO devolvida em 'agora').") from erro
    return texto[:40]


def _provedor(p: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(p, dict):
        return None
    return {k: p[k] for k in CAMPOS_PROVEDOR if k in p}


def filtrar(local: Dict[str, Any], com_rede: bool) -> Dict[str, Any]:
    item = {k: local[k] for k in CAMPOS_LOCAL if k in local}
    item["provedores"] = [x for x in (_provedor(p) for p in local.get("provedores") or []) if x]
    if com_rede:
        item.update({k: local[k] for k in CAMPOS_REDE if k in local})
    item["ativo"] = bool(local.get("ativo"))
    item["atualizadoEm"] = local.get("updated_at") or ""
    return item


def listar(desde: str = "", com_rede: bool = False) -> Dict[str, Any]:
    # "agora" é lido antes da consulta: o que mudar durante a leitura vem de novo na próxima (nada se perde).
    agora = datetime.now(timezone.utc).isoformat()
    locais: List[Dict[str, Any]] = database.list_locais(incluir_inativos=True)
    if desde:
        locais = [l for l in locais if str(l.get("updated_at") or "") > desde]
    return {"versao": VERSAO, "agora": agora, "completo": not desde, "comRede": com_rede,
            "items": [filtrar(l, com_rede) for l in locais],
            "totalAtivos": sum(1 for l in database.list_locais()),
            # Catálogo de marcadores e grupos (cor, descrição, apelidos, regra dos grupos automáticos): sempre completo.
            "marcadores": [{k: m[k] for k in ("id", "nome", "tipo", "cor", "descricao", "apelidos", "regra")} for m in marcadores.catalogo()]}
