"""
Série anual municipal de DEC e FEC (ANEEL), gerada por script a partir dos
dados brutos por conjunto de unidades consumidoras já baixados por
scripts/download (continuidade-energia_aneel_..._conjunto-consumidor.csv).

Método: em cada mês, DEC e FEC do município = média dos conjuntos cujo nome
contém o município, ponderada pelo número de unidades consumidoras (NumCon)
— a mesma agregação que a ANEEL usa para juntar conjuntos. DEC e FEC anuais =
soma dos 12 meses. Ano com menos de 12 meses é marcado como parcial.

Ressalvas: a distribuidora reorganizou os conjuntos (2000–2010, 2011–2018,
2019 em diante); em 2004–2005 um conjunto inclui Barra do Quaraí. A série é
a do conjunto de conjuntos com o nome do município em cada ano.

Saída: data/processed/energia-continuidade_aneel_2000-2026_anual.csv (+ .json)
(substitui, para o livro, o valor transcrito do painel anterior; o produto do
painel não é alterado).

Uso:
    python scripts/processamento/energia_continuidade_municipal.py
"""

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
ENTRADA = RAIZ / "data" / "raw" / "continuidade-energia_aneel_2000-2026_conjunto-consumidor.csv"
SAIDA = RAIZ / "data" / "processed" / "energia-continuidade_aneel_2000-2026_anual.csv"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("energia_continuidade_municipal")


def main() -> None:
    c = pd.read_csv(ENTRADA)
    c = c[c.indicador.isin(["DEC", "FEC", "NumCon"])]
    w = c.pivot_table(index=["ano", "mes", "conjunto"], columns="indicador", values="valor", aggfunc="first").reset_index()
    faltando = int(w[["DEC", "FEC", "NumCon"]].isna().any(axis=1).sum())
    w = w.dropna(subset=["DEC", "FEC", "NumCon"])
    w["dec_x_n"], w["fec_x_n"] = w["DEC"] * w["NumCon"], w["FEC"] * w["NumCon"]
    m = w.groupby(["ano", "mes"]).agg(dec_x_n=("dec_x_n", "sum"), fec_x_n=("fec_x_n", "sum"), n=("NumCon", "sum"),
                                      conjuntos=("conjunto", lambda s: "; ".join(sorted(s))))
    m["dec"], m["fec"] = m["dec_x_n"] / m["n"], m["fec_x_n"] / m["n"]
    a = m.groupby("ano").agg(dec_horas=("dec", "sum"), fec_interrupcoes=("fec", "sum"), meses=("dec", "size"),
                             unidades_consumidoras_media=("n", "mean"),
                             conjuntos=("conjuntos", lambda s: " | ".join(sorted(set(s))))).reset_index()
    a["parcial"] = a["meses"] < 12
    a[["dec_horas", "fec_interrupcoes"]] = a[["dec_horas", "fec_interrupcoes"]].round(2)
    a["unidades_consumidoras_media"] = a["unidades_consumidoras_media"].round(0)
    a.to_csv(SAIDA, index=False)

    # conferência contra o valor transcrito do painel (só leitura)
    painel = RAIZ / "data" / "paineis" / "energia_aneel_serie_anual.json"
    difs = None
    if painel.exists():
        ref = pd.DataFrame(json.loads(painel.read_text(encoding="utf-8"))["dados"]).set_index("ano")
        j = a.set_index("ano").join(ref[["dec_horas", "fec_interrupcoes"]], rsuffix="_painel")
        difs = {"dec_max_abs": float((j.dec_horas - j.dec_horas_painel).abs().max()),
                "fec_max_abs": float((j.fec_interrupcoes - j.fec_interrupcoes_painel).abs().max())}
    SAIDA.with_suffix(".json").write_text(json.dumps({
        "fonte": "ANEEL — Dados Abertos, Indicadores Coletivos de Continuidade (DEC e FEC), por conjunto",
        "entrada": str(ENTRADA.relative_to(RAIZ)),
        "data_processamento_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "metodo": "mensal: média dos conjuntos ponderada por NumCon; anual: soma dos meses",
        "linhas_descartadas_sem_DEC_FEC_ou_NumCon": faltando,
        "anos_parciais": [int(x) for x in a.loc[a.parcial, "ano"]],
        "diferenca_para_o_valor_transcrito_do_painel": difs,
        "ressalvas": ["conjuntos reorganizados pela distribuidora em 2011 e 2019",
                      "2004–2005: conjunto 'URUGUAIANA / BARRA QUARAI NURB' inclui parte de Barra do Quaraí"],
        "script": "scripts/processamento/energia_continuidade_municipal.py",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("gravado %s; diferença para o painel: %s", SAIDA.relative_to(RAIZ), difs)


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
