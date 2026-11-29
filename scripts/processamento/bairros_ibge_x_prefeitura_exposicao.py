"""Malha de bairros do IBGE (Censo 2022) × malha extraída do mapa da cidade da Prefeitura (2017): correspondência e
efeito na exposição por bairro (rodada A27).

USO INTERNO. A malha da Prefeitura foi vetorizada do PDF do mapa da cidade (jan. 2017) e aguarda autorização da
Prefeitura para uso público (ativo TB35, "bloqueada"): os produtos deste script não vão ao portal, aos painéis nem a
figuras do livro até que a Prefeitura autorize.

1. Correspondência: interseção das duas malhas; cada pedaço contínuo em que o bairro do IBGE e o da Prefeitura têm
   nomes diferentes é uma área de divergência (nome em cada malha, área, posição na cidade). Pedaços abaixo de
   --area-minima-ha entram somados por par de bairros. As áreas cobertas por uma só malha vão à parte.
2. Exposição: endereços de domicílio particular (CNEFE 2022) e população estimada dentro da mancha cumulativa de cada
   cota, por bairro, em três atribuições:
     a) bairro do setor censitário do endereço (como o IN10 / figura 9.3a, item renumerado em 2026-11-28, era 9.4; o script confere que reproduz o IN10);
     b) bairro da malha do IBGE em que o ponto cai;
     c) bairro da malha da Prefeitura em que o ponto cai.
   b × c mede só o efeito da malha; a × c, o efeito sobre o resultado publicado.

Código IBGE e recorte lidos de config/area_estudo.geojson (nada fixo de município). CRS de trabalho EPSG:31981.
Uso: .venv/bin/python scripts/processamento/bairros_ibge_x_prefeitura_exposicao.py --malha-prefeitura <gpkg extraído do PDF>
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
import conferencia  # noqa: E402  (lote 102: o .json não apaga a conferência do responsável)
from recorte_municipio import carregar_area_estudo  # noqa: E402

CRS = "EPSG:31981"  # SIRGAS 2000 / UTM 21S: áreas e pontos em metros
SCRIPT = "scripts/processamento/bairros_ibge_x_prefeitura_exposicao.py"
P = RAIZ / "data" / "processed"
ARQ_IBGE = P / "bairros" / "bairros_ibge_2022_vetorial.gpkg"
ARQ_PONTOS = P / "exposicao_inundacao" / "enderecos-exposicao-inundacao_sgb-ibge-cnefe_2022_pontos.gpkg"
ARQ_IN10 = RAIZ / "docs" / "exposicao_inundacao" / "tabelas" / "bairros-expostos-por-cota_sgb-ibge-cnefe_2022_bairro.csv"
SAIDA = P / "bairros"
NOME_CORR = "correspondencia-bairros_ibge-prefeitura_2022-2017_divergencia"
NOME_EXP = "exposicao-bairro-tres-atribuicoes_sgb-ibge-cnefe-prefeitura_2022_bairro-cota"
COTAS = (833, 952, 1205, 1252)
SEM_BAIRRO_SETOR = "(sem bairro — setor rural)"
FORA_IBGE = "(fora da malha do IBGE)"
FORA_PREF = "(fora da malha da Prefeitura)"
NAO_ATRIB = "(área sem bairro no mapa da Prefeitura: linha de tiro ou aduana)"
USO = ("USO INTERNO: depende da malha de bairros vetorizada do PDF do mapa da cidade da Prefeitura (janeiro de 2017), que "
       "aguarda autorização da Prefeitura para uso público (ativo TB35, bloqueada). Não vai ao portal, aos painéis nem a "
       "figura do livro até a autorização.")
# Divisas testadas contra a Lei nº 2.889/1999 (relatório "bairros_32_ibge_x_prefeitura_x_lei", 2026-10-05; transcrição)
DIVISAS_LEI = {
    frozenset({"Salso de Baixo", "União das Vilas"}): "1: IBGE segue a lei; Prefeitura não",
    frozenset({"Santo Inácio", "Distrito Rodoviário"}): "2: IBGE segue a lei; Prefeitura não",
    frozenset({"Santo Inácio", "Jóquei Clube"}): "3: IBGE segue a lei; Prefeitura não",
    frozenset({"Cabo Luiz Quevedo", "Tabajara Brites"}): "4: as duas seguem a lei",
    frozenset({"Rio Branco", "Tabajara Brites"}): "5: as duas seguem a lei",
    frozenset({"Rio Branco", "Vila Júlia"}): "6: IBGE segue; Prefeitura na mesma via, deslocada",
    frozenset({"Salso de Baixo", "Vila Júlia"}): "7: IBGE segue; Prefeitura na mesma via, deslocada",
    frozenset({"Aeroporto", "Distrito Rodoviário"}): "8: IBGE segue; Prefeitura na mesma via, deslocada",
    frozenset({"Jardim do Salso", "União das Vilas"}): "9: IBGE segue em parte; Prefeitura não",
    frozenset({"Jardim do Salso", "Aeroporto"}): "10: IBGE segue; Prefeitura em parte",
}
RUMOS = ["leste", "nordeste", "norte", "noroeste", "oeste", "sudoeste", "sul", "sudeste"]


def posicao(pt, centro) -> tuple[str, float]:
    """Rumo (8 pontos) e distância, em km, do ponto ao centro do bairro Centro."""
    dx, dy = pt.x - centro.x, pt.y - centro.y
    d = math.hypot(dx, dy) / 1000
    if d < 0.5:
        return "centro", round(d, 2)
    ang = (math.degrees(math.atan2(dy, dx)) + 360) % 360
    return RUMOS[int(((ang + 22.5) % 360) // 45)], round(d, 2)


def correspondencia(ibge: gpd.GeoDataFrame, pref: gpd.GeoDataFrame, centro, area_min_ha: float) -> tuple[pd.DataFrame, dict]:
    a = ibge[["NM_BAIRRO", "geometry"]].rename(columns={"NM_BAIRRO": "bairro_ibge"})
    b = pref[["bairro", "geometry"]].rename(columns={"bairro": "bairro_prefeitura"})
    ov = gpd.overlay(a, b, how="intersection", keep_geom_type=True)
    comum = ov.area.sum() / 1e6
    mesmo = ov[ov.bairro_ibge == ov.bairro_prefeitura].area.sum() / 1e6
    dif = ov[ov.bairro_ibge != ov.bairro_prefeitura].explode(index_parts=False).reset_index(drop=True)
    dif["area_ha"] = dif.area / 1e4
    linhas = []
    for r in dif[dif.area_ha >= area_min_ha].itertuples():
        rumo, dist = posicao(r.geometry.representative_point(), centro)
        linhas.append({"tipo": "nome diferente", "bairro_ibge": r.bairro_ibge, "bairro_prefeitura": r.bairro_prefeitura,
                       "area_km2": r.area_ha / 100, "pedacos": 1, "parte_da_cidade": rumo, "distancia_do_centro_km": dist,
                       "divisa_testada_na_lei_1999": DIVISAS_LEI.get(frozenset({r.bairro_ibge, r.bairro_prefeitura}), "")})
    peq = dif[dif.area_ha < area_min_ha]
    for (bi, bp), g in peq.groupby(["bairro_ibge", "bairro_prefeitura"]):
        rumo, dist = posicao(g.union_all().representative_point(), centro)
        linhas.append({"tipo": f"nome diferente, faixas de borda < {area_min_ha:g} ha somadas", "bairro_ibge": bi, "bairro_prefeitura": bp,
                       "area_km2": g.area_ha.sum() / 100, "pedacos": len(g), "parte_da_cidade": rumo, "distancia_do_centro_km": dist,
                       "divisa_testada_na_lei_1999": DIVISAS_LEI.get(frozenset({bi, bp}), "")})
    # cobertura: o que só uma das malhas cobre (a Prefeitura pinta só até onde desenha)
    so_ibge = gpd.overlay(a, b, how="difference")
    for r in so_ibge.itertuples():
        if r.geometry.area / 1e6 >= 0.01:
            rumo, dist = posicao(r.geometry.representative_point(), centro)
            linhas.append({"tipo": "só na malha do IBGE", "bairro_ibge": r.bairro_ibge, "bairro_prefeitura": FORA_PREF,
                           "area_km2": r.geometry.area / 1e6, "pedacos": len(getattr(r.geometry, "geoms", [r.geometry])),
                           "parte_da_cidade": rumo, "distancia_do_centro_km": dist, "divisa_testada_na_lei_1999": ""})
    so_pref = gpd.overlay(b, a, how="difference")
    for r in so_pref.itertuples():
        if r.geometry.area / 1e6 >= 0.01:
            rumo, dist = posicao(r.geometry.representative_point(), centro)
            linhas.append({"tipo": "só na malha da Prefeitura", "bairro_ibge": FORA_IBGE, "bairro_prefeitura": r.bairro_prefeitura,
                           "area_km2": r.geometry.area / 1e6, "pedacos": len(getattr(r.geometry, "geoms", [r.geometry])),
                           "parte_da_cidade": rumo, "distancia_do_centro_km": dist, "divisa_testada_na_lei_1999": ""})
    t = pd.DataFrame(linhas)
    ordem_tipo = {"nome diferente": 0, f"nome diferente, faixas de borda < {area_min_ha:g} ha somadas": 1, "só na malha do IBGE": 2, "só na malha da Prefeitura": 3}
    t = t.sort_values(["tipo", "area_km2"], key=lambda s: s.map(ordem_tipo) if s.name == "tipo" else -s).reset_index(drop=True)
    resumo = {"area_ibge_km2": ibge.area.sum() / 1e6, "area_prefeitura_km2": pref.area.sum() / 1e6, "area_comum_km2": comum,
              "area_comum_mesmo_nome_km2": mesmo, "area_comum_mesmo_nome_pct": 100 * mesmo / comum, "area_comum_nome_diferente_km2": comum - mesmo,
              "pedacos_de_divergencia": int(len(dif)), "pedacos_listados_um_a_um": int((dif.area_ha >= area_min_ha).sum()),
              "area_listada_um_a_um_km2": float(dif[dif.area_ha >= area_min_ha].area_ha.sum() / 100),
              "area_so_ibge_km2": float(so_ibge.area.sum() / 1e6), "area_so_prefeitura_km2": float(so_pref.area.sum() / 1e6)}
    return t, resumo


def atribuir(pts: gpd.GeoDataFrame, malha: gpd.GeoDataFrame, campo: str, fora: str) -> pd.Series:
    j = gpd.sjoin(pts[["geometry"]], malha[[campo, "geometry"]], how="left", predicate="within")
    j = j[~j.index.duplicated(keep="first")]  # ponto em divisa comum: fica no primeiro polígono
    return j[campo].fillna(fora).reindex(pts.index)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--malha-prefeitura", required=True, type=Path, help="GeoPackage extraído do PDF (camadas bairros e areas_nao_atribuidas)")
    ap.add_argument("--area-minima-ha", type=float, default=1.0, help="pedaços menores entram somados por par de bairros")
    a = ap.parse_args()
    if not a.malha_prefeitura.exists():
        raise SystemExit(f"ausente: {a.malha_prefeitura}")
    area = carregar_area_estudo().to_crs(CRS)
    cod = str(area["codarea"].iloc[0])
    ibge = gpd.read_file(ARQ_IBGE).to_crs(CRS)
    pref = gpd.read_file(a.malha_prefeitura, layer="bairros").to_crs(CRS)  # reprojeção explícita (já vem em 31981)
    nao = gpd.read_file(a.malha_prefeitura, layer="areas_nao_atribuidas").to_crs(CRS)
    for g in (ibge, pref, nao):
        g["geometry"] = g.geometry.buffer(0)
    if set(ibge.NM_BAIRRO) != set(pref.bairro):
        print("aviso: nomes diferentes entre as malhas:", sorted(set(ibge.NM_BAIRRO) ^ set(pref.bairro)))
    centro = ibge.loc[ibge.NM_BAIRRO == "Centro"].geometry.iloc[0].representative_point() if (ibge.NM_BAIRRO == "Centro").any() \
        else ibge.union_all().centroid  # referência de posição; sem um bairro "Centro", o centro da malha

    # ---------------- 1. correspondência
    corr, resumo = correspondencia(ibge, pref, centro, a.area_minima_ha)

    # ---------------- 2. exposição em três atribuições
    pts = gpd.read_file(ARQ_PONTOS).to_crs(CRS)
    pts["a_setor"] = pts.bairro.fillna(SEM_BAIRRO_SETOR)
    pts["b_ponto_ibge"] = atribuir(pts, ibge, "NM_BAIRRO", FORA_IBGE)
    c = atribuir(pts, pref, "bairro", FORA_PREF)
    na = gpd.sjoin(pts[["geometry"]], nao[["geometry"]], how="inner", predicate="within").index.unique()
    c.loc[c.index.isin(na) & (c == FORA_PREF)] = NAO_ATRIB
    pts["c_ponto_prefeitura"] = c
    linhas = []
    for k in COTAS:
        e = pts[pts[f"exp_cum_{k}"]]
        for col, rot in (("a_setor", "a"), ("b_ponto_ibge", "b"), ("c_ponto_prefeitura", "c")):
            g = e.groupby(col).agg(enderecos=("pop_est_setor", "size"), pessoas=("pop_est_setor", "sum"))
            for bairro, r in g.iterrows():
                linhas.append({"cota_cm": k, "atribuicao": rot, "bairro": bairro, "enderecos": int(r.enderecos), "pessoas": float(r.pessoas)})
    longa = pd.DataFrame(linhas)
    w = longa.pivot_table(index=["cota_cm", "bairro"], columns="atribuicao", values=["enderecos", "pessoas"], fill_value=0)
    w.columns = [f"{v}_{c_}" for v, c_ in w.columns]
    w = w.reset_index()
    for v in ("enderecos", "pessoas"):
        w[f"{v}_c_menos_a"] = w[f"{v}_c"] - w[f"{v}_a"]
        w[f"{v}_c_menos_b"] = w[f"{v}_c"] - w[f"{v}_b"]
    real = ~w.bairro.str.startswith("(")  # posição só entre bairros (as linhas "fora da malha" não contam)
    for col in ("a", "b", "c"):
        w[f"posicao_pessoas_{col}"] = (w[real].groupby("cota_cm")[f"pessoas_{col}"].rank(ascending=False, method="min")
                                       .where(w[f"pessoas_{col}"] > 0))
    w = w.sort_values(["cota_cm", "pessoas_a"], ascending=[True, False]).reset_index(drop=True)

    # conferência: a atribuição a reproduz o IN10 (endereços e pessoas por bairro e cota)
    in10 = pd.read_csv(ARQ_IN10)
    k10 = in10.merge(w, on=["cota_cm", "bairro"], how="left")
    if not ((k10.enderecos == k10.enderecos_a).all() and (k10.pop_estimada - k10.pessoas_a).abs().max() < 0.06):
        raise ValueError("a atribuição pelo setor não reproduz o IN10")
    if (w.groupby("cota_cm")[["enderecos_a", "enderecos_b", "enderecos_c"]].sum().nunique(axis=1) != 1).any():
        raise ValueError("totais por cota diferentes entre as atribuições")

    # ---------------- respostas
    resp = {}
    for k in COTAS:
        x = w[w.cota_cm == k]
        top = lambda col: x[x[f"pessoas_{col}"] > 0].sort_values(f"pessoas_{col}", ascending=False)  # noqa: E731
        ta, tb, tc = top("a"), top("b"), top("c")
        reais = lambda t: [b_ for b_ in t.bairro if not b_.startswith("(")]  # noqa: E731
        total = x.pessoas_a.sum()
        resp[k] = {"total_pessoas": total, "total_enderecos": int(x.enderecos_a.sum()),
                   "ordem_a": reais(ta), "ordem_b": reais(tb), "ordem_c": reais(tc),
                   "cinco_a": reais(ta)[:5], "cinco_c": reais(tc)[:5],
                   "pct_cinco_a": 100 * ta[ta.bairro.isin(reais(ta)[:5])].pessoas_a.sum() / total if total else 0,
                   "pct_cinco_c": 100 * tc[tc.bairro.isin(reais(tc)[:5])].pessoas_c.sum() / total if total else 0,
                   "entram_nos_cinco": sorted(set(reais(tc)[:5]) - set(reais(ta)[:5])), "saem_dos_cinco": sorted(set(reais(ta)[:5]) - set(reais(tc)[:5])),
                   "fora_da_malha_prefeitura_pessoas": float(x.loc[x.bairro.isin([FORA_PREF, NAO_ATRIB]), "pessoas_c"].sum()),
                   "fora_da_malha_prefeitura_enderecos": int(x.loc[x.bairro.isin([FORA_PREF, NAO_ATRIB]), "enderecos_c"].sum())}
    reais_w = w[~w.bairro.str.startswith("(")]
    i_ca = reais_w.pessoas_c_menos_a.abs().idxmax()
    i_cb = reais_w.pessoas_c_menos_b.abs().idxmax()
    resp["maior_diferenca_c_menos_a"] = {k_: (v.item() if hasattr(v, "item") else v) for k_, v in w.loc[i_ca, ["cota_cm", "bairro", "pessoas_a", "pessoas_c", "pessoas_c_menos_a", "enderecos_a", "enderecos_c"]].items()}
    resp["maior_diferenca_c_menos_b"] = {k_: (v.item() if hasattr(v, "item") else v) for k_, v in w.loc[i_cb, ["cota_cm", "bairro", "pessoas_b", "pessoas_c", "pessoas_c_menos_b", "enderecos_b", "enderecos_c"]].items()}

    # ---------------- gravar (CSV sem arredondar + .md + .json)
    SAIDA.mkdir(parents=True, exist_ok=True)
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    comum = {"data_processamento": agora, "codigo_ibge": cod, "crs": CRS, "script": SCRIPT, "uso": USO, "ligado_ao_portal": False,
             "ativos": {"TB02": "bairros IBGE 2022 (livre)", "TB35": "bairros do mapa da cidade da Prefeitura, 2017, extraídos de PDF (bloqueada)",
                        "IN10": "bairros expostos por cota (depende de conferência no QGIS)",
                        "IN34": "registro destes produtos em config/paineis_ativos.csv (bloqueada, uso interno)"},
             "fontes": ["IBGE — Malha de Bairros do Censo 2022 (data/processed/bairros/bairros_ibge_2022_vetorial.gpkg)",
                        f"Prefeitura de Uruguaiana — mapa da cidade, jan. 2017, bairros vetorizados do PDF ({a.malha_prefeitura.name}); NÃO OFICIAL; aguarda autorização da Prefeitura para uso público",
                        "IBGE — CNEFE e agregados por setor do Censo 2022; SGB — manchas por cota (camada de pontos do estudo por endereços)"],
             "fora_do_git": "data/processed/ é ignorado; não publicar"}
    arq = SAIDA / f"{NOME_CORR}.csv"
    corr.to_csv(arq, index=False)
    br = lambda v, c_=3: f"{v:,.{c_}f}".replace(",", "X").replace(".", ",").replace("X", ".")  # noqa: E731
    faixas = corr[corr.tipo.str.startswith("nome diferente, faixas")]
    md = ["**Bairros: IBGE 2022 × mapa da Prefeitura 2017 — áreas de divergência (USO INTERNO)**", "",
          f"Área comum às duas malhas: {br(resumo['area_comum_km2'], 2)} km²; {br(resumo['area_comum_mesmo_nome_pct'], 1)} % com o mesmo nome; "
          f"{br(resumo['area_comum_nome_diferente_km2'], 2)} km² com nome diferente. Parte da cidade: rumo a partir do bairro Centro.", "",
          "| Bairro no IBGE | Bairro na Prefeitura | Área (km²) | Parte da cidade | Distância do centro (km) | Divisa testada na Lei 2.889/1999 |",
          "|---|---|---:|---|---:|---|"]
    md += [f"| {r.bairro_ibge} | {r.bairro_prefeitura} | {br(r.area_km2)} | {r.parte_da_cidade} | {br(r.distancia_do_centro_km, 1)} | {r.divisa_testada_na_lei_1999} |"
           for r in corr[corr.tipo == "nome diferente"].itertuples()]
    md += [f"| faixas de borda menores que {a.area_minima_ha:g} ha ({int(faixas.pedacos.sum())} pedaços, {len(faixas)} pares; lista no CSV) | | "
           f"{br(faixas.area_km2.sum())} | | | |", "",
           "**Cobertura de uma só malha (pedaços de 1 ha ou mais)**", "",
           "| Malha que cobre | Bairro | Área (km²) | Parte da cidade | Distância do centro (km) |", "|---|---|---:|---|---:|"]
    md += [f"| {'IBGE' if r.tipo == 'só na malha do IBGE' else 'Prefeitura'} | "
           f"{r.bairro_ibge if r.tipo == 'só na malha do IBGE' else r.bairro_prefeitura} | {br(r.area_km2)} | {r.parte_da_cidade} | {br(r.distancia_do_centro_km, 1)} |"
           for r in corr[corr.tipo.str.startswith("só na malha")].itertuples()]
    md += ["", USO, ""]
    arq.with_suffix(".md").write_text("\n".join(md), encoding="utf-8")
    conferencia.registrar_meta(arq, json.loads(json.dumps({**comum, "produto": arq.name, "status": conferencia.STATUS_PENDENTE,
        "descricao": "áreas de divergência entre as malhas de bairros do IBGE (2022) e da Prefeitura (2017), da maior para a menor dentro de cada tipo",
        "transformacao": f"overlay de interseção em {CRS}; pedaços contínuos com nomes diferentes; pedaços < {a.area_minima_ha:g} ha somados por par; "
                         "cobertura de uma só malha (difference), pedaços >= 1 ha; posição = rumo e distância do ponto representativo ao bairro Centro (IBGE)",
        "resumo": resumo, "divisas_lei": "transcrição do relatório bairros_32_ibge_x_prefeitura_x_lei (2026-10-05), 10 divisas testadas"},
        default=float)), destino_json=arq.with_suffix(".json"))

    arq2 = SAIDA / f"{NOME_EXP}.csv"
    w.to_csv(arq2, index=False)
    md2 = ["**Exposição por bairro em três atribuições — pessoas e endereços na mancha cumulativa (USO INTERNO)**", "",
           "a = bairro do setor do endereço (IN10); b = ponto na malha do IBGE; c = ponto na malha da Prefeitura.", ""]
    for k in COTAS:
        x = w[(w.cota_cm == k) & ((w.pessoas_a > 0) | (w.pessoas_c > 0) | (w.pessoas_b > 0))].sort_values("pessoas_a", ascending=False)
        md2 += [f"**Cota de {k} cm**", "", "| Bairro | Pessoas a | Pessoas b | Pessoas c | c − a | c − b | End. a | End. c | Posição a | Posição c |",
                "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        f = lambda v: "" if pd.isna(v) else f"{v:.0f}"  # noqa: E731
        sg = lambda v: ("+" if v > 0.05 else "−" if v < -0.05 else "") + br(abs(v), 1)  # noqa: E731
        md2 += [f"| {r.bairro} | {br(r.pessoas_a, 1)} | {br(r.pessoas_b, 1)} | {br(r.pessoas_c, 1)} | {sg(r.pessoas_c_menos_a)} | {sg(r.pessoas_c_menos_b)} | "
                f"{r.enderecos_a:.0f} | {r.enderecos_c:.0f} | {f(r.posicao_pessoas_a)} | {f(r.posicao_pessoas_c)} |" for r in x.itertuples()]
        md2 += [""]
    md2 += [USO, ""]
    arq2.with_suffix(".md").write_text("\n".join(md2), encoding="utf-8")
    conferencia.registrar_meta(arq2, json.loads(json.dumps({**comum, "produto": arq2.name, "status": conferencia.STATUS_PENDENTE,
        "descricao": "endereços e pessoas expostos por bairro e cota (mancha cumulativa) em três atribuições de bairro",
        "transformacao": "a = atributo bairro dos pontos (bairro IBGE do setor 2022); b e c = sjoin 'within' do ponto nas malhas, em EPSG:31981; "
                         "ponto fora da malha da Prefeitura = '(fora da malha da Prefeitura)' ou, nas duas áreas pintadas com a cor de bairro distante, "
                         "'(área sem bairro ...)'; população = população do setor repartida igualmente entre os seus endereços (estimativa)",
        "conferencias": "a reproduz o IN10 (endereços iguais; pessoas com diferença < 0,06 do arredondamento); totais por cota iguais nas três atribuições",
        "respostas": resp}, default=float)), destino_json=arq2.with_suffix(".json"))
    print(json.dumps({"resumo_correspondencia": resumo, "respostas": resp}, ensure_ascii=False, indent=1, default=float))
    print("gravado", arq.relative_to(RAIZ), "e", arq2.relative_to(RAIZ), "(+ .md, .json)")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError) as e:
        raise SystemExit(f"erro: {e}")
