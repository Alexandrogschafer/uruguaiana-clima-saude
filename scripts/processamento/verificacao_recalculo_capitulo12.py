"""
Verificação por recálculo independente dos dois produtos do capítulo 12 (lote 106).

Critério do lote 106 (scripts/utils/conferencia.py): conta recalcular por caminho independente, cobrindo todas as
linhas e todas as colunas que o produto afirma. Este roteiro NÃO usa o código que gerou os produtos:

- nem scripts/utils/tendencia.py nem scipy: Mann-Kendall (com correção de empates) e declividade de Sen com IC 95 %
  escritos aqui a partir das definições (Kendall 1975; Sen 1968, eq. 2.6; Gilbert 1987, sec. 16.5), só com a
  biblioteca padrão (statistics.NormalDist para a normal);
- nem pandas: as entradas são lidas linha a linha com o módulo csv;
- outra entrada para a chuva: o total anual é somado aqui a partir do produto MENSAL
  (clima_br-dwgd_1961-2025_mensal.csv), e não lido do produto anual que o script do lote 103 usou. A soma é
  arredondada a 2 casas, a precisão em que o produto anual grava o total: com a soma sem arredondar, Sen e IC mudam
  até 0,005 mm/década (terceira casa; medido no lote 106), e o roteiro registra essa diferença à parte;
- as contagens anuais do SPI são refeitas mês a mês a partir do SPI mensal.

Compara cada célula de cada linha dos dois CSV (e os números que o .json da seca afirma: resumo e médias de período)
com o valor recalculado, arredondado como o produto arredonda. Sai com código 1 se qualquer célula divergir.

Uso:
    python scripts/processamento/verificacao_recalculo_capitulo12.py [--saida detalhe.csv]
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from statistics import NormalDist, median

RAIZ = Path(__file__).resolve().parents[2]
P = RAIZ / "data" / "processed"
ARQ_MENSAL = P / "clima_br-dwgd_1961-2025_mensal.csv"
ARQ_SPI = P / "spi_br-dwgd-merge_1961-2026_mensal.csv"
PROD_CHUVA = P / "clima_br-dwgd-tendencia-chuva-anual_1961-2024_anual.csv"
PROD_SECA = P / "clima_br-dwgd-tendencia-seca-spi_1962-2024_anual.csv"
FIM = 2024  # mesma regra de periodo_livro.py, digitada aqui de propósito: a verificação não importa o código verificado


# ------------------------------------------------------------------ estatística, das definições
def mk_sen(anos: list[int], v: list[float]) -> dict:
    n = len(v)
    s = 0
    for i in range(n - 1):
        for j in range(i + 1, n):
            d = v[j] - v[i]
            s += (d > 0) - (d < 0)
    grupos = defaultdict(int)
    for x in v:
        grupos[x] += 1
    var = (n * (n - 1) * (2 * n + 5) - sum(t * (t - 1) * (2 * t + 5) for t in grupos.values())) / 18.0
    z = (s - math.copysign(1, s)) / math.sqrt(var) if s != 0 and var > 0 else 0.0
    p = 2 * (1 - NormalDist().cdf(abs(z)))
    inclin = sorted((v[j] - v[i]) / (anos[j] - anos[i]) for i in range(n - 1) for j in range(i + 1, n))
    N = len(inclin)
    c = NormalDist().inv_cdf(0.975) * math.sqrt(var)  # Sen (1968) eq. 2.6: variância com empates de y (anos sem empate)
    m1 = round((N - c) / 2)  # posto (1 a N) do limite inferior
    m2 = round((N + c) / 2)  # limite superior = posto m2 + 1
    lo = inclin[max(m1, 1) - 1]
    hi = inclin[min(m2 + 1, N) - 1]
    return {"n_anos": n, "periodo": f"{anos[0]}-{anos[-1]}", "mk_S": s, "mk_z": z, "mk_p": p,
            "sen_por_decada": median(inclin) * 10, "ic95_inf": lo * 10, "ic95_sup": hi * 10}


def veredito(p: float, lo: float, hi: float) -> str:
    if p >= 0.05:
        return "não detectável"
    return "detectável, fraca" if (abs(lo) < 1e-12 or abs(hi) < 1e-12) else "detectável"


# ------------------------------------------------------------------ séries, linha a linha
def chuva_anual(recorte: str) -> dict[int, float]:
    soma, meses = defaultdict(float), defaultdict(int)
    with open(ARQ_MENSAL, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            x = r[f"pr_{recorte}"]
            if x != "":
                a = int(r["mes"][:4])
                soma[a] += float(x)
                meses[a] += 1
    return {a: soma[a] for a in soma if meses[a] == 12}


def spi_anual() -> dict[int, dict[int, dict]]:
    por = defaultdict(lambda: defaultdict(list))
    with open(ARQ_SPI, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["fonte"] != "br-dwgd" or r["spi"] == "":
                continue
            por[int(r["escala_meses"])][int(r["mes"][:4])].append(float(r["spi"]))
    out = {}
    for esc, anos in por.items():
        out[esc] = {a: {"n": len(xs), "le1": sum(x <= -1 for x in xs), "mod_excl": sum(-1.5 < x <= -1 for x in xs),
                        "le15": sum(x <= -1.5 for x in xs), "le2": sum(x <= -2 for x in xs), "min": min(xs)} for a, xs in anos.items()}
    return out


# ------------------------------------------------------------------ comparação célula a célula
CASAS = {"sen_por_decada": 3, "ic95_inf": 3, "ic95_sup": 3, "mk_z": 3, "mk_p": 4, "media_periodo_mm": 1, "media_por_ano": 2}


def comparar(produto: str, chave: str, coluna: str, no_produto: str, recalculado) -> dict:
    if coluna in CASAS:
        esperado = round(float(recalculado), CASAS[coluna]) + 0.0
        igual = abs(float(no_produto) - esperado) <= 0.5 * 10 ** -CASAS[coluna] + 1e-9
        rec_txt = f"{esperado:.{CASAS[coluna]}f}"
    else:
        rec_txt = str(recalculado)
        igual = str(no_produto) == rec_txt
    return {"produto": produto, "linha": chave, "coluna": coluna, "no_produto": no_produto, "recalculado": rec_txt, "igual": igual}


def verificar_chuva() -> list[dict]:
    out = []
    with open(PROD_CHUVA, newline="", encoding="utf-8") as f:
        linhas = list(csv.DictReader(f))
    series = {rec: chuva_anual(rec) for rec in ("pixel_urbano", "media_municipal")}
    for r in linhas:
        ini = int(r["periodo"][:4])
        s = series[r["recorte"]]
        anos = [a for a in range(ini, FIM + 1)]
        if any(a not in s for a in anos):
            raise ValueError(f"chuva {r['recorte']}: ano sem 12 meses na janela {ini}-{FIM}")
        v = [round(s[a], 2) for a in anos]  # precisão de gravação do total anual (2 casas)
        t = mk_sen(anos, v)
        bruto = mk_sen(anos, [s[a] for a in anos])
        out.append({"produto": "(sensibilidade à precisão da soma)", "linha": f"{r['recorte']} {r['periodo']}", "coluna": "max |Δ| Sen/IC sem arredondar",
                    "no_produto": "", "recalculado": f"{max(abs(bruto[k] - t[k]) for k in ('sen_por_decada', 'ic95_inf', 'ic95_sup')):.4f}", "igual": True})
        t["media_periodo_mm"] = sum(v) / len(v)
        t["veredito"] = veredito(t["mk_p"], t["ic95_inf"], t["ic95_sup"])
        t["serie"], t["unidade_declividade"] = "chuva anual", "mm/década"
        chave = f"{r['recorte']} {r['periodo']}"
        for col in r:
            if col in ("recorte", "recorte_rotulo"):
                continue  # identificam a linha
            out.append(comparar(PROD_CHUVA.name, chave, col, r[col], t[col]))
    return out


def verificar_seca() -> tuple[list[dict], dict]:
    out = []
    g = spi_anual()
    with open(PROD_SECA, newline="", encoding="utf-8") as f:
        linhas = list(csv.DictReader(f))
    calc = {}
    for r in linhas:
        esc, col, ini = int(r["escala_meses"]), r["coluna"], int(r["periodo"][:4])
        anos = list(range(ini, FIM + 1))
        if any(g[esc].get(a, {}).get("n") != 12 for a in anos):
            raise ValueError(f"SPI-{esc}: ano sem 12 meses na janela {ini}-{FIM}")
        v = [float(g[esc][a][col]) for a in anos]
        t = mk_sen(anos, v)
        t["media_por_ano"] = sum(v) / len(v)
        t["veredito"] = veredito(t["mk_p"], t["ic95_inf"], t["ic95_sup"])
        t["papel"] = "janela do livro" if ini == 1962 else "sensibilidade"
        t["unidade_declividade"] = "SPI/década" if col == "min" else "meses/década"
        t["escala_meses"], t["coluna"] = esc, col
        calc[(r["papel"], esc, col)] = t
        chave = f"{r['papel']} SPI-{esc} {col}"
        for c in r:
            if c == "variavel":
                continue  # rótulo de texto da coluna (identifica a linha)
            out.append(comparar(PROD_SECA.name, chave, c, r[c], t[c]))
    # o que o .json afirma em números: resumo e médias de período
    meta = json.loads(PROD_SECA.with_suffix(".json").read_text(encoding="utf-8"))
    livro = {k: v for k, v in calc.items() if k[0] == "janela do livro"}
    kmin = min(livro, key=lambda k: livro[k]["mk_p"])
    res = meta["resumo"]
    out.append(comparar(PROD_SECA.with_suffix(".json").name, "resumo", "menor_p", str(res["menor_p_janela_do_livro"]["p"]),
                        round(livro[kmin]["mk_p"], 4)))
    out.append(comparar(PROD_SECA.with_suffix(".json").name, "resumo", "escala_do_menor_p",
                        str(res["menor_p_janela_do_livro"]["escala_meses"]), kmin[1]))
    s12 = livro[("janela do livro", 12, "le15")]
    out.append(comparar(PROD_SECA.with_suffix(".json").name, "resumo", "spi12_severa_p", str(res["spi12_severa_ou_pior"]["p"]),
                        round(s12["mk_p"], 4)))
    out.append(comparar(PROD_SECA.with_suffix(".json").name, "resumo", "algum_p_abaixo_de_0_05", str(res["algum_p_abaixo_de_0_05"]),
                        any(t["mk_p"] < 0.05 for t in calc.values())))
    for m in meta["medias_de_periodo_spi12_severa_ou_pior"]:
        a0, a1 = (int(x) for x in m["janela"].split("-"))
        v = [g[12][a]["le15"] for a in range(a0, a1 + 1)]
        out.append(comparar(PROD_SECA.with_suffix(".json").name, f"média {m['janela']}", "media_por_ano", str(m["media_meses_por_ano"]),
                            sum(v) / len(v)))
        out.append(comparar(PROD_SECA.with_suffix(".json").name, f"média {m['janela']}", "meses_total", str(m["meses_severa_ou_pior_total"]), sum(v)))
    return out, {"linhas_csv": len(linhas)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--saida", type=Path, help="CSV com a comparação célula a célula")
    a = ap.parse_args()
    ch = verificar_chuva()
    se, info = verificar_seca()
    todas = ch + se
    if a.saida:
        with open(a.saida, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(todas[0]))
            w.writeheader()
            w.writerows(todas)
    for nome, lst in (("chuva", ch), ("seca", se)):
        dif = [x for x in lst if not x["igual"]]
        linhas = len({x["linha"] for x in lst if x["produto"].endswith(".csv")})
        colunas = sorted({x["coluna"] for x in lst if x["produto"].endswith(".csv")})
        print(f"{nome}: {len(lst)} células comparadas ({linhas} linhas do CSV; colunas {colunas}); divergentes: {len(dif)}")
        for x in dif:
            print("   DIVERGE", x)
    sys.exit(1 if any(not x["igual"] for x in todas) else 0)


if __name__ == "__main__":
    main()
