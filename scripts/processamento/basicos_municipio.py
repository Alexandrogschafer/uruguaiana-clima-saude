"""Dados básicos do município: área oficial, perímetro, limítrofes, divisa internacional e
margem do rio fronteiriço — rodada A58.

Entradas (data/raw, de scripts/download/basicos_municipio_ibge.py e dos downloads já existentes):
    tabular/area-territorial_ibge_{ano}_brasil.xls              área oficial publicada (IBGE)
    vetor/municipios-uf-{uf}_ibge-malha-municipal_{ano}_vetorial.zip   Malha Municipal do mesmo ano
    vetor/rede-hidrografica_ana-bho_atual_vetorial.gpkg          BHO 6.2.4 (trecho_drenagem)
    vetor/paises_natural-earth_v5_10m.gpkg                       só para dar nome ao país vizinho

O que é OFICIAL e o que é CÁLCULO NOSSO fica em cada linha (coluna `natureza`):
  - área territorial: valor publicado pelo IBGE, copiado sem cálculo;
  - perímetro, limítrofes, extensão da divisa e do rio: calculados aqui sobre a malha do IBGE, em
    EPSG:31981 (SIRGAS 2000 / UTM 21S, CRS de trabalho do projeto). O IBGE não publica esses valores.

Método dos limites compartilhados: a fronteira do município é intersectada com cada vizinho da UF
alargado por uma tolerância (TOL_M), porque as divisas de dois polígonos da malha coincidem só até o
arredondamento das coordenadas. Vizinho = comprimento compartilhado > 0. A parte da fronteira que
não toca nenhum município da UF é a divisa externa da UF; o país vizinho de cada trecho vem do
polígono de país mais próximo (Natural Earth 1:10 m, só para o nome, nunca para medir).

Gera (data/processed, fora do git):
    dados-basicos_ibge-ana_{ano}_municipio.csv   (+ .json)   uma linha por indicador
    municipios-limitrofes_ibge-malha_{ano}_municipio.csv (+ .json)

Uso:
    python scripts/processamento/basicos_municipio.py --codigo-ibge 4322400 --ano 2025
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point
from shapely.ops import linemerge, substring, unary_union

RAIZ = Path(__file__).resolve().parents[2]
RAW = RAIZ / "data" / "raw"
PROC = RAIZ / "data" / "processed"
sys.path.insert(0, str(RAIZ / "scripts" / "download"))
from basicos_municipio_ibge import UF_SIGLA  # noqa: E402

CRS = "EPSG:31981"  # medidas de comprimento em UTM 21S (fator de escala ~0,9996 perto do meridiano central 57° O)
TOL_M = 5.0  # tolerância para divisas coincidentes; a sensibilidade a 1, 20 e 50 m fica registrada no .json
TOLS_TESTE = (1.0, 5.0, 20.0, 50.0)
BUSCA_RIO_M = 3000.0  # rio da divisa = o da BHO com mais extensão a até 3 km do trecho de divisa com cada país

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("basicos_municipio")


def juntar(geoms):
    """Une linhas e emenda as que se tocam; uma linha só volta como está (linemerge recusa LineString)."""
    u = unary_union(list(geoms))
    return linemerge(u) if u.geom_type == "MultiLineString" else u


def km(x: float) -> float:
    return round(x / 1000.0, 2)


def compartilhado(borda, vizinhos: gpd.GeoDataFrame, tol: float) -> dict:
    return {r.CD_MUN: borda.intersection(r.geometry.buffer(tol)).length for r in vizinhos.itertuples()}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--ano", default="2025")
    a = ap.parse_args()
    cod, uf = a.codigo_ibge, UF_SIGLA[a.codigo_ibge[:2]]
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # --- área oficial (publicada) --------------------------------------------------------------
    xls = RAW / "tabular" / f"area-territorial_ibge_{a.ano}_brasil.xls"
    meta_xls = json.loads(xls.with_suffix(".json").read_text(encoding="utf-8"))
    lin = meta_xls["linha_do_municipio"]
    col_area = next(c for c in lin if c.upper().startswith("AR_MUN"))
    area_oficial = float(lin[col_area])

    # --- malha municipal ------------------------------------------------------------------------
    zp = RAW / "vetor" / f"municipios-uf-{uf.lower()}_ibge-malha-municipal_{a.ano}_vetorial.zip"
    meta_zp = json.loads(zp.with_suffix(".json").read_text(encoding="utf-8"))
    malha = gpd.read_file(f"zip://{zp}").to_crs(CRS)  # SIRGAS 2000 geográfico -> UTM 21S para medir
    mun = malha[malha.CD_MUN == cod]
    if len(mun) != 1:
        sys.exit(f"município {cod} ausente na malha {a.ano}")
    geom = mun.geometry.iloc[0]
    nome = mun.NM_MUN.iloc[0]
    area_malha_attr = float(mun.AREA_KM2.iloc[0])
    borda = geom.boundary
    perimetro = borda.length
    n_partes = len(getattr(geom, "geoms", [geom]))

    # --- limítrofes -----------------------------------------------------------------------------
    cand = malha[(malha.CD_MUN != cod) & malha.geometry.intersects(geom.buffer(max(TOLS_TESTE)))]
    sens = {}
    for tol in TOLS_TESTE:
        comp = compartilhado(borda, cand, tol)
        viz = {k: v for k, v in comp.items() if v > 0}
        externa = borda.difference(unary_union([cand.set_index("CD_MUN").geometry[k].buffer(tol) for k in viz]))
        sens[str(tol)] = {"vizinhos": sorted(viz), "soma_compartilhada_km": km(sum(viz.values())),
                          "divisa_externa_km": km(externa.length)}
    comp = compartilhado(borda, cand, TOL_M)
    viz = cand[cand.CD_MUN.map(lambda c: comp[c] > 0)].copy()
    viz["limite_compartilhado_km"] = viz.CD_MUN.map(lambda c: km(comp[c]))
    viz["toca_pela_malha"] = viz.geometry.touches(geom) | viz.geometry.intersects(geom)  # sem tolerância
    viz = viz.sort_values("limite_compartilhado_km", ascending=False)
    externa = borda.difference(unary_union(list(viz.geometry.buffer(TOL_M))))
    partes_ext = [g for g in getattr(externa, "geoms", [externa]) if g.length > 0]

    # país de cada trecho da divisa externa (nome apenas; Natural Earth é grosseiro demais para medir)
    paises = gpd.read_file(RAW / "vetor" / "paises_natural-earth_v5_10m.gpkg").to_crs(CRS)
    estrangeiros = paises[paises.ADM0_A3.isin(["ARG", "URY", "PRY"])]
    partes_pais: dict[str, list] = {}
    for p in partes_ext:
        meio = p.interpolate(0.5, normalized=True)
        pais = estrangeiros.loc[estrangeiros.distance(meio).idxmin(), "NAME_PT"]
        partes_pais.setdefault(pais, []).append(p)
    por_pais = {k: sum(g.length for g in v) for k, v in partes_pais.items()}

    # --- rio de cada trecho da divisa (BHO) -----------------------------------------------------
    # para cada país: o rio da BHO com mais extensão a até 3 km daquele trecho; o comprimento é o do eixo do rio
    # entre as projeções das duas pontas do trecho
    bho_p = RAW / "vetor" / "rede-hidrografica_ana-bho_atual_vetorial.gpkg"
    meta_bho = json.loads(bho_p.with_suffix(".json").read_text(encoding="utf-8"))
    tre = gpd.read_file(bho_p, layer="trecho_drenagem")
    rios_div = {}
    for pais, partes in sorted(partes_pais.items(), key=lambda kv: -por_pais[kv[0]]):
        lin = juntar(partes)
        if lin.geom_type != "LineString":
            sys.exit(f"divisa com {pais} não forma uma linha única ({lin.geom_type}) — conferir")
        perto = tre[tre.geometry.distance(lin) < BUSCA_RIO_M]
        ext = perto.groupby("noriocomp").geometry.apply(lambda g: g.intersection(lin.buffer(BUSCA_RIO_M)).length.sum())
        ext = ext.sort_values(ascending=False)
        nome_rio = ext.index[0]
        rio = juntar(tre[tre.noriocomp == nome_rio].geometry)
        if rio.geom_type != "LineString":
            sys.exit(f"{nome_rio} na BHO não forma uma linha única — conferir")
        pontas = [Point(lin.coords[0]), Point(lin.coords[-1])]
        s0, s1 = sorted(rio.project(q) for q in pontas)
        trecho = substring(rio, s0, s1)
        dist = pd.Series([trecho.interpolate(x).distance(lin) for x in range(0, int(trecho.length), 100)])
        rios_div[pais] = {"rio": nome_rio, "divisa_km": km(lin.length), "eixo_bho_km": km(trecho.length),
                          "rios_bho_a_ate_3km_km": {k: km(v) for k, v in ext.head(5).items()},
                          "distancia_eixo_bho_ate_divisa_m": {"mediana": round(float(dist.median()), 1),
                                                              "p90": round(float(dist.quantile(0.9)), 1),
                                                              "maxima": round(float(dist.max()), 1), "amostra_cada_m": 100},
                          "pontas_EPSG31981": [[round(q.x, 1), round(q.y, 1)] for q in pontas]}

    # --- produto 1: indicadores -----------------------------------------------------------------
    fonte_malha = f"IBGE, Malha Municipal {a.ano} ({uf}_Municipios_{a.ano}.zip)"
    linhas = [
        dict(indicador="area_territorial_oficial", valor=area_oficial, unidade="km²", natureza="oficial publicado",
             ano_referencia=int(a.ano), fonte=f"IBGE, Áreas Territoriais {a.ano} (AR_BR_RG_UF_RGINT_RGI_MUN_{a.ano}.xls, coluna {col_area})",
             metodo="valor publicado pelo IBGE, copiado sem cálculo"),
        dict(indicador="perimetro_municipal", valor=km(perimetro), unidade="km", natureza="cálculo do projeto (não oficial)",
             ano_referencia=int(a.ano), fonte=fonte_malha,
             metodo=f"comprimento da fronteira do polígono municipal reprojetado para {CRS}; o IBGE não publica perímetro"),
        dict(indicador="limite_com_municipios_da_uf", valor=km(sum(comp[c] for c in viz.CD_MUN)), unidade="km",
             natureza="cálculo do projeto (não oficial)", ano_referencia=int(a.ano), fonte=fonte_malha,
             metodo=f"soma dos trechos da fronteira a até {TOL_M:g} m de cada município vizinho, em {CRS}"),
        dict(indicador="divisa_internacional", valor=km(externa.length), unidade="km", natureza="cálculo do projeto (não oficial)",
             ano_referencia=int(a.ano), fonte=fonte_malha + "; país vizinho pelo Natural Earth 1:10 m",
             metodo=f"parte da fronteira municipal que não fica a até {TOL_M:g} m de nenhum município da UF, em {CRS}; "
                    "segue o traçado da divisa na malha municipal do IBGE, não o tratado de limites"),
    ]
    for pais, r in rios_div.items():
        slug = pais.lower()
        linhas.append(dict(indicador=f"divisa_internacional_{slug}", valor=r["divisa_km"], unidade="km",
                           natureza="cálculo do projeto (não oficial)", ano_referencia=int(a.ano),
                           fonte=fonte_malha + "; país pelo Natural Earth 1:10 m",
                           metodo=f"trecho da divisa internacional cujo ponto médio fica mais perto de {pais}; acompanha o {r['rio']}, "
                                  "é a extensão do município ao longo do rio medida pela divisa da malha"))
        linhas.append(dict(indicador=f"extensao_{r['rio'].lower().replace(' ', '_').replace('í', 'i')}_no_municipio_eixo_bho",
                           valor=r["eixo_bho_km"], unidade="km", natureza="cálculo do projeto (não oficial)", ano_referencia=None,
                           fonte=f"ANA, BHO {meta_bho.get('versao')} (trecho_drenagem, noriocomp = '{r['rio']}'); pontas: {fonte_malha}",
                           metodo=f"comprimento do eixo do {r['rio']} na BHO entre as projeções das duas pontas da divisa com {pais}, "
                                  f"em {CRS}; medida pelo eixo do rio, não por uma das margens"))
    tab = pd.DataFrame(linhas)
    tab["ano_referencia"] = tab["ano_referencia"].astype("Int64")
    tab.insert(0, "codigo_ibge", cod)
    s = PROC / f"dados-basicos_ibge-ana_{a.ano}_municipio.csv"
    tab.to_csv(s, index=False, encoding="utf-8")

    conferencias = {
        "area_do_poligono_em_EPSG31981_km2": round(geom.area / 1e6, 3),
        "area_no_atributo_AREA_KM2_da_malha": area_malha_attr,
        "nota_area": ("a área oficial é a publicada pelo IBGE (calculada pelo IBGE na projeção dele); a área do polígono em UTM 21S "
                      "é conferência, não substitui a oficial"),
        "n_partes_do_poligono": n_partes,
        "sensibilidade_a_tolerancia_m": sens,
        "divisa_por_pais_e_rio": rios_div,
    }
    comum = {"codigo_ibge": cod, "municipio": nome, "crs_calculo": CRS, "data_processamento": agora, "rodada": "A58",
             "script": "scripts/processamento/basicos_municipio.py",
             "origem": [str(xls.relative_to(RAIZ)), str(zp.relative_to(RAIZ)), str(bho_p.relative_to(RAIZ)),
                        "data/raw/vetor/paises_natural-earth_v5_10m.gpkg"],
             "data_acesso": {"areas_territoriais": meta_xls.get("data_acesso"), "malha_municipal": meta_zp.get("data_acesso"),
                             "bho": meta_bho.get("data_acesso")}}
    s.with_suffix(".json").write_text(json.dumps({**comum, "produto": s.name,
        "descricao": "dados básicos do município, um por linha; a coluna 'natureza' diz se o valor é oficial publicado ou cálculo do projeto",
        "oficial": ["area_territorial_oficial"],
        "calculado_pelo_projeto": [r for r in tab.indicador if r != "area_territorial_oficial"],
        "aviso": ("só a área territorial é valor oficial do IBGE. Perímetro, limites e extensões são cálculos deste projeto sobre a "
                  "malha do IBGE e dependem da escala e do traçado dela; não são valores oficiais e não devem ser citados como tais."),
        "conferencias": conferencias}, indent=2, ensure_ascii=False), encoding="utf-8")

    # --- produto 2: limítrofes ------------------------------------------------------------------
    lim = viz[["CD_MUN", "NM_MUN", "limite_compartilhado_km", "toca_pela_malha"]].rename(
        columns={"CD_MUN": "codigo_ibge_vizinho", "NM_MUN": "municipio_vizinho"})
    lim.insert(0, "codigo_ibge", cod)
    s2 = PROC / f"municipios-limitrofes_ibge-malha_{a.ano}_municipio.csv"
    lim.to_csv(s2, index=False, encoding="utf-8")
    s2.with_suffix(".json").write_text(json.dumps({**comum, "produto": s2.name,
        "natureza": "lista derivada pelo projeto da malha municipal oficial do IBGE (o IBGE não publica lista de limítrofes); "
                    "comprimentos compartilhados são cálculo do projeto",
        "metodo": (f"município da {uf} cuja fronteira fica a até {TOL_M:g} m da fronteira de {nome} num trecho de comprimento > 0, "
                   f"em {CRS}; 'toca_pela_malha' confere a adjacência sem tolerância. Vizinhos estrangeiros não entram nesta "
                   "lista: a divisa internacional está em dados-basicos."),
        "vizinho_estrangeiro": {p: km(v) for p, v in por_pais.items()},
        "sensibilidade_a_tolerancia_m": sens}, indent=2, ensure_ascii=False), encoding="utf-8")

    log.info("%s e %s", s.name, s2.name)
    print(tab[["indicador", "valor", "unidade", "natureza"]].to_string(index=False))
    print(lim.to_string(index=False))
    print(json.dumps(conferencias, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
