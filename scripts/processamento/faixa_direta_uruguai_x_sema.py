"""
A faixa que escoa direto ao Uruguai (ottobacia 825 da BHO) cai no Ibicuí (U050) da SEMA? Lote 153.

O capítulo 15 mede o município pela BHO da ANA em três partes (Quaraí 824, Ibicuí 826, contribuição direta ao Uruguai
825) e levanta a hipótese de que os 68 %/32 % da NT SEMA/DIPLA 002/2020 venham de somar a 825 ao Ibicuí. Aqui:

  passo 2 (primeiro, e decide se segue): a camada de bacias da SEMA reproduz a própria NT? Área do município em U050 e
          U060 contra 3.848,9 km² (68 %) e 1.836,6 km² (32 %) da NT, por duas vias: (a) o cruzamento que a própria SEMA
          publica (Municipio_por_bacia_hidrografica) e (b) o limite municipal usado na faixa (malha de setores do Censo
          2022, scripts/utils/recorte_municipio.carregar_municipio_censo2022) cruzado com as 25 bacias da SEMA;
  passo 3: faixa (ottobacia 825 ∩ município, refeita pelo mesmo caminho do lote 139: mesmo arquivo BHO nível 3, mesmo
          limite municipal, interseção simples) cruzada com as unidades da SEMA: km² e % em U050, U060, outra, nenhuma;
  passo 4: a parte da faixa fora de U050 separada em borda e conteúdo (critério abaixo).

Projeção das áreas: a Albers da NT 002/2020 (SIRGAS 2000; meridiano central -54; paralelos padrão -27 e -33; origem 0;
falso leste 500.000; falso norte 10.000.000), para comparar com a NT na mesma projeção em que ela foi calculada. A
ESRI:102033 do lote 139 é registrada ao lado para a faixa, para conferir que ela foi refeita igual (2.376,167 km²).

CRITÉRIOS FIXADOS ANTES DA MEDIÇÃO (lote 153; não mudar depois de ver o resultado):
  - passo 2 compatível com a NT: U050 do município dentro de ±2 pontos percentuais de 68 % (U060 complementar);
  - veredicto do passo 3 (sobre a faixa, % em U050): >= 95 % confirma; < 80 % não confirma; 80–95 % indeterminado;
  - borda × conteúdo (passo 4): cada parte conexa da faixa fora de U050 é BORDA se nenhum ponto dela fica a mais de
    LIMIAR_BORDA_M (500 m) da linha de limite das unidades da SEMA (fronteira de U050) — ordem de grandeza do erro de
    posição de divisores traçados em bases de 1:25.000 (BCRS25) e de 1:50.000–1:250.000 (BHO), mais a largura de
    traço de um divisor em planície; senão é CONTEÚDO. A parte da faixa que não cai em nenhuma unidade da SEMA
    (fora do polígono estadual de bacias, em geral na margem do rio Uruguai, que o limite municipal inclui e o
    limite de bacias pode não incluir) é contada à parte, e entra no veredicto como borda se cumprir o mesmo limiar.
    O veredicto final é o do passo 3 aplicado depois de descontar só a borda, com o desconto declarado.

Saídas (data/processed/, fora do git; .json irmão por scripts/utils/conferencia.py; status pendente de conferência
no mapa; não congelar):
  - faixa-direta-uruguai_sema-x-bho_atual_municipal.csv     (tabela do passo 3)
  - faixa-direta-uruguai_sema-x-bho_atual_vetorial.gpkg     (camadas: municipio, faixa, faixa_por_unidade_sema,
                                                              discordancia_partes, limite_u050)
  - faixa-direta-uruguai_sema-x-bho_atual_medicoes.json     (todos os números dos passos 2 a 4)

Uso:
    python scripts/processamento/faixa_direta_uruguai_x_sema.py --codigo-ibge 4322400
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import MultiPolygon, Polygon
from shapely.ops import unary_union

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))
import conferencia  # noqa: E402
from recorte_municipio import carregar_municipio_censo2022  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
V = RAIZ / "data" / "raw" / "vetor"
P = RAIZ / "data" / "processed"
BHO3 = V / "bacias-hidrograficas_ana-bho_nivel3_vetorial.gpkg"
SEMA_BACIAS = V / "bacias-hidrograficas_sema-rs_atual_vetorial.gpkg"
SEMA_MUN = "municipio-por-bacia_sema-rs_atual_{codigo}_vetorial.gpkg"
NT_PDF = RAIZ / "data" / "raw" / "documentos" / "parte-v" / "publica" / "sema_nt-dipla-002-municipios-bacias_2020.pdf"

# Albers da NT SEMA/DIPLA 002/2020 (parâmetros transcritos da página 2 da nota)
CRS_NT = ("+proj=aea +lat_0=0 +lon_0=-54 +lat_1=-27 +lat_2=-33 +x_0=500000 +y_0=10000000 "
          "+ellps=GRS80 +towgs84=0,0,0,0,0,0,0 +units=m +no_defs")
CRS_LOTE139 = "ESRI:102033"
OTTO_DIRETA = "825"
IBICUI, QUARAI = "U050", "U060"
# NT 002/2020, tabela "Municípios x Bacias", linha do município (transcrita; páginas da tabela com 4322400)
NT = {"U050_km2": 3848.9, "U050_pct": 68, "U060_km2": 1836.6, "U060_pct": 32, "total_km2": 5685.6}

# --- critérios fixados antes da medição
TOL_PASSO2_PP = 2.0
CONFIRMA, NAO_CONFIRMA = 95.0, 80.0
LIMIAR_BORDA_M = 500.0
AREA_MIN_PARTE_M2 = 1.0  # resto numérico de interseção abaixo disso é descartado (e somado no registro)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def km2(g) -> float:
    return float(g.area) / 1e6


def partes(g) -> list[Polygon]:
    if g.is_empty:
        return []
    if isinstance(g, Polygon):
        return [g]
    if isinstance(g, MultiPolygon):
        return list(g.geoms)
    return [x for x in getattr(g, "geoms", []) if isinstance(x, Polygon)]


def dist_max_ao_limite(parte: Polygon, limite) -> float:
    """Maior distância de um ponto da parte à linha de limite (avaliada nos vértices da borda da parte e num ponto
    interno; para polígonos finos, os vértices dominam)."""
    pts = list(parte.exterior.coords) + [parte.representative_point().coords[0]]
    from shapely.geometry import Point
    return max(limite.distance(Point(x, y)) for x, y in pts)


def veredicto(pct_u050: float) -> str:
    if pct_u050 >= CONFIRMA:
        return "confirma"
    if pct_u050 < NAO_CONFIRMA:
        return "não confirma"
    return "indeterminado"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--codigo-ibge", required=True)
    a = ap.parse_args(argv)
    cod = a.codigo_ibge
    sema_mun_path = V / SEMA_MUN.format(codigo=cod)
    for p in (BHO3, SEMA_BACIAS, sema_mun_path):
        if not p.exists():
            raise SystemExit(f"falta {p.relative_to(RAIZ)}; rodar scripts/download/bacias-hidrograficas_sema-rs.py "
                             f"--codigo-ibge {cod} (e o download da BHO)")

    # entradas, todas reprojetadas explicitamente para a Albers da NT antes de qualquer operação espacial
    mun_g = carregar_municipio_censo2022(cod)
    mun = mun_g.to_crs(CRS_NT).geometry.union_all()
    sema = gpd.read_file(SEMA_BACIAS).to_crs(CRS_NT)
    sema_mun = gpd.read_file(sema_mun_path).to_crs(CRS_NT)
    bho = gpd.read_file(BHO3)
    bho["codigo_otto"] = bho["codigo_otto"].astype(str)
    faixa_bho = bho[bho["codigo_otto"] == OTTO_DIRETA]
    if len(faixa_bho) != 1:
        raise SystemExit(f"ottobacia {OTTO_DIRETA}: esperava 1 feição, achei {len(faixa_bho)}")

    # ---------------------------------------------------------------- passo 2
    p2 = {"nt_002_2020": NT, "projecao": "Albers da NT 002/2020 (" + CRS_NT + ")",
          "criterio_compatibilidade": f"U050 dentro de ±{TOL_PASSO2_PP} p.p. de {NT['U050_pct']} %"}
    # (a) cruzamento publicado pela SEMA
    a_ = {r.codigo_bac: km2(r.geometry) for r in sema_mun.itertuples()}
    tot_a = sum(a_.values())
    p2["a_cruzamento_publicado_pela_sema"] = {
        "unidades": {k: {"km2": round(v, 3), "pct": round(100 * v / tot_a, 3)} for k, v in sorted(a_.items())},
        "total_km2": round(tot_a, 3)}
    # (b) limite municipal do livro × 25 bacias da SEMA
    b_ = {}
    for r in sema.itertuples():
        g = r.geometry.intersection(mun)
        if not g.is_empty and g.area > AREA_MIN_PARTE_M2:
            b_[r.codigo] = km2(g)
    fora_sema_mun = km2(mun.difference(sema.geometry.union_all()))
    tot_b = km2(mun)
    p2["b_limite_censo2022_x_bacias_sema"] = {
        "unidades": {k: {"km2": round(v, 3), "pct_do_municipio": round(100 * v / tot_b, 3),
                         "pct_da_parte_em_bacias": round(100 * v / sum(b_.values()), 3)} for k, v in sorted(b_.items())},
        "fora_de_qualquer_unidade_km2": round(fora_sema_mun, 3),
        "area_municipio_km2": round(tot_b, 3)}
    comp = {}
    for via, d in (("a", {k: v["pct"] for k, v in p2["a_cruzamento_publicado_pela_sema"]["unidades"].items()}),
                   ("b", {k: v["pct_da_parte_em_bacias"] for k, v in p2["b_limite_censo2022_x_bacias_sema"]["unidades"].items()})):
        dif = abs(d.get(IBICUI, 0.0) - NT["U050_pct"])
        comp[via] = {"U050_pct": d.get(IBICUI), "U060_pct": d.get(QUARAI), "dif_pp_contra_nt": round(dif, 3),
                     "compativel": dif <= TOL_PASSO2_PP, "outras_unidades": sorted(set(d) - {IBICUI, QUARAI})}
    p2["comparacao"] = comp
    p2["compativel_com_a_nt"] = all(c["compativel"] for c in comp.values())
    log.info("passo 2: %s", json.dumps(comp, ensure_ascii=False))

    med = {"codigo_ibge": cod, "lote": "153",
           "criterios_fixados_antes": {"passo2_tolerancia_pp": TOL_PASSO2_PP, "confirma_pct_u050_min": CONFIRMA,
                                       "nao_confirma_pct_u050_abaixo": NAO_CONFIRMA, "limiar_borda_m": LIMIAR_BORDA_M},
           "passo2": p2}

    if not p2["compativel_com_a_nt"]:
        # critério do lote: a camada não sustenta a NT; a hipótese fica em aberto e nada mais é medido
        med["veredicto"] = "não avaliado: a camada da SEMA não reproduz a NT 002/2020 (passo 2)"
        s_med = P / "faixa-direta-uruguai_sema-x-bho_atual_medicoes.json"
        conferencia.gravar_json_produto(s_med, json.loads(json.dumps(med, default=float)))
        print(json.dumps(med, ensure_ascii=False, indent=1, default=float))
        return 0

    # ---------------------------------------------------------------- passo 3
    faixa_ll = faixa_bho.geometry.iloc[0]
    faixa_139 = km2(gpd.GeoSeries([faixa_bho.to_crs(mun_g.crs).geometry.iloc[0].intersection(mun_g.geometry.iloc[0])],
                                  crs=mun_g.crs).to_crs(CRS_LOTE139).iloc[0])
    faixa = gpd.GeoSeries([faixa_ll], crs=faixa_bho.crs).to_crs(CRS_NT).iloc[0].intersection(mun)
    area_faixa = km2(faixa)
    linhas, geoms = [], []
    for r in sema.itertuples():
        g = r.geometry.intersection(faixa)
        if g.is_empty or g.area <= AREA_MIN_PARTE_M2:
            continue
        linhas.append({"unidade_sema": r.codigo, "nome_sema": r.nome, "area_km2": km2(g)})
        geoms.append(g)
    nenhuma = faixa.difference(sema.geometry.union_all())
    if nenhuma.area > AREA_MIN_PARTE_M2:
        linhas.append({"unidade_sema": "nenhuma", "nome_sema": "fora de qualquer unidade da SEMA", "area_km2": km2(nenhuma)})
        geoms.append(nenhuma)
    t3 = pd.DataFrame(linhas)
    t3["pct_da_faixa"] = 100 * t3["area_km2"] / area_faixa
    ordem = {IBICUI: 0, QUARAI: 1, "nenhuma": 3}
    t3["_o"] = t3["unidade_sema"].map(lambda x: ordem.get(x, 2))
    t3 = t3.sort_values(["_o", "unidade_sema"]).drop(columns="_o").reset_index(drop=True)
    pct = dict(zip(t3["unidade_sema"], t3["pct_da_faixa"]))
    p3 = {"faixa": f"ottobacia {OTTO_DIRETA} (BHO 6.2.4 nível 3) ∩ município (malha de setores do Censo 2022)",
          "faixa_km2_albers_nt": round(area_faixa, 3), "faixa_km2_esri102033_conferencia_lote139": round(faixa_139, 3),
          "por_unidade": t3.round(3).to_dict("records"), "soma_pct": round(float(t3["pct_da_faixa"].sum()), 4),
          "pct_u050": round(pct.get(IBICUI, 0.0), 3), "veredicto_bruto": veredicto(pct.get(IBICUI, 0.0))}
    med["passo3"] = p3
    log.info("passo 3: U050 %.2f %% da faixa -> %s", p3["pct_u050"], p3["veredicto_bruto"])

    # ---------------------------------------------------------------- passo 4
    u050 = sema.loc[sema["codigo"] == IBICUI].geometry.iloc[0]
    limite = u050.boundary  # a linha de limite de U050 (com U060, com outras unidades e com o exterior)
    fora_u050 = faixa.difference(u050)
    reg = []
    for i, pt in enumerate(partes(fora_u050)):
        if pt.area <= AREA_MIN_PARTE_M2:
            continue
        dmax = dist_max_ao_limite(pt, limite)
        # unidade da SEMA em que a parte cai (maior interseção), ou "nenhuma"
        cands = [(r.codigo, r.geometry.intersection(pt).area) for r in sema.itertuples() if r.geometry.intersects(pt)]
        cands = [c for c in cands if c[1] > AREA_MIN_PARTE_M2]
        und = max(cands, key=lambda c: c[1])[0] if cands else "nenhuma"
        reg.append({"parte": i, "unidade_sema": und, "area_km2": km2(pt), "perimetro_km": pt.length / 1000,
                    "largura_media_m": 2 * pt.area / pt.length if pt.length else 0.0,
                    "dist_max_ao_limite_u050_m": dmax,
                    "tipo": "borda" if dmax <= LIMIAR_BORDA_M else "conteúdo", "geometry": pt})
    disc = gpd.GeoDataFrame(reg, geometry="geometry", crs=CRS_NT) if reg else gpd.GeoDataFrame(
        columns=["parte", "unidade_sema", "area_km2", "perimetro_km", "largura_media_m", "dist_max_ao_limite_u050_m",
                 "tipo", "geometry"], geometry="geometry", crs=CRS_NT)
    borda = float(disc.loc[disc["tipo"] == "borda", "area_km2"].sum())
    conteudo = float(disc.loc[disc["tipo"] == "conteúdo", "area_km2"].sum())
    fora_total = km2(fora_u050)
    u050_km2 = area_faixa * pct.get(IBICUI, 0.0) / 100
    base_desc = area_faixa - borda
    pct_desc = 100 * u050_km2 / base_desc if base_desc > 0 else 0.0
    # distribuição das distâncias (ponderada por área) para dizer a "distância típica"
    dist_tipica = None
    if len(disc):
        d = disc.sort_values("dist_max_ao_limite_u050_m")
        acum = d["area_km2"].cumsum() / d["area_km2"].sum()
        dist_tipica = float(d.loc[acum >= 0.5, "dist_max_ao_limite_u050_m"].iloc[0])
    sens = {}
    for lim in (250.0, 500.0, 1000.0, 2000.0):
        b = float(disc.loc[disc["dist_max_ao_limite_u050_m"] <= lim, "area_km2"].sum()) if len(disc) else 0.0
        sens[f"{int(lim)}_m"] = {"borda_km2": round(b, 3), "conteudo_km2": round(fora_total - b, 3),
                                 "pct_u050_descontada_a_borda": round(100 * u050_km2 / (area_faixa - b), 3)}
    p4 = {"fora_de_u050_km2": round(fora_total, 3), "fora_de_u050_pct_da_faixa": round(100 * fora_total / area_faixa, 3),
          "n_partes": int(len(disc)), "borda_km2": round(borda, 3), "conteudo_km2": round(conteudo, 3),
          "descartado_abaixo_de_1_m2_km2": round(fora_total - borda - conteudo, 6),
          "dist_max_mediana_ponderada_por_area_m": None if dist_tipica is None else round(dist_tipica, 1),
          "maiores_partes": disc.drop(columns="geometry").sort_values("area_km2", ascending=False).head(15).round(3).to_dict("records"),
          "pct_u050_descontada_a_borda": round(pct_desc, 3),
          "desconto_declarado": f"{round(borda, 3)} km² de borda retirados da base da faixa ({round(area_faixa, 3)} km²)",
          "veredicto_final": veredicto(pct_desc),
          "sensibilidade_ao_limiar_informativa": sens}
    med["passo4"] = p4
    med["veredicto"] = p4["veredicto_final"]
    log.info("passo 4: fora de U050 %.3f km² (borda %.3f, conteúdo %.3f); U050 descontada a borda %.2f %% -> %s",
             fora_total, borda, conteudo, pct_desc, p4["veredicto_final"])

    # ---------------------------------------------------------------- gravação
    entradas = {str(p.relative_to(RAIZ)): sha256(p) for p in (BHO3, SEMA_BACIAS, sema_mun_path, NT_PDF)}
    base = {"script": "scripts/processamento/faixa_direta_uruguai_x_sema.py", "lote": "153",
            "status": conferencia.STATUS_PENDENTE + " no mapa; não congelar",
            "fonte": "SEMA-RS/DRH (bacias hidrográficas do RS e cruzamento município × bacia, IEDE-RS); ANA BHO 6.2.4 "
                     "nível 3; IBGE malha de setores do Censo 2022; NT SEMA/DIPLA 002/2020",
            "entradas_sha256": entradas, "projecao_area": CRS_NT,
            "criterios_fixados_antes": med["criterios_fixados_antes"],
            "limites": [
                "a camada da SEMA na IEDE é posterior à NT (item do portal da camada de limites criado em 2025-08-21 e "
                "modificado em 2026-09-01; o da camada de bacias não é público); a NT usou a BCRS25 v1.0 (2018)",
                "o limite municipal aqui é o do Censo 2022 (IBGE), não o da BCRS25 que a NT usou",
                "a faixa vem da BHO (ANA), as unidades da SEMA de outra base: divisores não coincidem no traço; a "
                "separação borda × conteúdo usa um limiar fixado antes (500 m), não uma medida de erro das bases"],
            "data_processamento": datetime.now(timezone.utc).isoformat(timespec="seconds")}

    s_csv = P / "faixa-direta-uruguai_sema-x-bho_atual_municipal.csv"
    r = conferencia.gravar_produto(s_csv, lambda p: t3.round(3).to_csv(p, index=False), {
        **base, "descricao": f"faixa de contribuição direta ao rio Uruguai (ottobacia {OTTO_DIRETA}) no município {cod}, "
                             "por unidade de planejamento hidrográfico da SEMA-RS",
        "colunas": {"unidade_sema": "código SEMA (G/L/U) ou 'nenhuma'", "area_km2": "km² na Albers da NT 002/2020",
                    "pct_da_faixa": "% da área da faixa"}})
    log.info("csv: %s (%s)", s_csv.name, r)

    def escrever_gpkg(p: Path) -> None:
        gpd.GeoDataFrame({"codigo_ibge": [cod], "area_km2": [round(tot_b, 3)]}, geometry=[mun], crs=CRS_NT).to_file(p, layer="municipio", driver="GPKG")
        gpd.GeoDataFrame({"codigo_otto": [OTTO_DIRETA], "area_km2": [round(area_faixa, 3)]}, geometry=[faixa], crs=CRS_NT).to_file(p, layer="faixa", driver="GPKG")
        gpd.GeoDataFrame(t3.round(3), geometry=geoms, crs=CRS_NT).to_file(p, layer="faixa_por_unidade_sema", driver="GPKG")
        disc.round(3).to_file(p, layer="discordancia_partes", driver="GPKG")
        gpd.GeoDataFrame({"codigo": [IBICUI]}, geometry=[limite.intersection(mun.buffer(5000))], crs=CRS_NT).to_file(p, layer="limite_u050", driver="GPKG")
    s_gpkg = P / "faixa-direta-uruguai_sema-x-bho_atual_vetorial.gpkg"
    r = conferencia.gravar_produto(s_gpkg, escrever_gpkg, {
        **base, "descricao": "camadas do cruzamento (município, faixa, faixa por unidade SEMA, partes fora de U050 "
                             "classificadas em borda/conteúdo, limite de U050 junto ao município)",
        "crs": "Albers da NT 002/2020 (proj4 em projecao_area)"})
    log.info("gpkg: %s (%s)", s_gpkg.name, r)

    s_med = P / "faixa-direta-uruguai_sema-x-bho_atual_medicoes.json"
    r = conferencia.gravar_json_produto(s_med, json.loads(json.dumps({**base, **med}, default=float)))
    log.info("medições: %s (%s)", s_med.name, r)
    print(json.dumps({k: med[k] for k in ("passo2", "passo3", "passo4", "veredicto")}, ensure_ascii=False, indent=1, default=float))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError) as erro:
        raise SystemExit(f"ERRO: {erro}")
