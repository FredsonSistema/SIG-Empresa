"""Junta os anexos de e-mails que entraram divididos antes de 28/11 (uma nota por boleto, com as notas fiscais dele).

Usa as mesmas regras da entrada nova (backend/agrupar_anexos.py) e só mexe em notas ainda na caixa (sem local, sem
lançamento, não descartadas). Primeiro LISTA o que faria; só grava com --aplicar, depois de um backup do banco.
Uso, no contêiner da API:
  python -m backend.reagrupar_notas             # só lista
  python -m backend.reagrupar_notas --aplicar   # faz backup e aplica
"""
from __future__ import annotations

import sqlite3
import sys
from collections import defaultdict
from datetime import datetime

from backend import agrupar_anexos, database
from backend import app as api


def _mensagens_com_varios_itens() -> list[str]:
    por_msg = defaultdict(int)
    for item in database.list_notas_recebidas():
        msg = str(item.get("gmail_message_id") or "")
        if msg and not msg.startswith(api.PREFIXO_ENTRADA_MANUAL):
            por_msg[msg] += 1
    return [m for m, n in por_msg.items() if n > 1]


def _brl(v) -> str:
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") if v else "sem valor"


def planejar() -> list[dict]:
    resultado = []
    for msg in _mensagens_com_varios_itens():
        itens = database.list_notas_recebidas_da_mensagem(msg)
        if any(not agrupar_anexos.agrupavel(i) and len((i.get("dados") or {}).get("anexos") or []) > 1 for i in itens):
            continue
        sha = {i["id"]: api._sha256_do_arquivo(i.get("arquivo_storage")) for i in itens if agrupar_anexos.agrupavel(i)}
        plano = agrupar_anexos.plano(itens, sha)
        ja_igual = all(len((next(i for i in itens if i["id"] == pid).get("dados") or {}).get("anexos") or []) == len(lista) + 1
                       for pid, lista in plano.items())
        if not plano or ja_igual:
            continue
        por_id = {i["id"]: i for i in itens}
        resultado.append({"msg": msg, "remetente": itens[0].get("remetente") or "", "assunto": itens[0].get("assunto") or "",
                          "grupos": [{"principal": por_id[pid], "anexos": [(por_id[a], m) for a, m in lista]} for pid, lista in plano.items()],
                          "separados": [i for i in itens if agrupar_anexos.agrupavel(i) and i["id"] not in plano
                                        and all(i["id"] != a for lista in plano.values() for a, _ in lista)],
                          "tratados": [i for i in itens if not agrupar_anexos.agrupavel(i)]})
    return resultado


def backup() -> str:
    destino = database.DB_PATH.parent / "backups" / f"sigp-{datetime.now():%Y%m%d-%H%M%S}-antes-reagrupar-notas.db"
    destino.parent.mkdir(parents=True, exist_ok=True)
    origem, copia = sqlite3.connect(database.DB_PATH), sqlite3.connect(destino)
    origem.backup(copia)
    ok = copia.execute("PRAGMA integrity_check").fetchone()[0]
    copia.close()
    origem.close()
    if ok != "ok":
        raise SystemExit(f"Backup com problema ({ok}); nada foi alterado.")
    return str(destino)


def main() -> int:
    aplicar = "--aplicar" in sys.argv
    plano = planejar()
    total_anexos = sum(len(g["anexos"]) for p in plano for g in p["grupos"])
    print(f"E-mails que seriam juntados: {len(plano)} · notas que sairiam da caixa (viram anexo de outra): {total_anexos}\n")
    for n, p in enumerate(plano, 1):
        print(f"{n:>2}. {p['remetente'][:60]} · \"{p['assunto'][:60]}\"")
        for g in p["grupos"]:
            pr = g["principal"]
            print(f"     NOTA  {pr['nome_arquivo'][:50]} ({_brl(agrupar_anexos.valor(pr))}, {pr['status']})")
            for a, motivo in g["anexos"]:
                print(f"       + {a['nome_arquivo'][:48]} ({_brl(agrupar_anexos.valor(a))}) · {motivo}")
        for s in p["separados"]:
            print(f"     continua separada: {s['nome_arquivo'][:48]} ({_brl(agrupar_anexos.valor(s))})")
        for t in p["tratados"]:
            print(f"     já tratada, não muda: {t['nome_arquivo'][:44]} ({t['status']})")
    if not aplicar:
        print("\nNada foi alterado. Para aplicar: python -m backend.reagrupar_notas --aplicar")
        return 0
    print(f"\nBackup: {backup()}")
    for p in plano:
        api._reagrupar_mensagem(p["msg"])
    print(f"Aplicado em {len(plano)} e-mail(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
