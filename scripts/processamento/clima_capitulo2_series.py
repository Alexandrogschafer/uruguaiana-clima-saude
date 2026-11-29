"""
Séries de clima do capítulo 2 do livro (rodada A69): grava em data/processed/
os números que antes só existiam dentro das figuras.

Partes (cada produto tem .json irmão):
  A1  climatologia mensal 1961-2024 do BR-DWGD (pixel urbano e média municipal)
  A2  série anual 1961-2025 do BR-DWGD (2025 só para desenho), com resumo 1961-2024 no .json
  A3  tendência (Mann-Kendall com correção de empates + Sen, IC 95 %), janelas 1961-2024 e 1991-2024
  A4  sazonalidade da climatologia 1961-2024 (trimestre e mês mais chuvosos, amplitude térmica)

Regra do período (lote 91, scripts/utils/periodo_livro.py): testes, climatologias e resumos terminam em
2024; 2025 fica na série anual só para ser desenhado esmaecido, fora do teste.
  B1  cobertura ano a ano do pluviômetro ANA 02957001 (1912-1998)
  B2  total anual da 02957001 só nos anos com >= 95 % dos dias com valor
  C1  distâncias das estações ao ponto da sede, ao centroide municipal e à A809
  C2  cobertura mensal consolidada das 8 automáticas do INMET (2024-2026)

Decisões da rodada A69 (do responsável):
  - o BR-DWGD não tem temperatura média compensada; onde uma série única é
    necessária usa-se (Tmax+Tmin)/2, rotulada "média simples de Tmax e Tmin",
    nunca comparável à normal de média compensada do INMET;
  - o pixel urbano é a série principal; a média municipal vai em colunas à parte;
  - ponto da sede = centroide da área urbanizada do IBGE já gravado no .json do
    BR-DWGD mensal (não é redigitado aqui);
  - tendência por scripts/utils/tendencia.py, sem correção de autocorrelação.

Distâncias em EPSG:31981 (SIRGAS 2000 / UTM 21S), o CRS de trabalho do
projeto, como na rodada A11.

Uso:
    python scripts/processamento/clima_capitulo2_series.py [--partes a,b,c]
"""

from __future__ import annotations

import calendar
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Point

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
from recorte_municipio import CRS_PADRAO, carregar_area_estudo  # noqa: E402
from tendencia import mann_kendall_sen  # noqa: E402
from periodo_livro import FIM_TESTE, INICIO_LONGO, INICIO_RECENTE, REGRA  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("clima_capitulo2_series")

P = RAIZ / "data" / "processed"
R = RAIZ / "data" / "raw"
SCRIPT = "scripts/processamento/clima_capitulo2_series.py"
RECORTES = ("pixel_urbano", "media_municipal")
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
RESSALVA_TMED = ("tmed_simples = (Tmax + Tmin) / 2, 'média simples de Tmax e Tmin'. NÃO é temperatura média nem "
                 "média compensada: o BR-DWGD não tem essa variável. Não comparar com a normal de temperatura "
                 "média compensada do INMET.")
RESSALVA_MK = ("Mann-Kendall com correção de empates e declividade de Sen com IC 95 % (scripts/utils/tendencia.py); "
               "sem correção de autocorrelação: o teste supõe anos independentes (mesma convenção do capítulo 3).")
ENTRADA_DWGD = "data/processed/clima_br-dwgd_1961-2025_mensal.csv"


def agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def gravar(df: pd.DataFrame | None, nome: str, meta: dict) -> None:
    """CSV (se houver) + .json irmão com data de processamento e script."""
    meta = {**meta, "data_processamento_utc": agora(), "script": SCRIPT}
    if df is not None:
        df.to_csv(P / f"{nome}.csv", index=False)
        meta["produto"] = f"{nome}.csv"
        (P / f"{nome}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        (P / f"{nome}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("gravado %s", nome)


def r(x, casas=2):
    return None if pd.isna(x) else round(float(x), casas)


# ---------------------------------------------------------------- BR-DWGD
def dwgd() -> tuple[pd.DataFrame, dict]:
    arq = RAIZ / ENTRADA_DWGD
    if not arq.exists():
        raise FileNotFoundError(f"{arq} ausente: rode scripts/download/clima_br_dwgd.py")
    d = pd.read_csv(arq, parse_dates=["mes"])
    d["ano"], d["m"] = d["mes"].dt.year, d["mes"].dt.month
    d["dias"] = d["mes"].dt.days_in_month
    for rc in RECORTES:
        d[f"tmed_simples_{rc}"] = (d[f"Tmax_{rc}"] + d[f"Tmin_{rc}"]) / 2
        d[f"amplitude_{rc}"] = d[f"Tmax_{rc}"] - d[f"Tmin_{rc}"]
    meta_fonte = json.loads(arq.with_suffix(".json").read_text(encoding="utf-8"))
    return d, meta_fonte


def base_meta(meta_fonte: dict) -> dict:
    return {"fonte": meta_fonte["fonte"], "licenca": meta_fonte["licenca"], "doi_artigo": meta_fonte["doi_artigo"],
            "entrada": ENTRADA_DWGD, "codigo_ibge": meta_fonte["codigo_ibge"],
            "recortes": {"pixel_urbano": f"pixel mais próximo do centroide da área urbanizada IBGE 2019 (centro "
                                         f"{meta_fonte['pixels']['pr']['pixel_urbano_centro']}); série principal do capítulo 2",
                         "media_municipal": f"média simples dos {meta_fonte['pixels']['pr']['n_pixels_municipio']} pixels "
                                            "com centro dentro do limite municipal"}}


def a1_climatologia(d: pd.DataFrame, mf: dict) -> pd.DataFrame:
    linhas = []
    d = d[d["ano"] <= FIM_TESTE]  # climatologia: o rótulo do período é a afirmação (regra do lote 91)
    n_anos = int(d["ano"].nunique())
    for m, g in d.groupby("m"):
        l = {"mes_num": m, "mes": MESES[m - 1], "n_anos": int(g["pr_pixel_urbano"].notna().sum())}
        for rc in RECORTES:
            pr = g[f"pr_{rc}"]
            l.update({f"pr_mediana_{rc}": r(pr.median()), f"pr_media_{rc}": r(pr.mean()),
                      f"pr_p10_{rc}": r(pr.quantile(0.10)), f"pr_p25_{rc}": r(pr.quantile(0.25)),
                      f"pr_p75_{rc}": r(pr.quantile(0.75)), f"pr_p90_{rc}": r(pr.quantile(0.90)),
                      f"tmax_media_{rc}": r(g[f"Tmax_{rc}"].mean()), f"tmin_media_{rc}": r(g[f"Tmin_{rc}"].mean()),
                      f"amplitude_media_{rc}": r(g[f"amplitude_{rc}"].mean())})
        linhas.append(l)
    c = pd.DataFrame(linhas)
    gravar(c, f"clima_br-dwgd-climatologia_{INICIO_LONGO}-{FIM_TESTE}_mensal", {
        **base_meta(mf), "periodo": [INICIO_LONGO, FIM_TESTE], "regra_periodo": REGRA,
        "substitui": "clima_br-dwgd-climatologia_1961-2025_mensal (lote 91)",
        "transformacao": f"por mês do calendário, sobre os {n_anos} anos: mediana, média e percentis (pandas, interpolação "
                         "linear — a mesma da figura 2.1) da chuva mensal; média de Tmax e de Tmin mensais; "
                         "amplitude_media = média de (Tmax − Tmin) do mês",
        "unidades": {"pr_*": "mm/mês", "tmax_media_*, tmin_media_*, amplitude_media_*": "°C"}})
    return c


def a2_anual(d: pd.DataFrame, mf: dict) -> tuple[pd.DataFrame, dict]:
    linhas = []
    for ano, g in d.groupby("ano"):
        l = {"ano": ano}
        for rc in RECORTES:
            pr = g[f"pr_{rc}"]
            ok = g[f"Tmax_{rc}"].notna() & g[f"Tmin_{rc}"].notna()
            w = g.loc[ok, "dias"]
            l.update({f"pr_total_mm_{rc}": r(pr.sum(min_count=12)),
                      # média ponderada pelos dias do mês = média dos dias do ano
                      f"tmax_media_{rc}": r(np.average(g.loc[ok, f"Tmax_{rc}"], weights=w)) if ok.any() else None,
                      f"tmin_media_{rc}": r(np.average(g.loc[ok, f"Tmin_{rc}"], weights=w)) if ok.any() else None,
                      f"tmed_simples_{rc}": r(np.average(g.loc[ok, f"tmed_simples_{rc}"], weights=w)) if ok.any() else None,
                      f"n_meses_pr_{rc}": int(pr.notna().sum()), f"n_meses_temp_{rc}": int(ok.sum())})
        linhas.append(l)
    a = pd.DataFrame(linhas)
    resumo, fora = {}, {}
    ar = a[a["ano"] <= FIM_TESTE].set_index("ano")  # resumos até FIM_TESTE (regra do lote 91)
    for rc in RECORTES:
        pr = ar[f"pr_total_mm_{rc}"].dropna()
        tx = ar[f"tmax_media_{rc}"].dropna()
        tn = ar[f"tmin_media_{rc}"].dropna()
        fora[rc] = {int(k): {"pr_total_mm": r(v[f"pr_total_mm_{rc}"], 1), "tmax_media_c": r(v[f"tmax_media_{rc}"]),
                             "tmin_media_c": r(v[f"tmin_media_{rc}"])}
                    for k, v in a[a["ano"] > FIM_TESTE].set_index("ano").iterrows()}
        resumo[rc] = {
            "pr_media_periodo_mm": r(pr.mean(), 1), "pr_mediana_periodo_mm": r(pr.median(), 1),
            "pr_desvio_padrao_mm": r(pr.std(), 1),
            "pr_ano_mais_chuvoso": {"ano": int(pr.idxmax()), "mm": r(pr.max(), 1)},
            "pr_ano_mais_seco": {"ano": int(pr.idxmin()), "mm": r(pr.min(), 1)},
            "pr_cinco_maiores": [{"ano": int(k), "mm": r(v, 1)} for k, v in pr.nlargest(5).items()],
            "pr_cinco_menores": [{"ano": int(k), "mm": r(v, 1)} for k, v in pr.nsmallest(5).items()],
            "tmax_media_periodo_c": r(tx.mean()), "tmin_media_periodo_c": r(tn.mean()),
            "ano_mais_quente_por_tmax": {"ano": int(tx.idxmax()), "tmax_media_c": r(tx.max())},
            "ano_mais_frio_por_tmax": {"ano": int(tx.idxmin()), "tmax_media_c": r(tx.min())},
            "ano_mais_frio_por_tmin": {"ano": int(tn.idxmin()), "tmin_media_c": r(tn.min())},
            "ano_mais_quente_por_tmin": {"ano": int(tn.idxmax()), "tmin_media_c": r(tn.max())},
        }
    gravar(a, "clima_br-dwgd_1961-2025_anual", {
        **base_meta(mf), "periodo": [1961, 2025], "periodo_do_resumo": [INICIO_LONGO, FIM_TESTE], "regra_periodo": REGRA,
        "anos_fora_do_resumo": fora,
        "transformacao": "por ano civil: soma dos 12 meses de chuva (só com os 12 meses presentes); Tmax, Tmin e "
                         "tmed_simples como média dos meses ponderada pelos dias do mês (equivale à média dos dias); "
                         "n_meses_* = meses com valor",
        "ressalva_tmed_simples": RESSALVA_TMED, "resumo": resumo,
        "unidades": {"pr_total_mm_*": "mm/ano", "tmax_media_*, tmin_media_*, tmed_simples_*": "°C"}})
    return a, resumo


def a3_tendencia(a: pd.DataFrame, mf: dict) -> pd.DataFrame:
    linhas = []
    variaveis = {"pr_total_mm": "precipitação anual (mm)", "tmax_media": "Tmax média anual (°C)",
                 "tmin_media": "Tmin média anual (°C)", "tmed_simples": "média simples de Tmax e Tmin (°C)"}
    s = a.set_index("ano")
    for rc in RECORTES:
        for v, rot in variaveis.items():
            for ini, fim in ((INICIO_LONGO, FIM_TESTE), (INICIO_RECENTE, FIM_TESTE)):
                y = s.loc[ini:fim, f"{v}_{rc}"]
                t = mann_kendall_sen(y)
                linhas.append({"recorte": rc, "variavel": v, "descricao": rot, "janela": f"{ini}-{fim}",
                               "n": t["n_anos"], "S": t["mk_S"], "z": t["mk_z"], "p": t["mk_p"],
                               "tau": t["kendall_tau"], "sen_por_decada": t["sen_por_10_anos"],
                               "ic95_inf": t["sen_ic95_inf_por_10_anos"], "ic95_sup": t["sen_ic95_sup_por_10_anos"],
                               "significativo_5pct": bool(t["mk_p"] < 0.05)})
    t = pd.DataFrame(linhas)
    gravar(t, f"clima_br-dwgd-tendencia_{INICIO_LONGO}-{FIM_TESTE}_anual", {
        **base_meta(mf), "entrada_anual": "data/processed/clima_br-dwgd_1961-2025_anual.csv",
        "regra_periodo": REGRA, "substitui": "clima_br-dwgd-tendencia_1961-2025_anual (lote 91)",
        "metodo": RESSALVA_MK, "ressalva_tmed_simples": RESSALVA_TMED,
        "unidades": {"sen_por_decada, ic95_*": "unidade da variável por década (mm ou °C por 10 anos)"},
        "significancia": "significativo_5pct = p < 0,05 (bicaudal)"})
    return t


def a4_sazonalidade(c: pd.DataFrame, mf: dict) -> dict:
    out = {}
    for rc in RECORTES:
        med = c.set_index("mes")[f"pr_media_{rc}"]
        total = med.sum()
        tri = []
        for i in range(12):
            idx = [(i + k) % 12 for k in range(3)]
            soma = med.iloc[idx].sum()
            tri.append({"trimestre": "–".join(MESES[j] for j in idx), "mm": r(soma, 1), "parcela_pct": r(100 * soma / total, 1)})
        top = max(tri, key=lambda t: t["mm"])
        baixo = min(tri, key=lambda t: t["mm"])
        cl = c.set_index("mes")
        out[rc] = {
            "base": f"médias mensais da climatologia {INICIO_LONGO}–{FIM_TESTE} (pr_media)",
            "total_anual_da_climatologia_mm": r(total, 1),
            "trimestre_mais_chuvoso": top, "trimestre_menos_chuvoso": baixo, "todos_os_trimestres": tri,
            "mes_mais_chuvoso": {"mes": med.idxmax(), "mm": r(med.max(), 1)},
            "mes_mais_seco": {"mes": med.idxmin(), "mm": r(med.min(), 1)},
            "razao_mais_chuvoso_mais_seco": r(med.max() / med.min(), 2),
            "por_mediana": {"mes_mais_chuvoso": c.set_index("mes")[f"pr_mediana_{rc}"].idxmax(),
                            "mes_mais_seco": c.set_index("mes")[f"pr_mediana_{rc}"].idxmin()},
            "tmax_jan_menos_tmin_jul_c": r(cl.loc["jan", f"tmax_media_{rc}"] - cl.loc["jul", f"tmin_media_{rc}"]),
            "tmax_jan_c": cl.loc["jan", f"tmax_media_{rc}"], "tmin_jul_c": cl.loc["jul", f"tmin_media_{rc}"],
            "amplitude_media_mensal_c": r(cl[f"amplitude_media_{rc}"].mean()),
            "amplitude_por_mes_c": {m: cl.loc[m, f"amplitude_media_{rc}"] for m in MESES},
        }
    gravar(None, f"clima_br-dwgd-sazonalidade_{INICIO_LONGO}-{FIM_TESTE}_climatologia", {
        **base_meta(mf), "entrada_climatologia": f"data/processed/clima_br-dwgd-climatologia_{INICIO_LONGO}-{FIM_TESTE}_mensal.csv",
        "regra_periodo": REGRA, "substitui": "clima_br-dwgd-sazonalidade_1961-2025_climatologia (lote 91)",
        "transformacao": "trimestre = 3 meses consecutivos (circular, inclui dez–fev) somando as médias mensais; parcela "
                         "sobre a soma das 12 médias; razão = média do mês mais chuvoso / média do mês mais seco; "
                         "amplitude anual = Tmax média de janeiro − Tmin média de julho; amplitude média mensal = média "
                         "dos 12 meses de (Tmax − Tmin). Sem índice com nome próprio.",
        "sazonalidade": out})
    return out


# ---------------------------------------------------------------- ANA 02957001
def b_ana(codigo: str = "02957001") -> pd.DataFrame:
    arqs = sorted(P.glob(f"precipitacao_ana-{codigo}_*_diario.csv"))
    if not arqs:
        raise FileNotFoundError(f"diário da {codigo} ausente: rode scripts/download/chuva_ana_pluviometros.py")
    d = pd.read_csv(arqs[0], parse_dates=["data"])
    d = d[d["chuva_mm"].notna()]
    a0, a1 = int(d["data"].dt.year.min()), int(d["data"].dt.year.max())
    linhas = []
    for ano in range(a0, a1 + 1):
        g = d[d["data"].dt.year == ano]
        n_dias = 366 if calendar.isleap(ano) else 365
        por_mes = g.groupby(g["data"].dt.month).size()
        completos = sum(1 for m in range(1, 13) if por_mes.get(m, 0) == calendar.monthrange(ano, m)[1])
        pct = 100 * len(g) / n_dias
        linhas.append({"ano": ano, "dias_no_ano": n_dias, "dias_com_valor": len(g), "pct_dias_com_valor": round(pct, 1),
                       "meses_completos": completos, "pct_meses_completos": round(100 * completos / 12, 1),
                       "total_anual_mm": round(float(g["chuva_mm"].sum()), 1) if pct >= 95 else None,
                       "total_incluido": pct >= 95})
    a = pd.DataFrame(linhas)
    abaixo = a.loc[a.pct_dias_com_valor < 80, "ano"].astype(int).tolist()
    vazios = a.loc[a.dias_com_valor == 0, "ano"].astype(int).tolist()
    tot = a.dropna(subset=["total_anual_mm"])
    meta_orig = json.loads(arqs[0].with_suffix(".json").read_text(encoding="utf-8"))
    gravar(a, f"precipitacao_ana-{codigo}_{a0}-{a1}_anual", {
        "fonte": meta_orig["fonte"], "url": meta_orig["url"], "licenca": meta_orig["licenca"],
        "entrada": f"data/processed/{arqs[0].name}", "estacao": codigo,
        "niveis_consistencia_na_entrada": meta_orig.get("niveis_consistencia"),
        "transformacao": "por ano civil: dias com valor sobre os dias do ano civil (1912 conta sobre 366 dias, embora a "
                         "série comece em 01/02); mês completo = todos os dias com valor; total anual só para anos com "
                         ">= 95 % dos dias com valor, somando os dias que existem (sem preencher falha, sem interpolar); "
                         "demais anos ficam vazios",
        "ressalva": "dado bruto (nível 1); não há versão consistida no HidroWeb para esta estação",
        "anos_abaixo_de_80pct": abaixo, "anos_vazios": vazios,
        "n_anos_com_total": int(len(tot)),
        "resumo_totais": {"media_mm": r(tot.total_anual_mm.mean(), 1), "mediana_mm": r(tot.total_anual_mm.median(), 1),
                          "maior": {"ano": int(tot.loc[tot.total_anual_mm.idxmax(), "ano"]), "mm": r(tot.total_anual_mm.max(), 1)},
                          "menor": {"ano": int(tot.loc[tot.total_anual_mm.idxmin(), "ano"]), "mm": r(tot.total_anual_mm.min(), 1)}}})
    return a


# ---------------------------------------------------------------- rede
def ponto_sede() -> tuple[float, float]:
    meta = json.loads((P / "clima_br-dwgd_1961-2025_mensal.json").read_text(encoding="utf-8"))
    lon, lat = meta["centroide_area_urbana_lonlat"]
    return lon, lat


def c1_distancias() -> pd.DataFrame:
    est = []
    aut = pd.read_csv(P / "clima_inmet-estacoes_2024-2026_pontual.csv", dtype={"codigo": str})
    for e in aut.itertuples():
        est.append({"codigo": e.codigo, "nome": e.nome, "operador": "INMET", "tipo": e.tipo, "lat": e.latitude,
                    "lon": e.longitude, "altitude_m": e.altitude, "coordenada_origem": "API apitempo do INMET",
                    "dist_centroide_km_existente": e.distancia_km, "origem_existente": "clima_inmet-estacoes_2024-2026_pontual.csv"})
    prox = pd.read_csv(P / "clima_br-dwgd-estacoes-entrada-tmax_proximas.csv")
    c739 = prox[prox.coluna_npz == 739].iloc[0]
    est.append({"codigo": "83927", "nome": "URUGUAIANA", "operador": "INMET", "tipo": "convencional",
                "lat": c739.lat, "lon": c739.lon, "altitude_m": c739.alt_m,
                "coordenada_origem": "coluna 739 do Tmax.npz do BR-DWGD; identificação como 83927 NÃO confirmada (rodada A15b)"})
    for col in (871, 1032, 1123):
        x = prox[prox.coluna_npz == col].iloc[0]
        est.append({"codigo": f"npz-{col}", "nome": "sem correspondência no INMET", "operador": "não identificado",
                    "tipo": "entrada antiga do BR-DWGD (Tmax)", "lat": x.lat, "lon": x.lon, "altitude_m": x.alt_m,
                    "coordenada_origem": "Tmax.npz do BR-DWGD", "periodo": f"{x.primeiro_dia} a {x.ultimo_dia}"})
    rio = json.loads((R / "nivel-rio_ana_exemplo-consulta.json").read_text(encoding="utf-8"))["estacao_selecionada"]
    est.append({"codigo": rio["codigo"], "nome": rio["nome"], "operador": "ANA", "tipo": "fluviométrica (não mede chuva)",
                "lat": float(rio["latitude"]), "lon": float(rio["longitude"]), "coordenada_origem": "inventário ANA (nivel_rio_ana.py)"})
    for cod in ("02957001", "02957004"):
        est.append({"codigo": cod, "nome": "não consta no repositório", "operador": "não consta", "tipo": "pluviométrica",
                    "lat": None, "lon": None, "coordenada_origem": "sem coordenadas no repositório"})
    bd = pd.read_csv(P / "clima_bdmep-zenodo-estacoes_1961-2025_pontual.csv", dtype={"cd_station": str}).head(3)
    for e in bd.itertuples():
        est.append({"codigo": e.cd_station, "nome": e.name, "operador": "INMET (espelho BDMEP no Zenodo)", "tipo": "convencional",
                    "lat": e.y, "lon": e.x, "altitude_m": e.z, "coordenada_origem": "Zenodo 17634937",
                    "dist_centroide_km_existente": e.distancia_centroide_km, "origem_existente": "clima_bdmep-zenodo-estacoes_1961-2025_pontual.csv"})
    df = pd.DataFrame(est)
    com = df.dropna(subset=["lat", "lon"])
    g = gpd.GeoDataFrame(com, geometry=[Point(xy) for xy in zip(com.lon, com.lat)], crs="EPSG:4326").to_crs(CRS_PADRAO)
    lon_s, lat_s = ponto_sede()
    sede = gpd.GeoSeries([Point(lon_s, lat_s)], crs="EPSG:4326").to_crs(CRS_PADRAO).iloc[0]
    area = carregar_area_estudo().to_crs(CRS_PADRAO)
    centroide = area.geometry.union_all().centroid if hasattr(area.geometry, "union_all") else area.unary_union.centroid
    a809 = g.loc[g.codigo == "A809", "geometry"].iloc[0]
    df.loc[com.index, "dist_sede_km"] = (g.distance(sede) / 1000).round(1).values
    df.loc[com.index, "dist_centroide_km"] = (g.distance(centroide) / 1000).round(1).values
    df.loc[com.index, "dist_a809_km"] = (g.distance(a809) / 1000).round(1).values
    dif = (df["dist_centroide_km"] - df["dist_centroide_km_existente"]).abs().max()
    nome = "clima_estacoes-distancias_inmet-ana-bdmep_atual_pontual"
    gravar(df, nome, {
        "fonte": "listas de estações já no repositório: INMET (rodada A11), BR-DWGD Tmax.npz (A15b), ANA, Zenodo/BDMEP (A13)",
        "ponto_sede": {"lonlat": [lon_s, lat_s], "definicao": "centroide da área urbanizada IBGE 2019, lido de "
                       "clima_br-dwgd_1961-2025_mensal.json; é o ponto que o livro chama de sede (decisão A69)"},
        "centroide_municipal": "centroide do limite de config/area_estudo.geojson (rodada A11)",
        "crs_distancia": f"{CRS_PADRAO} (distância plana)",
        "conferencia": f"diferença máxima entre dist_centroide_km recalculada e a já existente: {r(dif, 2)} km",
        "sem_coordenadas": ["02957001", "02957004"]})
    return df


def c2_cobertura() -> pd.DataFrame:
    d = pd.read_csv(P / "clima_inmet-estacoes-cobertura_2024-2026_diario.csv", parse_dates=["dia"])
    aut = pd.read_csv(P / "clima_inmet-estacoes_2024-2026_pontual.csv", parse_dates=["data_inicio_operacao"])
    inst = dict(zip(aut.codigo, aut.data_inicio_operacao))
    meta = json.loads((P / "clima_inmet-estacoes-cobertura_2024-2026_diario.json").read_text(encoding="utf-8"))
    ult = pd.Timestamp(meta["ultimo_registro_horario_publicado_utc"][:10])
    d = d[d["dia"] <= ult.replace(day=calendar.monthrange(ult.year, ult.month)[1])]
    d["mes"] = d["dia"].dt.to_period("M")
    g = d.groupby(["codigo", "mes"]).agg(
        dias_no_mes=("dia", "size"), dias_tmax_valida=("tmax_valida", "sum"), dias_prec_valida=("prec_valida", "sum"),
        dias_tmax_algum_dado=("horas_tmax", lambda s: int((s > 0).sum())),
        dias_prec_algum_dado=("horas_prec", lambda s: int((s > 0).sum())),
        horas_tmax=("horas_tmax", "sum"), horas_prec=("horas_prec", "sum")).reset_index()
    fim_mes = g["mes"].dt.to_timestamp(how="end")
    g["instalada"] = [fim >= inst[c].normalize() for c, fim in zip(g.codigo, fim_mes)]
    g["sem_nenhum_dado"] = (g.dias_tmax_algum_dado == 0) & (g.dias_prec_algum_dado == 0)
    g["situacao"] = np.where(~g.instalada, "não instalada",
                             np.where(g.sem_nenhum_dado, "sem nenhum dado",
                                      np.where((g.dias_tmax_valida == 0) & (g.dias_prec_valida == 0), "só dado parcial", "com dias válidos")))
    g["mes"] = g["mes"].astype(str)
    ordem = list(aut.sort_values("distancia_km").codigo)
    g["ordem"] = g.codigo.map({c: i for i, c in enumerate(ordem)})
    g = g.sort_values(["ordem", "mes"]).drop(columns="ordem")
    gravar(g, "clima_inmet-estacoes-cobertura-consolidada_2024-2026_mensal", {
        "fonte": "INMET, zips do portal de dados históricos (2025.zip de 20/03/2026; 2026.zip de 05/11/2026), via "
                 "data/processed/clima_inmet-estacoes-cobertura_2024-2026_diario.csv (rodada A11)",
        "periodo": ["2024-01", str(ult.to_period("M"))],
        "regras": {"dia": "dia civil local (UTC−3)", "dia_valido": ">= 20 horas com valor (regra A11)",
                   "algum_dado": ">= 1 hora com valor", "sem_nenhum_dado": "nenhuma hora de Tmax nem de precipitação no mês",
                   "instalada": "fim do mês >= data de início de operação na API do INMET"},
        "ultimo_registro_publicado_utc": meta["ultimo_registro_horario_publicado_utc"],
        "nota": "novembro de 2026 fica fora: o último registro publicado é de 31/10/2026; A809 em jun e jul/2026 vale "
                "este produto (decisão A69; o número do relatório da rodada 104 é versão anterior)"})
    return g


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--partes", default="a,b,c", help="a = BR-DWGD (A1-A4); b = ANA 02957001; c = estações (C1, C2)")
    partes = set(ap.parse_args().partes.split(","))
    if "a" in partes:
        d, mf = dwgd()
        c = a1_climatologia(d, mf)
        a, _ = a2_anual(d, mf)
        a3_tendencia(a, mf)
        a4_sazonalidade(c, mf)
    if "b" in partes:
        b_ana("02957001")
    if "c" in partes:
        c1_distancias()
        c2_cobertura()


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.exception("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
