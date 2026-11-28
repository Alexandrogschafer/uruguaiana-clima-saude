"""
Gráficos do livro, no padrão de scripts/figuras_livro/estilo.py.

Cada função gera uma figura (PNG 300 dpi + PDF) a partir de um produto já
existente no repositório e devolve os metadados da linha do CSV de controle.
Nada é baixado. Quando falta o produto, a função levanta Pendente com o
motivo, e o item vai para a lista de pendentes, sem figura.

Origem dos dados: todos os gráficos leem produtos de data/processed/ (rodada
A19: as tabelas municipais antes lidas de data/raw foram levadas para
data/processed por scripts/processamento/tabelas_municipais_livro.py, e a
série de DEC/FEC passou a ser gerada por
scripts/processamento/energia_continuidade_municipal.py). Os mapas
(mapas_livro.py) leem as camadas que config/paineis_ativos.csv registra.
Nenhum arquivo do portal ou dos painéis é alterado.

Nenhuma figura usa ponto de endereço nem camada bloqueada. Camada dependente
de conferência só entra por decisão registrada: a 9.4 (item renumerado em 2026-11-28, era 9.2; rodada A35) usa a série
de água por satélite (IN19, IN23, IN32, IN33, "depende de conferência no QGIS")
na versão corrigida; a 5.2 (PD03), a 5.4 (PD07) e as duas versões da 9.3
(item renumerado em 2026-11-28, era 9.4; IN10) entram na rodada A37, por pedido do responsável, com a situação
"depende de conferência" declarada. A coluna ativos_registro do CSV de controle diz quais
ativos do registro cada figura usa e a situação de cada um.

Uso:
    python scripts/figuras_livro/figuras_livro.py --saida <pasta> [--so fig_2-1 ...]
"""

from __future__ import annotations

import argparse
import calendar
import csv
import functools
import json
import logging
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.dates as mdates
from matplotlib.patches import Patch
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter, MultipleLocator

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))
import estilo as E  # noqa: E402
from tendencia import mann_kendall_sen  # noqa: E402
import mapas_livro as M  # noqa: E402

RAIZ = E.RAIZ
P = RAIZ / "data" / "processed"
R = RAIZ / "data" / "raw"
PN = RAIZ / "data" / "paineis"
C = E.CORES

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("figuras_livro")

FONTE_DWGD = "BR-DWGD v3.2.4 (Xavier et al., 2022), célula da área urbana"
FONTE_NORMAIS = "INMET, Normais Climatológicas, estação 83927"


class Pendente(Exception):
    """Falta produto para gerar a figura."""


def rel(p: Path) -> str:
    return str(p.relative_to(RAIZ))


def rotulo_direito(ax, x, y, texto, cor, dy=0.0, **kw):
    ax.annotate(texto, (x, y), xytext=(4, dy), textcoords="offset points", va="center", ha="left",
                fontsize=E.TAM_TEXTO - 0.5, color=cor, **kw)


def afastar(valores: list[float], gap: float) -> list[float]:
    """Afasta posições de rótulos para não sobrepor (mantém a ordem)."""
    ordem = np.argsort(valores)
    pos = np.array(valores, dtype=float)
    for k in range(1, len(ordem)):
        i, j = ordem[k], ordem[k - 1]
        if pos[i] - pos[j] < gap:
            pos[i] = pos[j] + gap
    return list(pos)


def eixo_anos(ax, passo=10, menor=None):
    ax.xaxis.set_major_locator(MultipleLocator(passo))
    if menor:
        ax.xaxis.set_minor_locator(MultipleLocator(menor))


# ---------------------------------------------------------------- capítulo 2
def dwgd_mensal() -> pd.DataFrame:
    d = pd.read_csv(P / "clima_br-dwgd_1961-2025_mensal.csv", parse_dates=["mes"])
    d["ano"], d["m"] = d["mes"].dt.year, d["mes"].dt.month
    return d


def normais() -> pd.DataFrame:
    return pd.read_csv(P / "clima_inmet-normais_1961-2020_mensal.csv")


MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def fig_2_1(saida):
    d = dwgd_mensal()
    q = d.groupby("m")["pr_pixel_urbano"].quantile([0.1, 0.25, 0.5, 0.75, 0.9]).unstack()
    n = normais()
    n91 = n[(n.periodo == "1991-2020") & (n.variavel == "precipitacao_mm") & (n.mes != "ano")].set_index("mes")["valor"]
    fig, ax = E.nova_figura(9)
    x = np.arange(1, 13)
    ax.vlines(x, q[0.1], q[0.9], color=C["contexto"], lw=1.0, zorder=2)
    ax.bar(x, q[0.75] - q[0.25], bottom=q[0.25], width=0.45, color=C["fundo_suave"], edgecolor=C["primaria"],
           lw=0.6, zorder=3)
    ax.scatter(x, q[0.5], marker="o", s=14, color=C["primaria"], zorder=4)
    ax.scatter(x, n91.reindex(MESES).values, marker="D", s=13, facecolor="white", edgecolor=C["laranja"], lw=1.0, zorder=5)
    ax.set_xticks(x, MESES)
    ax.set_ylabel("Chuva no mês (mm)")
    ax.set_ylim(0, None)
    ax.grid(axis="x", visible=False)
    leg = [Line2D([], [], marker="o", ls="", color=C["primaria"], label="mediana 1961–2025"),
           Patch(facecolor=C["fundo_suave"], edgecolor=C["primaria"], lw=0.6, label="metade central dos anos (P25–P75)"),
           Line2D([], [], color=C["contexto"], lw=1.0, label="8 em cada 10 anos (P10–P90)"),
           Line2D([], [], marker="D", ls="", markerfacecolor="white", markeredgecolor=C["laranja"], label="normal 1991–2020 (INMET)")]
    ax.legend(handles=leg, loc="upper center", ncol=2, bbox_to_anchor=(0.5, 1.02))
    ax.set_ylim(0, q[0.9].max() * 1.28)
    E.rodape(fig, f"Fonte: {FONTE_DWGD}, 1961–2025; {FONTE_NORMAIS}.")
    return fig, {"produto": [P / "clima_br-dwgd_1961-2025_mensal.csv", P / "clima_inmet-normais_1961-2020_mensal.csv"],
                 "fonte": "Xavier, Scanlon, King e Alves (2022), BR-DWGD v3.2.4; INMET, Normais Climatológicas do Brasil 1991–2020",
                 "ativos": "CA19 (livre); CA20 (livre)"}


def fig_2_2(saida):
    d = dwgd_mensal()
    a = d.groupby("ano")["pr_pixel_urbano"].sum()
    n = normais()
    na = n[(n.variavel == "precipitacao_mm") & (n.mes == "ano")].set_index("periodo")["valor"]
    fig, ax = E.nova_figura(9)
    ax.bar(a.index, a.values, width=0.75, color=C["contexto"], zorder=2)
    estilos = {"1961-1990": ("-", C["tinta"]), "1981-2010": ("--", C["primaria"]), "1991-2020": (":", C["laranja"])}
    ys = afastar(list(na.values), 90)  # 90 mm: com a Plus Jakarta, 75 mm deixava os rótulos colados (rodada A23)
    for (per, v), yl in zip(na.items(), ys):
        i, f = map(int, per.split("-"))
        ls, cor = estilos[per]
        ax.hlines(v, i - 0.4, f + 0.4, color=cor, lw=1.6, ls=ls, zorder=3)
    for (per, v), yl in zip(sorted(na.items(), key=lambda t: t[1]), sorted(ys)):
        ls, cor = estilos[per]
        ax.annotate(f"normal {per.replace('-', '–')}: {E.milhar(round(v))} mm", (2025.6, v), xytext=(2026.2, yl),
                    textcoords="data", va="center", fontsize=E.TAM_TEXTO - 0.5, color=cor,
                    arrowprops=dict(arrowstyle="-", color=cor, lw=0.5))
    ax.set_xlim(1959.5, 2042)
    ax.set_xticks(range(1960, 2030, 10))
    ax.set_ylabel("Chuva no ano (mm)")
    ax.yaxis.set_major_formatter(FuncFormatter(E.milhar))
    ax.spines["bottom"].set_bounds(1959.5, 2025.5)
    ax.annotate("barras: total anual, BR-DWGD", (1961, a.max() * 1.02), fontsize=E.TAM_TEXTO - 0.5, color=C["tinta2"])
    E.rodape(fig, f"Fonte: {FONTE_DWGD}, 1961–2025; normais: {FONTE_NORMAIS}.")
    return fig, {"produto": [P / "clima_br-dwgd_1961-2025_mensal.csv", P / "clima_inmet-normais_1961-2020_mensal.csv"],
                 "fonte": "Xavier et al. (2022), BR-DWGD v3.2.4; INMET, Normais Climatológicas 1961–1990, 1981–2010 e 1991–2020",
                 "ativos": "CA19 (livre); CA20 (livre)"}


def fig_2_3(saida):
    # Rodada A69: (a) normal 1991–2020 da 83927 (como antes); (b) Tmax e Tmin médias anuais do pixel urbano do BR-DWGD,
    # 1961–2025, com a reta de Sen só onde Mann-Kendall dá p < 0,05. Nenhuma "temperatura média" do BR-DWGD é desenhada:
    # a grade não tem média compensada (decisão A69), e o painel (a) é o único com média.
    from scipy import stats
    n = normais()
    n = n[(n.periodo == "1991-2020") & (n.mes != "ano")]
    arq_a = P / "clima_br-dwgd_1961-2025_anual.csv"
    arq_t = P / "clima_br-dwgd-tendencia_1961-2025_anual.csv"
    for arq in (arq_a, arq_t):
        if not arq.exists():
            raise Pendente(f"{rel(arq)} ausente: rode scripts/processamento/clima_capitulo2_series.py")
    an = pd.read_csv(arq_a).set_index("ano")
    tend = pd.read_csv(arq_t)
    tend = tend[tend.recorte == "pixel_urbano"].set_index(["variavel", "janela"])
    fig, (a1, a2) = E.nova_figura(12, 2, 1, height_ratios=[1, 1.05], rodape_cm=1.15)
    x = np.arange(1, 13)
    series = [("temp_max_c", "máxima média", C["laranja"], "^", "-"), ("temp_media_c", "média", C["tinta"], "o", "--"),
              ("temp_min_c", "mínima média", C["primaria"], "v", ":")]
    for var, nome, cor, mk, ls in series:
        y = n[n.variavel == var].set_index("mes")["valor"].reindex(MESES).values
        a1.plot(x, y, color=cor, marker=mk, ls=ls)
        rotulo_direito(a1, 12.1, y[-1], nome, cor)
    a1.set_xticks(x, MESES)
    a1.set_xlim(0.6, 13.6)
    a1.spines["bottom"].set_bounds(0.6, 12.4)
    a1.set_ylabel("Normal 1991–2020\n(°C)")
    a1.grid(axis="x", visible=False)
    # (b) séries anuais; reta de Sen nas janelas com p < 0,05
    retas = {}
    for var, col, nome, cor, mk in (("tmax_media", "tmax_media_pixel_urbano", "Tmax média anual", C["laranja"], "^"),
                                    ("tmin_media", "tmin_media_pixel_urbano", "Tmin média anual", C["primaria"], "v")):
        y = an[col]
        a2.plot(y.index, y.values, color=cor, marker=mk, markersize=2.0, lw=0.9)
        rotulo_direito(a2, 2026, y.iloc[-1], nome, cor)
        for janela, ls in (("1961-2025", "-"), ("1991-2025", "--")):
            t = tend.loc[(var, janela)]
            if t.p >= 0.05:
                continue
            i, f = map(int, janela.split("-"))
            yy = y.loc[i:f]
            ts = stats.theilslopes(yy.values, yy.index.values)
            if abs(ts.slope * 10 - t.sen_por_decada) > 0.001:
                raise ValueError(f"Sen da figura difere do produto de tendência ({var}, {janela})")
            xs = np.array([i, f])
            a2.plot(xs, ts.intercept + ts.slope * xs, color=C["tinta"], lw=1.1, ls=ls, zorder=4)
            retas[f"{var} {janela}"] = {"sen_c_por_decada": float(t.sen_por_decada), "p": float(t.p),
                                        "ic95": [float(t.ic95_inf), float(t.ic95_sup)]}
            yl = ts.intercept + ts.slope * f
            p_txt = "p < 0,001" if t.p < 0.001 else f"p = {E.num(t.p, 3)}"
            a2.annotate(f"{E.num(t.sen_por_decada, 2).replace('-', '−')} °C/década ({janela.replace('-', '–')}; {p_txt})",
                        (f, yl), xytext=(-2, 8 if ls == "-" else 16), textcoords="offset points", ha="right",
                        fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"])
    a2.set_xlim(1959.5, 2033)
    a2.set_ylim(12.5, 29.5)
    a2.spines["bottom"].set_bounds(1959.5, 2025.5)
    a2.set_xticks(range(1960, 2030, 10))
    a2.set_ylabel("BR-DWGD, pixel\nurbano (°C)")
    for ax, letra in ((a1, "a"), (a2, "b")):
        ax.text(-0.1, 1.0, f"({letra})", transform=ax.transAxes, ha="left", va="bottom", fontsize=E.TAM_TEXTO,
                fontweight="bold", color=C["tinta"])
    sem = [f"{v} {j}" for v, j in (("Tmin", "1961–2025"), ("Tmin", "1991–2025"))]
    E.rodape(fig, f"Fonte: (a) {FONTE_NORMAIS}, normal 1991–2020; (b) {FONTE_DWGD}, 1961–2025.\n"
                  "Retas: declividade de Sen onde Mann-Kendall dá p < 0,05 (linha cheia 1961–2025, tracejada 1991–2025; "
                  "sem correção de autocorrelação).\nTmin sem tendência significativa nas duas janelas.")
    return fig, {"produto": [P / "clima_inmet-normais_1961-2020_mensal.csv", arq_a, arq_t],
                 "fonte": "INMET, Normais Climatológicas do Brasil 1991–2020, estação 83927; Xavier et al. (2022), BR-DWGD v3.2.4; "
                          "teste de Mann-Kendall e estimador de Sen (1968)",
                 "ativos": "CA20 (livre); CA19 (livre)",
                 "registro": {"figura": "2.3", "rodada": "A69",
                              "paineis": {"a": "normal 1991–2020 da estação 83927: máxima média, média compensada e mínima média, por mês",
                                          "b": "Tmax e Tmin médias anuais do pixel urbano do BR-DWGD, 1961–2025, com reta de Sen onde p < 0,05"},
                              "retas_desenhadas": retas, "sem_reta": sem,
                              "ressalva": "o painel (b) não traz temperatura média: o BR-DWGD não tem média compensada"}}


def fig_2_4(saida):
    # Rodada A69: figura agrupada sobre o estado da rede (uma figura, numeração e legenda únicas):
    # (a) entradas de Tmax do BR-DWGD na célula que CONTÉM A A809 (centro −57,05 / −29,85; não é o pixel urbano);
    # (b) cobertura mensal das 8 automáticas do INMET, 2024–2026; (c) cobertura por década do pluviômetro 02957001.
    from matplotlib.colors import ListedColormap, BoundaryNorm
    arq_a = P / "clima_br-dwgd-estacoes-entrada-tmax_2006-2025_anual.csv"
    arq_b = P / "clima_inmet-estacoes-cobertura-consolidada_2024-2026_mensal.csv"
    arq_c = P / "precipitacao_ana-pluviometros_cobertura-decada.csv"
    arq_e = P / "clima_inmet-estacoes_2024-2026_pontual.csv"
    for arq in (arq_a, arq_b, arq_c, arq_e):
        if not arq.exists():
            raise Pendente(f"{rel(arq)} ausente")
    meta_a = json.loads(arq_a.with_suffix(".json").read_text(encoding="utf-8"))
    lon_c, lat_c = meta_a["celula_centro_lonlat"]
    d = pd.read_csv(arq_a)
    cob = pd.read_csv(arq_b)
    est = pd.read_csv(arq_e).sort_values("distancia_km")
    dec = pd.read_csv(arq_c, dtype={"codigo": str})
    dec = dec[dec.codigo == "02957001"]
    fig, ax = E.nova_figura(15, mosaico=[["a1"], ["a2"], ["b"], ["c"]], height_ratios=[0.8, 0.8, 2.3, 1.1],
                            rodape_cm=1.15)
    a1, a2, b, c = ax["a1"], ax["a2"], ax["b"], ax["c"]
    # (a) estações de entrada e distância à mais próxima
    err = [d.n_estacoes_celula_median - d.n_estacoes_celula_min, d.n_estacoes_celula_max - d.n_estacoes_celula_median]
    a1.bar(d.ano, d.n_estacoes_celula_median, width=0.6, color=C["primaria"], zorder=2, label="mediana dos dias do ano")
    a1.errorbar(d.ano, d.n_estacoes_celula_median, yerr=err, fmt="none", ecolor=C["tinta"], elinewidth=0.7, capsize=1.4,
                zorder=3, label="menor e maior valor do ano")
    a1.set_ylabel("Estações\nna célula (n)")
    a1.set_yticks([0, 1, 2])
    a1.set_ylim(0, 3.5)
    a1.legend(loc="upper left", ncol=2, fontsize=E.TAM_TEXTO - 1.5, bbox_to_anchor=(0.0, 1.08))
    a1.tick_params(labelbottom=False)
    a2.plot(d.ano, d.dist_km_mais_proxima_median, color=C["primaria"], marker="o", markersize=2.2, label="mediana dos dias do ano")
    a2.plot(d.ano, d.dist_km_mais_proxima_max, color=C["laranja"], marker="^", markersize=2.2, ls="--", label="pior dia do ano")
    a2.set_yscale("log")
    a2.set_yticks([3, 10, 30, 100, 300])
    a2.yaxis.set_major_formatter(FuncFormatter(E.milhar))
    a2.set_ylabel("Mais próxima\n(km)")
    a2.legend(loc="center left", ncol=1, fontsize=E.TAM_TEXTO - 1.5, bbox_to_anchor=(0.13, 0.55), labelspacing=0.25)
    for axx in (a1, a2):
        axx.set_xlim(2005.4, 2025.6)
        axx.grid(axis="x", visible=False)
    a2.set_xticks(range(2006, 2026, 2))
    # (b) cobertura mensal: classes de leitura imediata; cor e hachura juntas (cor nunca sozinha)
    meses = sorted(cob.mes.unique())
    ordem = list(est.codigo)
    nomes = {r.codigo: f"{r.codigo} {r.nome.title().replace('Quarai', 'Quaraí').replace('Macambara', 'Maçambará').replace('Sao ', 'São ').replace(' Do ', ' do ')}"
             for r in est.itertuples()}
    cob["frac"] = cob[["dias_tmax_valida", "dias_prec_valida"]].max(axis=1) / cob.dias_no_mes
    def classe(r):
        if not r.instalada:
            return 0
        if r.sem_nenhum_dado:
            return 1
        if r.frac == 0:
            return 2
        return 3 if r.frac < 0.8 else 4
    cob["classe"] = cob.apply(classe, axis=1)
    m = cob.pivot(index="codigo", columns="mes", values="classe").reindex(index=ordem, columns=meses)
    cores = ["#ffffff", C["laranja"], C["amarelo"], "#8DBFD2", C["primaria"]]
    rot_cl = ["não instalada", "sem nenhum dado", "só dado parcial (nenhum dia com 20 h)", "dias válidos em menos de 80 % do mês",
              "dias válidos em 80 % do mês ou mais"]
    b.imshow(m.values, aspect="auto", cmap=ListedColormap(cores), norm=BoundaryNorm(np.arange(-0.5, 5.5), 5),
             interpolation="nearest", zorder=1)
    for (i, j), v in np.ndenumerate(m.values):
        if v == 0:
            b.add_patch(plt_rect((j - 0.5, i - 0.5), ec=C["base"], hatch=None))
        elif v == 1:
            b.add_patch(plt_rect((j - 0.5, i - 0.5), ec="white", hatch="////"))
        elif v == 2:
            b.add_patch(plt_rect((j - 0.5, i - 0.5), ec="white", hatch="...."))
    b.set_yticks(range(len(ordem)), [nomes[c_] for c_ in ordem], fontsize=E.TAM_TEXTO - 1)
    xt = [k for k, mm in enumerate(meses) if mm.endswith(("-01", "-07"))]
    b.set_xticks(xt, [f"{'jan' if meses[k].endswith('-01') else 'jul'}/{meses[k][2:4]}" for k in xt], fontsize=E.TAM_TEXTO - 1)
    b.set_xticks(range(len(meses)), minor=True)
    b.tick_params(axis="x", which="minor", length=1.5)
    b.grid(False)
    for s_ in b.spines.values():
        s_.set_visible(False)
    v0, v1 = meses.index("2025-12"), meses.index("2026-03")
    b.add_patch(plt_rect((v0 - 0.5, -0.5), w=v1 - v0 + 1, h=len(ordem), ec=C["tinta"], fc="none", lw=1.1, z=5))
    b.annotate("verão 2025/26", ((v0 + v1) / 2, -0.6), ha="center", va="bottom", fontsize=E.TAM_TEXTO - 1, color=C["tinta"],
               annotation_clip=False)
    leg = [Patch(facecolor=cr, edgecolor=C["base"] if k == 0 else "white", hatch={1: "////", 2: "...."}.get(k), label=rot)
           for k, (cr, rot) in enumerate(zip(cores, rot_cl))]
    b.legend(handles=leg, loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=E.TAM_TEXTO - 1.5, frameon=False,
             handlelength=1.3, borderaxespad=0)
    # (c) pluviômetro 02957001 por década
    xs = dec.decada.astype(int)
    c.bar(xs, dec.pct_meses_completos_sobre_120, width=7, color=C["primaria"], zorder=2)
    for xx, v in zip(xs, dec.pct_meses_completos_sobre_120):
        c.annotate(f"{E.num(v, 0)} %", (xx, v), xytext=(0, 2), textcoords="offset points", ha="center",
                   fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"])
    c.set_ylim(0, 118)
    c.set_yticks([0, 50, 100])
    c.set_ylabel("Meses completos\n(% da década)")
    c.set_xticks(xs, [f"{x}s" for x in xs], fontsize=E.TAM_TEXTO - 1)
    c.grid(axis="x", visible=False)
    c.text(1.01, 0.5, "pluviômetro ANA 02957001,\n1912–1998, dado bruto;\n1910s começa em fev/1912",
           transform=c.transAxes, ha="left", va="center", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta2"])
    for axx, letra in ((a1, "a"), (b, "b"), (c, "c")):
        axx.text(-0.135, 1.0, f"({letra})", transform=axx.transAxes, ha="left", va="bottom", fontsize=E.TAM_TEXTO,
                 fontweight="bold", color=C["tinta"])
    E.rodape(fig, f"Fontes: (a) estações de entrada de Tmax do BR-DWGD v3.2.4 (Xavier et al., 2022), célula de 0,1° que contém a "
                  f"estação A809 (centro {E.num(lon_c, 2).replace('-', '−')} / {E.num(lat_c, 2).replace('-', '−')}),\n"
                  "2006–2025; em 2025, a A809 entra até 17/08. (b) INMET, automáticas a até 150 km do centro do município, arquivos "
                  "horários do portal\n(2026 publicado em 05/11/2026); dia válido com 20 h ou mais. (c) ANA, HidroWeb, estação 02957001; "
                  "mês completo = todos os dias com valor.")
    verao = cob[(cob.mes >= "2025-12") & (cob.mes <= "2026-03")].pivot(index="codigo", columns="mes", values="situacao")
    return fig, {"produto": [arq_a, arq_b, arq_c],
                 "fonte": "Xavier et al. (2022), BR-DWGD v3.2.4, dados observados de entrada (Tmax), célula que contém a A809; "
                          "INMET, portal de dados históricos, estações automáticas; ANA, HidroWeb, estação 02957001",
                 "ativos": "CA19 (livre); INMET e ANA sem linha no registro",
                 "registro": {"figura": "2.4", "rodada": "A69", "substitui_arquivo": "fig_2-4_estacoes-de-entrada",
                              "paineis": {"a": f"entradas de Tmax do BR-DWGD na célula que contém a A809 (centro {lon_c} / {lat_c}) "
                                               "e distância à mais próxima, 2006–2025",
                                          "b": "cobertura mensal das 8 estações automáticas do INMET, 2024-01 a 2026-10",
                                          "c": "meses completos por década do pluviômetro ANA 02957001, 1910–1990"},
                              "classes_painel_b": dict(enumerate(rot_cl)),
                              "verao_2025_26": verao.reindex(ordem).to_dict(orient="index")}}


def plt_rect(xy, w=1.0, h=1.0, ec="white", fc="none", hatch=None, lw=0.4, z=3):
    from matplotlib.patches import Rectangle
    return Rectangle(xy, w, h, facecolor=fc, edgecolor=ec, hatch=hatch, lw=lw, zorder=z)


# ---------------------------------------------------------------- capítulo 3
def fig_3_3(saida):
    r = pd.read_csv(P / "rio_regua_1940-2026_anual.csv")
    r = r[~r["ano_parcial_ou_lacuna"]]  # só anos completos; exclui 2026 (cheia em curso)
    n = len(r)
    s = r.sort_values("maxima_cm", ascending=False).reset_index(drop=True)
    s["tr"] = (n + 1) / (s.index + 1)  # posição de plotagem de Weibull
    arq_sgb = P / "cotas-inundacao_sgb_atual_cota-tempo-retorno.csv"
    sgb = pd.read_csv(arq_sgb).sort_values("cota_cm")
    fig, ax = E.nova_figura(9)
    ax.scatter(s.tr, s.maxima_cm, s=11, color=C["primaria"], marker="o", zorder=3,
               label=f"máxima anual observada ({int(r.ano.min())}–{int(r.ano.max())}, {n} anos completos)")
    ax.scatter(sgb.tr_anos, sgb.cota_cm, s=34, marker="s", facecolor="white", edgecolor=C["laranja"], lw=1.3, zorder=4,
               label="cotas mapeadas pelo SGB")
    # cotas baixas: rótulo na área vazia abaixo da curva, com linha de chamada; altas: acima, à esquerda
    destino_baixas = {833: (10, 640), 952: (10, 740)}
    for _, g in sgb.iterrows():
        txt = f"{E.milhar(g.cota_cm)} cm · {E.num(g.tr_anos)} anos (SGB)"
        if int(g.cota_cm) in destino_baixas:
            ax.annotate(txt, (g.tr_anos, g.cota_cm), xytext=destino_baixas[int(g.cota_cm)], textcoords="data",
                        fontsize=E.TAM_TEXTO - 0.5, color=C["laranja"], va="center", ha="left",
                        arrowprops=dict(arrowstyle="-", color=C["laranja"], lw=0.6, shrinkA=0, shrinkB=4))
        else:
            ax.annotate(txt, (g.tr_anos, g.cota_cm), xytext=(-7, 7), textcoords="offset points",
                        fontsize=E.TAM_TEXTO - 0.5, color=C["laranja"], va="bottom", ha="right",
                        bbox=dict(boxstyle="square,pad=0.1", facecolor="white", edgecolor="none"), zorder=5)
    ax.set_xscale("log")
    ax.set_xticks([1, 2, 5, 10, 20, 50, 100])
    ax.xaxis.set_major_formatter(FuncFormatter(E.milhar))
    ax.set_xlabel("Tempo de retorno (anos, escala logarítmica)")
    ax.set_ylabel("Cota na régua (cm)")
    ax.yaxis.set_major_formatter(FuncFormatter(E.milhar))
    ax.grid(axis="x", visible=True, which="major")
    ax.legend(loc="upper left")
    E.rodape(fig, "Fonte: ANA, estação 77150000 (máximas anuais; tempo de retorno empírico de Weibull); SGB (2023), cotas por tempo de retorno.")
    return fig, {"produto": [P / "rio_regua_1940-2026_anual.csv", arq_sgb],
                 "fonte": "ANA, HidroWeb, estação fluviométrica 77150000; SGB (2023), manchas de inundação de Uruguaiana (cotas e tempos de retorno)",
                 "ativos": "IN04 (livre); IN01 (livre, só os atributos cota e TR)"}



# ---------------------------------------------------------------- capítulo 3 e 12: máximas anuais da régua
CORTE_2026 = "31/10/2026"  # rótulo do ano parcial; a máxima de 2026 (16/10) não muda com o corte


def regua_anual() -> pd.DataFrame:
    r = pd.read_csv(P / "rio_regua_1940-2026_anual.csv")
    r["ano_parcial_ou_lacuna"] = r["ano_parcial_ou_lacuna"].astype(str).str.lower() == "true"
    return r


def barras_maximas(ax, r, cor_cheia=None, cor_barra=None):
    """Barras das máximas anuais: ano completo cheio, lacuna pontilhada, ano corrente hachurado."""
    ult = int(r.ano.max())
    ok = r[~r.ano_parcial_ou_lacuna]
    lac = r[r.ano_parcial_ou_lacuna & (r.ano != ult)]
    cor = r[r.ano == ult]
    cb = cor_barra or C["primaria"]
    ax.bar(ok.ano, ok.maxima_cm, width=0.75, color=cb, zorder=2)
    ax.bar(lac.ano, lac.maxima_cm, width=0.75, facecolor="white", edgecolor=cb, hatch="....", lw=0.5, zorder=2)
    ax.bar(cor.ano, cor.maxima_cm, width=0.75, facecolor="white", edgecolor=cor_cheia or C["laranja"], hatch="////", lw=0.8, zorder=3)
    ax.axhline(850, color=C["destaque"], ls="--", lw=0.9, zorder=4)
    ax.set_ylabel("Máxima anual na régua (cm)")
    ax.yaxis.set_major_formatter(FuncFormatter(E.milhar))
    ax.set_xlim(1938, 2029)
    return ok, lac, cor


def fig_3_2(saida):
    r = regua_anual()
    fig, ax = E.nova_figura(9)
    ok, lac, cor = barras_maximas(ax, r)
    c = cor.iloc[0]
    d = pd.to_datetime(c.maxima_data)
    ax.annotate(f"{int(c.ano)}, até {CORTE_2026}:\ncheia de outubro, {E.milhar(round(c.maxima_cm))} cm em {d:%d/%m}",
                (c.ano, c.maxima_cm), xytext=(2028.5, r.maxima_cm.max() * 1.13), textcoords="data", ha="right", va="center",
                fontsize=E.TAM_TEXTO - 1.5, color=C["laranja"], zorder=6,
                bbox=dict(boxstyle="square,pad=0.15", facecolor="white", edgecolor="none"),
                arrowprops=dict(arrowstyle="-", color=C["laranja"], lw=0.6))
    mx = r.loc[r.maxima_cm.idxmax()]
    ax.annotate(f"{int(mx.ano)}: {E.milhar(round(mx.maxima_cm))} cm", (mx.ano, mx.maxima_cm), xytext=(0, 3),
                textcoords="offset points", ha="center", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"])
    acima = int((ok.maxima_cm > 850).sum())
    leg = [Patch(color=C["primaria"], label=f"ano completo ({acima} de {len(ok)} passaram de 850 cm)"),
           Patch(facecolor="white", edgecolor=C["primaria"], hatch="....", lw=0.5, label="ano com menos de 80 % dos dias"),
           Patch(facecolor="white", edgecolor=C["laranja"], hatch="////", lw=0.8, label=f"{int(c.ano)}: parcial, até {CORTE_2026}"),
           Line2D([], [], color=C["destaque"], ls="--", lw=0.9, label="850 cm: a água começa a entrar na cidade")]
    ax.legend(handles=leg, loc="upper left", bbox_to_anchor=(0, 0.93), fontsize=E.TAM_TEXTO - 1.5)
    ax.set_ylim(0, r.maxima_cm.max() * 1.22)
    eixo_anos(ax)
    E.rodape(fig, "Fonte: ANA, estação 77150000: maior leitura das 7h/17h (série histórica; 2015 com dado bruto) e telemetria de 15 min em 2026.")
    return fig, {"produto": [P / "rio_regua_1940-2026_anual.csv"],
                 "fonte": "ANA, HidroWeb e telemetria, estação fluviométrica 77150000 (Uruguaiana)",
                 "ativos": "IN04 (livre); máximas derivadas da régua diária, não do arquivo de IN06"}


def fig_12_2(saida):
    r = regua_anual()
    t = pd.read_csv(P / "rio_tendencia-regua_1940-2026_anual.csv")
    t = t[(t.variavel == "maxima_cm") & (t.cenario == "todos_os_anos")].set_index("periodo")
    fig, ax = E.nova_figura(10, rodape_cm=0.95)
    barras_maximas(ax, r, cor_barra=C["base"])
    estilos = {"1940-2026": (C["tinta"], "-", C["contexto"], 0.30), "1991-2026": (C["laranja"], "--", C["laranja"], 0.15)}
    textos = []
    for per, (cor, ls, cor_ic, alfa) in estilos.items():
        a0, a1 = map(int, per.split("-"))
        sub = r[(r.ano >= a0) & (r.ano <= a1)].dropna(subset=["maxima_cm"])
        lin = t.loc[per]
        b, lo, hi = lin.sen_por_10_anos / 10, lin.sen_ic95_inf_por_10_anos / 10, lin.sen_ic95_sup_por_10_anos / 10
        xm, ym = np.median(sub.ano), np.median(sub.maxima_cm)
        x = np.array([a0, a1])
        ax.fill_between(x, ym + lo * (x - xm), ym + hi * (x - xm), color=cor_ic, alpha=alfa, lw=0, zorder=4)
        ax.plot(x, ym + b * (x - xm), color=cor, ls=ls, lw=1.6, zorder=5)
        sig = lin.mk_p < 0.05
        textos.append((per, cor, ls, b, lo, hi, lin.mk_p, sig, ax, x, ym + b * (x - xm)))
    for per, cor, ls, b, lo, hi, p, sig, _ax, x, y in textos:
        rot = (f"{per.replace('-', '–')}: {'+' if b >= 0 else ''}{E.num(10 * b)} cm/década, "
               f"p = {E.num(p, 3)} — {'tendência significativa' if sig else 'sem tendência significativa'}")
        ax.annotate(rot, (x[-1], y[-1]), xytext=(-4, 26 if per.startswith("1940") else -30), textcoords="offset points",
                    ha="right", fontsize=E.TAM_TEXTO - 1.5, color=cor, fontweight="bold" if sig else "normal",
                    bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor=cor, lw=0.5),
                    arrowprops=dict(arrowstyle="-", color=cor, lw=0.5), zorder=8)
    leg = [Line2D([], [], color=C["tinta"], lw=1.6, label="reta de Sen, 1940–2026 (faixa: IC 95 %)"),
           Line2D([], [], color=C["laranja"], lw=1.6, ls="--", label="reta de Sen, 1991–2026 (faixa: IC 95 %)"),
           Patch(facecolor="white", edgecolor=C["laranja"], hatch="////", lw=0.8, label=f"2026 parcial, até {CORTE_2026}"),
           Line2D([], [], color=C["destaque"], ls="--", lw=0.9, label="850 cm: a água começa a entrar na cidade")]
    ax.legend(handles=leg, loc="upper left", fontsize=E.TAM_TEXTO - 1.5, ncol=1)
    ax.set_ylim(0, r.maxima_cm.max() * 1.3)
    eixo_anos(ax)
    l1, l2 = t.loc["1940-2026"], t.loc["1991-2026"]
    E.rodape(fig, "Fonte: ANA, estação 77150000. Mann-Kendall (correção de empates, sem correção de autocorrelação) e declividade de Sen, cm por década:\n"
                  f"1940–2026 ({int(l1.n_anos)} anos): +{E.num(l1.sen_por_10_anos)} (IC 95 %: {E.num(l1.sen_ic95_inf_por_10_anos)} a "
                  f"{E.num(l1.sen_ic95_sup_por_10_anos)}), p = {E.num(l1.mk_p, 3)}; "
                  f"1991–2026 ({int(l2.n_anos)} anos): +{E.num(l2.sen_por_10_anos)} (IC 95 %: {E.num(l2.sen_ic95_inf_por_10_anos)} a "
                  f"{E.num(l2.sen_ic95_sup_por_10_anos)}), p = {E.num(l2.mk_p, 3)}.".replace(": -", ": −"))
    return fig, {"produto": [P / "rio_regua_1940-2026_anual.csv", P / "rio_tendencia-regua_1940-2026_anual.csv"],
                 "fonte": "ANA, estação fluviométrica 77150000; teste de Mann-Kendall e estimador de Sen (1968)",
                 "ativos": "IN04 (livre); máximas derivadas da régua diária, não do arquivo de IN06"}


# ---------------------------------------------------------------- capítulo 4
def mapbiomas() -> pd.DataFrame:
    return pd.read_csv(P / "uso-solo_mapbiomas_serie-temporal_area-por-classe.csv")


def fig_4_2(saida):
    u = mapbiomas()
    w = u.pivot_table(index="ano", columns="classe_nome_pt", values="area_km2", aggfunc="sum").fillna(0)
    principais = ["Formação Campestre", "Mosaico de Usos", "Arroz", "Outras Lavouras Temporárias",
                  "Rio, Lago e Oceano", "Formação Florestal"]
    demais = [c for c in w.columns if c not in principais]
    fig, axs = E.nova_figura(10, 2, 3, sharex=True)
    for ax, cl in zip(axs.flat, principais):
        y = w[cl]
        ax.plot(w.index, y, color=C["primaria"], marker="o")
        ax.set_title(cl, loc="left", fontsize=E.TAM_TEXTO, color=C["tinta"], pad=2)
        ax.set_ylim(0, y.max() * 1.25)
        ax.yaxis.set_major_formatter(FuncFormatter(E.milhar))
        for xx, off, ha in ((w.index[0], (0, 5), "center"), (w.index[-1], (5, 0), "left")):
            ax.annotate(E.milhar(round(y[xx])), (xx, y[xx]), xytext=off, textcoords="offset points", ha=ha,
                        va="bottom" if ha == "center" else "center", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta2"])
        ax.set_xticks([1985, 2000, 2015])
        ax.set_xlim(1981, 2033)
        ax.spines["bottom"].set_bounds(1981, 2026)
    for ax in axs[:, 0]:
        ax.set_ylabel("Área (km²)")
    d24 = w.loc[2024, demais].sum()
    E.rodape(fig, f"Fonte: MapBiomas, Coleção 10 (anos 1985 a 2020 de 5 em 5, e 2024). Demais classes somam {E.milhar(round(d24))} km² em 2024.")
    return fig, {"produto": [P / "uso-solo_mapbiomas_serie-temporal_area-por-classe.csv"],
                 "fonte": "Projeto MapBiomas, Coleção 10 da série anual de mapas de cobertura e uso da terra do Brasil",
                 "ativos": "CA08 (livre)"}


def fig_4_3(saida):
    u = mapbiomas()
    y = u[u.class_id == 24].set_index("ano")["area_km2"]
    fig, ax = E.nova_figura(9)
    ax.plot(y.index, y.values, color=C["primaria"], marker="o")
    for xx, v in y.items():
        ax.annotate(E.num(v), (xx, v), xytext=(0, 5), textcoords="offset points", ha="center",
                    fontsize=E.TAM_TEXTO - 1, color=C["tinta"])
    ax.set_ylim(0, y.max() * 1.2)
    ax.set_ylabel("Área urbanizada (km²)")
    ax.set_xticks(list(y.index))
    ax.annotate(f"+{E.num(100 * (y.iloc[-1] / y.iloc[0] - 1), 0)} % de {y.index[0]} a {y.index[-1]}", (y.index[0], y.max() * 1.1),
                fontsize=E.TAM_TEXTO - 0.5, color=C["tinta2"])
    E.rodape(fig, "Fonte: MapBiomas, Coleção 10, classe Área Urbanizada, município inteiro.")
    return fig, {"produto": [P / "uso-solo_mapbiomas_serie-temporal_area-por-classe.csv"],
                 "fonte": "Projeto MapBiomas, Coleção 10, classe Área Urbanizada",
                 "ativos": "CA08 (livre)"}


# ---------------------------------------------------------------- capítulo 6
def fig_6_1(saida):
    arq = P / "economia-vab-por-atividade_ibge-sidra5938_2002-2023_anual.csv"
    w = pd.read_csv(arq).set_index("ano")
    vs = {"vab_servicos_pct": ("serviços (exceto adm. pública)", C["primaria"], "o", "-"),
          "vab_administracao_publica_pct": ("administração pública", C["tinta"], "s", "--"),
          "vab_agropecuaria_pct": ("agropecuária", C["laranja"], "^", "-"),
          "vab_industria_pct": ("indústria", C["amarelo"], "D", ":")}
    w = w[list(vs)].dropna(how="all")
    fig, ax = E.nova_figura(9)
    fins = []
    for v, (nome, cor, mk, ls) in vs.items():
        y = w[v].dropna()
        ax.plot(y.index, y.values, color=cor, marker=mk, ls=ls, markersize=2.6)
        fins.append((y.index[-1], y.iloc[-1], nome, cor))
    for (xx, yy, nome, cor), yl in zip(fins, afastar([f[1] for f in fins], 4.5)):
        ax.annotate(nome, (xx, yy), xytext=(xx + 0.7, yl), textcoords="data", va="center", fontsize=E.TAM_TEXTO - 0.5, color=cor)
    ult = int(w.dropna().index.max())
    ax.set_xlim(2001.5, ult + 6)
    ax.spines["bottom"].set_bounds(2001.5, ult + 0.5)
    ax.set_xticks(range(2002, ult + 1, 3))
    ax.set_ylim(0, None)
    ax.set_ylabel("Participação no valor adicionado bruto (%)")
    E.rodape(fig, f"Fonte: IBGE, PIB dos Municípios (SIDRA, tabela 5938). VAB por atividade publicado de {w.index.min()} a {ult}.")
    return fig, {"produto": [arq], "fonte": "IBGE, Produto Interno Bruto dos Municípios, SIDRA tabela 5938",
                 "ativos": "EV01 (livre)"}


def fig_6_2(saida):
    arq = P / "arroz-producao_ibge-pam5457_1974-2025_anual.csv"
    a = pd.read_csv(arq).set_index("ano")
    col_real = [c for c in a.columns if c.startswith("valor_por_t_reais_de_")][0]
    base = col_real.rsplit("_", 1)[1]
    nom, real = a["valor_por_t_reais_nominal"].dropna(), a[col_real].dropna()
    salto = 100 * (nom[2021] / nom[2020] - 1)
    ano_max_nom, ano_max_real = int(nom.idxmax()), int(real.idxmax())
    fig, axs = E.nova_figura(10, mosaico=[["area", "valor"], ["prod", "valor"]], width_ratios=[1.15, 1])
    a1, a2, a3 = axs["area"], axs["prod"], axs["valor"]
    a1.bar(a.index, a["area_colhida_ha"] / 1000, width=0.7, color=C["primaria"], zorder=2)
    a1.set_ylabel("Área colhida\n(mil ha)")
    a2.plot(a.index, a["producao_t"] / 1000, color=C["tinta"], marker="o", markersize=1.8)
    a2.set_ylabel("Produção (mil t)")
    a1.sharex(a2)
    a1.tick_params(labelbottom=False)
    a2.set_xticks(range(1975, 2030, 10))
    for ax in (a1, a2):
        ax.set_ylim(0, None)
        ax.axvline(2021, color=C["laranja"], ls="--", lw=0.7, zorder=1)
    a3.plot(nom.index, nom.values, color=C["laranja"], marker="o", markersize=2.2, ls="-", label="nominal (R$ do ano)")
    a3.plot(real.index, real.values, color=C["primaria"], marker="s", markersize=2.2, ls="--",
            label=f"deflacionado pelo IPCA (R$ de {base})")
    a3.axvline(2021, color=C["laranja"], ls="--", lw=0.7, zorder=1)
    a3.set_ylabel("Valor da produção por tonelada (R$)")
    a3.yaxis.set_major_formatter(FuncFormatter(E.milhar))
    a3.set_ylim(0, max(nom.max(), real.max()) * 1.32)
    a3.set_xticks(range(1995, 2030, 10))
    a3.legend(loc="upper left", fontsize=E.TAM_TEXTO - 1.5)
    a3.annotate(f"2021: +{E.num(salto, 0)} % sobre 2020\nmaior nominal: {ano_max_nom}\n"
                f"maior deflacionado: {ano_max_real}", (2021, a3.get_ylim()[1] * 0.70), xytext=(-4, 0),
                textcoords="offset points", ha="right", va="top", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"])
    E.rodape(fig, "Fonte: IBGE, PAM (SIDRA 5457), arroz em casca; valor por tonelada desde 1995 (real), "
                  "deflacionado pela média anual do IPCA (SIDRA 1737).")
    return fig, {"produto": [arq], "fonte": "IBGE, Produção Agrícola Municipal (SIDRA 5457); IBGE, IPCA (SIDRA 1737)",
                 "ativos": "EV02 (livre); EV10 (livre)",
                 "nota": f"2021 +{salto:.1f}% sobre 2020; maior nominal {ano_max_nom} (R$ {nom.max():.0f}/t); "
                         f"maior deflacionado {ano_max_real} (R$ {real.max():.0f}/t de {base}); "
                         f"2021 deflacionado R$ {real[2021]:.0f}/t"}


def fig_6_3(saida):
    arq = P / "emprego-vinculos-por-secao_mte-rais_2025_municipal.csv"
    r = pd.read_csv(arq).sort_values("vinculos_ativos", ascending=False)
    top = r.head(10).copy()
    resto = r.iloc[10:]["vinculos_ativos"].sum()
    total = r["vinculos_ativos"].sum()
    top["nome"] = top.secao_nome + " (" + top.secao_cnae + ")"
    top = top.iloc[::-1]
    fig, ax = E.nova_figura(9)
    ax.barh(top.nome, top.vinculos_ativos, color=C["primaria"], height=0.65, zorder=2)
    for yy, v, pc in zip(top.nome, top.vinculos_ativos, top.pct_do_total):
        ax.annotate(f"{E.milhar(v)} · {E.num(pc, 1)} %", (v, yy), xytext=(3, 0), textcoords="offset points",
                    va="center", fontsize=E.TAM_TEXTO - 1, color=C["tinta"])
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", visible=True)
    ax.set_xlabel("Vínculos formais ativos em 31/12/2025")
    ax.xaxis.set_major_formatter(FuncFormatter(E.milhar))
    ax.set_xlim(0, top.vinculos_ativos.max() * 1.3)
    E.rodape(fig, f"Fonte: MTE, RAIS 2025 (estabelecimentos), seções da CNAE 2.0. Total: {E.milhar(total)} vínculos; "
                  f"demais seções: {E.milhar(resto)}.")
    return fig, {"produto": [arq], "fonte": "Ministério do Trabalho e Emprego, RAIS 2025", "ativos": "EV03 (livre)"}


def fig_6_4(saida):
    arq = P / "cadunico-familias_mds-ri_2012-2026_anual.csv"
    arq_r = P / "rendimento-domiciliar-per-capita_ibge-censo_2022_municipio-uf-brasil.csv"
    c = pd.read_csv(arq)
    rd = pd.read_csv(arq_r, dtype={"codigo": str})
    fig, axs = E.nova_figura(9, mosaico=[["fam", "renda"]], width_ratios=[2.1, 1])
    ax, ar = axs["fam"], axs["renda"]
    parcial = c["parcial"].astype(str).str.lower() == "true"
    ult = c[parcial]
    ax.bar(c.ano[~parcial], c.familias_cadastradas[~parcial], width=0.65, color=C["primaria"], zorder=2, label="dezembro")
    ax.bar(c.ano[parcial], c.familias_cadastradas[parcial], width=0.65, facecolor="white", edgecolor=C["primaria"],
           hatch="////", lw=0.6, zorder=2,
           label=f"{int(ult.ano.iloc[0])}: último mês disponível ({MESES[int(ult.mes.iloc[0]) - 1]})" if len(ult) else None)
    for xx, v in zip(c.ano, c.familias_cadastradas):
        ax.annotate(E.num(v / 1000), (xx, v), xytext=(0, 2), textcoords="offset points",
                    ha="center", fontsize=E.TAM_TEXTO - 2.5, color=C["tinta2"])
    ax.set_ylabel("Famílias no Cadastro Único")
    ax.yaxis.set_major_formatter(FuncFormatter(E.milhar))
    ax.set_xticks(range(2012, 2027, 2))
    ax.tick_params(axis="x", labelsize=E.TAM_TEXTO - 1.5)
    ax.legend(loc="upper left", fontsize=E.TAM_TEXTO - 1.5)
    ax.set_ylim(0, c.familias_cadastradas.max() * 1.25)
    # rendimento: município destacado, RS e Brasil como referência
    ordem = rd.sort_values("nivel", key=lambda s: s.map({"Município": 0, "Unidade da Federação": 1, "Brasil": 2}))
    nomes = ordem.nome.str.replace(" (RS)", "", regex=False).tolist()
    cores = [C["primaria"] if n == "Município" else C["contexto"] for n in ordem.nivel]
    y = np.arange(len(ordem))[::-1]
    ar.barh(y, ordem.rendimento_domiciliar_per_capita_reais, color=cores, height=0.6, zorder=2)
    for yy, v in zip(y, ordem.rendimento_domiciliar_per_capita_reais):
        ar.annotate(f"R$ {E.milhar(round(v))}", (v, yy), xytext=(3, 0), textcoords="offset points", va="center",
                    fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"])
    ar.set_yticks(y, nomes, fontsize=E.TAM_TEXTO - 1)
    ar.set_xlim(0, ordem.rendimento_domiciliar_per_capita_reais.max() * 1.55)
    ar.xaxis.set_major_formatter(FuncFormatter(E.milhar))
    ar.set_xlabel("Rendimento domiciliar per capita,\nCenso 2022 (R$ por mês)", fontsize=E.TAM_TEXTO - 1)
    ar.grid(axis="y", visible=False)
    ar.grid(axis="x", visible=True)
    E.rodape(fig, "Fonte: MDS, RI v3 (famílias no CadÚnico; rótulos em mil); IBGE, Censo 2022 (SIDRA 10295, rendimento médio domiciliar per capita).")
    return fig, {"produto": [arq, arq_r],
                 "fonte": "MDS, Relatório de Informações (RI v3); IBGE, Censo Demográfico 2022, SIDRA tabela 10295",
                 "ativos": "EV05 (livre); PD15 (livre)"}


# ---------------------------------------------------------------- capítulo 5 (rodada A37)
ARQ_PIRAMIDE = RAIZ / "docs" / "dinamica_populacional" / "tabelas" / "piramide-etaria_ibge-censo_1970-2022_municipal.csv"
PIRAMIDE_ANOS = (2000, 2010, 2022)


def fig_5_2(saida):
    """Pirâmides etárias de 2000, 2010 e 2022 (PD03, série "como publicado"), na mesma escala: grupos quinquenais com
    80+ aberto, barras em % da população total do ano, homens à esquerda e mulheres à direita."""
    if not ARQ_PIRAMIDE.exists():
        raise Pendente(f"{rel(ARQ_PIRAMIDE)} ausente: rode scripts/processamento/dinamica_populacional_serie_longa.py")
    d = pd.read_csv(ARQ_PIRAMIDE).query("serie == 'como publicado' and ano in @PIRAMIDE_ANOS")
    grupos = list(dict.fromkeys(d.grupo))  # ordem da tabela: 0 a 4 … 80+
    for ano in PIRAMIDE_ANOS:
        t = d[d.ano == ano]
        if len(t) != 2 * len(grupos) or abs(t.pct_pop_total.sum() - 100) > 0.01:
            raise ValueError(f"pirâmide {ano}: {len(t)} linhas, soma {t.pct_pop_total.sum():.4f} %")
    lim = np.ceil(d.pct_pop_total.max())  # mesma escala nos três painéis
    y = np.arange(len(grupos))
    fig, axs = E.nova_figura(10, 1, 3, sharey=True, rodape_cm=0.8)
    cores = {"Homens": C["primaria"], "Mulheres": C["laranja"]}
    for ax, ano in zip(axs, PIRAMIDE_ANOS):
        t = d[d.ano == ano].set_index(["sexo", "grupo"]).pct_pop_total
        for sexo, sinal in (("Homens", -1), ("Mulheres", 1)):
            ax.barh(y, sinal * t[sexo].reindex(grupos).values, height=0.78, color=cores[sexo], edgecolor="white", lw=0.3, zorder=2)
        ax.axvline(0, color=C["tinta2"], lw=0.5, zorder=3)
        ax.set_xlim(-lim, lim)
        ticks = np.arange(-lim, lim + 0.1, 2)
        ax.set_xticks(ticks, [E.milhar(abs(v)) for v in ticks])
        ax.grid(axis="y", visible=False)
        ax.grid(axis="x", visible=True)
        ax.tick_params(axis="y", length=0)
        pop = d[d.ano == ano]["pop"].sum()
        ax.set_title(f"{ano} · {E.milhar(pop)} hab.", loc="left", fontsize=E.TAM_TEXTO, fontweight="bold", color=C["tinta"], pad=10)
        # rótulo direto de cada lado (cor não é o único portador da informação)
        for sexo, xx, ha in (("Homens", -lim * 0.97, "left"), ("Mulheres", lim * 0.97, "right")):
            ax.text(xx, len(grupos) - 0.35, sexo, ha=ha, va="bottom", fontsize=E.TAM_TEXTO - 1, color=cores[sexo], fontweight="bold")
        ax.set_ylim(-0.6, len(grupos) + 0.5)
    axs[0].set_yticks(y, grupos)
    axs[1].set_xlabel("% da população total do ano (homens à esquerda, mulheres à direita)")
    E.rodape(fig, "Fonte: IBGE, Censos Demográficos 2000, 2010 e 2022 (universo; SIDRA 1552 e 9514), série como publicado.\n"
                  "Grupos quinquenais, 80+ aberto; barras em % da população total do ano; mesma escala nos três anos.")
    return fig, {"produto": [ARQ_PIRAMIDE],
                 "fonte": ("IBGE, Censos Demográficos 2000, 2010 e 2022, universo em idade simples (SIDRA 1552 e 9514), agrupado em "
                           "grupos quinquenais com 80+ aberto; série \"como publicado\" (território de cada Censo)"),
                 "ativos": "PD03 (depende de conferência no QGIS)"}


# ---------------------------------------------------------------- capítulo 7
def painel(nome: str) -> pd.DataFrame:
    return pd.DataFrame(json.loads((PN / f"{nome}.json").read_text(encoding="utf-8"))["dados"])


def fig_7_2(saida):
    arq_o = P / "obitos_sim-datasus_2010-2025_anual.csv"
    arq_h = P / "internacoes_sih-datasus_2010-2025_anual.csv"
    o = pd.read_csv(arq_o)
    o["preliminar"] = o["preliminar"].astype(str).str.lower() == "true"
    h = pd.read_csv(arq_h).set_index("ano")["internacoes_total"]
    ref = painel("saude_sih_serie_anual").set_index("ano")["internacoes_total"]
    if not (ref.reindex(h.index) == h).all():
        raise Pendente("soma anual do SIH difere do painel saude_sih_serie_anual")
    fig, (a1, a2) = E.nova_figura(10, 2, 1, sharex=True)
    for ax, x, y, prel, rot in [(a1, o.ano, o.obitos_total, o.preliminar, "Óbitos\n(residentes)"),
                                (a2, h.index, h.values, np.zeros(len(h), bool), "Internações\n(residentes)")]:
        prel = np.asarray(prel)
        ax.bar(np.asarray(x)[~prel], np.asarray(y)[~prel], width=0.65, color=C["primaria"], zorder=2)
        if prel.any():
            ax.bar(np.asarray(x)[prel], np.asarray(y)[prel], width=0.65, facecolor="white", edgecolor=C["primaria"],
                   hatch="////", lw=0.6, zorder=2)
            ax.annotate("preliminar", (np.asarray(x)[prel][0], np.asarray(y)[prel][0]), xytext=(0, 3),
                        textcoords="offset points", ha="center", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta2"])
        ax.set_ylabel(rot)
        ax.yaxis.set_major_formatter(FuncFormatter(E.milhar))
    a2.set_xticks(range(2010, 2026, 2))
    E.rodape(fig, "Fonte: DATASUS — SIM (óbitos, 2025 preliminar) e SIH/SUS (internações), por município de residência, 2010–2025.")
    return fig, {"produto": [arq_o, arq_h],
                 "fonte": "Ministério da Saúde, DATASUS: Sistema de Informações sobre Mortalidade (SIM) e Sistema de Informações Hospitalares (SIH/SUS)",
                 "ativos": "SA03 (livre); SA05 (livre)"}


def fig_7_3(saida):
    arq = P / "arboviroses_sinan-datasus_2010-2025_anual.csv"
    w = pd.read_csv(arq).set_index("ano")
    ref = painel("saude_sinan_serie_anual").set_index("ano")
    for ag in w.columns:
        a, b = w[ag].dropna(), ref[ag].reindex(w.index).dropna()
        if not a.reindex(b.index).fillna(-1).astype(int).equals(b.astype(int)):
            raise Pendente(f"soma anual do SINAN ({ag}) difere do painel")
    inicio = {ag: int(w[ag].first_valid_index()) for ag in w.columns}
    fig, ax = E.nova_figura(9)
    est = {"dengue": (C["primaria"], "o", "-"), "chikungunya": (C["laranja"], "^", "--"), "zika": (C["tinta"], "s", ":")}
    for ag, (cor, mk, ls) in est.items():
        y = w[ag].dropna()
        ax.plot(y.index, y.values, color=cor, marker=mk, ls=ls)
        rotulo_direito(ax, y.index[-1], y.iloc[-1], ag, cor, dy={"dengue": 0, "chikungunya": 6, "zika": -4}[ag])
    ymax = np.nanmax(w.values)
    for ag in ("chikungunya", "zika"):
        x0 = inicio[ag]
        ax.axvline(x0 - 0.5, color=est[ag][0], lw=0.7, ls=est[ag][2])
        ax.annotate(f"início das notificações\nde {ag} no SINAN ({x0})", (x0 - 0.5, ymax * (0.95 if ag == "zika" else 0.72)),
                    xytext=(3, 0), textcoords="offset points", fontsize=E.TAM_TEXTO - 1.5, color=est[ag][0], va="top")
    ax.annotate(f"chikungunya: {int(w['chikungunya'].sum())} notificações em {inicio['chikungunya']}–2025; "
                f"zika: {int(w['zika'].sum())} em {inicio['zika']}–2025", (2015.7, ymax * 0.55),
                fontsize=E.TAM_TEXTO - 1, color=C["tinta2"])
    ax.set_xlim(2009.5, 2027.5)
    ax.spines["bottom"].set_bounds(2009.5, 2025.5)
    ax.set_xticks(range(2010, 2026, 2))
    ax.set_ylabel("Notificações por ano")
    ax.set_ylim(0, ymax * 1.05)
    ax.yaxis.set_major_formatter(FuncFormatter(E.milhar))
    E.rodape(fig, "Fonte: DATASUS — SINAN, todas as notificações (suspeitos, descartados e confirmados), residentes, 2010–2025.")
    return fig, {"produto": [arq],
                 "fonte": "Ministério da Saúde, DATASUS: Sistema de Informação de Agravos de Notificação (SINAN)",
                 "ativos": "SA04 (livre)"}


def fig_7_4(saida):
    s = pd.read_csv(P / "agua-vigilancia_sisagua_2014-2026_anual.csv")
    s = s[s.meses_considerados == 12]  # 2026 tem só 10 meses: fora
    nomes = {"turbidez": ("turbidez", C["primaria"], "o", "-"),
             "coliformes_totais_e_coli": ("coliformes totais e E. coli", C["tinta"], "s", "--"),
             "residual_desinfetante": ("residual de desinfetante", C["laranja"], "^", "-"),
             "fluoreto": ("fluoreto", C["amarelo"], "D", ":")}
    fig, ax = E.nova_figura(9)
    fins = []
    for par, (nome, cor, mk, ls) in nomes.items():
        y = s[s.parametro == par].set_index("ano")["pct_cumprimento"]
        ax.plot(y.index, y.values, color=cor, marker=mk, ls=ls, markersize=2.8)
        fins.append((y.index[-1], y.iloc[-1], nome, cor))
    for (xx, yy, nome, cor), yl in zip(fins, afastar([f[1] for f in fins], 11)):
        ax.annotate(nome, (xx, yy), xytext=(xx + 0.4, yl), textcoords="data", va="center", fontsize=E.TAM_TEXTO - 1, color=cor)
    ax.axhline(100, color=C["destaque"], ls="--", lw=0.9)
    ax.annotate("100 %: mínimo de amostras da diretriz", (s.ano.min(), 100), xytext=(0, 3), textcoords="offset points",
                fontsize=E.TAM_TEXTO - 1, color=C["destaque"])
    ax.set_xlim(2013.5, 2029.5)
    ax.spines["bottom"].set_bounds(2013.5, 2025.5)
    ax.set_xticks(range(2014, 2026))
    ax.tick_params(axis="x", labelsize=E.TAM_TEXTO - 1.5)
    ax.set_ylim(0, max(110, s.pct_cumprimento.max() * 1.08))
    ax.set_ylabel("Amostras analisadas / mínimo (%)")
    E.rodape(fig, "Fonte: Ministério da Saúde, SISAGUA (vigilância); mínimo da Diretriz Nacional do Plano de Amostragem. 2026 parcial, fora.")
    return fig, {"produto": [P / "agua-vigilancia_sisagua_2014-2026_anual.csv"],
                 "fonte": "Ministério da Saúde, SISAGUA — controle da vigilância; Diretriz Nacional do Plano de Amostragem da Vigilância da Qualidade da Água",
                 "ativos": "SA17 (livre)"}


# ---------------------------------------------------------------- capítulo 8
def fig_8_1(saida):
    arq = sorted(P.glob("cobertura-movel_anatel_*_setor-2022.csv"))[-1]
    a = pd.read_csv(arq, dtype={"codigo_setor": str})
    tri = a["periodo"].iloc[0]
    v = a["cobertura_todas_tecnologias_pct"].dropna().sort_values().reset_index(drop=True)
    baixo = v < 50
    fig, ax = E.nova_figura(9)
    x = np.arange(1, len(v) + 1)
    ax.scatter(x[~baixo], v[~baixo], s=7, color=C["primaria"], marker="o", zorder=3, label=f"50 % ou mais ({(~baixo).sum()} setores)")
    ax.scatter(x[baixo], v[baixo], s=14, color=C["laranja"], marker="D", zorder=4, label=f"abaixo de 50 % ({baixo.sum()} setores)")
    ax.axhline(50, color=C["tinta2"], ls="--", lw=0.8)
    ax.annotate("50 %", (len(v), 50), xytext=(0, 3), textcoords="offset points", va="bottom", ha="right",
                fontsize=E.TAM_TEXTO - 1, color=C["tinta2"])
    ax.axvspan(0.5, baixo.sum() + 0.5, color=C["fundo_suave"], zorder=1)
    ax.set_xlim(0, len(v) + 6)
    ax.set_ylim(0, 105)
    ax.set_xlabel("Setores censitários de 2022, do menor para o maior valor")
    ax.set_ylabel("População coberta por\nalguma tecnologia (%)")
    ax.legend(loc="lower right")
    ano = tri.split("-")
    E.rodape(fig, f"Fonte: ANATEL, cobertura móvel por setor censitário, {ano[0]}/{ano[1]}, todas as operadoras e tecnologias; setores do Censo 2022.")
    return fig, {"produto": [arq],
                 "fonte": f"ANATEL, Cobertura móvel por setor censitário ({ano[0]}/{ano[1]})",
                 "ativos": "IF02 (livre)"}


def fig_8_2(saida):
    arq = P / "energia-continuidade_aneel_2000-2026_anual.csv"
    e = pd.read_csv(arq)
    e["parcial"] = e["parcial"].astype(str).str.lower() == "true"
    fig, (a1, a2) = E.nova_figura(10, 2, 1, sharex=True)
    for ax, col, rot in [(a1, "dec_horas", "DEC: horas sem energia\npor consumidor no ano"),
                         (a2, "fec_interrupcoes", "FEC: interrupções\npor consumidor no ano")]:
        ok, pa = e[~e.parcial], e[e.parcial]
        ax.bar(ok.ano, ok[col], width=0.7, color=C["primaria"], zorder=2)
        if len(pa):
            ax.bar(pa.ano, pa[col], width=0.7, facecolor="white", edgecolor=C["primaria"], hatch="////", lw=0.6, zorder=2)
        ax.set_ylabel(rot)
        ax.set_ylim(0, e[col].max() * 1.22)
        for x0 in (2010.5, 2018.5):
            ax.axvline(x0, color=C["tinta2"], ls="--", lw=0.6, zorder=1)
    for x0, txt in ((2010.5, "conjuntos\nreorganizados"), (2018.5, "conjuntos\nreorganizados")):
        a1.annotate(txt, (x0, a1.get_ylim()[1]), xytext=(3, -2), textcoords="offset points", va="top",
                    fontsize=E.TAM_TEXTO - 2, color=C["tinta2"])
    pa = e[e.parcial]
    if len(pa):
        a2.annotate(f"{int(pa.ano.iloc[0])}: {int(pa.meses.iloc[0])} meses", (pa.ano.iloc[0], pa.fec_interrupcoes.iloc[0]),
                    xytext=(0, 3), textcoords="offset points", ha="center", fontsize=E.TAM_TEXTO - 2, color=C["tinta2"])
    a2.set_xticks(range(2000, 2027, 2))
    a2.tick_params(axis="x", labelsize=E.TAM_TEXTO - 1.5)
    E.rodape(fig, "Fonte: ANEEL, Indicadores Coletivos de Continuidade; média dos conjuntos do município ponderada por unidades consumidoras.")
    return fig, {"produto": [arq], "fonte": "ANEEL, Dados Abertos — Indicadores Coletivos de Continuidade (DEC e FEC)",
                 "ativos": "IF01 (livre)"}


def fig_8_3(saida):
    sn = pd.read_csv(P / "saneamento_snis_2020-2022_municipal.csv")
    si = pd.read_csv(P / "saneamento_sinisa_2023-2024_municipal.csv")
    si["valor"] = pd.to_numeric(si["valor"], errors="coerce")
    pares = {"água: população total atendida": ("IN055", "IAG0001", C["primaria"], "o", "-"),
             "esgoto: população total atendida": ("IN056", "IES0001", C["tinta"], "s", "--"),
             "perdas na distribuição": ("IN049", "IAG2013", C["laranja"], "^", ":")}
    fig, ax = E.nova_figura(9)
    fins = []
    for nome, (c1, c2, cor, mk, ls) in pares.items():
        y = pd.concat([sn[sn.codigo == c1].set_index("ano_referencia")["valor"],
                       si[si.codigo == c2].set_index("ano_referencia")["valor"]]).astype(float)
        y = y.groupby(level=0).first().reindex(range(2020, 2025))
        ax.plot(y.index, y.values, color=cor, marker=mk, ls=ls)
        ult = y.dropna()
        fins.append((ult.index[-1], ult.iloc[-1], nome, cor))
        for xx, vv in ult.items():
            ax.annotate(E.num(vv), (xx, vv), xytext=(0, 5 if "água" in nome else -6), textcoords="offset points",
                        ha="center", va="bottom" if "água" in nome else "top", fontsize=E.TAM_TEXTO - 2, color=cor)
    for (xx, yy, nome, cor), yl in zip(fins, afastar([f[1] for f in fins], 6)):
        ax.annotate(nome, (xx, yy), xytext=(xx + 0.15, yl), textcoords="data", va="center", fontsize=E.TAM_TEXTO - 0.5,
                    color=cor)
    ax.axvline(2022.5, color=C["tinta2"], ls="--", lw=0.7)
    ax.annotate("SNIS", (2022.45, 3), ha="right", fontsize=E.TAM_TEXTO - 1, color=C["tinta2"])
    ax.annotate("SINISA", (2022.55, 3), ha="left", fontsize=E.TAM_TEXTO - 1, color=C["tinta2"])
    ax.set_xlim(2019.7, 2026.6)
    ax.spines["bottom"].set_bounds(2019.7, 2024.3)
    ax.set_xticks(range(2020, 2025))
    ax.set_ylim(0, 105)
    ax.set_ylabel("Percentual (%)")
    E.rodape(fig, "Fonte: MCID, SNIS 2020–2022 (IN055, IN056, IN049) e SINISA 2023–2024 (IAG0001, IES0001, IAG2013). Definições mudam na quebra.")
    return fig, {"produto": [P / "saneamento_snis_2020-2022_municipal.csv", P / "saneamento_sinisa_2023-2024_municipal.csv"],
                 "fonte": "Ministério das Cidades, SNIS (2020–2022) e SINISA (2023–2024)",
                 "ativos": "IF09 (livre)"}


# ---------------------------------------------------------------- 9.4 água por satélite × nível da régua (item renumerado em 2026-11-28, era 9.2)
AGUA_CORRIGIDA = P / "agua_observada_sentinel_corrigida"
CHEIA_OUT_2026 = ("2026-09-14", "2026-10-15")  # cenas da cheia de outubro de 2026 (da subida ao pico visto)


def fig_9_4(saida):
    """Curva nível × área da inundação em terra, na versão do livro (rodada A35): sem a ponte, sem a margem do rio
    até a barranca cheia e sem a água sem ligação ao leito dentro do domínio (produto de
    scripts/processamento/agua_observada_sentinel_correcao_ponte_margem.py)."""
    arq_cenas = AGUA_CORRIGIDA / "componentes-da-inundacao-em-terra_sentinel_2016-2026_cena.csv"
    arq_curva = AGUA_CORRIGIDA / "curva-nivel-x-area-corrigida_sentinel-ana_2016-2026_ponto.csv"
    arq_eq = AGUA_CORRIGIDA / "nivel-equivalente-das-manchas-corrigido_sentinel-sgb_2016-2026_cota.csv"
    for a in (arq_cenas, arq_curva, arq_eq):
        if not a.exists():
            raise Pendente(f"{rel(a)} ausente: rode scripts/processamento/agua_observada_sentinel_correcao_ponte_margem.py")
    versao = "sem_ponte_e_margem"
    cen = pd.read_csv(arq_cenas)
    meta_c = json.loads(arq_cenas.with_suffix(".json").read_text(encoding="utf-8"))
    folga = meta_c["argumentos"]["folga_margem_m"]
    curva = pd.read_csv(arq_curva).query("versao == @versao")
    sgb = pd.read_csv(arq_eq).query("versao == @versao and sensor == 'os dois'").sort_values("cota_cm")
    y = f"{versao}_km2"
    cheia = cen.data.between(*CHEIA_OUT_2026) & (cen.sensor == "sentinel1-rtc")
    sens = {"sentinel1-rtc": ("radar", "radar (Sentinel-1)", "o", C["primaria"]), "sentinel2-l2a": ("óptico", "óptica (Sentinel-2)", "s", C["laranja"])}

    fig, ax = E.nova_figura(10)
    # referências: cotas de alerta e de inundação do SAH Uruguai (eixo x) e áreas das manchas do SGB (eixo y)
    for x, rot in ((750, "alerta"), (850, "inundação")):
        ax.axvline(x, color=C["base"], lw=0.6, ls=(0, (3, 2)), zorder=1)
        ax.text(x + (-8 if rot == "alerta" else 8), 17.35, f"{rot}: {E.milhar(x)} cm", ha="right" if rot == "alerta" else "left", va="center",
                fontsize=E.TAM_TEXTO - 2, color=C["tinta2"])
    cotas = list(sgb.cota_cm)
    for r in sgb.itertuples():
        ax.axhline(r.mancha_em_terra_km2, color=C["tinta2"], lw=0.7, ls=(0, (6, 2)), zorder=1)
        ax.plot(r.cota_cm, r.mancha_em_terra_km2, marker="D", ms=4, color=C["tinta"], zorder=4)
        abaixo = r.cota_cm != cotas[-1] and r.cota_cm == cotas[-2]  # as duas manchas mais altas ficam a 0,5 km²: um rótulo acima, outro abaixo
        ax.text(70, r.mancha_em_terra_km2 + (-0.15 if abaixo else 0.15), f"mancha do SGB de {E.milhar(r.cota_cm)} cm: {E.num(r.mancha_em_terra_km2)} km²",
                ha="left", va="top" if abaixo else "bottom", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta2"], zorder=3)
    # cenas e curvas crescentes por sensor
    for sensor, (nome, rot, mk, cor) in sens.items():
        t = cen[(cen.sensor == sensor) & ~cheia]
        ax.scatter(t.nivel_regua_cm, t[y], s=10, marker=mk, facecolor=cor, edgecolor="white", lw=0.3, alpha=0.85, zorder=3, label=f"cena {rot}")
        k = curva[curva.sensor == nome]
        ax.plot(k.nivel_regua_cm, k.area_ajustada_km2, color=cor, lw=1.2, zorder=2, label=f"curva crescente, {nome}")
    t = cen[cheia].sort_values("data")
    ax.scatter(t.nivel_regua_cm, t[y], s=22, marker="o", facecolor=C["destaque"], edgecolor="white", lw=0.5, zorder=5,
               label=f"cheia de outubro de 2026 (radar, {len(t)} cenas)")
    pico = t.loc[t.nivel_regua_cm.idxmax()]
    ax.annotate(f"15/10/2026: {E.milhar(round(pico.nivel_regua_cm))} cm,\n{E.num(pico[y], 2)} km²", (pico.nivel_regua_cm, pico[y]), xytext=(22, -40), textcoords="offset points",
                ha="left", va="top", fontsize=E.TAM_TEXTO - 1, color=C["destaque"], fontweight="bold",
                arrowprops=dict(arrowstyle="-", color=C["destaque"], lw=0.6, shrinkA=0, shrinkB=3), zorder=6)
    ax.set_xlim(60, 1300)
    ax.set_ylim(-0.3, 17.6)
    ax.xaxis.set_major_formatter(FuncFormatter(E.milhar))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: E.num(v, 0)))
    ax.set_xlabel("Nível da régua no dia da cena (cm, estação 77150000)")
    ax.set_ylabel("Inundação em terra (km²)")
    h, l = ax.get_legend_handles_labels()
    h.append(Line2D([], [], color=C["tinta2"], lw=0.7, ls=(0, (6, 2)), marker="D", ms=4, mfc=C["tinta"], mec=C["tinta"]))
    l.append("mancha do SGB: área em terra (linha) e cota (◆)")
    lg = ax.legend(h, l, loc="lower left", bbox_to_anchor=(0.005, 0.045), fontsize=E.TAM_TEXTO - 1.5, title_fontsize=E.TAM_TEXTO - 1.5,
                   title=("Área de inundação em terra: água ligada ao rio, fora do\nleito de rio baixo (30/04/2020, 91 cm) e da margem do rio\n"
                          f"até a barranca cheia (OSM + {folga:g} m), sem a ponte internacional;\njanela urbana do SGB, lado brasileiro."),
                   alignment="left", frameon=True, facecolor="white", edgecolor="none", framealpha=0.92)
    lg.set_zorder(7)
    E.rodape(fig, "Fonte: Copernicus Sentinel-1 e -2 (Planetary Computer); ANA, estação 77150000; SGB (2023), manchas por cota e SAH Uruguai; OSM (ODbL).")
    return fig, {"produto": [arq_cenas, arq_curva, arq_eq],
                 "fonte": ("Copernicus Sentinel-1 RTC e Sentinel-2 L2A, via Microsoft Planetary Computer: inundação em terra de 115 cenas (2016–2026) na janela urbana do SGB, "
                           f"lado brasileiro, sem o leito de rio baixo (30/04/2020, 91 cm), sem a margem do rio até a barranca cheia (rio no OpenStreetMap + {folga:g} m) e sem a ponte internacional; "
                           "ANA, estação fluviométrica 77150000 (nível da régua); SGB (2023), manchas de inundação por cota e cotas do SAH Uruguai; © OpenStreetMap (ODbL)"),
                 "ativos": ("IN19, IN32, IN33, IN23 (depende de conferência no QGIS; via a série corrigida das rodadas A33/A35); "
                            "IN01 (livre); IN04 (livre)")}


# ---------------------------------------------------------------- 9.3 exposição por bairro (rodada A37; item renumerado em 2026-11-28, era 9.4)
# Duas versões idênticas em tudo menos na regra de bairro. O livro usa a b: decisão do responsável de 2026-11-28,
# registrada no lote 112 (apuração do lote 111). A a fica como comparação, fora do livro; o IN10 segue com a regra a.
#   a: bairro do setor censitário declarado no endereço do CNEFE (regra do IN10);
#   b: bairro pelo polígono de bairro do IBGE 2022 que contém o endereço (tabela da rodada A36; regra do livro).
EXPO_COTA_CM = 1252
EXPO_MIN_PESSOAS = 100  # bairros com 100 pessoas ou mais na mancha em alguma das regras; os outros vão em nota
EXPO_REGRAS = {
    "a": {"arq": RAIZ / "docs" / "exposicao_inundacao" / "tabelas" / "bairros-expostos-por-cota_sgb-ibge-cnefe_2022_bairro.csv",
          "rodape": "Regra de bairro: o do setor censitário declarado no endereço do CNEFE 2022 (regra do IN10).",
          "ativos": "IN10 (depende de conferência no QGIS)",
          "fonte_regra": "bairro = o do setor censitário de 2022 declarado no endereço do CNEFE (regra do IN10)"},
    "b": {"arq": P / "exposicao_inundacao" / "bairros-expostos-por-cota-pela-malha_sgb-ibge-cnefe_2022_bairro.csv",
          "rodape": "Bairro de cada endereço: o polígono da malha de bairros do IBGE (2022) que contém o endereço.",
          "ativos": ("IN10 (depende de conferência no QGIS); regra de bairro adotada pelo livro: a malha (polígono de bairro do "
                     "IBGE 2022 que contém o endereço), decisão do responsável de 2026-11-28 registrada no lote 112 (apuração "
                     "do lote 111); TB02 (livre; malha de bairros do IBGE 2022, usada só na atribuição)"),
          "fonte_regra": "bairro = o polígono da malha de bairros do IBGE 2022 que contém o endereço"},
}


def _expo(regra: str) -> pd.DataFrame:
    arq = EXPO_REGRAS[regra]["arq"]
    if not arq.exists():
        raise Pendente(f"{rel(arq)} ausente")
    return pd.read_csv(arq).query("cota_cm == @EXPO_COTA_CM")


def fig_9_3(saida, regra: str):
    """Pessoas em endereços dentro da mancha da cota de 1.252 cm por bairro (painel da esquerda) e % dos endereços do
    bairro dentro da mancha (painel gêmeo à direita, mesma linha). Mesmos bairros e mesmas escalas nas duas versões."""
    t = _expo(regra)
    ambas = pd.concat([_expo(r) for r in EXPO_REGRAS])
    sel = sorted(set(ambas.loc[ambas.pop_estimada >= EXPO_MIN_PESSOAS, "bairro"]))
    if any(b.startswith("(") for b in sel):  # "(sem bairro …)" nunca deve entrar como barra
        raise ValueError("linha sem bairro entre as selecionadas")
    g = t[t.bairro.isin(sel)].sort_values("pop_estimada")
    fora = t[~t.bairro.isin(sel)]
    y = np.arange(len(g))
    # escalas comuns às duas versões, terminando pouco depois da maior barra (com espaço para o rótulo)
    xmax_p = ambas.pop_estimada.max() * 1.13
    xmax_q = ambas.loc[ambas.bairro.isin(sel), "pct_do_bairro_exposto"].max() * 1.2
    fig, (ap, aq) = E.nova_figura(10, 1, 2, sharey=True, width_ratios=[1.55, 1], rodape_cm=1.05)
    for ax, col, xmax, cor, fmt in ((ap, "pop_estimada", xmax_p, C["laranja"], lambda v: E.milhar(round(v))),
                                    (aq, "pct_do_bairro_exposto", xmax_q, C["primaria"], lambda v: f"{E.num(v, 1)} %")):
        ax.barh(y, g[col], height=0.64, color=cor, zorder=2)
        for yy, v in zip(y, g[col]):
            ax.text(v + xmax * 0.012, yy, fmt(v), ha="left", va="center", fontsize=E.TAM_TEXTO - 1, color=C["tinta"])
        ax.set_xlim(0, xmax)
        ax.grid(axis="y", visible=False)
        ax.grid(axis="x", visible=True)
        ax.tick_params(axis="y", length=0)
    ap.set_yticks(y, g.bairro)
    ap.xaxis.set_major_formatter(FuncFormatter(E.milhar))
    aq.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: E.num(v, 0)))
    ap.set_xlabel("Pessoas em endereços dentro da mancha (estimativa)")
    aq.set_xlabel("% dos endereços do bairro")
    ap.set_title(f"Pessoas · mancha da cota de {E.milhar(EXPO_COTA_CM)} cm", loc="left", fontsize=E.TAM_TEXTO, fontweight="bold", color=C["tinta"])
    aq.set_title("Parcela do bairro", loc="left", fontsize=E.TAM_TEXTO, fontweight="bold", color=C["tinta"])
    nomes_fora = ", ".join(b if not b.startswith("(") else "endereços sem bairro" for b in fora.sort_values("enderecos", ascending=False).bairro)
    E.rodape(fig, "Fonte: SGB (2023), mancha cumulativa por cota; IBGE, CNEFE (espécie 1, domicílio particular) e Censo 2022.\n"
                  f"Fora do gráfico (menos de {EXPO_MIN_PESSOAS} pessoas): {nomes_fora}, {E.milhar(int(fora.enderecos.sum()))} endereços no total.\n"
                  f"{EXPO_REGRAS[regra]['rodape']}")
    arq = EXPO_REGRAS[regra]["arq"]
    return fig, {"produto": [arq],
                 "fonte": (f"SGB (2023), manchas de inundação por cota (cumulativa até {E.milhar(EXPO_COTA_CM)} cm); IBGE, CNEFE do Censo 2022 "
                           f"(espécie 1, domicílio particular) e agregados por setor do Censo 2022; {EXPO_REGRAS[regra]['fonte_regra']}"),
                 "ativos": EXPO_REGRAS[regra]["ativos"]}


# ---------------------------------------------------------------- capítulo 10
FAIXAS_SPI =[(-1.5, -1.0, "seca moderada", "#FDE7B0"), (-2.0, -1.5, "seca severa", "#F7C3A3"),
              (-3.5, -2.0, "seca extrema", "#EBA3A6")]


def spi(escala: int, fonte: str = "br-dwgd") -> pd.Series:
    s = pd.read_csv(P / "spi_br-dwgd-merge_1961-2026_mensal.csv", parse_dates=["mes"])
    s = s[(s.fonte == fonte) & (s.escala_meses == escala)].set_index("mes")["spi"]
    return s


def faixas(ax, x_rotulo=None, rotular=True):
    for lo, hi, nome, cor in FAIXAS_SPI:
        ax.axhspan(lo, hi, color=cor, lw=0, zorder=0)
        if rotular and x_rotulo is not None:
            ax.annotate(nome, (x_rotulo, (lo + hi) / 2 if lo > -3 else -2.4), xytext=(4, 0), textcoords="offset points",
                        va="center", fontsize=E.TAM_TEXTO - 1, color=C["tinta"])
    ax.axhline(0, color=C["base"], lw=0.6, zorder=1)


def fig_10_1(saida):
    s = spi(12).loc[:"2025-12-31"].dropna()
    fig, ax = E.nova_figura(9)
    faixas(ax, s.index[-1])
    ax.plot(s.index, s.values, color=C["tinta"], lw=0.7, zorder=3)
    ax.fill_between(s.index, s.values, -1, where=s.values < -1, color=C["destaque"], lw=0, zorder=2, interpolate=True)
    ax.set_ylim(-3.2, 3.2)
    ax.set_xlim(s.index[0], s.index[-1] + pd.Timedelta(days=365 * 9))
    ax.spines["bottom"].set_bounds(mdates.date2num(s.index[0]), mdates.date2num(s.index[-1]))
    ax.set_xticks([pd.Timestamp(f"{a}-01-01") for a in range(1970, 2030, 10)], [str(a) for a in range(1970, 2030, 10)])
    ax.set_ylabel("SPI-12 (adimensional)")
    ax.annotate("abaixo de −1: em seca (preenchido)", (s.index[0], 2.7), fontsize=E.TAM_TEXTO - 1, color=C["destaque"])
    E.rodape(fig, f"Fonte: SPI-12 calculado sobre {FONTE_DWGD}, 1961–2025 (referência 1991–2020).")
    return fig, {"produto": [P / "spi_br-dwgd-merge_1961-2026_mensal.csv"],
                 "fonte": "Índice de Precipitação Padronizado (McKee et al., 1993) sobre Xavier et al. (2022), BR-DWGD v3.2.4",
                 "ativos": "CA21 (livre); CA19 (livre)"}


def fig_10_2(saida):
    cz = pd.read_csv(P / "spi_br-dwgd-merge_cruzamento-s2id-estiagem.csv")
    decretos = sorted(pd.to_datetime(cz.decreto.unique()))
    s3, s12 = spi(3).loc["2019-01-01":"2025-12-31"], spi(12).loc["2019-01-01":"2025-12-31"]
    fig, ax = E.nova_figura(9)
    faixas(ax, s3.index[-1])
    ax.plot(s3.index, s3.values, color=C["tinta"], lw=1.1, marker="o", markersize=1.8, label="SPI-3", zorder=3)
    ax.plot(s12.index, s12.values, color=C["primaria"], lw=1.2, ls="--", label="SPI-12", zorder=3)
    for k, d in enumerate(decretos, 1):
        ax.axvline(d, color=C["laranja"], lw=1.0, zorder=2)
        ax.annotate(f"decreto {k}\n{d:%d/%m/%Y}", (d, 3.75), xytext=(2, 0), textcoords="offset points", va="top",
                    fontsize=E.TAM_TEXTO - 1.5, color=C["laranja"], zorder=6,
                    bbox=dict(boxstyle="square,pad=0.15", facecolor="white", edgecolor="none"))
    ax.set_ylim(-3.0, 3.8)
    ax.set_yticks([-3, -2, -1, 0, 1, 2, 3])
    ax.set_xlim(s3.index[0], s3.index[-1] + pd.Timedelta(days=500))
    ax.spines["bottom"].set_bounds(mdates.date2num(s3.index[0]), mdates.date2num(s3.index[-1]))
    ax.set_xticks([pd.Timestamp(f"{a}-01-01") for a in range(2019, 2026)], [str(a) for a in range(2019, 2026)])
    ax.set_ylabel("SPI (adimensional)")
    ax.legend(loc="lower left", ncol=2)
    E.rodape(fig, f"Fonte: SPI sobre {FONTE_DWGD}; decretos de situação de emergência por estiagem: MIDR, S2ID.")
    return fig, {"produto": [P / "spi_br-dwgd-merge_1961-2026_mensal.csv", P / "spi_br-dwgd-merge_cruzamento-s2id-estiagem.csv"],
                 "fonte": "SPI sobre Xavier et al. (2022), BR-DWGD v3.2.4; Ministério da Integração e do Desenvolvimento Regional, S2ID",
                 "ativos": "RD01 (livre); CA21 (livre)"}


def extremos() -> pd.DataFrame:
    return pd.read_csv(P / "clima_br-dwgd-extremos_1961-2025_anual.csv")


def fig_10_3(saida):
    e = extremos()
    fig, ax = E.nova_figura(9)
    ax.bar(e.ano, e.cdd_pixel_urbano, width=0.75, color=C["primaria"], zorder=2)
    top = e.nlargest(3, "cdd_pixel_urbano")
    for _, t in top.iterrows():
        ax.annotate(f"{int(t.ano)}: {int(t.cdd_pixel_urbano)} dias", (t.ano, t.cdd_pixel_urbano), xytext=(0, 3),
                    textcoords="offset points", ha="center", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"])
    ax.set_ylabel("Maior sequência de dias\nsecos no ano (dias)")
    ax.set_ylim(0, e.cdd_pixel_urbano.max() * 1.15)
    eixo_anos(ax)
    E.rodape(fig, f"Fonte: {FONTE_DWGD}. Dia seco: chuva < 1 mm; sequência cortada na virada do ano.")
    return fig, {"produto": [P / "clima_br-dwgd-extremos_1961-2025_anual.csv"],
                 "fonte": "Xavier et al. (2022), BR-DWGD v3.2.4 (índice CDD)", "ativos": "CA19 (livre)"}


# ---------------------------------------------------------------- capítulo 11
def fig_11_1(saida):
    e = extremos()
    fig, ax = E.nova_figura(9)
    m = e.ano < 2025
    ax.bar(e.ano[m], e.dias_tmax_ge35_pixel_urbano[m], width=0.75, color=C["laranja"], zorder=2)
    v25 = float(e.loc[e.ano == 2025, "dias_tmax_ge35_pixel_urbano"].iloc[0])
    ax.bar([2025], [v25], width=0.75, facecolor="white", edgecolor=C["laranja"], hatch="////", lw=0.7, zorder=2)
    ax.annotate("2025: sem estação local\na partir de 18/08", (2025, v25), xytext=(-4, 22), textcoords="offset points",
                ha="right", fontsize=E.TAM_TEXTO - 1, color=C["tinta2"], arrowprops=dict(arrowstyle="-", color=C["tinta2"], lw=0.5))
    ax.set_ylabel("Dias com máxima ≥ 35 °C")
    eixo_anos(ax)
    E.rodape(fig, f"Fonte: {FONTE_DWGD}, 1961–2025.")
    return fig, {"produto": [P / "clima_br-dwgd-extremos_1961-2025_anual.csv", P / "clima_br-dwgd-estacoes-entrada-tmax_proximas.csv"],
                 "fonte": "Xavier et al. (2022), BR-DWGD v3.2.4", "ativos": "CA19 (livre)"}


def fig_11_3(saida):
    arq = P / "focos-queimada_inpe_2010-2025_anual.csv"
    y = pd.read_csv(arq).set_index("ano")["focos"]
    ref = painel("queimadas_inpe_serie_anual").set_index("ano")["focos"]
    if not ref.reindex(y.index).equals(y.astype(ref.dtype)):
        raise Pendente("contagem anual de focos difere do painel queimadas_inpe_serie_anual")
    fig, ax = E.nova_figura(9)
    ax.bar(y.index, y.values, width=0.65, color=C["laranja"], zorder=2)
    for xx, v in y.items():
        ax.annotate(E.milhar(v), (xx, v), xytext=(0, 2), textcoords="offset points", ha="center",
                    fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"])
    ax.set_ylabel("Focos de calor por ano")
    ax.set_xticks(range(2010, 2026, 1))
    ax.tick_params(axis="x", labelsize=E.TAM_TEXTO - 2)
    ax.set_ylim(0, y.max() * 1.12)
    E.rodape(fig, "Fonte: INPE, BDQueimadas, focos de todos os satélites dentro do limite municipal, 2010–2025.")
    return fig, {"produto": [arq],
                 "fonte": "INPE, Programa Queimadas, BDQueimadas", "ativos": "CA06 (livre); só a contagem anual, sem pontos"}


# ---------------------------------------------------------------- capítulo 12
def fig_12_1(saida):
    e = extremos().set_index("ano")
    y = e["dias_tmax_ge35_pixel_urbano"]
    r = mann_kendall_sen(y)
    b = r["sen_por_10_anos"] / 10
    blo, bhi = r["sen_ic95_inf_por_10_anos"] / 10, r["sen_ic95_sup_por_10_anos"] / 10
    xm, ym = np.median(y.index), np.median(y.values)
    x = np.array([y.index.min(), y.index.max()])
    fig, ax = E.nova_figura(9)
    ax.fill_between(x, ym + blo * (x - xm), ym + bhi * (x - xm), color=C["fundo_suave"], lw=0, zorder=1,
                    label="intervalo de 95 % da inclinação")
    ax.scatter(y.index, y.values, s=10, color=C["laranja"], marker="o", zorder=3, label="dias com máxima ≥ 35 °C")
    ax.plot(x, ym + b * (x - xm), color=C["primaria"], lw=1.4, zorder=4, label="reta de Sen")
    p = r["mk_p"]
    ax.annotate(f"Sen: {'+' if b >= 0 else ''}{E.num(10 * b)} dias por década (IC 95 %: {E.num(10 * blo)} a {E.num(10 * bhi)})\n"
                f"Mann-Kendall: p = {E.num(p, 3)}", (y.index.min(), y.max() * 1.42), va="top", fontsize=E.TAM_TEXTO - 0.5,
                color=C["tinta"])
    ax.set_ylabel("Dias com máxima ≥ 35 °C")
    ax.set_ylim(0, y.max() * 1.45)
    ax.legend(loc="upper left", bbox_to_anchor=(0, 0.86), ncol=3)
    eixo_anos(ax)
    E.rodape(fig, f"Fonte: {FONTE_DWGD}, 1961–2025; Mann-Kendall com correção de empates e declividade de Sen.")
    return fig, {"produto": [P / "clima_br-dwgd-extremos_1961-2025_anual.csv"],
                 "fonte": "Xavier et al. (2022), BR-DWGD v3.2.4; teste de Mann-Kendall e estimador de Sen (1968)",
                 "ativos": "CA19 (livre)", "nota": f"Sen {E.num(10 * b)} dias/década, IC {E.num(10 * blo)} a {E.num(10 * bhi)}, p={p:.3f}"}


def fig_12_3(saida):
    a = pd.read_csv(P / "risco-climatico_adaptabrasil_atual_municipal.csv")
    a = a[a.nivel == 2]
    ordem_setor = list(dict.fromkeys(a.setor))
    linhas, rot, ypos, y = [], [], [], 0
    sep = []
    for st in ordem_setor:
        g = a[a.setor == st]
        sep.append((y, st))
        for ind in dict.fromkeys(g.indicador):
            h = g[g.indicador == ind]
            pres = h[h.cenario == "presente"].iloc[0]
            fut = h[h.cenario != "presente"]
            ano_f = int(fut.ano.max())
            fut = fut[fut.ano == ano_f]
            linhas.append((y, pres, fut))
            rot.append(f"{ind} ({int(pres.ano)} → {ano_f})")
            ypos.append(y)
            y += 1
        y += 0.6
    fig, ax = E.nova_figura(10)
    for yy, pres, fut in linhas:
        xs = [pres.valor] + list(fut.valor)
        ax.hlines(yy, min(xs), max(xs), color=C["base"], lw=1.0, zorder=1)
        ax.scatter(pres.valor, yy, s=10, color=C["tinta"], marker="o", zorder=6)
        for _, f in fut.iterrows():
            c = str(f.cenario)
            if c.startswith("Otimista"):
                ax.scatter(f.valor, yy, s=30, facecolor="none", edgecolor=C["primaria"], marker="s", lw=1.1, zorder=5)
            elif c.startswith("Pessimista"):
                ax.scatter(f.valor, yy, s=22, color=C["laranja"], marker="^", zorder=4)
            else:
                ax.scatter(f.valor, yy, s=20, color=C["amarelo"], marker="D", edgecolor=C["tinta"], lw=0.4, zorder=4)
    ax.set_yticks(ypos, rot, fontsize=E.TAM_TEXTO - 1.5)
    # folga no topo: o título do primeiro grupo (em y = -0,75) encostava nos rótulos de faixa do eixo
    # superior (rodada A23); eixo invertido, de cima para baixo
    ax.set_ylim(max(ypos) + 0.7, -1.45)
    for yy, st in sep:
        ax.annotate(st, (0, yy - 0.75), xycoords=("axes fraction", "data"), fontsize=E.TAM_TEXTO - 1, color=C["tinta2"],
                    fontweight="bold", va="center")
    ax.set_xlim(0, 1)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", visible=True)
    for xv in (0.2, 0.4, 0.6, 0.8):
        ax.axvline(xv, color=C["grade"], lw=0.5, zorder=0)
    ax.set_xticks([0, 0.2, 0.4, 0.6, 0.8, 1.0], ["0", "0,2", "0,4", "0,6", "0,8", "1"])
    sec = ax.secondary_xaxis("top")
    sec.set_xticks([0.1, 0.3, 0.5, 0.7, 0.9], ["muito baixo", "baixo", "médio", "alto", "muito alto"])
    sec.tick_params(length=0, labelsize=E.TAM_TEXTO - 1.5, colors=C["tinta2"])
    sec.spines["top"].set_visible(False)
    ax.set_xlabel("Índice do AdaptaBrasil (0 a 1)")
    leg = [Line2D([], [], marker="o", ls="", color=C["tinta"], label="presente"),
           Line2D([], [], marker="s", ls="", markerfacecolor="white", markeredgecolor=C["primaria"], label="projeção otimista"),
           Line2D([], [], marker="^", ls="", color=C["laranja"], label="projeção pessimista"),
           Line2D([], [], marker="D", ls="", color=C["amarelo"], markeredgecolor=C["tinta"], label="nível de aquecimento global")]
    ax.legend(handles=leg, loc="center right", bbox_to_anchor=(1.0, 0.5), ncol=1, fontsize=E.TAM_TEXTO - 1.5,
              frameon=True, facecolor="white", edgecolor="none", framealpha=1)
    E.rodape(fig, "Fonte: MCTI, AdaptaBrasil (nível 2 de cada setor estratégico; projeção no ano mais distante disponível).")
    return fig, {"produto": [P / "risco-climatico_adaptabrasil_atual_municipal.csv"],
                 "fonte": "MCTI, AdaptaBrasil — Sistema de Informações e Análises sobre Impactos das Mudanças Climáticas",
                 "ativos": "RD08 (livre)"}


# ---------------------------------------------------------------- execução
MODO_GERADA = "gerada por script (scripts/figuras_livro)"
MODO_APOIO = "gerada por script (scripts/figuras_livro); material de apoio, fora da encomenda do livro"

FIGURAS = [
    ("fig_1-1_localizacao", "1", "1.1", M.fig_1_1),
    ("fig_1-2_relevo-hipsometria", "1", "1.2", M.fig_1_2),
    ("fig_1-3_pedologia", "1", "1.3", M.fig_1_3),
    ("fig_1-4_hidrografia-pocos", "1", "1.4", M.fig_1_4),
    ("fig_2-1_chuva-climatologia-mensal", "2", "2.1", fig_2_1),
    ("fig_2-2_chuva-anual-normais", "2", "2.2", fig_2_2),
    ("fig_2-3_temperatura-mensal", "2", "2.3", fig_2_3),
    ("fig_2-4_estado-da-rede", "2", "2.4", fig_2_4),
    ("fig_3-1_regua-faixas-cheias", "3", "3.1", M.fig_3_1),
    ("fig_3-2_maximas-anuais-regua", "3", "3.2", fig_3_2),
    ("fig_3-3_cota-tempo-de-retorno", "3", "3.3", fig_3_3),
    ("fig_3-4_esquema-zero-da-regua", "3", "3.4", M.fig_3_4),
    ("fig_4-1_uso-solo-2024", "4", "4.1", M.fig_4_1),
    ("fig_4-2_uso-solo-area-por-classe", "4", "4.2", fig_4_2),
    ("fig_4-3_area-urbanizada", "4", "4.3", fig_4_3),
    ("fig_4-4_areas-de-risco-inundacao", "4", "4.4", M.fig_4_4),
    # 5.2, 5.4 e 9.3 (era 9.4; rodada A37): antes cópias sem reprocessamento em pendentes_conferencia/
    ("fig_5-2_piramides-etarias", "5", "5.2", fig_5_2),
    ("fig_5-4_variacao-intraurbana", "5", "5.4", M.fig_5_4),
    ("fig_6-1_pib-por-setor", "6", "6.1", fig_6_1),
    ("fig_6-2_arroz-area-producao", "6", "6.2", fig_6_2),
    ("fig_6-3_emprego-por-setor", "6", "6.3", fig_6_3),
    ("fig_6-4_cadastro-unico-familias", "6", "6.4", fig_6_4),
    ("fig_7-2_obitos-internacoes", "7", "7.2", fig_7_2),
    ("fig_7-3_arboviroses", "7", "7.3", fig_7_3),
    ("fig_7-4_vigilancia-agua-amostras", "7", "7.4", fig_7_4),
    ("fig_8-1_cobertura-movel-setores", "8", "8.1", fig_8_1),
    ("fig_8-2_interrupcoes-energia", "8", "8.2", fig_8_2),
    ("fig_8-3_saneamento-snis-sinisa", "8", "8.3", fig_8_3),
    ("fig_8-4_malha-viaria-equipamentos", "8", "8.4", M.fig_8_4),
    ("fig_9-1_manchas-sgb-quatro-cotas", "9", "9.1", M.fig_9_1),
    # item renumerado em 2026-11-28 pela ordem de aparição no capítulo 9: 9.3 -> 9.2, 9.4 -> 9.3, 9.2 -> 9.4 (função, arquivo e item)
    ("fig_9-2_comparacao-delimitacoes", "9", "9.2", M.fig_9_2),
    # 9.3 em duas versões, só a regra de bairro muda; o livro usa a b (decisão registrada no lote 112), a a é comparação
    ("fig_9-3a_exposicao-por-bairro-setor-declarado", "9", "9.3", functools.partial(fig_9_3, regra="a")),
    ("fig_9-3b_exposicao-por-bairro-malha", "9", "9.3", functools.partial(fig_9_3, regra="b")),
    ("fig_9-4_agua-satelite-x-nivel", "9", "9.4", fig_9_4),
    ("fig_10-1_spi12", "10", "10.1", fig_10_1),
    ("fig_10-2_spi-decretos-estiagem", "10", "10.2", fig_10_2),
    ("fig_10-3_dias-secos-consecutivos", "10", "10.3", fig_10_3),
    ("fig_11-1_dias-maxima-35", "11", "11.1", fig_11_1),
    # 11.2 (rodada A31): a figura da encomenda é o painel padrão × dia extremo; as cenas individuais da rodada A29 ficam
    # como material de apoio, fora da encomenda (o 5º campo é o modo gravado no CSV de controle)
    ("fig_11-2_calor-superficie-urbano", "11", "11.2", M.fig_11_2_painel),
    ("fig_11-2a_calor-superficie_2016-01-23", "11", "11.2", functools.partial(M.fig_11_2, alvo="2016-01-23"), MODO_APOIO),
    ("fig_11-2b_calor-superficie_2022-01-07", "11", "11.2", functools.partial(M.fig_11_2, alvo="2022-01-07"), MODO_APOIO),
    ("fig_11-2c_calor-superficie_2026-01-02", "11", "11.2", functools.partial(M.fig_11_2, alvo="2026-01-02"), MODO_APOIO),
    ("fig_11-2d_calor-superficie_mediana-verao-2013-2026", "11", "11.2", functools.partial(M.fig_11_2, alvo="mediana"), MODO_APOIO),
    ("fig_11-3_focos-queimada", "11", "11.3", fig_11_3),
    ("fig_12-1_tendencia-dias-quentes", "12", "12.1", fig_12_1),
    ("fig_12-2_tendencia-maxima-rio", "12", "12.2", fig_12_2),
    ("fig_12-3_adaptabrasil-setores", "12", "12.3", fig_12_3),
]


CAMPOS_CSV = ["arquivo", "capitulo", "item", "produto_origem", "data_geracao", "fonte_a_citar", "ativos_registro", "modo"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--saida", required=True, type=Path, help="pasta das figuras (fora do repositório)")
    ap.add_argument("--so", nargs="*", help="prefixos de nome a gerar (ex.: fig_2-1)")
    a = ap.parse_args()
    hoje = date.today().isoformat()
    linhas, pendentes = [], []
    for nome, cap, item, fn, *modo in FIGURAS:
        if a.so and not any(nome.startswith(s) for s in a.so):
            continue
        try:
            fig, meta = fn(a.saida)
            E.salvar(fig, a.saida, nome)
            linhas.append({"arquivo": f"{nome}.png; {nome}.pdf", "capitulo": cap, "item": item,
                           "produto_origem": "; ".join(rel(p) for p in meta["produto"]),
                           "data_geracao": hoje, "fonte_a_citar": meta["fonte"], "ativos_registro": meta["ativos"],
                           "modo": modo[0] if modo else MODO_GERADA})
            logger.info("ok %s", nome)
        except Pendente as p:
            pendentes.append({"item": item, "nome": nome, "motivo": str(p)})
            logger.warning("pendente %s: %s", nome, p)
    # CSV de controle: com --so, atualiza só as linhas das figuras geradas agora e mantém as demais
    arq_csv, arq_pend = a.saida / "figuras_geradas.csv", a.saida / "figuras_pendentes.json"
    antigas, pend_antigas = [], []
    if arq_csv.exists():  # mantém as linhas das cópias (modo "cópia") e, com --so, as das figuras não refeitas
        with open(arq_csv, encoding="utf-8-sig", newline="") as f:
            antigas = list(csv.DictReader(f, delimiter=";"))
        if arq_pend.exists():
            pend_antigas = json.loads(arq_pend.read_text(encoding="utf-8"))
    feitos = {l["arquivo"] for l in linhas} | {f"{p['nome']}.png; {p['nome']}.pdf" for p in pendentes}
    if not a.so:  # rodada completa: descarta toda linha antiga de figura gerada por script
        feitos |= {f"{n}.png; {n}.pdf" for n, *_r in FIGURAS}
    ordem = {f"{n}.png; {n}.pdf": i for i, (n, *_r) in enumerate(FIGURAS)}
    def chave(l):
        c, i = (l.get("item") or "99.99").split(".")
        return (int(c), int(i), l["arquivo"])
    # cópia raster de um item agora gerado por script sai do CSV (rodada A21: 1.1, 3.1, 4.1 e 9.1)
    itens_gerados = {l["item"] for l in linhas}
    substituidas = [l for l in antigas if l["item"] in itens_gerados and l.get("modo", "").startswith("cópia")]
    for l in substituidas:
        logger.info("cópia substituída no CSV: %s (o arquivo antigo, se ainda existir, deve ser apagado à mão)", l["arquivo"])
    todas = sorted([l for l in antigas if l["arquivo"] not in feitos and l not in substituidas] + linhas, key=chave)
    if todas:
        with open(arq_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=CAMPOS_CSV, delimiter=";", extrasaction="ignore", restval="")
            w.writeheader()
            w.writerows(todas)
    nomes_feitos = {l["arquivo"].split(".png")[0] for l in linhas}
    pend = [p for p in pend_antigas if p["nome"] not in nomes_feitos and p["nome"] not in {q["nome"] for q in pendentes}] + pendentes
    arq_pend.write_text(json.dumps(pend, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"geradas": len(linhas), "pendentes": pendentes}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.exception("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
