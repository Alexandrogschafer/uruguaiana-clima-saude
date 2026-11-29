"""
Chuva anual e seca (SPI) na janela congelada do livro, para o capítulo 12 (lote 103).

O capítulo 12 trazia dois resultados calculados em memória antes do congelamento do período do clima (lotes 90 a 92):
a tendência da chuva anual e as tendências de seca pelo SPI. Este script os refaz na janela correta e os grava como
produto (lacuna 2 do capítulo 12: "calor, focos e seca existem como cálculo e não como arquivo").

Método (o mesmo de tendencias_livro_consolidado.py, scripts/utils/tendencia.py): Mann-Kendall com correção de
empates e declividade de Sen com IC 95 %, SEM correção de autocorrelação. Janela pela regra única
(scripts/utils/periodo_livro.py): testes terminam em FIM_TESTE (2024); 2025 fica fora de todo teste.

1. Chuva anual, BR-DWGD v3.2.4, célula urbana e média municipal: 1961–2024 e 1991–2024; só anos com 12 meses.
2. Seca, SPI do projeto (BR-DWGD, chuva média municipal, calibração 1991–2020), escalas 3, 6 e 12 meses, cinco
   variáveis por ano (as mesmas do extrato 82): meses com SPI ≤ −1; meses com −1,5 < SPI ≤ −1; meses com SPI ≤ −1,5;
   meses com SPI ≤ −2; mínimo anual do SPI. Janela 1962–2024 (1961 sai: as escalas só se completam ao longo do ano;
   só anos com 12 meses de SPI) e, como sensibilidade, 1991–2024.
3. Médias de período da série "meses em seca severa ou pior, SPI-12" (descritivas, não são tendência).

Saídas (data/processed/, cada uma com .json irmão, gravadas por scripts/utils/conferencia.py):
  - clima_br-dwgd-tendencia-chuva-anual_1961-2024_anual.csv
  - clima_br-dwgd-tendencia-seca-spi_1962-2024_anual.csv

Uso:
    python scripts/processamento/clima_capitulo12_chuva_seca.py --codigo-ibge 4322400
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
import conferencia  # noqa: E402
from periodo_livro import FIM_TESTE, INICIO_LONGO, INICIO_RECENTE, MOTIVO_2025, REGRA  # noqa: E402
from tendencia import mann_kendall_sen  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("capitulo12_chuva_seca")

P = RAIZ / "data" / "processed"
SCRIPT = "scripts/processamento/clima_capitulo12_chuva_seca.py"
ARQ_ANUAL = P / "clima_br-dwgd_1961-2025_anual.csv"
ARQ_SPI = P / "spi_br-dwgd-merge_1961-2026_mensal.csv"
SAIDA_CHUVA = P / f"clima_br-dwgd-tendencia-chuva-anual_{INICIO_LONGO}-{FIM_TESTE}_anual.csv"
INICIO_SPI = INICIO_LONGO + 1  # 1961 sai: as escalas de 3, 6 e 12 meses só se completam ao longo do ano
SAIDA_SECA = P / f"clima_br-dwgd-tendencia-seca-spi_{INICIO_SPI}-{FIM_TESTE}_anual.csv"
RECORTES = {"pixel_urbano": "célula urbana (unidade)", "media_municipal": "média municipal (agregado)"}
VARIAVEIS_SPI = [  # (coluna, nome, unidade da declividade)
    ("le1", "meses em seca moderada ou pior (SPI ≤ −1)", "meses/década"),
    ("mod_excl", "meses em seca moderada exclusiva (−1,5 < SPI ≤ −1)", "meses/década"),
    ("le15", "meses em seca severa ou pior (SPI ≤ −1,5)", "meses/década"),
    ("le2", "meses em seca extrema (SPI ≤ −2)", "meses/década"),
    ("min", "mínimo anual do SPI (severidade do pior mês)", "SPI/década"),
]
# janelas das médias descritivas citadas no capítulo 12 (a última termina em FIM_TESTE, não mais em 2025)
JANELAS_MEDIA = [(1961, 1990), (1991, 2020), (2011, FIM_TESTE)]


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def veredito(p, lo, hi) -> str:
    """Mesma regra do consolidado do livro: p < 0,05; 'fraca' se um limite do IC encosta em zero."""
    if p is None or pd.isna(p):
        return "não testada"
    if p >= 0.05:
        return "não detectável"
    return "detectável, fraca" if (abs(lo) < 1e-12 or abs(hi) < 1e-12) else "detectável"


def teste(y: pd.Series) -> dict:
    r = mann_kendall_sen(y, por=10)
    sen, lo, hi = r["sen_por_10_anos"], r["sen_ic95_inf_por_10_anos"], r["sen_ic95_sup_por_10_anos"]
    return {"periodo": f"{r['ano_inicio']}-{r['ano_fim']}", "n_anos": r["n_anos"], "sen_por_decada": sen,
            "ic95_inf": lo, "ic95_sup": hi, "mk_S": r["mk_S"], "mk_z": r["mk_z"], "mk_p": r["mk_p"],
            "veredito": veredito(r["mk_p"], lo, hi)}


def chuva() -> pd.DataFrame:
    a = pd.read_csv(ARQ_ANUAL).set_index("ano")
    linhas = []
    for rec, rotulo in RECORTES.items():
        completos = a.index[a[f"n_meses_pr_{rec}"] == 12]
        for ini in (INICIO_LONGO, INICIO_RECENTE):
            anos = [x for x in range(ini, FIM_TESTE + 1)]
            faltam = sorted(set(anos) - set(completos))
            if faltam:  # ano sem os 12 meses não entra calado no teste
                raise ValueError(f"chuva {rec}: anos sem 12 meses na janela {ini}-{FIM_TESTE}: {faltam}")
            y = a.loc[ini:FIM_TESTE, f"pr_total_mm_{rec}"]
            linhas.append({"serie": "chuva anual", "recorte": rec, "recorte_rotulo": rotulo, "unidade_declividade": "mm/década",
                           "media_periodo_mm": round(float(y.mean()), 1), **teste(y)})
    return pd.DataFrame(linhas)


def spi_anual() -> dict[int, pd.DataFrame]:
    s = pd.read_csv(ARQ_SPI, parse_dates=["mes"])
    s = s[s["fonte"] == "br-dwgd"]
    out = {}
    for esc in (3, 6, 12):
        x = s[s["escala_meses"] == esc].set_index("mes")["spi"]
        ano = x.index.year
        g = pd.DataFrame({"n_meses_spi": x.notna().groupby(ano).sum(),
                          "le1": (x <= -1).groupby(ano).sum(), "mod_excl": ((x <= -1) & (x > -1.5)).groupby(ano).sum(),
                          "le15": (x <= -1.5).groupby(ano).sum(), "le2": (x <= -2).groupby(ano).sum(), "min": x.groupby(ano).min()})
        out[esc] = g
    return out


def seca(g: dict[int, pd.DataFrame]) -> pd.DataFrame:
    linhas = []
    for ini, papel in ((INICIO_SPI, "janela do livro"), (INICIO_RECENTE, "sensibilidade")):
        for esc, t in g.items():
            anos = t.index[(t.index >= ini) & (t.index <= FIM_TESTE)]
            incompletos = [int(x) for x in anos if t.at[x, "n_meses_spi"] != 12]
            if incompletos:
                raise ValueError(f"SPI-{esc}: anos sem 12 meses de SPI na janela {ini}-{FIM_TESTE}: {incompletos}")
            for col, nome, un in VARIAVEIS_SPI:
                y = t.loc[anos, col].astype(float)
                linhas.append({"papel": papel, "escala_meses": esc, "variavel": nome, "coluna": col, "unidade_declividade": un,
                               "media_por_ano": round(float(y.mean()), 2), **teste(y)})
    return pd.DataFrame(linhas)


def medias_periodo(g: dict[int, pd.DataFrame]) -> list[dict]:
    """Meses em seca severa ou pior por ano, SPI-12, nas três janelas do capítulo; 1961 com e sem o ano incompleto."""
    t = g[12]
    out = []
    for ini, fim in JANELAS_MEDIA + [(INICIO_SPI, 1990), (2011, 2025)]:
        y = t.loc[ini:fim, "le15"].astype(float)
        nota = ""
        if ini == 1961:
            nota = (f"1961 entra com {int(t.at[1961, 'n_meses_spi'])} mês(es) de SPI-12 (a escala só se completa em dezembro); "
                    "é a janela como o capítulo a rotula")
        elif (ini, fim) == (INICIO_SPI, 1990):
            nota = "variante sem 1961 (o ano incompleto), para comparação"
        elif fim == 2025:
            nota = "reprodução do valor que o capítulo cita hoje (2025 está fora da regra; não usar)"
        out.append({"janela": f"{ini}-{fim}", "anos": int(len(y)), "meses_severa_ou_pior_total": int(y.sum()),
                    "media_meses_por_ano": round(float(y.mean()), 2), "nota": nota})
    return out


def meta_base() -> dict:
    return {"codigo_ibge": ARGS.codigo_ibge, "script": SCRIPT, "status": conferencia.STATUS_PENDENTE, "ligado_ao_portal": False,
            "metodo": "Mann-Kendall com correção de empates; declividade de Sen com IC 95 % (scipy.stats.theilslopes); "
                      "sem correção de autocorrelação: o teste supõe anos independentes (scripts/utils/tendencia.py)",
            "veredito": "detectável se p < 0,05; 'detectável, fraca' se p < 0,05 com limite do IC em 0; senão 'não detectável'",
            "regra_do_periodo": REGRA, "ano_fora_do_teste": {"ano": FIM_TESTE + 1, "motivo": MOTIVO_2025},
            "lote": "103 (capítulo 12, lacuna 2: o cálculo passa a existir como arquivo)"}


def main() -> None:
    global ARGS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--codigo-ibge", default="4322400")
    ARGS = ap.parse_args()
    for f in (ARQ_ANUAL, ARQ_SPI):
        if not f.exists():
            raise FileNotFoundError(f"{f} ausente")

    ch = chuva()
    r = conferencia.gravar_produto(SAIDA_CHUVA, lambda p: ch.to_csv(p, index=False), {
        **meta_base(), "descricao": "tendência da chuva anual (BR-DWGD v3.2.4), célula urbana e média municipal, nas janelas do livro",
        "fonte": "BR-DWGD v3.2.4 (Xavier et al., 2022), CC BY 4.0", "entrada": {"arquivo": str(ARQ_ANUAL.relative_to(RAIZ)), "sha256": sha256(ARQ_ANUAL)},
        "janelas": [f"{INICIO_LONGO}-{FIM_TESTE}", f"{INICIO_RECENTE}-{FIM_TESTE}"],
        "transformacao": "soma anual já calculada no produto anual (só anos com 12 meses); teste por recorte e janela",
        "colunas": {"sen_por_decada": "declividade de Sen, mm por década", "ic95_inf/ic95_sup": "IC 95 % da declividade",
                    "mk_p": "p bilateral do Mann-Kendall", "n_anos": "anos no teste", "media_periodo_mm": "chuva anual média na janela"}})
    log.info("chuva: %s (%s)", SAIDA_CHUVA.name, r)

    g = spi_anual()
    sc = seca(g)
    med = medias_periodo(g)
    livro = sc[sc["papel"] == "janela do livro"]
    i_min = livro["mk_p"].idxmin()
    sev12 = livro[(livro["escala_meses"] == 12) & (livro["coluna"] == "le15")].iloc[0]
    meta_spi = json.loads(ARQ_SPI.with_suffix(".json").read_text(encoding="utf-8"))
    r = conferencia.gravar_produto(SAIDA_SECA, lambda p: sc.to_csv(p, index=False), {
        **meta_base(), "descricao": "tendências de seca pelo SPI do projeto: 3 escalas × 5 variáveis, janela 1962–2024 (e 1991–2024 como sensibilidade)",
        "fonte": "SPI do projeto (McKee et al., 1993) sobre a chuva média municipal do BR-DWGD v3.2.4 (Xavier et al., 2022), CC BY 4.0",
        "entrada": {"arquivo": str(ARQ_SPI.relative_to(RAIZ)), "sha256": sha256(ARQ_SPI), "fonte_no_arquivo": "br-dwgd",
                    "calibracao": meta_spi["fontes"]["br-dwgd"]["calibracao"], "metodo_spi": meta_spi.get("metodo")},
        "janela": f"{INICIO_SPI}-{FIM_TESTE}", "sensibilidade": f"{INICIO_RECENTE}-{FIM_TESTE}",
        "por_que_1962": "1961 sai: as janelas de 3, 6 e 12 meses só se completam em março, junho e dezembro de 1961",
        "variaveis": {c: n for c, n, _ in VARIAVEIS_SPI},
        "resumo": {"menor_p_janela_do_livro": {"p": float(livro.at[i_min, "mk_p"]), "escala_meses": int(livro.at[i_min, "escala_meses"]),
                                               "variavel": livro.at[i_min, "variavel"]},
                   "spi12_severa_ou_pior": {"p": float(sev12["mk_p"]), "sen_por_decada": float(sev12["sen_por_decada"]),
                                            "ic95": [float(sev12["ic95_inf"]), float(sev12["ic95_sup"])], "n_anos": int(sev12["n_anos"])},
                   "algum_p_abaixo_de_0_05": bool((sc["mk_p"] < 0.05).any())},
        "medias_de_periodo_spi12_severa_ou_pior": med,
        "nota_sen_zero": "Sen igual a zero vem da maioria de anos com zero meses em seca, não de ausência de cálculo",
        "limite": "o SPI mede só falta de chuva; sem evapotranspiração (SPEI), seca puxada pelo calor não entra"})
    log.info("seca: %s (%s)", SAIDA_SECA.name, r)
    print(json.dumps({"chuva": ch.to_dict("records"), "menor_p": float(livro.at[i_min, "mk_p"]), "medias": med}, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
