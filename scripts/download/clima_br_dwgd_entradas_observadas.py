"""
Entradas observadas da BR-DWGD por variável (observed_data/{pr,Tmin}.npz), para apurar o ano terminal (lote 121).

O lote 120 apurava o último ano válido de todos os indicadores da grade pelas entradas de Tmax. A chuva e o SPI
passam a usar pr.npz e a mínima passa a usar Tmin.npz: cada indicador tem a janela derivada da estação da sua própria
variável. Os arquivos vêm do Drive público do projeto da grade (mesma pasta de Tmax.npz, que é baixado por
clima_br_dwgd_estacoes_entrada.py) e são registrados com sha256.
O arquivo é dado de terceiro: é lido depois SEM pickle (o array 'ID' é de objetos e fica de fora; 'name_code', que
traz caminho local de autor da fonte, também não é lido).

Saídas (por variável):
    data/raw/br_dwgd/observed_data/<var>.npz
    data/raw/br_dwgd/observed_data/<var>.json   (fonte, data de acesso, tamanho, sha256, formas dos arrays)

Uso:
    python scripts/download/clima_br_dwgd_entradas_observadas.py --variavel pr [--forcar]
    python scripts/download/clima_br_dwgd_entradas_observadas.py --variavel Tmin
"""

import argparse
import hashlib
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[2]
sys.path.append(str(RAIZ / "scripts" / "download"))
from clima_br_dwgd import baixar_drive  # noqa: E402  (mesmo download público do Drive)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("clima_br_dwgd_entradas_observadas")

# Ids da listagem pública da pasta observed_data (lote 121); Tmax.npz = 1Rrj_4WgxCKOzBOeYLy5uoWaEibYl1mLT
IDS = {"pr": "1VC9UGPHyhcyPppOMw-Wp3TEvaN3g5AsA", "Tmin": "1ASwTqJFgBc2oTQgdkAo3mKwOMsH8BmZl"}
NOMES = {"pr": "precipitação", "Tmin": "temperatura mínima"}
PASTA_OBS = "1urYczkKxBcXWHAmx04lle6jcbiTQS-bR"   # observed_data/ (dentro de 11-qnvwojirAtaQxSE03N0_SUrbcsz44N)
DIR = RAIZ / "data" / "raw" / "br_dwgd" / "observed_data"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variavel", required=True, choices=sorted(IDS))
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()
    DESTINO = DIR / f"{a.variavel}.npz"
    ID_PR_NPZ = IDS[a.variavel]
    DESTINO.parent.mkdir(parents=True, exist_ok=True)
    if a.forcar or not DESTINO.exists():
        try:
            baixar_drive(ID_PR_NPZ, DESTINO)
        except Exception as erro:  # rede, cota do Drive
            raise SystemExit(f"falha no download de {DESTINO.name}: {erro}")
    else:
        log.info("%s já existe (%d bytes)", DESTINO.relative_to(RAIZ), DESTINO.stat().st_size)
    with np.load(DESTINO, allow_pickle=False) as f:
        formas = {k: list(f[k].shape) for k in f.files if k not in ("ID", "name_code")}
    meta = {
        "fonte": f"BR-DWGD v3.2.4 — dados observados de entrada de {NOMES[a.variavel]} (observed_data/{DESTINO.name}), Xavier et al., UFES/UTexas",
        "url": f"https://drive.google.com/file/d/{ID_PR_NPZ}", "pasta": f"https://drive.google.com/drive/folders/{PASTA_OBS}",
        "licenca": "CC BY 4.0", "doi_artigo": "10.1002/joc.7731",
        "data_acesso": datetime.now(timezone.utc).date().isoformat(),
        "bytes": DESTINO.stat().st_size, "sha256": sha256(DESTINO), "arrays": formas,
        "leitura": "sem pickle; 'ID' (array de objetos) e 'name_code' (caminho local do autor da fonte) não são lidos",
        "script": "scripts/download/clima_br_dwgd_entradas_observadas.py",
    }
    DESTINO.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    log.info("%s: %d bytes, sha256 %s, arrays %s", DESTINO.name, meta["bytes"], meta["sha256"], formas)


if __name__ == "__main__":
    main()
