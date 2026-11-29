"""
Mapas e esquema do livro, no padrão de estilo.py (rodada A19).

Cada função devolve (fig, meta), como em figuras_livro.py, que as registra no
CSV de controle. Só camadas livres de config/paineis_ativos.csv; os arquivos
lidos são os que o registro aponta (data/geoportal, só leitura) ou o bruto da
mesma fonte quando o registro aponta uma imagem (relevo: TB05 aponta o PNG do
portal; aqui se usa o MDT ANADEM bruto de que ele deriva).

Nenhum ponto de endereço. Pontos de equipamento público (escolas do INEP,
unidades de saúde do cadastro revisado) e de poços do SIAGAS são cadastros
públicos de equipamentos, não endereços de domicílio.

Tudo em EPSG:31981 antes de desenhar. O polígono do município vem de
scripts/utils/recorte_municipio.py.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import geopandas as gpd
import matplotlib.colors as mcolors
import numpy as np
import pandas as pd
import rasterio
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from rasterio.enums import Resampling
from rasterio.features import geometry_mask

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))
import estilo as E  # noqa: E402
from recorte_municipio import carregar_area_estudo  # noqa: E402

RAIZ = E.RAIZ
G = RAIZ / "data" / "geoportal"
R = RAIZ / "data" / "raw"
P = RAIZ / "data" / "processed"
C = E.CORES
CRS = E.CRS_MAPA


def municipio() -> gpd.GeoDataFrame:
    return carregar_area_estudo().to_crs(CRS)


def ler(caminho: Path, **kw) -> gpd.GeoDataFrame:
    return gpd.read_file(caminho, **kw).to_crs(CRS)


def limite(ax, mun, **kw):
    mun.boundary.plot(ax=ax, color=C["tinta"], lw=kw.pop("lw", 0.7), ls=kw.pop("ls", "--"), zorder=kw.pop("zorder", 10), **kw)


def enquadrar(ax, gdf, margem=0.03):
    x0, y0, x1, y1 = gdf.total_bounds
    dx, dy = (x1 - x0) * margem, (y1 - y0) * margem
    ax.set_xlim(x0 - dx, x1 + dx)
    ax.set_ylim(y0 - dy, y1 + dy)


# ---------------------------------------------------------------- 1.2 relevo
HIPSO = mcolors.LinearSegmentedColormap.from_list(
    "hipso", ["#2f6b4f", "#6f9e5f", "#b9c27f", "#e2cf8f", "#cfa46a", "#a2754e", "#7a5a44"])


def fig_1_2(saida):
    arq = R / "raster" / "mdt_anadem_atual_30m.tif"
    mun = municipio()
    fator = 3  # 30 m -> 90 m: no tamanho impresso (16 cm para ~115 km) um pixel de 90 m tem ~0,1 mm
    with rasterio.open(arq) as src:
        if str(src.crs) != CRS:
            raise ValueError(f"MDT fora do CRS de trabalho: {src.crs}")
        h, w = src.height // fator, src.width // fator
        z = src.read(1, out_shape=(h, w), resampling=Resampling.average).astype(float)
        tr = src.transform * src.transform.scale(src.width / w, src.height / h)
        nod = src.nodata
    z[z == nod] = np.nan
    fora = geometry_mask(mun.geometry, out_shape=z.shape, transform=tr)
    z[fora] = np.nan
    # relevo sombreado (azimute 315°, elevação 45°), exagero vertical 3 para a planície
    res = tr.a
    gy, gx = np.gradient(np.nan_to_num(z, nan=np.nanmean(z)) * 3, res)
    decl = np.pi / 2 - np.arctan(np.hypot(gx, gy))
    asp = np.arctan2(-gx, gy)
    az, alt = np.radians(315), np.radians(45)
    sombra = np.sin(alt) * np.sin(decl) + np.cos(alt) * np.cos(decl) * np.cos(az - asp)
    sombra = np.where(np.isnan(z), np.nan, sombra)
    ext = (tr.c, tr.c + tr.a * w, tr.f + tr.e * h, tr.f)
    fig, ax = E.nova_figura(10, rodape_cm=0.85)  # rodapé de duas linhas: fonte e advertência da referência vertical (A58)
    E.eixo_mapa(ax)
    vmin, vmax = np.nanmin(z), np.nanmax(z)
    im = ax.imshow(z, extent=ext, cmap=HIPSO, vmin=vmin, vmax=vmax, interpolation="nearest", zorder=1)
    ax.imshow(sombra, extent=ext, cmap="gray", alpha=0.35, interpolation="bilinear", zorder=2)
    limite(ax, mun)
    enquadrar(ax, mun)
    cb = fig.colorbar(im, ax=ax, shrink=0.6, pad=0.02, aspect=18)
    cb.set_label("Altitude (m)", fontsize=E.TAM_TEXTO - 0.5)
    cb.ax.tick_params(labelsize=E.TAM_TEXTO - 1.5)
    cb.outline.set_linewidth(0.4)
    E.barra_escala(ax, 20)
    E.seta_norte(ax)
    E.nota_crs(ax)
    ax.annotate(f"mínima {E.num(np.nanmin(z), 0)} m\nmáxima {E.num(np.nanmax(z), 0)} m", (0.02, 0.97),
                xycoords="axes fraction", va="top", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta2"])
    E.rodape(fig, "Fonte: ANADEM v1 (modelo digital de terreno, 30 m, reamostrado a 90 m); limite municipal: IBGE. Sombreado: azimute 315°, elevação 45°.\n"
                  "Altitude sem referência vertical declarada (provável geoide EGM2008): não comparar com cotas de régua (datum de Imbituba).")
    return fig, {"produto": [arq], "fonte": "ANADEM — Modelo Digital de Terreno para a América do Sul (Laipelt et al., 2024); IBGE, malha municipal",
                 "ativos": "TB05 (livre; MDT bruto do qual deriva o PNG registrado); TB01 (livre)"}


# ---------------------------------------------------------------- 1.3 pedologia
CORES_SOLO = {"RLm": "#c9a46b", "MEk": "#5b4636", "SXe": "#9fb7a3", "FTd": "#d98c5f", "VEk": "#7a7a8c",
              "RLk": "#e3cf9e", "PVva": "#b5523b", "AR": "#9e9e9e", "RLd": "#efe2c2", "RYve": "#8fb3c9"}


def fig_1_3(saida):
    arq = G / "pedologia.geojson"
    mun = municipio()
    p = gpd.clip(ler(arq), mun)
    p = p[~p["legenda"].isin(["Corpo d'água continental", "Área Urbana"])].copy()
    p = p[p.area > 0]
    p["cod"] = p["legenda"].str.split(" - ").str[0].str.strip()
    p["nome"] = p["legenda"].str.split(" - ", n=1).str[1].str.strip()
    area = p.dissolve("cod", aggfunc={"nome": "first"})
    area["km2"] = area.area / 1e6
    area = area[area.km2 >= 1].sort_values("km2", ascending=False)  # classes com menos de 1 km² ficam fora da legenda
    fig, ax = E.nova_figura(10)
    E.eixo_mapa(ax)
    for cod, g in area.iterrows():
        gpd.GeoSeries([g.geometry], crs=CRS).plot(ax=ax, color=CORES_SOLO.get(cod, "#cccccc"), edgecolor="white", lw=0.2, zorder=2)
    # rótulo com o código no maior polígono de cada classe com área > 30 km²
    for cod, g in area[area.km2 > 30].iterrows():
        partes = gpd.GeoSeries([g.geometry], crs=CRS).explode(index_parts=False)
        maior = partes.iloc[partes.area.argmax()]
        pt = maior.representative_point()
        escuro = cod in ("MEk", "VEk", "PVva")
        ax.text(pt.x, pt.y, cod, ha="center", va="center", fontsize=E.TAM_TEXTO - 1.5, fontweight="bold",
                color="white" if escuro else C["tinta"], zorder=5)
    agua = gpd.clip(ler(arq), mun)
    agua = agua[agua["legenda"] == "Corpo d'água continental"]
    agua.plot(ax=ax, color="#cfe3ee", edgecolor="none", zorder=1)
    limite(ax, mun)
    enquadrar(ax, mun)
    leg = [Patch(facecolor=CORES_SOLO.get(cod, "#cccccc"), edgecolor=C["base"], lw=0.3,
                 label=f"{cod} — {g.nome} ({E.milhar(round(g.km2))} km²)") for cod, g in area.iterrows()]
    leg.append(Patch(facecolor="#cfe3ee", edgecolor=C["base"], lw=0.3, label="corpo d'água"))
    fig.legend(handles=leg, loc="outside right center", fontsize=E.TAM_TEXTO - 2, handlelength=1.2,
               title="Classe de solo (SiBCS)", title_fontsize=E.TAM_TEXTO - 1.5, alignment="left")
    E.barra_escala(ax, 20)
    E.seta_norte(ax, pos=(0.06, 0.90))
    E.nota_crs(ax)
    E.rodape(fig, "Fonte: IBGE, BDiA — Pedologia, escala 1:250.000 (contexto regional; não serve para leitura de lote). Limite municipal: IBGE.")
    return fig, {"produto": [arq], "fonte": "IBGE, Banco de Dados de Informações Ambientais (BDiA), Pedologia 1:250.000",
                 "ativos": "TB12 (livre); TB01 (livre)"}


# ---------------------------------------------------------------- 1.4 hidrografia e poços
def fig_1_4(saida):
    arq_h, arq_p, arq_a = G / "rede-hidrografica.geojson", G / "pocos-agua-subterranea.geojson", \
        R / "vetor" / "hidrografia-area-agua_osm_atual_vetorial.gpkg"
    mun = municipio()
    rede = gpd.clip(ler(arq_h), mun)
    pocos = gpd.clip(ler(arq_p), mun)
    agua = gpd.clip(ler(arq_a), mun.buffer(3000))
    # espessura pela área de drenagem acumulada (km²) do trecho; nuordemcda da BHO não é Strahler
    adren = pd.to_numeric(rede["nuareabacc"], errors="coerce").fillna(0)
    fig, ax = E.nova_figura(10)
    E.eixo_mapa(ax)
    mun.plot(ax=ax, color="#f7f6f3", edgecolor="none", zorder=0)
    agua.plot(ax=ax, color="#bcd9e8", edgecolor="none", zorder=1)
    for lo, hi, lw in ((0, 10, 0.2), (10, 100, 0.45), (100, 1000, 0.9), (1000, np.inf, 1.5)):
        sel = rede[(adren >= lo) & (adren < hi)]
        if len(sel):
            sel.plot(ax=ax, color="#3a7ca5", lw=lw, zorder=2)
    pocos.plot(ax=ax, marker="^", markersize=7, color=C["laranja"], edgecolor=C["tinta"], linewidth=0.25, zorder=4)
    limite(ax, mun)
    enquadrar(ax, mun)
    leg = [Line2D([], [], color="#3a7ca5", lw=0.2, label="drenagem < 10 km²"),
           Line2D([], [], color="#3a7ca5", lw=0.45, label="10 a 100 km²"),
           Line2D([], [], color="#3a7ca5", lw=0.9, label="100 a 1.000 km²"),
           Line2D([], [], color="#3a7ca5", lw=1.5, label="mais de 1.000 km²"),
           Patch(facecolor="#bcd9e8", label="rio, lagos e açudes"),
           Line2D([], [], marker="^", ls="", color=C["laranja"], markeredgecolor=C["tinta"], markeredgewidth=0.3,
                  label=f"poço ({len(pocos)})"),
           Line2D([], [], color=C["tinta"], ls="--", lw=0.7, label="limite municipal")]
    fig.legend(handles=leg, loc="outside right center", fontsize=E.TAM_TEXTO - 1.5, handlelength=1.6,
               title="Curso d'água (ANA/BHO)", title_fontsize=E.TAM_TEXTO - 1.5, alignment="left")
    E.barra_escala(ax, 20)
    E.seta_norte(ax, pos=(0.06, 0.90))
    E.nota_crs(ax)
    E.rodape(fig, "Fonte: ANA, BHO 6.2.4 (cursos d'água; espessura pela área de drenagem); SGB/CPRM, SIAGAS (poços); OpenStreetMap (áreas de água).")
    return fig, {"produto": [arq_h, arq_p, arq_a],
                 "fonte": "ANA, BHO; Serviço Geológico do Brasil, SIAGAS; © colaboradores do OpenStreetMap (ODbL)",
                 "ativos": "TB08 (livre); TB14 (livre); TB09 (livre); TB01 (livre)"}


# ---------------------------------------------------------------- 4.4 áreas sujeitas a inundação
# posições candidatas em volta do ponto de ancoragem (pontos tipográficos), da mais perto à mais longe
_CANDIDATOS_PT = [(dx * k, dy * k) for k in (1, 1.5, 2.1)
                  for dx, dy in ((0, 11), (0, -11), (14, 0), (-14, 0), (12, 10), (-12, 10), (12, -10), (-12, -10))]


def rotulos_com_chamada(ax, rotulos, obstaculos):
    """Põe cada rótulo na primeira posição livre; fora da posição preferida, ganha linha de chamada.

    rotulos: lista de (ancora, preferida, texto, kw): ancora = (x, y) do ponto que o rótulo identifica,
    preferida = (x, y) onde ele fica sem linha; ambos em coordenadas de dados. kw vai para ax.annotate.
    obstaculos: textos já desenhados que o rótulo não pode tocar. Os limites do eixo já precisam estar
    definidos, porque a colisão é medida no desenho.
    """
    from matplotlib.text import Text
    fig = ax.figure
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    folga = lambda bb: bb.expanded(1.06, 1.15)  # noqa: E731
    ocupados = [folga(Text.get_window_extent(o, r)) for o in obstaculos]
    criados = []
    for ancora, preferida, texto, kw in rotulos:
        tentativas = [dict(xy=preferida, xytext=(0, 0))] + [
            dict(xy=ancora, xytext=d, arrowprops=dict(arrowstyle="-", color=kw.get("color", C["tinta"]), lw=0.5,
                                                    shrinkA=1, shrinkB=0)) for d in _CANDIDATOS_PT]
        for n, t in enumerate(tentativas):
            a = ax.annotate(texto, textcoords="offset points", ha="center", va="center", **t, **kw)
            a.update_positions(r)  # sem isso a anotação nova é medida na posição antiga
            bb = Text.get_window_extent(a, r)  # só o texto, sem a linha de chamada
            if not any(bb.overlaps(o) for o in ocupados):
                break
            if n < len(tentativas) - 1:
                a.remove()
        else:
            logging.getLogger("figuras_livro").warning("rótulo %s sem posição livre", texto)
        if n:
            logging.getLogger("figuras_livro").info("rótulo %s deslocado %s pt, com linha de chamada", texto, t["xytext"])
        ocupados.append(folga(bb))
        criados.append(a)
    return criados


VET = P / "vetorizado"
ARQ_PD_OCUPACAO = VET / "ocupacao-urbana_plano-diretor-uruguaiana_2013_vetorial_extraido-de-pdf.gpkg"
ARQ_PD_CHEIA = VET / "linhas-de-cheia_plano-diretor-uruguaiana_2013_vetorial_extraido-de-pdf.gpkg"
ARQ_PD_BASE = VET / "base-urbana_plano-diretor-uruguaiana_2013_vetorial_extraido-de-pdf.gpkg"


def _painel_4_4a(ax, axl, mun, setores, bater, bairros, agua):
    """(a) setores de risco do SGB (2014) e áreas BATER do IBGE (2018) sobre os bairros (conteúdo da rodada A19)."""
    import matplotlib.patheffects as pe
    quadro = pd.concat([setores.geometry, bater.geometry, bairros.geometry]).total_bounds
    E.eixo_mapa(ax)
    agua.plot(ax=ax, color="#d6e8f0", edgecolor="none", zorder=0)
    bairros.plot(ax=ax, facecolor="#f7f6f3", edgecolor=C["contexto"], lw=0.4, zorder=1)
    col_nome = "NM_BAIRRO" if "NM_BAIRRO" in bairros else [c for c in bairros.columns if "nome" in c.lower() or "NM_" in c][0]
    usados, nomes_bairro = [], []
    for _, b in bairros.iterrows():
        pt = b.geometry.representative_point()
        x, y = pt.x, pt.y
        while any(abs(x - ux) < 900 and abs(y - uy) < 160 for ux, uy in usados):  # afasta rótulos colados
            y -= 180
        usados.append((x, y))
        nomes_bairro.append(ax.text(x, y, str(b[col_nome]), ha="center", va="center", fontsize=4.2, color=C["tinta2"],
                                    zorder=6, path_effects=[pe.withStroke(linewidth=1.5, foreground="white")]))
    setores.plot(ax=ax, facecolor=mcolors.to_rgba(C["laranja"], 0.30), edgecolor=C["laranja"], lw=1.0, zorder=3)
    bater.plot(ax=ax, facecolor="none", edgecolor=C["primaria"], lw=1.0, ls="--", hatch="////", zorder=4)
    x0, y0, x1, y1 = quadro
    dx, dy = (x1 - x0) * 0.04, (y1 - y0) * 0.04
    ax.set_xlim(x0 - dx, x1 + dx)
    ax.set_ylim(y0 - dy, y1 + dy)
    limite(ax, mun, lw=0.6)
    leg = [Patch(facecolor=mcolors.to_rgba(C["laranja"], 0.30), edgecolor=C["laranja"], lw=1.0,
                 label=f"SGB — setores de risco, 2014 (S1–S{len(setores)})"),
           Patch(facecolor="none", edgecolor=C["primaria"], lw=1.0, ls="--", hatch="////",
                 label=f"IBGE — áreas de risco, 2018 (A1–A{len(bater)})"),
           Patch(facecolor="#f7f6f3", edgecolor=C["contexto"], lw=0.4, label="bairros (IBGE, Censo 2022)"),
           Patch(facecolor="#d6e8f0", label="rio Uruguai e áreas de água")]
    legenda_lateral(axl, leg)
    E.barra_escala(ax, 2, pos=(0.04, 0.05))
    E.seta_norte(ax, pos=(0.04, 0.88))
    return nomes_bairro


def _rotulos_4_4a(ax, setores, bater, nomes_bairro):
    # Rótulos S1–S4 e A1–A3 por último, já com o layout pronto: vão para a primeira posição que não toca
    # nome de bairro nem outro rótulo; se saem do lugar, ganham linha de chamada (rodada A23: "S2" cobria
    # "Bela Vista"). A posição de partida é a da rodada A19 (S a noroeste, A a sudeste do ponto interno).
    caixa = dict(boxstyle="round,pad=0.12", facecolor="white", edgecolor="none", alpha=0.8)
    rot = []
    for i, (_, s) in enumerate(setores.sort_values(setores.columns[0]).iterrows(), 1):
        pt = s.geometry.representative_point()
        rot.append(((pt.x, pt.y), (pt.x - 180, pt.y + 120), f"S{i}", dict(fontsize=E.TAM_TEXTO - 1.5, fontweight="bold",
                                                                      color=C["laranja"], zorder=7, bbox=caixa)))
    for i, (_, s) in enumerate(bater.sort_values("GEO_BATER").iterrows(), 1):
        pt = s.geometry.representative_point()
        rot.append(((pt.x, pt.y), (pt.x + 180, pt.y - 120), f"A{i}", dict(fontsize=E.TAM_TEXTO - 1.5, fontweight="bold",
                                                                      color=C["primaria"], zorder=7, bbox=caixa)))
    rotulos_com_chamada(ax, rot, nomes_bairro)


def legenda_lateral(axl, handles):
    """Legenda num eixo próprio, ao lado do mapa, para não cobrir o desenho."""
    axl.axis("off")
    axl.legend(handles=handles, loc="center left", fontsize=E.TAM_TEXTO - 1, frameon=False, borderaxespad=0,
               handlelength=1.6, labelspacing=0.7)


def _painel_4_4b(ax, axl, assent, zona, quadras, agua):
    """(b) os 89 assentamentos irregulares do Plano Diretor (Mapa 6) sobre a zona de risco do mesmo Plano (Mapa 10).

    O que toca a zona (interseção de área > 0) vai em vermelho cheio; o resto, em cinza com contorno.
    """
    E.eixo_mapa(ax)
    zu = zona.geometry.union_all()
    toca = assent.geometry.intersects(zu) & (assent.geometry.intersection(zu).area > 0)
    quadro = assent.total_bounds  # área urbana: o quadro é o dos assentamentos, e a zona é cortada nele
    agua.plot(ax=ax, color="#d6e8f0", edgecolor="none", zorder=0)
    quadras.plot(ax=ax, facecolor="#f4f3ef", edgecolor="#dcdcd6", lw=0.15, zorder=1)
    zona.plot(ax=ax, facecolor=mcolors.to_rgba(C["primaria"], 0.22), edgecolor=C["primaria"], lw=0.7, zorder=2)
    assent[~toca].plot(ax=ax, facecolor="#cfd4d1", edgecolor=C["tinta2"], lw=0.45, zorder=3)
    # contorno grosso na cor do preenchimento: os círculos pequenos da planta (~60 m) ficam visíveis de relance
    assent[toca].plot(ax=ax, facecolor=C["destaque"], edgecolor=C["destaque"], lw=1.4, zorder=4)
    x0, y0, x1, y1 = quadro
    dx, dy = (x1 - x0) * 0.06, (y1 - y0) * 0.08
    ax.set_xlim(x0 - dx, x1 + dx)
    ax.set_ylim(y0 - dy, y1 + dy)
    n_t, n = int(toca.sum()), len(assent)
    leg = [Patch(facecolor=C["destaque"], edgecolor=C["destaque"], lw=1.4,
                 label=f"assentamento que toca a zona de risco ({n_t} de {n})"),
           Patch(facecolor="#cfd4d1", edgecolor=C["tinta2"], lw=0.45, label=f"demais assentamentos ({n - n_t})"),
           Patch(facecolor=mcolors.to_rgba(C["primaria"], 0.22), edgecolor=C["primaria"], lw=0.7,
                 label="zona de risco do Plano Diretor"),
           Patch(facecolor="#f4f3ef", edgecolor="#dcdcd6", lw=0.3, label="quadras (Plano Diretor)"),
           Patch(facecolor="#d6e8f0", label="rio Uruguai e áreas de água")]
    legenda_lateral(axl, leg)
    E.barra_escala(ax, 2, pos=(0.74, 0.05))  # canto sem zona de risco nem assentamento
    E.seta_norte(ax, pos=(0.04, 0.88))
    return n_t, n


def fig_4_4(saida):
    """Figura 4.4 em dois painéis (rodada A76), com numeração e legenda únicas.

    (a) o conteúdo da rodada A19: setores de risco do SGB (2014) e áreas BATER (2018) sobre os bairros;
    (b) os 89 assentamentos irregulares do Plano Diretor de 2013 sobre a zona de risco do mesmo Plano.
    As camadas do (b) foram extraídas por nós da planta anexa à LC nº 3/2014 (V014 e V009, conferidas
    pelo responsável em 25/11/2026 e 04/10/2026; V008 dá as quadras de fundo). Nenhum ponto de endereço.
    """
    arq_s = R / "vetor" / "relatorio-setorizacao-risco_sgb_2014_02-sig-uruguaiana-rs-risco.zip"
    arq_b = R / "vetor" / "populacao-areas-de-risco_ibge_2018_bater.zip"
    arq_bairros = G / "bairros.geojson"
    arq_agua = R / "vetor" / "hidrografia-area-agua_osm_atual_vetorial.gpkg"
    mun = municipio()
    setores = ler(f"zip://{arq_s}!Shape/RS_UR_SR_CPRM.shp")
    bater = gpd.read_file(f"zip://{arq_b}")
    bater = bater[bater["GEO_MUN"].astype(str).str.startswith(str(mun.get("codarea", ["4322400"]).iloc[0])[:7])].to_crs(CRS)
    bairros = ler(arq_bairros)
    agua = gpd.clip(ler(arq_agua), mun.buffer(5000))
    assent = ler(ARQ_PD_OCUPACAO, layer="assentamentos_irregulares")
    zona = ler(ARQ_PD_CHEIA, layer="zona_de_risco")
    zona["geometry"] = zona.geometry.buffer(0)
    quadras = ler(ARQ_PD_BASE, layer="quadras")
    # 15 cm: dois mapas largos empilhados, cada um com a legenda numa coluna ao lado
    fig, axd = E.nova_figura(15, mosaico=[["a", "la"], ["b", "lb"]], rodape_cm=1.3, width_ratios=[3.1, 1])
    nomes = _painel_4_4a(axd["a"], axd["la"], mun, setores, bater, bairros, agua)
    n_t, n = _painel_4_4b(axd["b"], axd["lb"], assent, zona, quadras, agua)
    for k, txt in (("a", "(a) Setores de risco (SGB, 2014) e áreas de risco (IBGE, 2018), sobre os bairros"),
                   ("b", "(b) Assentamentos irregulares e zona de risco do Plano Diretor (2013), área urbana")):
        axd[k].set_title(txt, loc="left", fontsize=E.TAM_TEXTO - 0.5, color=C["tinta"], pad=3)
    axd["b"].text(0.99, 0.985, "SIRGAS 2000 / UTM 21S (EPSG:31981)", transform=axd["b"].transAxes, ha="right", va="top",
                  fontsize=E.TAM_TEXTO - 2.5, color=C["tinta2"], zorder=20)
    E.rodape(fig, "(a) Fonte: SGB/CPRM, setorização de risco geológico de Uruguaiana (2014); IBGE, População em áreas de risco "
                  "(BATER, 2018); IBGE, bairros 2022.\n"
                  "(b) Camadas extraídas por nós da planta anexa à LC nº 3/2014 de Uruguaiana (Mapas 6 e 10, planta de 10/11/2013), "
                  "com erro de posição de 2,75 m (RMS);\nmapa base creditado na planta a Encop Engenharia e Foz do Brasil. "
                  "Os assentamentos pequenos são círculos na planta.\nÁgua, nos dois painéis: © colaboradores do OpenStreetMap.")
    _rotulos_4_4a(axd["a"], setores, bater, nomes)
    return fig, {"produto": [arq_s, arq_b, arq_bairros, arq_agua, ARQ_PD_OCUPACAO, ARQ_PD_CHEIA, ARQ_PD_BASE],
                 "fonte": ("(a) Serviço Geológico do Brasil, Setorização de áreas de risco geológico — Uruguaiana (2014); IBGE, "
                           "População em áreas de risco no Brasil (2018); IBGE, Censo 2022, bairros. (b) Uruguaiana, Plano Diretor "
                           "(LC nº 3/2014), Mapas 6 e 10, planta de 10/11/2013 — camadas extraídas pelo projeto (RMS 2,75 m; mapa "
                           "base: Encop Engenharia / Foz do Brasil)"),
                 "ativos": ("RD03 (livre); RD04 (livre); TB02 (livre); TB09 (livre); TB28 (livre, conferida 25/11/2026); "
                            "TB26 (livre); TB21 (livre)"),
                 "nota": f"(b): {n_t} de {n} assentamentos tocam a zona de risco"}


# ---------------------------------------------------------------- 8.4 malha viária e equipamentos
def fig_8_4(saida):
    arq_dnit, arq_osm = G / "malha-viaria-dnit.geojson", G / "malha-viaria.geojson"
    arq_esc, arq_ubs = G / "escolas-inep.geojson", G / "unidades-saude-esf-ubs.geojson"
    mun = municipio()
    dnit = ler(arq_dnit)
    osm = gpd.clip(ler(arq_osm), mun)
    esc = gpd.clip(ler(arq_esc), mun)
    ubs = gpd.clip(ler(arq_ubs), mun)
    hw = osm["highway"].astype(str) if "highway" in osm else pd.Series("", index=osm.index)
    principais = hw.str.contains("primary|secondary|trunk|tertiary")
    fig, axs = E.nova_figura(10, mosaico=[["mun", "urb"]], width_ratios=[1, 1.05])
    a1, a2 = axs["mun"], axs["urb"]
    # recorte urbano: envoltória dos equipamentos urbanos + margem
    pts = pd.concat([esc.geometry, ubs.geometry])
    nucleo = pts[pts.distance(pts.unary_union.centroid) < 8000]
    ux0, uy0, ux1, uy1 = nucleo.total_bounds
    lado = max(ux1 - ux0, uy1 - uy0) * 1.12
    cx, cy = (ux0 + ux1) / 2, (uy0 + uy1) / 2
    for ax, urbano in ((a1, False), (a2, True)):
        E.eixo_mapa(ax)
        mun.plot(ax=ax, color="#f7f6f3", edgecolor="none", zorder=0)
        if urbano:
            osm.plot(ax=ax, color=C["contexto"], lw=0.25, zorder=1)
        else:
            osm[principais].plot(ax=ax, color=C["contexto"], lw=0.4, zorder=1)
        dnit.plot(ax=ax, color=C["destaque"], lw=1.6 if not urbano else 2.0, zorder=2)
        esc.plot(ax=ax, marker="s", markersize=7 if not urbano else 10, color=C["amarelo"], edgecolor=C["tinta"], linewidth=0.3, zorder=4)
        ubs.plot(ax=ax, marker="o", markersize=8 if not urbano else 12, color=C["primaria"], edgecolor="white", linewidth=0.4, zorder=5)
        limite(ax, mun, lw=0.6)
    enquadrar(a1, mun)
    a2.set_xlim(cx - lado / 2, cx + lado / 2)
    a2.set_ylim(cy - lado / 2, cy + lado / 2)
    a1.add_patch(__import__("matplotlib").patches.Rectangle((cx - lado / 2, cy - lado / 2), lado, lado, fill=False,
                                                             edgecolor=C["tinta"], lw=0.7, zorder=8))
    a1.annotate("área urbana →", (cx + lado / 2, cy + lado / 2), xytext=(3, 3), textcoords="offset points",
                fontsize=E.TAM_TEXTO - 2, color=C["tinta"], zorder=8)
    # rótulo das rodovias federais no mapa do município
    if "vl_br" in dnit:
        for br, g in dnit.dissolve("vl_br").iterrows():
            linha = g.geometry
            pt = linha.interpolate(0.5, normalized=True) if hasattr(linha, "interpolate") else linha.centroid
            if mun.geometry.iloc[0].buffer(2000).contains(pt):
                a1.text(pt.x, pt.y, f"BR-{int(float(br)):03d}", fontsize=E.TAM_TEXTO - 2, color=C["destaque"],
                        fontweight="bold", ha="center", va="center", zorder=9,
                        bbox=dict(boxstyle="round,pad=0.1", facecolor="white", edgecolor="none", alpha=0.85))
    leg = [Line2D([], [], color=C["destaque"], lw=1.8, label="rodovia federal (DNIT)"),
           Line2D([], [], color=C["contexto"], lw=0.6, label="vias (OpenStreetMap)"),
           Line2D([], [], marker="s", ls="", color=C["amarelo"], markeredgecolor=C["tinta"], markeredgewidth=0.3,
                  label=f"escola (INEP, {len(esc)})"),
           Line2D([], [], marker="o", ls="", color=C["primaria"], markeredgecolor="white", label=f"unidade de saúde ESF/UBS ({len(ubs)})")]
    fig.legend(handles=leg, loc="lower center", ncol=4, bbox_to_anchor=(0.5, 0.055), fontsize=E.TAM_TEXTO - 1.5)
    fig.get_layout_engine().set(rect=(0, 0.13, 1, 0.87))
    E.barra_escala(a1, 20)
    E.barra_escala(a2, 2)
    E.seta_norte(a1, pos=(0.06, 0.90))
    E.nota_crs(a2)
    E.rodape(fig, "Fonte: DNIT, SNV (202607A); © colaboradores do OpenStreetMap (ODbL); INEP, Catálogo de Escolas; CNES, cadastro revisado das unidades (2026).")
    return fig, {"produto": [arq_dnit, arq_osm, arq_esc, arq_ubs],
                 "fonte": "DNIT, Sistema Nacional de Viação; © colaboradores do OpenStreetMap (ODbL); INEP, Catálogo de Escolas; Ministério da Saúde, CNES (cadastro revisado pelo projeto)",
                 "ativos": "IF05 (livre); IF04 (livre); IF03 (livre); SA01 (livre, selo em_confirmacao)"}


# ---------------------------------------------------------------- 3.4 esquema do zero da régua
# Rodada A44: esquema de dupla escala. Um eixo central de régua (cm) e dois eixos de altitude, um por
# zero, na MESMA escala; como o eixo vertical é a régua, a mesma altitude cai 83,3 cm mais baixo no
# eixo do zero dos estudos — o deslocamento aparece na geometria. A conversão está em zero_regua.py
# (zero e leitura de 1983 são parâmetros; toda altitude volta com o zero e a procedência).
# A cota de 53 m do Plano Diretor entra como valor de texto (Art. 97); a camada cota_53m (Mapa 10)
# existe mas está bloqueada para publicação e não é lida nem desenhada.
COTA_PLANO_DIRETOR_M = 53.0
COTAS_OPERACIONAIS_CM = {"alerta": 750, "inundação": 850}
# valores conferidos na rodada A43; a figura para se o código não os reproduzir
CONFERENCIA_3_4 = {("sgb", 1356): 52.19, ("sgb", 1358): 52.21, ("estudos", 1356): 53.02, ("estudos", 1358): 53.04,
                   ("53m", "sgb"): 1437, ("53m", "estudos"): 1354, "dif_cm": 83.3}


def _conferir_3_4(estacao):
    import zero_regua as Z
    erros = []
    for (zero, cm), esperado in [(k, v) for k, v in CONFERENCIA_3_4.items() if isinstance(k, tuple) and k[0] != "53m"]:
        obtido = round(Z.altitude_da_regua(cm, zero, estacao)["altitude_m"], 2)
        if obtido != esperado:
            erros.append(f"{zero} {cm} cm: {obtido} m, esperado {esperado} m")
    for zero in ("sgb", "estudos"):
        obtido = round(Z.regua_da_altitude(COTA_PLANO_DIRETOR_M, zero, estacao)["cota_cm"])
        if obtido != CONFERENCIA_3_4[("53m", zero)]:
            erros.append(f"53 m pelo zero {zero}: {obtido} cm, esperado {CONFERENCIA_3_4[('53m', zero)]} cm")
    if round(Z.diferenca_zeros_cm(estacao=estacao), 1) != CONFERENCIA_3_4["dif_cm"]:
        erros.append(f"diferença dos zeros {Z.diferenca_zeros_cm(estacao=estacao):.1f} cm")
    if erros:
        raise ValueError("figura 3.4: valores não fecham com a conferência da A43 — " + "; ".join(erros))


def _leitura_da_serie(estacao: str) -> str:
    """Rodada A45: a 3.4 usa a mesma leitura de 1983 que a série de máximas anuais do capítulo 3
    (Weibull da 3.3, Mann-Kendall/Sen da 12.2). Lê o valor de 1983 no produto e devolve a chave de
    zero_regua.LEITURAS_1983 que tem esse valor; para se nenhuma tiver."""
    import zero_regua as Z
    arq = P / "rio_regua_1940-2026_anual.csv"
    r = pd.read_csv(arq)
    v = r.loc[r["ano"] == 1983, "maxima_cm"]
    if len(v) != 1:
        raise ValueError(f"figura 3.4: 1983 não está (ou está repetido) em {arq.name}")
    achadas = [k for k, l in Z.LEITURAS_1983[estacao].items() if l["cota_cm"] == float(v.iloc[0])]
    if len(achadas) != 1:
        raise ValueError(f"figura 3.4: a máxima de 1983 da série ({v.iloc[0]} cm) não bate com nenhuma leitura de zero_regua")
    return achadas[0]


ROTULO_LEITURA_1983 = {"media_diaria": ("média diária publicada", "média"), "leitura_17h": ("maior leitura do dia (17h)", "17h")}


def fig_3_4(saida, leitura_1983: str | None = None, estacao: str = "77150000"):
    """leitura_1983=None: a mesma leitura da série de máximas anuais (rodada A45)."""
    from datetime import date
    import matplotlib.patches as mpatches
    import zero_regua as Z
    if estacao == "77150000":
        _conferir_3_4(estacao)
    if leitura_1983 is None:
        leitura_1983 = _leitura_da_serie(estacao)
    zeros = {"sgb": Z.ZEROS_REGUA[estacao]["sgb"], "estudos": Z.ZEROS_REGUA[estacao]["estudos"]}
    principal = Z.leitura_1983(leitura_1983, estacao)
    outra = Z.leitura_1983("leitura_17h" if leitura_1983 == "media_diaria" else "media_diaria", estacao)
    pico, pico2 = principal["cota_cm"], outra["cota_cm"]
    alt = {z: Z.altitude_da_regua(pico, z, estacao) for z in zeros}
    alt2 = {z: Z.altitude_da_regua(pico2, z, estacao) for z in zeros}
    pd53 = {z: Z.regua_da_altitude(COTA_PLANO_DIRETOR_M, z, estacao) for z in zeros}
    c53 = {z: pd53[z]["cota_cm"] for z in zeros}
    dist = {z: c53[z] - pico for z in zeros}  # >0: o 53 m fica acima do pico
    dif = Z.diferenca_zeros_cm(estacao=estacao)
    dif53 = c53["sgb"] - c53["estudos"]  # = dif, por construção

    def acima_abaixo(cm):
        return f"{E.num(abs(cm), 0)} cm {'acima' if cm >= 0 else 'abaixo'} do pico"

    fig, axs = E.nova_figura(12, mosaico=[["geral", "zoom"]], width_ratios=[1.45, 1.0], rodape_cm=2.4)
    XL, XC, XR = 1.8, 5.0, 8.2  # eixo do zero SGB, régua, eixo do zero dos estudos
    cor = {"sgb": C["primaria"], "estudos": C["laranja"]}
    mk = {"sgb": "o", "estudos": "s"}
    x_eixo = {"sgb": XL, "estudos": XR}
    tz = E.TAM_TEXTO - 2.5
    cab = {"sgb": "SGB/CPRM, GNSS,\ndatum de Imbituba (2024)", "estudos": "estudos anteriores,\norigem não declarada"}
    seta = dict(arrowstyle="<->,head_length=0.35,head_width=0.18", mutation_scale=6, lw=0.7, shrinkA=0, shrinkB=0)

    def eixos(ax, y0, y1, passo_cm, rot_cm, passo_m, rot_m, casas_m, tam):
        ax.set_xlim(0, 10)
        ax.axis("off")
        ax.plot([XC, XC], [y0, y1], color=C["tinta"], lw=1.1, zorder=3)
        for cm in np.arange(np.ceil(y0 / passo_cm) * passo_cm, y1 + 1e-6, passo_cm):
            ax.plot([XC - 0.12, XC + 0.12], [cm, cm], color=C["tinta"], lw=0.6, zorder=3)
            if abs(cm / rot_cm - round(cm / rot_cm)) < 1e-6:
                ax.text(XC + 0.2, cm, E.milhar(cm), fontsize=tam, color=C["tinta"], va="center", ha="left", zorder=4)
        for z, x in x_eixo.items():
            ax.plot([x, x], [y0, y1], color=cor[z], lw=1.1, zorder=3)
            zm = zeros[z]["zero_m"]
            lado = -1 if z == "sgb" else 1
            for k in range(int(np.ceil((zm + y0 / 100) / passo_m - 1e-9)), int(np.floor((zm + y1 / 100) / passo_m + 1e-9)) + 1):
                m = k * passo_m
                y = (m - zm) * 100
                ax.plot([x, x + lado * 0.14], [y, y], color=cor[z], lw=0.6, zorder=3)
                if abs(m / rot_m - round(m / rot_m)) < 1e-6:
                    ax.text(x + lado * 0.22, y, E.num(m, casas_m), fontsize=tam, color=cor[z], va="center",
                            ha="right" if z == "sgb" else "left", zorder=4)

    def cabecalhos(ax, y, curto):
        ax.text(XC, y, "Régua\n(cm)", ha="center", va="bottom", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"],
                fontweight="bold", linespacing=1.1)
        for z, x in x_eixo.items():
            casas = 3 if z == "sgb" else 2
            t = f"Altitude (m)\nzero {E.num(zeros[z]['zero_m'], casas)} m" + ("" if curto else "\n" + cab[z])
            ax.text(x, y, t, ha="center", va="bottom", fontsize=E.TAM_TEXTO - 2, color=cor[z], linespacing=1.1,
                    fontweight="bold")

    def tracejados_53(ax, ms):
        # Rodada A45: dois segmentos HORIZONTAIS, cada um na sua altura de régua (toda horizontal = mesma
        # leitura de régua); a diferença entre eles vai numa seta vertical junto ao eixo da régua.
        ax.plot([XL, XC], [c53["sgb"]] * 2, color=C["primaria"], lw=0.8, ls="--", zorder=3)
        ax.plot([XC, XR], [c53["estudos"]] * 2, color=C["laranja"], lw=0.8, ls="--", zorder=3)
        for z, x in x_eixo.items():  # losango = o 53 m em cada eixo de altitude
            ax.plot(x, c53[z], marker="D", color="white", markeredgecolor=cor[z], markeredgewidth=1.0, markersize=ms, zorder=7)
        ax.annotate("", xy=(XC - 0.3, c53["estudos"]), xytext=(XC - 0.3, c53["sgb"]), arrowprops=dict(seta, color=C["tinta"]))

    # ---------------- painel geral, 0 a 1.500 cm
    ax = axs["geral"]
    eixos(ax, 0, 1500, 100, 500, 1.0, 1.0, 0, E.TAM_TEXTO - 2)
    ax.set_ylim(-30, 1800)
    cabecalhos(ax, 1545, curto=False)
    for z, x in x_eixo.items():
        ax.plot(x, 0, marker=mk[z], color=cor[z], markersize=4, zorder=5)
    for nome, cm in COTAS_OPERACIONAIS_CM.items():  # cotas operacionais: valem para qualquer zero
        ax.plot([XL, XR], [cm, cm], color=C["contexto"], lw=0.7, ls=":", zorder=2)
        ax.text(XC - 0.15, cm + 12, f"{nome} {E.milhar(cm)} cm", ha="right", va="bottom", fontsize=tz, color=C["tinta2"])
    ax.plot([XL, XR], [pico, pico], color=C["tinta"], lw=1.3, zorder=4)
    ax.text(XC + 0.15, pico - 30, f"pico de 1983: {E.milhar(pico)} cm", ha="left", va="top", fontsize=tz,
            color=C["tinta"], fontweight="bold")
    for z, x in x_eixo.items():
        ax.plot(x, pico, marker=mk[z], color=cor[z], markersize=4.5, zorder=6)
    tracejados_53(ax, 4)
    ax.text(XL + 0.25, c53["sgb"] + 14, "53 m pelo zero do SGB", ha="left", va="bottom", fontsize=tz - 0.5, color=C["primaria"])
    ax.text(XR - 0.25, c53["estudos"] + 14, "53 m pelo zero\ndos estudos", ha="right", va="bottom", fontsize=tz - 0.5,
            color=C["laranja"], linespacing=1.05)
    ax.add_patch(mpatches.Rectangle((XL - 0.95, 1325), (XR - XL) + 1.9, 135, facecolor="none", edgecolor=C["base"], lw=0.6, zorder=1))
    ax.text(XR + 1.0, 1392, "ampliado\nao lado", ha="left", va="center", fontsize=tz, color=C["tinta2"])
    # deslocamento entre os zeros: o zero dos estudos (39,46 m), lido no eixo do SGB, cai em 83,3 cm de régua.
    # Colchete de pontas retas (rodada A45: a seta de duas pontas, curta demais aqui, parecia um losango).
    ax.annotate("", xy=(XL + 0.35, 0), xytext=(XL + 0.35, dif),
                arrowprops=dict(arrowstyle="|-|,widthA=0.25,widthB=0.25", mutation_scale=6, color=C["tinta2"], lw=0.7,
                                shrinkA=0, shrinkB=0))
    ax.plot([XL, XL + 0.45], [dif, dif], color=C["tinta2"], lw=0.5, ls=":")
    ax.text(XL + 0.6, dif / 2, f"o zero dos estudos\nfica {E.num(dif, 1)} cm acima\ndo zero do SGB",
            ha="left", va="center", fontsize=tz, color=C["tinta2"], linespacing=1.1)
    # Rodada A46: a sobreposição do 53 m (zero dos estudos) com o pico, nesta escala, é declarada como conteúdo.
    ax.text(XC + 0.95, 30,
            f"A mesma altitude cai\n{E.num(dif, 1)} cm mais baixo na\nrégua do lado dos\nestudos. Por isso o 53 m\n"
            "do Plano Diretor, lido\ncom o zero dos estudos,\ncai quase sobre o pico\nde 1983 — nesta escala\n"
            "os dois traços se\nconfundem. É essa\ncoincidência que\nalimenta a confusão\nentre as duas cotas.\n"
            "O painel ampliado\nsepara os dois.",
            ha="left", va="bottom", fontsize=tz - 0.4, color=C["tinta2"], linespacing=1.12)
    ax.text((XL + XC) / 2 - 0.05, 470,
            "O 53 m do Plano Diretor\né o contorno da zona de\nrisco (LC 3/2014, Art. 97);\nnenhuma fonte o descreve\n"
            "como cota da cheia de 1983.",
            ha="center", va="center", fontsize=tz, color=C["tinta2"], linespacing=1.15)
    # rótulo da seta entre as duas alturas do 53 m (mesmo valor e estilo do painel ampliado)
    ax.text(XC - 0.45, (c53["sgb"] + c53["estudos"]) / 2, f"{E.num(dif53, 1)} cm", ha="right", va="center",
            fontsize=tz, color=C["tinta"], fontweight="bold")

    # ---------------- painel ampliado, 1.330 a 1.460 cm
    az = axs["zoom"]
    eixos(az, 1330, 1460, 10, 20, 0.1, 0.2, 1, tz)
    az.set_ylim(1292, 1510)
    cabecalhos(az, 1470, curto=True)
    az.plot([XL, XR], [pico, pico], color=C["tinta"], lw=1.3, zorder=4)
    az.plot([XL, XR], [pico2, pico2], color=C["tinta"], lw=0.7, ls=(0, (2, 1.5)), zorder=4)
    for z, x in x_eixo.items():
        az.plot(x, pico, marker=mk[z], color=cor[z], markersize=4.5, zorder=6)
        az.plot(x, pico2, marker=mk[z], color=cor[z], markersize=3, markerfacecolor="white", zorder=6)
    tracejados_53(az, 4.5)
    az.text(XC - 0.45, (c53["sgb"] + c53["estudos"]) / 2 + 12, f"{E.num(dif53, 1)} cm", ha="right", va="center",
            fontsize=tz, color=C["tinta"], fontweight="bold")
    # altitude do pico em destaque (leitura principal), em cada eixo
    az.text(XL + 0.2, pico + 4, f"{E.num(alt['sgb']['altitude_m'], 2)} m", ha="left", va="bottom", fontsize=tz,
            color=C["primaria"], fontweight="bold")
    az.text(XR - 0.2, pico + 4, f"{E.num(alt['estudos']['altitude_m'], 2)} m", ha="right", va="bottom", fontsize=tz,
            color=C["laranja"], fontweight="bold")
    # rótulos das duas leituras, à esquerda da régua: a de cima acima da linha, a de baixo abaixo
    (y_alta, r_alta), (y_baixa, r_baixa) = sorted([(pico, leitura_1983), (pico2, outra["qual"])], reverse=True)
    az.text(XC - 0.5, y_alta + 3, f"{E.milhar(y_alta)} ({ROTULO_LEITURA_1983[r_alta][1]})", ha="right", va="bottom",
            fontsize=tz - 0.5, color=C["tinta"] if y_alta == pico else C["tinta2"])
    az.text(XC - 0.5, y_baixa - 3, f"{E.milhar(y_baixa)} ({ROTULO_LEITURA_1983[r_baixa][1]})", ha="right", va="top",
            fontsize=tz - 0.5, color=C["tinta"] if y_baixa == pico else C["tinta2"])
    az.text(XL + 0.25, c53["sgb"] + 3, "53 m pelo\nzero do SGB", ha="left", va="bottom", fontsize=tz, color=C["primaria"],
            linespacing=1.05)
    az.text(XL + 0.25, c53["sgb"] - 4, f"{E.milhar(round(c53['sgb']))} cm,\n{acima_abaixo(dist['sgb']).replace(' do pico', chr(10) + 'do pico')}", ha="left", va="top",
            fontsize=tz, color=C["primaria"], linespacing=1.1)
    # abaixo do fim dos eixos, onde não cruza a régua (sem fio de ligação: seria um traço inclinado)
    az.text(XR + 0.3, 1324, f"53 m pelo zero dos estudos:\n{E.milhar(round(c53['estudos']))} cm, {acima_abaixo(dist['estudos'])}",
            ha="right", va="top", fontsize=tz, color=C["laranja"], linespacing=1.1)

    rot_p, rot_o = ROTULO_LEITURA_1983[leitura_1983][0], ROTULO_LEITURA_1983[outra["qual"]][0]
    if leitura_1983 == "leitura_17h":
        frase_2 = (f"{rot_o.capitalize()} {E.milhar(pico2)} cm: {E.num(alt2['sgb']['altitude_m'], 2)} m · "
                   f"{E.num(alt2['estudos']['altitude_m'], 2)} m. É o valor que os estudos converteram: daí os "
                   f"{E.num(alt2['estudos']['altitude_m'], 2)} m da literatura, e não {E.num(alt['estudos']['altitude_m'], 2)} m.")
    else:
        frase_2 = (f"{rot_o.capitalize()} {E.milhar(pico2)} cm (mesmo dia): {E.num(alt2['sgb']['altitude_m'], 2)} m · "
                   f"{E.num(alt2['estudos']['altitude_m'], 2)} m — os {E.num(abs(pico2 - pico), 0)} cm de diferença vêm só da escolha da leitura.")
    linhas_txt = [
        f"Pico de 19/07/1983 — {rot_p}, {E.milhar(pico)} cm, a da série de máximas anuais: "
        f"{E.num(alt['sgb']['altitude_m'], 2)} m pelo zero do SGB · {E.num(alt['estudos']['altitude_m'], 2)} m pelo zero dos estudos.",
        frase_2,
        f"Cota de 53 m do Plano Diretor na régua: {E.milhar(round(c53['sgb']))} cm pelo zero do SGB "
        f"({acima_abaixo(dist['sgb'])}) · {E.milhar(round(c53['estudos']))} cm pelo zero dos estudos ({acima_abaixo(dist['estudos'])}).",
        "Alerta (750 cm) e inundação (850 cm) são leituras de régua e não dependem do zero.",
    ]
    fig.text(0.012, 0.088, "\n".join(linhas_txt), ha="left", va="bottom", fontsize=E.TAM_TEXTO - 2.3, color=C["tinta"],
             linespacing=1.35, wrap=False)
    E.rodape(fig, "Esquema; escala vertical única nos três eixos. Fontes: ANA, HidroWeb, estação 77150000 (19/07/1983); SGB, nota técnica\n"
                  "de 2024 (zero 38,627 m); Aimon (2017) (zero de 39,46 m, implícito); Plano Diretor de Uruguaiana, LC 3/2014, Art. 97 (53 m).")

    def conv(r):
        return {"cota_cm": r["cota_cm"], "zero": r["zero"], "zero_m": r["zero_m"], "altitude_m": round(r["altitude_m"], 3)}
    registro = {
        "figura": "3.4", "titulo": "esquema do zero da régua: os dois valores e a cota de 53 m do Plano Diretor",
        "estacao": estacao, "rodada": "A45", "script": "scripts/figuras_livro/mapas_livro.py (fig_3_4); conversão em scripts/figuras_livro/zero_regua.py",
        "zeros": {z: {"zero_m": zeros[z]["zero_m"], "rotulo": zeros[z]["rotulo"], "procedencia": zeros[z]["procedencia"],
                      "declarado_na_fonte": zeros[z]["declarado"]} for z in zeros},
        "diferenca_entre_zeros_cm": round(dif, 1),
        "leituras_1983": {k: {"cota_cm": v["cota_cm"], "descricao": v["descricao"]} for k, v in Z.LEITURAS_1983[estacao].items()},
        "conversoes": [conv(Z.altitude_da_regua(l["cota_cm"], z, estacao)) for l in Z.LEITURAS_1983[estacao].values() for z in zeros],
        "cota_53m_plano_diretor_na_regua_cm": {z: round(c53[z], 1) for z in zeros},
        "distancia_53m_ao_pico_principal_cm": {z: round(dist[z], 1) for z in zeros},
        "leitura_principal": {"qual": leitura_1983, "cota_cm": pico,
                              "por_que": "a figura usa a mesma leitura da série de máximas anuais do capítulo 3 "
                                         "(data/processed/rio_regua_1940-2026_anual.csv, máxima = maior leitura das 7h/17h do ano; "
                                         "base do Weibull da fig. 3.3 e do Mann-Kendall/Sen da fig. 12.2); a outra leitura fica "
                                         "na figura, marcada e identificada"},
        "camada_cota_53m": "a camada cota_53m (TB26, Mapa 10 do Plano Diretor) existe, mas está bloqueada para publicação; "
                           "não foi lida nem desenhada — o 53 m entra como valor de texto (LC 3/2014, Art. 97)",
        "data_geracao": date.today().isoformat(),
    }
    logging.getLogger("figuras_livro").info("3.4: leitura %s (%d cm)", leitura_1983, pico)
    return fig, {"produto": [P / "rio_regua_1940-2026_anual.csv"],
                 "fonte": f"Esquema. ANA, HidroWeb, estação 77150000 (cheia de 19/07/1983: {rot_p} {E.milhar(pico)} cm, a da série "
                          f"de máximas anuais; {rot_o} {E.milhar(pico2)} cm); SGB, nota técnica de 2024, zero da régua 38,627 m (GNSS, "
                          "datum de Imbituba); zero de 39,46 m implícito em estudos anteriores (Aimon, 2017), sem origem declarada; "
                          "Plano Diretor de Uruguaiana, LC 3/2014, Art. 97 (cota de 53 m, contorno da zona de risco)",
                 "ativos": "IN04 (livre); cota de 53 m do Plano Diretor citada como valor de texto — a camada cota_53m (TB26, Mapa 10) "
                           "existe, mas está bloqueada para publicação e não é lida nem desenhada",
                 "registro": registro}


# ================================================================ rodada A21
# As quatro figuras que eram cópias raster (1.1, 3.1, 4.1, 9.1), refeitas
# aqui em vetor. Contexto regional (UFs, municípios da UF, países vizinhos)
# vem de scripts/download/contexto_regional.py: IBGE, API de Malhas, e
# Natural Earth 1:10m (domínio público).

ARQ_ESTACAO = R / "nivel-rio_ana_exemplo-consulta.json"  # inventário da estação: coordenadas da régua


def estacao_regua() -> tuple[gpd.GeoDataFrame, dict]:
    import json
    e = json.loads(ARQ_ESTACAO.read_text(encoding="utf-8"))["estacao_selecionada"]
    pt = gpd.GeoDataFrame(geometry=gpd.points_from_xy([float(e["longitude"])], [float(e["latitude"])]), crs="EPSG:4326")
    return pt.to_crs(CRS), e


def _halo(w=1.6):
    import matplotlib.patheffects as pe
    return [pe.withStroke(linewidth=w, foreground="white")]


def posicoes_sem_colisao(nomes, pts, m_por_pt, tam_pt):
    """Afasta na vertical rótulos que colidiriam, com a caixa estimada pelo número de letras.

    Não desenha a figura para medir (desenhar antes do layout fixa a geometria dos eixos).
    m_por_pt: metros do mapa por ponto tipográfico; largura média da letra ~0,55 do corpo.
    """
    larg = [len(n) * 0.55 * tam_pt * m_por_pt for n in nomes]
    alt = 1.25 * tam_pt * m_por_pt
    feitos = []
    for n, (x, y), w in zip(nomes, pts, larg):
        passo, k = alt, 0
        yy = y
        while any(abs(x - fx) < (w + fw) / 2 and abs(yy - fy) < alt for fx, fy, fw in feitos) and k < 12:
            k += 1
            yy = y + (passo * ((k + 1) // 2)) * (1 if k % 2 else -1)  # alterna acima/abaixo, cada vez mais longe
        feitos.append((x, yy, w))
    return [(fx, fy) for fx, fy, _ in feitos]


AGUA = "#bcd9e8"
TERRA = "#f7f6f3"
VIZINHO = "#eceae4"


# ---------------------------------------------------------------- 1.1 localização
def fig_1_1(saida):
    arq_uf = R / "vetor" / "limites-uf_ibge-malhas_atual_vetorial.gpkg"
    mun = municipio()
    cod = str(mun["codarea"].iloc[0])
    arq_mu = R / "vetor" / f"municipios-uf-{cod[:2]}_ibge-malhas_atual_vetorial.gpkg"
    arq_pa = R / "vetor" / "paises_natural-earth_v5_10m.gpkg"
    arq_ag = R / "vetor" / "hidrografia-area-agua_osm_atual_vetorial.gpkg"
    arq_ur = R / "vetor" / "areas-urbanizadas_ibge_2019_recorte-municipio.gpkg"
    for a in (arq_uf, arq_mu, arq_pa):
        if not a.exists():
            raise FileNotFoundError(f"{a.name} ausente: rode scripts/download/contexto_regional.py")
    ufs, mus, paises = ler(arq_uf), ler(arq_mu), ler(arq_pa)
    uf = ufs[ufs["codarea"].astype(str) == cod[:2]]
    agua = ler(arq_ag)
    urb = ler(arq_ur)
    regua, est = estacao_regua()
    fig, axs = E.nova_figura(10, mosaico=[["uf", "mun"]], width_ratios=[1, 1.35])
    a1, a2 = axs["uf"], axs["mun"]

    # A. o município no RS e no Cone Sul
    E.eixo_mapa(a1)
    a1.set_facecolor("#e4eef3")  # mar
    paises.plot(ax=a1, color=VIZINHO, edgecolor=C["contexto"], lw=0.4, zorder=1)
    ufs.plot(ax=a1, color=VIZINHO, edgecolor=C["contexto"], lw=0.35, zorder=2)
    uf.plot(ax=a1, color="#e7dfcc", edgecolor=C["tinta2"], lw=0.6, zorder=3)
    mun.plot(ax=a1, color=C["laranja"], edgecolor=C["tinta"], lw=0.4, zorder=4)
    x0, y0, x1, y1 = uf.total_bounds
    dx, dy = (x1 - x0) * 0.22, (y1 - y0) * 0.22
    a1.set_xlim(x0 - dx * 1.4, x1 + dx * 0.6)
    a1.set_ylim(y0 - dy * 0.9, y1 + dy * 0.9)
    c_uf = uf.geometry.iloc[0].representative_point()
    a1.text(c_uf.x + 40e3, c_uf.y + 20e3, "RIO GRANDE\nDO SUL", ha="center", va="center", fontsize=E.TAM_TEXTO - 1.5,
            color=C["tinta"], fontweight="bold", zorder=6)
    cm = mun.geometry.iloc[0].centroid
    a1.annotate("Uruguaiana", (cm.x, cm.y), xytext=(cm.x - 60e3, cm.y + 150e3), fontsize=E.TAM_TEXTO - 0.5,
                color=C["destaque"], fontweight="bold", ha="center", zorder=7,
                arrowprops=dict(arrowstyle="-", color=C["destaque"], lw=0.6))
    for nome, (fx, fy) in {"ARGENTINA": (0.14, 0.45), "URUGUAI": (0.42, 0.10), "SANTA CATARINA": (0.66, 0.93),
                           "PARAGUAI": (0.10, 0.93)}.items():
        a1.text(fx, fy, nome, transform=a1.transAxes, ha="center", va="center", fontsize=E.TAM_TEXTO - 2,
                color=C["tinta2"], zorder=6)
    a1.text(0.88, 0.25, "Oceano\nAtlântico", transform=a1.transAxes, ha="center", fontsize=E.TAM_TEXTO - 2,
            color=C["hidronimo"], zorder=6)
    a1.set_title("A. Onde fica", loc="left", fontsize=E.TAM_TEXTO, fontweight="bold", color=C["tinta"])
    E.barra_escala(a1, 200, pos=(0.55, 0.04))

    # B. o município, o rio, a cidade e a régua
    E.eixo_mapa(a2)
    a2.set_facecolor(VIZINHO)
    paises.plot(ax=a2, color=VIZINHO, edgecolor="none", zorder=0)
    mus.plot(ax=a2, color=VIZINHO, edgecolor=C["contexto"], lw=0.35, zorder=1)
    mun.plot(ax=a2, color=TERRA, edgecolor="none", zorder=2)
    quadro = mun.buffer(6000)
    gpd.clip(agua, quadro).plot(ax=a2, color=AGUA, edgecolor="none", zorder=3)
    urb.plot(ax=a2, color=C["destaque"], edgecolor="none", alpha=0.85, zorder=4)
    limite(a2, mun, lw=0.6, zorder=6)
    regua.plot(ax=a2, marker="^", markersize=34, color=C["amarelo"], edgecolor=C["tinta"], linewidth=0.5, zorder=8)
    enquadrar(a2, mun, margem=0.05)
    sede = urb.explode(index_parts=False)
    sede = sede.loc[[sede.area.idxmax()]].geometry.iloc[0]
    rp = regua.geometry.iloc[0]
    a2.annotate(f"régua da ANA\n(estação {est['codigo']})", (rp.x, rp.y), xytext=(rp.x + 2e3, rp.y - 24e3),
                fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"], ha="center", zorder=9, path_effects=_halo(),
                arrowprops=dict(arrowstyle="-", color=C["tinta"], lw=0.5))
    a2.annotate("sede municipal", (sede.centroid.x, sede.centroid.y), xytext=(sede.centroid.x + 14e3, sede.centroid.y + 9e3),
                fontsize=E.TAM_TEXTO - 1, color=C["destaque"], fontweight="bold", ha="left", zorder=9, path_effects=_halo(),
                arrowprops=dict(arrowstyle="-", color=C["destaque"], lw=0.5))
    a2.text(0.15, 0.80, "ARGENTINA\n(Corrientes)", transform=a2.transAxes, ha="center", fontsize=E.TAM_TEXTO - 1.5,
            color=C["tinta2"], zorder=9)
    a2.text(0.125, 0.535, "rio Uruguai", transform=a2.transAxes, rotation=30, ha="center", va="center",
            fontsize=E.TAM_TEXTO - 1, color=C["hidronimo"], zorder=9, path_effects=_halo())
    a2.set_title("B. O município, a cidade e a régua", loc="left", fontsize=E.TAM_TEXTO, fontweight="bold", color=C["tinta"])
    leg = [Patch(facecolor=TERRA, edgecolor=C["tinta"], ls="--", lw=0.6, label="município de Uruguaiana"),
           Patch(facecolor=C["destaque"], alpha=0.85, label="área urbanizada (IBGE, 2019)"),
           Patch(facecolor=AGUA, label="rio Uruguai, lagos e açudes"),
           Line2D([], [], marker="^", ls="", color=C["amarelo"], markeredgecolor=C["tinta"], markersize=6,
                  label="régua (estação fluviométrica)")]
    a2.legend(handles=leg, loc="lower right", fontsize=E.TAM_TEXTO - 1.5, frameon=True, facecolor="white",
              edgecolor="none", framealpha=0.92).set_zorder(30)
    E.barra_escala(a2, 20, pos=(0.04, 0.05))
    E.seta_norte(a2, pos=(0.95, 0.90))
    E.nota_crs(a2, pos=(0.99, 0.985))
    a2.texts[-1].set_va("top")
    E.rodape(fig, "Fonte: IBGE, malhas e áreas urbanizadas (2019); Natural Earth; © OpenStreetMap (água, ODbL); "
                  "ANA, estação 77150000.")
    return fig, {"produto": [arq_uf, arq_mu, arq_pa, arq_ag, arq_ur, ARQ_ESTACAO],
                 "fonte": "IBGE, API de Malhas Territoriais e Áreas Urbanizadas do Brasil (2019); Natural Earth 1:10m (domínio público); © colaboradores do OpenStreetMap (ODbL); ANA, estação fluviométrica 77150000",
                 "ativos": "TB01 (livre); TB16 (livre); TB09 (livre); IN04 (livre, só as coordenadas da estação); "
                           "TB32 (livre); TB33 (livre); TB34 (livre)",
                 # rodada A49: decisão registrada no .json irmão; a imagem não muda
                 "registro": {"figura": "1.1", "rodada": "A49",
                              "itens_de_mapa": {"legenda": "painel B", "escala": "painéis A e B", "norte": "painel B",
                                                "crs": "painel B, SIRGAS 2000 / UTM 21S (EPSG:31981)", "fonte": "nota de fonte da figura"},
                              "nota": "o painel A é de localização em enquadramento regional; o norte da figura está no painel B"}}


# ---------------------------------------------------------------- 3.1 a régua, faixas e cheias
REGUA_FAIXAS = [(0, 650, "normal", "abaixo de 650 cm", "#f1f1ee"),
                (650, 750, "atenção", "650 cm", "#f6d65c"),
                (750, 850, "alerta", "750 cm", "#ee8a3c"),
                (850, 1400, "inundação", "850 cm · a água começa a entrar na cidade", "#d44a4a")]
REGUA_CHEIAS = [("1983", 1358, "a maior cheia registrada"), ("1997", 1288, ""), ("2017", 1269, ""),
                ("2024", 1219, ""), ("outubro de 2026", 1004, "ano em curso")]


def fig_3_1(saida):
    import logging
    import matplotlib.patches as mpatches
    # valores da encomenda conferidos com a série anual (diferença de 1 cm em 2024: pico da telemetria × série diária)
    anual = pd.read_csv(P / "rio_regua_1940-2026_anual.csv").set_index("ano")["maxima_cm"]
    for ano, cm, _ in REGUA_CHEIAS:
        a = int(ano[-4:])
        if abs(anual.get(a, np.nan) - cm) > 1:
            raise ValueError(f"máxima de {a} na série anual ({anual.get(a)}) difere de {cm} cm")
        if anual.get(a) != cm:
            logging.getLogger("figuras_livro").info("3.1: %s usa %d cm; série anual tem %.0f cm", ano, cm, anual.get(a))
    fig, ax = E.nova_figura(10, rodape_cm=0.95)
    ax.grid(False)
    for lado in ("left", "bottom"):
        ax.spines[lado].set_visible(False)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_xlim(0, 10)
    ax.set_ylim(-60, 1480)
    xr, lr = 4.2, 0.75  # régua: x da borda esquerda e largura
    for lo, hi, nome, txt, cor in REGUA_FAIXAS:
        ax.add_patch(mpatches.Rectangle((xr, lo), lr, hi - lo, facecolor=cor, edgecolor="none", zorder=1))
        # Faixas largas: título em cima, subtítulo embaixo. Nas de 100 cm (atenção, alerta) os dois
        # empilhados não cabem sem encostar na faixa vizinha (rodada A23: "750 cm" tocava "Atenção"),
        # então vão na mesma linha: o subtítulo junto da régua e o título à esquerda dele.
        if hi - lo > 100:
            ax.text(xr - 0.25, (lo + hi) / 2 + 22, nome.capitalize(), ha="right", va="center",
                    fontsize=E.TAM_TEXTO + 0.5, fontweight="bold", color=C["tinta"])
            ax.text(xr - 0.25, (lo + hi) / 2 - 30, txt, ha="right", va="center", fontsize=E.TAM_TEXTO - 1.5,
                    color=C["tinta2"])
        else:
            sub = ax.text(xr - 0.25, (lo + hi) / 2, txt, ha="right", va="baseline", fontsize=E.TAM_TEXTO - 1.5,
                          color=C["tinta2"])
            ax.annotate(nome.capitalize(), xy=(0, 0), xycoords=sub, xytext=(-4, 0), textcoords="offset points",
                        ha="right", va="baseline", fontsize=E.TAM_TEXTO + 0.5, fontweight="bold", color=C["tinta"])
        if lo:
            ax.plot([xr - 0.12, xr + lr], [lo, lo], color=C["tinta"], lw=0.8, zorder=3)
    ax.add_patch(mpatches.Rectangle((xr, 0), lr, 1400, facecolor="none", edgecolor=C["tinta"], lw=0.9, zorder=4))
    for cm in range(0, 1401, 10):  # graduação: 10 cm, 50 cm e metro
        comp = 0.32 if cm % 100 == 0 else (0.18 if cm % 50 == 0 else 0.09)
        ax.plot([xr, xr + comp], [cm, cm], color=C["tinta"], lw=0.7 if cm % 100 == 0 else 0.35, zorder=5)
        if cm % 100 == 0:
            ax.text(xr + 0.38, cm, str(cm // 100), va="center", ha="left", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"], zorder=5)
    ax.text(xr + lr / 2, 1430, "metros na régua", ha="center", va="bottom", fontsize=E.TAM_TEXTO - 1, color=C["tinta2"])
    # cheias: marca na régua e rótulo à direita, afastados para não colar
    xs = xr + lr
    ys_rot = np.linspace(1360, 1000, len(REGUA_CHEIAS))
    ax.text(xs + 0.95, 1435, "Cheias marcadas (máxima na régua)", ha="left", va="bottom", fontsize=E.TAM_TEXTO - 0.5,
            fontweight="bold", color=C["tinta"])
    for (ano, cm, obs), yr in zip(REGUA_CHEIAS, ys_rot):
        recente = ano.startswith("outubro")
        cor = C["primaria"] if not recente else C["destaque"]
        ax.plot([xs, xs + 0.3], [cm, cm], color=cor, lw=1.6, zorder=6, solid_capstyle="butt",
                ls="-" if not recente else (0, (2, 1)))  # marca fora da régua, para não cobrir a numeração
        ax.plot([xs + 0.3, xs + 0.85], [cm, yr], color=cor, lw=0.6, zorder=6)
        ax.text(xs + 0.95, yr, ano, ha="left", va="center", fontsize=E.TAM_TEXTO, fontweight="bold", color=cor)
        ax.text(xs + 3.05, yr, f"{E.milhar(cm)} cm" + (f" · {obs}" if obs else ""), ha="left", va="center",
                fontsize=E.TAM_TEXTO - 0.5, color=C["tinta2"])
    ax.text(xs + 0.95, 560, "As faixas são as cotas de referência do SGB para a\nestação 77150000. A régua mede a "
                            "altura do rio\na partir de um zero fixo (38,627 m de altitude,\nmedição do SGB).",
            ha="left", va="center", fontsize=E.TAM_TEXTO - 1, color=C["tinta2"], linespacing=1.35,
            bbox=dict(boxstyle="round,pad=0.5", facecolor="#f4f5f2", edgecolor=C["base"], lw=0.5))
    sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
    from periodo_livro import regua_corte
    corte = regua_corte(P)  # lote 93: último dia da série, não data fixa
    E.rodape(fig, "Fonte: ANA, estação fluviométrica 77150000 (máximas: série diária; 2024 e 2026, pico da telemetria de 15 min); "
                  f"SGB, cotas de referência.\n2026: ano em curso (dados até {corte['rotulo']}), marcado em tracejado; fica fora dos testes "
                  "de tendência do capítulo.")
    return fig, {"produto": [P / "rio_regua_1940-2026_anual.csv"],
                 "fonte": "ANA, HidroWeb e telemetria, estação fluviométrica 77150000; SGB (cotas de atenção, alerta e inundação e zero da régua)",
                 "ativos": "IN04 (livre); IN05 (livre); cotas de referência citadas como texto, sem camada; "
                           "máximas conferidas com a série anual (2024: 1.219 cm no pico de 15 min, 1.218 cm na série diária)"}


# ---------------------------------------------------------------- 4.1 uso do solo, ano mais recente
def fig_4_1(saida):
    import json
    import re
    sys.path.insert(0, str(RAIZ / "scripts" / "geoportal"))
    from paleta_mapbiomas import PALETA_HEX
    tifs = sorted(R.glob("raster/uso-solo_mapbiomas_*_30m.tif"), key=lambda p: int(re.search(r"_(\d{4})_", p.name)[1]))
    arq = tifs[-1]  # ano mais recente disponível
    ano = int(re.search(r"_(\d{4})_", arq.name)[1])
    meta = json.loads(arq.with_suffix(".json").read_text(encoding="utf-8"))
    nomes = {c["class_id"]: c["nome_pt"] for c in meta["classes_presentes_area_estudo"]}
    mun = municipio()
    with rasterio.open(arq) as src:
        if str(src.crs) != CRS:
            raise ValueError(f"raster fora do CRS de trabalho: {src.crs}")
        a = src.read(1)
        tr = src.transform
    fora = geometry_mask(mun.geometry, out_shape=a.shape, transform=tr)
    a = np.where(fora, 0, a).astype("uint8")
    px_km2 = abs(tr.a * tr.e) / 1e6
    classes, cont = np.unique(a[a > 0], return_counts=True)
    area = pd.Series(cont * px_km2, index=classes).sort_values(ascending=False)
    # Camada como imagem (rodada A22): os ~2 milhões de pixels vetorizados davam um PDF de 6 MB.
    # A imagem vai na grade nativa de 30 m, sem reamostragem nem generalização (interpolation="none"
    # embute a matriz inteira no PDF); no tamanho impresso isso passa de 300 dpi (ver log).
    # Fora do município fica transparente. Texto, legenda, escala e moldura continuam em vetor.
    rgba = np.zeros(a.shape + (4,), dtype="uint8")
    for cl in classes:
        rgba[a == cl] = np.round(np.array(mcolors.to_rgba(PALETA_HEX[cl])) * 255).astype("uint8")
    ext = (tr.c, tr.c + tr.a * a.shape[1], tr.f + tr.e * a.shape[0], tr.f)
    fig, ax = E.nova_figura(10)
    E.eixo_mapa(ax)
    ax.imshow(rgba, extent=ext, interpolation="none", zorder=2)
    limite(ax, mun)
    enquadrar(ax, mun)
    total = area.sum()
    leg = [Patch(facecolor=PALETA_HEX[cl], edgecolor=C["base"], lw=0.3,
                 label=f"{nomes.get(cl, cl)} — {E.milhar(round(km2)) if km2 >= 10 else E.num(km2, 1)} km² "
                       f"({E.num(100 * km2 / total, 1) if 100 * km2 / total >= 0.05 else '< 0,1'} %)")
           for cl, km2 in area.items()]
    fig.legend(handles=leg, loc="outside right center", fontsize=E.TAM_TEXTO - 2, handlelength=1.2,
               title=f"Classe MapBiomas, {ano}", title_fontsize=E.TAM_TEXTO - 1.5, alignment="left")
    E.barra_escala(ax, 20)
    E.seta_norte(ax, pos=(0.06, 0.90))
    E.nota_crs(ax)
    fig.canvas.draw()  # resolve o layout para medir o tamanho impresso do mapa
    x0, x1 = ax.get_xlim()
    larg_img_pol = ax.get_window_extent().width / fig.dpi * (ext[1] - ext[0]) / (x1 - x0)  # largura impressa do raster
    dpi_efetivo = a.shape[1] / larg_img_pol
    logging.getLogger("figuras_livro").info("4.1: imagem %d x %d px (30 m) em %.1f cm impressos = %.0f px por polegada",
                                            a.shape[1], a.shape[0], larg_img_pol * 2.54, dpi_efetivo)
    if dpi_efetivo < E.DPI:
        raise ValueError(f"4.1: imagem com {dpi_efetivo:.0f} px por polegada, abaixo de {E.DPI} dpi")
    E.rodape(fig, f"Fonte: Projeto MapBiomas, Coleção 10, {ano} (30 m), pixels na grade nativa, sem generalização; "
                  f"área dentro do limite municipal (IBGE), total {E.milhar(round(total))} km².")
    return fig, {"produto": [arq], "fonte": f"Projeto MapBiomas, Coleção 10 ({ano}) da série anual de mapas de cobertura e uso da terra do Brasil; IBGE, malha municipal",
                 "ativos": "CA07 (livre; raster bruto do qual deriva o PNG registrado); TB01 (livre)",
                 "nota": "; ".join(f"{nomes.get(c, c)} {km2:.1f} km²" for c, km2 in area.items())}


# ---------------------------------------------------------------- 9.1 manchas do SGB nas quatro cotas
AZUIS_COTA = ["#d4e6f4", "#8dbde0", "#3f8cc6", "#17457a"]  # claro → escuro, da cota menor para a maior


def fig_9_1(saida):
    arq_c = G / "cotas-inundacao.geojson"
    arq_b = G / "bairros.geojson"
    arq_ag = R / "vetor" / "hidrografia-area-agua_osm_atual_vetorial.gpkg"
    mun = municipio()
    cotas = ler(arq_c).dissolve("cota_cm", aggfunc={"tr_anos": "first"}).reset_index().sort_values("cota_cm")
    bairros = ler(arq_b)
    agua = gpd.clip(ler(arq_ag), cotas.envelope.union_all().buffer(3000))
    x0, y0, x1, y1 = cotas.total_bounds
    fig, ax = E.nova_figura(10)
    E.eixo_mapa(ax)
    ax.set_facecolor(VIZINHO)  # fora do município (Argentina e vizinhos) em cinza claro
    mun.plot(ax=ax, color=TERRA, edgecolor="none", zorder=0)
    agua.plot(ax=ax, color="#b9c3cc", edgecolor="none", zorder=1)
    # da maior para a menor cota: a mancha menor fica por cima
    for (_, c), cor in zip(cotas.iloc[::-1].iterrows(), AZUIS_COTA[::-1]):
        gpd.GeoSeries([c.geometry], crs=CRS).plot(ax=ax, color=cor, edgecolor="white", lw=0.3, zorder=2)
    agua.plot(ax=ax, color="#b9c3cc", alpha=0.55, edgecolor="none", zorder=3)  # leito permanente por cima, translúcido
    bairros.plot(ax=ax, facecolor="none", edgecolor=C["tinta2"], lw=0.45, zorder=4)
    # posição de rótulo definida na camada (rotulo_lon/rotulo_lat), já afastada dos vizinhos
    rot = gpd.GeoSeries(gpd.points_from_xy(bairros["rotulo_lon"], bairros["rotulo_lat"]), crs="EPSG:4326").to_crs(CRS) \
        if {"rotulo_lon", "rotulo_lat"} <= set(bairros.columns) else bairros.geometry.representative_point()
    dx, dy = (x1 - x0) * 0.02, (y1 - y0) * 0.02
    m_por_pt = (x1 - x0 + 2 * dx) / (10.0 / 2.54 * 72)  # o mapa ocupa ~10 cm de largura no layout com legenda à direita
    nomes = [str(n) for n in bairros["NM_BAIRRO"]]
    for nome, (x, y) in zip(nomes, posicoes_sem_colisao(nomes, [(p.x, p.y) for p in rot], m_por_pt, 3.8)):
        ax.text(x, y, nome, ha="center", va="center", fontsize=3.8, color=C["tinta"], zorder=6, path_effects=_halo(1.3))
    limite(ax, mun, lw=0.6)
    ax.set_xlim(x0 - dx, x1 + dx)
    ax.set_ylim(y0 - dy, y1 + dy)
    ax.text(0.12, 0.88, "ARGENTINA", transform=ax.transAxes, ha="center", fontsize=E.TAM_TEXTO - 1, color=C["tinta2"],
            fontweight="bold", zorder=7, path_effects=_halo())
    ax.text(0.30, 0.47, "rio Uruguai", transform=ax.transAxes, rotation=38, ha="center", fontsize=E.TAM_TEXTO - 0.5,
            color=C["hidronimo"], zorder=7, path_effects=_halo())
    leg = [Patch(facecolor=cor, edgecolor=C["base"], lw=0.3,
                 label=f"{E.milhar(int(c.cota_cm))} cm na régua · tempo de retorno de {E.num(c.tr_anos, 1).replace(',0', '')} anos")
           for (_, c), cor in zip(cotas.iterrows(), AZUIS_COTA)]  # legenda ascendente (lote 87): acompanha a subida da água
    leg += [Patch(facecolor="#b9c3cc", label="leito do rio e áreas de água (OSM)"),
            Patch(facecolor="none", edgecolor=C["tinta2"], lw=0.45, label="bairros (IBGE, Censo 2022)")]
    fig.legend(handles=leg, loc="outside right center", fontsize=E.TAM_TEXTO - 1.5,
               title="Mancha do SGB\n(até onde a água chega)", title_fontsize=E.TAM_TEXTO - 1.5, alignment="left")
    E.barra_escala(ax, 2, pos=(0.04, 0.05))
    E.seta_norte(ax, pos=(0.95, 0.90))
    E.nota_crs(ax, pos=(0.99, 0.985))
    ax.texts[-1].set_va("top")
    E.rodape(fig, "Fonte: SGB (2023), manchas de inundação de Uruguaiana por cota da régua da estação 77150000; "
                  "IBGE, bairros 2022; © OpenStreetMap (ODbL).")
    return fig, {"produto": [arq_c, arq_b, arq_ag],
                 "fonte": "SGB (2023), manchas de inundação de Uruguaiana por cota (camada vetorial oficial); IBGE, Censo 2022, bairros; © colaboradores do OpenStreetMap (ODbL)",
                 "ativos": "IN01 (livre); TB02 (livre); TB09 (livre)"}


# ---------------------------------------------------------------- 9.2 comparação das delimitações (rodada A32; item renumerado em 2026-11-28, era 9.3)
# Pequenos mapas lado a lado, um por fonte, na mesma extensão, na mesma escala e com a mesma base (bairros e água), mais
# um quadro-síntese com os quatro contornos. Substitui a figura candidata F3167 (todos os contornos num mapa só, quadro
# largo demais). Lê os arquivos brutos registrados como livres (RD03, RD04, IN17, IN01); o PNG do IN16 não é usado.
# Extensão: envoltória das quatro delimitações (lado brasileiro) dentro da janela da área urbana do SGB (TB36), com
# folga de DELIM_FOLGA. A FEPAM e a mancha seguem os arroios até as bordas da janela, então a envoltória coincide com a
# janela: o quadro é a janela mais a folga, e a janela é desenhada.
DELIM_FOLGA = 0.015  # fração da largura/altura da envoltória
DELIM_COTA_CM = 1252
# cor, tracejado e espessura de cada fonte: as mesmas do projeto de conferência do QGIS (rodada A24). Na síntese, o
# tracejado separa as fontes também para quem não distingue as cores.
DELIM_ESTILO = {
    "sgb_setorizacao": ("#d95f02", "-", 1.0),
    "ibge_risco": ("#1b7837", (0, (4, 1.6)), 0.9),
    "fepam": ("#c51b7d", (0, (5, 1.4, 1, 1.4)), 0.8),
    "mancha": ("#54278f", (0, (1, 0.9)), 0.9),
}


def _delimitacoes(mun) -> tuple[dict, list[Path]]:
    """As quatro delimitações no CRS de trabalho, sem recorte (o recorte é feito no desenho); rótulos S1–S4 e A1–A3."""
    import re
    cod = str(mun["codarea"].iloc[0])[:7]
    arq_s = R / "vetor" / "relatorio-setorizacao-risco_sgb_2014_02-sig-uruguaiana-rs-risco.zip"
    arq_a = R / "vetor" / "populacao-areas-de-risco_ibge_2018_bater.zip"
    arq_f = R / "vetor" / "area-diretamente-atingida_fepam_2024-05_vetorial.zip"
    arq_c = G / "cotas-inundacao.geojson"
    for a_ in (arq_s, arq_a, arq_f, arq_c):
        if not a_.exists():
            raise FileNotFoundError(a_)
    lim = mun.union_all()
    caixa = tuple(mun.to_crs("EPSG:4326").total_bounds)  # leitura só em torno do município (o arquivo da FEPAM é estadual)

    def preparar(g, prefixo=None, campo=None):
        g = g.to_crs(CRS).copy()  # fontes em graus: reprojetar antes de recortar e medir
        g["geometry"] = g.geometry.buffer(0)
        if not g.intersects(lim).any():
            raise ValueError("delimitação sem feição dentro do município")
        if prefixo:  # rótulo curto pelo número da própria fonte (últimos dígitos), como no estudo: S1–S4, A1–A3
            g = g.sort_values(campo)
            g["rotulo"] = [prefixo + str(int(re.findall(r"\d+", str(v))[-1][-4:])) for v in g[campo]]
        return g

    seto = preparar(gpd.read_file(f"zip://{arq_s}!Shape/RS_UR_SR_CPRM.shp"), "S", "NUM_SETOR")
    bater = gpd.read_file(f"zip://{arq_a}")
    aris = preparar(bater[bater["GEO_MUN"].astype(str).str.startswith(cod)], "A", "GEO_BATER")
    fep = gpd.read_file(f"zip://{arq_f}", bbox=caixa)
    fep = preparar(fep[fep["cd_mun"].astype(str).str.startswith(cod)])
    cotas = gpd.read_file(arq_c).to_crs(CRS)
    mancha = gpd.GeoDataFrame(geometry=[cotas[cotas.cota_cm <= DELIM_COTA_CM].geometry.buffer(0).union_all()], crs=CRS)  # cumulativa
    mancha = preparar(mancha)
    d = {"sgb_setorizacao": seto, "ibge_risco": aris, "fepam": fep, "mancha": mancha}
    return d, [arq_s, arq_a, arq_f, arq_c]


def _linhas(ax, geoms, **kw):
    """Linhas com ax.plot: o GeoPandas não aceita tracejado em tupla (offset, padrão)."""
    pilha = list(geoms)
    while pilha:
        g = pilha.pop()
        if g.is_empty:
            continue
        if hasattr(g, "geoms"):
            pilha.extend(g.geoms)
        elif g.geom_type in ("LineString", "LinearRing"):
            x, y = g.xy
            ax.plot(x, y, solid_capstyle="butt", dash_capstyle="butt", **kw)


def fig_9_2(saida):
    arq_b, arq_ag = G / "bairros.geojson", R / "vetor" / "hidrografia-area-agua_osm_atual_vetorial.gpkg"
    for a_ in (ARQ_JANELA_SGB, arq_b, arq_ag):
        if not a_.exists():
            raise FileNotFoundError(a_)
    mun, jan = municipio(), ler(ARQ_JANELA_SGB)
    delim, arqs = _delimitacoes(mun)
    # preenchimento = parte dentro do município e da janela; contorno = só a borda verdadeira da delimitação, sem as linhas
    # de corte (o limite municipal no meio do rio e a borda da janela não são contorno de nenhuma fonte)
    area_util = jan.union_all().intersection(mun.union_all())
    na_jan, borda = {}, {}
    for k, g in delim.items():
        f = gpd.GeoDataFrame(g.drop(columns="geometry"), geometry=g.geometry.intersection(area_util), crs=CRS)
        na_jan[k] = f[~f.is_empty]
        borda[k] = [b.intersection(area_util) for b in g.geometry.boundary]
    # extensão: envoltória das quatro delimitações dentro da janela, com folga pequena
    x0, y0, x1, y1 = pd.concat([g.geometry for g in na_jan.values()]).total_bounds
    fx, fy = (x1 - x0) * DELIM_FOLGA, (y1 - y0) * DELIM_FOLGA
    x0, y0, x1, y1 = x0 - fx, y0 - fy, x1 + fx, y1 + fy
    quadro = gpd.GeoSeries.from_xy([x0, x1], [y0, y1], crs=CRS).envelope.union_all().envelope
    agua = gpd.clip(ler(arq_ag), quadro.buffer(500))
    bairros = gpd.clip(ler(arq_b), quadro.buffer(500))
    areas = {k: g.area.sum() / 1e6 for k, g in na_jan.items()}
    n = {k: len(g) for k, g in na_jan.items()}

    titulos = {
        "sgb_setorizacao": f"(a) SGB — setorização de risco, 2014 · {n['sgb_setorizacao']} setores, {E.num(areas['sgb_setorizacao'], 1)} km²",
        "ibge_risco": f"(b) IBGE — áreas de risco, 2018 · {n['ibge_risco']} áreas, {E.num(areas['ibge_risco'], 1)} km²",
        "fepam": f"(c) FEPAM — área atingida, maio de 2024 · {E.num(areas['fepam'], 1)} km²",
        "mancha": f"(d) SGB — mancha da cota de {E.milhar(DELIM_COTA_CM)} cm · {E.num(areas['mancha'], 1)} km²",
    }
    fig, axd = E.nova_figura(10, mosaico=[["sgb_setorizacao", "ibge_risco", "fepam"], ["mancha", "sintese", "leg"]])

    def base(ax):
        E.eixo_mapa(ax)
        ax.set_facecolor(VIZINHO)  # fora do município (margem argentina)
        gpd.clip(mun, quadro).plot(ax=ax, color=TERRA, edgecolor="none", zorder=0)
        agua.plot(ax=ax, color="#b9c3cc", edgecolor="none", zorder=1)
        bairros.boundary.plot(ax=ax, color=C["contexto"], lw=0.3, zorder=2)
        limite(ax, mun, lw=0.45)
        _linhas(ax, jan.boundary, color=C["tinta2"], lw=0.4, ls=(0, (1, 1)), zorder=9)
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        ax.text(0.20, 0.76, "rio Uruguai", transform=ax.transAxes, rotation=37, ha="center", va="center",
                fontsize=E.TAM_TEXTO - 3, color=C["hidronimo"], zorder=8, path_effects=_halo(1.0))

    for k, g in na_jan.items():
        ax = axd[k]
        base(ax)
        cor, ls, lw = DELIM_ESTILO[k]
        g.plot(ax=ax, facecolor=mcolors.to_rgba(cor, 0.30), edgecolor="none", zorder=4)
        agua.plot(ax=ax, color="#b9c3cc", alpha=0.6, edgecolor="none", zorder=4.5)  # leito do rio por cima, translúcido
        _linhas(ax, borda[k], color=cor, lw=lw, zorder=5)
        if "rotulo" in g:
            for _, r in g.iterrows():
                pt = r.geometry.representative_point()
                ax.text(pt.x, pt.y, r.rotulo, ha="center", va="center", fontsize=E.TAM_TEXTO - 2, fontweight="bold",
                        color=cor, zorder=7, path_effects=_halo(1.4))
        ax.set_title(titulos[k], loc="left", fontsize=E.TAM_TEXTO - 2.5, color=C["tinta"], pad=2)
    ax = axd["sintese"]
    base(ax)
    for k in ("mancha", "fepam", "ibge_risco", "sgb_setorizacao"):  # a menor por cima
        cor, ls, lw = DELIM_ESTILO[k]
        _linhas(ax, borda[k], color=cor, lw=lw, ls=ls, zorder=5)
    ax.set_title("(e) Síntese: os quatro contornos sobrepostos", loc="left", fontsize=E.TAM_TEXTO - 2.5, color=C["tinta"], pad=2)
    for k in ("sgb_setorizacao", "ibge_risco", "fepam", "mancha", "sintese"):
        a = axd[k]
        n_txt = len(a.texts)
        E.barra_escala(a, 2, pos=(0.66, 0.06))  # canto sudeste: fora dos contornos em todos os mapas
        E.seta_norte(a, pos=(0.05, 0.93))  # sobre a margem argentina, sem contorno
        for t in a.texts[n_txt:]:
            t.set_path_effects(_halo(1.2))
            t.set_fontsize(min(t.get_fontsize(), E.TAM_TEXTO - 2.5))

    rot = {"sgb_setorizacao": "SGB — setorização de risco (2014),\nsetores S1–S4",
           "ibge_risco": "IBGE — áreas de risco (BATER, 2018),\náreas A1–A3",
           "fepam": "FEPAM — área diretamente atingida\n(maio de 2024)",
           "mancha": f"SGB (2023) — mancha da cota de\n{E.milhar(DELIM_COTA_CM)} cm (cumulativa)"}
    leg = [Line2D([], [], color=DELIM_ESTILO[k][0], ls=DELIM_ESTILO[k][1], lw=DELIM_ESTILO[k][2] + 0.2, label=rot[k]) for k in rot]
    leg += [Line2D([], [], color=C["contexto"], lw=0.5, label="bairros (IBGE, 2022)"),
            Patch(facecolor="#b9c3cc", label="água (OpenStreetMap)"),
            Patch(facecolor=VIZINHO, edgecolor=C["base"], lw=0.3, label="fora do município"),
            Line2D([], [], color=C["tinta"], lw=0.5, ls="--", label="limite municipal"),
            Line2D([], [], color=C["tinta2"], lw=0.5, ls=(0, (1, 1)), label="janela da área urbana (SGB)")]
    al = axd["leg"]
    al.axis("off")
    al.legend(handles=leg, loc="upper left", fontsize=E.TAM_TEXTO - 2.5, handlelength=2.2, frameon=False, borderaxespad=0,
              labelspacing=0.45)
    al.text(0.0, 0.0, "Mesma extensão e escala nos cinco mapas.\nÁreas: parte de cada delimitação dentro\n"
                      "do município e da janela.\nSIRGAS 2000 / UTM 21S (EPSG:31981)",
            transform=al.transAxes, ha="left", va="bottom", fontsize=E.TAM_TEXTO - 2.5, color=C["tinta2"])
    E.rodape(fig, "Fonte: SGB (2014, setorização; 2023, manchas por cota); IBGE (2018, áreas de risco; 2022, bairros); "
                  "FEPAM (2024); © OpenStreetMap (ODbL).")
    return fig, {"produto": arqs + [ARQ_JANELA_SGB, arq_b, arq_ag],
                 "fonte": ("Serviço Geológico do Brasil, Setorização de áreas de risco geológico — Uruguaiana (2014); IBGE, População em "
                           "áreas de risco no Brasil (BATER, 2018); FEPAM-RS, área diretamente atingida nos eventos de maio de 2024; SGB (2023), "
                           f"manchas de inundação por cota (cumulativa até {E.milhar(DELIM_COTA_CM)} cm) e janela da área urbana; IBGE, Censo 2022, "
                           "bairros; © colaboradores do OpenStreetMap (ODbL)"),
                 "ativos": "RD03 (livre); RD04 (livre); IN17 (livre); IN01 (livre); TB36 (livre); TB02 (livre); TB09 (livre); TB01 (livre)",
                 "nota": "; ".join(f"{k} {areas[k]:.2f} km² ({n[k]} feições)" for k in areas)
                         + f"; quadro {(x1 - x0) / 1000:.2f} × {(y1 - y0) / 1000:.2f} km"}


# ---------------------------------------------------------------- 11.2 temperatura da superfície (rodada A29)
# Recorte: a janela retangular da área urbana que o SGB declara mapear (relatório de manchas de 2023, seção 2.3,
# 71,4 km²), a mesma do estudo da água por satélite. Nada de buffer: o limite tem sentido declarado na legenda.
# Máscara: a água do OpenStreetMap (TB09) sai do mapa e não entra na escala. Fora do município (margem argentina)
# a LST não foi calculada e fica em cinza claro.
# Escala: fixa, em °C, igual em todas as cenas e na composição. 25–60 °C cobre 100 % dos pixels de terra das quatro
# imagens na janela (conferido na A29; a função avisa se algum pixel cair fora).
ARQ_JANELA_SGB = P / "agua_observada_sentinel_area_urbana" / "area-urbana_sgb_2023_retangulo.gpkg"
LST_ESCALA_C = (25, 60)
LST_PASSO_C = 5
# cenas do capítulo 11: uma por janela do estudo da LST (2014–2018, 2019–2023, 2024–2026), todas do conjunto principal
# (≥ 95 % limpas, T1, órbita 225/081, rio abaixo do alerta), Landsat 8, início do verão, 13h43 UTC
LST_CENAS = {"2016-01-23": "2014–2018", "2022-01-07": "2019–2023", "2026-01-02": "2024–2026"}
ARQ_LST_MEDIANA = P / "lst" / "lst-mediana_landsat-c2l2-principal_verao-2013-2026_30m.tif"


def _arq_lst(alvo: str) -> Path:
    return ARQ_LST_MEDIANA if alvo == "mediana" else P / "lst" / f"lst_landsat-landsat8-c2l2_{alvo}_30m.tif"


def fig_11_2(saida, alvo: str):
    import json
    from matplotlib.colors import BoundaryNorm, ListedColormap
    import matplotlib.pyplot as plt
    arq = _arq_lst(alvo)
    arq_b, arq_ag = G / "bairros.geojson", R / "vetor" / "hidrografia-area-agua_osm_atual_vetorial.gpkg"
    for a_ in (arq, ARQ_JANELA_SGB, arq_b, arq_ag):
        if not a_.exists():
            raise FileNotFoundError(a_)
    mun = municipio()
    jan = ler(ARQ_JANELA_SGB)
    jx0, jy0, jx1, jy1 = jan.total_bounds
    agua = gpd.clip(ler(arq_ag), jan)  # só dentro do recorte
    bairros = gpd.clip(ler(arq_b), jan)
    with rasterio.open(arq) as src:
        if str(src.crs) != CRS:
            raise ValueError(f"raster fora do CRS de trabalho: {src.crs}")
        a = src.read(1).astype("float64")
        tr = src.transform
    fora_jan = geometry_mask(jan.geometry, out_shape=a.shape, transform=tr)
    na_agua = ~geometry_mask(agua.geometry, out_shape=a.shape, transform=tr)
    terra = ~fora_jan & ~na_agua & np.isfinite(a)
    v = a[terra]
    lo, hi = LST_ESCALA_C
    abaixo, acima = int((v < lo).sum()), int((v > hi).sum())
    if abaixo or acima:
        logging.getLogger("figuras_livro").warning("11.2 %s: %d px abaixo de %d °C e %d acima de %d °C (escala fixa)", alvo, abaixo, lo, acima, hi)
    exib = np.where(terra, a, np.nan)
    limites = list(range(lo, hi + 1, LST_PASSO_C))
    cores = plt.get_cmap("inferno")(np.linspace(0.12, 0.92, len(limites) - 1))  # sequencial, perceptualmente uniforme
    cmap, norm = ListedColormap(cores), BoundaryNorm(limites, len(limites) - 1)
    ext = (tr.c, tr.c + tr.a * a.shape[1], tr.f + tr.e * a.shape[0], tr.f)

    fig, axd = E.nova_figura(10, mosaico=[["m", "c"], ["m", "l"]], width_ratios=[4.4, 1.6], height_ratios=[1.15, 1])
    ax = axd["m"]
    E.eixo_mapa(ax)
    ax.set_facecolor(VIZINHO)  # fora do município (margem argentina): sem LST
    gpd.clip(mun, jan).plot(ax=ax, color=TERRA, edgecolor="none", zorder=0)
    im = ax.imshow(exib, extent=ext, cmap=cmap, norm=norm, interpolation="none", zorder=2)
    agua.plot(ax=ax, color="#b9c3cc", edgecolor="none", zorder=3)
    bairros.boundary.plot(ax=ax, color="white", lw=0.45, alpha=0.85, zorder=4)
    rot = gpd.GeoSeries(gpd.points_from_xy(bairros["rotulo_lon"], bairros["rotulo_lat"]), crs="EPSG:4326").to_crs(CRS) \
        if {"rotulo_lon", "rotulo_lat"} <= set(bairros.columns) else bairros.geometry.representative_point()
    dentro = rot.within(jan.union_all().buffer(-150))
    nomes = [str(n) for n, d in zip(bairros["NM_BAIRRO"], dentro) if d]
    pts = [(p.x, p.y) for p, d in zip(rot, dentro) if d]
    m_por_pt = (jx1 - jx0) / (11.0 / 2.54 * 72)  # o mapa ocupa ~11 cm de largura
    for nome, (x, y) in zip(nomes, posicoes_sem_colisao(nomes, pts, m_por_pt, 4.2)):
        meia = len(nome) * 0.55 * 4.2 * m_por_pt / 2 + 60  # meia largura estimada do rótulo + folga (m)
        x = min(max(x, jx0 + meia), jx1 - meia)  # o rótulo não passa da moldura
        ax.text(x, y, nome, ha="center", va="center", fontsize=4.2, color=C["tinta"], zorder=6, path_effects=_halo(1.2))
    limite(ax, mun, lw=0.6)
    jan.boundary.plot(ax=ax, color=C["tinta"], lw=0.8, zorder=7)
    ax.set_xlim(jx0, jx1)  # o quadro do mapa é o próprio recorte
    ax.set_ylim(jy0, jy1)

    axd["c"].axis("off")
    cax = axd["c"].inset_axes([0.0, 0.04, 0.16, 0.92])
    cb = fig.colorbar(im, cax=cax, ticks=limites, spacing="uniform")
    cb.ax.tick_params(labelsize=E.TAM_TEXTO - 1.5, length=2, width=0.4, colors=C["tinta"])
    cb.outline.set_linewidth(0.4)
    cb.outline.set_edgecolor(C["base"])
    cax.set_title(f"Temperatura da\nsuperfície (°C)", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"], loc="left", pad=4)
    cax.text(2.4, 0.5, f"escala fixa\n{lo}–{hi} °C,\nigual em\ntodas as\ncenas", transform=cax.transAxes, ha="left", va="center",
             fontsize=E.TAM_TEXTO - 2.5, color=C["tinta2"])
    leg = [Patch(facecolor="#b9c3cc", label="água (OpenStreetMap):\nexcluída do mapa e da escala"),
           Patch(facecolor=VIZINHO, edgecolor=C["base"], lw=0.3, label="fora do município (sem LST)"),
           Line2D([], [], color=C["tinta"], lw=0.8, label="recorte: área urbana\nmapeada pelo SGB (71,4 km²)"),
           Line2D([], [], color=C["tinta"], lw=0.6, ls="--", label="limite municipal"),
           Line2D([], [], color=C["tinta2"], lw=0.45, label="bairros (IBGE, 2022)")]
    axd["l"].axis("off")
    axd["l"].legend(handles=leg, loc="upper left", fontsize=E.TAM_TEXTO - 2.5, handlelength=1.4, frameon=False, borderaxespad=0)
    n_txt = len(ax.texts)
    E.barra_escala(ax, 2, pos=(0.04, 0.05))
    E.seta_norte(ax, pos=(0.95, 0.88))
    E.nota_crs(ax)
    for t in ax.texts[n_txt:]:  # números da escala e CRS legíveis sobre o raster
        t.set_path_effects(_halo(1.6))

    if alvo == "mediana":
        titulo = "mediana de verão 2013–2026 (62 cenas do conjunto principal)"
        fonte = ("USGS, Landsat 8 e 9 Collection 2 Level-2 (banda térmica, 30 m), mediana por pixel de 62 cenas de verão de dez./2013 a "
                 "mar./2026, via Microsoft Planetary Computer; SGB (2023), janela da área urbana; © OpenStreetMap (ODbL); IBGE, bairros 2022")
        curta = "Fonte: USGS, Landsat 8/9 C2 L2, mediana de 62 cenas de verão 2013–2026 (30 m); SGB (2023); © OpenStreetMap; IBGE."
        ativos = "CA09 (livre); TB36 (livre); TB09 (livre); TB02 (livre); TB01 (livre)"
    else:
        meta = json.loads(arq.with_suffix(".json").read_text(encoding="utf-8"))
        hora = str(meta.get("data", ""))[11:16]
        titulo = f"cena de {alvo[8:10]}/{alvo[5:7]}/{alvo[:4]}, {hora.replace(':', 'h')} UTC (janela {LST_CENAS[alvo]})"
        fonte = (f"USGS, Landsat 8 Collection 2 Level-2, cena {meta.get('cena', '')} (banda térmica ST_B10, 30 m), via Microsoft "
                 "Planetary Computer; SGB (2023), janela da área urbana; © OpenStreetMap (ODbL); IBGE, bairros 2022")
        curta = f"Fonte: USGS, Landsat 8 C2 L2, cena de {alvo[8:10]}/{alvo[5:7]}/{alvo[:4]} (30 m); SGB (2023); © OpenStreetMap; IBGE."
        ativos = "CA22 (livre); TB36 (livre); TB09 (livre); TB02 (livre); TB01 (livre)"
    ax.text(0.015, 0.985, titulo, transform=ax.transAxes, ha="left", va="top", fontsize=E.TAM_TEXTO - 1, color=C["tinta"],
            zorder=21, path_effects=_halo(1.6))
    E.rodape(fig, curta + " Temperatura da superfície, não do ar.")
    dist = {"p5": float(np.percentile(v, 5)), "mediana": float(np.median(v)), "p95": float(np.percentile(v, 95))}
    return fig, {"produto": [arq, ARQ_JANELA_SGB, arq_ag, arq_b],
                 "fonte": fonte,
                 "ativos": ativos,
                 "nota": f"terra na janela: p5 {dist['p5']:.1f}, mediana {dist['mediana']:.1f}, p95 {dist['p95']:.1f} °C; "
                         f"{abaixo + acima} px fora da escala fixa {lo}–{hi} °C"}


# ---------------------------------------------------------------- 11.2 final: painel padrão × dia extremo (rodada A31)
# (a) mediana de verão das 62 cenas do conjunto principal = o padrão; (b) a cena de 23/01/2016 = um dia extremo (a mais
# quente das 77; Tmax do ar de 38,4 °C na BR-DWGD, 38,1 °C na A809; conferida na rodada A30: sem defeito de produto e dentro
# da reta LST × Tmax). Mesmo recorte, máscara e escala fixa das cenas individuais (fig_11_2), que ficam como apoio.
LST_EXTREMO = "2016-01-23"
LST_EXTREMO_TMAX_AR_C = 38.4  # BR-DWGD v3.2.4, pixel urbano, 23/01/2016 (rodada A30)


def _mapa_lst(ax, alvo, camadas, cmap, norm):
    """Um mapa da LST no recorte, sem rótulos de bairro; devolve a imagem e os valores de terra."""
    mun, jan, agua, bairros = camadas
    arq = _arq_lst(alvo)
    with rasterio.open(arq) as src:
        if str(src.crs) != CRS:
            raise ValueError(f"raster fora do CRS de trabalho: {src.crs}")
        a = src.read(1).astype("float64")
        tr = src.transform
    terra = ~geometry_mask(jan.geometry, out_shape=a.shape, transform=tr) \
        & geometry_mask(agua.geometry, out_shape=a.shape, transform=tr) & np.isfinite(a)
    ext = (tr.c, tr.c + tr.a * a.shape[1], tr.f + tr.e * a.shape[0], tr.f)
    E.eixo_mapa(ax)
    ax.set_facecolor(VIZINHO)
    gpd.clip(mun, jan).plot(ax=ax, color=TERRA, edgecolor="none", zorder=0)
    im = ax.imshow(np.where(terra, a, np.nan), extent=ext, cmap=cmap, norm=norm, interpolation="none", zorder=2)
    agua.plot(ax=ax, color="#b9c3cc", edgecolor="none", zorder=3)
    bairros.boundary.plot(ax=ax, color="white", lw=0.35, alpha=0.85, zorder=4)
    limite(ax, mun, lw=0.5)
    jan.boundary.plot(ax=ax, color=C["tinta"], lw=0.7, zorder=7)
    jx0, jy0, jx1, jy1 = jan.total_bounds
    ax.set_xlim(jx0, jx1)
    ax.set_ylim(jy0, jy1)
    ax.text(0.20, 0.80, "rio Uruguai", transform=ax.transAxes, rotation=37, ha="center", va="center", fontsize=E.TAM_TEXTO - 2.5,
            color=C["hidronimo"], zorder=8, path_effects=_halo(1.2))
    return im, a[terra]


def fig_11_2_painel(saida):
    from matplotlib.colors import BoundaryNorm, ListedColormap
    import matplotlib.pyplot as plt
    arq_b, arq_ag = G / "bairros.geojson", R / "vetor" / "hidrografia-area-agua_osm_atual_vetorial.gpkg"
    for a_ in (_arq_lst("mediana"), _arq_lst(LST_EXTREMO), ARQ_JANELA_SGB, arq_b, arq_ag):
        if not a_.exists():
            raise FileNotFoundError(a_)
    mun, jan = municipio(), ler(ARQ_JANELA_SGB)
    camadas = (mun, jan, gpd.clip(ler(arq_ag), jan), gpd.clip(ler(arq_b), jan))
    lo, hi = LST_ESCALA_C
    limites = list(range(lo, hi + 1, LST_PASSO_C))
    cmap = ListedColormap(plt.get_cmap("inferno")(np.linspace(0.12, 0.92, len(limites) - 1)))  # a mesma das cenas individuais
    norm = BoundaryNorm(limites, len(limites) - 1)

    fig, axd = E.nova_figura(9, mosaico=[["a", "b"], ["c", "l"]], height_ratios=[6.0, 1.75])
    im, va = _mapa_lst(axd["a"], "mediana", camadas, cmap, norm)
    _, vb = _mapa_lst(axd["b"], LST_EXTREMO, camadas, cmap, norm)
    fora = {k: int(((v < lo) | (v > hi)).sum()) for k, v in (("mediana", va), (LST_EXTREMO, vb))}
    if any(fora.values()):
        logging.getLogger("figuras_livro").warning("11.2 painel: pixels fora da escala fixa %s", fora)
    d = LST_EXTREMO
    axd["a"].set_title(f"(a) Padrão: mediana de verão, 2013–2026 (62 cenas) · mediana da terra {E.num(float(np.median(va)), 1)} °C",
                       loc="left", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"], pad=3)
    axd["b"].set_title(f"(b) Dia extremo: {d[8:10]}/{d[5:7]}/{d[:4]}, máxima do ar {E.num(LST_EXTREMO_TMAX_AR_C, 1)} °C · "
                       f"mediana da terra {E.num(float(np.median(vb)), 1)} °C", loc="left", fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"], pad=3)
    for k in ("a", "b"):
        n_txt = len(axd[k].texts)
        E.barra_escala(axd[k], 2, pos=(0.05, 0.06))
        E.seta_norte(axd[k], pos=(0.93, 0.86))
        if k == "b":
            E.nota_crs(axd[k])
        for t in axd[k].texts[n_txt:]:
            t.set_path_effects(_halo(1.4))

    axd["c"].axis("off")
    cax = axd["c"].inset_axes([0.04, 0.50, 0.92, 0.16])
    cb = fig.colorbar(im, cax=cax, orientation="horizontal", ticks=limites, spacing="uniform")
    cb.ax.tick_params(labelsize=E.TAM_TEXTO - 1.5, length=2, width=0.4, colors=C["tinta"])
    cb.outline.set_linewidth(0.4)
    cb.outline.set_edgecolor(C["base"])
    cax.set_title(f"Temperatura da superfície (°C), escala fixa {lo}–{hi} °C igual nos dois mapas", fontsize=E.TAM_TEXTO - 1.5,
                  color=C["tinta"], loc="left", pad=3)
    leg = [Patch(facecolor="#b9c3cc", label="água (OpenStreetMap), excluída do mapa e da escala"),
           Patch(facecolor=VIZINHO, edgecolor=C["base"], lw=0.3, label="fora do município (sem LST)"),
           Line2D([], [], color=C["tinta"], lw=0.7, label="recorte: área urbana mapeada pelo SGB (71,4 km²)"),
           Line2D([], [], color=C["tinta"], lw=0.5, ls="--", label="limite municipal"),
           Line2D([], [], color=C["tinta2"], lw=0.35, label="bairros (IBGE, 2022)")]
    axd["l"].axis("off")
    axd["l"].legend(handles=leg, loc="center left", fontsize=E.TAM_TEXTO - 2.5, handlelength=1.4, frameon=False, borderaxespad=0)
    E.rodape(fig, "Fonte: USGS, Landsat 8/9 C2 L2 (30 m), 62 cenas de verão e cena de 23/01/2016; ar: BR-DWGD; SGB (2023); "
                  "© OpenStreetMap; IBGE. Superfície, não ar.")
    return fig, {"produto": [_arq_lst("mediana"), _arq_lst(LST_EXTREMO), ARQ_JANELA_SGB, arq_ag, arq_b, P / "clima_br-dwgd_1961-2025_diario.csv"],
                 "fonte": ("USGS, Landsat 8 e 9 Collection 2 Level-2 (banda térmica, 30 m), via Microsoft Planetary Computer: (a) mediana por pixel "
                           "de 62 cenas de verão de dez./2013 a mar./2026; (b) cena LC08_L2SP_225081_20160123_02_T1; máxima do ar do dia: "
                           "BR-DWGD v3.2.4 (Xavier et al., 2022), pixel urbano; SGB (2023), janela da área urbana; © OpenStreetMap (ODbL); IBGE, bairros 2022"),
                 "ativos": "CA09 (livre); CA22 (livre); CA19 (livre); TB36 (livre); TB09 (livre); TB02 (livre); TB01 (livre)",
                 "nota": f"mediana da terra: (a) {np.median(va):.1f} °C, (b) {np.median(vb):.1f} °C; pixels fora da escala: {fora}"}


# ---------------------------------------------------------------- 5.4 variação da população 2010–2022 (rodada A37)
# Antes cópia sem reprocessamento do mapa A4 de scripts/processamento/dinamica_populacional_relativo.py. Classes, limiares
# e cores (DIV5) são os do produto PD07, para não mudar a leitura: variação da área − variação do município, em p.p.
# Mudanças da A37: recorte da área urbana pela janela do SGB (a mesma da 9.4, item renumerado em 2026-11-28, era 9.2; e a da 11.2) com folga; encarte do município
# inteiro com o recorte marcado; áreas de baixa densidade com a cor da classe dessaturada e textura fina de pontos (rodada
# A39; ver VAR_FATOR_CROMA); fundo fora do município hachurado, distinto de "perto da média".
ARQ_PD07 = P / "dinamica_populacional" / "populacao-mudanca_ibge-censo_2010-2022_area-comparavel.gpkg"
VAR_CLASSES = ["muito abaixo da média", "abaixo da média", "perto da média", "acima da média", "muito acima da média"]
VAR_ROTULOS = ["muito abaixo (< −15 p.p.)", "abaixo (−15 a −5 p.p.)", "perto da média (−5 a +5 p.p.)",
               "acima (+5 a +15 p.p.)", "muito acima (> +15 p.p.)"]
VAR_CORES = ["#b2182b", "#ef8a62", "#f0efec", "#67a9cf", "#2166ac"]  # DIV5 de dinamica_populacional_mapas.py
VAR_DENS_BAIXA = 10.0  # hab/ha em 2022: abaixo disso a área leva as duas marcas abaixo
# Marca de baixa densidade (rodada A39), em duas partes:
#  1) a cor da classe dessaturada em LCh: L* e matiz iguais, croma × VAR_FATOR_CROMA. Sem transparência e sem clarear, a
#     ordem de luminosidade das cinco classes fica intacta, e a área grande e pouco povoada perde força sem mudar de classe;
#  2) textura fina de pontos (diâmetro e espaçamento em pt, fixos na página), só para confirmar a leitura. O ponto é claro
#     nas duas classes escuras (L* < 50: "muito abaixo" e "muito acima") e escuro nas três claras.
VAR_FATOR_CROMA = 0.45  # croma reduzido em 55 %
VAR_PONTO_DIAM_PT = 0.6
VAR_PONTO_ESPAC_PT = 2.5
VAR_PONTO_CLARO, VAR_PONTO_ESCURO = "white", "#1F2B38"
VAR_CLASSES_ESCURAS = {"muito abaixo da média", "muito acima da média"}
VAR_FOLGA_M = 400  # folga em torno da janela do SGB
VAR_FORA = "#d6d9d6"  # fundo fora do município (Argentina), com hachura: contraste com "perto da média" (#f0efec)


def _lab_hex(lab) -> str:
    """CIELAB (D65) -> sRGB hex; inversa de estilo._lin_lab."""
    L, a, b = lab
    fy = (L + 16) / 116
    f = np.array([fy + a / 500, fy, fy - b / 200])
    xyz = np.where(f ** 3 > 0.008856, f ** 3, (f - 16 / 116) / 7.787) * np.array([0.95047, 1.0, 1.08883])
    m = np.array([[3.2406, -1.5372, -0.4986], [-0.9689, 1.8758, 0.0415], [0.0557, -0.2040, 1.0570]])
    lin = np.clip(m @ xyz, 0, 1)
    rgb = np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * lin ** (1 / 2.4) - 0.055)
    return "#" + "".join(f"{int(round(v * 255)):02x}" for v in rgb)


def dessaturar(cor: str, fator: float = None) -> str:
    """Mesma L* e mesmo matiz, croma × fator (em LCh)."""
    fator = VAR_FATOR_CROMA if fator is None else fator
    L, a, b = E._lin_lab(E._hex_lin(cor))
    return _lab_hex((L, a * fator, b * fator))


def _classes_var(ax, g, lw_borda, lw_contorno):
    baixa = g.dens_2022_hab_ha < VAR_DENS_BAIXA
    for k, cor in zip(VAR_CLASSES, VAR_CORES):
        for sub, c_ in ((g[(g.classe_rel_pop == k) & ~baixa], cor), (g[(g.classe_rel_pop == k) & baixa], dessaturar(cor))):
            if len(sub):
                sub.plot(ax=ax, color=c_, edgecolor="none", zorder=2)
    g.boundary.plot(ax=ax, color=C["contexto"], lw=lw_borda, zorder=3)
    g[g.var_pop_abs > 0].boundary.plot(ax=ax, color=C["tinta"], lw=lw_contorno, zorder=5)


def _textura_baixa(fig, ax, g):
    """Grade de pontos em pt fixos da página sobre as áreas de baixa densidade (chamar depois do layout final)."""
    fig.canvas.draw()  # fixa o layout para converter pt em metros
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    larg_pt = ax.get_window_extent().width * 72 / fig.dpi
    passo = VAR_PONTO_ESPAC_PT * (x1 - x0) / larg_pt  # metros entre pontos
    xs, ys = np.meshgrid(np.arange(x0 + passo / 2, x1, passo), np.arange(y0 + passo / 2, y1, passo))
    pts = gpd.GeoDataFrame(geometry=gpd.points_from_xy(xs.ravel(), ys.ravel()), crs=CRS)
    marc = g.loc[g.dens_2022_hab_ha < VAR_DENS_BAIXA, ["classe_rel_pop", "geometry"]]
    dentro = gpd.sjoin(pts, marc, predicate="within", how="inner")
    escura = dentro.classe_rel_pop.isin(VAR_CLASSES_ESCURAS)
    for msk, cor in ((escura, VAR_PONTO_CLARO), (~escura, VAR_PONTO_ESCURO)):
        d = dentro[msk]
        ax.scatter(d.geometry.x, d.geometry.y, s=VAR_PONTO_DIAM_PT ** 2, marker="o", c=cor, linewidths=0, zorder=2.5)
    return len(dentro)


def _placa_escala(ax, km: float, pos, extra: float = 0.055) -> None:
    """Placa branca de leve opacidade sob a barra de escala e seus rótulos (estilo.barra_escala), em fração do eixo."""
    from matplotlib.patches import FancyBboxPatch
    x0, x1 = ax.get_xlim()
    frac = km * 1000 / (x1 - x0)
    ax.add_patch(FancyBboxPatch((pos[0] - 0.018, pos[1] - 0.014), frac + extra, 0.085, boxstyle="round,pad=0,rounding_size=0.008",
                                transform=ax.transAxes, facecolor="white", alpha=0.85, edgecolor="none", zorder=19))


class _AmostraBaixa:
    """Quadrinho da legenda: metade esquerda na cor cheia, metade direita com as duas marcas (cor dessaturada e pontos)."""

    def __init__(self, cor):
        self.cor = cor

    def legend_artist(self, legend, orig_handle, fontsize, handlebox):
        from matplotlib.patches import Rectangle
        x0, y0 = handlebox.xdescent, handlebox.ydescent
        w, h = handlebox.width, handlebox.height
        arts = [Rectangle((x0, y0), w / 2, h, facecolor=self.cor, lw=0),
                Rectangle((x0 + w / 2, y0), w / 2, h, facecolor=dessaturar(self.cor), lw=0),
                Rectangle((x0, y0), w, h, facecolor="none", edgecolor=C["contexto"], lw=0.3)]
        passo = VAR_PONTO_ESPAC_PT
        xs = np.arange(x0 + w / 2 + passo / 2, x0 + w, passo)
        ys = np.arange(y0 + passo / 2, y0 + h, passo)
        xx, yy = np.meshgrid(xs, ys)
        arts.append(Line2D(xx.ravel(), yy.ravel(), ls="", marker="o", ms=VAR_PONTO_DIAM_PT, mew=0, color=VAR_PONTO_ESCURO))
        for a_ in arts:
            a_.set_transform(handlebox.get_transform())
            handlebox.add_artist(a_)
        return arts[0]


def fig_5_4(saida):
    from matplotlib.patches import Rectangle
    arq_ag = R / "vetor" / "hidrografia-area-agua_osm_atual_vetorial.gpkg"
    for a_ in (ARQ_PD07, ARQ_JANELA_SGB, arq_ag):
        if not a_.exists():
            raise FileNotFoundError(a_)
    mun, jan = municipio(), ler(ARQ_JANELA_SGB)
    g = ler(ARQ_PD07)
    if g.classe_rel_pop.isna().any() or not set(g.classe_rel_pop) <= set(VAR_CLASSES):
        raise ValueError("classe_rel_pop com valor fora das cinco classes")
    var_mun = 100 * (g.pop_2022.sum() - g.pop_2010.sum()) / g.pop_2010.sum()
    jx0, jy0, jx1, jy1 = jan.total_bounds
    x0, y0, x1, y1 = jx0 - VAR_FOLGA_M, jy0 - VAR_FOLGA_M, jx1 + VAR_FOLGA_M, jy1 + VAR_FOLGA_M
    quadro = gpd.GeoSeries.from_xy([x0, x1], [y0, y1], crs=CRS).envelope.union_all().envelope
    agua_all = ler(arq_ag)
    agua = gpd.clip(agua_all, quadro.buffer(500))
    no_quadro = g[g.intersects(quadro)]
    baixa_q = no_quadro[no_quadro.dens_2022_hab_ha < VAR_DENS_BAIXA]
    n_baixa = int((g.dens_2022_hab_ha < VAR_DENS_BAIXA).sum())
    sinal = E.num(var_mun, 2).replace("-", "−")

    fig, axd = E.nova_figura(12, mosaico=[["m", "i"], ["m", "l"]], width_ratios=[2.45, 1], height_ratios=[1, 1.9],
                             rodape_cm=0.8)
    hach = dict(facecolor=VAR_FORA, edgecolor="#b9bdb9", hatch="//////", lw=0)

    ax = axd["m"]
    E.eixo_mapa(ax)
    ax.add_patch(Rectangle((x0 - 5000, y0 - 5000), (x1 - x0) + 10000, (y1 - y0) + 10000, zorder=0, **hach))
    _classes_var(ax, no_quadro, 0.15, 0.85)
    agua.plot(ax=ax, color="#b9c3cc", edgecolor="none", zorder=4)
    limite(ax, mun, lw=0.6, ls="-")
    _linhas(ax, jan.boundary, color=C["tinta2"], lw=0.5, ls=(0, (1, 1.2)), zorder=6)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.text(0.17, 0.83, "rio Uruguai", transform=ax.transAxes, rotation=37, ha="center", va="center", fontsize=E.TAM_TEXTO - 2,
            color=C["hidronimo"], zorder=8, path_effects=_halo(1.2))
    n_txt = len(ax.texts)
    _placa_escala(ax, 2, (0.765, 0.03))  # placa: a barra fica sobre áreas de baixa densidade
    E.barra_escala(ax, 2, pos=(0.765, 0.03))
    E.seta_norte(ax, pos=(0.95, 0.93))
    for t in ax.texts[n_txt:]:
        t.set_path_effects(_halo(1.2))
    ax.set_title(f"Área urbana da sede: janela de mapeamento do SGB, com folga de {E.milhar(VAR_FOLGA_M)} m",
                 loc="left", fontsize=E.TAM_TEXTO - 1, fontweight="bold", color=C["tinta"], pad=3)

    ai = axd["i"]
    E.eixo_mapa(ai)
    mx0, my0, mx1, my1 = mun.total_bounds
    fx, fy = (mx1 - mx0) * 0.03, (my1 - my0) * 0.03
    ai.add_patch(Rectangle((mx0 - 1e5, my0 - 1e5), (mx1 - mx0) + 2e5, (my1 - my0) + 2e5, zorder=0, **dict(hach, hatch="////")))
    _classes_var(ai, g, 0.08, 0.3)
    gpd.clip(agua_all, mun.buffer(3000)).plot(ax=ai, color="#b9c3cc", edgecolor="none", zorder=4)
    limite(ai, mun, lw=0.45, ls="-")
    ai.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, edgecolor=C["destaque"], lw=0.9, zorder=9))
    ai.set_xlim(mx0 - fx, mx1 + fx)
    ai.set_ylim(my0 - fy, my1 + fy)
    n_txt = len(ai.texts)
    _placa_escala(ai, 30, (0.05, 0.05), extra=0.11)  # eixo estreito: "30 km" passa do fim da barra
    E.barra_escala(ai, 30, pos=(0.05, 0.05))
    for t in ai.texts[n_txt:]:
        t.set_path_effects(_halo(1.0))
        t.set_fontsize(E.TAM_TEXTO - 2.5)
    ai.set_title("Município inteiro (encarte)", loc="left", fontsize=E.TAM_TEXTO - 1, fontweight="bold", color=C["tinta"], pad=3)

    al = axd["l"]
    al.axis("off")
    leg = [Patch(facecolor=c_, edgecolor=C["contexto"], lw=0.3, label=l_) for c_, l_ in zip(VAR_CORES, VAR_ROTULOS)]
    amostra = Patch(label=(f"cor acinzentada e textura fina (à direita no\nquadrinho), por cima de qualquer classe: menos\n"
                           f"de {E.milhar(VAR_DENS_BAIXA)} hab/ha em 2022 ({n_baixa} áreas no município)"))
    leg += [amostra,
            Patch(facecolor="none", edgecolor=C["tinta"], lw=0.85, label="área com ganho absoluto\n(população 2022 > 2010)"),
            Patch(facecolor="#b9c3cc", label="água (OpenStreetMap)"),
            Patch(label="fora do município", **dict(hach, edgecolor="#b9bdb9", lw=0.3)),
            Line2D([], [], color=C["tinta"], lw=0.6, label="limite municipal"),
            Line2D([], [], color=C["tinta2"], lw=0.5, ls=(0, (1, 1.2)), label="janela da área urbana (SGB)"),
            Patch(facecolor="none", edgecolor=C["destaque"], lw=0.9, label="recorte do mapa principal (no encarte)")]
    al.legend(handles=leg, loc="upper left", fontsize=E.TAM_TEXTO - 2, title_fontsize=E.TAM_TEXTO - 1.5, alignment="left",
              title=(f"Variação da área − variação do município\n(município: {sinal} %, 2010–2022);\n"
                     "\"média\" = variação do município inteiro,\nnão a média das áreas"), frameon=False,
              borderaxespad=0, labelspacing=0.42, handlelength=2.2, handleheight=1.1,  # quadrinho maior: cabe a textura
              handler_map={amostra: _AmostraBaixa(VAR_CORES[3])})
    al.text(0.0, 0.0, "SIRGAS 2000 / UTM 21S (EPSG:31981)",
            transform=al.transAxes, ha="left", va="bottom", fontsize=E.TAM_TEXTO - 2, color=C["tinta2"])
    E.rodape(fig, "Fonte: IBGE, Censos 2010 e 2022 (agregados por setor), histórico de formação dos setores 2010–2022 (áreas comparáveis)\n"
                  "e malha de setores 2022; SGB (2023), janela da área urbana; © OpenStreetMap (ODbL).")
    # textura por último: depende do tamanho final dos eixos na página
    n_pts = _textura_baixa(fig, ax, no_quadro) + _textura_baixa(fig, ai, g)
    return fig, {"produto": [ARQ_PD07, ARQ_JANELA_SGB, arq_ag],
                 "fonte": ("IBGE, Censos Demográficos 2010 e 2022 (agregados por setor), histórico de formação dos setores 2010–2022 "
                           "(áreas comparáveis) e malha de setores 2022; SGB (2023), janela da área urbana; © colaboradores do OpenStreetMap (ODbL)"),
                 "ativos": "PD07 (depende de conferência no QGIS); TB36 (livre); TB09 (livre); TB01 (livre)",
                 "nota": (f"variação do município {var_mun:.2f} %; {len(no_quadro)} áreas no recorte, {len(baixa_q)} marcadas (cor dessaturada e textura, {n_pts} pontos); "
                          f"{n_baixa} áreas com menos de {VAR_DENS_BAIXA:g} hab/ha no município")}


# ================================================================ rodada A48: 7.1 no pipeline
# Antes, cópia do mapa A4 de docs/exposicao_inundacao/mapas_a4/ (só PNG). Agora gerado aqui, com estilo.py, PNG e PDF.
# O CONTEÚDO vem das mesmas funções e constantes de scripts/processamento/exposicao_inundacao_enderecos.py
# (camadas, símbolos, cores, classes de densidade, rótulos e nota da área urbana); só a tipografia e a moldura
# passam a ser as do livro. O título que ficava dentro da imagem sai (vai para a legenda do livro, como nas
# demais figuras); o CRS (EPSG:31981) entra na nota de fonte (rodada A48, Parte 3).
def _contexto_7_1() -> dict:
    """Camadas e constantes da 7.1, lidas do script de origem (exposicao_inundacao_enderecos.py)."""
    sys.path.insert(0, str(RAIZ / "scripts" / "processamento"))
    import dinamica_populacional_comum as dc
    from dinamica_populacional_mapas import SEQ, Base
    from dinamica_populacional_cnefe_mapas import Fundo
    import exposicao_inundacao_enderecos as X

    base = Base("4322400", agua=True, nome_rio=dc.NOME_RIO_DEFAULT, modo_agua="tematico")
    st = gpd.read_file(dc.CAMADAS / "populacao-setores_ibge-censo_2022_setor.gpkg")
    lim = [0, 5, 25, 50, 75, 100, np.inf]
    st["_cl"] = np.searchsorted(lim[1:-1], st.dens_hab_ha.fillna(-1), side="right")
    return {"X": X, "dc": dc, "base": base, "fundo": Fundo(base), "st": st,
            "unid": gpd.read_file(X.ARQ_UNIDADES).to_crs(dc.CRS_PADRAO),
            "claros": [X.clarear(x, 0.55) for x in SEQ],
            "rot": ["0 a < 5", "5 a < 25", "25 a < 50", "50 a < 75", "75 a < 100", "≥ 100"]}


def _desenhar_7_1(ax, rec: str, k: dict):
    """Um recorte da 7.1 (densidade clara, fundo, unidades e rótulos); devolve as unidades no enquadramento."""
    from shapely.geometry import box
    X, base = k["X"], k["base"]
    ext, esc, fs = (base.ext_mun, 20000, 6.5) if rec == "municipio" else (base.ext_urb, 1000, 7)
    for i, cor in enumerate(k["claros"]):
        k["st"][k["st"]._cl == i].plot(ax=ax, color=cor, edgecolor="#ffffff", linewidth=0.15, zorder=0.5)
    k["fundo"].desenhar(ax, ext, rec, esc, modo_agua="tematico")
    u = k["unid"][k["unid"].within(box(ext[0], ext[2], ext[1], ext[3]))]
    for classe, (mk, cor) in X.SIMB_UNIDADE.items():
        x = u[u.classe == classe]
        ax.scatter(x.geometry.x, x.geometry.y, marker=mk, s=X.TAM_UNIDADE[classe] + 6, color=cor, edgecolor=X.INK,
                   linewidth=0.9, zorder=9)
    X.rotular_unidades(ax, u, rec, fs, fs_nota=E.TAM_TEXTO - 1.5)
    return u


def _legenda_7_1(k: dict) -> list:
    X = k["X"]
    hand = [Line2D([], [], marker=mk, ls="", mfc=cor, mec=X.INK, ms=7, label=f"{classe} ({int((k['unid'].classe == classe).sum())})")
            for classe, (mk, cor) in X.SIMB_UNIDADE.items()]
    hand += [Patch(facecolor=cor, edgecolor="#b5b4ad", linewidth=0.3, label=l) for cor, l in zip(k["claros"], k["rot"])]
    return k["fundo"].comum(hand)


def _rodape_7_1(fig, k):
    E.rodape(fig, f"Unidades: {k['X'].CREDITO_SAUDE}.\nDensidade: IBGE, Censo 2022 — malha e agregados por setor. Vias e água: "
                  "OpenStreetMap. SIRGAS 2000 / UTM 21S (EPSG:31981).")


def fig_7_1(saida, rec: str):
    # Rodada A51: os dois recortes são os painéis (a) e (b) da mesma figura 7.1, em dois arquivos (o agrupamento
    # num arquivo só foi testado na A49 e na A50 e não coube). O do município sai em 16 × 10 cm (era 12; só a
    # faixa branca de baixo foi retirada, mapa e legenda do mesmo tamanho).
    k = _contexto_7_1()
    if rec == "municipio":  # mapa alto: legenda à direita
        fig, axd = E.nova_figura(10, mosaico=[["mapa", "leg"]], width_ratios=[2.35, 1.0], rodape_cm=0.9)
    else:  # mapa largo: legenda abaixo
        fig, axd = E.nova_figura(12, mosaico=[["mapa"], ["leg"]], height_ratios=[3.6, 1.0], rodape_cm=0.9)
    ax, al = axd["mapa"], axd["leg"]
    al.axis("off")
    u = _desenhar_7_1(ax, rec, k)
    painel = "a" if rec == "municipio" else "b"
    # marca do painel: mesmo estilo da 7.2 (negrito, tamanho do texto, cor tinta), no canto superior esquerdo, mas
    # DENTRO do mapa e fora do cálculo do layout: acima dele, a marca tirava 0,48 cm da largura do recorte urbano
    # (de 15,40 para 14,92 cm), que não tem sobra de altura em 12 cm.
    import matplotlib.patheffects as pe
    marca = ax.text(0.012, 0.985, f"({painel})", transform=ax.transAxes, ha="left", va="top", fontsize=E.TAM_TEXTO,
                    fontweight="bold", color=C["tinta"], zorder=30, path_effects=[pe.withStroke(linewidth=2.5, foreground="white")])
    marca.set_in_layout(False)
    titulo_leg = ("unidade de saúde (ESF/UBS) por classe,\nrótulo = número; densidade 2022\n(hab/ha), tons claros" if rec == "municipio"
                  else "unidade de saúde (ESF/UBS) por classe, rótulo = número; densidade 2022 (hab/ha), tons claros")
    al.legend(handles=_legenda_7_1(k), title=titulo_leg, loc="upper left" if rec == "municipio" else "upper center",
              ncol=1 if rec == "municipio" else 4, frameon=False, fontsize=E.TAM_TEXTO - 1, title_fontsize=E.TAM_TEXTO - 0.5,
              alignment="left", borderaxespad=0, handlelength=1.6, columnspacing=1.2)
    _rodape_7_1(fig, k)
    return fig, {"produto": [k["X"].ARQ_UNIDADES, k["dc"].CAMADAS / "populacao-setores_ibge-censo_2022_setor.gpkg"],
                 "fonte": "Ministério da Saúde, CNES, cadastro revisado pela equipe (v4, 2026)",  # o mesmo texto da linha antiga do CSV
                 "ativos": "SA01 (livre, selo em_confirmacao)",
                 "unidades_no_enquadramento": len(u),
                 "registro": {"figura": "7.1", "painel": painel,
                              "recorte": "município inteiro" if rec == "municipio" else "área urbana da sede",
                              "outro_painel": "fig_7-1_unidades-saude_" + ("urbano" if rec == "municipio" else "municipio"),
                              "unidades_no_enquadramento": len(u), "rodada": "A51",
                              "nota": "Os dois recortes são os painéis (a) e (b) da mesma figura 7.1, com numeração e legenda únicas; "
                                      "não foram agrupados num arquivo só porque o recorte do município, reduzido para caber ao lado "
                                      "ou acima do urbano, perde a leitura das unidades do interior (testado nas rodadas A49 e A50). "
                                      "O arranjo na página fica para a diagramação."}}



# ================================================================ rodada A49: 5.3 no pipeline
# Antes, cópia do mapa A4 de docs/dinamica_populacional/mapas_a4/ (só PNG). Agora gerado aqui, com estilo.py, PNG e PDF.
# O CONTEÚDO repete o laço de scripts/processamento/dinamica_populacional_mapas.py: mapa(), com as mesmas opções da
# edição A4 (área de água do OSM no modo "tematico", sem símbolo do centro e sem centro médio): densidade por setor
# 2022 em 6 classes (SEQ), sem valor hachurado se houver, hidrografia BHO, rio como área de água, limite municipal,
# barra de escala e norte de Base.desenhar. Sai o título de dentro da imagem (como na 7.1, rodada A48); entra o CRS
# na nota de fonte.
def fig_5_3(saida, rec: str):
    sys.path.insert(0, str(RAIZ / "scripts" / "processamento"))
    import dinamica_populacional_comum as dc
    import dinamica_populacional_mapas as DM

    base = DM.Base("4322400", agua=True, nome_rio=dc.NOME_RIO_DEFAULT, modo_agua="tematico")
    st = gpd.read_file(dc.CAMADAS / "populacao-setores_ibge-censo_2022_setor.gpkg")
    limites, cores = [0, 5, 25, 50, 75, 100, np.inf], DM.SEQ
    st["_cl"] = DM.classificar(st["dens_hab_ha"], limites)
    labs = DM.rotulos(limites)
    if rec == "municipio":
        fig, axd = E.nova_figura(12, mosaico=[["mapa", "leg"]], width_ratios=[2.35, 1.0], rodape_cm=0.7)
    else:
        fig, axd = E.nova_figura(12, mosaico=[["mapa"], ["leg"]], height_ratios=[4.2, 1.0], rodape_cm=0.7)
    ax, al = axd["mapa"], axd["leg"]
    al.axis("off")
    sem = st[st._cl < 0]
    if len(sem):
        sem.plot(ax=ax, color=DM.AUSENTE, hatch="///", edgecolor="#b5b4ad", linewidth=0.2, zorder=1)
    for i, cor in enumerate(cores):
        sub = st[st._cl == i]
        if len(sub):
            sub.plot(ax=ax, color=cor, edgecolor="#fcfcfb", linewidth=0.25 if rec == "urbano" else 0.1, zorder=2)
    base.desenhar(ax, rec)
    hand = [Patch(facecolor=cor, edgecolor="#b5b4ad", linewidth=0.3, label=l) for cor, l in zip(cores, labs)]
    if len(sem):
        hand.append(Patch(facecolor=DM.AUSENTE, hatch="///", edgecolor="#b5b4ad", label="sem valor (sigilo / sem moradores)"))
    hand += base.legenda_agua()
    hand += [Line2D([], [], color=DM.AGUA, lw=1, label="hidrografia (BHO/ANA)"), Line2D([], [], color=DM.INK, lw=1, label="limite municipal")]
    al.legend(handles=hand, title="habitantes por hectare", loc="upper left" if rec == "municipio" else "upper center",
              ncol=1 if rec == "municipio" else 4, frameon=False, fontsize=E.TAM_TEXTO - 1, title_fontsize=E.TAM_TEXTO - 0.5,
              alignment="left", borderaxespad=0, handlelength=1.6, columnspacing=1.2)
    E.rodape(fig, "Fonte: IBGE, Censo 2022 — malha e agregados por setor. SIRGAS 2000 / UTM 21S (EPSG:31981).")
    return fig, {"produto": [dc.CAMADAS / "populacao-setores_ibge-censo_2022_setor.gpkg"],
                 "fonte": "IBGE, Censo 2022, agregados por setor censitário",  # o mesmo texto da linha antiga do CSV
                 "ativos": "PD04 (livre)",
                 "setores_por_classe": {labs[i]: int((st._cl == i).sum()) for i in range(len(labs))} | {"sem valor": int(len(sem))}}
