"""
Ficha do município (lote 119): um registro por indicador do dicionário, sempre todos, para uma edição.

O dicionário (data/ficha_municipio/dicionario_indicadores.csv) vale para o programa inteiro e é escrito à mão:
acréscimo só por append, id nunca reusado; indicador que sai fica com vigencia = aposentado, não é apagado.
Esta rotina NÃO escreve o dicionário: só o valida e grava o .json irmão dele.

A ficha não gera o livro e não é resumo dele: todo número impresso deve existir aqui; nem todo número daqui vai
para o livro. Valores e incertezas vão SEM arredondar (o arredondamento é de quem escreve). Por isso as
tendências são recalculadas aqui com scripts/utils/tendencia.py sem o arredondamento interno da função
(os produtos de tendência guardam 3 casas na declividade e 4 no p); a rotina confere que o recálculo, arredondado
como no produto, bate com o produto, e para se não bater.

Janela (lote 120, decisão do responsável): a série completa disponível, SEM recorte de ponta, terminando no último
ano em que a fonte efetivamente alimentou o recorte. Para a grade climática esse ano é APURADO do dado de entrada
(apurar_fim_grade): o último ano em que, em pelo menos 80 % dos dias, houve estação de entrada com valor válido da
PRÓPRIA variável do indicador (chuva: pr.npz; máxima: Tmax.npz; mínima: Tmin.npz; lote 121) na célula do recorte ou
nas oito vizinhas. O ano terminal de cada indicador vai para a coluna ultimo_ano_valido da ficha, com o raio do
critério e a distância da estação de entrada; o dicionário registra o critério (criterio_do_ano_terminal).
Estatística calculada pelo projeto tem janela derivada; normal publicada por terceiro, com período próprio, é
periodo_fixo (lote 121).

Situação (lote 121, domínio fechado): medido (há valor apurado), nao_coletado (não levantado por este projeto ainda),
inexistente (o instrumento ou o dado não existe), nao_divulgado (existe, a fonte o tem e não publica: sigilo).
nao_coletado e inexistente nunca se confundem. Campo de valor vazio sempre que situacao != medido; nada de sentinela.
Motivo obrigatório quando não for medido. Capacidade: valor sim/nao quando medido; instrumento verificado como
inexistente vai como situacao inexistente, não como "nao".

Nada de dado pessoal: só agregados. Pontos de endereço não são lidos (só tabelas agregadas por cota).
Não lê data/campo/ nem data/auditoria_cnes/.

Uso:
    python scripts/processamento/ficha_municipio.py --codigo-ibge 4322400 --edicao 2026.1 --corte 2026-11-28
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import json
import logging
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from pyproj import Geod

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
import tendencia  # noqa: E402
from periodo_livro import FIM_TESTE, regua_janela  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("ficha_municipio")

PASTA = RAIZ / "data" / "ficha_municipio"
DIC = PASTA / "dicionario_indicadores.csv"
P = RAIZ / "data" / "processed"
CAMPOS_DIC = ["id", "dimensao", "nome", "definicao", "unidade_de_medida", "janela", "ultimo_ano_valido",
              "criterio_do_ano_terminal", "nota_janela", "metodo", "tipo",
              "instancia", "unidade_fenomeno", "unidade_dado", "unidade_decisao", "fonte_padrao", "produto_origem",
              "vigencia"]
CAMPOS_FICHA = ["id", "valor", "situacao", "motivo_da_situacao", "fonte", "acesso", "licenca", "incerteza", "ativo",
                "conferido", "figura", "observacao", "ultimo_ano_valido", "raio_criterio_km",
                "distancia_estacao_entrada_km"]
DIMENSOES = {"territorio", "populacao", "clima", "rio", "inundacao", "saude", "economia", "infraestrutura", "riscos",
             "capacidade"}
SITUACOES = {
    "medido": "há valor apurado",
    "nao_coletado": "não foi levantado por este projeto ainda",
    "inexistente": "o instrumento ou o dado não existe",
    "nao_divulgado": "existe, a fonte o tem e não o publica (sigilo estatístico)",
}
INSTANCIAS = {"municipal", "estadual", "federal", "binacional", "nao_coletado"}
TETO = 60
CRITERIOS = {
    "estacao_de_entrada": "último ano com estação de entrada alimentando o recorte (grade climática), apurado do dado",
    "colecao_publicada": "último ano da coleção (MapBiomas)",
    "serie_publicada": "fim da série publicada pela fonte até o corte",
    "ano_fechado": "último ano consolidado pela fonte (DATASUS, IBGE, ANEEL, MDS) ou último ano completo da régua",
    "periodo_fixo": "período fixo por definição (normal climatológica); o ano terminal é o do período",
    "data_de_corte": "situação na data de corte da edição",
}
RES_GRADE = 0.1          # BR-DWGD, 0,1°
LIMIAR_ALIMENTACAO = 0.8  # fração mínima de dias do ano com estação de entrada (mesma régua dos 80 % do projeto)
# variável de entrada da grade de cada indicador com criterio estacao_de_entrada (lote 121)
VAR_GRADE = {"CLI-01": "pr", "CLI-08": "pr", "CLI-09": "pr", "CLI-12": "pr",
             "CLI-03": "Tmax", "CLI-04": "Tmax", "CLI-05": "Tmax", "CLI-10": "Tmax", "CLI-11": "Tmax",
             "CLI-06": "Tmin", "CLI-07": "Tmin"}
FIM: dict[str, int | None] = {}
APURACAO: dict = {}
LIDOS: dict[str, str] = {}  # arquivo -> sha256, para o .json da ficha


# ---------------------------------------------------------------- utilidades
def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def ler(rel: str, **kw) -> pd.DataFrame:
    p = RAIZ / rel
    if not p.exists():
        raise SystemExit(f"produto ausente: {rel}")
    LIDOS[rel] = sha256(p)
    return pd.read_csv(p, **kw)


def ler_json(rel: str) -> dict:
    p = RAIZ / rel
    LIDOS[rel] = sha256(p)
    return json.loads(p.read_text(encoding="utf-8"))


def num(v) -> str:
    """Número sem arredondar, vírgula decimal (padrão de 10_figuras_livro/figuras_geradas.csv)."""
    if isinstance(v, (bool, np.bool_)):
        raise TypeError("booleano não é número")
    if isinstance(v, (int, np.integer)) or (isinstance(v, float) and float(v).is_integer() and abs(v) < 1e15):
        return str(int(v))
    return repr(float(v)).replace(".", ",")


@contextlib.contextmanager
def sem_arredondar():
    """tendencia.mann_kendall_sen arredonda internamente; aqui o round do módulo vira identidade e é restaurado."""
    tinha = "round" in vars(tendencia)
    antigo = vars(tendencia).get("round")
    tendencia.round = lambda v, nd=None: v  # type: ignore[attr-defined]
    try:
        yield
    finally:
        if tinha:
            tendencia.round = antigo  # type: ignore[attr-defined]
        else:
            del tendencia.round  # type: ignore[attr-defined]


def tend(y: pd.Series, por: int, prod: dict | None = None) -> tuple[float, str]:
    with sem_arredondar():
        r = tendencia.mann_kendall_sen(y, por=por)
    k = f"_por_{por}_anos"
    sen, lo, hi, p = r[f"sen{k}"], r[f"sen_ic95_inf{k}"], r[f"sen_ic95_sup{k}"], r["mk_p"]
    if prod is not None:  # confere com o produto registrado, nas casas do produto
        for nome, v, nd in (("sen", sen, 3), ("ic95_inf", lo, 3), ("ic95_sup", hi, 3), ("mk_p", p, 4)):
            if round(float(v), nd) + 0.0 != float(prod[nome]):
                raise SystemExit(f"recálculo não bate com o produto em {nome}: {v} × {prod[nome]}")
    inc = (f"ic95_inf={num(lo)} | ic95_sup={num(hi)} | p={num(p)} | mk_S={int(r['mk_S'])} | n_anos={r['n_anos']} "
           f"| anos={r['ano_inicio']}-{r['ano_fim']}")
    return sen, inc


def consolidado(serie: str, recorte: str, periodo: str) -> dict:
    d = ler("data/processed/tendencias-livro_consolidado_1942-2025.csv")
    x = d[(d.serie == serie) & (d.recorte == recorte) & (d.periodo == periodo)]
    if len(x) != 1:
        raise SystemExit(f"linha do consolidado não única: {serie} {recorte} {periodo}")
    return x.iloc[0].to_dict()


def confere_consolidado(serie: str, recorte: str, ini: int, fim: int) -> dict | None:
    """O produto consolidado foi gravado com fim em 2024; só serve de conferência se o ano apurado for o mesmo."""
    if fim != FIM_TESTE:
        log.warning("ano terminal apurado %s ≠ %s do produto consolidado: %s sem conferência contra produto", fim, FIM_TESTE, serie)
        return None
    return consolidado(serie, recorte, f"{ini}-{fim}")


def catalogo() -> dict[str, dict]:
    LIDOS["data/catalogo_fontes.csv"] = sha256(RAIZ / "data/catalogo_fontes.csv")
    with open(RAIZ / "data/catalogo_fontes.csv", encoding="utf-8-sig") as f:
        return {r["tema"]: r for r in csv.DictReader(f)}


def registro_ativos() -> dict[str, dict]:
    LIDOS["config/paineis_ativos.csv"] = sha256(RAIZ / "config/paineis_ativos.csv")
    with open(RAIZ / "config/paineis_ativos.csv", encoding="utf-8-sig") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


# ---------------------------------------------------------------- ano terminal da grade
def apurar_fim_grade(codigo_ibge: str, var: str) -> int | None:
    """Último ano em que a estação de entrada da variável `var` alimentou o pixel urbano do BR-DWGD, apurado do dado.

    Recorte: o pixel urbano do produto mensal (célula de 0,1° mais próxima do centroide da área urbanizada), lido do
    .json de data/processed/clima_br-dwgd_1961-2025_mensal.csv, que precisa ser do mesmo código IBGE.
    Entrada: observed_data/<var>.npz do BR-DWGD (dia × estação, nacional), lido sem pickle (dado de terceiro).
    Critério: num dia, o recorte é alimentado se há estação com valor válido na célula ou nas oito vizinhas
    (|Δlon| e |Δlat| ≤ 1,5 célula). O ano conta se isso vale em pelo menos 80 % dos dias. O ano terminal é o último
    ano que conta. Anos abaixo do limiar no meio da série NÃO são recortados (janela sem recorte de ponta).
    Grava também o raio do critério (distância do centro ao canto da vizinhança) e a mediana, no ano terminal, da
    distância da estação de entrada mais próxima com valor no dia.
    """
    j = ler_json("data/processed/clima_br-dwgd_1961-2025_mensal.json")
    if str(j.get("codigo_ibge")) != str(codigo_ibge):
        raise SystemExit(f"o produto mensal do BR-DWGD é do município {j.get('codigo_ibge')}, não de {codigo_ibge}: "
                         f"rode scripts/download/clima_br_dwgd.py --codigo-ibge {codigo_ibge}")
    lon, lat = (float(x) for x in j["pixels"][var]["pixel_urbano_centro"])
    rel = f"data/raw/br_dwgd/observed_data/{var}.npz"
    p = RAIZ / rel
    if not p.exists():
        raise SystemExit(f"entrada ausente: {rel} (scripts/download/clima_br_dwgd_entradas_observadas.py --variavel {var}"
                         " ou, para Tmax, clima_br_dwgd_estacoes_entrada.py)")
    LIDOS[rel] = sha256(p)
    with np.load(p, allow_pickle=False) as f:
        ll = f["lat_lon_alt"]
        la, lo = ll[:, 0].astype(float), ll[:, 1].astype(float)
        tol = 1.5 * RES_GRADE + 1e-6
        idx = np.where((np.abs(lo - lon) <= tol) & (np.abs(la - lat) <= tol))[0]
        dados = f["data"]
        n_dias = dados.shape[0]
        dados = dados[:, idx]  # só a vizinhança (pr.npz tem 14 mil estações)
    dias = pd.date_range("1961-01-01", periods=n_dias, freq="D")
    if dias[-1] != pd.Timestamp("2025-12-31"):
        raise SystemExit(f"{var}.npz com {n_dias} dias: esperado 1961-01-01 a 2025-12-31")
    geod = Geod(ellps="WGS84")
    _, _, dist = geod.inv(np.full(len(idx), lon), np.full(len(idx), lat), lo[idx], la[idx])
    dist_km = dist / 1000
    valido = np.isfinite(dados)
    fr = pd.Series(valido.any(axis=1), index=dias).groupby(dias.year).mean()
    contam = fr.index[fr >= LIMIAR_ALIMENTACAO]
    # Recorte que nunca teve estação de entrada a até uma célula: sem ano terminal; os indicadores ficam 'inexistente'
    # na ficha (a série existe, mas é interpolação distante em todos os anos).
    fim = int(contam.max()) if len(contam) else None
    raio = max(geod.inv(lon, lat, lon + sx * 1.5 * RES_GRADE, lat + sy * 1.5 * RES_GRADE)[2]
               for sx in (-1, 1) for sy in (-1, 1)) / 1000
    d_dia = pd.Series(np.where(valido, dist_km[None, :], np.inf).min(axis=1), index=dias)
    d_fim = float(d_dia[(d_dia.index.year == fim) & np.isfinite(d_dia)].median()) if fim else None
    dentro = (np.abs(lo[idx] - lon) <= RES_GRADE / 2 + 1e-6) & (np.abs(la[idx] - lat) <= RES_GRADE / 2 + 1e-6)
    FIM[var] = fim
    APURACAO[var] = {
        "recorte": "pixel urbano do BR-DWGD", "centro_lonlat": [round(lon, 4), round(lat, 4)], "entrada": rel,
        "criterio": f"estação com {var} válido na célula ou nas oito vizinhas, em ≥ 80 % dos dias do ano",
        "raio_criterio_km": raio, "distancia_estacao_entrada_km_mediana_no_ano_terminal": d_fim,
        "estacoes_de_entrada_dentro_da_celula": int(dentro.sum()), "estacoes_de_entrada_na_vizinhanca": int(len(idx)),
        "distancias_km_das_estacoes_da_vizinhanca": sorted(float(x) for x in dist_km),
        "ultimo_ano_valido": fim,
        "anos_abaixo_do_limiar": [int(a) for a in fr.index[fr < LIMIAR_ALIMENTACAO]],
        "fracao_de_dias_alimentados_por_ano": {str(int(a)): float(v) for a, v in fr.items()},
    }
    log.info("ano terminal da grade, %s (pixel urbano %.2f, %.2f): %s", var, lon, lat, fim)
    return fim


# ---------------------------------------------------------------- valores
# Cada função devolve dict com valor (e, quando houver, incerteza e observacao). Tudo é lido de produto do projeto.
MB = "data/processed/uso-solo_mapbiomas-c10-v2_1985-2024_area-por-classe_anual.csv"
ANUAL = "data/processed/clima_br-dwgd_1961-2025_anual.csv"
EXT = "data/processed/clima_br-dwgd-extremos_1961-2025_anual.csv"
POPSIT = "docs/dinamica_populacional/tabelas/populacao-sexo-situacao_ibge-censo_2000-2022_municipal.csv"
REGUA = "data/processed/rio_regua_1940-2026_anual.csv"
EXPO = "docs/exposicao_inundacao/tabelas/enderecos-populacao-por-cota_sgb-ibge-cnefe_2022_municipal.csv"
COTAS = "data/processed/cotas-inundacao_sgb_atual_cota-tempo-retorno.csv"
SINISA = "data/processed/saneamento_sinisa_2023-2024_municipal.csv"
DES = "data/processed/desastres-eventos-consolidado_s2id-doe-portal_1977-2026_evento.csv"
BASICOS = "data/processed/dados-basicos_ibge-ana_2025_municipio.csv"


def f32(v) -> float:
    """Atributo gravado em float32 na camada de origem (ex.: 13.3999996): volta ao menor decimal que o float32 representa (13.4)."""
    return float(np.format_float_positional(np.float32(v), unique=True))


def mb_area(cod: int, ano: int = 2024) -> float:
    a = ler(MB)
    return float(a[(a.ano == ano) & (a.codigo_classe == cod)].area_km2.iloc[0])


def mb_tend(cod: int, rotulo: str) -> dict:
    a = ler(MB)
    y = a[a.codigo_classe == cod].set_index("ano").area_km2
    prod = consolidado(rotulo, "município", "1985-2024")
    v, inc = tend(y, 1, prod)
    return {"valor": v, "incerteza": inc}


def basico(ind: str) -> float:
    d = ler(BASICOS)
    return float(d.loc[d.indicador == ind, "valor"].iloc[0])


def censo(col: str, ano: int = 2022) -> float:
    d = ler(POPSIT)
    return float(d.loc[d.ano == ano, col].iloc[0])


def clima_tend(base: str, ini: int, serie: str, var: str, arq: str = ANUAL) -> dict:
    a = ler(arq).set_index("ano")
    fim = FIM[var]
    y = a.loc[ini:fim, f"{base}_pixel_urbano"]
    v, inc = tend(y, 10, confere_consolidado(serie, "pixel_urbano", ini, fim))
    return {"valor": v, "incerteza": inc}


def spi12_severa() -> dict:
    s = ler("data/processed/spi_br-dwgd-merge_1961-2026_mensal.csv", parse_dates=["mes"])
    s = s[(s.fonte == "br-dwgd") & (s.escala_meses == 12)].set_index("mes")["spi"]
    ano = s.index.year
    ok = s.notna().groupby(ano).sum()
    ok = ok[(ok == 12) & (ok.index <= FIM["pr"])].index
    y = (s <= -1.5).groupby(ano).sum().loc[ok].astype(float)
    v, inc = tend(y, 10, confere_consolidado("SPI-12: meses em seca severa ou pior", "media_municipal", 1962, FIM["pr"]))
    return {"valor": v, "incerteza": inc}


def regua(col: str, rotulo: str) -> dict:
    r = ler(REGUA).set_index("ano")
    jan = regua_janela(r)
    r = r.loc[jan["anos_completos"]]
    ini, fim = jan["janela_longa"]
    v, inc = tend(r.loc[ini:fim, col], 10, consolidado(rotulo, "estação", f"{ini}-{fim}"))
    return {"valor": v, "incerteza": inc}


def regua_max() -> dict:
    r = ler(REGUA)
    i = r.maxima_cm.idxmax()
    return {"valor": float(r.maxima_cm[i]), "observacao": f"{r.maxima_data[i]}; estação ANA 77150000; maior entre as leituras das 7h e das 17h"}


def expo_maior() -> dict:
    e = ler(EXPO)
    x = e.loc[e.cota_cm.idxmax()]
    return {"valor": float(x.pop_estimada_setor),
            "observacao": f"cota {int(x.cota_cm)} cm (união cumulativa); {int(x.enderecos)} endereços; "
                          f"{num(x.pct_pop_municipio_setor)} % da população do município; pela grade estatística: "
                          f"{num(x.pop_estimada_grade)} pessoas"}


def sinisa(cod: str) -> dict:
    s = ler(SINISA)
    x = s[(s.codigo == cod) & (s.tipo == "indicador")]
    ano = int(x.ano_referencia.max())
    v = x.loc[x.ano_referencia == ano, "valor"].iloc[0]
    return {"valor": float(v), "observacao": f"ano de referência {ano}; prestador {x.prestador.iloc[0]}"}


def cobertura() -> dict:
    p = RAIZ / "data/geoportal/cobertura-movel-anatel.geojson"
    LIDOS["data/geoportal/cobertura-movel-anatel.geojson"] = sha256(p)
    g = gpd.read_file(p).to_crs(31981)  # área em SIRGAS 2000 / UTM 21S, CRS padrão do projeto
    col = sorted(c for c in g.columns if c.startswith("cobertura_pct_"))[-1]
    a = g.area / 1e6
    c = g[col]
    baixo = (c < 50) & c.notna()
    return {"valor": float(a[baixo].sum() / a.sum() * 100),
            "observacao": f"trimestre {col[-6:-2]}-{col[-2:]}; {int(baixo.sum())} setores abaixo de 50 %, "
                          f"{num(float(a[baixo].sum()))} km² de {num(float(a.sum()))} km²; {int(c.isna().sum())} setores sem dado no denominador"}


def desastres() -> pd.DataFrame:
    d = ler(DES)
    return d[d.conta.astype(str) == "True"]


def ultimo(df: pd.DataFrame, col: str, filtro=None) -> tuple[int, float]:
    x = df if filtro is None else df[filtro(df)]
    x = x.dropna(subset=[col])
    i = x.ano.idxmax()
    return int(x.ano[i]), float(x[col][i])


# ---------------------------------------------------------------- capacidade
def cap_estacao_fluv() -> dict:
    r = ler(REGUA)
    jan = regua_janela(r.set_index("ano"))
    return {"valor": "sim", "observacao": f"estação ANA 77150000; {len(r)} anos com valor ({int(r.ano.min())}–{int(r.ano.max())}); "
                                          f"{len(jan['anos_completos'])} anos completos ({jan['janela_longa'][0]}–{jan['janela_longa'][1]})"}


def cap_mancha() -> dict:
    c = ler(COTAS)
    return {"valor": "sim", "observacao": f"SGB, manchas por cota (relatório de 2023): {len(c)} cotas, "
                                          f"{', '.join(str(int(x)) for x in c.cota_cm)} cm; TR de {num(f32(c.tr_anos.min()))} a {num(f32(c.tr_anos.max()))} anos"}


def cap_estacao_met() -> dict:
    c = ler("data/processed/clima_inmet-estacoes-cobertura_2024-2026_mensal.csv")
    j = ler_json("data/processed/clima_inmet-estacoes-cobertura_2024-2026_mensal.json")
    ult = pd.Timestamp(j["ultimo_registro_horario_publicado_utc"]).strftime("%Y-%m")
    x = c[(c.codigo == "A809") & (c.mes <= ult)].sort_values("mes").tail(24)
    sem = x[x.dias_tmax_valida == 0].mes.tolist()
    registra = int(x.iloc[-1].dias_tmax_valida) > 0
    return {"valor": "sim" if registra else "nao",
            "observacao": f"INMET A809; meses civis sem nenhum dia válido nos últimos 24 publicados: {len(sem)} "
                          f"(meses {sem[0]} a {sem[-1]}; janela {x.mes.iloc[0]} a {x.mes.iloc[-1]}; dia válido = 20 h ou mais de máxima); "
                          f"último mês publicado com {int(x.iloc[-1].dias_tmax_valida)} dias válidos"}


def cap_saude() -> dict:
    p = RAIZ / "data/geoportal/unidades-saude-esf-ubs.geojson"
    LIDOS["data/geoportal/unidades-saude-esf-ubs.geojson"] = sha256(p)
    n = len(json.loads(p.read_text(encoding="utf-8"))["features"])
    return {"valor": "sim", "observacao": f"CNES revisado com a Secretaria Municipal de Saúde em 2026 ({n} unidades); selo do registro: em_confirmacao"}


def cap_boletim() -> dict:
    d = ler(DES)
    n = int(d.pessoas_fora_de_casa_boletim.notna().sum())
    return {"valor": "sim", "observacao": f"boletim diário da defesa civil municipal, série desde janeiro de 2025; {n} eventos do consolidado com pessoas fora de casa lidas do boletim"}


def cap_divisa() -> dict:
    return {"valor": "sim", "observacao": f"{num(basico('divisa_internacional'))} km pela malha municipal do IBGE 2025: Argentina "
                                          f"{num(basico('divisa_internacional_argentina'))} km (rio Uruguai), Uruguai "
                                          f"{num(basico('divisa_internacional_uruguai'))} km (rio Quaraí); cálculo do projeto, não oficial"}


def cap_cprm() -> dict:
    j = ler_json("data/paineis/risco-geologico_cprm_2021_classe.json.json")
    return {"valor": "sim", "observacao": f"{j['fonte']}"}


def cap_plano_diretor() -> dict:
    pd_ = sorted((RAIZ / "data/processed/vetorizado").glob("*_plano-diretor-uruguaiana_2013_*"))
    if not pd_:
        raise SystemExit("plantas do Plano Diretor não encontradas")
    return {"valor": "sim", "observacao": f"Lei Complementar nº 3/2014, plantas anexas datadas de 2013-11-10 ({len(pd_)} camadas extraídas de PDF, não oficiais); "
                                          "revisão ou vigência em 2026 não conferida em fonte própria"}


def nao_coletado(motivo: str) -> dict:
    return {"valor": "", "situacao": "nao_coletado", "motivo_da_situacao": motivo}


VALORES = {
    "TER-01": lambda: {"valor": basico("area_territorial_oficial"), "observacao": "IBGE, Áreas Territoriais 2025"},
    "TER-02": lambda: (lambda a: {"valor": float(a[(a.ano == 2024) & a.codigo_classe.isin([3, 11, 12, 29])].area_km2.sum()
                                                 / a[a.ano == 2024].area_km2.sum() * 100),
                                  "observacao": f"{num(float(a[(a.ano == 2024) & a.codigo_classe.isin([3, 11, 12, 29])].area_km2.sum()))} km² "
                                                f"de {num(float(a[a.ano == 2024].area_km2.sum()))} km² de raster dentro do limite"})(ler(MB)),
    "TER-03": lambda: {"valor": mb_area(40)},
    "TER-04": lambda: {"valor": mb_area(24)},
    "TER-05": lambda: mb_tend(12, "Formação Campestre (12)"),
    "TER-06": lambda: mb_tend(40, "Arroz (40)"),
    "POP-01": lambda: {"valor": censo("total")},
    "POP-02": lambda: {"valor": (censo("total") / censo("total", 2010) - 1) * 100,
                       "observacao": f"{num(censo('total', 2010))} em 2010; {num(censo('total'))} em 2022"},
    "POP-03": lambda: {"valor": censo("urbana") / censo("total") * 100},
    "POP-04": lambda: (lambda d: {"valor": float(d.pop_60_anos_ou_mais.iloc[0] / d.populacao_total.iloc[0] * 100)})(
        ler("data/processed/demografia-indicadores_ibge-sidra_1970-2022_municipal.csv").query("periodo == 2022")),
    "POP-05": lambda: (lambda f: {"valor": float(f.populacao.sum() / censo("total") * 100),
                                  "observacao": f"{len(f)} unidades delimitadas, {int(f.populacao.notna().sum())} com dado; "
                                                f"{num(float(f.populacao.sum()))} moradores"})(
        ler("data/processed/favelas_comunidades_urbanas/fcu_ibge_2022_unidade.csv")),
    "CLI-01": lambda: (lambda a: {"valor": float(a.loc[1961:FIM["pr"], "pr_total_mm_pixel_urbano"].mean()),
                                  "observacao": f"1961–{FIM['pr']}, n = {int(a.loc[1961:FIM['pr'], 'pr_total_mm_pixel_urbano'].notna().sum())} anos"})(
        ler(ANUAL).set_index("ano")),
    "CLI-02": lambda: (lambda n: {"valor": float(n[(n.periodo == "1991-2020") & (n.variavel == "precipitacao_mm") & (n.mes == "ano")].valor.iloc[0]),
                                  "observacao": "estação 83927 (OMM), valor anual da tabela"})(
        ler("data/processed/clima_inmet-normais_1961-2020_mensal.csv")),
    "CLI-03": lambda: (lambda e: {"valor": float(e.loc[1961:FIM["Tmax"]].mean()),
                                  "observacao": f"1961–{FIM['Tmax']}, n = {int(e.loc[1961:FIM['Tmax']].notna().sum())} anos; "
                                                f"no período normal 1991–2020: {num(float(e.loc[1991:2020].mean()))}"})(
        ler(EXT).set_index("ano")["dias_tmax_ge35_pixel_urbano"]),
    "CLI-04": lambda: clima_tend("tmax_media", 1961, "Tmax média anual", "Tmax"),
    "CLI-05": lambda: clima_tend("tmax_media", 1991, "Tmax média anual", "Tmax"),
    "CLI-06": lambda: clima_tend("tmin_media", 1961, "Tmin média anual", "Tmin"),
    "CLI-07": lambda: clima_tend("tmin_media", 1991, "Tmin média anual", "Tmin"),
    "CLI-08": lambda: clima_tend("pr_total_mm", 1961, "chuva anual", "pr"),
    "CLI-09": lambda: clima_tend("pr_total_mm", 1991, "chuva anual", "pr"),
    "CLI-10": lambda: clima_tend("dias_tmax_ge32", 1991, "dias com Tmax ≥ 32 °C", "Tmax", EXT),
    "CLI-11": lambda: clima_tend("dias_tmax_ge35", 1991, "dias com Tmax ≥ 35 °C", "Tmax", EXT),
    "CLI-12": spi12_severa,
    "RIO-01": regua_max,
    "RIO-02": lambda: regua("maxima_cm", "máxima anual da régua"),
    "RIO-03": lambda: regua("minima_cm", "mínima anual da régua"),
    "RIO-04": lambda: {"valor": 850.0, "observacao": "SAH Uruguai, Uruguaiana: inundação 850, alerta 750, atenção 650 cm de régua "
                                                     "(valor de documento, sem produto em data/processed)"},
    "INU-01": expo_maior,
    "INU-02": lambda: (lambda c: {"valor": f32(c.loc[c.cota_cm.idxmax(), "tr_anos"]),
                                  "observacao": f"cota {int(c.cota_cm.max())} cm; atributo gravado em float32 na camada ({num(float(c.loc[c.cota_cm.idxmax(), 'tr_anos']))})"})(ler(COTAS)),
    "INU-03": lambda: (lambda s: {"valor": float(s.menor_cota_cm.notna().sum()),
                                  "observacao": f"{len(s)} unidades testadas; menor distância à borda da maior mancha: {num(float(s.dist_borda_maior_mancha_m.min()))} m"})(
        ler("docs/exposicao_inundacao/tabelas/unidades-saude-cotas-inundacao_sgb-cnes-revisado_2026_unidade.csv")),
    "SAU-01": lambda: (lambda n: {"valor": float(n), "observacao": "ESF, UBS e equipe de saúde prisional"})(
        len(json.loads((RAIZ / "data/geoportal/unidades-saude-esf-ubs.geojson").read_text(encoding="utf-8"))["features"])),
    "SAU-02": lambda: (lambda i: (lambda a, v: {"valor": v, "observacao": f"ano {a}"})(*ultimo(i, "internacoes_total", lambda d: d.meses == 12)))(
        ler("data/processed/internacoes_sih-datasus_2010-2025_anual.csv")),
    "SAU-03": lambda: (lambda o: (lambda a, v: {"valor": v, "observacao": f"ano {a}; anos posteriores preliminares"})(
        *ultimo(o, "obitos_total", lambda d: d.preliminar.astype(str) == "False")))(ler("data/processed/obitos_sim-datasus_2010-2025_anual.csv")),
    "SAU-04": lambda: (lambda d: {"valor": float(d.dengue.max()), "observacao": f"ano {int(d.ano[d.dengue.idxmax()])}; anos {int(d.ano.min())}–{int(d.ano.max())}"})(
        ler("data/processed/arboviroses_sinan-datasus_2010-2025_anual.csv")),
    "SAU-05": lambda: (lambda l: {"valor": float(l.notificacoes.sum()), "observacao": f"anos {int(l.ano.min())}–{int(l.ano.max())} (situação final)"})(
        ler("data/processed/leptospirose_sinan-datasus_2000-2026_anual.csv").query("ano >= 2010 and situacao == 'final'")),
    "ECO-01": lambda: (lambda p: (lambda a, v: {"valor": v, "observacao": f"ano {a}"})(*ultimo(p, "pib_per_capita_reais")))(
        ler("data/processed/pib-per-capita_ibge-sidra_2002-2023_municipal.csv")),
    "ECO-02": lambda: (lambda r: {"valor": float(r.loc[r.codigo == 4322400, "rendimento_domiciliar_per_capita_reais"].iloc[0]),
                                  "observacao": "divulgação preliminar da amostra do Censo 2022"})(
        ler("data/processed/rendimento-domiciliar-per-capita_ibge-censo_2022_municipio-uf-brasil.csv")),
    "ECO-03": lambda: {"valor": float(ler("data/processed/emprego-vinculos-por-secao_mte-rais_2025_municipal.csv").vinculos_ativos.sum()),
                       "observacao": "31 de dezembro de 2025"},
    "ECO-04": lambda: (lambda c: (lambda a, v: {"valor": v, "observacao": f"dezembro de {a}"})(
        *ultimo(c, "familias_cadastradas", lambda d: (d.mes == 12) & (d.parcial.astype(str) == "False"))))(
        ler("data/processed/cadunico-familias_mds-ri_2012-2026_anual.csv")),
    "INF-01": lambda: sinisa("IAG0001"),
    "INF-02": lambda: sinisa("IAG0003"),
    "INF-03": lambda: sinisa("IAG2013"),
    "INF-04": lambda: (lambda e: (lambda a, v: {"valor": v, "observacao": f"ano {a}; FEC {num(float(e.loc[e.ano == a, 'fec_interrupcoes'].iloc[0]))}"})(
        *ultimo(e, "dec_horas", lambda d: d.parcial.astype(str) == "False")))(ler("data/processed/energia-continuidade_aneel_2000-2026_anual.csv")),
    "INF-05": cobertura,
    "RIS-01": lambda: (lambda d: {"valor": float((d.nivel_fed.astype(str) == "True").sum()),
                                  "observacao": f"eventos de {d.data_evento.dropna().min()[:4]} a {d.data_evento.dropna().max()[:4]}; "
                                                f"{int(((d.nivel_fed.astype(str) == 'True') & (d.tipo_evento == 'inundação')).sum())} por inundação"})(desastres()),
    "RIS-02": lambda: (lambda d: {"valor": float(d.dh_desabrigados_desalojados.max()),
                                  "observacao": f"evento de {d.loc[d.dh_desabrigados_desalojados.idxmax(), 'data_evento']} "
                                                f"({d.loc[d.dh_desabrigados_desalojados.idxmax(), 'tipo_evento']})"})(desastres()),
    "RIS-03": lambda: (lambda a: {"valor": float(a[(a.indicador_id == 2) & (a.cenario == "presente")].valor.iloc[0]),
                                  "observacao": f"classe {a[(a.indicador_id == 2) & (a.cenario == 'presente')].classe.iloc[0]}"})(
        ler("data/processed/risco-climatico_adaptabrasil_atual_municipal.csv")),
    "CAP-01": cap_estacao_fluv,
    "CAP-02": cap_mancha,
    "CAP-03": lambda: {"valor": "sim", "observacao": "SAH Uruguai do SGB; cotas de Uruguaiana: atenção 650, alerta 750, inundação 850 cm (relatório 2023, tabela 2)"},
    "CAP-04": cap_cprm,
    "CAP-05": cap_estacao_met,
    "CAP-06": cap_saude,
    "CAP-07": cap_boletim,
    "CAP-08": lambda: nao_coletado("o projeto não buscou nem recebeu plano de contingência municipal; nenhum produto ou capítulo afirma existência ou ausência"),
    "CAP-09": lambda: nao_coletado("o projeto não levantou comitê de bacia; nenhum produto ou capítulo afirma existência ou ausência"),
    "CAP-10": cap_plano_diretor,
    "CAP-11": cap_divisa,
}

# Ano terminal apurado do dado, por indicador (coluna ultimo_ano_valido da ficha). periodo_fixo e data_de_corte saem
# do dicionário e da data de corte; os anos de documento (sem série no produto) estão marcados como tal.
def _ano_max(rel: str, col: str = "ano", filtro=None) -> int:
    d = ler(rel)
    d = d if filtro is None else d[filtro(d)]
    return int(d[col].max())


ANO = {
    "TER-01": lambda: int(ler(BASICOS).query("indicador == 'area_territorial_oficial'").ano_referencia.iloc[0]),
    **{k: (lambda: _ano_max(MB)) for k in ("TER-02", "TER-03", "TER-04", "TER-05", "TER-06")},
    **{k: (lambda: _ano_max(POPSIT)) for k in ("POP-01", "POP-02", "POP-03", "POP-05")},
    "POP-04": lambda: _ano_max("data/processed/demografia-indicadores_ibge-sidra_1970-2022_municipal.csv", "periodo"),
    **{k: (lambda k=k: FIM[VAR_GRADE[k]]) for k in VAR_GRADE},
    "RIO-01": lambda: _ano_max(REGUA),
    "RIO-02": lambda: int(regua_janela(ler(REGUA).set_index("ano"))["janela_longa"][1]),
    "RIO-03": lambda: int(regua_janela(ler(REGUA).set_index("ano"))["janela_longa"][1]),
    "RIO-04": lambda: 2023,  # documento: relatório do SAH Uruguai 2023 (sem produto)
    "INU-01": lambda: 2022,  # base de população: Censo 2022 / CNEFE 2022 (nome do produto)
    "INU-02": lambda: 2023,  # documento: relatório de manchas do SGB de 2023
    "INU-03": lambda: 2023,  # idem, cruzado com o cadastro revisado de 2026
    "SAU-02": lambda: ultimo(ler("data/processed/internacoes_sih-datasus_2010-2025_anual.csv"), "internacoes_total", lambda d: d.meses == 12)[0],
    "SAU-03": lambda: ultimo(ler("data/processed/obitos_sim-datasus_2010-2025_anual.csv"), "obitos_total",
                             lambda d: d.preliminar.astype(str) == "False")[0],
    "SAU-04": lambda: _ano_max("data/processed/arboviroses_sinan-datasus_2010-2025_anual.csv"),
    "SAU-05": lambda: _ano_max("data/processed/leptospirose_sinan-datasus_2000-2026_anual.csv", filtro=lambda d: d.situacao == "final"),
    "ECO-01": lambda: ultimo(ler("data/processed/pib-per-capita_ibge-sidra_2002-2023_municipal.csv"), "pib_per_capita_reais")[0],
    "ECO-02": lambda: _ano_max("data/processed/rendimento-domiciliar-per-capita_ibge-censo_2022_municipio-uf-brasil.csv"),
    "ECO-03": lambda: 2025,  # RAIS: estoque em 31/12/2025 (nome do produto; a tabela não tem coluna de ano)
    "ECO-04": lambda: ultimo(ler("data/processed/cadunico-familias_mds-ri_2012-2026_anual.csv"), "familias_cadastradas",
                             lambda d: (d.mes == 12) & (d.parcial.astype(str) == "False"))[0],
    **{k: (lambda: _ano_max(SINISA, "ano_referencia")) for k in ("INF-01", "INF-02", "INF-03")},
    "INF-04": lambda: ultimo(ler("data/processed/energia-continuidade_aneel_2000-2026_anual.csv"), "dec_horas",
                             lambda d: d.parcial.astype(str) == "False")[0],
    "INF-05": lambda: int(sorted(c for c in gpd.read_file(RAIZ / "data/geoportal/cobertura-movel-anatel.geojson", rows=1).columns
                                 if c.startswith("cobertura_pct_"))[-1][-6:-2]),
    "RIS-01": lambda: int(desastres().data_evento.dropna().max()[:4]),
    "RIS-02": lambda: int(desastres().data_evento.dropna().max()[:4]),
    "RIS-03": lambda: int(ler("data/processed/risco-climatico_adaptabrasil_atual_municipal.csv").query("cenario == 'presente'").ano.max()),
}


# Procedência por indicador: tema do catálogo (para acesso e licença), código no registro de ativos e figura do livro.
PROC = {
    "TER-01": ("area_territorial_ibge", "TB01", "1.1"), "TER-02": ("documentacao_mapbiomas_colecao_10", "CA08", "4.1"),
    "TER-03": ("documentacao_mapbiomas_colecao_10", "CA08", "4.1; 4.2"), "TER-04": ("documentacao_mapbiomas_colecao_10", "CA08", "4.3"),
    "TER-05": ("documentacao_mapbiomas_colecao_10", "CA08", "4.2"), "TER-06": ("documentacao_mapbiomas_colecao_10", "CA08", "4.2"),
    "POP-01": ("censo_sidra_dinamica_populacional", "PD01", "5.1"), "POP-02": ("censo_sidra_dinamica_populacional", "PD01", "5.1"),
    "POP-03": ("censo_sidra_dinamica_populacional", "PD01", "5.1"), "POP-04": ("censo_sidra_dinamica_populacional", "PD02", "5.2"),
    "POP-05": ("favelas_comunidades_urbanas_2022", "", ""),
    "CLI-01": ("clima_capitulo2_series", "CA19", "2.2"), "CLI-02": ("clima_normais_inmet", "CA20", "2.1; 2.2"),
    "CLI-03": ("clima_capitulo2_series", "CA19", "11.1"), "CLI-04": ("clima_capitulo2_series", "CA19", "2.3; 12.1"),
    "CLI-05": ("clima_capitulo2_series", "CA19", "2.3; 12.1"), "CLI-06": ("clima_capitulo2_series", "CA19", "12.1"),
    "CLI-07": ("clima_capitulo2_series", "CA19", "12.1"), "CLI-08": ("clima_capitulo2_series", "CA19", "2.2; 12.1"),
    "CLI-09": ("clima_capitulo2_series", "CA19", "2.2; 12.1"), "CLI-10": ("clima_capitulo2_series", "CA19", "11.1; 12.1"),
    "CLI-11": ("clima_capitulo2_series", "CA19", "11.1; 12.1"), "CLI-12": ("spi_precipitacao", "CA21", "10.1"),
    "RIO-01": ("nivel_rio_ana", "IN04", "3.1; 3.2"), "RIO-02": ("rio_tendencia_regua", "IN04", "3.2; 12.1"),
    "RIO-03": ("rio_tendencia_regua", "IN04", "3.2; 12.1"), "RIO-04": ("documentos_sgb_cheias_uruguai", "", "3.1"),
    "INU-01": ("cotas_inundacao", "IN09", "9.3"), "INU-02": ("cotas_inundacao", "IN01", "3.3; 9.1"), "INU-03": ("cotas_inundacao", "SA14", ""),
    "SAU-01": ("saude_unidades_esf_ubs_revisadas", "SA01", "7.1"), "SAU-02": ("saude_internacoes_sih", "SA05", "7.2"),
    "SAU-03": ("saude_mortalidade_sim", "SA03", "7.2"), "SAU-04": ("saude_arboviroses_sinan", "SA04", "7.3"),
    "SAU-05": ("saude_leptospirose_sinan", "", ""),
    "ECO-01": ("pib_municipal_ibge", "EV01", ""), "ECO-02": ("rendimento_censo2022", "PD15", "6.4"),
    "ECO-03": ("emprego_formal_rais_caged", "EV03", "6.3"), "ECO-04": ("assistencia_social_cadunico_bolsa_familia", "EV05", "6.4"),
    "INF-01": ("saneamento_sinisa", "IF09", "8.3"), "INF-02": ("saneamento_sinisa", "IF09", "8.3"), "INF-03": ("saneamento_sinisa", "IF09", "8.3"),
    "INF-04": ("energia_continuidade_municipal", "IF01", "8.2"), "INF-05": ("cobertura_movel_anatel", "IF02", "8.1"),
    "RIS-01": ("desastres_eventos_consolidado_serie_longa", "RD01", ""), "RIS-02": ("desastres_eventos_consolidado_serie_longa", "RD01", ""),
    "RIS-03": ("risco_climatico_adaptabrasil", "RD08", "12.2"),
    "CAP-01": ("nivel_rio_ana", "IN04", "3.1"), "CAP-02": ("cotas_inundacao", "IN01", "9.1"), "CAP-03": ("documentos_sgb_cheias_uruguai", "", ""),
    "CAP-04": ("risco_geologico_cprm", "RD02", ""), "CAP-05": ("clima_inmet_estacoes_cobertura", "CA05", "2.4"),
    "CAP-06": ("saude_unidades_esf_ubs_revisadas", "SA01", "7.1"), "CAP-07": ("desastres_eventos_consolidado_serie_longa", "", ""),
    "CAP-08": ("", "", ""), "CAP-09": ("", "", ""), "CAP-10": ("ocupacao_urbana_plano_diretor", "TB31", "4.4"),
    "CAP-11": ("dados_basicos_municipio", "TB01", "1.1"),
}


# ---------------------------------------------------------------- dicionário
def validar_dicionario() -> pd.DataFrame:
    LIDOS["data/ficha_municipio/dicionario_indicadores.csv"] = sha256(DIC)
    d = pd.read_csv(DIC, sep=";", dtype=str, keep_default_na=False, encoding="utf-8-sig")
    if list(d.columns) != CAMPOS_DIC:
        raise SystemExit(f"cabeçalho do dicionário diferente do esperado: {list(d.columns)}")
    erros = []
    if d.id.duplicated().any():
        erros.append(f"id repetido: {d.id[d.id.duplicated()].tolist()}")
    if not d.id.str.fullmatch(r"[A-Z]{3}-\d{2}").all():
        erros.append("id fora do formato DIM-00")
    if not d.dimensao.isin(DIMENSOES).all():
        erros.append(f"dimensão desconhecida: {sorted(set(d.dimensao) - DIMENSOES)}")
    if not d.tipo.isin({"nucleo", "condicional"}).all():
        erros.append("tipo fora de nucleo/condicional")
    if not d.criterio_do_ano_terminal.isin(set(CRITERIOS)).all():
        erros.append(f"criterio_do_ano_terminal fora do domínio: {sorted(set(d.criterio_do_ano_terminal) - set(CRITERIOS))}")
    fixo = d.criterio_do_ano_terminal == "periodo_fixo"
    if not d.ultimo_ano_valido[fixo].str.fullmatch(r"\d{4}").all() or not (d.ultimo_ano_valido[~fixo] == "apurado").all():
        erros.append("ultimo_ano_valido: ano de 4 dígitos só em periodo_fixo; 'apurado' nos demais")
    cap = d.dimensao == "capacidade"
    if not d.instancia[cap].isin(INSTANCIAS).all() or (d.instancia[~cap] != "").any():
        erros.append("instancia: municipal | estadual | federal | binacional | nao_coletado, só na capacidade")
    if not d.vigencia.isin({"ativo", "aposentado"}).all():
        erros.append("vigencia fora de ativo/aposentado")
    if (d.vigencia == "ativo").sum() > TETO:
        erros.append(f"mais de {TETO} indicadores ativos")
    if erros:
        raise SystemExit("; ".join(erros))
    return d


# ---------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--codigo-ibge", required=True)
    ap.add_argument("--edicao", required=True, help="ex.: 2026.1")
    ap.add_argument("--corte", required=True, help="data de corte AAAA-MM-DD; nenhum dado posterior entra")
    a = ap.parse_args()
    corte = date.fromisoformat(a.corte)
    dic = validar_dicionario()
    cat, reg = catalogo(), registro_ativos()
    for var in sorted(set(VAR_GRADE.values())):
        apurar_fim_grade(a.codigo_ibge, var)

    linhas = []
    for _, ind in dic.iterrows():
        if ind.id not in VALORES:
            raise SystemExit(f"indicador sem rotina de valor: {ind.id}")
        if ind.vigencia == "aposentado":
            # o domínio de situação (lote 121) não tem valor para indicador aposentado: regra a decidir antes do 1º caso
            raise SystemExit(f"{ind.id} aposentado: falta a regra de situação para indicador aposentado")
        crit = ind.criterio_do_ano_terminal
        var = VAR_GRADE.get(ind.id)
        if crit == "estacao_de_entrada" and FIM[var] is None:
            linhas.append({"id": ind.id, "valor": "", "situacao": "inexistente", "ativo": PROC[ind.id][1] or "sem_codigo",
                           "motivo_da_situacao": f"o recorte da grade nunca teve estação de entrada de {var} na célula ou nas oito "
                                                 "vizinhas em 80 % dos dias de um ano: não há ano terminal válido",
                           "raio_criterio_km": num(APURACAO[var]["raio_criterio_km"])})
            continue
        r = VALORES[ind.id]()
        if crit == "periodo_fixo":
            ano_t = int(ind.ultimo_ano_valido)
        elif crit == "data_de_corte":
            ano_t = corte.year
        else:
            ano_t = int(ANO[ind.id]())
        if ano_t > corte.year:
            raise SystemExit(f"{ind.id}: ano terminal {ano_t} depois do corte")
        tema, ativo, fig = PROC[ind.id]
        c = cat.get(tema, {})
        if tema and not c:
            raise SystemExit(f"tema sem linha no catálogo: {tema}")
        acesso = (c.get("data_acesso") or "")[:10]
        if acesso and date.fromisoformat(acesso) > corte:
            raise SystemExit(f"{ind.id}: acesso {acesso} depois do corte {corte}")
        x = reg.get(ativo, {})
        conferido = ("; ".join(v for v in (x.get("autorizacao", ""), f"selo {x['selo']}" if x.get("selo") else "sem selo") if v)
                     if x else "sem_registro")
        v = r["valor"]
        linhas.append({
            "id": ind.id,
            "valor": v if isinstance(v, str) else num(v),
            "situacao": r.get("situacao", "medido"),
            "motivo_da_situacao": r.get("motivo_da_situacao", ""),
            "fonte": ind.fonte_padrao,
            "acesso": acesso,
            "licenca": c.get("licenca", ""),
            "incerteza": r.get("incerteza", ""),
            "ativo": ativo or "sem_codigo",
            "conferido": conferido,
            "figura": fig,
            "observacao": r.get("observacao", ""),
            "ultimo_ano_valido": str(ano_t),
            "raio_criterio_km": num(APURACAO[var]["raio_criterio_km"]) if var else "",
            "distancia_estacao_entrada_km": num(APURACAO[var]["distancia_estacao_entrada_km_mediana_no_ano_terminal"]) if var else "",
        })
    f = pd.DataFrame(linhas, columns=CAMPOS_FICHA).fillna("")
    # travas da ficha
    if len(f) != len(dic) or list(f.id) != list(dic.id):
        raise SystemExit("a ficha precisa ter uma linha por indicador do dicionário, na mesma ordem")
    if not f.situacao.isin(set(SITUACOES)).all():
        raise SystemExit("situacao fora do domínio")
    if ((f.situacao != "medido") & (f.motivo_da_situacao == "")).any():
        raise SystemExit("situacao diferente de medido sem motivo")
    if ((f.situacao != "medido") & (f.valor != "")).any():
        raise SystemExit("valor preenchido com situacao diferente de medido (nada de sentinela)")
    capm = f.id.isin(dic.id[dic.dimensao == "capacidade"]) & (f.situacao == "medido")
    if not f.valor[capm].isin({"sim", "nao"}).all():
        raise SystemExit("indicador de capacidade medido precisa valer sim ou nao")

    PASTA.mkdir(parents=True, exist_ok=True)
    nome = f"ficha_{a.codigo_ibge}_{a.edicao.replace('.', '-')}"
    saida = PASTA / f"{nome}.csv"
    f.to_csv(saida, sep=";", index=False, encoding="utf-8-sig", lineterminator="\n")
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    est = f.situacao.value_counts().to_dict()
    meta = {
        "produto": saida.name, "codigo_ibge": a.codigo_ibge, "edicao": a.edicao, "data_corte": a.corte,
        "data_processamento_utc": agora, "script": "scripts/processamento/ficha_municipio.py",
        "transformacao_aplicada": "um registro por indicador do dicionário; valores lidos dos produtos do projeto e, nas tendências, "
                                  "recalculados sem arredondar e conferidos contra o produto registrado nas casas dele",
        "formato": "separador ;, UTF-8 com BOM, vírgula decimal; números sem arredondar (repr do float); vazio = não se aplica ao campo",
        "campos": {
            "valor": "valor do indicador na unidade de medida do dicionário; capacidade: sim/nao; vazio quando situacao != medido",
            "situacao": SITUACOES, "motivo_da_situacao": "obrigatório quando situacao não é medido",
            "fonte": "fonte padrão do dicionário", "acesso": "data de acesso registrada no catálogo de fontes",
            "licenca": "licença registrada no catálogo de fontes",
            "incerteza": "IC 95 % e p onde o método os produz, sem arredondar; vazio onde o método não produz incerteza",
            "ativo": "código no registro de ativos (config/paineis_ativos.csv); sem_codigo quando o insumo não tem registro",
            "conferido": "autorização e selo de conferência do ativo no registro; sem_registro quando não há código",
            "figura": "figura do livro que desenha o indicador, quando houver", "observacao": "ano de referência, contagens de apoio, ressalvas",
            "ultimo_ano_valido": "ano terminal da janela do indicador neste município, apurado do dado pelo critério do dicionário (lote 120)",
            "raio_criterio_km": "grade: distância do centro do recorte ao canto da vizinhança de 3 × 3 células, o raio máximo que o critério admite",
            "distancia_estacao_entrada_km": "grade: mediana, nos dias do ano terminal, da distância da estação de entrada mais próxima com valor",
        },
        "regras": {"capacidade": "valor sim/nao quando medido; instrumento verificado como inexistente vai como situacao inexistente; "
                                 "não levantado vai como nao_coletado (lote 121)",
                   "linhas": "nenhuma linha é apagada"},
        "apuracao_ano_terminal_grade": APURACAO,
        "distribuicao_estados": est, "linhas": len(f),
        "entradas": [{"arquivo": k, "sha256": v} for k, v in sorted(LIDOS.items())],
        "sha256": sha256(saida),
    }
    (PASTA / f"{nome}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    meta_d = {
        "produto": DIC.name, "escopo": "programa inteiro (todos os municípios); escrito à mão, não gerado",
        "data_processamento_utc": agora, "validado_por": "scripts/processamento/ficha_municipio.py",
        "regras": {"id": "DIM-00, estável e nunca reusado; acréscimo só por append",
                   "vigencia": "ativo | aposentado (indicador que sai é marcado, não apagado; até o lote 120 a coluna se chamava situacao)",
                   "situacao_na_ficha": SITUACOES,
                   "instancia": "só na capacidade: municipal | estadual | federal | binacional, onde verificável em documento; "
                                "nao_coletado onde não for; vazio nas demais dimensões",
                   "teto": f"{TETO} indicadores ativos", "tipo": "nucleo (calculável em qualquer município da região) | condicional (depende de instrumento que pode não existir)",
                   "janela": "série completa disponível, sem recorte de ponta, até o último ano em que a fonte alimentou o recorte "
                             "(lote 120); início fixo pelo programa onde declarado (clima 1961 e 1991; normal 1991–2020; censo 2022 "
                             "com 2010; saúde desde 2010; desastres na série inteira)",
                   "ultimo_ano_valido": "'apurado' (o ano sai do dado, por município, na coluna ultimo_ano_valido da ficha) ou o ano "
                                        "do período fixo",
                   "criterio_do_ano_terminal": CRITERIOS,
                   "unidades": "unidade_fenomeno, unidade_dado e unidade_decisao preenchidas só onde o livro declara; a_definir nas demais",
                   "capacidade": "indicadores sobre o instrumento; valor sim/nao quando medido; instrumento verificado como inexistente "
                                 "vai como situacao inexistente; não levantado, nao_coletado",
                   "normais_e_estatisticas_proprias": "normal publicada por terceiro com período declarado pela fonte: periodo_fixo; "
                                                      "estatística calculada pelo projeto: janela derivada (lote 121)"},
        "formato": "separador ;, UTF-8 com BOM, cabeçalho em snake_case",
        "indicadores": int(len(dic)), "por_tipo": dic.tipo.value_counts().to_dict(), "por_dimensao": dic.dimensao.value_counts().to_dict(),
        "sha256": sha256(DIC),
    }
    (PASTA / "dicionario_indicadores.json").write_text(json.dumps(meta_d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    log.info("ficha: %s (%d linhas; estados %s)", saida.relative_to(RAIZ), len(f), est)


if __name__ == "__main__":
    main()
