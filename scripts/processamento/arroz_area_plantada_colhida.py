"""
Arroz em casca: área plantada, área colhida, produção e rendimento por ano (lote 83, figura 10.2).

Lê o bruto da PAM (SIDRA 5457) já baixado por scripts/download/agropecuaria_ibge_pam_ppm.py e o rendimento
publicado (variável 112) já levado a data/processed/arroz-producao_ibge-pam5457_1974-2025_anual.csv.
"Plantada e não colhida" é diferença calculada (plantada − colhida), não variável do IBGE.

Uso:
    python scripts/processamento/arroz_area_plantada_colhida.py --codigo-ibge 4322400
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("arroz_area")

ARQ_PAM = RAIZ / "data" / "raw" / "producao-agricola_ibge-sidra-tabela5457_1974-2025_municipal.csv"
ARQ_REND = RAIZ / "data" / "processed" / "arroz-producao_ibge-pam5457_1974-2025_anual.csv"
SAIDA = RAIZ / "data" / "processed" / "arroz-area-plantada-colhida_ibge-pam5457_1974-2025_anual.csv"


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", required=True)
    a = ap.parse_args()
    meta_pam = json.loads(ARQ_PAM.with_suffix(".json").read_text(encoding="utf-8"))
    if str(meta_pam.get("codigo_ibge", a.codigo_ibge)) != a.codigo_ibge:
        raise SystemExit(f"o bruto da PAM é de outro município: {meta_pam.get('codigo_ibge')}")
    d = pd.read_csv(ARQ_PAM)
    d = d[d["categoria"] == "Arroz (em casca)"].pivot(index="periodo", columns="variavel_nome", values="valor")
    out = pd.DataFrame({"ano": d.index.astype(int),
                        "area_plantada_ha": d["Área plantada ou destinada à colheita"].values,
                        "area_colhida_ha": d["Área colhida"].values,
                        "producao_t": d["Quantidade produzida"].values})
    r = pd.read_csv(ARQ_REND)[["ano", "rendimento_medio_kg_ha_ibge"]]
    out = out.merge(r, on="ano", how="left")
    out["plantada_nao_colhida_ha"] = out["area_plantada_ha"] - out["area_colhida_ha"]
    out.to_csv(SAIDA, index=False, encoding="utf-8")
    SAIDA.with_suffix(".json").write_text(json.dumps({
        "fonte": "IBGE, Produção Agrícola Municipal, SIDRA tabela 5457 (arroz em casca): área plantada ou destinada à colheita, área colhida, quantidade produzida; rendimento médio publicado (variável 112)",
        "codigo_ibge": a.codigo_ibge, "licenca": "dados abertos (IBGE)",
        "entradas": [{"arquivo": str(p.relative_to(RAIZ)), "sha256": sha256(p)} for p in (ARQ_PAM, ARQ_REND)],
        "transformacao": "pivô por ano; plantada_nao_colhida_ha = plantada − colhida (diferença calculada, não publicada pelo IBGE)",
        "nivel": "agregado (município)", "script": "scripts/processamento/arroz_area_plantada_colhida.py",
        "data_processamento_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "linhas": len(out), "sha256": sha256(SAIDA)}, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("gravado %s (%d anos)", SAIDA.relative_to(RAIZ), len(out))


if __name__ == "__main__":
    try:
        main()
    except Exception as err:
        log.exception("%s", err)
        sys.exit(1)
