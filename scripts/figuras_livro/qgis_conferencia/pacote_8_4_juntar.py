"""Pacote de conferência em QGIS da figura 8.4 (lote 94), passo 1: junta as camadas (geopandas, roda no WSL).

Dois produtos pendentes de conferência, COPIADOS byte a byte (sha256 conferido) para a pasta de dados do pacote:
  - data/processed/acessibilidade_inundacao/trechos-interrompidos-cotas_osm-sgb_atual_linhas.gpkg
  - data/processed/vetorizado/equipamentos-de-mobilidade_plano-diretor-uruguaiana_2013_vetorial_extraido-de-pdf.gpkg
Contexto, num .gpkg à parte, com as MESMAS fontes e recortes da figura 8.4 (scripts/figuras_livro/figuras_lote83.py, fig_8_4):
  limite municipal (config/area_estudo.geojson, via recorte_municipio), bairros, as quatro manchas CUMULATIVAS do SGB
  (união das cotas <= X), água do OSM, vias do OSM, rodovias do DNIT, DNIT dentro da mancha de 1.252 cm, escolas
  (INEP) e unidades ESF/UBS — só geometria e nome; nenhum endereço, nenhum ponto de domicílio.
Camadas auxiliares, só para a conferência (não são produtos): os 116 trechos com comprimento e fração dentro da mancha,
o pedaço de cada um que fica dentro da mancha de 1.252 cm e a distância de cada ponto de mobilidade a cada mancha.
Tudo em EPSG:31981 (SIRGAS 2000 / UTM 21S). Nada em data/ é alterado.

Uso:
    python scripts/figuras_livro/qgis_conferencia/pacote_8_4_juntar.py --codigo-ibge 4322400 --destino <pasta_de_dados_nova>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
from recorte_municipio import carregar_area_estudo  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("pacote_8_4")

CRS = "EPSG:31981"  # padrão do projeto; toda camada é reprojetada antes de qualquer recorte ou cruzamento
P, R, G = RAIZ / "data" / "processed", RAIZ / "data" / "raw", RAIZ / "data" / "geoportal"
PRODUTOS = {
    "trechos": P / "acessibilidade_inundacao" / "trechos-interrompidos-cotas_osm-sgb_atual_linhas.gpkg",
    "mobilidade": P / "vetorizado" / "equipamentos-de-mobilidade_plano-diretor-uruguaiana_2013_vetorial_extraido-de-pdf.gpkg",
}
FONTES = {
    "cotas": G / "cotas-inundacao.geojson", "dnit": G / "malha-viaria-dnit.geojson", "osm": G / "malha-viaria.geojson",
    "escolas": G / "escolas-inep.geojson", "ubs": G / "unidades-saude-esf-ubs.geojson", "bairros": G / "bairros.geojson",
    "agua": R / "vetor" / "hidrografia-area-agua_osm_atual_vetorial.gpkg",
    "cotas_cruzamento": R / "vetor" / "cotas-inundacao_sgb_atual_vetorial.gpkg",
}


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def ler(p: Path, **kw) -> gpd.GeoDataFrame:
    return gpd.read_file(p, **kw).to_crs(CRS)


def manchas_cumulativas(arq: Path) -> tuple[list[int], dict]:
    c = ler(arq)
    c["geometry"] = c.geometry.buffer(0)
    d = c.dissolve("cota_cm").sort_index()
    K = [int(k) for k in d.index]
    return K, {k: d.loc[K[: i + 1], "geometry"].union_all() for i, k in enumerate(K)}


def janela_urbana(esc, ubs, cum_max, mun) -> dict:
    """Mesmo enquadramento do painel (b) da figura 8.4 (fig_8_4 em figuras_lote83.py)."""
    pts = pd.concat([esc.geometry, ubs.geometry])
    nucleo = pts[pts.distance(pts.union_all().centroid) < 8000]
    ux0, uy0, ux1, uy1 = nucleo.total_bounds
    cx0, _cy0, _cx1, _cy1 = cum_max.intersection(mun.union_all().buffer(2000)).bounds
    ux0 = min(ux0, cx0)
    lado = max(ux1 - ux0, uy1 - uy0) * 1.08
    cx, cy = (ux0 + ux1) / 2, (uy0 + uy1) / 2
    alto = lado * 1.28
    return {"xmin": cx - lado / 2, "ymin": cy - alto / 2, "xmax": cx + lado / 2, "ymax": cy + alto / 2,
            "origem": "painel (b) 'área urbana' da figura 8.4, mesma conta de fig_8_4"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", required=True)
    ap.add_argument("--destino", required=True, type=Path, help="pasta de dados NOVA do pacote (não pode existir)")
    a = ap.parse_args()
    dest = a.destino.resolve()
    if dest.exists():
        raise SystemExit(f"já existe, não sobrescrevo: {dest}")
    dest.mkdir(parents=True)

    # 1) produtos: cópia byte a byte
    copias = {}
    for chave, src in PRODUTOS.items():
        alvo = dest / src.name
        shutil.copy2(src, alvo)
        if sha256(alvo) != sha256(src):
            raise RuntimeError(f"cópia difere do original: {src.name}")
        js = src.with_suffix(".json")
        if js.exists():
            shutil.copy2(js, dest / js.name)
        copias[chave] = {"origem": str(src.relative_to(RAIZ)), "arquivo": alvo.name, "sha256": sha256(src)}

    # 2) contexto, com os recortes da figura
    mun = carregar_area_estudo().to_crs(CRS)  # referência única de recorte (config/area_estudo.geojson)
    cod = {str(v)[:7] for c in mun.columns if "cod" in c.lower() or c.upper().startswith("CD_") for v in mun[c]}
    if a.codigo_ibge not in cod:
        raise SystemExit(f"config/area_estudo.geojson não é do município {a.codigo_ibge} (códigos: {sorted(cod)})")
    K, cum = manchas_cumulativas(FONTES["cotas"])
    Kx, cumx = manchas_cumulativas(FONTES["cotas_cruzamento"])
    if K != Kx or any(cum[k].symmetric_difference(cumx[k]).area > 1.0 for k in K):
        raise RuntimeError("manchas do geoportal (figura) diferem das do cruzamento (data/raw)")
    dnit = gpd.clip(ler(FONTES["dnit"]), mun)
    osm = gpd.clip(ler(FONTES["osm"]), mun)
    esc = gpd.clip(ler(FONTES["escolas"])[["escola", "geometry"]], mun).rename(columns={"escola": "nome"})
    ubs = gpd.clip(ler(FONTES["ubs"])[["nome", "geometry"]], mun)
    bai = ler(FONTES["bairros"])[["CD_BAIRRO", "NM_BAIRRO", "geometry"]]
    agua = gpd.clip(ler(FONTES["agua"])[["name", "natural", "water", "geometry"]], mun.buffer(3000))
    dnit_in = gpd.GeoDataFrame({"cota_cm": [K[-1]]}, geometry=[dnit.geometry.union_all().intersection(cum[K[-1]])], crs=CRS)

    tr = ler(PRODUTOS["trechos"])
    t = tr[tr["int_1252"].astype(bool)].copy()
    t["comprimento_m"] = t.geometry.length.round(1)
    t["fracao_dentro_1252"] = (t["dentro_m_1252"] / t["comprimento_m"]).clip(upper=1).round(3)
    t = t[["eid", "highway", "nome_via", "ponte", "cota_entra", "comprimento_m", "dentro_m_1252", "fracao_dentro_1252",
           "geometry"]]
    pedaco = t[["eid", "ponte", "cota_entra"]].copy()
    pedaco = gpd.GeoDataFrame(pedaco, geometry=t.geometry.intersection(cum[K[-1]]).values, crs=CRS)

    mob = ler(PRODUTOS["mobilidade"])[["nome", "geometry"]]
    for k in K:
        mob[f"dist_mancha_{k}_m"] = mob.geometry.distance(cum[k]).round(1)
    mob["primeira_cota_dentro"] = [next((k for k in K if cum[k].contains(g)), 0) for g in mob.geometry]

    camadas = {
        "limite_municipal": mun[["geometry"]],
        "bairros": bai,
        **{f"mancha_cumulativa_{k}": gpd.GeoDataFrame({"cota_cm": [k]}, geometry=[cum[k]], crs=CRS) for k in K},
        "agua_osm": agua,
        "vias_osm": osm[["name", "highway", "geometry"]],
        "rodovias_dnit": dnit[["rodovia", "ds_jurisdi", "geometry"]],
        "dnit_dentro_mancha_1252": dnit_in,
        "escolas_inep": esc,
        "unidades_esf_ubs": ubs,
        "rede_osm_cruzamento": tr[["eid", "highway", "nome_via", "ponte", "cota_entra", "geometry"]],  # a rede inteira do produto
        "aux_trechos_1252_detalhe": t,
        "aux_trechos_1252_pedaco_dentro": pedaco,
        "aux_mobilidade_distancia_manchas": mob,
    }
    gp = dest / "contexto-figura-8-4_varias-fontes_atual_vetorial.gpkg"
    for nome, g in camadas.items():
        if str(g.crs) != CRS:
            raise RuntimeError(f"{nome} fora de {CRS}")
        g.to_file(gp, layer=nome, driver="GPKG")
        log.info("%s: %d feições", nome, len(g))

    janela = janela_urbana(esc, ubs, cum[K[-1]], mun)
    resumo = {
        "trechos_1252": int(len(t)), "trechos_por_cota_de_entrada": {int(k): int(v) for k, v in t["cota_entra"].value_counts().sort_index().items()},
        "trechos_1252_ponte": int(t["ponte"].astype(bool).sum()),
        "trechos_1252_fracao_dentro_lt_0_25": int((t["fracao_dentro_1252"] < 0.25).sum()),
        "trechos_1252_dentro_lt_20m": int((t["dentro_m_1252"] < 20).sum()),
        "trechos_1252_dentro_mediana_m": float(t["dentro_m_1252"].median()),
        "trechos_1252_comprimento_mediano_m": float(t["comprimento_m"].median()),
        "trechos_por_tipo": {str(k): int(v) for k, v in t["highway"].astype(str).value_counts().items()},
        "mobilidade": mob.drop(columns="geometry").to_dict(orient="records"),
    }
    meta = {
        "pacote": "conferência em QGIS da figura 8.4 (lote 94)", "data_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "codigo_ibge": a.codigo_ibge, "crs": CRS, "script": "scripts/figuras_livro/qgis_conferencia/pacote_8_4_juntar.py",
        "produtos_copiados": copias,
        "contexto": {"arquivo": gp.name, "camadas": {n: len(g) for n, g in camadas.items()},
                     "fontes": {k: {"arquivo": str(v.relative_to(RAIZ)), "sha256": sha256(v)} for k, v in FONTES.items()},
                     "manchas": "cumulativas (união das cotas <= X), como na figura e no cruzamento; geoportal = data/raw (diferença simétrica 0)",
                     "privacidade": "nenhum ponto de endereço de domicílio; escolas e unidades só com geometria e nome"},
        "auxiliares": "camadas aux_*: derivadas só para a conferência; não são produtos e não entram no livro",
        "janela_urbana": janela, "resumo": resumo,
    }
    (dest / "contexto-figura-8-4_varias-fontes_atual_vetorial.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2, default=str),
                                                                               encoding="utf-8")
    print(json.dumps(resumo, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    try:
        main()
    except Exception as err:
        log.exception("%s", err)
        sys.exit(1)
