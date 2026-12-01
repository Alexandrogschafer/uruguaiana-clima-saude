"""
Medições da Parte V do livro (lote 139): a bacia do rio Uruguai nos três países, a
área a montante da régua de Uruguaiana e a repartição do município entre as bacias
do Ibicuí e do Quaraí. Só mede: não escolhe entre valores divergentes.

Entradas (todas em data/raw/vetor/, baixadas pelos scripts indicados):
  - HydroBASINS v1c, unidade de nível 3 que contém a estação (641), níveis 4 e 12
    (scripts/download/bacias_hydrobasins_gee.py);
  - Natural Earth 10 m v5, países (limites nacionais; já no repositório);
  - IBGE, limites das UF (conferência da parte brasileira);
  - ANA: Região Hidrográfica do Uruguai e ottobacia 82 da BHO
    (scripts/download/bacia_uruguai_referencias_ana.py);
  - BHO 6.2.4 nível 3, recortada em torno do município (scripts/download/hidrologia_bho.py);
  - malha de setores do Censo 2022 dissolvida pelo código IBGE
    (scripts/utils/recorte_municipio.carregar_municipio_censo2022).

Projeção das áreas: South America Albers Equal Area Conic (ESRI:102033), equivalente
de área; nenhuma área é calculada em graus. A área do município também é dada em
EPSG:31981 (UTM 21S, a projeção de trabalho do projeto, que NÃO é equivalente), só
para ligar com as bases de área já medidas no projeto.

Delimitação da bacia inteira (passo 1). No HydroBASINS o baixo Uruguai, abaixo de
Fray Bentos, é tratado como estuário (costa), então a bacia não tem um código
Pfafstetter único: a unidade de nível 4 6418 é o Uruguai até a cabeça do estuário;
6416 é o Río Negro; 6417 e 6419 são as unidades costeiras das duas margens do
estuário do Uruguai. O critério usado aqui:
  bacia = níveis-4 6416, 6417, 6418, 6419
        + unidades de nível 12 da 6415 que deságuam (sumidouro, NEXT_DOWN = 0) no
          estuário do Uruguai a montante de Punta Gorda, com o ponto representativo
          do sumidouro a norte de -33,92° e a oeste de -58,0° (margem uruguaia entre a
          foz do Río Negro e Punta Gorda), e as unidades que drenam para elas.
O espelho d'água do estuário (lacuna entre as unidades) fica fora, como na fonte.

Montante da estação (passo 2). Método: soma das unidades HydroBASINS de nível 12 a
montante pela topologia NEXT_DOWN (a mesma relação que a codificação Pfafstetter
resume). Unidade de partida: entre as unidades de nível 12 a até RAIO_ESTACAO_KM da
estação, a de maior UP_AREA (a unidade do canal principal, não um afluente lateral).
A unidade de partida inteira entra na conta; parte dela fica a jusante da régua, e
essa sobra é declarada no .json.

Repartição do município (passo 3): ottobacias de nível 3 da BHO 824 (Quaraí), 826
(Ibicuí) e 825 (contribuição direta ao Uruguai entre as duas fozes), interseção com o
limite do Censo 2022.

Saídas (data/processed/, fora do git; .json irmão por scripts/utils/conferencia.py):
  - bacia_uruguai_tres_paises.gpkg          (camadas: bacia, bacia_por_pais, montante_77150000, estacao)
  - bacia_uruguai_tres_paises_medicoes.json (todos os números, produto que é o próprio .json)
  - uruguaiana_reparticao_bacias_bho.csv    (passo 3)

Uso:
  python scripts/processamento/bacia_uruguai_tres_paises.py --codigo-ibge 4322400 --estacao 77150000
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
from shapely.geometry import Point, box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))
import conferencia  # noqa: E402
from recorte_municipio import carregar_municipio_censo2022  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
V = RAIZ / "data" / "raw" / "vetor"
P = RAIZ / "data" / "processed"
CRS_AREA = "ESRI:102033"  # South America Albers Equal Area Conic
HB = str(V / "bacias_hydrobasins-v1c-gee_pfaf641_nivel{n:02d}.gpkg")
PAISES = V / "paises_natural-earth_v5_10m.gpkg"
UFS = V / "limites-uf_ibge-malhas_atual_vetorial.gpkg"
RH = V / "regiao-hidrografica-uruguai_ana-snirh_atual_vetorial.gpkg"
BHO82 = V / "ottobacia-82-uruguai_ana-bho_nivel2_vetorial.gpkg"
BHO3 = V / "bacias-hidrograficas_ana-bho_nivel3_vetorial.gpkg"
NIVEL4_URUGUAI = ("6416", "6417", "6418", "6419")
NIVEL4_COSTA_PARCIAL = "6415"
PUNTA_GORDA_LAT, ESTUARIO_LON_MAX = -33.92, -58.0
RAIO_ESTACAO_KM = 5.0
# estação 77150000, inventário HidroInventario da ANA consultado em 2026-11-30
ESTACOES = {"77150000": {"lat": -29.7486, "lon": -57.0886, "area_drenagem_inventario_km2": 190000,
                         "rio": "RIO URUGUAI", "nome": "URUGUAIANA", "ultima_atualizacao_inventario": "2024-08-04",
                         "fonte": "ANA, HidroInventario (telemetriaws1.ana.gov.br/ServiceANA.asmx/HidroInventario?"
                                  "codEstDE=77150000&codEstATE=77150000), acesso 2026-11-30"}}
OTTO_IBICUI, OTTO_QUARAI, OTTO_DIRETA = "826", "824", "825"
NOMES_PAIS = {"BRA": "Brasil", "ARG": "Argentina", "URY": "Uruguai", "PRY": "Paraguai",
              "BRI": "Ilha Brasileira (área em litígio Brasil–Uruguai; feição própria no Natural Earth)"}
LIVRO = {"literatura_aprox_km2": 385000, "sgb_sig_km2": 349843}
REFS_REPARTICAO = {
    "SEMA/DIPLA NT 002/2020": {"ibicui_pct": 68.0, "quarai_pct": 32.0, "area_total_km2": 5685.6},
    "MPRS": {"ibicui_pct": 71.15, "quarai_pct": 28.85, "area_total_km2": None},
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def km2(geo, crs="EPSG:4326") -> float:
    """Área em km² na projeção equivalente; geometria shapely solta é lida no crs dado (padrão lon/lat)."""
    s = gpd.GeoSeries([geo], crs=crs) if not isinstance(geo, (gpd.GeoSeries, gpd.GeoDataFrame)) else geo
    return float(s.to_crs(CRS_AREA).area.sum() / 1e6)


def sumidouro(ids: pd.Series, prox: dict) -> dict:
    """HYBAS_ID -> HYBAS_ID do sumidouro (unidade com NEXT_DOWN = 0) de cada cadeia."""
    memo: dict[int, int] = {}
    for i in ids:
        cadeia = []
        j = i
        while j not in memo and prox.get(j, 0) != 0:
            cadeia.append(j)
            j = prox[j]
        fim = memo.get(j, j)
        for k in cadeia + [j]:
            memo[k] = fim
    return memo


def a_montante(alvo: int, prox: dict) -> set[int]:
    filhos: dict[int, list[int]] = {}
    for k, v in prox.items():
        filhos.setdefault(v, []).append(k)
    vistos, pilha = set(), [alvo]
    while pilha:
        x = pilha.pop()
        if x in vistos:
            continue
        vistos.add(x)
        pilha.extend(filhos.get(x, []))
    return vistos


def passo1(n12: gpd.GeoDataFrame, n4: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, dict]:
    n12 = n12.copy()
    n12["p4"] = n12["PFAF_ID"].astype(str).str[:4]
    prox = dict(zip(n12["HYBAS_ID"].astype(int), n12["NEXT_DOWN"].astype(int)))
    sink = sumidouro(n12["HYBAS_ID"].astype(int), prox)
    n12["sumidouro"] = n12["HYBAS_ID"].astype(int).map(sink)
    pts = n12.set_index("HYBAS_ID").geometry.representative_point()
    costa = n12[n12["p4"] == NIVEL4_COSTA_PARCIAL]
    sinks_est = {s for s in costa["sumidouro"].unique()
                 if pts[s].y >= PUNTA_GORDA_LAT and pts[s].x <= ESTUARIO_LON_MAX}
    sel = n12[n12["p4"].isin(NIVEL4_URUGUAI) | n12["sumidouro"].isin(sinks_est)].copy()
    extra = sel[sel["p4"] == NIVEL4_COSTA_PARCIAL]
    bacia = gpd.GeoDataFrame({"nome": ["bacia do rio Uruguai (HydroBASINS v1c, critério do lote 139)"]},
                             geometry=[sel.geometry.union_all()], crs=n12.crs)
    # conferência interna: soma das geometrias de nível 12 x SUB_AREA declarado x soma dos níveis 4
    info = {
        "criterio": f"níveis-4 {', '.join(NIVEL4_URUGUAI)} + {len(extra)} unidades de nível 12 da {NIVEL4_COSTA_PARCIAL} "
                    f"({len(sinks_est)} sumidouros no estuário a norte de {PUNTA_GORDA_LAT}° e a oeste de "
                    f"{ESTUARIO_LON_MAX}°)",
        "n_unidades_nivel12": int(len(sel)),
        "area_km2": round(km2(bacia), 1),
        "soma_sub_area_declarada_km2": round(float(sel["SUB_AREA"].sum()), 1),
        "por_unidade_nivel4_km2": {k: round(km2(s.geometry), 1) for k, s in sel.groupby("p4")},
        "sub_area_nivel4_declarada_km2": {str(r.PFAF_ID): float(r.SUB_AREA) for r in n4.itertuples()
                                          if str(r.PFAF_ID) in NIVEL4_URUGUAI},
        "area_6415_incluida_km2": round(km2(extra.geometry), 1) if len(extra) else 0.0,
    }
    return bacia, info


def por_pais(bacia: gpd.GeoDataFrame, paises: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, dict]:
    paises = paises.to_crs(bacia.crs)
    linhas = []
    for r in paises.itertuples():
        g = bacia.geometry.iloc[0].intersection(r.geometry)
        if g.is_empty:
            continue
        linhas.append({"pais_cod": r.ADM0_A3, "pais": NOMES_PAIS.get(r.ADM0_A3, r.NAME), "geometry": g})
    resto = bacia.geometry.iloc[0].difference(paises.geometry.union_all())
    linhas.append({"pais_cod": "---", "pais": "fora dos polígonos de país do Natural Earth (borda/água)", "geometry": resto})
    gdf = gpd.GeoDataFrame(linhas, crs=bacia.crs)
    gdf["area_km2"] = gdf.to_crs(CRS_AREA).area / 1e6
    total = km2(bacia)
    gdf["pct_da_bacia"] = 100 * gdf["area_km2"] / total
    gdf["fonte_limites"] = "Natural Earth 1:10m v5 (admin 0 countries)"
    return gdf, {r.pais_cod: {"pais": r.pais, "area_km2": round(r.area_km2, 1), "pct": round(r.pct_da_bacia, 2)}
                 for r in gdf.itertuples()}


def conferencia_brasil(bacia: gpd.GeoDataFrame) -> dict:
    ufs = gpd.read_file(UFS)
    brasil = ufs.to_crs(bacia.crs).geometry.union_all()
    hb_br = bacia.geometry.iloc[0].intersection(brasil)
    rh = gpd.read_file(RH).to_crs(bacia.crs).geometry.iloc[0]
    b82 = gpd.read_file(BHO82)
    b82_g = b82.to_crs(bacia.crs).geometry.iloc[0]
    b82_br = b82_g.intersection(brasil)
    return {
        "hydrobasins_parte_brasileira_limite_ibge_km2": round(km2(hb_br), 1),
        "ana_regiao_hidrografica_uruguai_km2": round(km2(rh), 1),
        "bho_ottobacia_82_inteira_km2": round(km2(b82_g), 1),
        "bho_ottobacia_82_atributo_wts_gm_area_km2": round(float(b82["wts_gm_area"].iloc[0]), 1),
        "bho_ottobacia_82_parte_brasileira_limite_ibge_km2": round(km2(b82_br), 1),
        "sobreposicao_hydrobasins_br_x_rh_km2": round(km2(hb_br.intersection(rh)), 1),
        "hydrobasins_br_fora_da_rh_km2": round(km2(hb_br.difference(rh)), 1),
        "rh_fora_da_hydrobasins_km2": round(km2(rh.difference(hb_br)), 1),
        "sobreposicao_hydrobasins_inteira_x_bho82_km2": round(km2(bacia.geometry.iloc[0].intersection(b82_g)), 1),
        "limites_brasil": "IBGE, limites das UF (união), data/raw/vetor/limites-uf_ibge-malhas_atual_vetorial.gpkg",
    }


def passo2(n12: gpd.GeoDataFrame, est: dict, area_bacia: float) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame, dict]:
    ponto = gpd.GeoSeries([Point(est["lon"], est["lat"])], crs="EPSG:4326")
    p_m = ponto.to_crs("EPSG:31981").iloc[0]
    n12m = n12.to_crs("EPSG:31981")
    perto = n12[n12m.distance(p_m) <= RAIO_ESTACAO_KM * 1000]
    alvo = perto.sort_values("UP_AREA", ascending=False).iloc[0]
    contem = n12[n12.contains(ponto.iloc[0])]
    prox = dict(zip(n12["HYBAS_ID"].astype(int), n12["NEXT_DOWN"].astype(int)))
    ids = a_montante(int(alvo.HYBAS_ID), prox)
    sel = n12[n12["HYBAS_ID"].astype(int).isin(ids)]
    poli = gpd.GeoDataFrame({"nome": [f"área a montante da unidade HydroBASINS {int(alvo.HYBAS_ID)} (estação)"]},
                            geometry=[sel.geometry.union_all()], crs=n12.crs)
    area = km2(poli)
    unidade = n12[n12["HYBAS_ID"] == alvo.HYBAS_ID]
    # quanto da unidade de partida fica a jusante da régua: parte da unidade ao sul do paralelo da estação
    # (o rio corre de NE para SW neste trecho; aproximação declarada, só para dimensionar a sobra)
    sul = unidade.geometry.iloc[0].intersection(box(-90, -60, 0, est["lat"]))
    est_gdf = gpd.GeoDataFrame([{"codigo": k, **{kk: vv for kk, vv in est.items() if kk != "fonte"}}
                                for k in [est["codigo"]]], geometry=[ponto.iloc[0]], crs="EPSG:4326")
    info = {
        "estacao": {k: v for k, v in est.items()},
        "metodo": "soma das unidades HydroBASINS v1c de nível 12 a montante pela topologia NEXT_DOWN "
                  "(acumulação por unidade; não foi usada grade de acumulação de fluxo)",
        "unidade_de_partida": {"HYBAS_ID": int(alvo.HYBAS_ID), "PFAF_ID": int(alvo.PFAF_ID),
                               "SUB_AREA_km2": float(alvo.SUB_AREA), "UP_AREA_declarada_km2": float(alvo.UP_AREA),
                               "criterio": f"maior UP_AREA entre as unidades a até {RAIO_ESTACAO_KM} km da estação",
                               "unidade_que_contem_o_ponto": [int(x) for x in contem["HYBAS_ID"]],
                               "area_da_unidade_ao_sul_do_paralelo_da_estacao_km2": round(km2(sul), 1)},
        "n_unidades": int(len(sel)),
        "area_km2": round(area, 1),
        "proporcao_da_bacia_pct": round(100 * area / area_bacia, 2),
        "proporcao_sobre_area_inventario_ana_pct": round(100 * est["area_drenagem_inventario_km2"] / area_bacia, 2),
        "limiar_frase_livro_pct": 70,
        "frase_livro": "quase toda a bacia está acima de Uruguaiana",
    }
    info["frase_precisa_mudar"] = info["proporcao_da_bacia_pct"] < 70
    return poli, est_gdf, info


def passo3(codigo_ibge: str) -> tuple[pd.DataFrame, dict]:
    mun = carregar_municipio_censo2022(codigo_ibge)
    bho = gpd.read_file(BHO3).to_crs(mun.crs)
    m = mun.geometry.iloc[0]
    area_mun = km2(mun.geometry)
    linhas = []
    for r in bho.itertuples():
        g = r.geometry.intersection(m)
        if g.is_empty:
            continue
        linhas.append({"codigo_otto": r.codigo_otto, "area_km2": km2(g, mun.crs)})
    df = pd.DataFrame(linhas).groupby("codigo_otto", as_index=False)["area_km2"].sum()
    coberto = df["area_km2"].sum()
    rot = {OTTO_IBICUI: "Ibicuí (ottobacia 826)", OTTO_QUARAI: "Quaraí (ottobacia 824)",
           OTTO_DIRETA: "contribuição direta ao Uruguai entre as fozes do Quaraí e do Ibicuí (ottobacia 825)"}
    df["bacia"] = df["codigo_otto"].map(rot).fillna("outra ottobacia")
    df["pct_do_municipio"] = 100 * df["area_km2"] / area_mun
    a = dict(zip(df["codigo_otto"], df["area_km2"]))
    ib, qu, di = a.get(OTTO_IBICUI, 0.0), a.get(OTTO_QUARAI, 0.0), a.get(OTTO_DIRETA, 0.0)
    cen = {
        "so_ibicui_e_quarai_hidrologicos": {"ibicui_pct": 100 * ib / (ib + qu), "quarai_pct": 100 * qu / (ib + qu),
                                            "base_km2": ib + qu},
        "direta_825_somada_ao_ibicui": {"ibicui_pct": 100 * (ib + di) / coberto, "quarai_pct": 100 * qu / coberto,
                                        "base_km2": coberto},
        "direta_825_somada_ao_quarai": {"ibicui_pct": 100 * ib / coberto, "quarai_pct": 100 * (qu + di) / coberto,
                                        "base_km2": coberto},
    }
    comp = {}
    for nome, c in cen.items():
        comp[nome] = {ref: round(abs(c["ibicui_pct"] - v["ibicui_pct"]), 2) for ref, v in REFS_REPARTICAO.items()}
    info = {
        "limite_municipal": f"IBGE, malha de setores do Censo 2022 dissolvida por CD_MUN={codigo_ibge}",
        "ottobacias": "BHO 6.2.4 nível 3 (ANA), data/raw/vetor/bacias-hidrograficas_ana-bho_nivel3_vetorial.gpkg",
        "projecao_area": CRS_AREA,
        "area_municipio_km2": round(area_mun, 3),
        "area_municipio_epsg31981_km2": round(float(mun.geometry.area.sum() / 1e6), 3),
        "area_coberta_pelas_ottobacias_km2": round(coberto, 3),
        "por_ottobacia_km2": {k: round(v, 3) for k, v in a.items()},
        "cenarios_pct": {k: {kk: round(vv, 2) for kk, vv in v.items()} for k, v in cen.items()},
        "referencias": REFS_REPARTICAO,
        "diferenca_absoluta_pontos_percentuais_ibicui": comp,
    }
    return df, info


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--estacao", default="77150000")
    a = ap.parse_args(argv)
    if a.estacao not in ESTACOES:
        raise SystemExit(f"estação {a.estacao} sem coordenada de inventário registrada em ESTACOES")
    est = {"codigo": a.estacao, **ESTACOES[a.estacao]}
    for f in (HB.format(n=4), HB.format(n=12), PAISES, UFS, RH, BHO82, BHO3):
        if not Path(f).exists():
            raise SystemExit(f"entrada ausente: {f} (rode o script de download indicado no docstring)")
    n4 = gpd.read_file(HB.format(n=4))
    n12 = gpd.read_file(HB.format(n=12))
    bacia, i1 = passo1(n12, n4)
    pp, i_pais = por_pais(bacia, gpd.read_file(PAISES))
    i_br = conferencia_brasil(bacia)
    mont, est_gdf, i2 = passo2(n12, est, i1["area_km2"])
    mont["area_km2"] = i2["area_km2"]
    bacia["area_km2"] = i1["area_km2"]
    df3, i3 = passo3(a.codigo_ibge)

    entradas = {str(Path(f).relative_to(RAIZ)): sha256(Path(f)) for f in
                (HB.format(n=4), HB.format(n=12), PAISES, UFS, RH, BHO82, BHO3)}
    base = {"script": "scripts/processamento/bacia_uruguai_tres_paises.py", "lote": "139",
            "status": "rascunho para conferência no mapa; não congelar",
            "projecao_area": f"{CRS_AREA} (South America Albers Equal Area Conic, equivalente de área)",
            "entradas_sha256": entradas}

    def escrever_gpkg(p: Path) -> None:
        bacia.to_file(p, layer="bacia", driver="GPKG")
        pp.to_file(p, layer="bacia_por_pais", driver="GPKG")
        mont.to_file(p, layer=f"montante_{a.estacao}", driver="GPKG")
        est_gdf.to_file(p, layer="estacao", driver="GPKG")

    s1 = P / "bacia_uruguai_tres_paises.gpkg"
    r = conferencia.gravar_produto(s1, escrever_gpkg, {
        **base, "descricao": "bacia do rio Uruguai nos três países (HydroBASINS v1c), partes por país e área a "
                             f"montante da estação {a.estacao}; EPSG:4326 como a fonte",
        "fonte": "HydroSHEDS/HydroBASINS v1c (catálogo do Earth Engine); limites nacionais Natural Earth 10 m v5",
        "camadas": ["bacia", "bacia_por_pais", f"montante_{a.estacao}", "estacao"],
        "criterio_bacia": i1["criterio"], "fonte_limites_nacionais": "Natural Earth 1:10m v5 (admin 0 countries)"})
    log.info("gpkg: %s (%s)", s1.name, r)

    s3 = P / "uruguaiana_reparticao_bacias_bho.csv"
    r = conferencia.gravar_produto(s3, lambda p: df3.round(3).to_csv(p, index=False), {
        **base, "descricao": f"área do município {a.codigo_ibge} por ottobacia de nível 3 da BHO (Ibicuí, Quaraí, "
                             "contribuição direta ao Uruguai)", "fonte": "ANA BHO 6.2.4; IBGE Censo 2022",
        "colunas": {"area_km2": f"km² em {CRS_AREA}", "pct_do_municipio": "% da área do município (Censo 2022)"}})
    log.info("csv: %s (%s)", s3.name, r)

    med = {**base,
           "descricao": "números dos passos 1 a 3 do lote 139 (bacia do Uruguai, montante da régua, repartição do município)",
           "passo1_bacia": i1, "passo1_por_pais": i_pais, "passo1_conferencia_brasil": i_br,
           "passo1_comparacao_livro_km2": {**LIVRO, "medicao_lote139_hydrobasins_km2": i1["area_km2"],
                                           "bho_ottobacia_82_km2": i_br["bho_ottobacia_82_inteira_km2"],
                                           "diferenca_hydrobasins_menos_literatura_pct": round(
                                               100 * (i1["area_km2"] - LIVRO["literatura_aprox_km2"]) / LIVRO["literatura_aprox_km2"], 2),
                                           "diferenca_hydrobasins_menos_sgb_pct": round(
                                               100 * (i1["area_km2"] - LIVRO["sgb_sig_km2"]) / LIVRO["sgb_sig_km2"], 2)},
           "passo2_montante": i2, "passo3_reparticao": i3,
           "data_processamento": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    s2 = P / "bacia_uruguai_tres_paises_medicoes.json"
    r = conferencia.gravar_json_produto(s2, json.loads(json.dumps(med, default=float)))
    log.info("medições: %s (%s)", s2.name, r)
    print(json.dumps({k: med[k] for k in ("passo1_bacia", "passo1_por_pais", "passo1_conferencia_brasil",
                                          "passo1_comparacao_livro_km2", "passo2_montante", "passo3_reparticao")},
                     ensure_ascii=False, indent=1, default=float))
    return 0


if __name__ == "__main__":
    sys.exit(main())
