"""
Espelho do BDMEP (estações convencionais do INMET) publicado no Zenodo,
registro 17634937 (Possantti & Barbedo, "Daily Meteorological Time Series in
Brazil", v1.0.0, 2025-11-17, CC BY 4.0): 135 estações, 1961-01-01 a
2025-01-01, GeoPackage com camadas fields, stations e series.

O script baixa o zip pela API do Zenodo, confere o MD5 informado pelo
registro, lê o GeoPackage com sqlite3 em modo somente-leitura (o query.py do
registro não é executado) e:
  - grava o inventário de estações com a distância até o município;
  - se a estação pedida (--codigo-omm) estiver no catálogo, extrai a série
    diária e mede a cobertura por ano.

Valores da camada series vêm multiplicados por 10 (campo scale da camada
fields); -9999 = sem dado.

Saídas:
    data/raw/bdmep_zenodo/CONV_DATABASE.zip (+ conv/CONV_DATABASE.gpkg)
    data/processed/clima_bdmep-zenodo-estacoes_1961-2025_pontual.csv (+ .json)
    data/processed/clima_bdmep-zenodo-{omm}_1961-2025_diario.csv (se houver)

Uso:
    python scripts/download/clima_bdmep_zenodo.py --codigo-omm 83927
"""

import argparse
import hashlib
import json
import logging
import sqlite3
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd
import requests

RAIZ = Path(__file__).resolve().parents[2]
sys.path.append(str(RAIZ / "scripts" / "utils"))
from recorte_municipio import CRS_PADRAO, carregar_area_estudo  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("clima_bdmep_zenodo")

REGISTRO = "17634937"
URL_API = f"https://zenodo.org/api/records/{REGISTRO}"
DIR_RAW = RAIZ / "data" / "raw" / "bdmep_zenodo"
DIR_PROC = RAIZ / "data" / "processed"
HEADERS = {"User-Agent": "uruguaiana-clima-saude/1.0 (pesquisa academica)"}
VARIAVEIS = ["p", "tas_max", "tas_mean", "tas_min"]


def baixar(forcar: bool) -> tuple[Path, dict]:
    meta = requests.get(URL_API, headers=HEADERS, timeout=60)
    meta.raise_for_status()
    reg = meta.json()
    arq = next(f for f in reg["files"] if f["key"] == "CONV_DATABASE.zip")
    destino = DIR_RAW / "CONV_DATABASE.zip"
    md5_esperado = arq["checksum"].split(":", 1)[1]
    if destino.exists() and not forcar and hashlib.md5(destino.read_bytes()).hexdigest() == md5_esperado:
        logger.info("Zip já existe e confere com o MD5 do registro")
    else:
        r = requests.get(arq["links"]["self"], headers=HEADERS, timeout=900)
        r.raise_for_status()
        if hashlib.md5(r.content).hexdigest() != md5_esperado:
            raise RuntimeError("MD5 do zip não confere com o registro do Zenodo")
        destino.write_bytes(r.content)
        logger.info("Baixado %s (%d bytes)", destino.name, len(r.content))
    gpkg = DIR_RAW / "conv" / "CONV_DATABASE.gpkg"
    if not gpkg.exists() or forcar:
        with zipfile.ZipFile(destino) as zf:
            zf.extract("CONV_DATABASE.gpkg", DIR_RAW / "conv")
    info = {"titulo": reg["metadata"]["title"], "versao": reg["metadata"].get("version"),
            "publicacao": reg["metadata"].get("publication_date"),
            "licenca": reg["metadata"].get("license", {}).get("id"), "doi": reg.get("doi"),
            "md5": md5_esperado}
    return gpkg, info


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-omm", default="83927")
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()
    DIR_RAW.mkdir(parents=True, exist_ok=True)
    gpkg, info = baixar(a.forcar)
    con = sqlite3.connect(f"file:{gpkg}?mode=ro", uri=True)
    # nomes com acento estão em latin-1 dentro do GeoPackage: lê como bytes e decodifica
    con.text_factory = lambda b: b.decode("utf-8", errors="replace")
    st = pd.read_sql("select id_station, cd_station, name, status, date_start, y, x, z, state_alias from stations", con)

    area = carregar_area_estudo()
    centro = area.geometry.union_all().centroid  # EPSG:31981
    pts = gpd.GeoDataFrame(st, geometry=gpd.points_from_xy(st["x"], st["y"]), crs="EPSG:4326").to_crs(CRS_PADRAO)
    st["distancia_centroide_km"] = (pts.distance(centro) / 1000).round(1)
    st = st.sort_values("distancia_centroide_km")
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    base = DIR_PROC / "clima_bdmep-zenodo-estacoes_1961-2025_pontual"
    st.to_csv(base.with_suffix(".csv"), index=False)
    presente = a.codigo_omm in set(st["cd_station"].astype(str))
    resumo = {"estacao_pedida": a.codigo_omm, "consta_no_catalogo": presente, "n_estacoes": len(st),
              "mais_proximas": st.head(3)[["cd_station", "name", "distancia_centroide_km"]].to_dict("records")}

    if presente:
        idx = int(st.loc[st["cd_station"].astype(str) == a.codigo_omm, "id_station"].iloc[0])
        s = pd.read_sql(f"select datetime, {', '.join(VARIAVEIS)} from series where id_station = ?", con, params=(idx,))
        for v in VARIAVEIS:
            s[v] = s[v].where(s[v] != -9999) / 10
        s.to_csv(DIR_PROC / f"clima_bdmep-zenodo-{a.codigo_omm}_1961-2025_diario.csv", index=False)
        resumo["dias_validos"] = {v: int(s[v].notna().sum()) for v in VARIAVEIS}
    base.with_suffix(".json").write_text(json.dumps({
        "fonte": "Zenodo — espelho do BDMEP/INMET, estações convencionais", "registro": URL_API, **info,
        "data_acesso": agora[:10], "data_processamento_utc": agora,
        "transformacao": "inventário das estações da camada stations, com distância (EPSG:31981) ao centroide "
                         "do limite municipal",
        "resultado": resumo, "script": "scripts/download/clima_bdmep_zenodo.py",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(resumo, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s", erro)
        sys.exit(1)
