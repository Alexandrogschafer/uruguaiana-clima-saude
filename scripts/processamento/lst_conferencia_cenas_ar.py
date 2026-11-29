"""Conferência das cenas de LST de verão contra a temperatura do ar, a chuva e o próprio produto (rodada A30).

Pergunta: a cena de 23/01/2016 (mediana da LST da terra na janela urbana de 48,5 °C, contra ~40–42 °C nas outras cenas
do livro) é um dia excepcionalmente quente ou um problema da imagem?

Para cada uma das cenas de verão já processadas (data/processed/lst/lst_landsat-landsat{8,9}-c2l2_{data}_30m.tif):
  - LST da terra na janela da área urbana mapeada pelo SGB (TB36), sem a água do OpenStreetMap (TB09): o mesmo recorte e a
    mesma máscara da figura 11.2;
  - ar do dia: Tmax e Tmin da BR-DWGD diária no pixel urbano (até 2025-12-31) e da estação A809 (dia civil local, >= 20 h);
    ar, umidade e vento da A809 na hora da passagem (média das leituras de 13 e 14 UTC; passagem às ~13h43 UTC);
  - chuva acumulada nos 7, 15 e 30 dias anteriores (D-1 para trás; BR-DWGD e A809) e SPI-3 do mês (BR-DWGD; MERGE depois de 2025);
  - LST diurna MODIS (MOD11A1/MYD11A1, pixel de 1 km no centro urbano), conferência independente do mesmo dia;
  - produto Landsat C2 L2: QA_PIXEL na janela (nuvem, sombra, cirro), e as bandas auxiliares da temperatura de superfície
    (ST_QA = incerteza, ST_EMIS, ST_EMSD, ST_ATRAN = transmitância, ST_CDIST = distância à nuvem) e campos do MTL,
    lidos por janela no Planetary Computer, levados à grade da LST e resumidos na mesma máscara de terra.
Saídas em data/processed/lst/ (CSV + .md + .json). A leitura remota fica em cache (--sem-rede usa só o cache).
Uso: .venv/bin/python scripts/processamento/lst_conferencia_cenas_ar.py [--sem-rede]
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import geometry_mask
from rasterio.transform import array_bounds
from rasterio.warp import Resampling, reproject, transform_bounds
from rasterio.windows import Window, from_bounds

RAIZ = Path(__file__).resolve().parents[2]
for p in ("utils", "download", "exploracao", "processamento"):
    sys.path.insert(0, str(RAIZ / "scripts" / p))
from recorte_municipio import carregar_area_estudo  # noqa: E402
import conferencia  # noqa: E402  (lote 102: o .json não apaga a conferência do responsável)
import baixar_estacoes_inmet as a11  # noqa: E402  (leitor e regras da rodada A11)
import lst_levantamento as lev  # noqa: E402  (token e abertura dos COGs do Planetary Computer)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("lst_conferencia_cenas_ar")

CRS = "EPSG:31981"  # SIRGAS 2000 / UTM 21S: grade da LST (30 m) e máscaras
SCRIPT = "scripts/processamento/lst_conferencia_cenas_ar.py"
P = RAIZ / "data" / "processed"
LST = P / "lst"
ARQ_CENAS = LST / "cenas-selecionadas_landsat-c2l2_verao-2013-2026.csv"
ARQ_JANELA = P / "agua_observada_sentinel_area_urbana" / "area-urbana_sgb_2023_retangulo.gpkg"
ARQ_AGUA = RAIZ / "data" / "raw" / "vetor" / "hidrografia-area-agua_osm_atual_vetorial.gpkg"
ARQ_BRDWGD = P / "clima_br-dwgd_1961-2025_diario.csv"
ARQ_SPI = P / "spi_br-dwgd-merge_1961-2026_mensal.csv"
ARQ_MODIS = RAIZ / "data" / "raw" / "modis" / "lst-diaria_modis-11a1-061_2015-2026_1km-janela3x3.csv"
PARQUET_A809 = RAIZ / "data" / "raw" / "clima_inmet_historico-completo_horario.parquet"
DIR_A11 = RAIZ / "data" / "raw" / "inmet" / "horario"
ARQ_2026 = RAIZ / "data" / "raw" / "clima_inmet-a809_2026-parcial_horario.csv"
CACHE_AUX = LST / "conferencia-produto-st_landsat-c2l2_verao-2013-2026_cena.csv"
SAIDA = LST / "conferencia-lst-x-ar_landsat-brdwgd-a809_verao-2013-2026_cena"
STAC_ITEM = "https://planetarycomputer.microsoft.com/api/stac/v1/collections/landsat-c2-l2/items/{}"
ALVO = "2016-01-23"
COMPARAR = ("2022-01-07", "2026-01-02")  # as outras cenas da figura 11.2
# bandas auxiliares do produto de temperatura de superfície (Landsat C2 L2): ativo STAC -> (nome, escala, unidade)
AUX = {"qa": ("st_qa_incerteza_k", 0.01, "K"), "emis": ("st_emis", 0.0001, ""), "emsd": ("st_emsd", 0.0001, ""),
       "atran": ("st_atran", 0.0001, ""), "cdist": ("st_cdist_km", 0.01, "km")}
MTL_CAMPOS = ("DATE_PRODUCT_GENERATED", "PROCESSING_SOFTWARE_VERSION", "DATA_SOURCE_REANALYSIS", "DATA_SOURCE_ELEVATION",
              "TIRS_STRAY_LIGHT_CORRECTION_SOURCE", "TIRS_SSM_MODEL", "TIRS_SSM_POSITION_STATUS", "TRUNCATION_OLI")
MIN_HORAS = a11.MIN_HORAS_DEFAULT


# ---------------------------------------------------------------- máscara e LST
def mascara_terra(perfil) -> np.ndarray:
    """Terra na janela do SGB, fora da água do OSM e dentro do município (a LST só foi calculada no lado brasileiro)."""
    jan = gpd.read_file(ARQ_JANELA).to_crs(CRS)
    agua = gpd.clip(gpd.read_file(ARQ_AGUA).to_crs(CRS), jan.buffer(500))
    mun = carregar_area_estudo().to_crs(CRS)
    sh, tr = (perfil["height"], perfil["width"]), perfil["transform"]
    dentro = ~geometry_mask(jan.geometry, out_shape=sh, transform=tr) & ~geometry_mask(mun.geometry, out_shape=sh, transform=tr)
    return dentro & geometry_mask(agua.geometry, out_shape=sh, transform=tr)


def arq_lst(plat: str, data: str) -> Path:
    return LST / f"lst_landsat-{plat.replace('-', '')}-c2l2_{data}_30m.tif"


def resumo_lst(arq: Path, terra: np.ndarray) -> dict:
    with rasterio.open(arq) as s:
        a = s.read(1)
    v = a[terra & np.isfinite(a)]
    return {"lst_mediana_terra_c": float(np.median(v)), "lst_p5_c": float(np.percentile(v, 5)), "lst_p95_c": float(np.percentile(v, 95)),
            "fracao_terra_com_lst_pct": 100 * v.size / terra.sum()}


def resumo_qa_pixel(plat: str, data: str, perfil, terra: np.ndarray) -> dict:
    """Bits do QA_PIXEL (C2): 1 nuvem dilatada, 2 cirro, 3 nuvem, 4 sombra de nuvem; porcentagem sobre a terra da janela."""
    arq = RAIZ / "data" / "raw" / "raster" / "lst_landsat" / f"landsat-recorte-qa-pixel_{plat.replace('-', '')}-c2l2_{data}_30m.tif"
    if not arq.exists():
        return {}
    with rasterio.open(arq) as src:
        q = np.zeros((perfil["height"], perfil["width"]), dtype="uint16")
        reproject(rasterio.band(src, 1), q, dst_transform=perfil["transform"], dst_crs=CRS, resampling=Resampling.nearest,
                  src_nodata=src.nodata, dst_nodata=1)  # 1 = preenchimento (fora da cena)
    q = q[terra]
    return {f"qa_{n}_pct": 100 * float(((q >> b) & 1).mean()) for n, b in (("nuvem_dilatada", 1), ("cirro", 2), ("nuvem", 3), ("sombra", 4))}


# ---------------------------------------------------------------- produto ST remoto (com cache)
def aux_remoto(cena: str, perfil, terra: np.ndarray) -> dict:
    it = lev.pedir("GET", STAC_ITEM.format(cena), timeout=60).json()
    out = {"id": cena}
    for ativo, (nome, esc, _u) in AUX.items():
        href = it["assets"][ativo]["href"]

        def ler(href=href):
            with lev.abrir(href) as src:
                b = transform_bounds(CRS, src.crs, *array_bounds(perfil["height"], perfil["width"], perfil["transform"]))  # (oeste, sul, leste, norte)
                jan = from_bounds(*b, transform=src.transform).round_offsets().round_lengths().intersection(Window(0, 0, src.width, src.height))
                d = src.read(1, window=jan)
                dst = np.full((perfil["height"], perfil["width"]), -9999, dtype="float64")
                reproject(d, dst, src_transform=src.window_transform(jan), src_crs=src.crs, src_nodata=-9999 if src.nodata is None else src.nodata,
                          dst_transform=perfil["transform"], dst_crs=CRS, dst_nodata=-9999, resampling=Resampling.nearest)
                return dst
        d = lev.com_tentativas(ler)
        v = d[terra & (d != -9999)] * esc
        out[f"{nome}_mediana"] = float(np.median(v)) if v.size else np.nan
        if ativo == "qa":
            out[f"{nome}_p95"] = float(np.percentile(v, 95)) if v.size else np.nan
        if ativo == "cdist":
            out[f"{nome}_min"] = float(v.min()) if v.size else np.nan
    # MTL: o mtl.json falta no armazenamento de parte das cenas (BlobNotFound, A30); tenta o .txt e o .xml
    import re
    mtl, fonte_mtl = {}, ""
    for ativo in ("mtl.json", "mtl.txt", "mtl.xml"):
        if ativo not in it["assets"]:
            continue
        href_mtl = it["assets"][ativo]["href"]
        r = lev.pedir("GET", f"{href_mtl}?{lev.token_href(href_mtl)}", timeout=60)
        if r.status_code != 200:
            continue
        if ativo == "mtl.json":
            mtl = r.json()
        else:  # "CHAVE = valor" (txt) ou <CHAVE>valor</CHAVE> (xml)
            padrao = r"^\s*([A-Z0-9_]+)\s*=\s*\"?([^\"\n]*)\"?\s*$" if ativo == "mtl.txt" else r"<([A-Z0-9_]+)>([^<]*)</\1>"
            mtl = {k: v.strip() for k, v in re.findall(padrao, r.text, flags=re.M)}
        fonte_mtl = ativo
        break
    out["mtl_arquivo"] = fonte_mtl or "indisponível"

    def achar(d, chave):
        if isinstance(d, dict):
            for k, v in d.items():
                if k == chave:
                    return v
                r_ = achar(v, chave)
                if r_ is not None:
                    return r_
        return None
    for c in MTL_CAMPOS:
        out[f"mtl_{c.lower()}"] = achar(mtl, c)
    return out


# ---------------------------------------------------------------- ar e chuva
def a809_horario() -> pd.DataFrame:
    cols = ["datetime_utc", "temp_max_c", "temp_min_c", "temp_ar_c", "umidade_pct", "vento_velocidade_ms", "precipitacao_mm"]
    p = pd.read_parquet(PARQUET_A809)
    p = p[(p["codigo_estacao"] == "A809") & (p["datetime_utc"].dt.year <= 2023)][cols]
    partes = [p]
    for ano in (2024, 2025, 2026):
        arq = DIR_A11 / f"A809_{ano}.csv"
        if not arq.exists():
            continue
        df = pd.read_csv(arq, sep=";", decimal=",", encoding="latin1", skiprows=8, header=0)
        df = df.iloc[:, : len(a11.COLUNAS_RENOMEADAS)].copy()
        df.columns = a11.COLUNAS_RENOMEADAS
        for c in a11.COLUNAS_NUMERICAS:
            df[c] = pd.to_numeric(df[c], errors="coerce").replace(-9999, np.nan)
        df["datetime_utc"] = a11._normalizar_data_hora(df)
        partes.append(df[cols])
    h = pd.concat(partes, ignore_index=True).dropna(subset=["datetime_utc"])
    h["datetime_utc"] = pd.to_datetime(h["datetime_utc"], utc=True)
    for c in ("temp_max_c", "temp_min_c", "temp_ar_c"):
        h.loc[~h[c].between(-15, 50), c] = np.nan  # faixa da rodada A11
    h.loc[~h["precipitacao_mm"].between(0, 200), "precipitacao_mm"] = np.nan
    return h.drop_duplicates("datetime_utc").sort_values("datetime_utc").set_index("datetime_utc")


def a809_diario(h: pd.DataFrame) -> pd.DataFrame:
    dia = (h.index + pd.Timedelta(hours=a11.FUSO_LOCAL_H)).tz_localize(None).normalize()
    g = h.groupby(dia).agg(tmax=("temp_max_c", "max"), n_tmax=("temp_max_c", "count"), tmin=("temp_min_c", "min"),
                           n_tmin=("temp_min_c", "count"), pr=("precipitacao_mm", "sum"), n_pr=("precipitacao_mm", "count"))
    for v, n in (("tmax", "n_tmax"), ("tmin", "n_tmin"), ("pr", "n_pr")):
        g.loc[g[n] < MIN_HORAS, v] = np.nan
    return g


def acumulado(serie: pd.Series, dia: pd.Timestamp, n: int) -> float:
    """Soma dos n dias anteriores (D-n a D-1); vazio se faltar algum dia."""
    s = serie.reindex(pd.date_range(dia - pd.Timedelta(days=n), dia - pd.Timedelta(days=1)))
    return float(s.sum()) if s.notna().all() else np.nan


# ---------------------------------------------------------------- principal
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sem-rede", action="store_true", help="usa só o cache das bandas auxiliares e do MTL")
    a = ap.parse_args()
    sel = pd.read_csv(ARQ_CENAS)
    sel["arq"] = [arq_lst(p_, d_) for p_, d_ in zip(sel.plataforma, sel.data)]
    cen = sel[[x.exists() for x in sel.arq]].sort_values("data").reset_index(drop=True)
    logger.info("cenas com LST processada: %d (de %d inventariadas)", len(cen), len(sel))
    with rasterio.open(cen.arq.iloc[0]) as s:
        perfil = s.profile
    terra = mascara_terra(perfil)

    linhas = [{"data": r.data, "plataforma": r.plataforma, "id": r.id, "conjunto_principal": bool(r.conjunto_principal),
               "cota_rio_cm": r.cota_rio_cm, "frac_limpa_aoi": r.frac_limpa_aoi, **resumo_lst(r.arq, terra),
               **resumo_qa_pixel(r.plataforma, r.data, perfil, terra)} for r in cen.itertuples()]
    t = pd.DataFrame(linhas)

    # produto ST remoto, com cache por cena
    cache = pd.read_csv(CACHE_AUX) if CACHE_AUX.exists() else pd.DataFrame(columns=["id"])
    faltam = [c for c in t.id if c not in set(cache.id)]
    if faltam and not a.sem_rede:
        novos = []
        for i, c in enumerate(faltam, 1):
            try:
                novos.append(aux_remoto(c, perfil, terra))
                logger.info("produto ST %d/%d: %s", i, len(faltam), c)
            except Exception as e:  # noqa: BLE001  (a mensagem já vem sem token)
                logger.warning("produto ST de %s não lido: %s", c, lev.sem_token(str(e))[:200])
        if novos:
            cache = pd.concat([cache, pd.DataFrame(novos)], ignore_index=True)
            cache.to_csv(CACHE_AUX, index=False)
            CACHE_AUX.with_suffix(".csv.json").write_text(json.dumps({
                "produto": CACHE_AUX.name, "data_processamento": datetime.now(timezone.utc).isoformat(timespec="seconds"), "crs": CRS,
                "script": SCRIPT, "fonte": "USGS Landsat Collection 2 Level-2 via Microsoft Planetary Computer (coleção landsat-c2-l2): bandas ST_QA, "
                "ST_EMIS, ST_EMSD, ST_ATRAN, ST_CDIST e MTL de cada cena", "transformacao": "janela do COG reprojetada (vizinho mais próximo) para a "
                "grade de 30 m da LST em EPSG:31981; estatísticas sobre a terra da janela do SGB, sem a água do OSM; fatores: ST_QA e ST_CDIST × 0,01; "
                "ST_EMIS, ST_EMSD e ST_ATRAN × 0,0001", "licenca": "dados Landsat do USGS, domínio público"}, ensure_ascii=False, indent=2), encoding="utf-8")
    elif faltam:
        logger.warning("%d cenas sem produto ST no cache (--sem-rede)", len(faltam))
    t = t.merge(cache, on="id", how="left")

    # ar, chuva, SPI, MODIS
    b = pd.read_csv(ARQ_BRDWGD, parse_dates=["data"]).set_index("data")
    h = a809_horario()
    d = a809_diario(h)
    spi = pd.read_csv(ARQ_SPI)
    spi3 = spi[spi.escala_meses == 3].pivot(index="mes", columns="fonte", values="spi")
    mod = pd.read_csv(ARQ_MODIS, parse_dates=["data"])
    mod = mod.pivot_table(index="data", columns="plataforma", values="lst_dia_centro_c")
    extra = []
    for r in t.itertuples():
        dia = pd.Timestamp(r.data)
        e = {"data": r.data}
        e["tmax_brdwgd_c"] = b["Tmax_pixel_urbano"].get(dia, np.nan)
        e["tmin_brdwgd_c"] = b["Tmin_pixel_urbano"].get(dia, np.nan)
        e["tmax_a809_c"] = d["tmax"].get(dia, np.nan)
        e["tmin_a809_c"] = d["tmin"].get(dia, np.nan)
        hh = h.loc[(h.index >= pd.Timestamp(f"{r.data} 13:00", tz="UTC")) & (h.index <= pd.Timestamp(f"{r.data} 14:00", tz="UTC"))]
        e["tar_a809_passagem_c"] = hh["temp_ar_c"].mean() if hh["temp_ar_c"].notna().all() and len(hh) == 2 else np.nan
        e["ur_a809_passagem_pct"] = hh["umidade_pct"].mean() if len(hh) == 2 and hh["umidade_pct"].notna().all() else np.nan
        e["vento_a809_passagem_ms"] = hh["vento_velocidade_ms"].mean() if len(hh) == 2 and hh["vento_velocidade_ms"].notna().all() else np.nan
        for n in (7, 15, 30):
            e[f"chuva_{n}d_brdwgd_mm"] = acumulado(b["pr_pixel_urbano"], dia, n)
            e[f"chuva_{n}d_a809_mm"] = acumulado(d["pr"], dia, n)
        m = dia.strftime("%Y-%m-01")
        e["spi3_mes"] = spi3.loc[m, "br-dwgd"] if m in spi3.index and pd.notna(spi3.loc[m].get("br-dwgd")) else spi3.loc[m].get("merge", np.nan) if m in spi3.index else np.nan
        e["spi3_fonte"] = "br-dwgd" if m in spi3.index and pd.notna(spi3.loc[m].get("br-dwgd")) else ("merge" if m in spi3.index and pd.notna(spi3.loc[m].get("merge")) else "")
        e["modis_terra_lst_dia_c"] = mod["terra"].get(dia, np.nan) if "terra" in mod else np.nan
        e["modis_aqua_lst_dia_c"] = mod["aqua"].get(dia, np.nan) if "aqua" in mod else np.nan
        extra.append(e)
    t = t.merge(pd.DataFrame(extra), on="data")
    t["tmax_ar_c"] = t.tmax_brdwgd_c.fillna(t.tmax_a809_c)
    t["tmin_ar_c"] = t.tmin_brdwgd_c.fillna(t.tmin_a809_c)
    t["fonte_ar"] = np.where(t.tmax_brdwgd_c.notna(), "BR-DWGD", np.where(t.tmax_a809_c.notna(), "A809", ""))
    t["lst_menos_tmax_c"] = t.lst_mediana_terra_c - t.tmax_ar_c

    # ---------------- respostas
    resp = {}
    ok = t[t.tmax_brdwgd_c.notna()].copy()
    def ajuste(df, x):
        X = np.column_stack([np.ones(len(df)), df[x]])
        beta, *_ = np.linalg.lstsq(X, df.lst_mediana_terra_c, rcond=None)
        res = df.lst_mediana_terra_c - X @ beta
        hat = np.einsum("ij,jk,ik->i", X, np.linalg.inv(X.T @ X), X)
        s2 = (res ** 2).sum() / (len(df) - 2)
        # resíduo estudentizado externo (sem o próprio ponto)
        s2_i = ((res ** 2).sum() - res ** 2 / (1 - hat)) / (len(df) - 3)
        stud = res / np.sqrt(s2_i * (1 - hat))
        return beta, res, stud, np.sqrt(s2)
    for nome, df, x in (("brdwgd_todas", ok, "tmax_brdwgd_c"), ("brdwgd_principal", ok[ok.conjunto_principal], "tmax_brdwgd_c"),
                        ("a809", t[t.tmax_a809_c.notna()], "tmax_a809_c")):
        beta, res, stud, sd = ajuste(df, x)
        i = df.index[df.data == ALVO]
        resp[f"ajuste_{nome}"] = {
            "n": int(len(df)), "pearson": float(df[x].corr(df.lst_mediana_terra_c)), "spearman": float(df[x].corr(df.lst_mediana_terra_c, method="spearman")),
            "intercepto": float(beta[0]), "inclinacao_c_por_c": float(beta[1]), "desvio_residual_c": float(sd),
            "alvo_no_ajuste": bool(len(i)), "alvo_residuo_c": float(res.loc[i[0]]) if len(i) else None,
            "alvo_residuo_estudentizado": float(stud.loc[i[0]]) if len(i) else None,
            "alvo_posicao_residuo": int((res.rank(ascending=False)).loc[i[0]]) if len(i) else None,
            "maiores_residuos": [{"data": df.loc[j, "data"], "residuo_c": float(res.loc[j]), "estudentizado": float(stud.loc[j])}
                                 for j in res.abs().sort_values(ascending=False).index[:5]]}
        t.loc[df.index, f"residuo_{nome}_c"] = res
        t.loc[df.index, f"residuo_estudentizado_{nome}"] = stud
    alvo = t[t.data == ALVO].iloc[0]
    resp["alvo_x_comparar"] = [{"data": c, "dif_lst_c": float(alvo.lst_mediana_terra_c - t[t.data == c].lst_mediana_terra_c.iloc[0]),
                                "dif_tmax_ar_c": float(alvo.tmax_ar_c - t[t.data == c].tmax_ar_c.iloc[0]) if pd.notna(t[t.data == c].tmax_ar_c.iloc[0]) else None,
                                "fonte_ar_comparada": t[t.data == c].fonte_ar.iloc[0] or "sem dado"} for c in COMPARAR]
    for c in ("st_qa_incerteza_k_mediana", "st_emis_mediana", "st_atran_mediana", "chuva_30d_brdwgd_mm", "spi3_mes", "lst_menos_tmax_c"):
        if c in t and t[c].notna().sum() > 5:
            resp.setdefault("alvo_percentil_entre_cenas", {})[c] = float((t[c] < alvo[c]).mean() * 100) if pd.notna(alvo[c]) else None
    seco = t.dropna(subset=["chuva_30d_brdwgd_mm", "residuo_brdwgd_todas_c"])
    resp["solo_seco"] = {"spearman_chuva30d_x_lst": float(t.chuva_30d_brdwgd_mm.corr(t.lst_mediana_terra_c, method="spearman")),
                         "spearman_chuva30d_x_residuo": float(seco.chuva_30d_brdwgd_mm.corr(seco.residuo_brdwgd_todas_c, method="spearman")),
                         "spearman_spi3_x_lst": float(t.spi3_mes.corr(t.lst_menos_tmax_c, method="spearman")),
                         "spearman_spi3_x_residuo": float(seco.spi3_mes.corr(seco.residuo_brdwgd_todas_c, method="spearman"))}
    mm = t.dropna(subset=["modis_terra_lst_dia_c"])
    resp["modis_terra"] = {"n": int(len(mm)), "pearson_landsat_x_modis": float(mm.modis_terra_lst_dia_c.corr(mm.lst_mediana_terra_c)),
                           "alvo_modis_terra_c": float(alvo.modis_terra_lst_dia_c) if pd.notna(alvo.modis_terra_lst_dia_c) else None}
    viz = t.assign(dias=(pd.to_datetime(t.data) - pd.Timestamp(ALVO)).dt.days)
    resp["vizinhas"] = viz[viz.dias.abs() <= 120][["data", "dias", "plataforma", "lst_mediana_terra_c", "tmax_ar_c", "lst_menos_tmax_c",
                                                   "chuva_30d_brdwgd_mm", "st_atran_mediana", "st_qa_incerteza_k_mediana"]].to_dict("records")
    # MODIS diário em volta do alvo (ver se a mudança é súbita ou gradual)
    md = pd.read_csv(ARQ_MODIS, parse_dates=["data"])
    janela = md[(md.data >= pd.Timestamp(ALVO) - pd.Timedelta(days=15)) & (md.data <= pd.Timestamp(ALVO) + pd.Timedelta(days=15))]
    resp["modis_em_volta_do_alvo"] = janela.pivot_table(index="data", columns="plataforma", values="lst_dia_centro_c").round(1).reset_index().assign(
        data=lambda x: x.data.dt.strftime("%Y-%m-%d")).to_dict("records")
    bb = b.loc[pd.Timestamp(ALVO) - pd.Timedelta(days=15): pd.Timestamp(ALVO) + pd.Timedelta(days=15), ["Tmax_pixel_urbano", "Tmin_pixel_urbano", "pr_pixel_urbano"]]
    resp["brdwgd_em_volta_do_alvo"] = bb.round(1).reset_index().assign(data=lambda x: x.data.dt.strftime("%Y-%m-%d")).to_dict("records")
    resp["mtl_alvo"] = {c: alvo.get(f"mtl_{c.lower()}") for c in MTL_CAMPOS}

    # ---------------- gravar
    t = t.drop(columns=["id"]).assign(id=cen.id.values)
    cols_md = ["data", "plataforma", "conjunto_principal", "lst_mediana_terra_c", "tmax_ar_c", "tmin_ar_c", "fonte_ar", "lst_menos_tmax_c",
               "chuva_30d_brdwgd_mm", "spi3_mes", "modis_terra_lst_dia_c", "st_atran_mediana", "st_qa_incerteza_k_mediana"]
    t.to_csv(SAIDA.with_suffix(".csv"), index=False)
    f = lambda v, c=1: "—" if pd.isna(v) else (("sim" if v else "não") if isinstance(v, (bool, np.bool_)) else f"{v:.{c}f}".replace(".", ",") if isinstance(v, (float, np.floating)) else str(v))  # noqa: E731
    md_ = ["**LST mediana da terra na janela urbana × temperatura do ar, por cena de verão**", "",
           "| Data | Sat. | Principal | LST mediana (°C) | Tmax ar (°C) | Tmin ar (°C) | Fonte do ar | LST − Tmax (°C) | Chuva 30 d (mm) | SPI-3 | MODIS Terra (°C) | Transmitância | Incerteza ST (K) |",
           "|---|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|"]
    for r in t[cols_md].itertuples(index=False):
        v = list(r)
        md_.append("| " + " | ".join([v[0], v[1].replace("landsat-", "L"), f(v[2]), f(v[3]), f(v[4]), f(v[5]), v[6] or "—", f(v[7]), f(v[8], 0), f(v[9], 2), f(v[10]), f(v[11], 3), f(v[12], 2)]) + " |")
    md_ += ["", "Janela: área urbana mapeada pelo SGB (71,4 km²), terra sem a água do OSM. Ar: BR-DWGD diária no pixel urbano até 2025; A809 quando a grade não cobre. "
            "Chuva: 30 dias anteriores (D-30 a D-1), BR-DWGD. SPI-3 do mês (BR-DWGD; MERGE em 2026). Transmitância e incerteza: bandas ST_ATRAN e ST_QA do produto Landsat C2 L2, mediana na terra da janela.", ""]
    SAIDA.with_suffix(".md").write_text("\n".join(md_), encoding="utf-8")
    conferencia.registrar_meta(SAIDA.with_suffix(".csv"), json.loads(json.dumps({
        "produto": SAIDA.with_suffix(".csv").name, "data_processamento": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "crs": CRS, "script": SCRIPT, "status": "conferência (rodada A30)",
        "fontes": ["USGS Landsat C2 L2 (LST por cena, QA_PIXEL e bandas auxiliares ST), via Microsoft Planetary Computer",
                   "BR-DWGD v3.2.4 diária, pixel urbano (Tmax, Tmin, chuva)", "INMET A809, horária (Tmax, Tmin, ar/umidade/vento na passagem, chuva)",
                   "SPI-3 do projeto (BR-DWGD; MERGE depois de 2025)", "NASA MODIS MOD11A1/MYD11A1 v6.1, LST diurna, pixel de 1 km no centro urbano",
                   "SGB (janela da área urbana, TB36); OpenStreetMap (água, TB09); IBGE (limite municipal)"],
        "regras": {"lst": "mediana da LST por cena nos pixels de terra da janela (mesmo recorte e máscara da figura 11.2)",
                   "a809_dia": f"dia civil local (UTC−3), >= {MIN_HORAS} horas válidas; Tmax = máximo das máximas horárias; Tmin = mínimo das mínimas",
                   "a809_passagem": "média das leituras de 13 e 14 UTC (passagem Landsat às ~13h43 UTC)",
                   "chuva": "soma de D-n a D-1; vazio se faltar algum dia", "tmax_ar": "BR-DWGD; A809 quando a BR-DWGD não cobre (2026)",
                   "ajuste": "mínimos quadrados LST mediana ~ Tmax; resíduo estudentizado externo"},
        "alvo": ALVO, "respostas": resp}, default=lambda o: None if (isinstance(o, float) and np.isnan(o)) else str(o))),
        destino_json=SAIDA.with_suffix(".json"))
    print(json.dumps(resp, ensure_ascii=False, indent=1, default=str)[:6000])


if __name__ == "__main__":
    main()
