"""
Conferência da Tmin do BR-DWGD e comparação da grade com as normais do INMET
(rodada A70). Só cálculo sobre produtos já existentes; nenhum produto da A69 é
alterado e nenhum ano é removido da série principal.

Parte A
  A1/A2  anomalia mensal de Tmin e Tmax (1961-2024, 768 meses, pixel urbano e
         média municipal) contra a média do mesmo mês na climatologia
         1961-2024, em °C e em desvios padrão do mês (desvio padrão amostral,
         ddof=1); limiar de listagem |desvio| > 3 °C
  A3     contagens, meses de 1986-1987 e blocos de meses consecutivos
  A4     Mann-Kendall (empates) + Sen (IC 95 %) para Tmin e média simples de
         Tmax e Tmin, janelas 1961-2024 e 1991-2024, em três versões: série
         completa, sem 1986 e 1987, sem 1986 (teste de sensibilidade apenas)

Parte B
  médias do BR-DWGD (chuva, Tmax, Tmin) nos três períodos das normais
  (1961-1990, 1981-2010, 1991-2020), mês a mês e no ano, lado a lado com a
  normal da estação 83927 e a diferença grade − normal.
  Ressalva: a 83927 é provavelmente entrada da grade nesses períodos (coluna
  739 do Tmax.npz, rodada A15b): comparação de consistência, não validação.

Regra do período (lote 91, scripts/utils/periodo_livro.py): anomalias, climatologia de
referência e testes terminam em 2024; 2025 fica fora (célula sem estação de entrada).

Uso:
    python scripts/processamento/clima_br_dwgd_conferencia_tmin.py
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
from tendencia import mann_kendall_sen  # noqa: E402
from periodo_livro import FIM_TESTE, INICIO_LONGO, INICIO_RECENTE, REGRA  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("clima_br_dwgd_conferencia_tmin")

P = RAIZ / "data" / "processed"
SCRIPT = "scripts/processamento/clima_br_dwgd_conferencia_tmin.py"
RECORTES = ("pixel_urbano", "media_municipal")
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
LIMIAR_C = 3.0
PERIODOS = ("1961-1990", "1981-2010", "1991-2020")
RESSALVA_TMED = ("tmed_simples = (Tmax + Tmin) / 2, 'média simples de Tmax e Tmin'; não é média compensada e não se "
                 "compara com a normal de temperatura média do INMET.")
RESSALVA_MK = ("Mann-Kendall com correção de empates e declividade de Sen com IC 95 % (scripts/utils/tendencia.py); "
               "sem correção de autocorrelação.")
RESSALVA_B = ("A grade e a estação não são independentes: a 83927 é provavelmente uma das estações de entrada do "
              "BR-DWGD nesses períodos (coluna 739 do Tmax.npz, de 1961 a 2019-03-30, identificação não confirmada, "
              "rodada A15b). A comparação é de consistência, não de validação.")


def agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def gravar(df: pd.DataFrame, nome: str, meta: dict) -> None:
    df.to_csv(P / f"{nome}.csv", index=False)
    meta = {**meta, "produto": f"{nome}.csv", "data_processamento_utc": agora(), "script": SCRIPT}
    (P / f"{nome}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("gravado %s", nome)


def ler(nome: str, **kw) -> pd.DataFrame:
    arq = P / nome
    if not arq.exists():
        raise FileNotFoundError(f"{arq} ausente: rode a cadeia do capítulo 2 (clima_br_dwgd.py e clima_capitulo2_series.py)")
    return pd.read_csv(arq, **kw)


# ---------------------------------------------------------------- Parte A
def blocos(meses: list[pd.Period]) -> list[dict]:
    """Agrupa meses consecutivos (diferença de 1 mês) em blocos."""
    out, atual = [], []
    for m in sorted(meses):
        if atual and (m - atual[-1]).n != 1:
            out.append(atual)
            atual = []
        atual.append(m)
    if atual:
        out.append(atual)
    return [{"inicio": str(b[0]), "fim": str(b[-1]), "n_meses": len(b)} for b in out]


def parte_a1_a3(d: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    linhas = []
    for var in ("Tmin", "Tmax"):
        for rc in RECORTES:
            col = f"{var}_{rc}"
            g = d.groupby("m")[col]
            media, dp = g.transform("mean"), g.transform("std")
            for (_, r), mu, s in zip(d.iterrows(), media, dp):
                linhas.append({"variavel": var, "recorte": rc, "ano": r["ano"], "mes_num": r["m"], "mes": MESES[r["m"] - 1],
                               "valor_c": round(r[col], 2), f"media_mes_{INICIO_LONGO}_{FIM_TESTE}_c": round(mu, 2), "dp_mes_c": round(s, 3),
                               "desvio_c": round(r[col] - mu, 2), "desvio_dp": round((r[col] - mu) / s, 2)})
    a = pd.DataFrame(linhas)
    a["acima_limiar"] = a["desvio_c"].abs() > LIMIAR_C
    resumo = {}
    for (var, rc), g in a.groupby(["variavel", "recorte"]):
        s = g[g.acima_limiar]
        per = [pd.Period(f"{int(r.ano)}-{int(r.mes_num):02d}", "M") for r in s.itertuples()]
        resumo[f"{var}_{rc}"] = {
            "n_meses_acima": int(len(s)), "n_positivos": int((s.desvio_c > 0).sum()), "n_negativos": int((s.desvio_c < 0).sum()),
            "n_em_1986_1987": int(s.ano.isin([1986, 1987]).sum()), "anos": sorted(s.ano.astype(int).unique().tolist()),
            "blocos_consecutivos": blocos(per),
            "maior_desvio_abs": None if s.empty else {"ano": int(s.loc[s.desvio_c.abs().idxmax(), "ano"]),
                                                      "mes": s.loc[s.desvio_c.abs().idxmax(), "mes"],
                                                      "desvio_c": float(s.loc[s.desvio_c.abs().idxmax(), "desvio_c"])},
            "desvio_medio_anual_c": {int(k): round(float(v), 2) for k, v in g.groupby("ano").desvio_c.mean().items()
                                     if abs(v) >= 1.0},
        }
    return a, resumo


def parte_a4(an: pd.DataFrame) -> pd.DataFrame:
    s = an.set_index("ano")
    versoes = {"completa": [], "sem_1986_1987": [1986, 1987], "sem_1986": [1986]}
    linhas = []
    for rc in RECORTES:
        for var in ("tmin_media", "tmed_simples"):
            for ini, fim in ((INICIO_LONGO, FIM_TESTE), (INICIO_RECENTE, FIM_TESTE)):
                for nome, fora in versoes.items():
                    y = s.loc[ini:fim, f"{var}_{rc}"].drop(index=fora, errors="ignore")
                    t = mann_kendall_sen(y)
                    linhas.append({"recorte": rc, "variavel": var, "janela": f"{ini}-{fim}", "versao": nome,
                                   "anos_excluidos": " ".join(map(str, [a for a in fora if ini <= a <= fim])) or "nenhum",
                                   "n": t["n_anos"], "S": t["mk_S"], "z": t["mk_z"], "p": t["mk_p"],
                                   "sen_por_decada": t["sen_por_10_anos"], "ic95_inf": t["sen_ic95_inf_por_10_anos"],
                                   "ic95_sup": t["sen_ic95_sup_por_10_anos"], "significativo_5pct": bool(t["mk_p"] < 0.05)})
    t = pd.DataFrame(linhas)
    # marca onde a significância muda em relação à série completa
    base = t[t.versao == "completa"].set_index(["recorte", "variavel", "janela"]).significativo_5pct
    t["muda_significancia"] = [r.significativo_5pct != base[(r.recorte, r.variavel, r.janela)] for r in t.itertuples()]
    return t


# ---------------------------------------------------------------- Parte B
def parte_b(d: pd.DataFrame, an: pd.DataFrame) -> pd.DataFrame:
    n = ler("clima_inmet-normais_1961-2020_mensal.csv")
    mapa = {"precipitacao_mm": "pr", "temp_max_c": "Tmax", "temp_min_c": "Tmin"}
    col_anual = {"pr": "pr_total_mm", "Tmax": "tmax_media", "Tmin": "tmin_media"}
    linhas = []
    for per in PERIODOS:
        i, f = map(int, per.split("-"))
        dp, ap = d[(d.ano >= i) & (d.ano <= f)], an[(an.ano >= i) & (an.ano <= f)]
        for var_n, var in mapa.items():
            nn = n[(n.periodo == per) & (n.variavel == var_n)].set_index("mes")["valor"]
            for k, mes in enumerate(MESES + ["ano"], start=1):
                l = {"periodo": per, "variavel": var, "mes": mes, "normal_83927": float(nn[mes]), "n_anos_grade": int(ap.ano.nunique())}
                for rc in RECORTES:
                    if mes == "ano":
                        g = ap[f"{col_anual[var]}_{rc}"].mean()
                    else:
                        g = dp.loc[dp.m == k, f"{var}_{rc}"].mean()
                    l[f"grade_{rc}"] = round(float(g), 2)
                    l[f"dif_{rc}"] = round(float(g) - float(nn[mes]), 2)
                linhas.append(l)
    return pd.DataFrame(linhas)


def resumo_b(b: pd.DataFrame) -> dict:
    out = {}
    for var in ("pr", "Tmax", "Tmin"):
        s = b[(b.variavel == var) & (b.mes == "ano")].set_index("periodo")
        r = {"normal_83927": s["normal_83927"].to_dict()}
        r["normal_amplitude_entre_periodos"] = round(float(s.normal_83927.max() - s.normal_83927.min()), 2)
        r["normal_ordem_decrescente"] = s.normal_83927.sort_values(ascending=False).index.tolist()
        for rc in RECORTES:
            g = s[f"grade_{rc}"]
            r[f"grade_{rc}"] = g.to_dict()
            r[f"grade_{rc}_amplitude_entre_periodos"] = round(float(g.max() - g.min()), 2)
            r[f"grade_{rc}_ordem_decrescente"] = g.sort_values(ascending=False).index.tolist()
            r[f"grade_{rc}_mesma_ordem_da_normal"] = r[f"grade_{rc}_ordem_decrescente"] == r["normal_ordem_decrescente"]
        out[var] = r
    return out


def main() -> None:
    d = ler("clima_br-dwgd_1961-2025_mensal.csv", parse_dates=["mes"])
    d["ano"], d["m"] = d["mes"].dt.year, d["mes"].dt.month
    an = ler("clima_br-dwgd_1961-2025_anual.csv")
    meta_dwgd = json.loads((P / "clima_br-dwgd_1961-2025_mensal.json").read_text(encoding="utf-8"))
    base = {"fonte": meta_dwgd["fonte"], "licenca": meta_dwgd["licenca"], "doi_artigo": meta_dwgd["doi_artigo"],
            "codigo_ibge": meta_dwgd["codigo_ibge"], "rodada": "A70"}

    a, res_a = parte_a1_a3(d[d["ano"] <= FIM_TESTE].reset_index(drop=True))
    gravar(a, f"clima_br-dwgd-anomalias-temperatura_{INICIO_LONGO}-{FIM_TESTE}_mensal", {
        **base, "entrada": "data/processed/clima_br-dwgd_1961-2025_mensal.csv", "periodo": [INICIO_LONGO, FIM_TESTE],
        "regra_periodo": REGRA, "substitui": "clima_br-dwgd-anomalias-temperatura_1961-2025_mensal (lote 91)",
        "transformacao": f"desvio de cada mês em relação à média do mesmo mês do calendário em {INICIO_LONGO}-{FIM_TESTE} (°C) e em "
                         "desvios padrão amostrais do mesmo mês (ddof=1); acima_limiar = |desvio_c| > 3 °C",
        "limiar_c": LIMIAR_C, "resumo": res_a,
        "ressalva": "varredura apenas: nenhum mês foi corrigido, removido ou classificado como erro; o produto da A69 não muda"})

    t = parte_a4(an)
    gravar(t, f"clima_br-dwgd-tendencia-sensibilidade-tmin_{INICIO_LONGO}-{FIM_TESTE}_anual", {
        **base, "entrada": "data/processed/clima_br-dwgd_1961-2025_anual.csv",
        "regra_periodo": REGRA, "substitui": "clima_br-dwgd-tendencia-sensibilidade-tmin_1961-2025_anual (lote 91)",
        "metodo": RESSALVA_MK, "ressalva_tmed_simples": RESSALVA_TMED,
        "versoes": {"completa": "série inteira (igual à A69)", "sem_1986_1987": "sem os anos 1986 e 1987",
                    "sem_1986": "sem o ano 1986"},
        "ressalva": "teste de sensibilidade; a série principal (A69) não foi alterada e nenhum ano foi declarado erro",
        "muda_significancia": "True quando p < 0,05 difere da versão completa na mesma combinação"})

    b = parte_b(d, an)
    gravar(b, "clima_br-dwgd-x-normais-inmet_1961-2020_mensal", {
        **base, "entradas": ["data/processed/clima_br-dwgd_1961-2025_mensal.csv", "data/processed/clima_br-dwgd_1961-2025_anual.csv",
                             "data/processed/clima_inmet-normais_1961-2020_mensal.csv"],
        "transformacao": "grade: média dos anos do período para cada mês (chuva mensal, Tmax e Tmin mensais) e, no ano, "
                         "média dos totais anuais (chuva) ou das médias anuais (Tmax, Tmin); dif = grade − normal",
        "ressalva_independencia": RESSALVA_B,
        "ressalva_normal": "a normal do INMET usa critério de completude próprio (anos com meses completos); a grade não tem falha",
        "resumo_anual": resumo_b(b)})


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.exception("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
