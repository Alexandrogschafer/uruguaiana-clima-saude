"""
BR-DWGD diária (Xavier et al., UFES/UTexas) recortada no Google Earth Engine.

Coleção: projects/ee-alexandrexavier/assets/BR-DWGD (uma imagem por dia,
1961-01-01 a 2025-12-31, grade de 0,1° em EPSG:4326). O asset não declara o
número da versão; o período coincide com a v3.2.4 publicada no Drive (a
mesma do produto mensal, scripts/download/clima_br_dwgd.py). Licença CC BY 4.0.
Citação: Xavier, Scanlon, King & Alves (2022), Int. J. Climatol. 42(16),
8390-8404, https://doi.org/10.1002/joc.7731.

Método:
  - janela = limite de config/area_estudo.geojson (em EPSG:4326) + 0,2°;
  - por ano, ImageCollection.getRegion na projeção NATIVA do asset (crs +
    crsTransform lidos da própria imagem), de modo que o GEE devolve os
    valores dos pixels sem reamostrar; as coordenadas devolvidas são os
    centros dos pixels;
  - o bruto de cada ano (inteiros como armazenados) fica em
    data/raw/br_dwgd/gee_diario/brdwgd-gee_{ano}_janela.csv.gz;
  - escala/offset (BAND_*_MULT e BAND_*_ADD das propriedades da imagem)
    aplicados localmente;
  - séries: (a) pixel que contém o centroide da área urbanizada IBGE 2019
    (centroide calculado em EPSG:31981); (b) média simples dos pixels cujo
    centro cai dentro do limite municipal. Mesma regra do produto mensal.

A credencial do Earth Engine é a do usuário (~/.config/earthengine); o script
não a lê nem a registra, só chama ee.Initialize(project=...). O projeto do EE
vem da variável de ambiente EE_PROJECT (definida fora do repositório); sem
ela o script para antes de chamar o EE. O valor nunca é escrito em log, .json
nem mensagem de erro (mensagens do EE são sanitizadas). Não exporta
nada para Drive nem para assets: tudo vem direto por getRegion.

Saídas:
    data/raw/br_dwgd/gee_diario/brdwgd-gee_{ano}_janela.csv.gz
    data/processed/clima_br-dwgd_1961-2025_diario.csv   (+ .json)

Uso:
    export EE_PROJECT=...   # fora do repositório
    python scripts/download/clima_br_dwgd_diario_gee.py --codigo-ibge 4322400 [--forcar]
"""

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Point

RAIZ = Path(__file__).resolve().parents[2]
sys.path.append(str(RAIZ / "scripts" / "utils"))
from recorte_municipio import carregar_area_estudo  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("clima_br_dwgd_diario_gee")

COLECAO = "projects/ee-alexandrexavier/assets/BR-DWGD"
VERSAO = "3.2.4"
VARIAVEIS = ["pr", "Tmax", "Tmin"]
ANOS = range(1961, 2026)
MARGEM_GRAUS = 0.2  # 2 pixels de folga em volta do município
DIR_BRUTO = RAIZ / "data" / "raw" / "br_dwgd" / "gee_diario"
DIR_PROC = RAIZ / "data" / "processed"
ARQ_URBANO = RAIZ / "data" / "raw" / "vetor" / "areas-urbanizadas_ibge_2019_recorte-municipio.gpkg"
ARQ_ESCALA = DIR_BRUTO / "_escala_offset.json"
SAIDA = DIR_PROC / "clima_br-dwgd_1961-2025_diario.csv"


def projeto_ee() -> str:
    """Projeto do EE lido de EE_PROJECT; sem a variável, falha fechado (sem padrão embutido)."""
    projeto = os.environ.get("EE_PROJECT", "").strip()
    if not projeto:
        raise SystemExit("ERRO: variável de ambiente EE_PROJECT não definida. Defina-a fora do "
                         "repositório (ex.: export EE_PROJECT=...) e rode de novo.")
    return projeto


def _sanitizar(texto: str) -> str:
    """Remove o identificador do projeto do EE de qualquer mensagem antes de logar."""
    projeto = os.environ.get("EE_PROJECT", "").strip()
    return texto.replace(projeto, "<EE_PROJECT>") if projeto else texto


def arq_ano(ano: int) -> Path:
    return DIR_BRUTO / f"brdwgd-gee_{ano}_janela.csv.gz"


def baixar_ano(ee, colecao, ano: int, janela, proj: dict, tentativas: int = 4) -> pd.DataFrame:
    """Um bloco = um ano (≈ 180 pixels × 365 dias × 3 bandas, bem abaixo do limite do getRegion)."""
    ic = colecao.filterDate(f"{ano}-01-01", f"{ano + 1}-01-01")
    for k in range(tentativas):
        try:
            linhas = ic.getRegion(janela, crs=proj["crs"], crsTransform=proj["transform"]).getInfo()
            break
        except Exception as erro:  # erros transitórios do GEE (cota, timeout)
            if k == tentativas - 1:
                raise
            espera = 10 * (k + 1)
            logger.warning("ano %d: %s — nova tentativa em %ds", ano, _sanitizar(str(erro))[:200], espera)
            time.sleep(espera)
    df = pd.DataFrame(linhas[1:], columns=linhas[0])
    df["data"] = pd.to_datetime(df["time"], unit="ms").dt.date.astype(str)
    return df[["data", "longitude", "latitude", *VARIAVEIS]]


def escala_offset(ee, colecao) -> dict:
    """MULT/ADD por banda; confere que são constantes em toda a coleção."""
    saida = {}
    for v in VARIAVEIS:
        mult = colecao.aggregate_array(f"BAND_{v}_MULT").distinct().getInfo()
        add = colecao.aggregate_array(f"BAND_{v}_ADD").distinct().getInfo()
        unid = colecao.aggregate_array(f"BAND_{v}_UNIT").distinct().getInfo()
        if len(mult) != 1 or len(add) != 1:
            raise RuntimeError(f"escala/offset de {v} variam na coleção: {mult} {add}")
        saida[v] = {"mult": mult[0], "add": add[0], "unidade": unid}
    return saida


def ler_bruto(escala: dict) -> pd.DataFrame:
    """Junta os brutos anuais e aplica escala/offset (valor físico = int × MULT + ADD)."""
    partes = [pd.read_csv(arq_ano(a)) for a in ANOS]
    df = pd.concat(partes, ignore_index=True)
    for v in VARIAVEIS:
        df[v] = df[v] * escala[v]["mult"] + escala[v]["add"]
    # arredonda o centro do pixel (o GEE devolve floats com resíduo da escala 0,0999985°)
    df["longitude"] = df["longitude"].round(5)
    df["latitude"] = df["latitude"].round(5)
    return df


def pixels_da_janela(df: pd.DataFrame) -> pd.DataFrame:
    return df[["longitude", "latitude"]].drop_duplicates().reset_index(drop=True)


def pixel_que_contem(pix: pd.DataFrame, x: float, y: float) -> tuple[float, float]:
    """Numa grade regular, o pixel que contém o ponto é o de centro mais próximo."""
    i = ((pix["longitude"] - x) ** 2 + (pix["latitude"] - y) ** 2).idxmin()
    return float(pix.at[i, "longitude"]), float(pix.at[i, "latitude"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--forcar", action="store_true", help="rebaixa todos os anos do GEE")
    a = ap.parse_args()
    DIR_BRUTO.mkdir(parents=True, exist_ok=True)

    area = carregar_area_estudo()
    if str(area["codarea"].iloc[0]) != a.codigo_ibge:
        sys.exit(f"area_estudo.geojson não é do município {a.codigo_ibge}")
    # A grade é regular em graus (WGS84): o polígono vai para EPSG:4326, e não o
    # contrário, para não reamostrar o dado.
    muni_4326 = area.to_crs("EPSG:4326").geometry.union_all()
    urb = gpd.read_file(ARQ_URBANO).to_crs("EPSG:31981").geometry.union_all()  # centroide em métrico
    centro_urb = gpd.GeoSeries([urb.centroid], crs="EPSG:31981").to_crs("EPSG:4326").iloc[0]

    faltam = [ano for ano in ANOS if a.forcar or not arq_ano(ano).exists()]
    if faltam or not ARQ_ESCALA.exists():
        projeto = projeto_ee()  # antes do import: sem EE_PROJECT, nem chega ao EE
        import ee  # só importa (e autentica) se houver algo a baixar
        ee.Initialize(project=projeto)
        colecao = ee.ImageCollection(COLECAO).select(VARIAVEIS)
        proj = colecao.first().projection().getInfo()
        minx, miny, maxx, maxy = muni_4326.bounds
        janela = ee.Geometry.Rectangle([minx - MARGEM_GRAUS, miny - MARGEM_GRAUS,
                                        maxx + MARGEM_GRAUS, maxy + MARGEM_GRAUS], None, False)
        if a.forcar or not ARQ_ESCALA.exists():
            info_asset = ee.data.getAsset(COLECAO)
            ARQ_ESCALA.write_text(json.dumps({
                "escala_offset": escala_offset(ee, colecao), "projecao_nativa": proj,
                "n_imagens": colecao.size().getInfo(),
                "asset_updateTime": info_asset.get("updateTime"),
                "asset_periodo": [info_asset.get("startTime"), info_asset.get("endTime")],
                "janela_lonlat": [minx - MARGEM_GRAUS, miny - MARGEM_GRAUS, maxx + MARGEM_GRAUS, maxy + MARGEM_GRAUS],
                "data_acesso": datetime.now(timezone.utc).date().isoformat(),
            }, indent=2), encoding="utf-8")
        for ano in faltam:
            t0 = time.time()
            df = baixar_ano(ee, colecao, ano, janela, proj)
            df.to_csv(arq_ano(ano), index=False)
            logger.info("GEE %d: %d linhas, %d dias, %.1fs, %d bytes (%s)", ano, len(df), df["data"].nunique(),
                        time.time() - t0, arq_ano(ano).stat().st_size, COLECAO)
    else:
        logger.info("brutos anuais já existem em %s (use --forcar para rebaixar)", DIR_BRUTO.relative_to(RAIZ))

    meta_gee = json.loads(ARQ_ESCALA.read_text(encoding="utf-8"))
    bruto = ler_bruto(meta_gee["escala_offset"])
    pix = pixels_da_janela(bruto)
    dentro = pix.apply(lambda r: muni_4326.contains(Point(r["longitude"], r["latitude"])), axis=1)
    pix_urb = pixel_que_contem(pix, centro_urb.x, centro_urb.y)
    chave = list(zip(bruto["longitude"], bruto["latitude"]))
    set_dentro = set(zip(pix.loc[dentro, "longitude"], pix.loc[dentro, "latitude"]))
    bruto["dentro"] = [c in set_dentro for c in chave]
    bruto["urbano"] = (bruto["longitude"] == pix_urb[0]) & (bruto["latitude"] == pix_urb[1])

    urb_s = bruto[bruto["urbano"]].set_index("data")[VARIAVEIS].add_suffix("_pixel_urbano")
    gm = bruto[bruto["dentro"]].groupby("data")
    med_s = gm[VARIAVEIS].mean().add_suffix("_media_municipal")
    n_val = gm["Tmax"].count().rename("n_pixels_validos_media")
    df = pd.concat([urb_s, med_s, n_val], axis=1).sort_index()
    df.index.name = "data"
    datas = pd.date_range("1961-01-01", "2025-12-31", freq="D").strftime("%Y-%m-%d")
    faltando = sorted(set(datas) - set(df.index))
    if faltando:
        logger.warning("%d dias ausentes no bruto (ex.: %s)", len(faltando), faltando[:5])
    df.round(3).to_csv(SAIDA)

    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    SAIDA.with_suffix(".json").write_text(json.dumps({
        "fonte": "BR-DWGD (Brazilian Daily Weather Gridded Data, Xavier et al., UFES/UTexas), produto diário",
        "colecao_gee": COLECAO,
        "versao": VERSAO,
        "nota_versao": "o asset do GEE não traz número de versão; o período 1961-01-01 a 2025-12-31 coincide "
                       "com a v3.2.4 do Drive (mesma versão do produto mensal)",
        "asset_updateTime": meta_gee.get("asset_updateTime"),
        "n_imagens_colecao": meta_gee.get("n_imagens"),
        "licenca": "CC BY 4.0", "referencia": "Xavier et al. (2022), Int. J. Climatol. 42(16):8390-8404",
        "doi_artigo": "10.1002/joc.7731",
        "data_acesso": meta_gee.get("data_acesso"), "data_processamento_utc": agora,
        "codigo_ibge": a.codigo_ibge, "resolucao": "0,1° (~11 km), diário",
        "periodo": [df.index.min(), df.index.max()], "n_dias": int(len(df)), "dias_ausentes": len(faltando),
        "escala_offset": meta_gee["escala_offset"], "projecao_nativa": meta_gee["projecao_nativa"],
        "metodo_recorte": {
            "acesso": "ee.ImageCollection.getRegion por ano civil, na projeção nativa do asset (sem reamostragem), "
                      "janela = bbox do limite municipal + 0,2°; sem exportação para Drive/asset",
            "pixel_urbano": "pixel que contém o centroide da área urbanizada IBGE 2019 (centroide em EPSG:31981, "
                            "levado a EPSG:4326)",
            "pixel_urbano_centro_lonlat": list(pix_urb),
            "centroide_area_urbana_lonlat": [round(centro_urb.x, 5), round(centro_urb.y, 5)],
            "media_municipal": "média simples dos pixels cujo centro cai dentro de config/area_estudo.geojson "
                               "(teste feito em EPSG:4326, a grade nativa); pixels mascarados no dia são ignorados",
            "n_pixels_municipio": int(dentro.sum()),
            "n_pixels_janela": int(len(pix)),
        },
        "colunas": {
            "{var}_pixel_urbano": "pr (mm/dia), Tmax e Tmin (°C) do pixel urbano",
            "{var}_media_municipal": "idem, média municipal",
            "n_pixels_validos_media": "pixels com Tmax válido entrando na média do dia",
        },
        "bruto": "data/raw/br_dwgd/gee_diario/brdwgd-gee_{ano}_janela.csv.gz (inteiros como armazenados)",
        "script": "scripts/download/clima_br_dwgd_diario_gee.py",
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    logger.info("Gravado %s (%d dias, %d pixels no município, pixel urbano %s)",
                SAIDA.relative_to(RAIZ), len(df), int(dentro.sum()), pix_urb)
    print(df.describe().round(2).to_string())


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s: %s", type(erro).__name__, _sanitizar(str(erro)))
        sys.exit(1)
