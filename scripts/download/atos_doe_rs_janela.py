"""Busca no Diário Oficial do RS numa janela curta, com e sem o nome do
município — rodada A43 (cheia de 1983).

Complementa scripts/download/atos_situacao_anormal_doe_rs_historico.py (A42).
Lá a triagem foi feita pelo trecho de OCR; os acertos sem termo no trecho
ficaram como "conferir página" e não foram lidos. Em 1983 o decreto que inclui
Uruguaiana (31.194/1983) está numa lista de ~70 municípios e o trecho devolvido
pela busca não mostra o nome. Por isso, aqui:
  1. consultas com o nome do município e termos de 1983 (fronteira oeste,
     calamidade, enchente, socorro, flagelados, Defesa Civil);
  2. consultas SEM o nome (situação de emergência, calamidade pública, enchente,
     flagelados, "Considera em situação de emergência"), para achar os decretos
     com lista de municípios e lê-los na página;
  3. cada página fica numa linha do produto com as consultas que a acharam e
     se o nome aparece no trecho; a leitura da lista é feita à vista e vai para
     data/raw/atos-situacao-anormal_doe-rs_{ini}-{fim}_complemento.csv.

Trecho de OCR (pode conter nomes de pessoas) só no bruto. Pausa de 2 s, agente
identificado e cache: as mesmas regras e funções de
scripts/download/decretos_homologacao_doe_rs.py.

Uso:
    python scripts/download/atos_doe_rs_janela.py --codigo-ibge 4322400 --inicio 1983-01-01 --fim 1984-12-31
"""

import argparse
import html
import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "download"))
import decretos_homologacao_doe_rs as doe  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

COM_NOME = ["{m} AND fronteira oeste", "{m} AND calamidade", "{m} AND enchentes do rio Uruguai",
            "{m} AND socorro", "{m} AND flagelados", "{m} AND emergência", "{m} AND enchente",
            "{m} AND Defesa Civil", "{m} AND Situação de Emergência"]
SEM_NOME = ["situação de emergência", "calamidade pública", "estado de emergência", "enchentes do rio Uruguai",
            "socorro às vítimas", "flagelados", "fronteira oeste AND enchente", "Defesa Civil AND enchente",
            "enchente", "Considera em situação de emergência", "Declara em situação de emergência"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--inicio", default="1983-01-01")
    ap.add_argument("--fim", default="1984-12-31")
    a = ap.parse_args()
    municipio = doe.requests.get(doe.URL_IBGE.format(codigo=a.codigo_ibge), timeout=30).json()["nome"]
    alvo = doe.sem_acento(municipio).upper()

    acertos: dict[tuple, dict] = {}
    log_q = []
    try:
        for q in [c.format(m=municipio) for c in COM_NOME] + SEM_NOME:
            itens = doe.buscar(q, a.inicio, a.fim)
            log_q.append({"consulta": q, "acertos": len(itens)})
            for it in itens:
                k = (it["dataUrl"], it.get("nroPagina"))
                r = acertos.setdefault(k, {"data": it["dataUrl"], "pagina": it.get("nroPagina"), "consultas": [], "trechos": []})
                r["consultas"].append(q)
                if it.get("texto") and it["texto"] not in r["trechos"]:
                    r["trechos"].append(it["texto"])
    except doe.Recusa as e:
        log.error("servidor recusou: %s — coleta interrompida", e)
        log_q.append({"recusa": str(e)})

    ini, fim = a.inicio[:4], a.fim[:4]
    agora = datetime.now(timezone.utc).isoformat()
    bruto = RAIZ / "data" / "raw" / f"atos-doe-rs_janela_{ini}-{fim}_acertos.jsonl"
    with open(bruto, "w", encoding="utf-8") as fh:
        for r in sorted(acertos.values(), key=lambda r: (r["data"], r["pagina"] or 0)):
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    bruto.with_suffix(".json").write_text(json.dumps({
        "fonte": "Diário Oficial Eletrônico do RS — " + doe.API, "municipio": municipio, "codigo_ibge": a.codigo_ibge,
        "periodo": f"{a.inicio} a {a.fim}", "consultas": log_q, "paginas_distintas": len(acertos),
        "aviso": "trechos de OCR podem conter nomes: arquivo só local, fora do git",
        "data_acesso": agora, "rodada": "A43", "script": "scripts/download/atos_doe_rs_janela.py",
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    linhas = []
    for r in sorted(acertos.values(), key=lambda r: (r["data"], r["pagina"] or 0)):
        plano = " ".join(re.sub(r"\s+", " ", html.unescape(re.sub("</?mark>", "", t))) for t in r["trechos"])
        linhas.append({
            "data_publicacao": r["data"], "pagina": r["pagina"],
            "consulta_com_nome": any(municipio in q for q in r["consultas"]),
            "consulta_sem_nome": any(municipio not in q for q in r["consultas"]),
            "nome_no_trecho": alvo in doe.sem_acento(plano).upper(),
            "consultas": " | ".join(sorted(set(r["consultas"]))),
            "link_pagina": f"{doe.SITIO}/diario?td=DOE&dt={r['data']}&pg={r['pagina']}",
        })
    df = pd.DataFrame(linhas)
    prod = RAIZ / "data" / "processed" / f"atos-doe-rs_janela_{ini}-{fim}_paginas.csv"
    df.to_csv(prod, index=False, encoding="utf-8")
    prod.with_suffix(".json").write_text(json.dumps({
        "fonte": "Diário Oficial Eletrônico do RS (índice de OCR)", "origem": str(bruto.relative_to(RAIZ)),
        "transformacao": "uma linha por página com acerto; sem trecho de OCR (pode ter nomes); leitura das listas à vista no complemento",
        "paginas": len(df), "data_processamento": agora, "rodada": "A43",
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("%d páginas; %s", len(df), prod.name)


if __name__ == "__main__":
    main()
