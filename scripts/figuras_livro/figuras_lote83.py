"""
Figuras do lote 83 (fechamento do livro): 4.2, 8.1, 8.3, 8.4, 10.1, 10.2, 11.1, 11.2, 11.3, 12.1, 12.2, 12.3.

Mesmo contrato de scripts/figuras_livro/figuras_livro.py: cada função recebe a pasta de saída e devolve
(figura, metadados); o registro e a gravação (PNG 300 dpi + PDF) ficam em figuras_livro.py. Padrão visual de
estilo.py, altura dentro de ALTURAS_CM. Painel agrupado conta como UMA figura.

Nenhuma figura desenha ponto de endereço de domicílio. Os pontos da 8.4 são equipamentos (escolas com
coordenada do INEP, as 22 unidades ESF/UBS e os 9 equipamentos de mobilidade do Plano Diretor).
"""

from __future__ import annotations

import logging
from pathlib import Path

import geopandas as gpd
import matplotlib.dates as mdates
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
from matplotlib.ticker import FuncFormatter, MultipleLocator

import estilo as E
import mapas_livro as M
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))
from periodo_livro import ANO_FORA, FIM_TESTE  # noqa: E402
import functools  # noqa: E402
import json as _json  # noqa: E402
import janela_por_variavel as JV  # noqa: E402  (lote 122: janela por variável)
_COD = str(_json.loads((Path(__file__).resolve().parents[2] / "config" / "area_estudo.geojson").read_text(encoding="utf-8"))["features"][0]["properties"]["codarea"])
# Lote 127: a janela é apurada na primeira vez que for pedida (função com cache), não no import, para que o módulo
# importe num clone sem data/processed/. Mesmos valores de antes.
@functools.lru_cache(maxsize=None)
def fim_chuva() -> int:
    return JV.fim(_COD, "pr")


@functools.lru_cache(maxsize=None)
def fim_temp() -> int:
    return JV.fim(_COD, "Tmax")


@functools.lru_cache(maxsize=None)
def nota_chuva() -> str:
    ap_pr = JV.apurar(_COD, "pr")
    return (f"Chuva: série até {fim_chuva()}, último ano com pluviômetro de entrada "
            f"{'na célula' if ap_pr['estacoes_de_entrada_dentro_da_celula'] else 'na vizinhança'} do pixel urbano "
            f"(janela por variável)")


RAIZ = E.RAIZ
P, R, G = RAIZ / "data" / "processed", RAIZ / "data" / "raw", RAIZ / "data" / "geoportal"
C = E.CORES
log = logging.getLogger("figuras_livro.lote83")
FONTE_DWGD = "BR-DWGD v3.2.4 (Xavier et al., 2022)"
TEXTO_MK = "Mann-Kendall com correção de empates e declividade de Sen (IC 95 %), sem correção de autocorrelação"


def _rot(ax, x, y, texto, cor, dy=0, **kw):
    ax.annotate(texto, (x, y), xytext=(4, dy), textcoords="offset points", va="center", ha="left",
                fontsize=E.TAM_TEXTO - 1, color=cor, **kw)


def _reta_sen(ax, anos, y, r, cor, cor_ic, por=10):
    """Reta de Sen pela mediana (convenção de figuras_livro.fig_12_2) e faixa do IC 95 % da declividade."""
    b, lo, hi = (r[f"sen_por_{por}_anos"] / por, r[f"sen_ic95_inf_por_{por}_anos"] / por, r[f"sen_ic95_sup_por_{por}_anos"] / por)
    xm, ym = float(np.median(anos)), float(np.median(y))
    x = np.array([min(anos), max(anos)], dtype=float)
    ax.fill_between(x, ym + lo * (x - xm), ym + hi * (x - xm), color=cor_ic, alpha=0.35, lw=0, zorder=2)
    ax.plot(x, ym + b * (x - xm), color=cor, lw=1.5, zorder=5)
    return b, lo, hi


def _sinal(v, casas=1):
    s = E.num(v, casas)
    return ("+" + s if v > 0 else s).replace("-", "−")


# ======================================================================= 4.2
def fig_4_2(saida):
    arqs = {"c10": P / "uso-solo_mapbiomas-c10-v2_1985-2024_area-por-classe_anual.csv",
            "c11": P / "uso-solo_mapbiomas-c11-v3_1985-2025_area-por-classe_anual.csv"}
    w = {k: pd.read_csv(a).pivot_table(index="ano", columns="codigo_classe", values="area_km2", aggfunc="sum").fillna(0)
         for k, a in arqs.items()}
    for k in w:
        w[k]["soma_40_41"] = w[k].get(40, 0) + w[k].get(41, 0)
    paineis = [("(a) Formação Campestre e Mosaico de Usos", [(12, "Formação Campestre", C["primaria"], "o"),
                                                            (21, "Mosaico de Usos", C["laranja"], "s")]),
               ("(b) Arroz, Outras Lavouras Temporárias e a soma das duas",
                [("soma_40_41", "Arroz + Outras Lav. Temporárias", C["tinta"], "D"),
                 (40, "Arroz", C["primaria"], "o"), (41, "Outras Lavouras Temporárias", C["laranja"], "^")])]
    fig, axs = E.nova_figura(15, 2, 1, sharex=True, rodape_cm=0.95)
    for ax, (tit, series) in zip(axs, paineis):
        fins = []
        for cod, nome, cor, mk in series:
            for k, ls in (("c10", "-"), ("c11", "--")):
                y = w[k][cod] if cod in w[k] else None
                if y is None:
                    continue
                ult = int(y.index.max())
                nucleo = (y.index >= 1988) & (y.index < ult)
                ax.plot(y.index, y.values, color=cor, ls=ls, lw=1.1, alpha=0.3, zorder=2)  # série inteira, esmaecida
                ax.plot(y.index[nucleo], y.values[nucleo], color=cor, ls=ls, lw=1.3, zorder=3,
                        marker=mk if k == "c10" else None, markersize=2.2, markevery=5)
            fins.append((float(w["c11"][cod].iloc[-1]), nome, cor))
        for (yy, nome, cor), yl in zip(fins, _afastar([f[0] for f in fins], 0.07 * ax.get_ylim()[1])):
            ax.annotate(nome, (2025, yy), xytext=(2026.3, yl), textcoords="data", va="center", fontsize=E.TAM_TEXTO - 1,
                        color=cor, arrowprops=dict(arrowstyle="-", color=cor, lw=0.4))
        ax.set_title(tit, loc="left", fontsize=E.TAM_TEXTO, color=C["tinta"], pad=2)
        ax.set_ylabel("Área (km²)")
        ax.yaxis.set_major_formatter(FuncFormatter(E.milhar))
        ax.set_ylim(0, ax.get_ylim()[1] * 1.08)
        for a0, a1 in ((1984.5, 1987.5), (2023.5, 2025.5)):
            ax.axvspan(a0, a1, color=C["grade"], alpha=0.45, lw=0, zorder=0)
    axs[1].set_xlim(1984, 2036.5)
    for ax in axs:
        ax.spines["bottom"].set_bounds(1984, 2026)
    axs[1].set_xticks(range(1985, 2026, 5))
    axs[0].annotate("pontas esmaecidas", (1986, axs[0].get_ylim()[1] * 0.97), ha="center", va="top",
                    fontsize=E.TAM_TEXTO - 2, color=C["tinta2"])
    leg = [Line2D([], [], color=C["tinta"], ls="-", lw=1.3, label="Coleção 10, coverage_v2 (1985–2024)"),
           Line2D([], [], color=C["tinta"], ls="--", lw=1.3, label="Coleção 11, coverage_v3 (1985–2025)"),
           Patch(color=C["grade"], alpha=0.6, label="1985–1987 e último ano de cada coleção: esmaecidos")]
    axs[0].legend(handles=leg, loc="upper center", bbox_to_anchor=(0.42, 1.0), ncol=1, fontsize=E.TAM_TEXTO - 1.5)
    E.rodape(fig, "Fonte: Projeto MapBiomas, Coleções 10 (coverage_v2) e 11 (coverage_v3), via Google Earth Engine; município inteiro, "
                  "pixel de 30 m em EPSG:31981.\nAs coleções reclassificam parte da área entre Campestre, Mosaico e lavouras: não "
                  "emendar as duas linhas.")
    return fig, {"produto": list(arqs.values()),
                 "fonte": "Projeto MapBiomas, Coleção 10 (coverage_v2, 1985–2024) e Coleção 11 (coverage_v3, 1985–2025) da série anual de mapas de cobertura e uso da terra do Brasil",
                 "ativos": "série anual A79 (sem id no registro; derivada de CA08, livre)",
                 "registro": {"figura": "4.2", "rodada": "lote 83", "substitui_arquivo": "fig_4-2_uso-solo-area-por-classe (versão de 6 painéis, Coleção 10 de 5 em 5 anos)"}}


# ======================================================================= 5.1 (lote 86)
ARQ_POP_SERIE = RAIZ / "docs" / "dinamica_populacional" / "tabelas" / "populacao-sexo-situacao_ibge-censo_1970-2022_municipal.csv"


def fig_5_1(saida):
    """População total, urbana e rural, Censos 1970–2022: a mesma tabela da figura antiga (edição A4 de
    dinamica_populacional_serie_longa.py), agora no padrão do livro. Três quadros lado a lado, escala própria em cada um;
    linha cheia = como publicado (território de cada Censo); tracejada = território constante, só onde difere."""
    pop = pd.read_csv(ARQ_POP_SERIE).sort_values("ano")
    anos = pop.ano.astype(int).tolist()
    difere = pop[(pop.total_constante - pop.total_publicado).abs() > 0].ano.astype(int).tolist()
    fig, axs = E.nova_figura(10, 1, 3, rodape_cm=1.15)
    valores = {}
    for ax, (col, tit) in zip(axs, (("total", "(a) Total"), ("urbana", "(b) Urbana"), ("rural", "(c) Rural"))):
        p, t = pop[f"{col}_publicado"].to_numpy(), pop[f"{col}_constante"].to_numpy()
        ax.plot(anos, p, "-o", color=C["primaria"], lw=1.3, markersize=3.2, zorder=3)
        if difere:
            i0 = max(anos.index(difere[0]) - 1, 0)  # a tracejada parte do último Censo em que as séries coincidem
            ax.plot(anos[i0:], t[i0:], "--", color=C["laranja"], lw=1.1, zorder=2)
            ax.plot(difere, [t[anos.index(a)] for a in difere], "s", color=C["laranja"], markerfacecolor="white",
                    markersize=3.2, markeredgewidth=0.9, zorder=3)
        lo, hi = float(np.nanmin([p, t])), float(np.nanmax([p, t]))
        folga = 0.28 * (hi - lo)
        for j, a in enumerate(anos):
            dois = a in difere
            cima_t = t[j] >= p[j]
            caixa = dict(boxstyle="square,pad=0.08", facecolor="white", edgecolor="none", alpha=0.9)
            ax.annotate(E.num(p[j] / 1000, 1), (a, p[j]), xytext=(0, -6 if (dois and cima_t) else 5), textcoords="offset points",
                        ha="center", va="top" if (dois and cima_t) else "bottom", fontsize=E.TAM_TEXTO - 2.3, color=C["primaria"],
                        bbox=caixa, zorder=6)
            if dois:
                ax.annotate(E.num(t[j] / 1000, 1), (a, t[j]), xytext=(0, 5 if cima_t else -6), textcoords="offset points",
                            ha="center", va="bottom" if cima_t else "top", fontsize=E.TAM_TEXTO - 2.3, color=C["laranja"],
                            bbox=caixa, zorder=6)
        ax.set_ylim(lo - folga, hi + folga)
        ax.set_xlim(anos[0] - 6, anos[-1] + 6)
        ax.set_xticks(anos, [str(a) for a in anos])
        ax.tick_params(axis="x", labelsize=E.TAM_TEXTO - 2.3)
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: E.num(v / 1000, 0)))
        ax.set_title(tit, loc="left", fontsize=E.TAM_TEXTO, color=C["tinta"], pad=2)
        valores[col] = {"publicado": {a: int(round(v)) for a, v in zip(anos, p)},
                        "constante": {a: int(round(v)) for a, v in zip(anos, t)}}
    axs[0].set_ylabel("Mil habitantes")
    leg = [Line2D([], [], color=C["primaria"], marker="o", lw=1.3, markersize=3.2, label="como publicado (território de cada Censo)")]
    if difere:
        ult = max(a for a in anos if a < difere[0])
        leg.append(Line2D([], [], color=C["laranja"], ls="--", marker="s", markerfacecolor="white", lw=1.1, markersize=3.2,
                          label=f"território constante (com Barra do Quaraí, desmembrada depois de {ult})"))
    fig.legend(handles=leg, loc="lower center", ncol=2, fontsize=E.TAM_TEXTO - 1.5, bbox_to_anchor=(0.5, 0.075), frameon=False)
    fig.get_layout_engine().set(rect=(0, 0.17, 1, 0.83))
    E.rodape(fig, f"Fonte: IBGE, Censos Demográficos {anos[0]} a {anos[-1]} (SIDRA 202; 2022: 9923). Valores em mil habitantes. "
                  "Cada quadro tem escala vertical própria.")
    return fig, {"produto": [ARQ_POP_SERIE],
                 "fonte": "IBGE, Censos Demográficos 1970 a 2022 (SIDRA, tabelas 202 e 9923); série em território constante somando Barra do Quaraí (4301875)",
                 "ativos": "PD01 (livre); PD02 (livre)",
                 "registro": {"figura": "5.1", "rodada": "lote 86; legenda corrigida no lote 87 (desmembrada)", "valores": valores, "censos_com_territorio_diferente": difere,
                              "substitui_arquivo": "fig_5-1_populacao-total-urbana-rural.png (cópia raster da edição A4 de "
                                                   "scripts/processamento/dinamica_populacional_serie_longa.py, rodada A20)"}}


# ======================================================================= 4.3 (lote 84)
def fig_4_3(saida):
    """Área urbanizada (classe 24) na mesma série anual da 4.2: C10 v2 contínua, C11 v3 tracejada, pontas esmaecidas."""
    arqs = {"c10": P / "uso-solo_mapbiomas-c10-v2_1985-2024_area-por-classe_anual.csv",
            "c11": P / "uso-solo_mapbiomas-c11-v3_1985-2025_area-por-classe_anual.csv"}
    fig, ax = E.nova_figura(9, rodape_cm=0.95)
    fins, regs = [], {}
    for k, ls, nome in (("c10", "-", "Coleção 10"), ("c11", "--", "Coleção 11")):
        d = pd.read_csv(arqs[k])
        y = d[d.codigo_classe == 24].set_index("ano")["area_km2"].sort_index()
        ult = int(y.index.max())
        nucleo = (y.index >= 1988) & (y.index < ult)
        ax.plot(y.index, y.values, color=C["primaria"], ls=ls, lw=1.1, alpha=0.3, zorder=2)
        ax.plot(y.index[nucleo], y.values[nucleo], color=C["primaria"], ls=ls, lw=1.4, zorder=3,
                marker="o" if k == "c10" else None, markersize=2.2, markevery=5)
        fins.append((ult, float(y.iloc[-1]), f"{nome}: {E.num(y.iloc[-1])} km² em {ult}"))
        regs[k] = {"inicio": [int(y.index[0]), round(float(y.iloc[0]), 2)], "fim": [ult, round(float(y.iloc[-1]), 2)]}
    for (x, v, txt), yl in zip(fins, _afastar([f[1] for f in fins], 1.6)):
        ax.annotate(txt, (x, v), xytext=(2026.3, yl), textcoords="data", va="center", fontsize=E.TAM_TEXTO - 1, color=C["primaria"],
                    arrowprops=dict(arrowstyle="-", color=C["primaria"], lw=0.4))
    for a0, a1 in ((1984.5, 1987.5), (2023.5, 2025.5)):
        ax.axvspan(a0, a1, color=C["grade"], alpha=0.45, lw=0, zorder=0)
    ax.set_ylim(0, max(f[1] for f in fins) * 1.25)
    ax.set_ylabel("Área urbanizada (km²)")
    ax.set_xlim(1984, 2037)
    ax.spines["bottom"].set_bounds(1984, 2026)
    ax.set_xticks(range(1985, 2026, 5))
    leg = [Line2D([], [], color=C["primaria"], ls="-", marker="o", markersize=2.2, label="Coleção 10, coverage_v2 (1985–2024)"),
           Line2D([], [], color=C["primaria"], ls="--", label="Coleção 11, coverage_v3 (1985–2025)"),
           Patch(color=C["grade"], alpha=0.6, label="1985–1987 e último ano de cada coleção: esmaecidos")]
    ax.legend(handles=leg, loc="upper left", fontsize=E.TAM_TEXTO - 1.5)
    E.rodape(fig, "Fonte: Projeto MapBiomas, Coleções 10 (coverage_v2) e 11 (coverage_v3), classe Área Urbanizada (24), município inteiro,\n"
                  "pixel de 30 m em EPSG:31981 (série anual da 4.2). As coleções não se emendam.")
    return fig, {"produto": list(arqs.values()),
                 "fonte": "Projeto MapBiomas, Coleções 10 (coverage_v2) e 11 (coverage_v3), classe Área Urbanizada",
                 "ativos": "série anual A79 (sem id no registro; derivada de CA08, livre)",
                 "registro": {"figura": "4.3", "rodada": "lote 84", "classe": 24, "valores_km2": regs,
                              "substitui_arquivo": "fig_4-3_area-urbanizada (Coleção 10 de 5 em 5 anos, produto uso-solo_mapbiomas_serie-temporal_area-por-classe.csv)"}}


def _afastar(valores, gap):
    ordem = np.argsort(valores)
    pos = np.array(valores, dtype=float)
    for k in range(1, len(ordem)):
        i, j = ordem[k], ordem[k - 1]
        if pos[i] - pos[j] < gap:
            pos[i] = pos[j] + gap
    return list(pos)


# ======================================================================= 8.1
FAIXAS_COB = [(0, 25, "> 0 a < 25 %", "#f3d9a4"), (25, 50, "25 a < 50 %", "#e6a35a"), (50, 75, "50 a < 75 %", "#8fb9c9"),
              (75, 100, "75 a < 100 %", "#3d8aa8"), (100, 100.01, "100 %", "#17506a")]


def _faixa(v):
    if pd.isna(v):
        return "sem dado"
    if v >= 100:
        return "100 %"
    for lo, hi, nome, _ in FAIXAS_COB[:-1]:
        if lo <= v < hi and v > 0:
            return nome
    return "0 %"


def fig_8_1(saida):
    arq = G / "cobertura-movel-anatel.geojson"
    g = M.ler(arq)
    col = "cobertura_pct_202606"
    g["faixa"] = g[col].map(_faixa)
    if (g["faixa"] == "0 %").any():
        log.warning("8.1: setor com 0 %% (faixa não prevista no capítulo)")
    mun = M.municipio()
    cores = {n: c for _, _, n, c in FAIXAS_COB}
    fig, axd = E.nova_figura(12, mosaico=[["mun", "urb"], ["mun", "leg"]], width_ratios=[1.55, 1], height_ratios=[1.25, 1])
    # recorte urbano: envoltória dos bairros do IBGE 2022 (TB02)
    ux0, uy0, ux1, uy1 = M.ler(G / "bairros.geojson").total_bounds
    for ax, urbano in ((axd["mun"], False), (axd["urb"], True)):
        E.eixo_mapa(ax)
        for nome, cor in cores.items():
            s = g[g["faixa"] == nome]
            if len(s):
                s.plot(ax=ax, color=cor, edgecolor="white", lw=0.15 if urbano else 0.25, zorder=2)
        sd = g[g["faixa"] == "sem dado"]
        if len(sd):
            sd.plot(ax=ax, facecolor="white", edgecolor=C["tinta2"], hatch="////", lw=0.3, zorder=2)
        M.limite(ax, mun, lw=0.6)
    M.enquadrar(axd["mun"], mun)
    m = 600
    axd["urb"].set_xlim(ux0 - m, ux1 + m)
    axd["urb"].set_ylim(uy0 - m, uy1 + m)
    axd["mun"].add_patch(Rectangle((ux0 - m, uy0 - m), ux1 - ux0 + 2 * m, uy1 - uy0 + 2 * m, fill=False, edgecolor=C["tinta"], lw=0.7, zorder=8))
    axd["urb"].set_title("área urbana (detalhe)", loc="left", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta2"], pad=2)
    E.barra_escala(axd["mun"], 20)
    E.barra_escala(axd["urb"], 2)
    E.seta_norte(axd["mun"], pos=(0.94, 0.90))
    E.nota_crs(axd["mun"])
    area = g.assign(a=g.geometry.area / 1e6).groupby("faixa").agg(n=("a", "size"), km2=("a", "sum"))
    tot = area["km2"].sum()
    hand = []
    for nome, cor in cores.items():
        n = int(area.loc[nome, "n"]) if nome in area.index else 0
        k = float(area.loc[nome, "km2"]) if nome in area.index else 0.0
        hand.append(Patch(facecolor=cor, edgecolor="white",
                          label=f"{nome}: {n} {'setor' if n == 1 else 'setores'}, {E.num(100 * k / tot, 1)} % da área"))
    n_sd = int(area.loc["sem dado", "n"]) if "sem dado" in area.index else 0
    k_sd = float(area.loc["sem dado", "km2"]) if "sem dado" in area.index else 0.0
    hand.append(Patch(facecolor="white", edgecolor=C["tinta2"], hatch="////", lw=0.3,
                      label=f"sem dado: {n_sd} setores, {E.num(100 * k_sd / tot, 1)} % da área"))
    axd["leg"].axis("off")
    axd["leg"].legend(handles=hand, loc="center left", fontsize=E.TAM_TEXTO - 1.5, frameon=False,
                      title="População coberta por alguma tecnologia\n(ANATEL, 06/2026, todas as operadoras)",
                      title_fontsize=E.TAM_TEXTO - 1.5, alignment="left")
    E.rodape(fig, "Fonte: ANATEL, cobertura móvel por setor censitário, trimestre 06/2026; IBGE, setores do Censo 2022. "
                  "Medida populacional: não é área com sinal.")
    return fig, {"produto": [arq, G / "bairros.geojson"],
                 "fonte": "ANATEL, Cobertura móvel por setor censitário (trimestre 06/2026, todas as tecnologias); IBGE, malha de setores do Censo 2022",
                 "ativos": "IF02 (livre); TB02 (livre, só o enquadramento do detalhe)",
                 "registro": {"figura": "8.1", "rodada": "lote 83", "substitui_arquivo": "fig_8-1_cobertura-movel-setores (gráfico de dispersão)",
                              "faixas": [f[2] for f in FAIXAS_COB] + ["sem dado"]}}


# ======================================================================= 8.3
def fig_8_3(saida):
    sn = pd.read_csv(P / "saneamento_snis_2020-2022_municipal.csv")
    si = pd.read_csv(P / "saneamento_sinisa_2023-2024_municipal.csv")
    for d in (sn, si):
        d["v"] = pd.to_numeric(d["valor"], errors="coerce")
    series = [  # nome, código SNIS, código SINISA, cor, marcador, traço
        ("água, total", "IN055", "IAG0001", C["primaria"], "o", "-"),
        ("água, urbano", "IN023", "IAG0002", C["primaria"], "s", "--"),
        ("água, rural", None, "IAG0003", C["primaria"], "^", ":"),
        ("esgoto, total", "IN056", "IES0001", C["tinta"], "o", "-"),
        ("esgoto, urbano", "IN024", "IES0002", C["tinta"], "s", "--"),
        ("esgoto, rural", None, "IES0003", C["tinta"], "^", ":"),
        ("perdas na distribuição", "IN049", "IAG2013", C["laranja"], "D", "-"),
    ]
    fig, (a1, a2) = E.nova_figura(10, 1, 2, sharey=True, width_ratios=[3, 2.6], rodape_cm=0.95)
    faltas = {"SNIS": [], "SINISA": []}
    fins = []
    for ax, d, anos, idx, sist in ((a1, sn, [2020, 2021, 2022], 1, "SNIS"), (a2, si, [2023, 2024], 2, "SINISA")):
        for nome, c1, c2, cor, mk, ls in series:
            cod = (c1, c2)[idx - 1]
            if cod is None:
                faltas[sist].append(f"{nome} (sem indicador)")
                continue
            y = d[d.codigo == cod].set_index("ano_referencia")["v"].reindex(anos)
            for a, v in y.items():
                if pd.isna(v):
                    faltas[sist].append(f"{nome} {a}")
            ax.plot(y.index, y.values, color=cor, marker=mk, ls=ls, lw=1.1, markersize=3.2,
                    markerfacecolor=cor if "total" in nome or "perdas" in nome else "white")
            ult = y.dropna()
            if len(ult) and ax is a2:
                fins.append((float(ult.iloc[-1]), f"{nome} {E.num(ult.iloc[-1])}", cor))
        ax.set_xticks(anos)
        ax.set_xlim(anos[0] - 0.35, anos[-1] + (0.35 if ax is a1 else 1.9))
        ax.spines["bottom"].set_bounds(anos[0] - 0.35, anos[-1] + 0.35)
        ax.set_title(f"({'a' if ax is a1 else 'b'}) {sist} {anos[0]}–{anos[-1]}", loc="left", fontsize=E.TAM_TEXTO, color=C["tinta"], pad=2)
    a1.set_ylim(-3, 105)
    a1.set_ylabel("Percentual (%)")
    for (yy, txt, cor), yl in zip(fins, _afastar([f[0] for f in fins], 4.2)):
        a2.annotate(txt, (2024, yy), xytext=(2024.25, yl), textcoords="data", va="center", fontsize=E.TAM_TEXTO - 1.5, color=cor,
                    arrowprops=dict(arrowstyle="-", color=cor, lw=0.3))
    leg = [Line2D([], [], color=C["primaria"], lw=1.1, label="água"), Line2D([], [], color=C["tinta"], lw=1.1, label="esgoto"),
           Line2D([], [], color=C["laranja"], lw=1.1, marker="D", label="perdas na distribuição"),
           Line2D([], [], color=C["tinta2"], ls="-", marker="o", label="total"),
           Line2D([], [], color=C["tinta2"], ls="--", marker="s", markerfacecolor="white", label="urbano"),
           Line2D([], [], color=C["tinta2"], ls=":", marker="^", markerfacecolor="white", label="rural")]
    a1.legend(handles=leg, loc="lower left", ncol=2, fontsize=E.TAM_TEXTO - 1.5)
    E.rodape(fig, "Fonte: MCID, SNIS 2020–2022 (IN055, IN023, IN056, IN024, IN049) e SINISA 2023–2024 (IAG0001–3, IES0001–3, IAG2013); BRK Ambiental.\n"
                  "Sistemas e definições diferentes: os painéis não formam série. Sem dado: rural no SNIS, esgoto no SINISA 2023, urbano no SNIS 2022.")
    return fig, {"produto": [P / "saneamento_snis_2020-2022_municipal.csv", P / "saneamento_sinisa_2023-2024_municipal.csv"],
                 "fonte": "Ministério das Cidades, SNIS (2020–2022) e SINISA (2023–2024), prestador BRK Ambiental - Uruguaiana S.A.",
                 "ativos": "IF09 (livre)",
                 "registro": {"figura": "8.3", "rodada": "lote 83", "valores_ausentes": faltas,
                              "substitui_arquivo": "fig_8-3_saneamento-snis-sinisa (série contínua 2020–2024)"}}


# ======================================================================= 8.4
AZUIS_COTA = M.AZUIS_COTA


def fig_8_4(saida):
    arq_c, arq_dnit, arq_osm = G / "cotas-inundacao.geojson", G / "malha-viaria-dnit.geojson", G / "malha-viaria.geojson"
    arq_int = P / "acessibilidade_inundacao" / "trechos-interrompidos-cotas_osm-sgb_atual_linhas.gpkg"
    arq_esc, arq_ubs = G / "escolas-inep.geojson", G / "unidades-saude-esf-ubs.geojson"
    arq_mob = P / "vetorizado" / "equipamentos-de-mobilidade_plano-diretor-uruguaiana_2013_vetorial_extraido-de-pdf.gpkg"
    arq_x = P / "malha-dnit-x-manchas_dnit-sgb_202607A_cota.csv"
    arq_ag = R / "vetor" / "hidrografia-area-agua_osm_atual_vetorial.gpkg"
    mun = M.municipio()
    cg = M.ler(arq_c)
    cg["geometry"] = cg.geometry.buffer(0)
    d = cg.dissolve("cota_cm").sort_index()
    K = [int(k) for k in d.index]
    cum = {k: d.loc[K[: i + 1], "geometry"].union_all() for i, k in enumerate(K)}
    dnit = gpd.clip(M.ler(arq_dnit), mun)
    osm = gpd.clip(M.ler(arq_osm), mun)
    hw = osm["highway"].astype(str)
    princ = hw.str.contains("trunk|primary|secondary|tertiary")
    intr = M.ler(arq_int)
    intr = intr[intr["int_1252"].astype(bool)]
    # DNIT dentro da mancha cumulativa da maior cota (o mesmo cruzamento do produto malha-dnit-x-manchas)
    dnit_in = gpd.GeoSeries([dnit.geometry.union_all().intersection(cum[K[-1]])], crs=M.CRS)
    esc = gpd.clip(M.ler(arq_esc)[["geometry"]], mun)  # só a geometria: nenhum atributo de endereço entra na figura
    ubs = gpd.clip(M.ler(arq_ubs)[["geometry"]], mun)
    mob = gpd.clip(M.ler(arq_mob)[["geometry"]], mun)
    agua = gpd.clip(M.ler(arq_ag), mun.buffer(3000))
    x = pd.read_csv(arq_x)
    km_dnit = float(x[(x.nivel == "agregado") & (x.cota_cm == K[-1])]["km_dentro_da_mancha"].iloc[0])

    fig, axd = E.nova_figura(15, mosaico=[["mun", "urb"], ["leg", "urb"]], width_ratios=[1, 1.32], height_ratios=[1, 1.15], rodape_cm=0.95)
    pts = pd.concat([esc.geometry, ubs.geometry])
    nucleo = pts[pts.distance(pts.union_all().centroid) < 8000]
    ux0, uy0, ux1, uy1 = nucleo.total_bounds
    cx0, cy0, cx1, cy1 = cum[K[-1]].intersection(mun.union_all().buffer(2000)).bounds
    ux0, uy0, ux1, uy1 = min(ux0, cx0 + 0), min(uy0, uy0), max(ux1, ux1), max(uy1, uy1)
    lado = max(ux1 - ux0, uy1 - uy0) * 1.08
    cx, cy = (ux0 + ux1) / 2, (uy0 + uy1) / 2
    for ax, urbano in ((axd["mun"], False), (axd["urb"], True)):
        E.eixo_mapa(ax)
        ax.set_facecolor(M.VIZINHO)
        mun.plot(ax=ax, color=M.TERRA, edgecolor="none", zorder=0)
        for k, cor in zip(K[::-1], AZUIS_COTA[::-1]):
            gpd.GeoSeries([cum[k]], crs=M.CRS).plot(ax=ax, color=cor, edgecolor="none", alpha=0.85, zorder=1)
        agua.plot(ax=ax, color="#b9c3cc", alpha=0.55, edgecolor="none", zorder=1.5)
        (osm if urbano else osm[princ]).plot(ax=ax, color=C["contexto"], lw=0.25 if urbano else 0.4, zorder=2)
        dnit.plot(ax=ax, color=C["tinta"], lw=1.8 if urbano else 1.4, zorder=3)
        if len(intr):
            intr.plot(ax=ax, color=C["destaque"], lw=1.3 if urbano else 0.9, zorder=4)
        dnit_in.plot(ax=ax, color=C["amarelo"], lw=2.6, zorder=4.5)
        esc.plot(ax=ax, marker="s", markersize=9 if urbano else 5, color=C["amarelo"], edgecolor=C["tinta"], linewidth=0.3, zorder=6)
        ubs.plot(ax=ax, marker="o", markersize=11 if urbano else 6, color=C["primaria"], edgecolor="white", linewidth=0.4, zorder=7)
        mob.plot(ax=ax, marker="^", markersize=16 if urbano else 9, color="white", edgecolor=C["tinta"], linewidth=0.6, zorder=8)
        M.limite(ax, mun, lw=0.6)
    M.enquadrar(axd["mun"], mun)
    alto = lado * 1.28  # detalhe em retrato: ocupa a altura da coluna direita
    axd["urb"].set_xlim(cx - lado / 2, cx + lado / 2)
    axd["urb"].set_ylim(cy - alto / 2, cy + alto / 2)
    axd["mun"].add_patch(Rectangle((cx - lado / 2, cy - alto / 2), lado, alto, fill=False, edgecolor=C["tinta"], lw=0.7, zorder=9))
    axd["mun"].set_title("(a) município", loc="left", fontsize=E.TAM_TEXTO - 1, color=C["tinta"], pad=2)
    axd["urb"].set_title("(b) área urbana", loc="left", fontsize=E.TAM_TEXTO - 1, color=C["tinta"], pad=2)
    if "vl_br" in dnit:
        for br, gg in dnit.dissolve("vl_br").iterrows():
            pt = gg.geometry.interpolate(0.5, normalized=True)
            axd["mun"].text(pt.x, pt.y, f"BR-{int(float(br)):03d}", fontsize=E.TAM_TEXTO - 2.5, color=C["tinta"], fontweight="bold",
                            ha="center", va="center", zorder=10,
                            bbox=dict(boxstyle="round,pad=0.1", facecolor="white", edgecolor="none", alpha=0.85))
    E.barra_escala(axd["mun"], 20)
    E.barra_escala(axd["urb"], 2)
    E.seta_norte(axd["mun"], pos=(0.94, 0.90))
    E.nota_crs(axd["urb"])
    leg = [Patch(facecolor=cor, label=f"mancha cumulativa até {E.milhar(k)} cm") for k, cor in zip(K, AZUIS_COTA)]
    leg += [Line2D([], [], color=C["tinta"], lw=1.6, label="rodovia federal (DNIT, SNV 202607A)"),
            Line2D([], [], color=C["contexto"], lw=0.8, label="vias (OpenStreetMap)"),
            Line2D([], [], color=C["destaque"], lw=1.3, label=f"trecho OSM interrompido até 1.252 cm ({len(intr)})"),
            Line2D([], [], color=C["amarelo"], lw=2.6, label=f"DNIT dentro da mancha: {E.num(km_dnit, 2)} km (Ponte Internacional)"),
            Line2D([], [], marker="s", ls="", color=C["amarelo"], markeredgecolor=C["tinta"], markeredgewidth=0.3,
                   label=f"escola com coordenada (INEP, {len(esc)} de 92)"),
            Line2D([], [], marker="o", ls="", color=C["primaria"], markeredgecolor="white", label=f"unidade ESF/UBS ({len(ubs)})"),
            Line2D([], [], marker="^", ls="", color="white", markeredgecolor=C["tinta"], label=f"equipamento de mobilidade, Plano Diretor ({len(mob)})")]
    axd["leg"].axis("off")
    axd["leg"].legend(handles=leg, loc="upper left", ncol=1, fontsize=E.TAM_TEXTO - 2, frameon=False, borderaxespad=0)
    E.rodape(fig, "Fonte: SGB; DNIT, SNV 202607A; © OpenStreetMap (ODbL), trechos interrompidos calculados pelo projeto; INEP; CNES revisado (2026);\n"
                  "Plano Diretor (LC 3/2014), Mapa 2, pontos extraídos do PDF (não oficiais). Sem endereço de domicílio. A mancha não dá a profundidade.")
    return fig, {"produto": [arq_c, arq_dnit, arq_osm, arq_int, arq_esc, arq_ubs, arq_mob, arq_x, arq_ag],
                 "fonte": ("SGB, manchas de inundação por cota (Uruguaiana); DNIT, Sistema Nacional de Viação (202607A); © colaboradores do "
                           "OpenStreetMap (ODbL); INEP, Catálogo de Escolas; Ministério da Saúde, CNES (cadastro revisado pelo projeto); "
                           "Plano Diretor de Uruguaiana (LC 3/2014), Mapa 2"),
                 "ativos": ("IN01 (livre); IF05 (livre); IF04 (livre); SA11 (conferido pelo responsável em 2026-11-27); IF03 (livre); "
                            "SA01 (livre, selo em_confirmacao); TB23 (conferido pelo responsável em 2026-11-27); TB09 (livre)"),
                 "registro": {"figura": "8.4", "rodada": "lote 83; rodapé sem a pendência no lote 98 (conferência de 2026-11-27); sem jargão no lote 99",
                              "substitui_arquivo": "fig_8-4_malha-viaria-equipamentos (sem manchas)",
                              "pontos": {"escolas": len(esc), "unidades_saude": len(ubs), "mobilidade": len(mob)},
                              "trechos_osm_interrompidos_1252": len(intr), "km_dnit_na_mancha_1252": km_dnit}}


# ======================================================================= 10.1
FAIXAS_SPI = [(-1.5, -1.0, "seca moderada", "#FDE7B0"), (-2.0, -1.5, "seca severa", "#F7C3A3"), (-3.5, -2.0, "seca extrema", "#EBA3A6")]


def fig_10_1(saida):
    arq = P / "spi_br-dwgd-merge_1961-2026_mensal.csv"
    arq_d = P / "decretos-tres-niveis_consolidado_2014-2026_evento.csv"
    s = pd.read_csv(arq, parse_dates=["mes"])
    s = s[(s.fonte == "br-dwgd") & (s.escala_meses == 12)].set_index("mes")["spi"].loc["1962-01-01":"2025-12-31"]
    dec = pd.read_csv(arq_d)
    dec = dec[dec.tipo_evento == "estiagem"]
    atos = sorted(pd.to_datetime(dec.data_evento))
    fig, axd = E.nova_figura(12, mosaico=[["s"], ["n"]], height_ratios=[4.2, 1], sharex=True, rodape_cm=1.3)  # rodapé de 3 linhas (lote 91)
    ax, an = axd["s"], axd["n"]
    for lo, hi, nome, cor in FAIXAS_SPI:
        ax.axhspan(lo, hi, color=cor, lw=0, zorder=0)
        ax.annotate(nome, (1.002, (lo + hi) / 2 if lo > -3 else -2.45), xycoords=("axes fraction", "data"), va="center",
                    fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"])
    ax.axhline(0, color=C["base"], lw=0.6, zorder=1)
    cores = np.where(s.values <= -1, C["destaque"], np.where(s.values < 0, C["contexto"], C["primaria"]))
    no_teste = s.index.year <= fim_chuva()  # lote 122: o SPI sai da chuva; vai até o ano terminal da chuva
    ax.bar(s.index[no_teste], s.values[no_teste], width=31, color=cores[no_teste], lw=0, zorder=2)
    ax.bar(s.index[~no_teste], s.values[~no_teste], width=31, color=cores[~no_teste], alpha=0.3, lw=0, zorder=2)
    if (~no_teste).any():
        ax.annotate(f"{fim_chuva() + 1}:\nsem\nestação", (s.index[~no_teste][0], 2.75), ha="left", va="top",
                    xytext=(3, 0), textcoords="offset points", fontsize=E.TAM_TEXTO - 2.5, color=C["tinta2"], zorder=6)
    for k, dt in enumerate(atos):
        ax.axvline(dt, color=C["tinta"], lw=0.8, ls="--", zorder=3)
        ax.annotate(f"ato {dt:%m/%Y}", (dt, 3.1 - 0.42 * k), ha="right", va="top", fontsize=E.TAM_TEXTO - 2,
                    color=C["tinta"], xytext=(-2, 0), textcoords="offset points", zorder=6,
                    bbox=dict(boxstyle="square,pad=0.1", facecolor="white", edgecolor="none"))
    ax.set_ylim(-3.3, 3.2)
    ax.set_ylabel("SPI-12 (adimensional)")
    ax.annotate("linhas tracejadas: os quatro atos de estiagem (decreto municipal, 2020–2025)", (0.0, 1.01), xycoords="axes fraction",
                fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"], va="bottom")
    m = (s <= -1).groupby(s.index.year).sum()
    for dentro_teste, alfa in ((m.index <= fim_chuva(), 1.0), (m.index > fim_chuva(), 0.3)):
        an.bar(pd.to_datetime([f"{a}-07-01" for a in m.index[dentro_teste]]), m.values[dentro_teste], width=300,
               color=C["destaque"], alpha=alfa, lw=0, zorder=2)
    # lote 122: menor p das tendências do SPI (3 escalas × 5 variáveis) no produto da janela por variável, 3 casas
    arq_seca = P / f"clima_br-dwgd-tendencia-seca-spi_1962-{fim_chuva()}_anual.csv"
    cons = pd.read_csv(arq_seca)
    cons = cons[cons.papel == "janela por variável"]
    if not cons.periodo.str.endswith(str(fim_chuva())).all():
        raise ValueError("SPI fora da janela da chuva")
    p_min = float(cons.mk_p.min())
    p_txt = E.num(p_min, 3)
    an.set_ylim(0, 12)
    an.set_yticks([0, 6, 12])
    an.set_ylabel("meses\nem seca", fontsize=E.TAM_TEXTO - 1.5)
    for dt in atos:
        an.axvline(dt, color=C["tinta"], lw=0.8, ls="--", zorder=3)
    an.xaxis.set_major_locator(mdates.YearLocator(10))
    an.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    an.set_xlim(pd.Timestamp("1961-10-01"), pd.Timestamp("2026-03-01"))
    E.rodape(fig, f"Fonte: SPI-12 do projeto, chuva média municipal do {FONTE_DWGD}, calibração 1991–2020; atos: Prefeitura, DOE-RS e S2ID.\n"
                  f"Vermelho: SPI ≤ −1. Faixa de baixo: meses do ano com SPI-12 ≤ −1. Sem tendência detectável em nenhuma escala, "
                  f"1962–{fim_chuva()} (menor p = {p_txt}).\n{nota_chuva()}.")
    return fig, {"produto": [arq, arq_d, arq_seca],
                 "fonte": "Índice de Precipitação Padronizado (McKee et al., 1993) sobre Xavier et al. (2022), BR-DWGD v3.2.4; atos de estiagem: Prefeitura de Uruguaiana, DOE-RS e MIDR/S2ID",
                 "ativos": "CA21 (livre); CA19 (livre); RD01 (livre)",
                 "registro": {"figura": "10.1", "rodada": "lote 83; janela de teste até 2024 no lote 91; janela por variável no lote 122",
                              "atos": [f"{d:%Y-%m-%d}" for d in atos],
                              "menor_p_spi": p_min, "janela_teste_spi": f"1962-{fim_chuva()}", "janela_por_variavel": nota_chuva(),
                              "substitui_arquivo": "fig_10-1_spi12 e fig_10-2_spi-decretos-estiagem (unidas)"}}


# ======================================================================= 10.2
def fig_10_2(saida):
    arq = P / "arroz-area-plantada-colhida_ibge-pam5457_1974-2025_anual.csv"
    a = pd.read_csv(arq).set_index("ano").loc[2018:2025]
    atos = {2020, 2022, 2023, 2025}
    fig, ax = E.nova_figura(10, rodape_cm=0.95)
    x = np.array(a.index)
    for ano in atos:
        ax.axvspan(ano - 0.45, ano + 0.45, color=C["fundo_suave"], lw=0, zorder=0)
        ax.annotate("ato de\nestiagem", (ano, 1.0), xycoords=("data", "axes fraction"), ha="center", va="top",
                    fontsize=E.TAM_TEXTO - 2, color=C["primaria"])
    ax.bar(x - 0.19, a.area_plantada_ha / 1000, width=0.36, color=C["contexto"], label="área plantada", zorder=2)
    ax.bar(x + 0.19, a.area_colhida_ha / 1000, width=0.36, color=C["primaria"], label="área colhida", zorder=2)
    for xx, r in a.iterrows():
        if r.plantada_nao_colhida_ha > 0:  # dentro da barra da plantada, na vertical
            ax.text(xx - 0.19, r.area_plantada_ha / 1000 - 2, f"{E.milhar(round(r.plantada_nao_colhida_ha))} ha não colhidos",
                    rotation=90, ha="center", va="top", fontsize=E.TAM_TEXTO - 2.5, color="white", zorder=4)
    ax.set_ylim(0, a.area_plantada_ha.max() / 1000 * 1.75)
    ax.set_ylabel("Área (mil ha)")
    ax.set_xticks(x)
    a2 = ax.twinx()
    a2.plot(x, a.rendimento_medio_kg_ha_ibge, color=C["laranja"], marker="D", lw=1.3, zorder=5, label="rendimento (eixo da direita)")
    for xx, v in a.rendimento_medio_kg_ha_ibge.items():
        a2.annotate(E.milhar(v), (xx, v), xytext=(0, -9), textcoords="offset points", ha="center", fontsize=E.TAM_TEXTO - 2,
                    color=C["laranja"])
    a2.set_ylim(a.rendimento_medio_kg_ha_ibge.min() * 0.55, a.rendimento_medio_kg_ha_ibge.max() * 1.06)
    a2.set_ylabel("Rendimento (kg/ha; eixo não começa no zero)", color=C["laranja"])
    a2.spines["right"].set_visible(True)
    a2.spines["right"].set_color(C["base"])
    a2.tick_params(axis="y", colors=C["laranja"], length=0)
    a2.grid(False)
    a2.yaxis.set_major_formatter(FuncFormatter(E.milhar))
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = a2.get_legend_handles_labels()
    fig.legend(h1 + h2, l1 + l2, loc="lower center", ncol=3, fontsize=E.TAM_TEXTO - 1.5, bbox_to_anchor=(0.5, 0.085), frameon=False)
    fig.get_layout_engine().set(rect=(0, 0.15, 1, 0.85))
    E.rodape(fig, "Fonte: IBGE, Produção Agrícola Municipal (SIDRA 5457), arroz em casca; rendimento como publicado; ano da colheita.\n"
                  "\"Não colhidos\" = plantada − colhida (diferença calculada, não variável do IBGE).")
    return fig, {"produto": [arq], "fonte": "IBGE, Produção Agrícola Municipal (SIDRA, tabela 5457), arroz em casca",
                 "ativos": "EV02 (livre)",
                 "registro": {"figura": "10.2", "rodada": "lote 83", "anos_com_ato": sorted(atos),
                              "substitui_arquivo": "número 10.2 antes usado por fig_10-2_spi-decretos-estiagem (unida à 10.1)"}}


# ======================================================================= 11.1
def fig_11_1(saida):
    import sys
    sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
    from tendencia import mann_kendall_sen
    arq = P / "clima_br-dwgd-extremos_1961-2025_anual.csv"
    e = pd.read_csv(arq).set_index("ano")
    fig, axs = E.nova_figura(12, 2, 1, sharex=True, rodape_cm=0.95)
    notas = {}
    for ax, col, rot, cor in ((axs[0], "dias_tmax_ge32_pixel_urbano", "Dias com máxima ≥ 32 °C", C["primaria"]),
                              (axs[1], "dias_tmax_ge35_pixel_urbano", "Dias com máxima ≥ 35 °C", C["laranja"])):
        y = e.loc[1961:2024, col]
        ax.bar(y.index, y.values, width=0.75, color=cor, alpha=0.55, lw=0, zorder=1)
        r = mann_kendall_sen(y)
        b, lo, hi = _reta_sen(ax, y.index.to_numpy(), y.values, r, C["tinta"], C["contexto"])
        med = float(y.loc[1961:1990].mean())
        ax.plot([1961, 1990], [med, med], color=C["tinta"], ls=":", lw=1.0, zorder=4)
        ax.annotate(f"média 1961–1990: {E.num(med)}", (1961, med), xytext=(0, 3), textcoords="offset points", fontsize=E.TAM_TEXTO - 2,
                    color=C["tinta"], va="bottom")
        v25 = float(e.loc[2025, col])
        ax.scatter([2025], [v25], s=16, facecolor="white", edgecolor=C["tinta"], lw=0.8, zorder=6)
        ax.annotate("2025: ponta sem estação", (2025, v25), xytext=(-5, 4), textcoords="offset points", ha="right", va="bottom",
                    fontsize=E.TAM_TEXTO - 2, color=C["tinta2"])
        sig = "detectável" if r["mk_p"] < 0.05 else "não detectável a 5 %"
        ax.annotate(f"1961–2024: Sen {_sinal(10 * b)} dias por década (IC 95 %: {E.num(10 * lo)} a {E.num(10 * hi)}), "
                    f"p = {E.num(r['mk_p'], 3)}: {sig}".replace("-", "−"),
                    (0.0, 1.0), xycoords="axes fraction", va="top", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"])
        ax.set_ylabel(rot)
        ax.set_ylim(0, max(y.max(), v25) * 1.28)
        notas[col] = {"sen_dias_decada": round(10 * b, 3), "ic95": [round(10 * lo, 3), round(10 * hi, 3)], "p": r["mk_p"]}
    axs[1].set_xlim(1959, 2027)
    axs[1].xaxis.set_major_locator(MultipleLocator(10))
    E.rodape(fig, f"Fonte: {FONTE_DWGD}, pixel da área urbana, 1961–2024; 2025 fora do teste (a célula perde a estação de entrada em 17/08/2025).\n"
                  f"{TEXTO_MK}. Reta preta: Sen; faixa cinza: IC 95 % da declividade.")
    return fig, {"produto": [arq, P / "clima_br-dwgd-estacoes-entrada-tmax_2006-2025_anual.csv"],
                 "fonte": "Xavier et al. (2022), BR-DWGD v3.2.4; teste de Mann-Kendall e estimador de Sen (1968)",
                 "ativos": "CA19 (livre)",
                 "registro": {"figura": "11.1", "rodada": "lote 83", "tendencias": notas,
                              "por_que_2025_fora": f"janela por variável (lote 122): {JV.declaracao(_COD, 'Tmax')}; a entrada de temperatura "
                                                   "é a A809, na célula vizinha ao pixel urbano, que falha a partir de 18/08/2025 e já vinha "
                                                   "degradada de março a agosto de 2025 (o rodapé da figura, de antes do lote 122, diz 'a célula "
                                                   "perde a estação de entrada': a estação nunca esteve dentro da célula)",
                              "substitui_arquivo": "fig_11-1_dias-maxima-35 e fig_12-1_tendencia-dias-quentes (unidas)"}}


# ======================================================================= 11.2
def fig_11_2(saida):
    from matplotlib.colors import BoundaryNorm, ListedColormap
    import matplotlib.pyplot as plt
    arq_b, arq_ag = G / "bairros.geojson", R / "vetor" / "hidrografia-area-agua_osm_atual_vetorial.gpkg"
    alvos = [("2016-01-23", "(a) 23/01/2016"), ("2022-01-07", "(b) 07/01/2022"), ("2026-01-02", "(c) 02/01/2026"),
             ("mediana", "(d) mediana de verão, 2013–2026 (62 cenas)")]
    for a_ in [M._arq_lst(a) for a, _ in alvos] + [M.ARQ_JANELA_SGB, arq_b, arq_ag]:
        if not a_.exists():
            raise FileNotFoundError(a_)
    mun, jan = M.municipio(), M.ler(M.ARQ_JANELA_SGB)
    camadas = (mun, jan, gpd.clip(M.ler(arq_ag), jan), gpd.clip(M.ler(arq_b), jan))
    lo, hi = M.LST_ESCALA_C
    limites = list(range(lo, hi + 1, M.LST_PASSO_C))
    cmap = ListedColormap(plt.get_cmap("inferno")(np.linspace(0.12, 0.92, len(limites) - 1)))
    norm = BoundaryNorm(limites, len(limites) - 1)
    fig, axd = E.nova_figura(15, mosaico=[["a", "b"], ["c", "d"], ["l", "l"]], height_ratios=[5, 5, 1.15])
    fora, med = {}, {}
    for (alvo, tit), k in zip(alvos, "abcd"):
        im, v = M._mapa_lst(axd[k], alvo, camadas, cmap, norm)
        fora[alvo] = int(((v < lo) | (v > hi)).sum())
        med[alvo] = float(np.median(v))
        axd[k].set_title(f"{tit} · mediana da terra {E.num(med[alvo], 1)} °C", loc="left", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"], pad=2)
        n_txt = len(axd[k].texts)
        E.barra_escala(axd[k], 2, pos=(0.05, 0.06))
        if k == "a":
            E.seta_norte(axd[k], pos=(0.93, 0.86))
        if k == "d":
            E.nota_crs(axd[k])
        for t in axd[k].texts[n_txt:]:
            t.set_path_effects(M._halo(1.4))
    if any(fora.values()):
        log.warning("11.2: pixels fora da escala fixa %s", fora)
    axd["l"].axis("off")
    cax = axd["l"].inset_axes([0.02, 0.55, 0.55, 0.22])
    cb = fig.colorbar(im, cax=cax, orientation="horizontal", ticks=limites)
    cb.ax.tick_params(labelsize=E.TAM_TEXTO - 1.5, length=2, width=0.4, colors=C["tinta"])
    cb.outline.set_linewidth(0.4)
    cax.set_title(f"Temperatura da superfície (°C), escala fixa {lo}–{hi} °C nos quatro mapas", fontsize=E.TAM_TEXTO - 1.5,
                  color=C["tinta"], loc="left", pad=2)
    leg = [Patch(facecolor="#b9c3cc", label="água (OSM), fora do mapa e da escala"),
           Patch(facecolor=M.VIZINHO, edgecolor=C["base"], lw=0.3, label="fora do município"),
           Line2D([], [], color=C["tinta"], lw=0.7, label="janela da área urbana do SGB (71,4 km²)")]
    axd["l"].legend(handles=leg, loc="center right", fontsize=E.TAM_TEXTO - 2, frameon=False, borderaxespad=0)
    E.rodape(fig, "Fonte: USGS, Landsat 8 C2 L2 (30 m), cenas das 13h43 UTC; (d) mediana de 62 cenas de verão (L8/L9). (a) é a cena mais "
                  "quente das 77 (máxima do ar 38,4 °C);\n(c) não tem temperatura do ar (BR-DWGD até 2025; A809 sem registro). SGB (2023); "
                  "© OpenStreetMap; IBGE, bairros 2022. Superfície, não ar.")
    return fig, {"produto": [M._arq_lst(a) for a, _ in alvos] + [M.ARQ_JANELA_SGB, arq_ag, arq_b],
                 "fonte": ("USGS, Landsat 8 e 9 Collection 2 Level-2 (banda térmica, 30 m), via Microsoft Planetary Computer: cenas "
                           "LC08_L2SP_225081 de 23/01/2016, 07/01/2022 e 02/01/2026 e mediana de 62 cenas de verão (dez./2013 a mar./2026); "
                           "SGB (2023), janela da área urbana; © OpenStreetMap (ODbL); IBGE, bairros 2022"),
                 "ativos": "CA22 (livre); CA09 (livre); TB36 (livre); TB09 (livre); TB02 (livre); TB01 (livre)",
                 "registro": {"figura": "11.2", "rodada": "lote 83", "mediana_terra_c": {k: round(v, 2) for k, v in med.items()},
                              "pixels_fora_da_escala": fora,
                              "substitui_arquivo": "fig_11-2_calor-superficie-urbano (A31, dois painéis) e os quatro arquivos a–d da A29 como figuras soltas"}}


# ======================================================================= 11.3
def fig_11_3(saida):
    arq = R / "focos-queimada_inpe_2010-2025_pontual.csv"
    f = pd.read_csv(arq)
    anos = range(2010, 2026)
    tot = f.groupby("ano").size().reindex(anos, fill_value=0)
    ref = f[f.satelite == "AQUA_M-T"].groupby("ano").size().reindex(anos, fill_value=0)
    ref_anual = pd.read_csv(P / "focos-queimada_inpe_2010-2025_anual.csv").set_index("ano")["focos"]
    if not ref_anual.reindex(anos).astype(int).equals(tot.astype(int)):
        raise ValueError("contagem total difere do produto anual focos-queimada_inpe_2010-2025_anual.csv")
    entradas = {s: int(f.loc[f.satelite == s, "ano"].min()) for s in ("NOAA-20", "NOAA-21", "GOES-16")}
    fig, ax = E.nova_figura(10, rodape_cm=0.95)
    x = np.array(list(anos))
    ax.bar(x, tot.values, width=0.7, color=C["contexto"], zorder=2, label="todos os satélites (eixo da esquerda)")
    for xx, v in zip(x, tot.values):  # rótulo na base da barra, longe da linha do AQUA_M-T
        ax.annotate(E.milhar(v), (xx, 0), xytext=(0, 2), textcoords="offset points", ha="center", va="bottom",
                    fontsize=E.TAM_TEXTO - 2.5, color=C["tinta"])
    ax.set_ylabel("Focos por ano, todos os satélites")
    ax.set_ylim(0, tot.max() * 1.35)
    a2 = ax.twinx()
    a2.plot(x, ref.values, color=C["laranja"], marker="o", lw=1.4, zorder=5, label="satélite de referência AQUA_M-T (eixo da direita)")
    a2.set_ylim(0, ref.max() * 1.35)
    a2.set_ylabel("Focos por ano, AQUA_M-T", color=C["laranja"])
    a2.tick_params(axis="y", colors=C["laranja"], length=0)
    a2.spines["right"].set_visible(True)
    a2.spines["right"].set_color(C["base"])
    a2.grid(False)
    for k, (s, a) in enumerate(sorted(entradas.items(), key=lambda t: t[1])):
        ax.axvline(a - 0.5, color=C["tinta"], ls="--", lw=0.7, zorder=3)
        ax.annotate(f"entra {s}", (a - 0.45, tot.max() * (1.30 - 0.08 * k)), fontsize=E.TAM_TEXTO - 2, color=C["tinta"], va="top")
    ax.set_xticks(x)
    ax.tick_params(axis="x", labelsize=E.TAM_TEXTO - 2)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = a2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=E.TAM_TEXTO - 1.5)
    E.rodape(fig, "Fonte: INPE, BDQueimadas, focos dentro do limite municipal, 2010–2025. \"Entra\": primeiro ano com foco do satélite no "
                  "município.\nA contagem de todos os satélites cresce com a entrada de sensores; a série comparável no tempo é a do AQUA_M-T.")
    return fig, {"produto": [arq, P / "focos-queimada_inpe_2010-2025_anual.csv"],
                 "fonte": "INPE, Programa Queimadas, BDQueimadas (todos os satélites e satélite de referência AQUA_M-T)",
                 "ativos": "CA06 (livre); só contagens anuais, sem pontos",
                 "registro": {"figura": "11.3", "rodada": "lote 83", "entrada_sensores": entradas,
                              "aqua_m_t": ref.to_dict()}}


# ======================================================================= 12.1
# Lote 87: sai o painel de uso do solo (km²/ano). Nele a cor dizia coleção do MapBiomas e nos outros três dizia período,
# e as classes apareciam duas vezes sem rótulo de coleção. O cruzamento das coleções fica no capítulo 4.
PAINEIS_12_1 = [("°C/década", "°C por década"), ("cm/década", "cm por década"), ("dias/década", "dias por década")]


def fig_12_1(saida):
    arq = P / "tendencias-livro_consolidado_1942-2025.csv"
    t = pd.read_csv(arq)
    # lote 92: a janela da régua vem do .json do consolidado (regra gravada), sem redigitar anos
    import json
    rr = json.loads(arq.with_suffix(".json").read_text(encoding="utf-8"))["regra_regua"]
    t = t[t.grupo != "uso do solo"]  # uso do solo: capítulo 4
    # BR-DWGD: série principal (pixel urbano), como nos capítulos 2 e 11; o SPI (média municipal) entra só na lista "fora"
    t = t[~((t.recorte == "media_municipal") & t.grupo.isin(["clima", "calor", "chuva extrema"])) & t.sen.notna()]
    # lote 122: chuva extrema até o ano terminal da chuva (janela por variável), do produto próprio; temperatura e rio seguem
    arq_ext = P / f"clima_br-dwgd-tendencia-chuva-extrema_1961-{fim_chuva()}_anual.csv"
    ex = pd.read_csv(arq_ext)
    ex = ex[ex.recorte == "pixel_urbano"].rename(columns={"sen_por_decada": "sen"})
    t = pd.concat([t[t.grupo != "chuva extrema"], ex[t.columns.intersection(ex.columns)]], ignore_index=True)
    fora = sorted(set(t.unidade_declividade) - {u for u, _ in PAINEIS_12_1})
    fig, axd = E.nova_figura(15, mosaico=[[u] for u, _ in PAINEIS_12_1], height_ratios=[6, 4, 19], rodape_cm=1.95)  # lote 122: 4 linhas
    for un, tit in PAINEIS_12_1:
        ax = axd[un]
        s = t[t.unidade_declividade == un].copy()
        s["mag"] = s.sen.abs()
        s = s.sort_values("mag", ascending=True).reset_index(drop=True)
        y = np.arange(len(s))
        for i, r in s.iterrows():
            det = str(r.veredito).startswith("detectável")
            longo = not str(r.periodo).startswith("1991")
            cor = C["primaria"] if longo else C["laranja"]
            ax.hlines(i, r.ic95_inf, r.ic95_sup, color=cor, lw=1.1, zorder=2)
            ax.scatter(r.sen, i, s=12, marker="o" if longo else "s",
                       facecolor=cor if det else "white", edgecolor=cor, lw=0.8, zorder=3)
        ax.axvline(0, color=C["tinta"], lw=0.7, zorder=1)
        rot = [f"{r.serie} · {r.periodo.replace('-', '–')}" for _, r in s.iterrows()]
        ax.set_yticks(y, rot, fontsize=E.TAM_TEXTO - 2.8)
        ax.set_ylim(-0.7, len(s) - 0.3)
        ax.grid(axis="y", visible=False)
        ax.grid(axis="x", visible=True)
        ax.tick_params(axis="x", labelsize=E.TAM_TEXTO - 2)
        ax.set_title(tit, loc="left", fontsize=E.TAM_TEXTO - 1, color=C["tinta"], pad=2)
    leg = [Line2D([], [], color=C["primaria"], marker="o", lw=1.1, label="período longo (clima desde 1961; rio desde 1942)"),
           Line2D([], [], color=C["laranja"], marker="s", lw=1.1, label="período recente (1991 em diante)"),
           Line2D([], [], color=C["tinta2"], marker="o", ls="", label="cheio: detectável (p < 0,05)"),
           Line2D([], [], color=C["tinta2"], marker="o", ls="", markerfacecolor="white", label="vazio: não detectável")]
    fig.legend(handles=leg, loc="lower center", ncol=4, fontsize=E.TAM_TEXTO - 2, bbox_to_anchor=(0.5, 0.12), frameon=False)
    fig.get_layout_engine().set(rect=(0, 0.165, 1, 0.835))  # lote 92: rodapé de três linhas; lote 122: quatro
    E.rodape(fig, f"Ponto: Sen; barra: IC 95 %; Mann-Kendall com empates, sem correção de autocorrelação.\n"
                  f"Clima: BR-DWGD, pixel urbano; temperatura até {fim_temp()} e chuva até {fim_chuva()} (janela por variável).\n"
                  f"Rio: ANA 77150000, só os {rr['n_anos_completos']} anos completos ({rr['periodo_longo'].replace('-', '–')}): saem "
                  f"{' e '.join(rr['fora_por_cobertura_pct'])} (menos de 80 % dos dias) e {rr['ano_em_curso']} (em curso).\n"
                  f"Fora (outra unidade): {', '.join(fora)}. Tendências de uso do solo: capítulo 4.")
    return fig, {"produto": [arq, arq_ext], "fonte": "Tendências calculadas pelo projeto sobre BR-DWGD v3.2.4 e ANA 77150000",
                 "ativos": "CA19 (livre); IN04 (livre)",
                 "registro": {"figura": "12.1", "rodada": "lote 87; rodapé da régua no lote 92; janela por variável no lote 122",
                              "paineis": [u for u, _ in PAINEIS_12_1],
                              "janela_por_variavel": {"temperatura": fim_temp(), "chuva_e_chuva_extrema": fim_chuva(), "nota": nota_chuva()},
                              "regua_janela": {k: rr[k] for k in ("periodo_longo", "periodo_recente", "n_anos_completos",
                                                                   "fora_por_cobertura_pct", "sem_registro", "ano_em_curso")},
                              "unidades_fora_da_figura": fora,
                              "series_na_figura": int(t.unidade_declividade.isin([u for u, _ in PAINEIS_12_1]).sum()),
                              "retirado": "painel de uso do solo (km²/ano, MapBiomas C10 v2 e C11 v3): a cor ali dizia coleção e nos "
                                          "outros painéis dizia período; as classes apareciam duas vezes sem rótulo de coleção. "
                                          "O cruzamento das coleções fica no capítulo 4.",
                              "substitui_arquivo": "fig_12-1_tendencias-intervalos (lote 83, quatro painéis, com uso do solo)"}}


# ======================================================================= 12.2
def fig_12_2(saida):
    import sys
    sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
    from tendencia import mann_kendall_sen
    arq = P / "rio_regua_1940-2026_anual.csv"
    r = pd.read_csv(arq)
    r["lac"] = r["ano_parcial_ou_lacuna"].astype(str).str.lower() == "true"
    s = r[(r.ano >= 1942) & (r.ano <= 2025)]
    ok, lac = s[~s.lac], s[s.lac]
    c26 = r[r.ano == 2026].iloc[0]
    fig, ax = E.nova_figura(10, rodape_cm=0.95)
    ax.bar(ok.ano, ok.maxima_cm, width=0.75, color=C["base"], zorder=2)
    ax.bar(lac.ano, lac.maxima_cm, width=0.75, facecolor="white", edgecolor=C["base"], hatch="....", lw=0.5, zorder=2)
    y = ok.set_index("ano")["maxima_cm"]
    t = mann_kendall_sen(y)
    b, lo, hi = _reta_sen(ax, y.index.to_numpy(), y.values, t, C["tinta"], C["primaria"])
    for v, rot, ls in ((750, "750 cm: alerta", ":"), (850, "850 cm: inundação", "--")):
        ax.axhline(v, color=C["destaque"], ls=ls, lw=0.9, zorder=4)
        ax.annotate(rot, (1941, v), xytext=(0, 2), textcoords="offset points", va="bottom", fontsize=E.TAM_TEXTO - 2, color=C["destaque"])
    ax.scatter([2026], [c26.maxima_cm], s=22, facecolor="white", edgecolor=C["laranja"], lw=1.0, zorder=6)
    ax.annotate("2026: cheia em curso\n(fora do teste)", (2026, c26.maxima_cm), xytext=(-4, 10), textcoords="offset points",
                ha="right", fontsize=E.TAM_TEXTO - 2, color=C["laranja"])
    ax.annotate(f"1942–2025 ({t['n_anos']} anos completos): Sen {_sinal(10 * b)} cm por década "
                f"(IC 95 %: {E.num(10 * lo)} a {E.num(10 * hi)}), p = {E.num(t['mk_p'], 3)}".replace("-", "−"),
                (0.01, 0.98), xycoords="axes fraction", va="top", fontsize=E.TAM_TEXTO - 1, color=C["tinta"],
                bbox=dict(boxstyle="square,pad=0.2", facecolor="white", edgecolor="none"))
    ax.set_ylabel("Máxima anual na régua (cm)")
    ax.yaxis.set_major_formatter(FuncFormatter(E.milhar))
    ax.set_ylim(0, r.maxima_cm.max() * 1.25)
    ax.set_xlim(1939, 2029)
    ax.xaxis.set_major_locator(MultipleLocator(10))
    E.rodape(fig, "Fonte: ANA, estação 77150000 (2015 com dado bruto). Mann-Kendall com empates, sem correção de autocorrelação; faixa: IC 95 %.\n"
                  "Pontilhada: 1949, menos de 80 % dos dias, fora do teste. Em 1991–2025 não há tendência detectável (p = 0,41).")
    return fig, {"produto": [arq, P / "tendencias-livro_consolidado_1942-2025.csv"],
                 "fonte": "ANA, estação fluviométrica 77150000; teste de Mann-Kendall e estimador de Sen (1968)",
                 "ativos": "IN04 (livre); máximas derivadas da régua diária",
                 "registro": {"figura": "12.2", "rodada": "lote 83", "sen_cm_decada": round(10 * b, 3),
                              "ic95": [round(10 * lo, 3), round(10 * hi, 3)], "p": t["mk_p"], "n": t["n_anos"]}}


# ======================================================================= 12.3
CLASSES_ADAPTA = [(0.0, 0.2, "muito baixo", "#eef4ea"), (0.2, 0.4, "baixo", "#f6f3dc"), (0.4, 0.6, "médio", "#fbeccb"),
                  (0.6, 0.8, "alto", "#f8dcc5"), (0.8, 1.0, "muito alto", "#f3c9c4")]
SETORES_LIVRO = [("Recursos hídricos", "SSP2-4.5 e SSP5-8.5 (CMIP6)"), ("Segurança alimentar", "RCP4.5 e RCP8.5 (CMIP5)"),
                 ("Saúde", "RCP4.5 e RCP8.5 (CMIP5)")]


def fig_12_3(saida):
    arq = P / "risco-climatico_adaptabrasil_atual_municipal.csv"
    a = pd.read_csv(arq)
    a = a[a.nivel == 2]
    linhas, y = [], 0
    for st, fam in SETORES_LIVRO:
        g = a[a.setor == st]
        for ind in dict.fromkeys(g.indicador):
            h = g[g.indicador == ind]
            linhas.append((y, st, fam, ind, h))
            y += 1
    y_infra = y
    fig, axd = E.nova_figura(15, mosaico=[["a", "b"]], width_ratios=[1, 1.15], sharey=True, rodape_cm=1.15)
    for ax in (axd["a"], axd["b"]):
        for lo, hi, nome, cor in CLASSES_ADAPTA:
            ax.axvspan(lo, hi, color=cor, lw=0, zorder=0)
        ax.set_xlim(0, 1)
        ax.grid(axis="y", visible=False)
        ax.set_xticks([0, 0.2, 0.4, 0.6, 0.8, 1.0], ["0", "0,2", "0,4", "0,6", "0,8", "1"])
        sec = ax.secondary_xaxis("top")
        sec.set_xticks([0.1, 0.3, 0.5, 0.7, 0.9], [c[2] for c in CLASSES_ADAPTA])
        sec.tick_params(length=0, labelsize=E.TAM_TEXTO - 2.5, colors=C["tinta2"])
        sec.spines["top"].set_visible(False)
        ax.annotate("sem dado municipal", (0.5, y_infra), ha="center", va="center", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta2"],
                    bbox=dict(boxstyle="square,pad=0.2", facecolor="white", edgecolor=C["base"], lw=0.4))
    pres_ano = {}
    for yy, st, fam, ind, h in linhas:
        p = h[h.cenario == "presente"].iloc[0]
        pres_ano[st] = int(p.ano)
        axd["a"].barh(yy, p.valor, height=0.55, color=C["primaria"], zorder=2)
        axd["a"].annotate(E.num(p.valor, 2), (p.valor, yy), xytext=(3, 0), textcoords="offset points", va="center",
                          fontsize=E.TAM_TEXTO - 2, color=C["tinta"])
        fut = h[h.cenario != "presente"]
        xs = []
        for _, f in fut.iterrows():
            otim = str(f.cenario).startswith("Otimista")
            ano = int(f.ano)
            dy = (-0.17 if ano == 2030 else 0.17)
            axd["b"].scatter(f.valor, yy + dy, s=20, marker="s" if otim else "^",
                             facecolor="white" if ano == 2030 else (C["primaria"] if otim else C["laranja"]),
                             edgecolor=C["primaria"] if otim else C["laranja"], lw=0.9, zorder=4)
            xs.append(f.valor)
    rot = [f"{ind}" for _, _, _, ind, _ in linhas] + ["Infraestrutura (portuária, rodoviária, ferroviária)"]
    axd["a"].set_yticks(list(range(len(rot))), rot, fontsize=E.TAM_TEXTO - 1.5)
    axd["a"].set_ylim(len(rot) - 0.4, -1.2)
    prim = {}
    for yy, st, *_ in linhas:
        prim.setdefault(st, yy)
    for st, yy in prim.items():
        fam = dict(SETORES_LIVRO)[st]
        axd["a"].annotate(f"{st} (presente: {pres_ano[st]})", (0.0, yy - 0.55), xycoords=("axes fraction", "data"), fontsize=E.TAM_TEXTO - 1.5,
                          color=C["tinta"], fontweight="bold", va="center")
        axd["b"].annotate(f"cenários {fam}", (0.0, yy - 0.55), xycoords=("axes fraction", "data"), fontsize=E.TAM_TEXTO - 2,
                          color=C["tinta2"], va="center", xytext=(3, 0), textcoords="offset points")
    axd["a"].set_title("(a) risco atual", loc="left", fontsize=E.TAM_TEXTO, color=C["tinta"], pad=12)
    axd["b"].set_title("(b) projeção para 2030 e 2050", loc="left", fontsize=E.TAM_TEXTO, color=C["tinta"], pad=12)
    axd["a"].set_xlabel("Índice (0 a 1)")
    axd["b"].set_xlabel("Índice (0 a 1)")
    leg = [Line2D([], [], marker="s", ls="", markerfacecolor="white", markeredgecolor=C["primaria"], label="otimista, 2030"),
           Line2D([], [], marker="s", ls="", color=C["primaria"], label="otimista, 2050"),
           Line2D([], [], marker="^", ls="", markerfacecolor="white", markeredgecolor=C["laranja"], label="pessimista, 2030"),
           Line2D([], [], marker="^", ls="", color=C["laranja"], label="pessimista, 2050")]
    fig.legend(handles=leg, loc="lower center", ncol=4, fontsize=E.TAM_TEXTO - 1.5, bbox_to_anchor=(0.62, 0.075), frameon=False)
    fig.get_layout_engine().set(rect=(0, 0.11, 1, 0.89))
    E.rodape(fig, "Fonte: MCTI, AdaptaBrasil (índices de risco de impacto, nível 2), acesso em 08/11/2026; faixas de classe da própria fonte. "
                  "Só o município: sem comparação\ncom outros. Famílias de cenário diferentes entre setores; infraestrutura é publicada por "
                  "porto e trecho, não por município.")
    return fig, {"produto": [arq], "fonte": "MCTI, AdaptaBrasil — Sistema de Informações e Análises sobre Impactos das Mudanças Climáticas",
                 "ativos": "RD08 (livre)",
                 "registro": {"figura": "12.2", "rodada": "lote 83; renumerada de 12.3 para 12.2 no lote 84", "setores": [s for s, _ in SETORES_LIVRO] + ["Infraestrutura (sem dado municipal)"],
                              "setores_fora": "Desastres geo-hidrológicos, Segurança energética e Biodiversidade (fora dos setores que o livro trata)"}}
