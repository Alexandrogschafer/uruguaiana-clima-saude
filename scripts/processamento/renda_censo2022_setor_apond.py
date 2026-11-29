"""Renda do Censo 2022 por setor censitário e por área de ponderação (APOND) — rodada A63.

Entradas (data/raw/cache_renda_censo2022/, de scripts/download/renda_censo2022_setor_apond.py):
  - Agregados_por_setores_renda_responsavel_BR_20260508_csv.zip  (universo, V06001–V06006)
  - tabelas_apond_20261123/Tab8_1.xlsx, Tab8_2.xlsx, Tab8_3.xlsx (amostra, por APOND)
  - APONDs2022_{UF}_{SIGLA}.gpkg  e  DePara_SetorCensit22xAPOND22_{UF}_{SIGLA}.csv
  - malha de setores 2022 (data/raw/vetor/setores-censitarios_ibge_2022_vetorial.gpkg), só
    para a situação urbana/rural e para conferir a cobertura.

Saídas (data/processed/, cada uma com .json irmão):
  1. renda-responsavel_ibge-censo2022-universo_2022_setor.csv
  2. renda-amostra_ibge-censo2022-apond_2022_apond.gpkg (+ .csv sem geometria)
  3. setor-apond_ibge-depara_2022_setor.csv

Nada é calculado sobre a renda: os valores são os publicados. O sigilo ("X") vira ausente
(vazio) com a marca `sigilo_ibge`. A malha das APONDs vem em SIRGAS 2000 geográfico
(EPSG:4674) e é reprojetada para o CRS de trabalho do projeto (EPSG:31981).

Uso:
    python scripts/processamento/renda_censo2022_setor_apond.py [--codigo-ibge 4322400]
"""

import argparse
import io
import json
import logging
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pyogrio

RAIZ = Path(__file__).resolve().parents[2]
CACHE = RAIZ / "data" / "raw" / "cache_renda_censo2022"
PROC = RAIZ / "data" / "processed"
MALHA_SETORES = RAIZ / "data" / "raw" / "vetor" / "setores-censitarios_ibge_2022_vetorial.gpkg"
CRS_TRABALHO = "EPSG:31981"
SIGLAS_UF = {"43": "RS"}
SCRIPT = "scripts/processamento/renda_censo2022_setor_apond.py"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("renda_censo2022_setor_apond")

VARIAVEIS_SETOR = {  # dicionario_de_dados_renda_responsavel_20260508.xlsx
    "V06001": "Pessoas responsáveis em domicílios particulares permanentes ocupados",
    "V06002": "Moradores em domicílios particulares permanentes ocupados",
    "V06003": "Variância do número de moradores em domicílios particulares permanentes ocupados",
    "V06004": "Valor do rendimento nominal médio mensal das pessoas responsáveis com rendimentos por domicílios particulares permanentes ocupados",
    "V06005": "Variância do rendimento nominal mensal das pessoas responsáveis com rendimentos por domicílios particulares permanentes ocupados",
    "V06006": "Valor do rendimento nominal mediano mensal das pessoas responsáveis com rendimentos por domicílios particulares permanentes ocupados",
}

# Documentos de referência (docs/documentos/lista_de_fontes.csv; cópias em data/raw/documentos/)
NOTA_0225 = "IBGE, Censo Demográfico 2022, Notas metodológicas 02/2025 — Rendimento do responsável pelo domicílio: resultados do universo (D063)"
NOTA_0126 = "IBGE, Censo Demográfico 2022, Notas metodológicas 01/2026 — Mediana do rendimento do responsável pelo domicílio: resultados do universo (D064)"
NOTA_0325 = ("IBGE, Censo Demográfico 2022, Notas metodológicas n. 03/2025 — Sobre as limitações na comparação dos resultados "
             "do Censo Demográfico 2022 e da PNAD Contínua. Trabalho e Rendimentos: resultados da amostra (D065)")
NOTA_0226 = "IBGE, Censo Demográfico 2022, Notas metodológicas 02/2026 — Metodologia de construção das Áreas de Ponderação (FTP, Documentacao/Notas metodológicas)"

# Citações literais das notas (texto extraído dos PDFs, conferido; pagina_pdf = página do arquivo PDF, contando a capa)
CITACOES = {
    "conceito_setor": [
        {"nota": NOTA_0225, "pagina_pdf": 7, "texto": "No caso da temática de rendimento, o questionário básico contava com um quesito e investigava apenas o rendimento da pessoa responsável pelo domicílio."},
        {"nota": NOTA_0225, "pagina_pdf": 7, "texto": "Não há, portanto, nenhuma relação necessária entre responsabilidade pelo domicílio e rendimento. Ou seja, o morador responsável pelo domicílio não necessariamente é o morador que detém o maior rendimento, sendo plenamente possível, inclusive, que a pessoa responsável não disponha de qualquer rendimento, enquanto outros moradores do domicílio disponham."},
        {"nota": NOTA_0225, "pagina_pdf": 9, "texto": "Dessa forma, a divulgação das informações de rendimento no universo do Censo Demográfico 2022 está restrita ao rendimento da pessoa responsável pelo domicílio, não sendo possível informar o rendimento dos demais moradores dos domicílios e tampouco o rendimento domiciliar total."},
        {"nota": NOTA_0225, "pagina_pdf": 10, "texto": "No questionário básico, o valor do rendimento recebido pelo responsável pelo domicílio era preenchido de forma totalizada, enquanto, no questionário da amostra, o rendimento era captado em duas parcelas, compreendendo o rendimento do trabalho e de outras fontes."},
        {"nota": NOTA_0126, "pagina_pdf": 7, "texto": "No dia 30 de abril de 2025, o IBGE divulgou, para cada setor censitário, o Valor do rendimento nominal médio mensal das pessoas responsáveis com rendimentos por domicílios particulares permanentes ocupados e a Variância do rendimento nominal mensal das pessoas responsáveis com rendimentos por domicílios particulares permanentes ocupados."},
    ],
    "media_e_mediana": [
        {"nota": NOTA_0126, "pagina_pdf": 7, "texto": "Entre as medidas de tendência central, a média aritmética é frequentemente utilizada por sua simplicidade e capacidade de sintetizar conjuntos de dados. No entanto, essa medida é altamente sensível à presença de outliers."},
        {"nota": NOTA_0126, "pagina_pdf": 7, "texto": "Relativamente a outras temáticas investigadas no Censo Demográfico, o rendimento é uma informação especialmente propensa a ocorrência de outliers, tanto pela ocorrência real de alguns casos de rendimento extremamente elevado, como pela ocorrência de erros de digitação e outros erros de captação."},
        {"nota": NOTA_0126, "pagina_pdf": 8, "texto": "A mediana é definida como o valor central de um conjunto de dados ordenados. Ao contrário da média, a mediana não é afetada por casos pontuais de valores extremos."},
        {"nota": NOTA_0126, "pagina_pdf": 8, "texto": "Essa resistência a influência de valores extremos torna a mediana uma medida particularmente útil em distribuições assimétricas ou contaminadas por outliers."},
        {"nota": NOTA_0126, "pagina_pdf": 9, "texto": "Dessa forma, a Mediana do valor do rendimento nominal mensal das pessoas responsáveis com rendimentos por domicílios particulares permanentes ocupados, incorporada neste momento às tabelas do produto “Censo Demográfico 2022: Agregados por Setores Censitários: Resultados do universo”, constitui um importante indicador para a caracterização dos setores censitários e demais recortes territoriais, em complemento às informações já divulgadas"},
        {"nota": NOTA_0225, "pagina_pdf": 13, "texto": "No entanto, quando a variável de rendimento é utilizada de forma agregada, comumente no nível de Setor Censitário no planejamento de amostras, especialmente no processo de estratificação e no dimensionamento de amostras, é possível utilizar a informação dos rendimentos de responsáveis pelos domicílios para agrupar Setores com características similares."},
    ],
    "sigilo_setor": [
        {"nota": NOTA_0225, "pagina_pdf": 12, "texto": "Assim, para os Setores com menos de cinco domicílios particulares permanentes, omitiram-se os valores da maioria das variáveis de dados. Foram mantidas apenas as variáveis estruturais tais como: a identificação das subdivisões geográficas, o número de domicílios e a população. Para indicar a omissão dos dados, os valores das variáveis foram preenchidos com “x”."},
        {"nota": NOTA_0225, "pagina_pdf": 12, "texto": "Para o bloco de rendimento do responsável pelo domicílio, também foram omitidas as informações dos Setores em que a variância do valor do rendimento do responsável era igual a zero, já que esse fato revelaria que todos os responsáveis pelo domicílio dentro do Setor possuíam o mesmo valor de rendimento."},
    ],
    "universo_contra_amostra": [
        {"nota": NOTA_0225, "pagina_pdf": 14, "texto": "O uso da informação obtida apenas do rendimento do responsável pelo domicílio apresenta restrições do ponto de vista da produção e da análise de indicadores sociais. Um exemplo dessa limitação é a impossibilidade de se calcular o rendimento domiciliar per capita (RDPC), indicador que necessitaria do rendimento dos demais integrantes do domicílio, o que não foi objetivo da investigação no questionário básico do Censo Demográfico 2022."},
        {"nota": NOTA_0225, "pagina_pdf": 14, "texto": "Da mesma forma, não é possível elaborar o ranqueamento das divisões territoriais com maiores ou menores rendimentos, como Unidades da Federação ou Municípios, apenas baseando-se nos rendimentos do responsável pelo domicílio."},
        {"nota": NOTA_0225, "pagina_pdf": 14, "texto": "Para a produção desse conteúdo relacionado aos indicadores sociais a recomendação é utilizar a informação coletada a partir do questionário da amostra, instrumento que investigou o rendimento de todas as fontes de todos os moradores de 10 anos ou mais de idade do domicílio."},
    ],
    "amostra_conceito": [
        {"nota": NOTA_0225, "pagina_pdf": 8, "texto": "Cumpre informar que, no questionário da amostra, aplicado a cerca de 10% dos domicílios, a temática de rendimentos foi investigada de forma mais detalhada, com quesitos específicos para rendimento do trabalho (aplicado a todos os moradores com 10 anos ou mais de idade com trabalho remunerado) e rendimentos de outras fontes (aplicado a todos os moradores com 10 anos ou mais de idade)."},
        {"nota": NOTA_0325, "pagina_pdf": 7, "texto": "O mês de julho de 2022 foi usado para a investigação da procura de trabalho e dos rendimentos habitualmente recebidos."},
        {"nota": NOTA_0325, "pagina_pdf": 12, "texto": "Enquanto no Censo ela é composta pela soma dos rendimentos habitualmente recebidos do trabalho com o de outras fontes, na PNAD Contínua, é composta pelo rendimento habitualmente recebido do trabalho somado com o rendimento efetivo de outras fontes."},
        {"nota": NOTA_0325, "pagina_pdf": 12, "texto": "O Censo 2022 investigou, em apenas uma pergunta, os rendimentos habitualmente recebidos de aposentadoria, pensão, programas sociais, aluguéis ou qualquer outra origem"},
        {"nota": NOTA_0325, "pagina_pdf": 15, "texto": "Por fim, cabe destacar que o aspecto mais vantajoso da investigação de informações sobre trabalho e rendimento no Censo Demográfico é sua capacidade de produzir resultados nos recortes municipais e intramunicipais"},
        {"nota": NOTA_0226, "pagina_pdf": None, "texto": "Um segundo conjunto de APONDs, denominada de Áreas de Ponderação definitivas – APONDs definitivas –, foi criado para a divulgação dos dados do Questionário da Amostra"},
    ],
}

NAO_COMPARAVEIS = (
    "Setor, APOND e município NÃO são comparáveis entre si. (1) Instrumento: o setor vem do universo "
    "(questionário básico + amostra, só o quesito comum), a APOND e o município (SIDRA 10295) vêm da amostra "
    "(cerca de 10% dos domicílios), com erro amostral. (2) Conceito: no setor, média/mediana do rendimento "
    "total de cada RESPONSÁVEL COM rendimento (responsáveis sem rendimento ficam fora do denominador; os "
    "demais moradores não entram); a tabela 8.3 da APOND e a SIDRA 10295 são rendimento DOMICILIAR PER "
    "CAPITA (todas as fontes de todos os moradores, dividido pelos moradores, exclusive pensionista e "
    "empregado doméstico e parentes); as tabelas 8.1 e 8.2 são rendimento POR PESSOA de 14 anos ou mais "
    "(do trabalho, ou de todas as fontes). A nota 02/2025 (p. 14 do PDF) diz que do rendimento do responsável não "
    "se calcula o RDPC nem se ordena divisões territoriais. (3) Unidade: média de responsáveis, de pessoas "
    "e de moradores são médias sobre populações diferentes; o valor municipal não é a média simples das "
    "APONDs nem dos setores. (4) Escala: 179 setores contra 9 APONDs contra 1 município; duas APONDs "
    "(004 e 008) juntam setores urbanos e rurais. Mesmo a 8.3 e a SIDRA 10295, de mesmo conceito, diferem "
    "em escala e erro amostral; não se verificou se a SIDRA 10295 foi atualizada com a expansão "
    "definitiva da amostra (nota 04/2026) usada nas tabelas por APOND."
)


def agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def gravar_json(destino: Path, meta: dict) -> None:
    destino.with_suffix(".json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")


def ler_tabela_apond(nome: str, cod_mun: str) -> pd.DataFrame:
    """Lê uma tabela 8.x (cabeçalho em várias linhas) e devolve só as APONDs do município."""
    bruto = pd.read_excel(CACHE / "tabelas_apond_20261123" / f"{nome}.xlsx", header=None, dtype=str)
    linhas = bruto[bruto[0].astype(str).str.strip() == cod_mun].copy()
    if linhas.empty:
        raise ValueError(f"{nome}: município {cod_mun} ausente")
    return linhas


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    a = ap.parse_args()
    cod = a.codigo_ibge
    uf = cod[:2]
    sigla = SIGLAS_UF.get(uf) or sys.exit(f"UF {uf} sem sigla em SIGLAS_UF")
    PROC.mkdir(parents=True, exist_ok=True)

    # --- malha de setores (situação) e de-para ----------------------------------------------
    setores = pyogrio.read_dataframe(MALHA_SETORES, read_geometry=False, columns=["CD_SETOR", "SITUACAO", "CD_MUN"])
    setores = setores[setores.CD_MUN.astype(str) == cod][["CD_SETOR", "SITUACAO"]].astype(str)
    dp = pd.read_csv(CACHE / f"DePara_SetorCensit22xAPOND22_{uf}_{sigla}.csv", sep=";", dtype=str, encoding="utf-8-sig")
    dp = dp[dp.CD_SETOR.str.startswith(cod)].rename(columns={"CD_SETOR": "cd_setor"})
    faltam = set(setores.CD_SETOR) - set(dp.cd_setor)
    if faltam:
        raise ValueError(f"setores da malha sem APOND no de-para: {sorted(faltam)}")

    # --- 1. renda por setor (universo) ------------------------------------------------------
    z = zipfile.ZipFile(CACHE / "Agregados_por_setores_renda_responsavel_BR_20260508_csv.zip")
    nac = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), sep=";", dtype=str)
    s = nac[nac.CD_SETOR.str.startswith(cod)].copy()
    del nac  # o nacional não sai do cache
    sig = s[list(VARIAVEIS_SETOR)].apply(lambda c: c.str.upper().eq("X")).any(axis=1)
    for v in VARIAVEIS_SETOR:
        s[v] = pd.to_numeric(s[v].where(~s[v].str.upper().eq("X")), errors="raise")
    s["sigilo_ibge"] = sig
    s = s.rename(columns={"CD_SETOR": "cd_setor"}).merge(
        setores.rename(columns={"CD_SETOR": "cd_setor", "SITUACAO": "situacao"}), on="cd_setor", how="left"
    ).merge(dp, on="cd_setor", how="left")
    s = s[["cd_setor", "situacao", "cd_apond", *VARIAVEIS_SETOR, "sigilo_ibge"]].sort_values("cd_setor")
    if len(s) != len(setores):
        raise ValueError(f"renda por setor: {len(s)} linhas, malha: {len(setores)} setores")
    saida1 = PROC / "renda-responsavel_ibge-censo2022-universo_2022_setor.csv"
    s.to_csv(saida1, index=False, encoding="utf-8")
    em_sigilo = s.loc[s.sigilo_ibge, "cd_setor"].tolist()
    gravar_json(saida1, {
        "produto": saida1.name,
        "fonte": "IBGE — Censo Demográfico 2022, Agregados por Setores Censitários: Rendimento do Responsável (resultados do universo), arquivo Agregados_por_setores_renda_responsavel_BR_20260508_csv.zip",
        "url": "https://ftp.ibge.gov.br/Censos/Censo_Demografico_2022/Agregados_por_Setores_Censitarios_Rendimento_do_Responsavel/Agregados_por_setores_renda_responsavel_BR_20260508_csv.zip",
        "entrada": [str((CACHE / "Agregados_por_setores_renda_responsavel_BR_20260508_csv.zip").relative_to(RAIZ)),
                    str((CACHE / f"DePara_SetorCensit22xAPOND22_{uf}_{sigla}.csv").relative_to(RAIZ)),
                    str(MALHA_SETORES.relative_to(RAIZ))],
        "codigo_ibge": cod, "data_processamento_utc": agora(), "script": SCRIPT,
        "transformacao": "recorte do arquivo nacional pelo prefixo do código do setor; 'X' (sigilo) vira ausente com sigilo_ibge = true; acrescidas a situação (malha de setores 2022) e a APOND (de-para do IBGE); valores como publicados, sem cálculo",
        "variaveis": VARIAVEIS_SETOR,
        "unidade_monetaria": "R$ nominais, mês de referência julho de 2022",
        "n_setores": int(len(s)), "n_setores_com_valor": int((~s.sigilo_ibge).sum()), "n_setores_sigilo": int(s.sigilo_ibge.sum()),
        "setores_sigilo": em_sigilo,
        "motivo_sigilo_observado": "os 3 setores em sigilo não têm domicílio particular (V0003 = 0 no tema básico) e têm 1 domicílio coletivo (V0004 = 1): caem na regra de menos de cinco domicílios particulares permanentes; nenhum setor do município ficou em sigilo pela regra da variância zero",
        "ressalvas": {
            "conceito": "rendimento nominal mensal total (preenchido de forma totalizada) só da PESSOA RESPONSÁVEL pelo domicílio; média, mediana e variância calculadas pelo IBGE sobre os responsáveis COM rendimento em domicílios particulares permanentes ocupados. Exclui os demais moradores, os responsáveis sem rendimento (fora do denominador), domicílios improvisados e coletivos. Não é rendimento domiciliar nem per capita, e não é valor totalizado do setor.",
            "media_e_mediana": "a média é sensível a outliers, frequentes em rendimento (valores reais extremos e erros de captação); a mediana não é afetada por valores extremos. A nota 01/2026 apresenta a mediana como 'importante indicador para a caracterização dos setores censitários e demais recortes territoriais, em complemento' à média; a nota 02/2025 indica o uso agregado por setor para agrupar setores com características similares. Nenhuma das notas manda usar uma em lugar da outra.",
            "sigilo": "setores com menos de cinco domicílios particulares permanentes têm a maioria das variáveis omitida ('x'); no bloco de rendimento, também os setores com variância do rendimento do responsável igual a zero (nota 02/2025, p. 12 do PDF)",
            "uso_recomendado": "a nota 02/2025 (p. 14 do PDF) recomenda a amostra para indicadores sociais; do rendimento do responsável não se calcula RDPC, Gini, linhas de pobreza nem ranqueamento de divisões territoriais",
            "nao_comparavel": NAO_COMPARAVEIS,
        },
        "citacoes": {k: CITACOES[k] for k in ("conceito_setor", "media_e_mediana", "sigilo_setor", "universo_contra_amostra")},
        "licenca": "dados públicos do IBGE (uso livre com citação da fonte)", "data_acesso": "2026-11-24",
    })
    log.info("setor: %d setores, %d com valor, %d em sigilo", len(s), (~s.sigilo_ibge).sum(), s.sigilo_ibge.sum())

    # --- 3. de-para setor → APOND -----------------------------------------------------------
    d3 = dp.merge(setores.rename(columns={"CD_SETOR": "cd_setor", "SITUACAO": "situacao"}), on="cd_setor", how="left").sort_values("cd_setor")
    saida3 = PROC / "setor-apond_ibge-depara_2022_setor.csv"
    d3.to_csv(saida3, index=False, encoding="utf-8")
    por_apond = d3.groupby("cd_apond").situacao.value_counts().unstack(fill_value=0)
    gravar_json(saida3, {
        "produto": saida3.name,
        "fonte": "IBGE — De-para Setor Censitário 2022 × Área de Ponderação 2022 (DePara_SetorCensit22xAPOND22)",
        "url": f"https://geoftp.ibge.gov.br/recortes_para_fins_estatisticos/malha_de_areas_de_ponderacao/censo_demografico_2022/DePara_SetorCensit22xAPOND22/CSV/DePara_SetorCensit22xAPOND22_{uf}_{sigla}.csv",
        "entrada": [str((CACHE / f"DePara_SetorCensit22xAPOND22_{uf}_{sigla}.csv").relative_to(RAIZ)), str(MALHA_SETORES.relative_to(RAIZ))],
        "codigo_ibge": cod, "data_processamento_utc": agora(), "script": SCRIPT,
        "transformacao": "recorte da UF pelo prefixo do código do setor; acrescida a situação urbana/rural da malha de setores 2022",
        "n_setores": int(len(d3)), "n_apond": int(d3.cd_apond.nunique()),
        "setores_por_apond_e_situacao": {k: {c: int(v) for c, v in r.items()} for k, r in por_apond.iterrows()},
        "uso": "chave para levar dados por setor (manchas, endereços do CNEFE, distâncias) à APOND; cada setor pertence a uma única APOND",
        "licenca": "dados públicos do IBGE (uso livre com citação da fonte)", "data_acesso": "2026-11-24",
    })

    # --- 2. renda por APOND (amostra) + malha -----------------------------------------------
    t1 = ler_tabela_apond("Tab8_1", cod)[[2, 4, 5, 6]]
    t1.columns = ["cd_apond", "t81_pessoas_ocupadas_14mais", "t81_rend_trabalho_medio", "t81_rend_trabalho_mediano"]
    t2 = ler_tabela_apond("Tab8_2", cod)[[2, 4, 5, 6]]
    t2.columns = ["cd_apond", "t82_pessoas_14mais", "t82_rend_todas_fontes_medio", "t82_rend_todas_fontes_mediano"]
    t3 = ler_tabela_apond("Tab8_3", cod)[[2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]]
    t3.columns = ["cd_apond", "nome_tabela", "t83_moradores_total", "t83_moradores_homens", "t83_moradores_mulheres",
                  "t83_rdpc_medio_total", "t83_rdpc_medio_homens", "t83_rdpc_medio_mulheres",
                  "t83_rdpc_mediano_total", "t83_rdpc_mediano_homens", "t83_rdpc_mediano_mulheres"]
    tab = t3.merge(t1, on="cd_apond").merge(t2, on="cd_apond")
    for c in tab.columns:
        if c not in ("cd_apond", "nome_tabela"):
            tab[c] = pd.to_numeric(tab[c], errors="raise")
    malha = pyogrio.read_dataframe(CACHE / f"APONDs2022_{uf}_{sigla}.gpkg", where=f"CD_MUN='{cod}'")
    malha = malha[["cd_apond", "TipoAPOND", "AREA_KM2", "Qt_SetCensit", "geometry"]].rename(
        columns={"TipoAPOND": "tipo_apond", "AREA_KM2": "area_km2_ibge", "Qt_SetCensit": "qt_setores_ibge"})
    if set(malha.cd_apond) != set(tab.cd_apond) or set(malha.cd_apond) != set(dp.cd_apond):
        raise ValueError("APONDs da malha, das tabelas e do de-para não batem")
    g = malha.merge(tab, on="cd_apond").sort_values("cd_apond").to_crs(CRS_TRABALHO)  # CRS de trabalho do projeto
    g = g.merge(por_apond.rename(columns=lambda c: f"setores_{c.lower()}").reset_index(), on="cd_apond", how="left")
    saida2 = PROC / "renda-amostra_ibge-censo2022-apond_2022_apond.gpkg"
    saida2.unlink(missing_ok=True)
    pyogrio.write_dataframe(g, saida2, layer="renda_apond")
    g.drop(columns="geometry").to_csv(saida2.with_suffix(".csv"), index=False, encoding="utf-8")
    area_total = float(g.area_km2_ibge.sum())
    gravar_json(saida2, {
        "produto": [saida2.name, saida2.with_suffix(".csv").name],
        "fonte": "IBGE — Censo Demográfico 2022, Resultados Gerais da Amostra por Áreas de Ponderação, tabelas 8.1, 8.2 e 8.3 (zip tabelas_xlsx_20261123.zip); malha APONDs2022_Geometrias",
        "urls": ["https://ftp.ibge.gov.br/Censos/Censo_Demografico_2022/Microdados_e_Areas_de_Ponderacao/Areas_de_Ponderacao/tabelas_xlsx_20261123.zip",
                 f"https://geoftp.ibge.gov.br/recortes_para_fins_estatisticos/malha_de_areas_de_ponderacao/censo_demografico_2022/APONDs2022_Geometrias/APONDs2022_{uf}_{sigla}.gpkg"],
        "versao_tabelas": "zip de 23/11/2026, posterior à errata de 06/11/2026 (tabelas 11.1 e 12.1, segundo o resumo de busca; o portal do IBGE recusou o cliente automatizado com 403 e a errata não foi lida na página); o arquivo baixado já incorpora a correção. Só a tabela 2.1 tem data no nome dentro do zip.",
        "entrada": [str((CACHE / "tabelas_apond_20261123").relative_to(RAIZ)), str((CACHE / f"APONDs2022_{uf}_{sigla}.gpkg").relative_to(RAIZ)),
                    str((CACHE / f"DePara_SetorCensit22xAPOND22_{uf}_{sigla}.csv").relative_to(RAIZ))],
        "codigo_ibge": cod, "data_processamento_utc": agora(), "script": SCRIPT,
        "crs": f"{CRS_TRABALHO} (reprojetado de EPSG:4674, SIRGAS 2000 geográfico, da malha do IBGE)",
        "transformacao": "linhas do município das três tabelas, juntadas pelo código da APOND; malha recortada por CD_MUN e reprojetada; contagem de setores urbanos e rurais por APOND pelo de-para; valores como publicados, sem cálculo",
        "colunas": {
            "t81_*": "Tabela 8.1 — rendimento nominal mensal médio e mediano de TODOS OS TRABALHOS das pessoas de 14 anos ou mais ocupadas na semana de referência, com rendimento de trabalho",
            "t82_*": "Tabela 8.2 — rendimento nominal mensal médio e mediano de TODAS AS FONTES das pessoas de 14 anos ou mais",
            "t83_*": "Tabela 8.3 — rendimento DOMICILIAR MENSAL PER CAPITA, médio e mediano, dos moradores em domicílios particulares permanentes ocupados, exclusive pensionista, empregado(a) doméstico(a) ou parente do(a) empregado(a) doméstico(a); por sexo",
            "area_km2_ibge, qt_setores_ibge, tipo_apond": "atributos da malha do IBGE",
        },
        "unidade_monetaria": "R$ nominais, mês de referência julho de 2022",
        "n_apond": int(len(g)), "area_total_km2_ibge": round(area_total, 3),
        "cobertura": "as 9 APONDs cobrem todo o território municipal (soma das áreas da malha = área oficial de 5.702,098 km²) e todos os 179 setores; sete são só urbanas (1,9 a 9,2 km²); 004 e 008 (2.856 e 2.812 km²) juntam setores urbanos e todo o rural",
        "ressalvas": {
            "conceito": "amostra (cerca de 10% dos domicílios), com rendimento de trabalho e de outras fontes de todos os moradores de 10 anos ou mais; mais completo conceitualmente que o do setor, mais grosso espacialmente (9 áreas contra 179 setores) e com erro amostral; o IBGE não publica coeficiente de variação para os valores de rendimento por APOND (ver erro_amostral)",
            "apond_definitiva": "APONDs definitivas, criadas para a divulgação do questionário da amostra (nota 02/2026)",
            "nao_comparavel": NAO_COMPARAVEIS,
            "rural_misturado": "as APONDs 004 e 008 somam bairros urbanos e a zona rural; o valor delas não descreve nem um nem outro em separado",
            "municipal_preliminar": ("o rendimento domiciliar per capita municipal usado no livro (SIDRA 10295, R$ 1.566,17) tem período 2022 "
                                     "modificado pela última vez em 09/10/2025 (API de agregados, consulta de 2026-11-24), antes da divulgação "
                                     "por APOND (31/08/2026) e da nota 04/2026 sobre a expansão dos resultados definitivos; o municipal é da "
                                     "divulgação preliminar da amostra, as APONDs são da definitiva: não pôr os dois na mesma frase sem ressalva"),
        },
        "erro_amostral": {  # A64
            "cv_dos_valores_de_rendimento": "NÃO PUBLICADO. O IBGE não divulga coeficiente de variação nem erro-padrão para as médias e medianas de rendimento das tabelas 8.1, 8.2 e 8.3, nem por APOND.",
            "o_que_o_ibge_publica": ("arquivo 'Coeficientes de variação e de regressão' (documentação das APONDs): modelo de Função Generalizada "
                                     "de Variância, cv = A × total^B, por UF, só para TOTAIS de pessoas e de domicílios, com tabela de CV por "
                                     "tamanho do total; para o RS, A = 3,390122 e B = -0,491367 (pessoas)"),
            "transcricao_rs_pessoas": {"10000": "3,670697 %", "20000": "2,611154 %"},
            "leitura": ("os totais de moradores da tabela 8.3 nas 9 APONDs (10.842 a 14.241) ficam entre as linhas de 10.000 e 20.000 "
                        "pessoas da tabela do RS: o CV do TOTAL de moradores de cada APOND está entre 2,6 % e 3,7 %. Isso não informa o "
                        "erro das médias e medianas de rendimento, que dependem da dispersão da renda e não só do tamanho da amostra."),
            "arquivo": "data/raw/cache_renda_censo2022/Coeficientes_de_variacao_e_de_regressao.xlsx",
            "citacoes": [
                {"nota": "IBGE, Notas metodológicas 04/2026 — Processo de expansão da amostra dos resultados definitivos do CD2022 (D066)", "pagina_pdf": 21,
                 "texto": "Os pesos calibrados foram utilizados para a estimação dos coeficientes de variação aproximados, utilizando o software SAS, para indicadores do plano tabular referentes a domicílios e pessoas, considerando três níveis geográficos: Brasil, Grandes Regiões e Unidades da Federação."},
                {"nota": "IBGE, Guia para divulgação de erros amostrais nas pesquisas por amostragem probabilística realizadas pelo IBGE, 2021 (D068)", "pagina_pdf": 33,
                 "texto": "No caso específico de comparações entre estimativas ao longo do tempo ou mesmo entre localidades, é fundamental conhecer os erros amostrais ou a significância estatística para que as conclusões sobre as evetuais variações sejam corretamente interpretadas."},
            ],
        },
        "citacoes": {k: CITACOES[k] for k in ("universo_contra_amostra", "amostra_conceito")},
        "licenca": "dados públicos do IBGE (uso livre com citação da fonte)", "data_acesso": "2026-11-24",
    })
    log.info("APOND: %d áreas, %.3f km²", len(g), area_total)


if __name__ == "__main__":
    main()
