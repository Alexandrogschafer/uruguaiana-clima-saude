"""
Estações de entrada da BR-DWGD (Tmax) em torno de uma célula da grade.

Contexto (rodada A15, complemento): o asset do GEE
(projects/ee-alexandrexavier/assets/BR-DWGD) só tem as bandas pr, Tmax, Tmin,
RH, Rs, u2 e ET — nenhuma banda de controle (contagem de estações na célula,
distância à estação mais próxima). Os controles oficiais existem no Drive
público do projeto, mas só dentro de Controls_pr_Tmax_Tmin_NetCDF_Files.zip
(2,0 GB, nacional). Este script usa a alternativa pequena da mesma pasta:
observed_data/Tmax.npz (108 MB), com os dados observados que entraram na
interpolação (arrays 'data' dia × estação, 'lat_lon_alt' e 'ID'; dias de
1961-01-01 a 2025-12-31, conforme README_Observed_Data.txt).

A partir dele, reproduz o que as bandas de controle diriam para a célula:
  - n_estacoes_celula: estações com Tmax válido no dia cujo ponto cai dentro
    da célula de 0,1°;
  - dist_km_mais_proxima: distância geodésica (WGS84) do centro da célula à
    estação com Tmax válido no dia mais próxima.
É uma reconstrução a partir das entradas, não o arquivo de controle oficial.

Saídas:
    data/raw/br_dwgd/observed_data/Tmax.npz
    data/processed/clima_br-dwgd-estacoes-entrada-tmax_2006-2025_anual.csv (+ .json)
    data/processed/clima_br-dwgd-estacoes-entrada-tmax_proximas.csv

Uso:
    python scripts/download/clima_br_dwgd_estacoes_entrada.py [--lon -57.0825 --lat -29.8425] [--forcar]
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Geod

RAIZ = Path(__file__).resolve().parents[2]
sys.path.append(str(RAIZ / "scripts" / "download"))
from clima_br_dwgd import baixar_drive  # noqa: E402  (mesmo download público do Drive)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("clima_br_dwgd_estacoes_entrada")

ID_TMAX_NPZ = "1Rrj_4WgxCKOzBOeYLy5uoWaEibYl1mLT"  # observed_data/Tmax.npz, pasta 11-qnvwojirAtaQxSE03N0_SUrbcsz44N
DIR_RAW = RAIZ / "data" / "raw" / "br_dwgd" / "observed_data"
DIR_PROC = RAIZ / "data" / "processed"
SAIDA = DIR_PROC / "clima_br-dwgd-estacoes-entrada-tmax_2006-2025_anual.csv"
RES = 0.1  # grade nativa de 0,1°, centros em múltiplos de 0,05 (ex.: -57,05 / -29,85)
GEOD = Geod(ellps="WGS84")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lon", type=float, default=-57.0825, help="ponto de referência (padrão: A809)")
    ap.add_argument("--lat", type=float, default=-29.8425)
    ap.add_argument("--inicio", default="2006-01-01")
    ap.add_argument("--fim", default="2025-12-31")
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()
    DIR_RAW.mkdir(parents=True, exist_ok=True)

    npz = DIR_RAW / "Tmax.npz"
    if a.forcar or not npz.exists():
        baixar_drive(ID_TMAX_NPZ, npz)
    else:
        logger.info("%s já existe (%d bytes)", npz.relative_to(RAIZ), npz.stat().st_size)

    # Sem pickle: o arquivo baixado é dado não confiável. 'ID' é array de objetos (só abre com pickle)
    # e fica de fora; a estação é identificada pela coluna e pelas coordenadas, cruzadas com as listas
    # do INMET (rodada A11).
    with np.load(npz, allow_pickle=False) as f:
        dados, latlon = f["data"], f["lat_lon_alt"]  # name_code (caminho local de autor da fonte) não é lido
    inmet = []
    for arq in sorted((RAIZ / "data" / "raw" / "inmet").glob("estacoes_inmet-*_atual.json")):
        inmet += json.loads(arq.read_text(encoding="utf-8"))
    dias = pd.date_range("1961-01-01", "2025-12-31", freq="D")
    if dados.shape[0] != len(dias):
        raise RuntimeError(f"'data' tem {dados.shape[0]} linhas, esperado {len(dias)} dias")
    lat_e, lon_e = latlon[:, 0].astype(float), latlon[:, 1].astype(float)

    # célula de 0,1° que contém o ponto; centro em múltiplo ímpar de 0,05
    c_lon = np.floor(a.lon / RES) * RES + RES / 2
    c_lat = np.floor(a.lat / RES) * RES + RES / 2
    dentro = (np.abs(lon_e - c_lon) <= RES / 2) & (np.abs(lat_e - c_lat) <= RES / 2)
    _, _, dist_m = GEOD.inv(np.full(len(lon_e), c_lon), np.full(len(lat_e), c_lat), lon_e, lat_e)
    dist_km = dist_m / 1000

    sel = (dias >= a.inicio) & (dias <= a.fim)
    valido = np.isfinite(dados[sel])
    n_cel = (valido & dentro).sum(axis=1)
    dist_dia = np.where(valido, dist_km[None, :], np.inf).min(axis=1)
    dist_dia[~np.isfinite(dist_dia)] = np.nan
    d = pd.DataFrame({"n_estacoes_celula": n_cel, "dist_km_mais_proxima": dist_dia}, index=dias[sel])
    g = d.groupby(d.index.year).agg(["min", "median", "max"]).round(2)
    g.columns = [f"{v}_{s}" for v, s in g.columns]
    g["dias_com_estacao_na_celula"] = (d["n_estacoes_celula"] > 0).groupby(d.index.year).sum()
    g.index.name = "ano"
    g.to_csv(SAIDA)

    # estações mais próximas e anos com Tmax válido
    ordem = np.argsort(dist_km)[:8]
    prox = []
    for j in ordem:
        v = np.isfinite(dados[:, j])
        anos = sorted(set(dias[v].year))
        cod = [e["CD_ESTACAO"] for e in inmet
               if GEOD.inv(lon_e[j], lat_e[j], float(e["VL_LONGITUDE"]), float(e["VL_LATITUDE"]))[2] < 1000]
        prox.append({"coluna_npz": int(j), "estacao_inmet_ate_1km": ",".join(cod) or None, "lon": round(float(lon_e[j]), 4), "lat": round(float(lat_e[j]), 4),
                     "alt_m": round(float(latlon[j, 2]), 1), "dist_km_centro_celula": round(float(dist_km[j]), 2),
                     "dentro_celula": bool(dentro[j]), "dias_tmax_validos": int(v.sum()),
                     "primeiro_dia": str(dias[v].min().date()) if v.any() else None,
                     "ultimo_dia": str(dias[v].max().date()) if v.any() else None,
                     "n_anos_com_dado": len(anos)})
    arq_prox = DIR_PROC / "clima_br-dwgd-estacoes-entrada-tmax_proximas.csv"
    pd.DataFrame(prox).to_csv(arq_prox, index=False)

    SAIDA.with_suffix(".json").write_text(json.dumps({
        "fonte": "BR-DWGD v3.2.4 — dados observados de entrada (observed_data/Tmax.npz), Drive público "
                 "11-qnvwojirAtaQxSE03N0_SUrbcsz44N",
        "url": f"https://drive.google.com/file/d/{ID_TMAX_NPZ}", "licenca": "CC BY 4.0",
        "doi_artigo": "10.1002/joc.7731",
        "data_acesso": datetime.now(timezone.utc).date().isoformat(),
        "data_processamento_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ponto_referencia_lonlat": [a.lon, a.lat],
        "celula_centro_lonlat": [round(c_lon, 4), round(c_lat, 4)], "celula_resolucao_graus": RES,
        "n_estacoes_no_arquivo": int(dados.shape[1]),
        # lote 91: o campo name_code do arquivo da fonte é o caminho local do script de um autor do BR-DWGD; não é
        # copiado para o produto (só se registra que existe)
        "name_code": "omitido: caminho local de um autor da fonte, sem uso para o projeto (lote 91)",
        "campo_ID_nao_lido": "array de objetos (exige pickle); não carregado por segurança",
        "periodo": [a.inicio, a.fim],
        "metodo": "reconstrução das bandas de controle a partir das entradas: por dia, estações com Tmax "
                  "não nulo; contagem dentro da célula de 0,1° e distância geodésica (WGS84) do centro da "
                  "célula à mais próxima; resumo anual mínimo/mediana/máximo",
        "ressalva": "não é o arquivo de controle oficial (Controls_pr_Tmax_Tmin_NetCDF_Files.zip, 2,0 GB, "
                    "não baixado); o controle oficial pode usar critério de distância/seleção próprio",
        "estacoes_proximas": arq_prox.name,
        "script": "scripts/download/clima_br_dwgd_estacoes_entrada.py",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Gravado %s; célula %.2f/%.2f", SAIDA.relative_to(RAIZ), c_lon, c_lat)
    print(g.to_string())
    print(pd.DataFrame(prox).to_string())


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
