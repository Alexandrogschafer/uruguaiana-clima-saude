"""
Normais Climatológicas do Brasil (INMET), três períodos, em planilha de
acesso direto pela página https://portal.inmet.gov.br/normais.

Baixa precipitação acumulada e temperaturas máxima, mínima e média
compensada de 1961-1990, 1981-2010 e 1991-2020, procura a estação pelo
código OMM e grava os valores mensais e anual em formato longo.

Saídas:
    data/raw/inmet_normais/{periodo}/{arquivo original}
    data/processed/clima_inmet-normais_1961-2020_mensal.csv  (+ .json)

Uso:
    python scripts/download/clima_normais_inmet.py --codigo-omm 83927
"""

import argparse
import io
import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("clima_normais_inmet")

RAIZ = Path(__file__).resolve().parents[2]
DIR_RAW = RAIZ / "data" / "raw" / "inmet_normais"
DIR_PROC = RAIZ / "data" / "processed"
BASE = "https://portal.inmet.gov.br/uploads/normais/"
HEADERS = {"User-Agent": "uruguaiana-clima-saude/1.0 (pesquisa academica)"}

# nomes como linkados em https://portal.inmet.gov.br/normais (conferido em 2026-11-07)
ARQUIVOS = {
    "1961-1990": {"precipitacao_mm": "Precipitacao-Acumulada_NCB_1961-1990.xls",
                  "temp_max_c": "Temperatura-Maxima_NCB_1961-1990.xls",
                  "temp_min_c": "Temperatura-Minima_NCB_1961-1990.xls",
                  "temp_media_c": "Temperatura-Media-Compensada_NCB_1961-1990.xls"},
    "1981-2010": {"precipitacao_mm": "30-Precipitação-Acumulada-NCB_1981-2010.xls",
                  "temp_max_c": "02-Temperatura-Máxima-NCB_1981-2010.xls",
                  "temp_min_c": "03-Temperatura-Mínima-NCB_1981-2010.xls",
                  "temp_media_c": "01-Temperatura-Média-Compensada-Bulbo-Seco-NCB_1981-2010.xls"},
    "1991-2020": {"precipitacao_mm": "Normal-Climatologica-PREC.xlsx",
                  "temp_max_c": "Normal-Climatologica-TMAX.xlsx",
                  "temp_min_c": "Normal-Climatologica-TMIN.xlsx",
                  "temp_media_c": "Normal-Climatologica-TMEDSECA.xlsx"},
}
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def baixar(periodo: str, nome: str, forcar: bool) -> Path:
    pasta = DIR_RAW / periodo
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / nome
    if destino.exists() and not forcar:
        return destino
    r = requests.get(BASE + quote(nome), headers=HEADERS, timeout=120)  # GET, nunca só HEAD
    r.raise_for_status()
    if "html" in r.headers.get("content-type", ""):
        raise RuntimeError(f"{nome}: servidor devolveu HTML, não planilha")
    destino.write_bytes(r.content)
    logger.info("Baixado %s/%s (%d bytes)", periodo, nome, len(r.content))
    return destino


def linha_estacao(caminho: Path, codigo: str) -> tuple[list | None, str]:
    """Procura a linha cujo 1º campo numérico é o código OMM; devolve 12 meses + anual."""
    abas = pd.read_excel(caminho, header=None, sheet_name=None, dtype=object)
    for aba, df in abas.items():
        for _, r in df.iterrows():
            valores = list(r.values)
            if any(str(v).strip().split(".")[0] == codigo for v in valores[:3]):
                # depois do código e do nome (e às vezes UF), vêm 12 meses e o anual
                nums = []
                for v in valores[1:]:
                    if isinstance(v, str) and re.fullmatch(r"\s*-?\s*", v):
                        nums.append(None)
                        continue
                    try:
                        nums.append(float(str(v).replace(",", ".")))
                    except (TypeError, ValueError):
                        if nums:  # texto depois dos números: fim
                            break
                        continue
                nums = [None if (x is not None and pd.isna(x)) else x for x in nums]
                return (nums[-13:] if len(nums) >= 13 else nums), aba
    return None, ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-omm", default="83927")
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()
    linhas, presenca = [], {}
    for periodo, vars_ in ARQUIVOS.items():
        presenca[periodo] = {}
        for var, nome in vars_.items():
            try:
                caminho = baixar(periodo, nome, a.forcar)
                vals, aba = linha_estacao(caminho, a.codigo_omm)
            except Exception as erro:  # um arquivo falhar não derruba os outros
                logger.error("%s %s: %s", periodo, nome, erro)
                presenca[periodo][var] = f"erro: {erro}"
                continue
            presenca[periodo][var] = vals is not None
            if vals is None:
                continue
            if len(vals) != 13:
                logger.warning("%s %s: esperava 13 valores, li %d — conferir a planilha", periodo, var, len(vals))
            for rot, v in zip(MESES + ["ano"], vals):
                linhas.append({"periodo": periodo, "variavel": var, "mes": rot, "valor": v,
                               "arquivo": nome, "aba": aba, "codigo_omm": a.codigo_omm})
    df = pd.DataFrame(linhas)
    destino = DIR_PROC / "clima_inmet-normais_1961-2020_mensal.csv"
    df.to_csv(destino, index=False)
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    destino.with_suffix(".json").write_text(json.dumps({
        "fonte": "INMET — Normais Climatológicas do Brasil (1961-1990, 1981-2010, 1991-2020)",
        "pagina": "https://portal.inmet.gov.br/normais", "base_arquivos": BASE, "arquivos": ARQUIVOS,
        "codigo_omm": a.codigo_omm, "estacao_consta": presenca, "data_acesso": agora[:10],
        "data_processamento_utc": agora, "licenca": "dados abertos (INMET)",
        "transformacao": "linha da estação localizada pelo código OMM; 12 médias mensais + valor anual, "
                         "como publicados; célula vazia ou '-' = sem normal calculada",
        "script": "scripts/download/clima_normais_inmet.py",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(presenca, ensure_ascii=False, indent=1))
    if not df.empty:
        print(df.pivot_table(index=["periodo", "variavel"], columns="mes", values="valor", aggfunc="first",
                             sort=False)[MESES + ["ano"]].to_string())


if __name__ == "__main__":
    main()
