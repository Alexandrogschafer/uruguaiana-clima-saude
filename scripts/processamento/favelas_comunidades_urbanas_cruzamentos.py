"""Favelas e Comunidades Urbanas (FCU, IBGE 2022) do município: unidades, áreas e cruzamentos — rodada A76.

Entradas (todas baixadas por scripts de download do projeto):
    data/raw/vetor/favelas-comunidades-urbanas_ibge_2022/   (scripts/download/favelas_comunidades_urbanas_ibge.py)
        poligonos_FCUs_shp.zip                     FCU setorizadas (12.348 no Brasil)
        FCUs_nao_setorizadas_shp_20260410.zip      FCU não setorizadas (revisão de 10/04/2026)
        FavelaseComunidadesUrbanas2022Setores_20250417.xlsx   setor censitário → FCU
        sidra_988{3,4,7}_*.json                    totais do SIDRA (município, UF, Brasil)
    data/raw/vetor/aglomerados-subnormais_ibge_2010-2019/    aglomerados subnormais 2010 e 2019 (comparação)
    data/raw/vulnerabilidade-censo_ibge_2022.csv   população e domicílios particulares ocupados por setor (Agregados)
    data/raw/vetor/cotas-inundacao_sgb_atual_vetorial.gpkg   manchas do SGB por cota (as da rodada A73)
    data/processed/vetorizado/linhas-de-cheia_...gpkg        zona de risco do Plano Diretor (V009, conferida)
    data/processed/vetorizado/ocupacao-urbana_...gpkg        assentamentos irregulares do Plano Diretor (V014)

Saídas em data/processed/favelas_comunidades_urbanas/, cada uma com .json irmão:
    fcu_ibge_2022_unidade.csv                     uma linha por FCU: área, setores, população, domicílios
    fcu-x-manchas-sgb_ibge-sgb_2022_cota.csv      área de FCU dentro de cada mancha do SGB (como na A73 C5)
    fcu-x-zona-risco-plano-diretor_ibge-pmu_2013-2022.csv   área de FCU dentro da zona de risco (V009)
    fcu-x-assentamentos-plano-diretor_ibge-pmu_2013-2022_pares.csv     pares que se tocam
    fcu-x-assentamentos-plano-diretor_ibge-pmu_2013-2022_resumo.csv    quantos caem dentro do outro
    fcu-x-aglomerados-subnormais_ibge_2010-2019-2022.csv   o que havia em 2010 e em 2019

População e domicílios por unidade: soma dos setores da planilha oficial setor → FCU. Só as
FCU setorizadas têm setor; as não setorizadas não têm população divulgada. A soma da população
é conferida contra o total municipal do SIDRA (tabela 9884) e o script para se não fechar.

Áreas em EPSG:31981 (CRS de trabalho, métrico); geometrias corrigidas com buffer(0). Nenhum
ponto de endereço é lido ou gravado.

Uso:
    python scripts/processamento/favelas_comunidades_urbanas_cruzamentos.py --codigo-ibge 4322400
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.append(str(RAIZ / "scripts" / "utils"))
from recorte_municipio import CRS_PADRAO  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("fcu")

R = RAIZ / "data" / "raw"
V = RAIZ / "data" / "processed" / "vetorizado"
FCU = R / "vetor" / "favelas-comunidades-urbanas_ibge_2022"
AGSN = R / "vetor" / "aglomerados-subnormais_ibge_2010-2019"
SAIDA = RAIZ / "data" / "processed" / "favelas_comunidades_urbanas"
ARQ_SETOR = R / "vulnerabilidade-censo_ibge_2022.csv"
ARQ_COTAS = R / "vetor" / "cotas-inundacao_sgb_atual_vetorial.gpkg"
ARQ_ZONA = V / "linhas-de-cheia_plano-diretor-uruguaiana_2013_vetorial_extraido-de-pdf.gpkg"
ARQ_ASSENT = V / "ocupacao-urbana_plano-diretor-uruguaiana_2013_vetorial_extraido-de-pdf.gpkg"
SCRIPT = "scripts/processamento/favelas_comunidades_urbanas_cruzamentos.py"
# fração mínima da área de um polígono dentro do outro para contar como "cai dentro"
LIMIAR_DENTRO = 0.5


def agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def rel(p: Path) -> str:
    return str(p.relative_to(RAIZ))


def gravar(df: pd.DataFrame, nome: str, meta: dict) -> Path:
    SAIDA.mkdir(parents=True, exist_ok=True)
    caminho = SAIDA / nome
    df.to_csv(caminho, index=False, encoding="utf-8")
    meta = {"arquivo": nome, "script": SCRIPT, "data_processamento": agora(), "crs_areas": CRS_PADRAO,
            "linhas": int(len(df)), **meta}
    caminho.with_suffix(".json").write_text(json.dumps(meta, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    log.info("gravado %s (%d linhas)", caminho.relative_to(RAIZ), len(df))
    return caminho


def sidra_total(tabela: int, codigo: str, variavel: str) -> int:
    d = json.loads((FCU / f"sidra_{tabela}_municipio_{codigo}.json").read_text(encoding="utf-8"))
    for r in d[1:]:
        if r["D2N"] == variavel and all(r.get(k, "Total") == "Total" for k in ("D4N", "D5N", "D6N")):
            return int(r["V"])
    raise KeyError(f"{variavel} não encontrada na tabela {tabela}")


def ler_fcu(codigo: str) -> gpd.GeoDataFrame:
    s = gpd.read_file(f"zip://{FCU / 'poligonos_FCUs_shp.zip'}!qg_2022_670_fcu_agreg.shp")
    n = gpd.read_file(f"zip://{FCU / 'FCUs_nao_setorizadas_shp_20260410.zip'}!fcu_nset_cd2022_rev.shp")
    s = s[s["cd_mun"].astype(str) == codigo].assign(setorizada="sim")
    n = n[n["cd_mun"].astype(str) == codigo].assign(setorizada="não")
    g = pd.concat([s[["cd_fcu", "nm_fcu", "setorizada", "geometry"]], n[["cd_fcu", "nm_fcu", "setorizada", "geometry"]]])
    g = gpd.GeoDataFrame(g, geometry="geometry", crs=s.crs).to_crs(CRS_PADRAO)
    g["geometry"] = g.geometry.buffer(0)
    g["area_km2"] = g.geometry.area / 1e6
    return g.sort_values("cd_fcu").reset_index(drop=True)


def unidades(g: gpd.GeoDataFrame, codigo: str) -> pd.DataFrame:
    x = pd.read_excel(FCU / "FavelaseComunidadesUrbanas2022Setores_20250417.xlsx", sheet_name="Setores_FCUs", dtype=str)
    x = x[x["CD_MUN"] == codigo]
    st = pd.read_csv(ARQ_SETOR, dtype={"cd_setor": str})
    m = x.merge(st, left_on="CD_SETOR", right_on="cd_setor", how="left")
    if m["cd_setor"].isna().any():
        raise RuntimeError(f"setores de FCU sem dado no agregado: {m.loc[m.cd_setor.isna(), 'CD_SETOR'].tolist()}")
    por = m.groupby("CD_FCU").agg(n_setores=("CD_SETOR", "count"), setores=("CD_SETOR", lambda s: ";".join(sorted(s))),
                                  populacao=("populacao_total", "sum"),
                                  domicilios_particulares_ocupados=("domicilios_particulares_ocupados", "sum"))
    u = g.drop(columns="geometry").merge(por, left_on="cd_fcu", right_index=True, how="left")
    pop_sidra = sidra_total(9884, codigo, "População residente em favelas e comunidades urbanas")
    if int(u["populacao"].sum()) != pop_sidra:
        raise RuntimeError(f"soma dos setores ({u['populacao'].sum()}) ≠ SIDRA 9884 ({pop_sidra})")
    u["densidade_hab_km2"] = (u["populacao"] / u["area_km2"]).round(0)
    return u, pop_sidra, int(st["populacao_total"].sum())


def x_manchas(g: gpd.GeoDataFrame) -> pd.DataFrame:
    """Mesma conta da A73 (C5): mancha de cada cota (feições unidas) e união cumulativa até a cota."""
    c = gpd.read_file(ARQ_COTAS).to_crs(CRS_PADRAO)
    c["geometry"] = c.geometry.buffer(0)
    linhas, acumulada = [], None
    grupos = {"todas": g, "setorizadas": g[g.setorizada == "sim"], "não setorizadas": g[g.setorizada == "não"]}
    for cota in sorted(c["cota_cm"].unique()):
        mancha = c[c.cota_cm == cota].geometry.union_all()
        acumulada = mancha if acumulada is None else acumulada.union(mancha)
        for modo, geom in (("mancha da cota", mancha), ("união cumulativa até a cota", acumulada)):
            for nome, sub in grupos.items():
                tot = sub.area_km2.sum()
                inter = sub.geometry.union_all().intersection(geom).area / 1e6
                n_toca = int(sub.geometry.intersects(geom).sum())
                linhas.append({"cota_cm": int(cota), "tr_anos": round(float(c.loc[c.cota_cm == cota, "tr_anos"].iloc[0]), 1),
                               "delimitacao": modo, "grupo_fcu": nome, "n_fcu": int(len(sub)),
                               "area_fcu_km2": round(tot, 4), "fcu_dentro_km2": round(inter, 4),
                               "pct_da_area_fcu": round(100 * inter / tot, 2) if tot else None, "n_fcu_que_tocam": n_toca})
    return pd.DataFrame(linhas)


def ler_assent() -> gpd.GeoDataFrame:
    a = gpd.read_file(ARQ_ASSENT, layer="assentamentos_irregulares").to_crs(CRS_PADRAO)
    a["geometry"] = a.geometry.buffer(0)
    a["id_pd"] = [f"PD{i:02d}" for i in range(1, len(a) + 1)]  # id nosso, na ordem da camada (a planta não numera)
    return a


def ler_zona():
    z = gpd.read_file(ARQ_ZONA, layer="zona_de_risco").to_crs(CRS_PADRAO)
    return z.geometry.buffer(0).union_all()


def x_zona(g: gpd.GeoDataFrame, a: gpd.GeoDataFrame, zona) -> pd.DataFrame:
    linhas = []
    for nome, sub in (("FCU 2022 — todas", g), ("FCU 2022 — setorizadas", g[g.setorizada == "sim"]),
                      ("FCU 2022 — não setorizadas", g[g.setorizada == "não"]),
                      ("assentamentos irregulares do Plano Diretor (2013)", a)):
        tot = sub.geometry.area.sum() / 1e6
        inter = sub.geometry.union_all().intersection(zona).area / 1e6
        linhas.append({"grupo": nome, "n_poligonos": int(len(sub)), "area_km2": round(tot, 4),
                       "dentro_da_zona_km2": round(inter, 4), "pct_dentro": round(100 * inter / tot, 2),
                       "n_que_tocam_a_zona": int(sub.geometry.intersects(zona).sum()),
                       "n_com_centroide_na_zona": int(sub.geometry.centroid.within(zona).sum())})
    return pd.DataFrame(linhas)


def x_assent(g: gpd.GeoDataFrame, a: gpd.GeoDataFrame):
    pares = []
    for _, f in g.iterrows():
        for _, s in a[a.geometry.intersects(f.geometry)].iterrows():
            i = f.geometry.intersection(s.geometry).area
            if i <= 0:
                continue
            pares.append({"cd_fcu": f.cd_fcu, "nm_fcu": f.nm_fcu, "setorizada": f.setorizada, "id_pd": s.id_pd,
                          "rotulo_no_mapa": s.get("rotulo_no_mapa"), "intersecao_m2": round(i, 1),
                          "pct_da_fcu": round(100 * i / f.geometry.area, 1), "pct_do_assentamento": round(100 * i / s.geometry.area, 1)})
    pares = pd.DataFrame(pares)
    ua, ug = a.geometry.union_all(), g.geometry.union_all()
    frac_fcu = g.geometry.intersection(ua).area / g.geometry.area
    frac_pd = a.geometry.intersection(ug).area / a.geometry.area
    resumo = pd.DataFrame([
        {"lado": "FCU 2022 (IBGE)", "n_poligonos": len(g), "n_que_tocam_o_outro": int((frac_fcu > 0).sum()),
         f"n_com_ao_menos_{int(LIMIAR_DENTRO * 100)}pct_dentro_do_outro": int((frac_fcu >= LIMIAR_DENTRO).sum()),
         "n_com_centroide_dentro_do_outro": int(g.geometry.centroid.within(ua).sum()),
         "area_km2": round(g.geometry.area.sum() / 1e6, 4), "area_em_comum_km2": round(ug.intersection(ua).area / 1e6, 4)},
        {"lado": "assentamentos irregulares do Plano Diretor (2013)", "n_poligonos": len(a),
         "n_que_tocam_o_outro": int((frac_pd > 0).sum()),
         f"n_com_ao_menos_{int(LIMIAR_DENTRO * 100)}pct_dentro_do_outro": int((frac_pd >= LIMIAR_DENTRO).sum()),
         "n_com_centroide_dentro_do_outro": int(a.geometry.centroid.within(ug).sum()),
         "area_km2": round(a.geometry.area.sum() / 1e6, 4), "area_em_comum_km2": round(ug.intersection(ua).area / 1e6, 4)},
    ])
    return pares, resumo, frac_fcu


def x_agsn(g: gpd.GeoDataFrame, codigo: str, nome_mun: str) -> pd.DataFrame:
    s10 = gpd.read_file(f"zip://{AGSN / 'SHPs_AglomeradosSubnormais2010_Limites.zip'}!AglomeradosSubnormais2010_Limites.shp")
    n10 = int((s10["CD_GEOCODM"].astype(str).str[:7] == codigo).sum())
    with zipfile.ZipFile(AGSN / "Setores_Censitarios_agsn_2010.zip") as z:
        import io
        t10 = pd.read_excel(io.BytesIO(z.read("AGSN2010Setores.xls")), sheet_name="Setores_AglomeradosSubnormais", dtype=str)
    n10_set = int((t10["CD_MUNICIP"].astype(str).str[:7] == codigo).sum())
    a19 = gpd.read_file(f"zip://{AGSN / 'base_grafica_20200519_110000.zip'}!AGSN_2019/AGSN_2019.shp")
    # a base de 2019 não traz código de município: filtra pelo nome do município e pela UF (só há um Uruguaiana no Brasil)
    a19 = a19[(a19["AGSN_NM_MU"].str.upper() == nome_mun.upper())].to_crs(CRS_PADRAO)
    a19["geometry"] = a19.geometry.buffer(0)
    u19 = a19.geometry.union_all() if len(a19) else None
    linhas = []
    for _, f in g.iterrows():
        mesmo_nome = f.nm_fcu.strip().lower() in set(a19["NM_AGSN"].str.strip().str.lower())
        frac = (f.geometry.intersection(u19).area / f.geometry.area) if u19 is not None else 0.0
        linhas.append({"cd_fcu": f.cd_fcu, "nm_fcu": f.nm_fcu, "setorizada": f.setorizada,
                       "nome_igual_em_2019": "sim" if mesmo_nome else "não",
                       "pct_da_area_sobre_agsn_2019": round(100 * frac, 1)})
    df = pd.DataFrame(linhas)
    nomes22 = set(g.nm_fcu.str.strip().str.lower())
    so_2019 = sorted(n for n in a19["NM_AGSN"].str.strip() if n.lower() not in nomes22)
    return df, {"agsn_2010_no_municipio": n10, "setores_agsn_2010_no_municipio": n10_set,
                "agsn_2019_no_municipio": int(len(a19)), "agsn_2019_sem_nome_igual_em_2022": so_2019}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--nome-municipio", default="Uruguaiana", help="só para a base de 2019, que não tem código")
    a = ap.parse_args()
    cod = a.codigo_ibge
    g = ler_fcu(cod)
    if g.empty:
        log.info("o município %s não tem favela ou comunidade urbana delimitada em 2022", cod)
    u, pop_sidra, pop_mun = unidades(g, cod)
    zona, assent = ler_zona(), ler_assent()
    # contas por unidade, para a mesma tabela
    u["zona_risco_pd_km2"] = (g.geometry.intersection(zona).area / 1e6).round(4).values
    u["pct_na_zona_risco_pd"] = (100 * g.geometry.intersection(zona).area / g.geometry.area).round(1).values
    pares, resumo, frac_fcu = x_assent(g, assent)
    u["pct_sobre_assentamentos_pd"] = (100 * frac_fcu).round(1).values
    u["n_assentamentos_pd_tocados"] = [int(((pares.cd_fcu == c).sum()) if len(pares) else 0) for c in g.cd_fcu]
    agsn, info_agsn = x_agsn(g, cod, a.nome_municipio)
    u = u.merge(agsn[["cd_fcu", "nome_igual_em_2019", "pct_da_area_sobre_agsn_2019"]], on="cd_fcu")
    dom_sidra = sidra_total(9887, cod, "Domicílios em favelas e comunidades urbanas")
    comum = {"fonte_fcu": "IBGE, Censo Demográfico 2022, Favelas e Comunidades Urbanas — resultados do universo "
                          "(ftp.ibge.gov.br/Censos/Censo_Demografico_2022/Favelas_e_comunidades_urbanas_Resultados_do_universo/)",
             "codigo_ibge": cod}
    gravar(u.round({"area_km2": 4}), "fcu_ibge_2022_unidade.csv", {
        **comum,
        "totais_sidra": {"n_fcu_9883": sidra_total(9883, cod, "Número de favelas e comunidades urbanas"),
                         "populacao_9884": pop_sidra, "domicilios_9887": dom_sidra},
        "populacao_municipio_agregados_2022": pop_mun,
        "pct_populacao_em_fcu": round(100 * pop_sidra / pop_mun, 2),
        "definicoes": {
            "populacao": "soma de V0001 dos setores da planilha oficial setor → FCU; fecha com o SIDRA 9884",
            "domicilios_particulares_ocupados": ("soma dos setores; é menor que o SIDRA 9887 (todas as espécies de "
                                                 "domicílio, inclusive não ocupados e coletivos)"),
            "setorizada": "'não' = unidade da camada de FCU não setorizadas (sem setor próprio e sem população divulgada)",
            "pct_sobre_assentamentos_pd": "% da área da FCU que cai dentro da união dos 89 assentamentos irregulares do Plano Diretor (2013)",
            "nome_igual_em_2019 / pct_da_area_sobre_agsn_2019": "comparação com a classificação preliminar de aglomerados subnormais de 2019",
        },
        "aviso": "camadas do Plano Diretor extraídas por nós da planta de 10/11/2013 (LC 3/2014), erro de posição RMS 2,75 m",
    })
    gravar(x_manchas(g), "fcu-x-manchas-sgb_ibge-sgb_2022_cota.csv", {
        **comum, "fonte_manchas": rel(ARQ_COTAS),
        "transformacao": ("interseção da união dos polígonos de FCU com a mancha de cada cota (feições unidas) e com a "
                          "união cumulativa das cotas até a indicada; mesmo método da rodada A73 (área urbanizada × manchas)"),
        "denominador": "área do grupo de FCU (todas, setorizadas ou não setorizadas)"})
    gravar(x_zona(g, assent, zona), "fcu-x-zona-risco-plano-diretor_ibge-pmu_2013-2022.csv", {
        **comum, "fonte_zona": f"{rel(ARQ_ZONA)} (camada zona_de_risco, V009, conferida 04/10/2026)",
        "fonte_assentamentos": f"{rel(ARQ_ASSENT)} (camada assentamentos_irregulares, V014, conferida 25/11/2026)"})
    gravar(pares, "fcu-x-assentamentos-plano-diretor_ibge-pmu_2013-2022_pares.csv", {
        **comum, "definicao": "pares FCU × assentamento do Plano Diretor com interseção de área > 0",
        "id_pd": "PDnn = posição na camada assentamentos_irregulares (a planta não numera os assentamentos)"})
    gravar(resumo, "fcu-x-assentamentos-plano-diretor_ibge-pmu_2013-2022_resumo.csv", {
        **comum, "limiar_dentro": LIMIAR_DENTRO,
        "definicao": ("n_que_tocam_o_outro: interseção de área > 0 com a união dos polígonos do outro lado; "
                      "n_com_ao_menos_50pct_dentro_do_outro: fração da área do polígono dentro da união do outro ≥ 0,5")})
    gravar(agsn, "fcu-x-aglomerados-subnormais_ibge_2010-2019-2022.csv", {
        **comum, **info_agsn,
        "fontes": ["IBGE, Censo 2010, Aglomerados subnormais — primeiros resultados (limites e setores)",
                   "IBGE, Aglomerados subnormais 2019 — classificação preliminar (base gráfica de 19/05/2020)"]})


if __name__ == "__main__":
    main()
