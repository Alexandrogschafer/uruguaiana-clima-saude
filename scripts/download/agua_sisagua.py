"""
SISAGUA (Ministério da Saúde) — vigilância da qualidade da água para consumo
humano, dados abertos em https://dadosabertos.saude.gov.br (conjuntos
"sisagua-vigilancia-parametros-basicos" e "sisagua-populacao-abastecida"),
licença Creative Commons Atribuição.

Os arquivos são zips nacionais por ano no S3 do Ministério:
    https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/SISAGUA/vigilancia_parametros_basicos_{ano}_csv.zip
    https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/SISAGUA/cadastro_populacao_abastecida_csv.zip
O script baixa cada zip para uma pasta temporária, lê o CSV em blocos,
guarda só as linhas do município e apaga o zip nacional. Idempotente: um ano
só é refeito se o Last-Modified do zip mudou (manifesto) ou com --forcar.

Saídas:
    data/raw/sisagua/vigilancia_parametros_basicos_{ano}_{codigo}.csv
    data/raw/sisagua/cadastro_populacao_abastecida_{codigo}.csv
    data/raw/sisagua/_manifesto.json

Uso:
    python scripts/download/agua_sisagua.py --codigo-ibge 4322400
"""

import argparse
import io
import json
import logging
import sys
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("agua_sisagua")

RAIZ = Path(__file__).resolve().parents[2]
DIR_RAW = RAIZ / "data" / "raw" / "sisagua"
TMP = DIR_RAW / "_tmp"
BASE = "https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/SISAGUA/"
HEADERS = {"User-Agent": "uruguaiana-clima-saude/1.0 (pesquisa academica)"}
MANIFESTO = DIR_RAW / "_manifesto.json"


def filtrar(nome_zip: str, destino: Path, codigo_ibge: str, manifesto: dict, forcar: bool) -> None:
    url = BASE + nome_zip
    r = requests.get(url, headers=HEADERS, timeout=120, stream=True)  # GET, não HEAD
    r.raise_for_status()
    lm = r.headers.get("last-modified")
    if destino.exists() and not forcar and manifesto.get(nome_zip, {}).get("last_modified") == lm:
        r.close()
        logger.info("%s inalterado — reaproveitado", nome_zip)
        return
    TMP.mkdir(parents=True, exist_ok=True)
    tmpzip = TMP / nome_zip
    try:
        with open(tmpzip, "wb") as f:
            for bloco in r.iter_content(8 << 20):
                f.write(bloco)
        with zipfile.ZipFile(tmpzip) as zf:
            membro = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
            with zf.open(membro) as fh:
                bruto = io.TextIOWrapper(fh, encoding="latin1", newline="")
                partes, n_total, col = [], 0, None
                for bloco in pd.read_csv(bruto, sep=";", dtype=str, chunksize=500_000, on_bad_lines="warn"):
                    n_total += len(bloco)
                    if col is None:  # coluna do código IBGE: o nome muda entre anos
                        col = next(c for c in bloco.columns if "ibge" in c.lower() and "c" in c.lower()[:3])
                    sel = bloco[bloco[col].astype(str).str[:6] == codigo_ibge[:6]]
                    if len(sel):
                        partes.append(sel)
        df = pd.concat(partes) if partes else pd.DataFrame()
        df.to_csv(destino, index=False)
        manifesto[nome_zip] = {"url": url, "last_modified": lm, "bytes_zip": tmpzip.stat().st_size,
                               "membro": membro, "coluna_ibge": col, "linhas_nacionais": n_total,
                               "linhas_municipio": len(df),
                               "acesso_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        logger.info("%s: %d de %d linhas do município", nome_zip, len(df), n_total)
    finally:
        tmpzip.unlink(missing_ok=True)  # o nacional não fica no disco


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--anos", nargs="+", type=int, default=list(range(2014, date.today().year + 1)))
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()
    DIR_RAW.mkdir(parents=True, exist_ok=True)
    manifesto = json.loads(MANIFESTO.read_text(encoding="utf-8")) if MANIFESTO.exists() else {}
    alvos = [(f"vigilancia_parametros_basicos_{ano}_csv.zip",
              DIR_RAW / f"vigilancia_parametros_basicos_{ano}_{a.codigo_ibge}.csv") for ano in a.anos]
    alvos.append(("cadastro_populacao_abastecida_csv.zip",
                  DIR_RAW / f"cadastro_populacao_abastecida_{a.codigo_ibge}.csv"))
    for nome, destino in alvos:
        try:
            filtrar(nome, destino, a.codigo_ibge, manifesto, a.forcar)
        except Exception as erro:  # um ano falhar não derruba os outros
            logger.error("%s: %s", nome, erro)
            manifesto.setdefault(nome, {})["erro"] = str(erro)[:300]
        MANIFESTO.write_text(json.dumps(manifesto, ensure_ascii=False, indent=2), encoding="utf-8")
    if TMP.exists() and not any(TMP.iterdir()):
        TMP.rmdir()


if __name__ == "__main__":
    main()
