"""
Completude da vigilância da qualidade da água (SISAGUA) do município, por
ano e parâmetro básico, contra o mínimo da Diretriz Nacional do Plano de
Amostragem da Vigilância da Qualidade da Água para Consumo Humano
(Ministério da Saúde, 2016, Tabelas 3 e 4):
    cloro residual livre, turbidez, coliformes totais/E. coli:
        até 5.000 hab.: 6/mês; 5.001-10.000: 9; 10.001-50.000: 8 + 1 a cada 7,5 mil;
        50.001-200.000: 10 + 1 a cada 10 mil; 200.001-500.000: 20 + 1 a cada 20 mil;
        acima de 500.000: 35 + 1 a cada 50 mil
    fluoreto: até 50 mil: 5/mês; até 100 mil: 7; até 200 mil: 9; até 500 mil: 13;
        até 1 milhão: 18; acima: 27
O "1 a cada N mil" é ⌈população / N mil⌉ sobre a população total: é a
leitura que reproduz o relatório oficial do SISAGUA "Cumprimento da Diretriz
Nacional do Plano de Amostragem" (ex.: Vitória-ES 2016, 355.875 hab., mínimo
anual de 456 = 12 × (20 + 18)).
Como no relatório oficial, amostras de motivo "Surto" ou "Desastre" não
contam. Residual desinfetante = cloro residual livre + combinado + dióxido de
cloro. Uma amostra = um NU_AMOSTRA com o parâmetro analisado.

População: série do acervo (estimativas IBGE + Censo 2022, arquivo
populacao-serie-temporal_ibge-sidra_1970-2026_municipal.csv); ano sem valor
usa o ano anterior mais próximo (2023 usa o Censo 2022).

Entradas: data/raw/sisagua/ (de scripts/download/agua_sisagua.py)
Saídas:
    data/processed/agua-vigilancia_sisagua_2014-2026_anual.csv     (+ .json)
    data/processed/agua-formas-abastecimento_sisagua_2014-2026_anual.csv (+ .json)

Uso:
    python scripts/processamento/agua_sisagua_completude.py --codigo-ibge 4322400
"""

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
DIR_RAW = RAIZ / "data" / "raw" / "sisagua"
POP = RAIZ / "data" / "processed" / "populacao-serie-temporal_ibge-sidra_1970-2026_municipal.csv"
DIR_PROC = RAIZ / "data" / "processed"

GRUPOS = {
    "turbidez": ["Turbidez (uT)"],
    "coliformes_totais_e_coli": ["Coliformes totais", "Escherichia coli"],
    "residual_desinfetante": ["Cloro residual livre (mg/L)", "Cloro residual combinado (mg/L)", "Dióxido de cloro (mg/L)"],
    "fluoreto": ["Fluoreto (mg/L)"],
}


def minimo_mensal(grupo: str, pop: float) -> int:
    if grupo == "fluoreto":
        for teto, n in [(50_000, 5), (100_000, 7), (200_000, 9), (500_000, 13), (1_000_000, 18)]:
            if pop <= teto:
                return n
        return 27
    if pop <= 5_000:
        return 6
    if pop <= 10_000:
        return 9
    for teto, base, passo in [(50_000, 8, 7_500), (200_000, 10, 10_000), (500_000, 20, 20_000)]:
        if pop <= teto:
            return base + math.ceil(pop / passo)
    return 35 + math.ceil(pop / 50_000)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", default="4322400")
    a = ap.parse_args()
    arqs = sorted(DIR_RAW.glob(f"vigilancia_parametros_basicos_*_{a.codigo_ibge}.csv"))
    df = pd.concat([pd.read_csv(f, dtype=str) for f in arqs if f.stat().st_size > 1], ignore_index=True)
    df = df[~df["TP_MOTIVO_COLETA"].isin(["Surto", "Desastre"])]
    pop = pd.read_csv(POP).set_index("ano")["populacao_total"]
    hoje = datetime.now(timezone.utc)

    linhas = []
    for ano in sorted(df["NU_ANO"].astype(int).unique()):
        d = df[df["NU_ANO"].astype(int) == ano]
        p = float(pop[pop.index <= ano].iloc[-1])
        meses = 12 if ano < hoje.year else hoje.month - 1  # ano corrente: só meses fechados
        for g, params in GRUPOS.items():
            n = d.loc[d["PARAMETRO"].isin(params), "NU_AMOSTRA"].nunique()
            minimo = minimo_mensal(g, p) * meses
            linhas.append({"ano": ano, "parametro": g, "amostras_analisadas": n,
                           "minimo_diretriz": minimo, "pct_cumprimento": round(100 * n / minimo, 1) if minimo else None,
                           "meses_considerados": meses, "populacao_ibge": int(p),
                           "meses_com_amostra": d.loc[d["PARAMETRO"].isin(params), "NU_MES"].nunique()})
    tab = pd.DataFrame(linhas)
    destino = DIR_PROC / f"agua-vigilancia_sisagua_{tab.ano.min()}-{tab.ano.max()}_anual.csv"
    tab.to_csv(destino, index=False)

    cad = pd.read_csv(DIR_RAW / f"cadastro_populacao_abastecida_{a.codigo_ibge}.csv", dtype=str)
    cad["pop"] = pd.to_numeric(cad["NU_VALOR_POPULACAO_ESTIMADA"], errors="coerce")
    formas = (cad.groupby(["NU_ANO", "TP_ABASTECIMENTO"])
                 .agg(n_formas=("NU_SOLUCAO_ABASTECIMENTO", "nunique"), populacao_estimada=("pop", "sum"))
                 .reset_index().rename(columns={"NU_ANO": "ano", "TP_ABASTECIMENTO": "tipo"}))
    dest_f = DIR_PROC / f"agua-formas-abastecimento_sisagua_{formas.ano.min()}-{formas.ano.max()}_anual.csv"
    formas.to_csv(dest_f, index=False)

    agora = hoje.isoformat(timespec="seconds")
    comum = {"fonte": "SISAGUA — Ministério da Saúde, dados abertos (dadosabertos.saude.gov.br)",
             "licenca": "Creative Commons Atribuição", "codigo_ibge": a.codigo_ibge,
             "data_processamento_utc": agora, "script": "scripts/processamento/agua_sisagua_completude.py",
             "manifesto_download": "data/raw/sisagua/_manifesto.json"}
    destino.with_suffix(".json").write_text(json.dumps({**comum,
        "conjunto": "sisagua-vigilancia-parametros-basicos",
        "transformacao": "amostras distintas (NU_AMOSTRA) por ano e grupo de parâmetro, sem Surto/Desastre, "
                         "contra 12 × mínimo mensal da Diretriz 2016 (ano corrente: meses fechados)",
        "referencia_minimo": "Diretriz Nacional do Plano de Amostragem da Vigilância da Qualidade da Água para "
                             "Consumo Humano, MS, 2016, Tabelas 3 e 4; "
                             "https://bvsms.saude.gov.br/bvs/publicacoes/diretriz_nacional_plano_amostragem_agua.pdf",
        "regra_arredondamento": "base + ceil(população/passo), conferida contra relatório oficial de Vitória-ES 2016",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    dest_f.with_suffix(".json").write_text(json.dumps({**comum,
        "conjunto": "sisagua-populacao-abastecida",
        "transformacao": "formas de abastecimento distintas e soma da população estimada declarada, por ano e "
                         "tipo (SAA = sistema, SAC = solução alternativa coletiva, SAI = individual); sem "
                         "nomes de pessoas, CNPJ ou endereços",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(tab.pivot(index="ano", columns="parametro", values="pct_cumprimento").to_string())
    print(formas.pivot(index="ano", columns="tipo", values="n_formas").to_string())


if __name__ == "__main__":
    main()
