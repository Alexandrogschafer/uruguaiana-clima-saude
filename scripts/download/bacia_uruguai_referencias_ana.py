"""
Duas referências da ANA para conferir a delimitação da bacia do rio Uruguai. Lote 139.

1. Região Hidrográfica do Uruguai (Divisão Hidrográfica Nacional, Resolução CNRH
   32/2003), camada "Regiões Hidrográficas" do serviço ArcGIS DADOSABERTOS do SNIRH.
   Cobre só o Brasil.
       data/raw/vetor/regiao-hidrografica-uruguai_ana-snirh_atual_vetorial.gpkg
2. Ottobacia de nível 2 da BHO 6.2.4 que contém o rio Uruguai (código Otto 82),
   geometria inteira (o arquivo de nível 2 que já existe no repositório foi
   recortado por buffer em torno do município). Inclui parte estrangeira.
       data/raw/vetor/ottobacia-82-uruguai_ana-bho_nivel2_vetorial.gpkg

Ambas em EPSG:4674 como na fonte, com .json irmão. robots.txt dos dois servidores
(portal1.snirh.gov.br, metadados.snirh.gov.br): 404 em 2026-11-30, sem restrição
(RFC 9309). Idempotente: arquivo existente com sha256 igual ao do .json não é pedido
de novo (--forcar pede).

Uso:
    python scripts/download/bacia_uruguai_referencias_ana.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import requests

RAIZ = Path(__file__).resolve().parents[2]
PASTA = RAIZ / "data" / "raw" / "vetor"
UA = "uruguaiana-clima-saude/1.0 (pesquisa academica; coleta de dados abertos)"
URL_RH = ("https://portal1.snirh.gov.br/arcgis/rest/services/DADOSABERTOS/"
          "Regi%C3%B5es_Hidrogr%C3%A1ficas/MapServer/0/query")
URL_BHO2 = ("https://metadados.snirh.gov.br/files/32e309da-a8c1-443f-90ac-0cd79ce6a33d/"
            "geoft_bho_ach_otto_nivel_02.gpkg")
BBOX_URUGUAI = (-60.0, -35.0, -48.5, -25.5)  # retângulo que contém toda a bacia (lon/lat)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def ja_tem(destino: Path, forcar: bool) -> bool:
    j = destino.with_suffix(".json")
    if forcar or not (destino.exists() and j.exists()):
        return False
    ok = json.loads(j.read_text(encoding="utf-8")).get("sha256") == sha256(destino)
    if ok:
        log.info("%s já em disco e confere", destino.name)
    return ok


def gravar_json(destino: Path, meta: dict) -> None:
    meta |= {"tamanho_bytes": destino.stat().st_size, "sha256": sha256(destino),
             "script": "scripts/download/bacia_uruguai_referencias_ana.py"}
    destino.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def baixar_rh(forcar: bool, nome_rh: str = "URUGUAI") -> None:
    destino = PASTA / "regiao-hidrografica-uruguai_ana-snirh_atual_vetorial.gpkg"
    if ja_tem(destino, forcar):
        return
    params = {"where": f"RHI_NM='{nome_rh}'", "outFields": "*", "returnGeometry": "true",
              "outSR": "4674", "f": "geojson"}
    r = requests.get(URL_RH, params=params, headers={"User-Agent": UA}, timeout=180)
    r.raise_for_status()
    gdf = gpd.GeoDataFrame.from_features(r.json()["features"], crs="EPSG:4674")
    if len(gdf) != 1:
        raise RuntimeError(f"esperava 1 região hidrográfica, vieram {len(gdf)}")
    if destino.exists():
        destino.unlink()
    gdf.to_file(destino, driver="GPKG")
    gravar_json(destino, {
        "fonte": "ANA/SNIRH — Divisão Hidrográfica Nacional, Regiões Hidrográficas (Resolução CNRH 32/2003)",
        "url": URL_RH, "parametros": params, "status_http": r.status_code,
        "licenca": "dados abertos da ANA (citar a fonte)", "crs": "EPSG:4674 (pedido com outSR=4674)",
        "n_feicoes": len(gdf), "cobertura": "só território brasileiro",
        "data_acesso": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    log.info("RH Uruguai: %s", destino.name)


def baixar_bho82(forcar: bool, codigo: str = "82") -> None:
    destino = PASTA / f"ottobacia-{codigo}-uruguai_ana-bho_nivel2_vetorial.gpkg"
    if ja_tem(destino, forcar):
        return
    env = {**os.environ, "GDAL_HTTP_MULTIRANGE": "YES", "GDAL_DISABLE_READDIR_ON_OPEN": "YES",
           "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".gpkg", "GDAL_HTTP_TIMEOUT": "60", "GDAL_HTTP_MAX_RETRY": "5",
           "GDAL_HTTP_RETRY_DELAY": "2", "GDAL_HTTP_USERAGENT": UA}
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t) / "bho2.gpkg"
        cmd = ["ogr2ogr", "-f", "GPKG", str(tmp), "-spat", *map(str, BBOX_URUGUAI), "-spat_srs", "EPSG:4674",
               "-where", f"wts_cd_pfafstetterbasin = '{codigo}'", f"/vsicurl/{URL_BHO2}"]
        res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=1800)
        if res.returncode != 0:
            raise RuntimeError(f"ogr2ogr falhou: {res.stderr[-500:]}")
        gdf = gpd.read_file(tmp)
    if len(gdf) != 1:
        raise RuntimeError(f"esperava 1 ottobacia {codigo}, vieram {len(gdf)}")
    if destino.exists():
        destino.unlink()
    gdf.to_file(destino, driver="GPKG")
    gravar_json(destino, {
        "fonte": "ANA — Base Hidrográfica Ottocodificada Multiescalas 6 (BHO 6.2.4), ottobacias nível 2",
        "url": URL_BHO2, "filtro": f"wts_cd_pfafstetterbasin = '{codigo}', bbox {BBOX_URUGUAI} (EPSG:4674)",
        "metodo": "ogr2ogr com /vsicurl/ e filtro espacial e de atributo; arquivo nacional não baixado inteiro",
        "licenca": "dados abertos da ANA (citar a fonte)", "crs": "EPSG:4674 (como na fonte)",
        "n_feicoes": len(gdf),
        "nota_area": "o atributo wts_gm_area da BHO está em km²; a ottobacia "
                     "inclui a parte argentina e uruguaia (verificado no lote 114)",
        "data_acesso": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    log.info("BHO ottobacia %s: %s", codigo, destino.name)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args(argv)
    try:
        baixar_rh(a.forcar)
        time.sleep(2)
        baixar_bho82(a.forcar)
    except (requests.RequestException, RuntimeError, subprocess.SubprocessError) as erro:
        raise SystemExit(f"ERRO: {erro}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
