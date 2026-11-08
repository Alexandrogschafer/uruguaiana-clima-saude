"""
Internações (SIH/SUS, AIH reduzida — RD) de residentes do município por
doenças relacionadas ao saneamento ambiental inadequado (DRSAI), por ano,
2010 em diante: número absoluto e taxa por 100 mil habitantes.

Entrada: cache mensal do FTP do DATASUS já baixado por
scripts/download/saude_sih_internacoes.py
(data/raw/cache_datasus/sih/RDRS{aa}{mm}.parquet; lê só MUNIC_RES,
DIAG_PRINC, DT_INTER). Nada é baixado aqui.

Classificação: o painel de saúde não tem agrupamento DRSAI (só o capítulo J
para respiratórias). Usa-se a classificação DRSAI de Costa et al./FUNASA
(2010), na forma do indicador "Doenças relacionadas ao saneamento ambiental
inadequado" dos Indicadores de Desenvolvimento Sustentável do IBGE. A lista
foi transcrita de memória do método e NÃO foi conferida no documento
original nesta rodada: ver CATEGORIAS. Os agrupamentos de CID do projeto
ainda não foram validados.
Adaptação: A97 (dengue, CID-10 atualizado pela OMS em 2016) entra com
A90-A91.

Ano: o do arquivo (competência de processamento da AIH), como no produto de
respiratórias; a contagem pelo ano da data de internação (DT_INTER) vai em
coluna à parte. População: estimativas/censos do IBGE
(data/processed/populacao-serie-temporal_ibge-sidra_1970-2026_municipal.csv);
2023 não tem estimativa e é interpolado linearmente entre 2022 (censo) e
2024. Ano com mês sem arquivo no FTP fica marcado como parcial.

Uso:
    python scripts/processamento/saude_internacoes_drsai.py [--codigo-ibge 4322400]
"""

import argparse
import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
CACHE = RAIZ / "data" / "raw" / "cache_datasus" / "sih"
POP = RAIZ / "data" / "processed" / "populacao-serie-temporal_ibge-sidra_1970-2026_municipal.csv"
SAIDA = RAIZ / "data" / "processed" / "saude_internacoes-drsai_2010-2026_anual.csv"
ANO_INICIO = 2010

# categoria -> {doença: [códigos de 3 caracteres ou intervalos "X00-X09"]}
CATEGORIAS = {
    "1_feco_oral": {"diarreias": ["A00", "A02-A04", "A06-A09"], "febres_entericas": ["A01"], "hepatite_a": ["B15"]},
    "2_inseto_vetor": {"dengue": ["A90-A91", "A97"], "febre_amarela": ["A95"], "leishmanioses": ["B55"],
                       "filariose_linfatica": ["B74"], "malaria": ["B50-B54"], "doenca_de_chagas": ["B57"]},
    "3_contato_com_agua": {"esquistossomose": ["B65"], "leptospirose": ["A27"]},
    "4_higiene": {"tracoma": ["A71"], "conjuntivites": ["H10"], "micoses_superficiais": ["B35-B36"]},
    "5_geo_helmintos_tenias": {"helmintiases": ["B76-B83"], "tenias": ["B68-B69"]},
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("saude_internacoes_drsai")


def expandir(cods: list[str]) -> set[str]:
    out = set()
    for c in cods:
        if "-" in c:
            a, b = c.split("-")
            out |= {f"{a[0]}{i:02d}" for i in range(int(a[1:]), int(b[1:]) + 1)}
        else:
            out.add(c)
    return out


MAPA = {cid: (cat, doenca) for cat, ds in CATEGORIAS.items() for doenca, cods in ds.items() for cid in expandir(cods)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", default="4322400")
    a = ap.parse_args()
    mun6 = a.codigo_ibge[:6]
    uf_arqs = sorted(CACHE.glob("RD*.parquet"))
    if not uf_arqs:
        sys.exit("cache do SIH vazio — rodar scripts/download/saude_sih_internacoes.py")
    meses, partes, tot = {}, [], {}
    for arq in uf_arqs:
        m = re.match(r"RD([A-Z]{2})(\d{2})(\d{2})$", arq.stem)
        if not m:
            continue
        ano, mes = 2000 + int(m.group(2)), int(m.group(3))
        if ano < ANO_INICIO:
            continue
        d = pd.read_parquet(arq, columns=["MUNIC_RES", "DIAG_PRINC", "DT_INTER"])
        d = d[d["MUNIC_RES"].astype(str).str[:6] == mun6]
        meses.setdefault(ano, set()).add(mes)
        tot[ano] = tot.get(ano, 0) + len(d)  # todas as internações de residentes (denominador da proporção)
        cid3 = d["DIAG_PRINC"].astype(str).str.strip().str.upper().str[:3]
        sel = cid3.map(MAPA).notna()
        partes.append(pd.DataFrame({"ano": ano, "cid3": cid3[sel],
                                    "ano_internacao": d.loc[sel, "DT_INTER"].astype(str).str[:4]}))
    casos = pd.concat(partes, ignore_index=True)
    casos["categoria"] = casos["cid3"].map(lambda c: MAPA[c][0])
    casos["doenca"] = casos["cid3"].map(lambda c: MAPA[c][1])

    anos = sorted(meses)
    out = pd.DataFrame(index=pd.Index(anos, name="ano"))
    out["meses_com_arquivo"] = [len(meses[x]) for x in anos]
    out["ano_parcial"] = out["meses_com_arquivo"] < 12
    out["internacoes_total_residentes"] = pd.Series(tot)
    out["drsai_total"] = casos.groupby("ano").size().reindex(anos, fill_value=0)
    for cat in CATEGORIAS:
        out[f"drsai_{cat}"] = casos[casos["categoria"] == cat].groupby("ano").size().reindex(anos, fill_value=0)
    for doenca in ["diarreias", "dengue", "leptospirose", "hepatite_a"]:
        out[f"drsai_doenca_{doenca}"] = casos[casos["doenca"] == doenca].groupby("ano").size().reindex(anos, fill_value=0)
    pi = casos[casos["ano_internacao"].str.fullmatch(r"\d{4}")].copy()
    pi["ano_internacao"] = pi["ano_internacao"].astype(int)
    out["drsai_total_por_ano_de_internacao"] = pi.groupby("ano_internacao").size().reindex(anos, fill_value=0)
    out["drsai_pct_das_internacoes"] = (100 * out["drsai_total"] / out["internacoes_total_residentes"]).round(2)

    pop = pd.read_csv(POP).set_index("ano")["populacao_total"]
    pop = pop.reindex(range(pop.index.min(), pop.index.max() + 1))
    interpolados = [int(x) for x in pop.index[pop.isna()] if x >= ANO_INICIO]
    pop = pop.interpolate()
    out["populacao"] = pop.reindex(anos).round(0)
    out["populacao_interpolada"] = out.index.isin(interpolados)
    out["drsai_por_100mil"] = (1e5 * out["drsai_total"] / out["populacao"]).round(1)
    out.to_csv(SAIDA)

    SAIDA.with_suffix(".json").write_text(json.dumps({
        "fonte": "DATASUS — SIH/SUS, AIH reduzida (RD), FTP público /dissemin/publicos/SIHSUS/200801_/Dados/",
        "entrada": "data/raw/cache_datasus/sih/RDRS{aa}{mm}.parquet (cache de scripts/download/saude_sih_internacoes.py)",
        "populacao": "IBGE — censos e estimativas (SIDRA 6579), data/processed/populacao-serie-temporal_ibge-sidra_1970-2026_municipal.csv",
        "populacao_interpolada_anos": interpolados,
        "codigo_ibge": a.codigo_ibge, "filtro": f"MUNIC_RES (residência) = {mun6}",
        "data_processamento_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ano": "ano do arquivo (competência de processamento da AIH); coluna à parte pelo ano de DT_INTER",
        "classificacao": {
            "nome": "Doenças Relacionadas ao Saneamento Ambiental Inadequado (DRSAI)",
            "referencia": "Costa, A. M. et al. / FUNASA (2010). Impactos na saúde e no Sistema Único de Saúde "
                          "decorrentes de agravos relacionados a um saneamento ambiental inadequado. Brasília: "
                          "Fundação Nacional de Saúde; indicador DRSAI dos Indicadores de Desenvolvimento "
                          "Sustentável (IBGE)",
            "categorias_cid10": CATEGORIAS,
            "criterio": "três primeiros caracteres do diagnóstico principal (DIAG_PRINC)",
            "adaptacao": "A97 (dengue, revisão da CID-10 de 2016) acrescentado à dengue",
            "conferencia": "lista NÃO conferida no documento original nesta rodada",
        },
        "aviso_validacao": "os agrupamentos de CID do projeto ainda não foram validados",
        "aviso_sigilo": "microdado sem supressão na fonte; contagens pequenas por categoria pedem a regra de "
                        "supressão dos painéis antes de qualquer publicação",
        "anos_parciais": [int(x) for x in out.index[out["ano_parcial"]]],
        "script": "scripts/processamento/saude_internacoes_drsai.py",
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    logger.info("Gravado %s", SAIDA.relative_to(RAIZ))
    print(out.to_string())
    print(casos.groupby("doenca").size().sort_values(ascending=False).to_string())


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
