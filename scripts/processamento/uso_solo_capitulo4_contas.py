"""Contas do capítulo 4 (uso e ocupação do território) — rodada A73.

Produtos em data/processed/, cada um com .json irmão:

B. Troca de classe entre anos consecutivos da série do MapBiomas
   uso-solo_mapbiomas-troca-de-classe_1985-2024_pares.csv        (total por par de anos)
   uso-solo_mapbiomas-variacao-por-classe_1985-2024_pares.csv    (variação de cada classe por par)
   Usa a série ANUAL (uso-solo_mapbiomas-area-por-classe_1985-2024_anual.csv) se existir;
   senão, a de nove anos. O .json diz qual foi usada.
   "Total que mudou de classe" = soma das variações líquidas positivas de área entre as classes.
   É a variação LÍQUIDA por classe: não vê troca pixel a pixel que se compensa dentro da mesma
   classe, por isso é um limite inferior da área que de fato trocou de classe.
C1. uso-solo_mapbiomas-percentual-e-variacao_1985-2024_municipal.csv
C2. uso-solo_mapbiomas-tendencia_1985-2024_anual.csv — só com a série anual (Mann-Kendall com
    empates e Sen com IC 95 %, scripts/utils/tendencia.py, sem correção de autocorrelação).
C3. densidade-urbana_mapbiomas-ibge_2022_municipal.csv
C4. areas-de-risco-area_sgb-2014-ibge-bater-2018_poligono.csv
C5. area-urbanizada-x-manchas-sgb_ibge-2019_cota.csv

Áreas vetoriais calculadas em EPSG:31981 (CRS de trabalho, métrico). O município não é
hardcoded: o filtro do BATER usa --codigo-ibge.

Uso:
    python scripts/processamento/uso_solo_capitulo4_contas.py [--codigo-ibge 4322400]
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.append(str(RAIZ / "scripts" / "utils"))
from recorte_municipio import CRS_PADRAO  # noqa: E402
from tendencia import mann_kendall_sen  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("uso_solo_cap4")

P = RAIZ / "data" / "processed"
R = RAIZ / "data" / "raw"
SERIE_ANUAL = P / "uso-solo_mapbiomas-area-por-classe_1985-2024_anual.csv"
SERIE_9 = P / "uso-solo_mapbiomas_serie-temporal_area-por-classe.csv"
CLASSES_TENDENCIA = {12: "Formação Campestre", 40: "Arroz", 41: "Outras Lavouras Temporárias",
                     21: "Mosaico de Usos", 24: "Área Urbanizada", 3: "Formação Florestal"}
SCRIPT = "scripts/processamento/uso_solo_capitulo4_contas.py"


def agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def gravar(df: pd.DataFrame, nome: str, meta: dict) -> Path:
    caminho = P / nome
    df.to_csv(caminho, index=False, encoding="utf-8")
    meta = {"produto": caminho.name, "script": SCRIPT, "data_processamento": agora(), **meta}
    caminho.with_suffix(".json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    log.info("gravado %s (%d linhas)", caminho.relative_to(RAIZ), len(df))
    return caminho


def serie_mapbiomas() -> tuple[pd.DataFrame, Path]:
    arq = SERIE_ANUAL if SERIE_ANUAL.exists() else SERIE_9
    d = pd.read_csv(arq)
    larga = d.pivot_table(index="ano", columns="class_id", values="area_km2", aggfunc="sum").fillna(0.0)
    nomes = d.drop_duplicates("class_id").set_index("class_id")["classe_nome_pt"].to_dict()
    return larga.sort_index(), arq, nomes


# ---------------------------------------------------------------- B
def parte_b(larga, arq, nomes):
    area_ano = larga.sum(axis=1)  # área do raster dentro do limite (pixels de classe ≠ 0), por ano
    anos = list(larga.index)
    tot, var = [], []
    for a0, a1 in zip(anos[:-1], anos[1:]):
        dif = larga.loc[a1] - larga.loc[a0]
        pos = dif[dif > 0].sum()
        tot.append({"ano_inicio": a0, "ano_fim": a1, "intervalo_anos": a1 - a0,
                    "total_mudou_de_classe_km2": round(pos, 2),
                    "soma_das_perdas_km2": round(-dif[dif < 0].sum(), 2),
                    "area_dentro_do_limite_ano_fim_km2": round(area_ano[a1], 2),
                    "pct_do_municipio": round(100 * pos / area_ano[a1], 2)})
        for c, v in dif.items():
            var.append({"ano_inicio": a0, "ano_fim": a1, "class_id": int(c), "classe": nomes.get(c, str(c)),
                        "area_inicio_km2": round(larga.loc[a0, c], 4), "area_fim_km2": round(larga.loc[a1, c], 4),
                        "variacao_km2": round(v, 4)})
    serie = "anual" if arq == SERIE_ANUAL else "nove anos (1985–2020 de 5 em 5, e 2024)"
    comum = {"fonte": f"MapBiomas Brasil Coleção 10, {arq.relative_to(RAIZ)}", "serie_usada": serie,
             "anos": [int(a) for a in anos]}
    gravar(pd.DataFrame(tot), "uso-solo_mapbiomas-troca-de-classe_1985-2024_pares.csv", {
        **comum,
        "definicao": ("total_mudou_de_classe_km2 = soma, entre as classes, das variações líquidas positivas de área "
                      "entre ano_inicio e ano_fim; soma_das_perdas_km2 = soma das negativas (as duas diferem só pela "
                      "variação da área total do raster)"),
        "limitacao": ("variação líquida por classe, não troca pixel a pixel: pixels que saem e entram na mesma classe "
                      "se compensam, então o valor é um limite inferior da área que trocou de classe; com a série de "
                      "nove anos cada par cobre 5 anos (4 em 2020–2024), não um ano"),
        "denominador_pct": "área do raster dentro do limite municipal no ano_fim (soma das classes ≠ 0)",
    })
    gravar(pd.DataFrame(var), "uso-solo_mapbiomas-variacao-por-classe_1985-2024_pares.csv", {
        **comum, "definicao": "variacao_km2 = área no ano_fim − área no ano_inicio; classe ausente num ano = 0"})


# ---------------------------------------------------------------- C1 e C2
def parte_c1(larga, arq, nomes, a0=1985, a1=2024):
    den0, den1 = larga.loc[a0].sum(), larga.loc[a1].sum()
    linhas = []
    for c in larga.columns:
        x0, x1 = larga.loc[a0, c], larga.loc[a1, c]
        linhas.append({"class_id": int(c), "classe": nomes.get(c, str(c)),
                       f"area_{a0}_km2": round(x0, 4), f"pct_{a0}": round(100 * x0 / den0, 2),
                       f"area_{a1}_km2": round(x1, 4), f"pct_{a1}": round(100 * x1 / den1, 2),
                       "variacao_km2": round(x1 - x0, 2),
                       "variacao_pct_da_propria_classe": round(100 * (x1 / x0 - 1), 1) if x0 > 0 else None,
                       "variacao_pontos_percentuais": round(100 * x1 / den1 - 100 * x0 / den0, 2)})
    df = pd.DataFrame(linhas).sort_values(f"area_{a1}_km2", ascending=False)
    gravar(df, "uso-solo_mapbiomas-percentual-e-variacao_1985-2024_municipal.csv", {
        "fonte": f"MapBiomas Brasil Coleção 10, {arq.relative_to(RAIZ)}",
        "denominador": {f"area_dentro_do_limite_{a0}_km2": round(den0, 4), f"area_dentro_do_limite_{a1}_km2": round(den1, 4),
                        "definicao": ("soma das áreas de todas as classes no raster recortado pelo limite municipal "
                                      "(config/area_estudo.geojson) e reprojetado para EPSG:31981; pixels 0 (fora do "
                                      "polígono) excluídos. Não é a área oficial do IBGE (5.702,098 km²) nem o total "
                                      "da legenda da fig. 4.1 (5.690 km², outra máscara)")},
        "colunas": {"pct_<ano>": "área da classe / área dentro do limite naquele ano × 100",
                    "variacao_pct_da_propria_classe": "(área 2024 / área 1985 − 1) × 100; vazio se a classe não existia em 1985",
                    "variacao_pontos_percentuais": "pct_2024 − pct_1985"},
    })


def parte_c2(larga, arq, nomes) -> bool:
    if arq != SERIE_ANUAL:
        log.warning("C2 não calculado: falta a série anual (%s)", SERIE_ANUAL.relative_to(RAIZ))
        return False
    linhas = [{"class_id": c, "classe": n, **mann_kendall_sen(larga[c] if c in larga else pd.Series(dtype=float), por=10)}
              for c, n in CLASSES_TENDENCIA.items()]
    gravar(pd.DataFrame(linhas), "uso-solo_mapbiomas-tendencia_1985-2024_anual.csv", {
        "fonte": f"MapBiomas Brasil Coleção 10, {arq.relative_to(RAIZ)}",
        "metodo": ("Mann-Kendall com correção de empates e declividade de Sen com IC 95 % "
                   "(scripts/utils/tendencia.py), mesma convenção do capítulo 3"),
        "autocorrelacao": "sem correção de autocorrelação (sem pré-branqueamento): o teste supõe anos independentes",
        "unidade_sen": "km² por década",
    })
    return True


# ---------------------------------------------------------------- C3
def urbanizada_ibge() -> gpd.GeoDataFrame:
    u = gpd.read_file(R / "vetor" / "areas-urbanizadas_ibge_2019_recorte-municipio.gpkg").to_crs(CRS_PADRAO)
    u["geometry"] = u.geometry.buffer(0)
    return u


def parte_c3(larga):
    pop = pd.read_csv(R / "situacao-domicilio_ibge-sidra-tabela9923_2022_municipal.csv").set_index("situacao_domicilio")["populacao"]
    u = urbanizada_ibge()
    areas = {
        "MapBiomas 2024, classe Área Urbanizada (24)": float(larga.loc[2024, 24]),
        "IBGE Áreas Urbanizadas 2019, todas as classes": float(u.geometry.area.sum() / 1e6),
        "IBGE Áreas Urbanizadas 2019, só o tipo 'Área urbanizada'": float(u[u["Tipo"] == "Área urbanizada"].geometry.area.sum() / 1e6),
    }
    linhas = [{"area": nome_a, "area_km2": round(a, 4), "populacao": nome_p, "habitantes": int(pop[k]),
               "habitantes_por_km2": round(pop[k] / a, 0)}
              for nome_a, a in areas.items() for nome_p, k in (("Censo 2022, total", "Total"), ("Censo 2022, urbana", "Urbana"))]
    gravar(pd.DataFrame(linhas), "densidade-urbana_mapbiomas-ibge_2022_municipal.csv", {
        "fontes": ["data/raw/situacao-domicilio_ibge-sidra-tabela9923_2022_municipal.csv (SIDRA 9923)",
                   "data/processed/uso-solo_mapbiomas_serie-temporal_area-por-classe.csv (2024)",
                   "data/raw/vetor/areas-urbanizadas_ibge_2019_recorte-municipio.gpkg"],
        "transformacao": "habitantes / km²; área do IBGE recalculada da geometria em EPSG:31981 (buffer(0))",
        "ressalva": ("população de 2022 sobre áreas de 2024 (MapBiomas) e 2019 (IBGE); a população total inclui os "
                     "5.938 rurais, que não moram na mancha urbana; a urbana do IBGE inclui sedes de distrito fora da mancha da sede"),
    })


# ---------------------------------------------------------------- C4
def parte_c4(codigo_ibge: str):
    z = R / "vetor" / "relatorio-setorizacao-risco_sgb_2014_02-sig-uruguaiana-rs-risco.zip"
    linhas = []
    for camada in ("RS_UR_SR_CPRM", "RS_UR_SR_CPRM_atualizada"):
        g = gpd.read_file(f"zip://{z}!Shape/{camada}.shp").to_crs(CRS_PADRAO)
        for _, s in g.sort_values("NUM_SETOR").iterrows():
            linhas.append({"fonte": "SGB, setorização de risco 2014", "camada": camada, "id": s["NUM_SETOR"],
                           "local": s["LOCAL"], "data": str(s["DATA_SETOR"])[:10], "grau_risco": s["GRAU_RISCO"],
                           "area_km2": round(s.geometry.area / 1e6, 4), "area_geo_da_fonte": None})
    b = gpd.read_file(f"zip://{R / 'vetor' / 'populacao-areas-de-risco_ibge_2018_bater.zip'}")
    b = b[b["GEO_MUN"].astype(str).str.startswith(codigo_ibge)].to_crs(CRS_PADRAO)
    for _, s in b.sort_values("GEO_BATER").iterrows():
        linhas.append({"fonte": "IBGE, BATER 2018", "camada": "PARBR2018_BATER", "id": s["GEO_BATER"],
                       "local": None, "data": "2018", "grau_risco": None,
                       "area_km2": round(s.geometry.area / 1e6, 4), "area_geo_da_fonte": s["AREA_GEO"]})
    gravar(pd.DataFrame(linhas), "areas-de-risco-area_sgb-2014-ibge-bater-2018_poligono.csv", {
        "fontes": [str(z.relative_to(RAIZ)), "data/raw/vetor/populacao-areas-de-risco_ibge_2018_bater.zip"],
        "transformacao": "área da geometria reprojetada para EPSG:31981; BATER filtrado por GEO_MUN = código IBGE",
        "nota": ("o zip do SGB traz dois shapefiles (RS_UR_SR_CPRM e RS_UR_SR_CPRM_atualizada), com os mesmos 4 setores; "
                 "os dois estão na tabela. area_geo_da_fonte = campo AREA_GEO do BATER, como publicado (unidade não "
                 "declarada no arquivo)"),
    })


# ---------------------------------------------------------------- C5
def parte_c5():
    u = urbanizada_ibge()
    total = u.geometry.area.sum() / 1e6
    c = gpd.read_file(R / "vetor" / "cotas-inundacao_sgb_atual_vetorial.gpkg").to_crs(CRS_PADRAO)
    c["geometry"] = c.geometry.buffer(0)
    cotas = sorted(c["cota_cm"].unique())
    uni_u = u.geometry.union_all()
    linhas, acumulada = [], None
    for cota in cotas:
        mancha = c[c.cota_cm == cota].geometry.union_all()
        acumulada = mancha if acumulada is None else acumulada.union(mancha)
        for modo, geom in (("mancha da cota", mancha), ("união cumulativa até a cota", acumulada)):
            inter = gpd.GeoSeries([uni_u.intersection(geom)], crs=CRS_PADRAO).area.iloc[0] / 1e6
            por_dens = {}
            for dens, sub in u.groupby("Densidade"):
                a = gpd.GeoSeries([sub.geometry.union_all().intersection(geom)], crs=CRS_PADRAO).area.iloc[0] / 1e6
                por_dens[f"km2_{dens}"] = round(a, 4)
            linhas.append({"cota_cm": int(cota), "tr_anos": round(float(c.loc[c.cota_cm == cota, "tr_anos"].iloc[0]), 1),
                           "delimitacao": modo, "urbanizada_dentro_km2": round(inter, 4),
                           "pct_da_urbanizada": round(100 * inter / total, 2), **por_dens})
    gravar(pd.DataFrame(linhas), "area-urbanizada-x-manchas-sgb_ibge-2019_cota.csv", {
        "fontes": ["data/raw/vetor/areas-urbanizadas_ibge_2019_recorte-municipio.gpkg (IBGE 2019, cortado pelo limite)",
                   "data/raw/vetor/cotas-inundacao_sgb_atual_vetorial.gpkg (SGB, 4 cotas)"],
        "denominador": {"area_urbanizada_ibge_2019_km2": round(total, 4), "classes": "todas (39 polígonos)"},
        "transformacao": ("interseção da união dos polígonos urbanizados com a mancha de cada cota (feições da cota "
                          "unidas) e com a união cumulativa das cotas até a indicada; geometrias corrigidas com buffer(0); "
                          "áreas em EPSG:31981; colunas km2_<Densidade> repetem a conta por classe de densidade do IBGE"),
    })


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    a = ap.parse_args()
    larga, arq, nomes = serie_mapbiomas()
    log.info("série do MapBiomas: %s (%d anos)", arq.name, len(larga))
    parte_b(larga, arq, nomes)
    parte_c1(larga, arq, nomes)
    parte_c2(larga, arq, nomes)
    parte_c3(larga)
    parte_c4(a.codigo_ibge)
    parte_c5()


if __name__ == "__main__":
    main()
