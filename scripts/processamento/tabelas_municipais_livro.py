"""
Leva para data/processed, com .json irmão, as tabelas municipais que os
gráficos do livro usavam direto de data/raw (rodada A18). Cada produto é a
tabela da fonte já filtrada para o município, no formato que a figura usa;
a única transformação além de filtro e renomeação é somar por ano o que vem
por mês (SIH, SINAN) ou contar por ano (focos de queimada).

Produtos (data/processed/):
  economia-vab-por-atividade_ibge-sidra5938_2002-2023_anual.csv
  arroz-producao_ibge-pam5457_1974-2025_anual.csv   (com valor por tonelada
      nominal e deflacionado pelo IPCA; ver nota de moeda abaixo; e o rendimento
      médio publicado pelo IBGE, variável 112, desde a rodada A60)
  emprego-vinculos-por-secao_mte-rais_2025_municipal.csv
  cadunico-familias_mds-ri_2012-2026_anual.csv
  rendimento-domiciliar-per-capita_ibge-censo_2022_municipio-uf-brasil.csv
  obitos_sim-datasus_2010-2025_anual.csv
  internacoes_sih-datasus_2010-2025_anual.csv
  arboviroses_sinan-datasus_2010-2025_anual.csv
  cobertura-movel_anatel_{trimestre}_setor-2022.csv
  focos-queimada_inpe_2010-2025_anual.csv
  cotas-inundacao_sgb_atual_cota-tempo-retorno.csv

Moeda na PAM: o valor da produção vem na moeda corrente de cada ano
(cruzeiro, cruzado, cruzeiro real...). O valor por tonelada só é calculado de
1995 em diante (primeiro ano inteiro do real). O deflator é a média anual do
número-índice do IPCA (SIDRA 1737), com base no último ano completo da PAM.

Uso:
    python scripts/processamento/tabelas_municipais_livro.py [--codigo-ibge 4322400] [--so vab arroz]
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
R = RAIZ / "data" / "raw"
P = RAIZ / "data" / "processed"
ANO_REAL = 1995  # primeiro ano inteiro do real

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("tabelas_municipais_livro")

CNAE = {"A": "Agropecuária", "B": "Indústrias extrativas", "C": "Indústria de transformação", "D": "Eletricidade e gás",
        "E": "Água, esgoto e resíduos", "F": "Construção", "G": "Comércio", "H": "Transporte e armazenagem",
        "I": "Alojamento e alimentação", "J": "Informação e comunicação", "K": "Finanças e seguros",
        "L": "Atividades imobiliárias", "M": "Atividades profissionais e técnicas", "N": "Serviços administrativos",
        "O": "Administração pública", "P": "Educação", "Q": "Saúde e serviços sociais", "R": "Artes e recreação",
        "S": "Outros serviços", "T": "Serviços domésticos", "U": "Organismos internacionais"}


def gravar(df: pd.DataFrame, nome: str, entrada: list[Path], fonte: str, transformacao: str, **extra) -> Path:
    arq = P / nome
    df.to_csv(arq, index=False)
    meta = {"fonte": fonte, "entrada": [str(e.relative_to(RAIZ)) for e in entrada],
            "data_processamento_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "transformacao": transformacao, "n_linhas": int(len(df)),
            "script": "scripts/processamento/tabelas_municipais_livro.py", **extra}
    arq.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    logger.info("gravado %s (%d linhas)", arq.relative_to(RAIZ), len(df))
    return arq


# consultas à SIDRA 5938 sobre o VAB por atividade dos anos em que só o PIB total está publicado (rodada A60)
CONSULTAS_VAB = [{
    "data_consulta_utc": "2026-11-24T21:06:09Z",
    "consulta": "servicodados.ibge.gov.br/api/v3/agregados/5938, períodos 2020-2023, variáveis 37, 513, 516, 517, 6575, 525; "
                "conferido também para Brasil, RS e Porto Alegre (variável 513)",
    "resultado": "2022 e 2023 NÃO publicados: a fonte devolve '...' (não disponível) para o VAB por atividade e suas participações, "
                 "para o município e também para Brasil e RS; só o PIB total (variável 37) existe para 2022 e 2023. A tabela 5938 é a "
                 "única do PIB dos Municípios na API (períodos 2002-2023). Produto e figura 6.2 (PIB por setor; era a 6.1 até o lote 89) mantidos até 2021.",
}]


def vab():
    e = R / "pib-municipal_ibge-sidra-tabela5938_2002-2023_municipal.csv"
    p = pd.read_csv(e)
    nomes = {"PIB a preços correntes (mil R$)": "pib_mil_reais",
             "VAB agropecuária — % do VAB total do município": "vab_agropecuaria_pct",
             "VAB indústria — % do VAB total do município": "vab_industria_pct",
             "VAB administração pública — % do VAB total do município": "vab_administracao_publica_pct",
             "VAB serviços — % do VAB total do município": "vab_servicos_pct"}
    w = p[p.variavel.isin(nomes)].pivot_table(index="ano", columns="variavel", values="valor").rename(columns=nomes)
    w = w.reset_index()[["ano"] + list(nomes.values())]
    gravar(w, "economia-vab-por-atividade_ibge-sidra5938_2002-2023_anual.csv", [e],
           "IBGE — PIB dos Municípios, SIDRA tabela 5938", "pivô de variável para coluna; sem cálculo",
           nota="VAB por atividade publicado até o último ano da série por atividade (NaN depois)",
           consultas_vab_por_atividade=CONSULTAS_VAB)


def arroz():
    e = R / "producao-agricola_ibge-sidra-tabela5457_1974-2025_municipal.csv"
    ei = R / "ipca_ibge-sidra-tabela1737_mensal.csv"
    p = pd.read_csv(e)
    a = p[p.categoria == "Arroz (em casca)"].pivot_table(index="periodo", columns="variavel_nome", values="valor")
    out = pd.DataFrame({"ano": a.index.astype(int), "area_colhida_ha": a["Área colhida"].values,
                        "producao_t": a["Quantidade produzida"].values,
                        "valor_producao_moeda_corrente_mil": a["Valor da produção"].values})
    # rendimento médio PUBLICADO pelo IBGE (variável 112), não calculado aqui (rodada A60)
    er = R / f"rendimento-arroz_ibge-sidra-tabela5457-v112_{out.ano.min()}-{out.ano.max()}_municipal.csv"
    rend = pd.read_csv(er).set_index("ano")["rendimento_medio_kg_ha"]
    out["rendimento_medio_kg_ha_ibge"] = out["ano"].map(rend)
    ipca = pd.read_csv(ei)
    ipca["ano"] = ipca["mes"].str[:4].astype(int)
    meses = ipca.groupby("ano").size()
    media = ipca.groupby("ano")["ipca_indice"].mean()[meses == 12]
    base = int(min(out["ano"].max(), media.index.max()))
    real = out["ano"] >= ANO_REAL
    out["valor_por_t_reais_nominal"] = (1000 * out["valor_producao_moeda_corrente_mil"] / out["producao_t"]).where(real)
    out["ipca_media_anual"] = out["ano"].map(media)
    out[f"valor_por_t_reais_de_{base}"] = out["valor_por_t_reais_nominal"] * media[base] / out["ipca_media_anual"]
    gravar(out, "arroz-producao_ibge-pam5457_1974-2025_anual.csv", [e, ei, er],
           "IBGE — Produção Agrícola Municipal (SIDRA 5457), arroz em casca; IBGE — IPCA (SIDRA 1737)",
           f"valor por tonelada = valor da produção / quantidade, só de {ANO_REAL} em diante (moeda: real); "
           f"deflacionado pela média anual do número-índice do IPCA, base {base}",
           ano_base_deflator=base, aviso_moeda="antes de 1995 o valor da produção está em moedas extintas e não é comparável",
           rendimento=("rendimento_medio_kg_ha_ibge = variável 112 da SIDRA 5457 (kg/ha), valor publicado pelo IBGE, copiado sem cálculo "
                       "(rodada A60); não é produção / área colhida"))


def rais():
    e = R / "rais-vinculos_mte_2025_municipal.csv"
    r = pd.read_csv(e).sort_values("vinculos_ativos", ascending=False)
    r["secao_nome"] = r["secao_cnae"].map(CNAE)
    r["pct_do_total"] = (100 * r["vinculos_ativos"] / r["vinculos_ativos"].sum()).round(2)
    gravar(r[["secao_cnae", "secao_nome", "vinculos_ativos", "pct_do_total"]],
           "emprego-vinculos-por-secao_mte-rais_2025_municipal.csv", [e],
           "Ministério do Trabalho e Emprego — RAIS 2025 (estabelecimentos)",
           "nome da seção CNAE 2.0 e percentual do total", data_referencia="2025-12-31")


def cadunico():
    e = R / "cadunico_mds-ri_2012-2026_municipal.csv"
    c = pd.read_csv(e)[["ano", "mes", "familias_cadastradas", "taxa_atualizacao_pct"]]
    c["parcial"] = c["mes"] != 12
    gravar(c, "cadunico-familias_mds-ri_2012-2026_anual.csv", [e],
           "MDS — Relatório de Informações (RI v3), CadÚnico", "seleção de colunas; parcial = último mês não é dezembro")


def rendimento():
    e = R / "rendimento-domiciliar-per-capita_ibge-censo_2022_municipio-uf-brasil.csv"
    d = pd.read_csv(e, dtype={"codigo": str})
    gravar(d, "rendimento-domiciliar-per-capita_ibge-censo_2022_municipio-uf-brasil.csv", [e],
           "IBGE — Censo 2022, SIDRA tabela 10295, variável 13431 (rendimento nominal médio mensal domiciliar per capita)",
           "cópia da tabela baixada (Brasil, UF e município; classificações no total)")


def sim():
    e = R / "obitos_sim-datasus_2010-2025_municipal.csv"
    o = pd.read_csv(e)
    gravar(o[["ano", "obitos_total", "obitos_respiratorios", "preliminar"]], "obitos_sim-datasus_2010-2025_anual.csv", [e],
           "DATASUS — SIM, óbitos por município de residência", "seleção de colunas")


def sih():
    e = R / "internacoes-respiratorias_sih-datasus_2010-2026_municipal.csv"
    h = pd.read_csv(e)
    h = h[h["arquivo_disponivel"].astype(str).str.lower() == "true"]
    a = h.groupby("ano").agg(internacoes_total=("internacoes_total", "sum"),
                             internacoes_respiratorias=("internacoes_respiratorias", "sum"),
                             meses=("mes", "nunique")).reset_index()
    a = a[a["meses"] == 12]  # só anos completos (2026 fica fora)
    gravar(a, "internacoes_sih-datasus_2010-2025_anual.csv", [e], "DATASUS — SIH/SUS (AIH reduzida), residentes",
           "soma dos meses com arquivo; só anos com 12 meses")


def sinan():
    e = R / "arboviroses_sinan-datasus_2010-2025_municipal.csv"
    s = pd.read_csv(e)
    w = s.groupby(["ano", "agravo"])["notificacoes"].sum(min_count=1).unstack().reset_index()
    w.columns.name = None
    gravar(w, "arboviroses_sinan-datasus_2010-2025_anual.csv", [e],
           "DATASUS — SINAN, notificações (suspeitos, descartados e confirmados), residentes",
           "soma mensal por ano e agravo; vazio = antes do início do arquivo do agravo no SINAN (não é zero)")


def anatel():
    e = R / "cobertura-movel_anatel_2021-2026-06_setor-censitario.csv"
    a = pd.read_csv(e, dtype={"codigo_setor": str})
    a = a[(a.operadora == "Todas") & (a.ano_censo == 2022)]
    tri = a.loc[pd.to_datetime(a.periodo, format="%m-%Y").idxmax(), "periodo"]
    a = a[a.periodo == tri].drop(columns=["operadora"])
    mm, aa = tri.split("-")
    gravar(a, f"cobertura-movel_anatel_{aa}-{mm}_setor-2022.csv", [e],
           "ANATEL — cobertura móvel por setor censitário", "trimestre mais recente, operadora 'Todas', setores do Censo 2022",
           trimestre=tri)


def queimadas():
    e = R / "focos-queimada_inpe_2010-2025_pontual.csv"
    f = pd.read_csv(e, usecols=["ano"])
    y = f.groupby("ano").size().rename("focos").reset_index()
    gravar(y, "focos-queimada_inpe_2010-2025_anual.csv", [e],
           "INPE — BDQueimadas, focos de calor de todos os satélites no limite municipal",
           "contagem de focos por ano (nenhuma coordenada vai para o produto)")


def cotas_sgb():
    e = R / "vetor" / "cotas-inundacao_sgb_atual_vetorial.gpkg"
    g = gpd.read_file(e, ignore_geometry=True).drop_duplicates("cota_cm").sort_values("cota_cm")
    gravar(g[["cota_cm", "tr_anos", "bacia", "municipio", "estado"]], "cotas-inundacao_sgb_atual_cota-tempo-retorno.csv", [e],
           "SGB — manchas de inundação de Uruguaiana (2023), atributos de cota e tempo de retorno",
           "só a tabela de atributos (uma linha por cota), sem geometria")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--so", nargs="*", help="só estes produtos (nomes das funções, ex.: vab arroz)")
    a = ap.parse_args()
    for f in (vab, arroz, rais, cadunico, rendimento, sim, sih, sinan, anatel, queimadas, cotas_sgb):
        if a.so and f.__name__ not in a.so:
            continue
        f()


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
