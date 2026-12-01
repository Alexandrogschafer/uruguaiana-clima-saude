"""
GHSL — superfície construída (GHS-BUILT-S, R2023A, época 2018, 10 m), recorte de
uma janela que cobre a sede do município E o outro lado da fronteira, lido do
catálogo do Google Earth Engine. Lote 140.

Para que serve: comparar áreas urbanas dos dois lados de uma fronteira com o
MESMO método. As fontes brasileiras (IBGE, áreas urbanizadas) param no limite;
o GHSL é global e classifica as duas margens com o mesmo algoritmo (Sentinel-2,
2018), então a comparação na figura não depende do país.

Saída (com .json irmão), na projeção nativa da fonte:

    data/raw/raster/superficie-construida_ghsl-r2023a_2018_10m_<codigo-ibge>-fronteira.tif

Decisões
--------
- Por que Earth Engine: o servidor de arquivos do JRC (jeodpp.jrc.ec.europa.eu)
  não respondeu em 2026-12-01 (tempo esgotado em listagem e em pedido direto de
  ladrilho, por curl e por requests; robots.txt inexistente, 404). O mesmo
  produto está no catálogo do EE como JRC/GHSL/P2023A/GHS_BUILT_S_10m.
- Época: 2018 é a única época do GHS-BUILT-S a 10 m (as demais, 1975–2030,
  são a 100 m). Faixa: built_surface, m² construídos por célula de 10 m × 10 m
  (0 a 100).
- Projeção: a nativa (Mollweide, ESRI:54009) com a grade da fonte (mesma
  origem e célula do asset): nada é reamostrado aqui. O EE recusa gravar
  GeoTIFF nessa Mollweide (HTTP 400), então os pixels vêm como matriz NumPy
  (computePixels) e o GeoTIFF é gravado localmente com a mesma grade. A reprojeção para
  EPSG:31981 fica para quem usa (o roteiro da figura).
- Janela: a sede do município (maior polígono das Áreas Urbanizadas do IBGE
  2019, só para enquadrar) ampliada em --margem-km para todos os lados, em
  EPSG:31981, convertida para graus. Com --bbox a janela é dada à mão.
- Projeto do EE: lido de EE_PROJECT (fora do repositório). O valor nunca vai
  para log, .json ou relatório.
- Idempotência: se o .tif e o .json existem e o sha256 confere, não pede de
  novo (--forcar pede).

Uso:
    export EE_PROJECT=...   # fora do repositório
    python scripts/download/superficie-construida_ghsl_gee.py --codigo-ibge 4322400
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd

RAIZ = Path(__file__).resolve().parents[2]
PASTA = RAIZ / "data" / "raw" / "raster"
URB = RAIZ / "data" / "raw" / "vetor" / "areas-urbanizadas_ibge_2019_recorte-municipio.gpkg"
ASSET = "JRC/GHSL/P2023A/GHS_BUILT_S_10m"
EPOCA = "2018"
FAIXA = "built_surface"
FONTE = ("European Commission, Joint Research Centre (JRC) — GHSL Data Package 2023, GHS-BUILT-S R2023A, "
         "época 2018, 10 m; cópia do catálogo do Google Earth Engine")
CITACAO = ("Pesaresi, M.; Politis, P. (2023): GHS-BUILT-S R2023A — GHS built-up surface grid, derived from Sentinel2 "
           "composite and Landsat, multitemporal (1975-2030). European Commission, Joint Research Centre (JRC). "
           "doi:10.2905/9F06F36F-4B11-47EC-ABB0-4F8B7B1D72EA")
LICENCA = "CC BY 4.0 (dados do GHSL, Comissão Europeia/JRC; reutilização com atribuição)"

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


def janela_padrao(codigo_ibge: str, margem_km: float) -> list[float]:
    """bbox (lon0, lat0, lon1, lat1) da sede ampliada; a ampliação é feita em metros (EPSG:31981)."""
    if not URB.exists():
        raise SystemExit(f"ERRO: {URB.name} ausente (usado só para enquadrar a sede); use --bbox")
    urb = gpd.read_file(URB).to_crs("EPSG:31981").explode(index_parts=False)
    if "CD_MUN" in urb.columns:  # o recorte é do município, mas confere se a coluna existir
        urb = urb[urb["CD_MUN"].astype(str).str[:7] == codigo_ibge]
    sede = urb.loc[[urb.area.idxmax()]]
    caixa = sede.envelope.buffer(margem_km * 1000, join_style="mitre")
    return [round(v, 5) for v in caixa.to_crs("EPSG:4326").total_bounds.tolist()]


def pixels_grade_nativa(ee, img, proj: dict, bbox: list[float]):
    """Pixels da janela na grade nativa do asset (mesma origem e célula): nada é reamostrado.

    O Earth Engine não grava GeoTIFF nessa Mollweide (HTTP 400, "Unable to write GeoTIFFs in projection"), então
    os pixels vêm como matriz NumPy (computePixels) e o GeoTIFF é gravado aqui, com a mesma grade.
    """
    import numpy as np
    from pyproj import Transformer
    from rasterio.transform import Affine
    a, _, x0g, _, e, y0g = proj["transform"]  # [10, 0, origem_x, 0, -10, origem_y]
    t = Transformer.from_crs("EPSG:4326", "ESRI:54009", always_xy=True)
    lons = np.linspace(bbox[0], bbox[2], 50)
    lats = np.linspace(bbox[1], bbox[3], 50)
    xs, ys = [], []
    for lo in lons:  # contorno adensado: a Mollweide curva os meridianos
        for la in (bbox[1], bbox[3]):
            x, y = t.transform(lo, la); xs.append(x); ys.append(y)
    for la in lats:
        for lo in (bbox[0], bbox[2]):
            x, y = t.transform(lo, la); xs.append(x); ys.append(y)
    c0 = int(np.floor((min(xs) - x0g) / a)); c1 = int(np.ceil((max(xs) - x0g) / a))
    r0 = int(np.floor((max(ys) - y0g) / e)); r1 = int(np.ceil((min(ys) - y0g) / e))
    largura, altura = c1 - c0, r1 - r0
    if largura * altura > 30_000_000:
        raise RuntimeError(f"janela grande demais ({largura} x {altura} px)")
    tx, ty = x0g + c0 * a, y0g + r0 * e
    arr = ee.data.computePixels({
        "expression": img, "fileFormat": "NUMPY_NDARRAY",
        "grid": {"dimensions": {"width": largura, "height": altura},
                 "affineTransform": {"scaleX": a, "shearX": 0, "translateX": tx,
                                     "shearY": 0, "scaleY": e, "translateY": ty},
                 "crsWkt": proj["wkt"]},
    })
    arr = np.asarray(arr[FAIXA] if arr.dtype.names else arr)
    return arr, Affine(a, 0, tx, 0, e, ty)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--margem-km", type=float, default=9.0)  # 5 km cortava o norte de Paso de los Libres
    ap.add_argument("--bbox", type=float, nargs=4, metavar=("LON0", "LAT0", "LON1", "LAT1"))
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args(argv)

    destino = PASTA / f"superficie-construida_ghsl-r2023a_{EPOCA}_10m_{a.codigo_ibge}-fronteira.tif"
    irmao = destino.with_suffix(".json")
    if destino.exists() and irmao.exists() and not a.forcar:
        meta = json.loads(irmao.read_text(encoding="utf-8"))
        if meta.get("sha256") == sha256(destino):
            log.info("já em disco e confere: %s (%d bytes)", destino.name, destino.stat().st_size)
            return 0

    bbox = a.bbox or janela_padrao(a.codigo_ibge, a.margem_km)
    ee = inicializar_ee()
    try:
        img = ee.ImageCollection(ASSET).filter(ee.Filter.eq("system:index", EPOCA)).first().select(FAIXA)
        proj = img.projection().getInfo()
        arr, transform = pixels_grade_nativa(ee, img, proj, bbox)
    except Exception as erro:
        raise SystemExit(_sanitizar(f"ERRO no pedido ao Earth Engine: {erro}"))
    PASTA.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".tif.tmp")
    import rasterio
    with rasterio.open(tmp, "w", driver="GTiff", width=arr.shape[1], height=arr.shape[0], count=1, dtype=arr.dtype,
                       crs="ESRI:54009", transform=transform, compress="deflate") as dst:
        dst.write(arr, 1)
    tmp.replace(destino)

    import rasterio
    with rasterio.open(destino) as src:
        arr = src.read(1)
        info = {"largura_px": src.width, "altura_px": src.height, "tamanho_celula_m": list(src.res),
                "nodata": src.nodata, "dtype": str(arr.dtype)}
    meta = {
        "fonte": FONTE,
        "produto": "GHS-BUILT-S (superfície construída), GHSL Data Package 2023 (R2023A)",
        "versao": "R2023A (V1-0)",
        "epoca": EPOCA,
        "faixa": FAIXA + " (m² construídos por célula de 10 m × 10 m, 0 a 100)",
        "asset_earth_engine": ASSET,
        "pagina_catalogo": "https://developers.google.com/earth-engine/datasets/catalog/JRC_GHSL_P2023A_GHS_BUILT_S_10m",
        "citacao": CITACAO,
        "licenca": LICENCA,
        "codigo_ibge": a.codigo_ibge,
        "janela_lonlat": bbox,
        "janela_origem": ("--bbox" if a.bbox else
                          f"sede (maior polígono de Áreas Urbanizadas IBGE 2019) + {a.margem_km} km, em EPSG:31981"),
        "crs": "Mollweide (ESRI:54009), grade nativa do asset; sem reamostragem",
        **info,
        "celulas_com_construcao": int((arr > 0).sum()),
        "tamanho_bytes": destino.stat().st_size,
        "sha256": sha256(destino),
        "data_acesso": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "script": "scripts/download/superficie-construida_ghsl_gee.py",
        "nota_acesso": ("jeodpp.jrc.ec.europa.eu (servidor de arquivos do JRC) sem resposta em 2026-12-01 (tempo "
                        "esgotado por curl e requests; robots.txt inexistente); lido pelo catálogo do Earth Engine"),
        "metodo_igual_nos_dois_paises": True,
    }
    irmao.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log.info("gravado %s (%d bytes, %d x %d px)", destino.name, meta["tamanho_bytes"], info["largura_px"],
             info["altura_px"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
