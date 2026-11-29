"""
Índices anuais de extremos de temperatura e chuva a partir da BR-DWGD diária
(data/processed/clima_br-dwgd_1961-2025_diario.csv, gerado por
scripts/download/clima_br_dwgd_diario_gee.py), para as duas séries: pixel
urbano e média municipal.

Índices por ano civil:
  - dias_tmax_ge35, dias_tmax_ge32: dias com Tmax ≥ 35 °C / ≥ 32 °C;
  - noites_tmin_ge20: dias com Tmin ≥ 20 °C;
  - ondas_calor_n, ondas_calor_dias: sequências de ≥ 3 dias com Tmax acima do
    percentil 90 do dia do calendário. Percentil calibrado em 1991-2020, com
    janela móvel de 5 dias centrada (convenção do ETCCDI para TX90p); 29/02
    usa o limiar de 28/02. Onda que cruza a virada do ano conta no ano em que
    começa (ondas_calor_n); os dias contam no ano civil de cada dia
    (ondas_calor_dias);
  - tmax_abs e tmax_abs_data (primeira data, se houver empate);
  - dias_pr_ge30, dias_pr_ge50: dias com chuva ≥ 30 / ≥ 50 mm;
  - rx1day: chuva máxima diária do ano;
  - cdd: maior sequência de dias consecutivos com chuva < 1 mm DENTRO do ano
    civil (a sequência é cortada em 31/12 e 01/01), com início e fim.
A maior sequência seca da série inteira (sem cortar na virada do ano) vai
para o .json.

Tendência da contagem anual de dias com Tmax ≥ 35 °C: Mann-Kendall (com
correção de empates) e declividade de Sen; mínimos quadrados para referência.

Regra do período (lote 91, scripts/utils/periodo_livro.py): o CSV anual guarda
1961-2025 (2025 só para desenho, esmaecido); tendências, médias de período e o
resumo da série do .json terminam em 2024.

Uso:
    python scripts/processamento/clima_br_dwgd_extremos.py
"""

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
from periodo_livro import FIM_TESTE, INICIO_RECENTE, REGRA  # noqa: E402
ENTRADA = RAIZ / "data" / "processed" / "clima_br-dwgd_1961-2025_diario.csv"
SAIDA = RAIZ / "data" / "processed" / "clima_br-dwgd-extremos_1961-2025_anual.csv"
SERIES = {"pixel_urbano": "pixel urbano", "media_municipal": "média municipal"}
CALIB = ("1991-01-01", "2020-12-31")
JANELA_P90 = 5
MIN_ONDA = 3
LIMIAR_SECO = 1.0

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("clima_br_dwgd_extremos")


def dia_calendario(idx: pd.DatetimeIndex) -> np.ndarray:
    """Dia do ano 1..365 num ano sem bissexto; 29/02 vira 28/02 (59)."""
    base = pd.to_datetime({"year": 2001, "month": idx.month, "day": np.where(
        (idx.month == 2) & (idx.day == 29), 28, idx.day)})
    return base.dt.dayofyear.to_numpy()


def limiar_p90(tmax: pd.Series) -> pd.Series:
    """P90 por dia do calendário, 1991-2020, janela de 5 dias centrada (circular na virada do ano)."""
    cal = tmax.loc[CALIB[0]:CALIB[1]]
    doy = dia_calendario(cal.index)
    meia = JANELA_P90 // 2
    lim = {}
    for d in range(1, 366):
        vizinhos = [((d - 1 + k) % 365) + 1 for k in range(-meia, meia + 1)]
        lim[d] = np.nanpercentile(cal.to_numpy()[np.isin(doy, vizinhos)], 90)
    return pd.Series(lim)


def sequencias(flag: pd.Series) -> pd.DataFrame:
    """Sequências de True consecutivos: início, fim, duração."""
    f = flag.to_numpy().astype(int)
    d = np.diff(np.concatenate([[0], f, [0]]))
    ini, fim = np.where(d == 1)[0], np.where(d == -1)[0] - 1
    return pd.DataFrame({"inicio": flag.index[ini], "fim": flag.index[fim], "dias": fim - ini + 1})


def indices_serie(df: pd.DataFrame, suf: str) -> tuple[pd.DataFrame, dict]:
    tx, tn, pr = df[f"Tmax_{suf}"], df[f"Tmin_{suf}"], df[f"pr_{suf}"]
    ano = df.index.year
    lim = limiar_p90(tx)
    acima = pd.Series(tx.to_numpy() > lim.loc[dia_calendario(df.index)].to_numpy(), index=df.index)
    ondas = sequencias(acima)
    ondas = ondas[ondas["dias"] >= MIN_ONDA]
    dia_em_onda = pd.Series(False, index=df.index)
    for _, o in ondas.iterrows():
        dia_em_onda.loc[o["inicio"]:o["fim"]] = True

    g = pd.DataFrame(index=pd.Index(sorted(set(ano)), name="ano"))
    g["dias_tmax_ge35"] = (tx >= 35).groupby(ano).sum()
    g["dias_tmax_ge32"] = (tx >= 32).groupby(ano).sum()
    g["noites_tmin_ge20"] = (tn >= 20).groupby(ano).sum()
    g["ondas_calor_n"] = ondas.groupby(ondas["inicio"].dt.year).size().reindex(g.index, fill_value=0)
    g["ondas_calor_dias"] = dia_em_onda.groupby(ano).sum()
    g["tmax_abs"] = tx.groupby(ano).max()
    g["tmax_abs_data"] = tx.groupby(ano).idxmax().dt.strftime("%Y-%m-%d")
    g["dias_pr_ge30"] = (pr >= 30).groupby(ano).sum()
    g["dias_pr_ge50"] = (pr >= 50).groupby(ano).sum()
    g["rx1day"] = pr.groupby(ano).max()
    g["rx1day_data"] = pr.groupby(ano).idxmax().dt.strftime("%Y-%m-%d")
    cdd, cdd_ini, cdd_fim = [], [], []
    for a in g.index:
        s = sequencias(pr[ano == a] < LIMIAR_SECO)
        m = s.loc[s["dias"].idxmax()] if len(s) else None
        cdd.append(int(m["dias"]) if m is not None else 0)
        cdd_ini.append(m["inicio"].strftime("%Y-%m-%d") if m is not None else None)
        cdd_fim.append(m["fim"].strftime("%Y-%m-%d") if m is not None else None)
    g["cdd"], g["cdd_inicio"], g["cdd_fim"] = cdd, cdd_ini, cdd_fim
    g = g.add_suffix(f"_{suf}")

    seco = sequencias(pr < LIMIAR_SECO).sort_values("dias", ascending=False)
    top = seco.head(5)
    i_max = tx.idxmax()
    resumo = {
        "limiar_p90_tmax_min_max": [round(float(lim.min()), 2), round(float(lim.max()), 2)],
        "maior_sequencia_seca_serie": [{"dias": int(r["dias"]), "inicio": r["inicio"].strftime("%Y-%m-%d"),
                                        "fim": r["fim"].strftime("%Y-%m-%d")} for _, r in top.iterrows()],
        "maior_tmax_serie": {"valor": round(float(tx.max()), 2), "data": i_max.strftime("%Y-%m-%d")},
        "maior_onda_calor": ({"dias": int(ondas["dias"].max()),
                              "inicio": ondas.loc[ondas["dias"].idxmax(), "inicio"].strftime("%Y-%m-%d")}
                             if len(ondas) else None),
        "n_ondas_calor_total": int(len(ondas)),
    }
    return g, resumo


def mann_kendall_sen(y: pd.Series) -> dict:
    """Mann-Kendall com correção de empates + declividade de Sen; MQO para referência."""
    x = y.index.to_numpy(dtype=float)
    v = y.to_numpy(dtype=float)
    n = len(v)
    s = sum(np.sign(v[j] - v[i]) for i in range(n - 1) for j in range(i + 1, n))
    _, cont = np.unique(v, return_counts=True)
    var_s = (n * (n - 1) * (2 * n + 5) - sum(t * (t - 1) * (2 * t + 5) for t in cont)) / 18
    z = (s - np.sign(s)) / np.sqrt(var_s) if s != 0 else 0.0
    p = 2 * (1 - stats.norm.cdf(abs(z)))
    sen = stats.theilslopes(v, x)
    mqo = stats.linregress(x, v)
    tau = stats.kendalltau(x, v)
    return {"n_anos": n, "periodo": [int(x.min()), int(x.max())], "mann_kendall_S": int(s),
            "mann_kendall_z": round(float(z), 3), "mann_kendall_p": round(float(p), 4),
            "kendall_tau": round(float(tau.statistic), 3),
            "sen_dias_por_decada": round(float(sen.slope) * 10, 3),
            "sen_ic95_dias_por_decada": [round(float(sen.low_slope) * 10, 3) + 0.0, round(float(sen.high_slope) * 10, 3) + 0.0],
            "mqo_dias_por_decada": round(float(mqo.slope) * 10, 3), "mqo_p": round(float(mqo.pvalue), 4),
            "mqo_r2": round(float(mqo.rvalue ** 2), 3)}


def main() -> None:
    if not ENTRADA.exists():
        sys.exit(f"falta {ENTRADA.relative_to(RAIZ)} — rodar scripts/download/clima_br_dwgd_diario_gee.py")
    df = pd.read_csv(ENTRADA, parse_dates=["data"], index_col="data")
    if df.isna().any().any():
        logger.warning("há NaN na série diária: %s", df.isna().sum().to_dict())
    partes, resumos, tendencias, medias = [], {}, {}, {}
    teste = df.loc[:f"{FIM_TESTE}-12-31"]
    for suf in SERIES:
        g, _ = indices_serie(df, suf)          # CSV: todos os anos (2025 só para desenho)
        _, resumos[suf] = indices_serie(teste, suf)  # resumo da série: até FIM_TESTE
        partes.append(g)
        y = g[f"dias_tmax_ge35_{suf}"].loc[:FIM_TESTE]
        i0 = int(y.index.min())
        tendencias[suf] = {f"{i0}-{FIM_TESTE}": mann_kendall_sen(y),
                           f"{INICIO_RECENTE}-{FIM_TESTE}": mann_kendall_sen(y.loc[INICIO_RECENTE:])}
        medias[suf] = {p: round(float(y.loc[int(p[:4]):int(p[5:])].mean()), 2)
                       for p in ["1961-1990", "1991-2020", f"2011-{FIM_TESTE}"]}
    out = pd.concat(partes, axis=1)
    out.round(2).to_csv(SAIDA)

    meta_dia = json.loads(ENTRADA.with_suffix(".json").read_text(encoding="utf-8"))
    SAIDA.with_suffix(".json").write_text(json.dumps({
        "fonte": "derivado de data/processed/clima_br-dwgd_1961-2025_diario.csv (BR-DWGD v3.2.4, GEE)",
        "colecao_gee": meta_dia.get("colecao_gee"), "versao": meta_dia.get("versao"),
        "licenca": "CC BY 4.0 (herdada)", "doi_artigo": "10.1002/joc.7731",
        "data_processamento_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "codigo_ibge": meta_dia.get("codigo_ibge"), "series": SERIES,
        "definicoes": {
            "dias_tmax_ge35 / ge32": "dias com Tmax ≥ 35 / ≥ 32 °C",
            "noites_tmin_ge20": "dias com Tmin ≥ 20 °C",
            "ondas_calor": f"≥ {MIN_ONDA} dias consecutivos com Tmax > P90 do dia do calendário; P90 calibrado em "
                           f"{CALIB[0][:4]}-{CALIB[1][:4]} com janela móvel de {JANELA_P90} dias centrada; 29/02 usa "
                           "o limiar de 28/02; ondas_calor_n conta no ano de início, ondas_calor_dias no ano de cada dia",
            "tmax_abs": "máximo anual de Tmax e a primeira data em que ocorreu",
            "dias_pr_ge30 / ge50": "dias com chuva ≥ 30 / ≥ 50 mm",
            "rx1day": "chuva máxima diária do ano (e data)",
            "cdd": f"maior sequência de dias consecutivos com chuva < {LIMIAR_SECO:g} mm dentro do ano civil "
                   "(cortada na virada do ano)",
        },
        "regra_periodo": REGRA,
        "periodo_csv": "1961-2025 (2025 só para desenho, esmaecido e fora do teste)",
        "periodo_de_tendencia_medias_e_resumo": f"até {FIM_TESTE}",
        "media_dias_tmax_ge35": medias,
        "tendencia_dias_tmax_ge35": tendencias,
        "resumo_serie": resumos,
        "script": "scripts/processamento/clima_br_dwgd_extremos.py",
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    logger.info("Gravado %s (%d anos)", SAIDA.relative_to(RAIZ), len(out))
    print(json.dumps({"medias": medias, "tendencia": tendencias, "resumo": resumos}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
