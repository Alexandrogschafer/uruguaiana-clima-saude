"""
Tendência das máximas, mínimas e dias acima de cotas de referência na régua
do rio (estação fluviométrica da ANA do município; 77150000 em Uruguaiana),
1940-2026.

Entradas (data/raw, geradas por scripts/download/nivel_rio_ana.py):
  - série histórica diária (HidroSerieHistorica) mais recente: leituras das
    7h e 17h (media_diaria=0, brutas) e média diária (media_diaria=1),
    bruta (nivel_consistencia=1) e consistida (=2);
  - telemetria de 15 min, para os dias depois do fim da série histórica.

Regras:
  - máxima anual: maior leitura das 7h ou 17h do ano; ano sem leitura = maior
    valor do dia (mesma regra de scripts/paineis/dados_rio.py);
  - valor do dia: média diária consistida; se não houver, a bruta. Em 2015
    vale a decisão do projeto (rodadas 41 e 49): usa-se só o dado BRUTO
    (leituras e média bruta), não o consistido;
  - depois do último dia da série histórica: média diária da telemetria, e a
    máxima do ano inclui a maior leitura de 15 min. Leitura que se afasta
    mais de 100 cm da mediana do dia é descartada (ex.: 89,3 cm em
    30/10/2026);
  - dias acima de 650, 750 e 850 cm: valor do dia > cota;
  - mínima anual: menor valor do dia;
  - cobertura = dias com valor / dias do ano. 2026 é ano parcial.
Tendência: Mann-Kendall + Sen (scripts/utils/tendencia.py), para 1940-2026 e
1991-2026; sensibilidade sem os anos com cobertura < 80% e sem 2026.

Este produto fica em data/processed (fora do git e fora dos painéis).
Nenhum número da cheia em curso vai para produto publicado.

Uso:
    python scripts/processamento/rio_tendencia_regua.py [--estacao 77150000]
"""

import argparse
import calendar
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.append(str(RAIZ / "scripts" / "utils"))
from tendencia import mann_kendall_sen  # noqa: E402

RAW = RAIZ / "data" / "raw"
SAIDA = RAIZ / "data" / "processed" / "rio_tendencia-regua_1940-2026_anual.csv"
COTAS = (650, 750, 850)
ANO_BRUTO = 2015  # decisão do projeto: 2015 com leituras brutas
COBERTURA_MIN = 0.80
DESVIO_MAX_TELEMETRIA = 100.0
PERIODOS = {"1940-2026": (1940, 2026), "1991-2026": (1991, 2026)}

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("rio_tendencia_regua")


def serie_historica(estacao: str) -> tuple[pd.DataFrame, Path]:
    arqs = sorted(RAW.glob(f"nivel-rio_ana-serie-historica-{estacao}_1940-*_diario.csv"))
    if not arqs:
        raise FileNotFoundError("série histórica não encontrada em data/raw")
    acesso = {a: json.loads(a.with_suffix(".json").read_text(encoding="utf-8")).get("data_acesso", "") for a in arqs}
    arq = max(arqs, key=lambda a: acesso[a])
    h = pd.read_csv(arq, dtype={"codigo_estacao": str})
    return h[h["codigo_estacao"] == estacao].dropna(subset=["cota_cm"]), arq


def diario(h: pd.DataFrame) -> pd.DataFrame:
    """Valor do dia (média) e maior leitura do dia, com a regra de 2015."""
    h = h.copy()
    h["ano"] = h["data"].str[:4].astype(int)
    em_2015 = h["ano"] == ANO_BRUTO
    h = h[~em_2015 | (h["nivel_consistencia"] == 1)]  # 2015: só bruto
    med = h[h["media_diaria"] == 1].sort_values("nivel_consistencia").groupby("data").last()  # consistido vence
    leit = h[h["media_diaria"] == 0].groupby("data")["cota_cm"].max()
    d = pd.DataFrame({"valor_dia": med["cota_cm"], "consistencia": med["nivel_consistencia"], "maior_leitura": leit})
    d["origem"] = "serie_historica"
    return d


def telemetria(estacao: str, depois_de: str) -> pd.DataFrame:
    arqs = sorted(RAW.glob(f"nivel-rio_ana-telemetria-{estacao}_*_15min.csv"))
    t = pd.concat([pd.read_csv(a, dtype={"codigo_estacao": str}) for a in arqs]).drop_duplicates("data_hora")
    t = t[(t["codigo_estacao"] == estacao)].dropna(subset=["nivel_cm"])
    t["data"] = t["data_hora"].str[:10]
    t = t[t["data"] > depois_de]
    mediana = t.groupby("data")["nivel_cm"].transform("median")
    fora = (t["nivel_cm"] - mediana).abs() > DESVIO_MAX_TELEMETRIA
    if fora.any():
        logger.info("telemetria: %d leitura(s) descartada(s) por desvio > %g cm: %s", int(fora.sum()),
                    DESVIO_MAX_TELEMETRIA, t.loc[fora, ["data_hora", "nivel_cm"]].values.tolist())
    t = t[~fora]
    g = t.groupby("data")["nivel_cm"]
    d = pd.DataFrame({"valor_dia": g.mean(), "maior_leitura": g.max()})
    d["consistencia"], d["origem"] = 0, "telemetria"
    return d, int(fora.sum()), t["data_hora"].max()


def anual(d: pd.DataFrame) -> pd.DataFrame:
    d = d.copy()
    d["ano"] = d.index.str[:4].astype(int)
    linhas = []
    for a, g in d.groupby("ano"):
        leit = g["maior_leitura"].dropna()
        maxima, origem = (float(leit.max()), "leitura") if len(leit) else (float(g["valor_dia"].max()), "maior valor do dia")
        dia_max = (leit.idxmax() if len(leit) else g["valor_dia"].idxmax())
        n_dias = 366 if calendar.isleap(a) else 365
        v = g["valor_dia"].dropna()
        lin = {"ano": a, "maxima_cm": maxima, "maxima_data": dia_max, "maxima_origem": origem,
               "minima_cm": float(v.min()) if len(v) else None, "minima_data": v.idxmin() if len(v) else None,
               "dias_com_valor": int(len(v)), "cobertura_pct": round(100 * len(v) / n_dias, 1),
               "fonte_dias": "+".join(sorted(g["origem"].unique()))}
        for c in COTAS:
            lin[f"dias_acima_{c}"] = int((v > c).sum())
        linhas.append(lin)
    out = pd.DataFrame(linhas).set_index("ano")
    out["ano_parcial_ou_lacuna"] = out["cobertura_pct"] < 100 * COBERTURA_MIN
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--estacao", default="77150000")
    a = ap.parse_args()
    h, arq_serie = serie_historica(a.estacao)
    d = diario(h)
    fim_serie = d.index.max()
    tel, descartadas, ultima_tel = telemetria(a.estacao, fim_serie)
    d = pd.concat([d, tel]).sort_index()
    an = anual(d)
    ano_corrente = int(d.index.max()[:4])
    an.loc[ano_corrente, "ano_parcial_ou_lacuna"] = True

    variaveis = ["maxima_cm", "minima_cm"] + [f"dias_acima_{c}" for c in COTAS]
    linhas, tend = [], {}
    for nome, (i, f) in PERIODOS.items():
        sub = an.loc[i:f]
        for cenario, s in {"todos_os_anos": sub,
                           "sem_lacuna_e_sem_ano_corrente": sub[~sub["ano_parcial_ou_lacuna"]]}.items():
            for v in variaveis:
                r = mann_kendall_sen(s[v])
                tend[f"{nome}|{cenario}|{v}"] = r
                linhas.append({"periodo": nome, "cenario": cenario, "variavel": v, **r})
    tab = pd.DataFrame(linhas)
    an.to_csv(SAIDA.with_name("rio_regua_1940-2026_anual.csv"))
    tab.to_csv(SAIDA, index=False)

    SAIDA.with_suffix(".json").write_text(json.dumps({
        "fonte": f"ANA — estação {a.estacao}: série histórica diária (HidroSerieHistorica) e telemetria de 15 min",
        "entrada_serie": str(arq_serie.relative_to(RAIZ)), "fim_serie_historica": fim_serie,
        "telemetria_ate": ultima_tel, "telemetria_leituras_descartadas": descartadas,
        "data_processamento_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "regras": {
            "maxima_anual": "maior leitura das 7h/17h (série) ou de 15 min (telemetria, só depois do fim da série); "
                            "ano sem leitura = maior valor do dia",
            "valor_do_dia": "média diária consistida; senão bruta; depois do fim da série, média da telemetria",
            "2015": "decisão do projeto: só dado bruto (leituras e média bruta); máxima 1.143 cm, e não 1.328 cm",
            "dias_acima": f"valor do dia > {COTAS} cm", "minima_anual": "menor valor do dia",
            "telemetria_filtro": f"descartada leitura a mais de {DESVIO_MAX_TELEMETRIA:g} cm da mediana do dia",
            "cenario_sem_lacuna": f"exclui anos com cobertura < {COBERTURA_MIN:.0%} e o ano corrente ({ano_corrente}, parcial)",
            "tendencia": "Mann-Kendall com correção de empates (sem correção de autocorrelação) e declividade "
                         "de Sen com IC 95%; unidades por 10 anos",
        },
        "anos_parcial_ou_lacuna": [int(x) for x in an.index[an["ano_parcial_ou_lacuna"]]],
        "anual": "rio_regua_1940-2026_anual.csv (máxima, mínima, dias acima, cobertura por ano)",
        "aviso": "produto de trabalho, não publicado; inclui o ano da cheia em curso (2026)",
        "script": "scripts/processamento/rio_tendencia_regua.py",
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    logger.info("Gravado %s", SAIDA.relative_to(RAIZ))
    cols = ["periodo", "cenario", "variavel", "n_anos", "mk_z", "mk_p", "sen_por_10_anos",
            "sen_ic95_inf_por_10_anos", "sen_ic95_sup_por_10_anos"]
    print(tab[cols].to_string())
    print(an.loc[[2014, 2015, 2016, 2024, 2025, 2026]].to_string())


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
