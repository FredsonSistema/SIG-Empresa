"""Juntar PDFs para imprimir de uma vez ("Imprimir todos" da nota e boletos pedidos ao assistente).

PDF protegido: tenta sem senha, com a senha vazia (proteção só contra edição) e com o começo do CNPJ das empresas do
grupo (SIGP_PDF_SENHA_CNPJS, as mesmas regras do OCR). A senha nunca é registrada.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
from pathlib import Path
from typing import Iterable, List, Optional, Tuple


def abrir(caminho: Path):
    """PdfReader pronto para ler, ou ValueError quando nenhuma regra de senha abre o arquivo."""
    from pypdf import PdfReader
    leitor = PdfReader(str(caminho))
    if not leitor.is_encrypted:
        return leitor
    vistas = []
    for item in [""] + os.environ.get("SIGP_PDF_SENHA_CNPJS", "").split(","):
        digitos = re.sub(r"\D", "", item)
        tamanhos = [n for n in (4, 5, 6, 8) if n <= len(digitos)] + ([len(digitos)] if len(digitos) > 8 else [])
        for senha in ([""] if not item else [digitos[:n] for n in tamanhos]):
            if senha in vistas:
                continue
            vistas.append(senha)
            if leitor.decrypt(senha):
                return leitor
    raise ValueError("PDF protegido: nenhuma regra de senha cadastrada abriu o arquivo")


def juntar(arquivos: Iterable[Tuple[Path, str]]) -> Tuple[Optional[bytes], int, int, List[str]]:
    """(bytes do PDF único ou None, arquivos incluídos, páginas, nomes que não abriram). Só PDF; o resto é ignorado."""
    from pypdf import PdfWriter
    saida = PdfWriter()
    incluidos, paginas, ilegiveis = 0, 0, []
    vistos = set()
    for caminho, nome in arquivos:
        if caminho.suffix.lower() != ".pdf" or not caminho.is_file():
            continue
        assinatura = hashlib.sha256(caminho.read_bytes()).hexdigest()
        if assinatura in vistos:  # o mesmo arquivo guardado duas vezes sai uma vez só
            continue
        vistos.add(assinatura)
        try:
            for pagina in abrir(caminho).pages:
                saida.add_page(pagina)
                paginas += 1
            incluidos += 1
        except Exception:  # noqa: BLE001 (PDF ilegível: imprime os outros)
            ilegiveis.append(nome or caminho.name)
    if not incluidos:
        return None, 0, 0, ilegiveis
    buffer = io.BytesIO()
    saida.write(buffer)
    return buffer.getvalue(), incluidos, paginas, ilegiveis
