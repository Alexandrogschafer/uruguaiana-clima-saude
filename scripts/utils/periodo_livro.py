"""
Regra única do período das séries climáticas do livro (lote 91, decisão do responsável, medição no lote 90).

- TESTES de tendência terminam em FIM_TESTE (2024).
- Onde a série é DESENHADA, 2025 pode aparecer, esmaecido e declarado fora do teste (padrão da figura 11.1).
- CLIMATOLOGIAS, normais, médias de período e resumos de série terminam em FIM_TESTE: neles o rótulo do período é a
  própria afirmação.
- Régua do rio (ANA 77150000) e focos de queimada (INPE) seguem janela própria: têm fonte própria, que não depende da
  célula da grade do BR-DWGD.

Importar daqui em vez de redigitar o ano.
"""

INICIO_LONGO = 1961
INICIO_RECENTE = 1991
FIM_TESTE = 2024
ANO_FORA = 2025

MOTIVO_2025 = ("a célula do BR-DWGD que contém a sede perde a estação de entrada em 17/08/2025 (A809 do INMET: 148 dias "
               "válidos de Tmax e 150 de chuva em 2025, nenhum de setembro a dezembro); 2025 não tem medição que o "
               "sustente")

REGRA = {
    "janela_de_teste": f"{INICIO_LONGO}–{FIM_TESTE} (período longo) e {INICIO_RECENTE}–{FIM_TESTE} (período recente)",
    "por_que_2025_saiu": MOTIVO_2025,
    "desenho": f"{ANO_FORA} pode aparecer nas figuras, esmaecido e declarado fora do teste (padrão da figura 11.1)",
    "climatologias_e_normais": f"calculadas até {FIM_TESTE}: o rótulo do período é a própria afirmação",
    "janela_propria": {
        "régua do rio (ANA 77150000)": "1942–2025: medição na própria estação, com regra de pontas própria "
                                       "(anos com cobertura < 80 % e o ano corrente saem); não depende da célula da grade",
        "focos de queimada (INPE BDQueimadas)": "2010–2025: detecção por satélite, 2025 completo e publicado; não depende "
                                                "da célula da grade",
    },
    "decisao": "responsável, lote 91 (medição no lote 90)",
}


# ---------------------------------------------------------------- régua do rio (lote 92, decisão do responsável)
# Janela própria (a fonte é a medição na estação, não a célula da grade), mas a regra dos anos incompletos é a mesma
# do clima: os TESTES rodam só sobre os anos completos. O ano em curso continua DESENHADO e citado, declarado em curso.
REGUA_COBERTURA_MIN = 0.80  # fração dos dias do ano com valor; abaixo disso o ano sai do teste
REGUA_INICIO_RECENTE = INICIO_RECENTE


def regua_corte(proc_dir) -> dict:
    """Último dia efetivamente presente na série da régua (lote 93): rótulo "até dd/mm/aaaa" do ano em curso.

    Lido do campo `ultimo_dia_da_serie` do .json do produto de tendência (rio_tendencia-regua_*_anual.json), gravado
    por rio_tendencia_regua.py a partir da série diária; nada de data escrita à mão, para o rótulo acompanhar o dado.
    """
    import json
    from datetime import date
    from pathlib import Path
    arqs = sorted(Path(proc_dir).glob("rio_tendencia-regua_*_anual.json"))
    if len(arqs) != 1:
        raise FileNotFoundError(f"esperado um .json do produto de tendência da régua, achei {len(arqs)}")
    m = json.loads(arqs[0].read_text(encoding="utf-8"))
    if "ultimo_dia_da_serie" not in m:
        raise KeyError(f"{arqs[0].name} sem 'ultimo_dia_da_serie': rodar rio_tendencia_regua.py")
    d = date.fromisoformat(m["ultimo_dia_da_serie"])
    return {"data": d.isoformat(), "rotulo": f"{d:%d/%m/%Y}", "fonte": f"data/processed/{arqs[0].name}, campo ultimo_dia_da_serie"}


def regua_janela(anual) -> dict:
    """Anos completos da régua e o que sai do teste, lidos da tabela anual (rio_regua_*_anual.csv).

    `anual`: DataFrame com as colunas ano, cobertura_pct e ano_parcial_ou_lacuna. O ano em curso é o último ano da
    tabela; ele sai do teste mesmo que a cobertura passe de 80 %. Anos sem nenhuma linha (ex.: 1941) também contam.
    Devolve listas de int e o rótulo das duas janelas de teste.
    """
    a = anual.copy()
    if "ano" not in a.columns:
        a = a.reset_index()
    a["ano"] = a["ano"].astype(int)
    lac = a["ano_parcial_ou_lacuna"].astype(str).str.lower() == "true"
    em_curso = int(a["ano"].max())
    baixa = a[(a["cobertura_pct"] < 100 * REGUA_COBERTURA_MIN) & (a["ano"] != em_curso)]
    completos = sorted(int(x) for x in a.loc[~lac & (a["ano"] != em_curso), "ano"])
    # conferência: a marca do produto anual tem de bater com a regra de cobertura
    marcados = set(int(x) for x in a.loc[lac, "ano"]) - {em_curso}
    if marcados != set(int(x) for x in baixa["ano"]):
        raise ValueError(f"marca de lacuna ({sorted(marcados)}) difere da regra de cobertura ({sorted(baixa['ano'])})")
    sem_registro = sorted(set(range(int(a["ano"].min()), em_curso + 1)) - set(a["ano"]))
    ini, fim = completos[0], completos[-1]
    return {
        "anos_completos": completos, "n_anos_completos": len(completos),
        "primeiro_ano_completo": ini, "ultimo_ano_completo": fim,
        "fora_por_cobertura": {int(r.ano): float(r.cobertura_pct) for r in baixa.itertuples()},
        "sem_registro": sem_registro,
        "ano_em_curso": em_curso,
        "cobertura_ano_em_curso_pct": float(a.loc[a["ano"] == em_curso, "cobertura_pct"].iloc[0]),
        "primeiro_ano_com_registro": int(a["ano"].min()),
        "janela_longa": (ini, fim), "janela_recente": (REGUA_INICIO_RECENTE, fim),
        "regra": (f"testes só sobre os anos completos (cobertura >= {REGUA_COBERTURA_MIN:.0%} dos dias); saem os anos "
                  f"abaixo disso e o ano em curso ({em_curso}), que fica desenhado nas figuras e citado no texto, "
                  "declarado em curso (lote 92)"),
    }
