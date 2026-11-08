"""
Validação da BR-DWGD diária contra a estação automática A809 (INMET,
Uruguaiana), de 2006-09-28 (início da estação) a 2025-12-31 (fim da grade).

Estação (horária, UTC):
  - 2006-2023: data/raw/clima_inmet_historico-completo_horario.parquet;
  - 2024-2025: data/raw/inmet/horario/A809_{ano}.csv (rodada A11, mais recente),
    lido com a mesma função do script da A11.
Regras da rodada A11 (scripts/download/baixar_estacoes_inmet.py): dia civil
local (UTC-3); faixas válidas Tmax -15 a 50 °C e chuva 0 a 200 mm/h; dia
válido = ≥ 20 horas com o valor. Dias que não cumprem isso são lacuna e saem
da comparação. Tmax diária = máximo das máximas horárias; chuva diária = soma.

Grade: o pixel que contém a A809 (lido do bruto do GEE) e, para referência,
as duas séries do produto diário (pixel urbano e média municipal).

Chuva: a grade é interpolada de pluviômetros com leitura diária matinal (o dia
da grade não precisa coincidir com o dia civil). Testam-se três janelas de
acúmulo da estação: dia civil local; 09h local do dia D às 09h de D+1
rotulada D; e 09h de D-1 às 09h de D rotulada D. As métricas principais usam a
janela de maior correlação; as outras ficam no CSV.

Métricas por par (série da grade × variável × janela): n dias, viés médio
(grade - estação), erro absoluto médio, correlação de Pearson; para Tmax,
dias ≥ 35 °C na grade e na estação (mesmos dias válidos) e o viés na
contagem (total e por ano).

Uso:
    python scripts/processamento/clima_br_dwgd_validacao_a809.py
"""

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.append(str(RAIZ / "scripts" / "download"))
sys.path.append(str(RAIZ / "scripts" / "utils"))
import baixar_estacoes_inmet as a11  # noqa: E402  (regras e leitor da rodada A11)
import clima_br_dwgd_diario_gee as gee  # noqa: E402

PARQUET = RAIZ / "data" / "raw" / "clima_inmet_historico-completo_horario.parquet"
DIR_A11 = RAIZ / "data" / "raw" / "inmet" / "horario"
LISTA = RAIZ / "data" / "raw" / "inmet" / "estacoes_inmet-automaticas_atual.json"
DIARIO = RAIZ / "data" / "processed" / "clima_br-dwgd_1961-2025_diario.csv"
SAIDA = RAIZ / "data" / "processed" / "clima_br-dwgd-validacao-a809_2006-2025.csv"
ESTACAO = "A809"
FIM_GRADE = "2025-12-31"
MIN_HORAS = a11.MIN_HORAS_DEFAULT
FUSO = a11.FUSO_LOCAL_H

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("clima_br_dwgd_validacao_a809")


def horario_estacao() -> pd.DataFrame:
    p = pd.read_parquet(PARQUET, columns=["codigo_estacao", "datetime_utc", "temp_max_c", "precipitacao_mm"])
    p = p[(p["codigo_estacao"] == ESTACAO) & (p["datetime_utc"].dt.year <= 2023)].drop(columns="codigo_estacao")
    partes = [p]
    for ano in (2024, 2025):
        arq = DIR_A11 / f"{ESTACAO}_{ano}.csv"
        if arq.exists():
            partes.append(a11.ler_horario(arq))
        else:  # sem o bruto da A11, cai no parquet antigo
            logger.warning("falta %s; usando o parquet para %d", arq.name, ano)
            q = pd.read_parquet(PARQUET)
            partes.append(q[(q["codigo_estacao"] == ESTACAO) & (q["datetime_utc"].dt.year == ano)]
                          [["datetime_utc", "temp_max_c", "precipitacao_mm"]])
    h = pd.concat(partes, ignore_index=True).dropna(subset=["datetime_utc"])
    h["datetime_utc"] = pd.to_datetime(h["datetime_utc"], utc=True)
    for col, (lo, hi) in a11.LIMITES.items():
        h.loc[h[col].notna() & ~h[col].between(lo, hi), col] = np.nan
    return h.drop_duplicates("datetime_utc").sort_values("datetime_utc")


def diario_estacao(h: pd.DataFrame, desloc_h: int) -> pd.DataFrame:
    """Agrega em dias que começam às (0 + desloc_h) h local. desloc_h=0 → dia civil."""
    local = h["datetime_utc"] + pd.Timedelta(hours=FUSO - desloc_h)
    dia = local.dt.tz_localize(None).dt.normalize()
    g = h.groupby(dia).agg(tmax=("temp_max_c", "max"), n_tmax=("temp_max_c", "count"),
                           pr=("precipitacao_mm", "sum"), n_pr=("precipitacao_mm", "count"))
    g.loc[g["n_tmax"] < MIN_HORAS, "tmax"] = np.nan
    g.loc[g["n_pr"] < MIN_HORAS, "pr"] = np.nan
    g.index.name = "data"
    return g


def metricas(grade: pd.Series, est: pd.Series) -> dict:
    par = pd.concat([grade.rename("g"), est.rename("e")], axis=1).dropna()
    d = par["g"] - par["e"]
    return {"n_dias": int(len(par)), "vies_medio": round(float(d.mean()), 3),
            "erro_absoluto_medio": round(float(d.abs().mean()), 3),
            "correlacao": round(float(par["g"].corr(par["e"])), 4),
            "media_grade": round(float(par["g"].mean()), 3), "media_estacao": round(float(par["e"].mean()), 3)}, par


def main() -> None:
    for arq in (PARQUET, DIARIO):
        if not arq.exists():
            sys.exit(f"falta {arq.relative_to(RAIZ)}")
    info = next(e for e in json.loads(LISTA.read_text(encoding="utf-8")) if e["CD_ESTACAO"] == ESTACAO)
    lon, lat = float(info["VL_LONGITUDE"]), float(info["VL_LATITUDE"])

    # grade: pixel que contém a estação, do bruto anual do GEE
    meta = json.loads(gee.ARQ_ESCALA.read_text(encoding="utf-8"))
    bruto = gee.ler_bruto(meta["escala_offset"])
    pix = gee.pixel_que_contem(gee.pixels_da_janela(bruto), lon, lat)
    sel = bruto[(bruto["longitude"] == pix[0]) & (bruto["latitude"] == pix[1])]
    grade = {"pixel_estacao": sel.set_index(pd.to_datetime(sel["data"]))[["Tmax", "pr"]]}
    dia = pd.read_csv(DIARIO, parse_dates=["data"], index_col="data")
    for s in ("pixel_urbano", "media_municipal"):
        grade[s] = dia[[f"Tmax_{s}", f"pr_{s}"]].set_axis(["Tmax", "pr"], axis=1)

    h = horario_estacao()
    janelas = {"dia_civil": 0, "09h_D_a_09h_D+1": 9, "09h_D-1_a_09h_D": -15}
    est = {nome: diario_estacao(h, d).loc[:FIM_GRADE] for nome, d in janelas.items()}
    civil = est["dia_civil"]
    ini = civil.index.min()
    todos = pd.date_range(ini, FIM_GRADE, freq="D")
    lac_tmax = int(civil["tmax"].reindex(todos).isna().sum())
    lac_pr = int(civil["pr"].reindex(todos).isna().sum())

    linhas, contagem_ano = [], {}
    for s, gdf in grade.items():
        g = gdf.loc[ini:FIM_GRADE]
        m, par = metricas(g["Tmax"], civil["tmax"])
        g35, e35 = int((par["g"] >= 35).sum()), int((par["e"] >= 35).sum())
        por_ano = pd.DataFrame({"grade": (par["g"] >= 35).groupby(par.index.year).sum(),
                                "estacao": (par["e"] >= 35).groupby(par.index.year).sum(),
                                "dias_validos": par.groupby(par.index.year).size()})
        por_ano["vies"] = por_ano["grade"] - por_ano["estacao"]
        contagem_ano[s] = por_ano
        anos_cheios = por_ano[por_ano["dias_validos"] >= 330]
        linhas.append({"serie_grade": s, "variavel": "Tmax", "janela_estacao": "dia_civil", **m,
                       "dias_ge35_grade": g35, "dias_ge35_estacao": e35, "vies_dias_ge35_total": g35 - e35,
                       "vies_dias_ge35_relativo_pct": round(100 * (g35 - e35) / e35, 1) if e35 else None,
                       "vies_dias_ge35_por_ano_medio": round(float(por_ano["vies"].mean()), 2),
                       "vies_dias_ge35_por_ano_medio_anos_330d": round(float(anos_cheios["vies"].mean()), 2),
                       "n_anos_330d": int(len(anos_cheios))})
        for nome, e in est.items():
            m, _ = metricas(g["pr"], e["pr"])
            linhas.append({"serie_grade": s, "variavel": "pr", "janela_estacao": nome, **m})
    tab = pd.DataFrame(linhas)
    melhor = (tab[(tab["variavel"] == "pr") & (tab["serie_grade"] == "pixel_estacao")]
              .sort_values("correlacao", ascending=False).iloc[0]["janela_estacao"])
    tab["janela_principal"] = (tab["variavel"] == "Tmax") | (tab["janela_estacao"] == melhor)
    tab.to_csv(SAIDA, index=False)
    por_ano_csv = SAIDA.with_name(SAIDA.stem + "_dias-ge35-por-ano.csv")
    pd.concat(contagem_ano, names=["serie_grade", "ano"]).to_csv(por_ano_csv)

    SAIDA.with_suffix(".json").write_text(json.dumps({
        "fonte_grade": "BR-DWGD v3.2.4 diária via GEE (projects/ee-alexandrexavier/assets/BR-DWGD)",
        "fonte_estacao": f"INMET {ESTACAO} (automática), horária: parquet histórico (2006-2023) + brutos da "
                         "rodada A11 (2024-2025)",
        "estacao_lonlat": [lon, lat], "pixel_estacao_centro_lonlat": list(pix),
        "periodo": [str(ini.date()), FIM_GRADE],
        "data_processamento_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "regras_estacao": {"dia": f"dia civil local (UTC{FUSO:+d}) para Tmax", "dia_valido": f">= {MIN_HORAS} horas",
                           "faixas": a11.LIMITES, "tmax_diaria": "máximo das máximas horárias",
                           "pr_diaria": "soma das horas"},
        "dias_no_periodo": int(len(todos)), "dias_lacuna_tmax": lac_tmax, "dias_lacuna_pr": lac_pr,
        "janelas_chuva": {"dia_civil": "00h-24h local, rótulo D",
                          "09h_D_a_09h_D+1": "09h local de D a 09h de D+1 (12 UTC), rótulo D",
                          "09h_D-1_a_09h_D": "09h local de D-1 a 09h de D (12 UTC), rótulo D"},
        "janela_chuva_principal": melhor,
        "criterio_janela": "maior correlação no pixel da estação",
        "colunas": {"vies_medio": "média de (grade - estação)", "erro_absoluto_medio": "média de |grade - estação|",
                    "correlacao": "Pearson nos dias válidos em comum",
                    "vies_dias_ge35_total": "dias Tmax ≥ 35 °C na grade menos na estação, mesmos dias válidos",
                    "vies_dias_ge35_por_ano_medio_anos_330d": "média anual do viés só nos anos com ≥ 330 dias válidos"},
        "por_ano": por_ano_csv.name,
        "ressalva": "não foi verificado se a A809 entra na interpolação da BR-DWGD; se entra, a comparação "
                    "não é independente",
        "script": "scripts/processamento/clima_br_dwgd_validacao_a809.py",
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    logger.info("Gravado %s; janela de chuva principal: %s; lacunas Tmax %d / chuva %d de %d dias",
                SAIDA.relative_to(RAIZ), melhor, lac_tmax, lac_pr, len(todos))
    print(tab.to_string())
    print(contagem_ano["pixel_estacao"].to_string())


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
