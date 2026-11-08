"""
IPCA — número-índice mensal (base dez/1993 = 100), IBGE/SIDRA tabela 1737,
variável 2266, Brasil. Usado para deflacionar valores em reais (ex.: valor da
produção agrícola por tonelada nas figuras do livro).

Saída: data/raw/ipca_ibge-sidra-tabela1737_mensal.csv (+ .json).
Idempotente: não baixa de novo se o arquivo existe (use --forcar).

Uso:
    python scripts/download/ipca_ibge_sidra.py [--forcar]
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
SAIDA = RAIZ / "data" / "raw" / "ipca_ibge-sidra-tabela1737_mensal.csv"
URL = "https://apisidra.ibge.gov.br/values/t/1737/n1/all/v/2266/p/all"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("ipca_ibge_sidra")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()
    if SAIDA.exists() and not a.forcar:
        logger.info("já existe: %s", SAIDA.relative_to(RAIZ))
        return
    r = requests.get(URL, timeout=120)
    r.raise_for_status()
    linhas = r.json()[1:]  # a primeira linha é o cabeçalho descritivo
    d = pd.DataFrame({"mes": [x["D3C"] for x in linhas], "ipca_indice": [x["V"] for x in linhas]})
    d["ipca_indice"] = pd.to_numeric(d["ipca_indice"], errors="coerce")
    d = d.dropna()
    d["mes"] = pd.to_datetime(d["mes"], format="%Y%m").dt.strftime("%Y-%m")
    d.to_csv(SAIDA, index=False)
    SAIDA.with_suffix(".json").write_text(json.dumps({
        "fonte": "IBGE — Sistema Nacional de Índices de Preços ao Consumidor, IPCA, SIDRA tabela 1737, variável 2266 "
                 "(número-índice, base dezembro de 1993 = 100), Brasil",
        "url_api": URL, "licenca": "dados abertos (IBGE)",
        "data_acesso": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "periodo": [d["mes"].min(), d["mes"].max()], "n_meses": int(len(d)),
        "tamanho_bytes": SAIDA.stat().st_size,
        "script": "scripts/download/ipca_ibge_sidra.py",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("gravado %s (%d meses, %s a %s, %d bytes)", SAIDA.relative_to(RAIZ), len(d), d["mes"].min(),
                d["mes"].max(), SAIDA.stat().st_size)


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
