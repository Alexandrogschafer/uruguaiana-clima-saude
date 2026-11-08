"""
BR-DWGD (Brazilian Daily Weather Gridded Data, Xavier et al., UFES/UTexas),
versão 3.2.4, grade de 0,1°, 1961-2025. Licença CC BY 4.0.
Citação: Xavier, Scanlon, King & Alves (2022), Int. J. Climatol. 42(16),
8390-8404, https://doi.org/10.1002/joc.7731.

Vias de acesso conferidas em 2026-11-07:
- Google Drive público (pasta 11-qnvwojirAtaQxSE03N0_SUrbcsz44N, ligada no
  README do repositório github.com/AlexandreCandidoXavier/BR-DWGD):
    * pr_Tmax_Tmin_NetCDF_Files.zip — diário, Brasil inteiro, 7,2 GB, num
      zip único; o Drive não permite recorte no servidor;
    * BR-DWGD_monthly.zip — mensal, Brasil inteiro, 339 MB.
- Google Earth Engine (projects/ee-alexandrexavier/assets/BR-DWGD): permite
  recortar no servidor, mas exige conta e projeto GEE autenticados.

Este script usa a via possível sem conta: o zip MENSAL. Baixa, extrai só
pr, Tmax e Tmin, recorta uma janela em torno do município (limite de
config/area_estudo.geojson + margem) e apaga os NetCDF nacionais extraídos
(fica o zip, para idempotência; --apagar-zip remove também o zip). Depois
extrai:
  - a série do pixel que contém o centroide da área urbanizada (IBGE 2019);
  - a média municipal: média simples dos pixels cujo centro cai dentro do
    limite municipal.
A grade é regular em graus (WGS84); por isso a seleção de pixels usa o
polígono reprojetado para EPSG:4326, e não o contrário, para não reamostrar
o dado.

Saídas:
    data/raw/br_dwgd/BR-DWGD_monthly.zip
    data/raw/br_dwgd/recorte_{var}_1961_2025_monthly_v3.2.4.nc
    data/processed/clima_br-dwgd_1961-2025_mensal.csv   (+ .json)

Uso:
    python scripts/download/clima_br_dwgd.py --codigo-ibge 4322400
"""

import argparse
import json
import logging
import re
import sys
import zipfile
from datetime import datetime, timezone
from html import unescape
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import requests
import xarray as xr
from shapely.geometry import Point

RAIZ = Path(__file__).resolve().parents[2]
sys.path.append(str(RAIZ / "scripts" / "utils"))
from recorte_municipio import carregar_area_estudo  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("clima_br_dwgd")

ID_MENSAL = "15B0p-U0tBj8iIC24tOE33URcr9y1LpZ8"  # BR-DWGD_monthly.zip
URL_DRIVE = "https://drive.usercontent.google.com/download"
DIR_RAW = RAIZ / "data" / "raw" / "br_dwgd"
DIR_PROC = RAIZ / "data" / "processed"
ARQ_URBANO = RAIZ / "data" / "raw" / "vetor" / "areas-urbanizadas_ibge_2019_recorte-municipio.gpkg"
HEADERS = {"User-Agent": "uruguaiana-clima-saude/1.0 (pesquisa academica)"}
VARIAVEIS = ["pr", "Tmax", "Tmin"]
MARGEM_GRAUS = 0.2  # 2 pixels de folga em volta do município


def baixar_drive(file_id: str, destino: Path) -> None:
    """Download público do Drive; arquivos grandes passam por uma página de confirmação (form GET)."""
    s = requests.Session()
    s.headers.update(HEADERS)
    r = s.get(URL_DRIVE, params={"id": file_id, "export": "download"}, timeout=120, stream=True)
    if "html" in r.headers.get("content-type", ""):
        pagina = r.text
        form = re.search(r'<form[^>]+action="([^"]+)"(.*?)</form>', pagina, re.S)
        if not form:
            raise RuntimeError("página do Drive sem formulário de confirmação")
        params = dict(re.findall(r'name="([^"]+)" value="([^"]*)"', form.group(2)))
        r = s.get(unescape(form.group(1)), params=params, timeout=120, stream=True)
    r.raise_for_status()
    if "html" in r.headers.get("content-type", ""):
        raise RuntimeError("o Drive devolveu HTML em vez do arquivo (cota ou permissão)")
    tmp = destino.with_suffix(".parcial")
    with open(tmp, "wb") as f:
        for bloco in r.iter_content(8 << 20):
            f.write(bloco)
    tmp.replace(destino)
    logger.info("Baixado %s (%d bytes)", destino.name, destino.stat().st_size)


def recortar(zpath: Path, municipio_4326, forcar: bool) -> dict[str, Path]:
    minx, miny, maxx, maxy = municipio_4326.bounds
    saidas = {}
    with zipfile.ZipFile(zpath) as zf:
        for var in VARIAVEIS:
            destino = DIR_RAW / f"recorte_{var}_1961_2025_monthly_v3.2.4.nc"
            saidas[var] = destino
            if destino.exists() and not forcar:
                continue
            membro = next(n for n in zf.namelist() if Path(n).name.startswith(f"{var}_") and n.endswith(".nc"))
            nacional = Path(zf.extract(membro, DIR_RAW / "_tmp"))
            try:
                with xr.open_dataset(nacional) as ds:
                    lat = "latitude" if "latitude" in ds.coords else "lat"
                    lon = "longitude" if "longitude" in ds.coords else "lon"
                    asc = bool(ds[lat][0] < ds[lat][-1])
                    fatia_lat = slice(miny - MARGEM_GRAUS, maxy + MARGEM_GRAUS) if asc else \
                        slice(maxy + MARGEM_GRAUS, miny - MARGEM_GRAUS)
                    rec = ds.sel({lat: fatia_lat, lon: slice(minx - MARGEM_GRAUS, maxx + MARGEM_GRAUS)}).load()
                rec.to_netcdf(destino)
                logger.info("Recorte %s: %s", var, dict(rec.sizes))
            finally:
                nacional.unlink(missing_ok=True)  # nacional extraído não fica no disco
    return saidas


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--forcar", action="store_true")
    ap.add_argument("--apagar-zip", action="store_true", help="remove o zip nacional depois do recorte")
    a = ap.parse_args()
    DIR_RAW.mkdir(parents=True, exist_ok=True)

    area = carregar_area_estudo()
    if str(area["codarea"].iloc[0]) != a.codigo_ibge:
        sys.exit(f"area_estudo.geojson não é do município {a.codigo_ibge}")
    muni_4326 = area.to_crs("EPSG:4326").geometry.union_all()
    urb = gpd.read_file(ARQ_URBANO).to_crs("EPSG:31981").geometry.union_all()  # centroide em métrico
    centro_urb = gpd.GeoSeries([urb.centroid], crs="EPSG:31981").to_crs("EPSG:4326").iloc[0]

    zpath = DIR_RAW / "BR-DWGD_monthly.zip"
    precisa = a.forcar or any(not (DIR_RAW / f"recorte_{v}_1961_2025_monthly_v3.2.4.nc").exists() for v in VARIAVEIS)
    if precisa and not zpath.exists():
        baixar_drive(ID_MENSAL, zpath)
    recortes = recortar(zpath, muni_4326, a.forcar) if precisa else \
        {v: DIR_RAW / f"recorte_{v}_1961_2025_monthly_v3.2.4.nc" for v in VARIAVEIS}
    if a.apagar_zip and zpath.exists():
        zpath.unlink()

    series, info_pix = {}, {}
    for var, p in recortes.items():
        with xr.open_dataset(p) as ds:
            nome = [v for v in ds.data_vars if ds[v].ndim == 3][0]
            da = ds[nome]
            lat = "latitude" if "latitude" in da.coords else "lat"
            lon = "longitude" if "longitude" in da.coords else "lon"
            pix = da.sel({lat: centro_urb.y, lon: centro_urb.x}, method="nearest")
            la, lo = np.meshgrid(da[lat].values, da[lon].values, indexing="ij")
            dentro = np.array([[muni_4326.contains(Point(x, y)) for x, y in zip(lr, la_r)]
                               for lr, la_r in zip(lo, la)])
            mascara = xr.DataArray(dentro, dims=(lat, lon), coords={lat: da[lat], lon: da[lon]})
            media = da.where(mascara).mean(dim=(lat, lon))
            series[f"{var}_pixel_urbano"] = pix.to_series()
            series[f"{var}_media_municipal"] = media.to_series()
            info_pix[var] = {"variavel_nc": nome, "unidade": da.attrs.get("units"),
                             "pixel_urbano_centro": [float(pix[lon]), float(pix[lat])],
                             "n_pixels_municipio": int(dentro.sum())}
    df = pd.DataFrame(series)
    df.index = pd.to_datetime(df.index).to_period("M").to_timestamp()
    df.index.name = "mes"
    destino = DIR_PROC / "clima_br-dwgd_1961-2025_mensal.csv"
    df.round(3).to_csv(destino)
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    destino.with_suffix(".json").write_text(json.dumps({
        "fonte": "BR-DWGD v3.2.4 (Xavier et al., UFES/UTexas), produto mensal",
        "licenca": "CC BY 4.0", "doi_artigo": "10.1002/joc.7731",
        "url": f"https://drive.google.com/file/d/{ID_MENSAL}", "data_acesso": agora[:10],
        "data_processamento_utc": agora, "codigo_ibge": a.codigo_ibge, "resolucao": "0,1° (~10 km), mensal",
        "periodo": [str(df.index.min().date()), str(df.index.max().date())], "pixels": info_pix,
        "centroide_area_urbana_lonlat": [round(centro_urb.x, 5), round(centro_urb.y, 5)],
        "transformacao": "recorte da janela do município + 0,2°; pixel mais próximo do centroide da área "
                         "urbanizada IBGE 2019; média municipal = média simples dos pixels com centro dentro "
                         "do limite (seleção em EPSG:4326, a grade nativa)",
        "nao_baixado": "produto diário (pr_Tmax_Tmin_NetCDF_Files.zip, 7,2 GB, Brasil inteiro, sem recorte "
                       "no servidor) — o recorte diário exige baixar o zip nacional ou usar o GEE com conta",
        "script": "scripts/download/clima_br_dwgd.py",
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    logger.info("Gravado %s (%d meses)", destino.relative_to(RAIZ), len(df))
    print(df.describe().round(2).to_string())


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s", erro)
        sys.exit(1)
