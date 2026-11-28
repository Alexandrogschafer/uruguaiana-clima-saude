"""
Chuva e seca até o ano terminal da CHUVA, apurado do dado (lote 122, decisão do responsável: janela por variável).

A regra única do lote 91 cortava 2025 de todas as séries da grade porque a entrada de temperatura (A809, a 10,4 km,
na célula vizinha) falha a partir de 18/08/2025. Para a chuva a regra é falsa: há pluviômetro de entrada DENTRO do
pixel urbano, com valor até 31/12/2025. Aqui as séries de chuva e de seca vão até o último ano com estação de
entrada de chuva (scripts/utils/janela_por_variavel.py; em Uruguaiana, 2025).

Os produtos de 1961–2024 / 1962–2024 (clima_capitulo12_chuva_seca.py e tendencias_livro_consolidado.py) NÃO são
apagados: são a procedência dos números hoje impressos e das figuras congeladas até o lote 121.

Método (o mesmo do resto do livro, scripts/utils/tendencia.py): Mann-Kendall com correção de empates e declividade
de Sen com IC 95 %, ao nível de 5 %, sem correção de autocorrelação. Valores gravados com precisão plena (sem o
arredondamento interno de tendencia.py): o arredondamento é de quem escreve.

1. Chuva anual, BR-DWGD v3.2.4, pixel urbano e média municipal: 1961–fim e 1991–fim; só anos com 12 meses.
2. Seca, SPI do projeto (BR-DWGD, média municipal, calibração 1991–2020), escalas 3, 6 e 12, cinco variáveis:
   1962–fim (1961 sai: as escalas só se completam ao longo do ano) e 1991–fim como sensibilidade; médias de período
   dos meses em seca severa ou pior (SPI-12).
3. Chuva extrema, BR-DWGD diário (produto de extremos): Rx1day, dias com chuva ≥ 30 e ≥ 50 mm e maior sequência
   seca (chuva < 1 mm), pixel urbano e média municipal, 1961–fim e 1991–fim.

Saídas (data/processed/, .json irmão por scripts/utils/conferencia.py):
  - clima_br-dwgd-tendencia-chuva-anual_1961-<fim>_anual.csv
  - clima_br-dwgd-tendencia-seca-spi_1962-<fim>_anual.csv
  - clima_br-dwgd-tendencia-chuva-extrema_1961-<fim>_anual.csv

Uso:
    python scripts/processamento/clima_chuva_seca_janela_por_variavel.py --codigo-ibge 4322400
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import logging
import sys
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
import conferencia  # noqa: E402
import janela_por_variavel as JV  # noqa: E402
import tendencia  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("chuva_seca_janela_por_variavel")

P = RAIZ / "data" / "processed"
SCRIPT = "scripts/processamento/clima_chuva_seca_janela_por_variavel.py"
ARQ_ANUAL = P / "clima_br-dwgd_1961-2025_anual.csv"
ARQ_SPI = P / "spi_br-dwgd-merge_1961-2026_mensal.csv"
ARQ_EXT = P / "clima_br-dwgd-extremos_1961-2025_anual.csv"
INICIO_LONGO, INICIO_RECENTE, INICIO_SPI = 1961, 1991, 1962
RECORTES = {"pixel_urbano": "célula urbana (unidade)", "media_municipal": "média municipal (agregado)"}
VARIAVEIS_SPI = [
    ("le1", "meses em seca moderada ou pior (SPI ≤ −1)", "meses/década"),
    ("mod_excl", "meses em seca moderada exclusiva (−1,5 < SPI ≤ −1)", "meses/década"),
    ("le15", "meses em seca severa ou pior (SPI ≤ −1,5)", "meses/década"),
    ("le2", "meses em seca extrema (SPI ≤ −2)", "meses/década"),
    ("min", "mínimo anual do SPI (severidade do pior mês)", "SPI/década"),
]
EXTREMOS_CHUVA = [
    ("rx1day", "maior chuva em um dia (Rx1day)", "mm/década"),
    ("dias_pr_ge30", "dias com chuva ≥ 30 mm", "dias/década"),
    ("dias_pr_ge50", "dias com chuva ≥ 50 mm", "dias/década"),
    ("cdd", "maior sequência seca (chuva < 1 mm)", "dias/década"),
]


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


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


def veredito(p, lo, hi) -> str:
    if p is None or pd.isna(p):
        return "não testada"
    if p >= 0.05:
        return "não detectável"
    return "detectável, fraca" if (abs(lo) < 1e-12 or abs(hi) < 1e-12) else "detectável"


def teste(y: pd.Series) -> dict:
    with sem_arredondar():
        r = tendencia.mann_kendall_sen(y.astype(float), por=10)
    sen, lo, hi = (float(r[k]) for k in ("sen_por_10_anos", "sen_ic95_inf_por_10_anos", "sen_ic95_sup_por_10_anos"))
    return {"periodo": f"{r['ano_inicio']}-{r['ano_fim']}", "n_anos": r["n_anos"], "sen_por_decada": sen, "ic95_inf": lo,
            "ic95_sup": hi, "mk_S": int(r["mk_S"]), "mk_z": float(r["mk_z"]), "mk_p": float(r["mk_p"]),
            "veredito": veredito(float(r["mk_p"]), lo, hi)}


def chuva(fim: int) -> pd.DataFrame:
    a = pd.read_csv(ARQ_ANUAL).set_index("ano")
    linhas = []
    for rec, rotulo in RECORTES.items():
        completos = set(a.index[a[f"n_meses_pr_{rec}"] == 12])
        for ini in (INICIO_LONGO, INICIO_RECENTE):
            faltam = sorted(set(range(ini, fim + 1)) - completos)
            if faltam:
                raise ValueError(f"chuva {rec}: anos sem 12 meses na janela {ini}-{fim}: {faltam}")
            y = a.loc[ini:fim, f"pr_total_mm_{rec}"]
            linhas.append({"serie": "chuva anual", "recorte": rec, "recorte_rotulo": rotulo, "unidade_declividade": "mm/década",
                           "media_periodo_mm": float(y.mean()), **teste(y)})
    return pd.DataFrame(linhas)


def spi_anual() -> dict[int, pd.DataFrame]:
    s = pd.read_csv(ARQ_SPI, parse_dates=["mes"])
    s = s[s["fonte"] == "br-dwgd"]
    out = {}
    for esc in (3, 6, 12):
        x = s[s["escala_meses"] == esc].set_index("mes")["spi"]
        ano = x.index.year
        out[esc] = pd.DataFrame({"n_meses_spi": x.notna().groupby(ano).sum(),
                                 "le1": (x <= -1).groupby(ano).sum(), "mod_excl": ((x <= -1) & (x > -1.5)).groupby(ano).sum(),
                                 "le15": (x <= -1.5).groupby(ano).sum(), "le2": (x <= -2).groupby(ano).sum(),
                                 "min": x.groupby(ano).min()})
    return out


def seca(g: dict[int, pd.DataFrame], fim: int) -> pd.DataFrame:
    linhas = []
    for ini, papel in ((INICIO_SPI, "janela por variável"), (INICIO_RECENTE, "sensibilidade")):
        for esc, t in g.items():
            anos = t.index[(t.index >= ini) & (t.index <= fim)]
            incompletos = [int(x) for x in anos if t.at[x, "n_meses_spi"] != 12]
            if incompletos:
                raise ValueError(f"SPI-{esc}: anos sem 12 meses de SPI na janela {ini}-{fim}: {incompletos}")
            for col, nome, un in VARIAVEIS_SPI:
                y = t.loc[anos, col].astype(float)
                linhas.append({"papel": papel, "escala_meses": esc, "variavel": nome, "coluna": col, "unidade_declividade": un,
                               "media_por_ano": float(y.mean()), **teste(y)})
    return pd.DataFrame(linhas)


def medias_periodo(g: dict[int, pd.DataFrame], fim: int) -> list[dict]:
    t = g[12]
    out = []
    for ini, fim_j in ((INICIO_SPI, 1990), (1991, 2020), (2011, fim)):
        y = t.loc[ini:fim_j, "le15"].astype(float)
        out.append({"janela": f"{ini}-{fim_j}", "anos": int(len(y)), "meses_severa_ou_pior_total": int(y.sum()),
                    "media_meses_por_ano": float(y.mean())})
    return out


def extremos(fim: int) -> pd.DataFrame:
    e = pd.read_csv(ARQ_EXT).set_index("ano")
    linhas = []
    for rec, rotulo in RECORTES.items():
        for col, nome, un in EXTREMOS_CHUVA:
            for ini in (INICIO_LONGO, INICIO_RECENTE):
                y = e.loc[ini:fim, f"{col}_{rec}"]
                if y.isna().any() or int(y.index.max()) != fim:
                    raise ValueError(f"{col}_{rec}: série incompleta na janela {ini}-{fim}")
                linhas.append({"grupo": "chuva extrema", "serie": nome, "coluna": col, "recorte": rec, "recorte_rotulo": rotulo,
                               "unidade_declividade": un, "media_periodo": float(y.mean()), **teste(y)})
    return pd.DataFrame(linhas)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--codigo-ibge", default="4322400")
    a = ap.parse_args()
    for f in (ARQ_ANUAL, ARQ_SPI, ARQ_EXT):
        if not f.exists():
            raise FileNotFoundError(f"{f} ausente")
    apur = JV.apurar(a.codigo_ibge, "pr")
    fim = apur["ultimo_ano_valido"]
    if fim is None:
        raise SystemExit("o pixel urbano nunca teve estação de entrada de chuva: não há janela de chuva a gravar")
    apur_meta = {k: v for k, v in apur.items() if k != "fracao_de_dias_alimentados_por_ano"}
    apur_meta["fracao_de_dias_alimentados"] = {k: v for k, v in apur["fracao_de_dias_alimentados_por_ano"].items()
                                               if int(k) >= fim - 4}
    base = {"codigo_ibge": a.codigo_ibge, "script": SCRIPT, "status": conferencia.STATUS_PENDENTE, "ligado_ao_portal": False,
            "metodo": "Mann-Kendall com correção de empates; declividade de Sen com IC 95 % (scipy.stats.theilslopes); "
                      "sem correção de autocorrelação: o teste supõe anos independentes (scripts/utils/tendencia.py); "
                      "valores com precisão plena, sem o arredondamento interno da função",
            "veredito": "detectável se p < 0,05; 'detectável, fraca' se p < 0,05 com limite do IC em 0; senão 'não detectável'",
            "regra_do_periodo": {"regra": "janela por variável (lote 122, decisão do responsável), substitui a regra única do lote 91",
                                 "variavel": "chuva (pr)", "ano_terminal": fim, "declaracao": JV.declaracao(a.codigo_ibge, "pr"),
                                 "apuracao": apur_meta},
            "substitui_para_a_janela_por_variavel": "produto homônimo terminado em 2024 (mantido, procedência dos números impressos "
                                                    "até o lote 121)",
            "lote": "122"}

    ch = chuva(fim)
    s_ch = P / f"clima_br-dwgd-tendencia-chuva-anual_{INICIO_LONGO}-{fim}_anual.csv"
    r = conferencia.gravar_produto(s_ch, lambda p: ch.to_csv(p, index=False), {
        **base, "descricao": f"tendência da chuva anual (BR-DWGD v3.2.4), pixel urbano e média municipal, {INICIO_LONGO}–{fim} e {INICIO_RECENTE}–{fim}",
        "fonte": "BR-DWGD v3.2.4 (Xavier et al., 2022), CC BY 4.0",
        "entrada": {"arquivo": str(ARQ_ANUAL.relative_to(RAIZ)), "sha256": sha256(ARQ_ANUAL)},
        "janelas": [f"{INICIO_LONGO}-{fim}", f"{INICIO_RECENTE}-{fim}"],
        "colunas": {"sen_por_decada": "declividade de Sen, mm por década", "ic95_inf/ic95_sup": "IC 95 % da declividade",
                    "mk_p": "p bilateral do Mann-Kendall", "n_anos": "anos no teste", "media_periodo_mm": "chuva anual média na janela"}})
    log.info("chuva: %s (%s)", s_ch.name, r)

    g = spi_anual()
    sc = seca(g, fim)
    med = medias_periodo(g, fim)
    livro = sc[sc["papel"] == "janela por variável"]
    i_min = livro["mk_p"].idxmin()
    sev12 = livro[(livro["escala_meses"] == 12) & (livro["coluna"] == "le15")].iloc[0]
    s_sc = P / f"clima_br-dwgd-tendencia-seca-spi_{INICIO_SPI}-{fim}_anual.csv"
    meta_spi = json.loads(ARQ_SPI.with_suffix(".json").read_text(encoding="utf-8"))
    r = conferencia.gravar_produto(s_sc, lambda p: sc.to_csv(p, index=False), {
        **base, "descricao": f"tendências de seca pelo SPI do projeto: 3 escalas × 5 variáveis, {INICIO_SPI}–{fim} (e {INICIO_RECENTE}–{fim} como sensibilidade)",
        "fonte": "SPI do projeto (McKee et al., 1993) sobre a chuva média municipal do BR-DWGD v3.2.4 (Xavier et al., 2022), CC BY 4.0",
        "entrada": {"arquivo": str(ARQ_SPI.relative_to(RAIZ)), "sha256": sha256(ARQ_SPI), "fonte_no_arquivo": "br-dwgd",
                    "calibracao": meta_spi["fontes"]["br-dwgd"]["calibracao"]},
        "janela": f"{INICIO_SPI}-{fim}", "sensibilidade": f"{INICIO_RECENTE}-{fim}",
        "por_que_1962": "1961 sai: as janelas de 3, 6 e 12 meses só se completam em março, junho e dezembro de 1961",
        "variaveis": {c: n for c, n, _ in VARIAVEIS_SPI},
        "resumo": {"menor_p": {"p": float(livro.at[i_min, "mk_p"]), "escala_meses": int(livro.at[i_min, "escala_meses"]),
                               "variavel": livro.at[i_min, "variavel"]},
                   "spi12_severa_ou_pior": {"p": float(sev12["mk_p"]), "sen_por_decada": float(sev12["sen_por_decada"]),
                                            "ic95": [float(sev12["ic95_inf"]), float(sev12["ic95_sup"])], "n_anos": int(sev12["n_anos"])},
                   "algum_p_abaixo_de_0_05": bool((sc["mk_p"] < 0.05).any())},
        "medias_de_periodo_spi12_severa_ou_pior": med,
        "nota_sen_zero": "Sen igual a zero vem da maioria de anos com zero meses em seca, não de ausência de cálculo",
        "limite": "o SPI mede só falta de chuva; sem evapotranspiração (SPEI), seca puxada pelo calor não entra"})
    log.info("seca: %s (%s)", s_sc.name, r)

    ex = extremos(fim)
    s_ex = P / f"clima_br-dwgd-tendencia-chuva-extrema_{INICIO_LONGO}-{fim}_anual.csv"
    r = conferencia.gravar_produto(s_ex, lambda p: ex.to_csv(p, index=False), {
        **base, "descricao": f"tendências de chuva extrema (Rx1day, dias ≥ 30 e ≥ 50 mm, maior sequência seca), pixel urbano e média municipal, {INICIO_LONGO}–{fim} e {INICIO_RECENTE}–{fim}",
        "fonte": "BR-DWGD v3.2.4 diário (Xavier et al., 2022), CC BY 4.0, via produto de extremos do projeto",
        "entrada": {"arquivo": str(ARQ_EXT.relative_to(RAIZ)), "sha256": sha256(ARQ_EXT)},
        "janelas": [f"{INICIO_LONGO}-{fim}", f"{INICIO_RECENTE}-{fim}"]})
    log.info("chuva extrema: %s (%s)", s_ex.name, r)
    print(json.dumps({"ano_terminal_chuva": fim, "chuva": ch.to_dict("records"),
                      "spi12_severa": {k: sev12[k] for k in ("periodo", "sen_por_decada", "ic95_inf", "ic95_sup", "mk_p")},
                      "menor_p_spi": float(livro.at[i_min, "mk_p"]), "medias": med}, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
