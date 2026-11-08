"""
Censo 2022 — rendimento nominal médio mensal domiciliar per capita (SIDRA
tabela 10295, variável 13431), para o município, a UF e o Brasil, no total
das classificações (sexo, idade e cor ou raça = Total).

Saída: data/raw/rendimento-domiciliar-per-capita_ibge-censo_2022_municipio-uf-brasil.csv (+ .json).
Idempotente (use --forcar para baixar de novo).

Uso:
    python scripts/download/rendimento_censo2022_ibge_sidra.py [--codigo-ibge 4322400] [--forcar]
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

RAIZ = Path(__file__).resolve().parents[2]
SAIDA = RAIZ / "data" / "raw" / "rendimento-domiciliar-per-capita_ibge-censo_2022_municipio-uf-brasil.csv"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("rendimento_censo2022")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()
    if SAIDA.exists() and not a.forcar:
        logger.info("já existe: %s", SAIDA.relative_to(RAIZ))
        return
    uf = a.codigo_ibge[:2]
    url = f"https://apisidra.ibge.gov.br/values/t/10295/n1/all/n3/{uf}/n6/{a.codigo_ibge}/v/13431/p/all"
    r = requests.get(url, timeout=120)
    r.raise_for_status()
    js = r.json()
    linhas = [x for x in js[1:] if all(x.get(k, "Total") == "Total" for k in ("D4N", "D5N", "D6N"))]
    d = pd.DataFrame({"nivel": [x["NN"] for x in linhas], "codigo": [x["D1C"] for x in linhas],
                      "nome": [x["D1N"] for x in linhas], "ano": [x["D3N"] for x in linhas],
                      "rendimento_domiciliar_per_capita_reais": pd.to_numeric([x["V"] for x in linhas], errors="coerce")})
    if len(d) != 3:
        raise RuntimeError(f"esperadas 3 linhas (Brasil, UF, município) no total das classificações; vieram {len(d)}")
    d.to_csv(SAIDA, index=False)
    SAIDA.with_suffix(".json").write_text(json.dumps({
        "fonte": "IBGE — Censo Demográfico 2022, SIDRA tabela 10295, variável 13431: " + linhas[0]["D2N"],
        "url_api": url, "licenca": "dados abertos (IBGE)", "codigo_ibge": a.codigo_ibge,
        "filtro": "sexo, grupo de idade e cor ou raça = Total",
        "data_acesso": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tamanho_bytes": SAIDA.stat().st_size,
        "script": "scripts/download/rendimento_censo2022_ibge_sidra.py",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("gravado %s: %s", SAIDA.relative_to(RAIZ), d[["nome", "rendimento_domiciliar_per_capita_reais"]].values.tolist())


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
