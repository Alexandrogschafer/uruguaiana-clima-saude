"""
HydroBASINS v1c (HydroSHEDS, WWF/McGill) para a bacia de nível 3 que contém um
ponto de referência (por padrão a estação fluviométrica 77150000 da ANA, régua
de Uruguaiana), lido do catálogo do Google Earth Engine. Lote 139.

Saídas (uma por nível, cada uma com .json irmão), em EPSG:4326 como na fonte:

    data/raw/vetor/bacias_hydrobasins-v1c-gee_pfaf<cod3>_nivelNN.gpkg

Decisões
--------
- Por que Earth Engine: o servidor de arquivos do HydroSHEDS
  (data.hydrosheds.org) declara "Disallow: /" no robots.txt para todo agente
  (consultado em 2026-11-30). O robots.txt não é contornado: o mesmo produto
  (HydroBASINS v1c, Lehner & Grill 2013) é lido da cópia publicada no
  catálogo do Earth Engine (WWF/HydroSHEDS/v1/Basins/hybas_N).
- Recorte: todas as unidades cujo PFAF_ID começa pelo código de nível 3 da
  unidade que contém o ponto (para Uruguaiana, 641). Nenhuma geometria é
  alterada aqui; o recorte é por código, não por polígono.
- Níveis: 4, 5 e 6 (para isolar a bacia do Uruguai) e 12 (o mais fino, para a
  área a montante da estação). Outros níveis por --niveis.
- Projeto do EE: lido de EE_PROJECT (fora do repositório). O valor nunca vai
  para log, .json ou relatório.
- Idempotência: se o .gpkg e o .json existem e o número de feições no .json
  confere com o arquivo, não pede de novo (--forcar pede).
- Paginação: 400 feições por pedido (limite de resposta do getInfo), 2 s de
  pausa entre pedidos.

Uso:
    export EE_PROJECT=...   # fora do repositório
    python scripts/download/bacias_hydrobasins_gee.py
    python scripts/download/bacias_hydrobasins_gee.py --lat -29.7486 --lon -57.0886 --niveis 4 5 6 12
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
from shapely.geometry import shape

RAIZ = Path(__file__).resolve().parents[2]
PASTA = RAIZ / "data" / "raw" / "vetor"
ASSET = "WWF/HydroSHEDS/v1/Basins/hybas_{n}"
PAGINA = 400
FONTE = "HydroSHEDS — HydroBASINS v1c (Lehner & Grill 2013), cópia do catálogo do Google Earth Engine"
LICENCA = ("HydroSHEDS License Agreement (uso livre, inclusive comercial, com atribuição: "
           "Lehner, B., Grill G. (2013) Hydrological Processes 27(15): 2171–2186)")
# ponto padrão: estação 77150000 (ANA, Rio Uruguai em Uruguaiana), inventário HidroInventario de 2026-11-30
LAT_PADRAO, LON_PADRAO = -29.7486, -57.0886

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)


def _sanitizar(texto: str) -> str:
    projeto = os.environ.get("EE_PROJECT")
    return texto.replace(projeto, "<EE_PROJECT>") if projeto else texto


def inicializar_ee():
    if not os.environ.get("EE_PROJECT"):
        raise SystemExit("ERRO: variável EE_PROJECT não definida (defina fora do repositório).")
    import ee
    try:
        ee.Initialize(project=os.environ["EE_PROJECT"])
    except Exception as erro:  # credencial expirada: parar, sem contornar
        raise SystemExit(f"ERRO: ee.Initialize() falhou. Detalhe: {_sanitizar(str(erro))}")
    return ee


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def codigo_nivel3(ee, lat: float, lon: float) -> int:
    f = ee.FeatureCollection(ASSET.format(n=3)).filterBounds(ee.Geometry.Point(lon, lat)).first()
    return int(f.get("PFAF_ID").getInfo())


def baixar_nivel(ee, nivel: int, cod3: int, forcar: bool) -> Path:
    destino = PASTA / f"bacias_hydrobasins-v1c-gee_pfaf{cod3}_nivel{nivel:02d}.gpkg"
    irmao = destino.with_suffix(".json")
    if destino.exists() and irmao.exists() and not forcar:
        meta = json.loads(irmao.read_text(encoding="utf-8"))
        if meta.get("n_feicoes") == len(gpd.read_file(destino)) and meta.get("sha256") == sha256(destino):
            log.info("nível %d: já em disco e confere (%d feições)", nivel, meta["n_feicoes"])
            return destino
    escala = 10 ** (nivel - 3)
    fc = ee.FeatureCollection(ASSET.format(n=nivel)).filter(
        ee.Filter.rangeContains("PFAF_ID", cod3 * escala, cod3 * escala + escala - 1))
    n = fc.size().getInfo()
    lista = fc.toList(n)
    feicoes = []
    for ini in range(0, n, PAGINA):
        time.sleep(2)
        bloco = ee.List(lista.slice(ini, min(ini + PAGINA, n))).getInfo()
        for f in bloco:
            props = {k: v for k, v in f["properties"].items() if not k.startswith("system:")}
            props["geometry"] = shape(f["geometry"])
            feicoes.append(props)
        log.info("nível %d: %d/%d", nivel, len(feicoes), n)
    if len(feicoes) != n:
        raise RuntimeError(f"nível {nivel}: esperava {n} feições, vieram {len(feicoes)}")
    gdf = gpd.GeoDataFrame(feicoes, geometry="geometry", crs="EPSG:4326").sort_values("PFAF_ID")
    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.exists():
        destino.unlink()
    gdf.to_file(destino, driver="GPKG")
    meta = {
        "fonte": FONTE,
        "asset_earth_engine": ASSET.format(n=nivel),
        "pagina_catalogo": "https://developers.google.com/earth-engine/datasets/catalog/WWF_HydroSHEDS_v1_Basins_hybas_"
                           f"{nivel}",
        "licenca": LICENCA,
        "nivel_pfafstetter": nivel,
        "filtro": f"PFAF_ID de {cod3 * escala} a {cod3 * escala + escala - 1} (unidade de nível 3 = {cod3})",
        "n_feicoes": n,
        "crs": "EPSG:4326 (como na fonte)",
        "campos_de_area": "SUB_AREA e UP_AREA em km², calculados pela fonte",
        "tamanho_bytes": destino.stat().st_size,
        "sha256": sha256(destino),
        "data_acesso": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "script": "scripts/download/bacias_hydrobasins_gee.py",
        "nota_robots": "data.hydrosheds.org declara 'Disallow: /' para todo agente (robots.txt consultado em "
                       "2026-11-30); não contornado: leitura pelo catálogo do Earth Engine",
    }
    irmao.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log.info("nível %d: %s (%d feições, %d bytes)", nivel, destino.name, n, meta["tamanho_bytes"])
    return destino


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--lat", type=float, default=LAT_PADRAO)
    ap.add_argument("--lon", type=float, default=LON_PADRAO)
    ap.add_argument("--niveis", type=int, nargs="+", default=[4, 5, 6, 12])
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args(argv)
    ee = inicializar_ee()
    try:
        cod3 = codigo_nivel3(ee, a.lat, a.lon)
        log.info("unidade de nível 3 que contém o ponto: %d", cod3)
        for nivel in a.niveis:
            baixar_nivel(ee, nivel, cod3, a.forcar)
    except Exception as erro:
        raise SystemExit(_sanitizar(f"ERRO: {erro}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
