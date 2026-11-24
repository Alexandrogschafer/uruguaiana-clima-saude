"""Atos estaduais de situação anormal que citam o município no Diário Oficial do
RS antes de 2014 — rodada A42 (extensão de decretos_homologacao_doe_rs.py).

O arquivo digital do DOE-RS começa em 01/06/1935 (busca por "Estado" antes
dessa data devolve 0; a página mais antiga é de 01/06/1935). As páginas antigas
são imagens, mas o back-end indexa um texto de OCR e devolve, em cada acerto,
um trecho (campo `texto`) com os termos marcados em <mark>. Esse trecho basta
para separar o ato de situação anormal das outras citações do município
(editais, concursos, contratos "por situação de emergência"), e é ele que se
classifica aqui. Número e data do decreto estadual, quando não aparecem no
trecho, ficam para conferência na página (link gerado).

Consultas (sintaxe testada na A41: AND funciona, frase SEM aspas), em janelas
por década, de 1935-06-01 até 2013-12-31:
    <município> AND Situação de Emergência
    <município> AND Calamidade Pública
    <município> AND Homologa AND Emergência
    <município> AND Homologa AND Calamidade
    <município> AND enchente
    <município> AND inundação
("<município> AND Homologa" sozinho devolve ~1.900 páginas, quase todas
homologação de concurso ou licitação — não usado.)

Dados pessoais: o trecho do OCR pode trazer nomes (listas de servidores,
editais). O trecho integral só fica no bruto (data/raw/, fora do git). O
produto leva data, página, consultas, classe e o título do ato recortado
(Homologa/Declara/Decreta ... até o ponto), que só cita municípios.

Gera:
    data/raw/atos-situacao-anormal_doe-rs_1935-2013_acertos.jsonl  (+ .json)
    data/processed/atos-situacao-anormal_doe-rs_1935-2013_municipal.csv (+ .json)

Uso:
    python scripts/download/atos_situacao_anormal_doe_rs_historico.py --codigo-ibge 4322400
"""

import argparse
import html
import json
import logging
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "download"))
import decretos_homologacao_doe_rs as doe  # noqa: E402  (obter com cache, pausa 2 s, Recusa)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

INICIO_ARQUIVO = date(1935, 6, 1)
CONSULTAS = [
    "{m} AND Situação de Emergência",
    "{m} AND Calamidade Pública",
    "{m} AND Homologa AND Emergência",
    "{m} AND Homologa AND Calamidade",
    "{m} AND enchente",
    "{m} AND inundação",
]

RX_ATO = re.compile(
    r"((?:Homologa|Declara|Decreta|Reconhece)\b[^.]{0,260}?)(?:\.|$)", re.I)
RX_ANORMAL = re.compile(r"emerg[eê]ncia|calamidade", re.I)
RX_FALSO = re.compile(r"Lei\s*8\.?666|dispensa|contrato|licita|edital|cessado a situa", re.I)
RX_DECRETO = re.compile(r"DECRETO\s+N[º°o.]*\s*([\d.,]+)\s*,?\s*DE\s+(\d{1,2}\s+DE\s+[A-ZÇ]+(?:\s+DE)?(?:\s+\d{4})?)", re.I)


def janelas(fim: date) -> list[tuple[str, str]]:
    out, a = [], INICIO_ARQUIVO
    while a <= fim:
        b = min(date((a.year // 10) * 10 + 9, 12, 31), fim)
        out.append((a.isoformat(), b.isoformat()))
        a = date(b.year + 1, 1, 1)
    return out


def limpar(t: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"</?mark>", "", t))).strip()


def classificar(trecho: str, municipio: str) -> tuple[str, str | None]:
    """Classe do acerto a partir do trecho do OCR, e o título do ato quando há."""
    plano = limpar(trecho)
    alvo = doe.sem_acento(municipio).upper()
    for m in RX_ATO.finditer(plano):
        t = m.group(1)
        if alvo in doe.sem_acento(t).upper() and RX_ANORMAL.search(t):
            tipo = "homologação" if t.lower().startswith("homologa") else "declaração ou decretação"
            if re.search(r"prorroga", t, re.I):
                tipo += " (prorrogação)"
            return tipo, t
    if RX_ANORMAL.search(plano) and RX_FALSO.search(plano):
        return "falso positivo (contrato/licitação/edital)", None
    if RX_ANORMAL.search(plano):
        return "situação anormal citada (conferir página)", None
    if re.search(r"enchente|inunda", plano, re.I):
        return "menção a enchente/inundação", None
    return "sem termo no trecho (conferir página)", None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--fim", default="2013-12-31", help="última data (a partir de 2014 vale a A41)")
    a = ap.parse_args()

    municipio = doe.requests.get(doe.URL_IBGE.format(codigo=a.codigo_ibge), timeout=30).json()["nome"]
    fim = date.fromisoformat(a.fim)
    acertos: dict[tuple, dict] = {}
    consultas_log = []
    try:
        for q in CONSULTAS:
            qq = q.format(m=municipio)
            for ini, f in janelas(fim):
                itens = doe.buscar(qq, ini, f)
                consultas_log.append({"consulta": qq, "inicio": ini, "fim": f, "acertos": len(itens)})
                for it in itens:
                    chave = (it["dataUrl"], it.get("nroPagina"), it.get("id"))
                    reg = acertos.setdefault(chave, {"data": it["dataUrl"], "pagina": it.get("nroPagina"),
                                                     "id_materia": it.get("id"), "origem": it.get("origem"),
                                                     "consultas": [], "trechos": []})
                    reg["consultas"].append(qq)
                    if it.get("texto") and it["texto"] not in reg["trechos"]:
                        reg["trechos"].append(it["texto"])
    except doe.Recusa as e:
        log.error("servidor recusou: %s — coleta interrompida e registrada", e)
        consultas_log.append({"recusa": str(e)})

    agora = datetime.now(timezone.utc).isoformat()
    bruto = RAIZ / "data" / "raw" / f"atos-situacao-anormal_doe-rs_{INICIO_ARQUIVO.year}-{fim.year}_acertos.jsonl"
    with open(bruto, "w", encoding="utf-8") as fh:
        for r in sorted(acertos.values(), key=lambda r: r["data"]):
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    bruto.with_suffix(".json").write_text(json.dumps({
        "fonte": "Diário Oficial Eletrônico do RS — back-end público " + doe.API,
        "municipio": municipio, "codigo_ibge": a.codigo_ibge,
        "inicio_do_arquivo_digital": INICIO_ARQUIVO.isoformat(),
        "periodo": f"{INICIO_ARQUIVO.isoformat()} a {fim.isoformat()}",
        "consultas": consultas_log, "paginas_distintas": len(acertos),
        "aviso": "trechos de OCR podem conter nomes de pessoas: arquivo só local, fora do git",
        "data_acesso": agora, "rodada": "A42",
        "script": "scripts/download/atos_situacao_anormal_doe_rs_historico.py",
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    linhas = []
    for r in sorted(acertos.values(), key=lambda r: r["data"]):
        classes = [classificar(t, municipio) for t in r["trechos"]] or [("sem trecho", None)]
        # o trecho com ato identificado prevalece
        cls, titulo = next((c for c in classes if c[1]), classes[0])
        dec = None
        for t in r["trechos"]:
            m = RX_DECRETO.search(limpar(t))
            if m and titulo and m.end() <= limpar(t).find(titulo[:20]) + 1:
                dec = f"{m.group(1)}, de {m.group(2)}"
        linhas.append({
            "data_publicacao": r["data"], "pagina": r["pagina"], "classe": cls, "titulo_do_ato": titulo,
            "decreto_no_trecho": dec, "consultas": " | ".join(sorted(set(r["consultas"]))),
            "link_pagina": f"{doe.SITIO}/diario?td=DOE&dt={r['data']}&pg={r['pagina']}" if r["pagina"] else None,
        })
    df = pd.DataFrame(linhas)
    prod = RAIZ / "data" / "processed" / f"atos-situacao-anormal_doe-rs_{INICIO_ARQUIVO.year}-{fim.year}_municipal.csv"
    df.to_csv(prod, index=False, encoding="utf-8")
    prod.with_suffix(".json").write_text(json.dumps({
        "fonte": "Diário Oficial Eletrônico do RS (índice de OCR das páginas)",
        "origem": str(bruto.relative_to(RAIZ)),
        "transformacao": "uma linha por página com acerto; classe pelo trecho do OCR (regex: título Homologa/Declara/Decreta com o município e emergência/calamidade); trecho integral NÃO incluído (pode ter nomes)",
        "por_classe": df["classe"].value_counts().to_dict() if len(df) else {},
        "data_processamento": agora, "rodada": "A42",
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("%d páginas; classes: %s", len(df), df["classe"].value_counts().to_dict() if len(df) else {})


if __name__ == "__main__":
    main()
