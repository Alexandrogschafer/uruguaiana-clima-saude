"""
Figura 14.1, RASCUNHO (lote 140): as duas cidades. O fenômeno atravessa o rio; o dado para no meio dele.

Camadas (todas em EPSG:31981 antes de desenhar):
- superfície construída das DUAS cidades: GHSL GHS-BUILT-S R2023A, época 2018, 10 m (mesmo método nos dois
  países; data/raw/raster/superficie-construida_ghsl-r2023a_2018_10m_<cod>-fronteira.tif, de
  scripts/download/superficie-construida_ghsl_gee.py). Reprojetada da Mollweide para EPSG:31981 pela MÉDIA
  (m² construídos por célula se conservam); desenhada como densidade contínua, sem limiar;
- rio Uruguai: polígonos de água "river" do OSM que tocam o limite internacional (camada já recortada em
  município + 3 km, o que cobre o leito inteiro no trecho);
- limite internacional: a divisa municipal da malha do IBGE menos os trechos comuns com outros municípios
  brasileiros (sobra o trecho com a Argentina); linha própria, distinta do contorno municipal;
- mancha de inundação cumulativa do SGB: união das quatro cotas (833, 952, 1.205 e 1.252 cm) da camada
  oficial (data/geoportal/cotas-inundacao.geojson), desenhada COMO PUBLICADA: sem recorte e sem extensão;
- Ponte Internacional: trecho do SNV (DNIT, 202607A) cujo destino é a Ponte Internacional; desenhado só o
  que a base tem, sem prolongar;
- contorno do município: IBGE (scripts/utils/recorte_municipio.py), no encarte de localização.

Nenhum ponto de endereço. Saída: data/processed/rascunhos/fig_14-1_rascunho.png (+ .json de rascunho).
Rascunho: não congelar; fora da lista de figuras do livro.

Uso:
  python scripts/figuras_livro/fig_14_1_duas_cidades_rascunho.py --codigo-ibge 4322400 \
      --nome-cidade Uruguaiana --nome-vizinha "Paso de los Libres"
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
import shapely
from matplotlib.colors import to_rgb
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
from rasterio.warp import Resampling, reproject
from scipy import ndimage
from shapely.geometry import LineString, Point, box
from shapely.ops import linemerge

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))
import conferencia  # noqa: E402
import estilo as E  # noqa: E402
from recorte_municipio import carregar_area_estudo  # noqa: E402

RAIZ = E.RAIZ
V = RAIZ / "data" / "raw" / "vetor"
RS = RAIZ / "data" / "raw" / "raster"
G = RAIZ / "data" / "geoportal"
P = RAIZ / "data" / "processed"
C = E.CORES
CRS = E.CRS_MAPA  # EPSG:31981
POS_CRS_FINAL = (0.955, 0.972)  # canto superior direito, afastado da borda (lote 142)

AGUA = "#bcd9e8"
TERRA = "#f7f6f3"
COR_CONSTRUIDO = "#5a4636"  # castanho escuro: não compete com o azul da água e da mancha
COR_MANCHA = "#2a78d6"
COR_LIMITE = C["destaque"]


def _halo(w=1.6):
    import matplotlib.patheffects as pe
    return [pe.withStroke(linewidth=w, foreground="white")]


def limite_internacional(mun: gpd.GeoDataFrame, cod: str):
    """Divisa municipal (IBGE) menos o que é comum com municípios brasileiros vizinhos = trecho internacional."""
    arq = V / f"municipios-uf-{cod[:2]}_ibge-malhas_atual_vetorial.gpkg"
    mus = gpd.read_file(arq).to_crs(CRS)
    viz = shapely.union_all(mus[mus["codarea"].astype(str) != cod].geometry.values)
    return mun.union_all().boundary.difference(viz.buffer(50)), arq


def construido_31981(arq: Path, quadro) -> tuple[np.ndarray, tuple]:
    """GHSL (Mollweide, 10 m) para EPSG:31981 a 10 m pela média, no quadro dado. Devolve fração 0–1 e extent."""
    x0, y0, x1, y1 = quadro
    res = 10.0
    w, h = int(np.ceil((x1 - x0) / res)), int(np.ceil((y1 - y0) / res))
    destino = np.zeros((h, w), dtype="float32")
    with rasterio.open(arq) as src:
        reproject(source=rasterio.band(src, 1), destination=destino, src_crs=src.crs, src_transform=src.transform,
                  dst_crs=CRS, dst_transform=rasterio.transform.from_origin(x0, y1, res, res),
                  resampling=Resampling.average, src_nodata=None, dst_nodata=0)
    return destino / 100.0, (x0, x0 + w * res, y1 - h * res, y1)


def nucleos(frac: np.ndarray, extent, n=2):
    """Os n maiores núcleos construídos (fração ≥ 0,2 após média móvel de 100 m), como (área, centróide x, y)."""
    suave = ndimage.uniform_filter(frac, size=10)
    rot, k = ndimage.label(suave >= 0.2)
    tam = ndimage.sum(np.ones_like(rot), rot, index=range(1, k + 1))
    x0, x1, y0, y1 = extent
    res = (x1 - x0) / frac.shape[1]
    saida = []
    for i in np.argsort(tam)[::-1][:n]:
        r, c = ndimage.center_of_mass(rot == i + 1)
        saida.append((tam[i] * res * res, x0 + (c + 0.5) * res, y1 - (r + 0.5) * res))
    return saida


def desenhar(cod: str = "4322400", nome_cidade: str = "Uruguaiana", nome_vizinha: str = "Paso de los Libres",
             pais_vizinho: str = "ARGENTINA", rascunho: bool = True):
    """Desenha a 14.1 e devolve (fig, meta). Lote 141: o rascunho e a figura final do livro
    (scripts/figuras_livro/parte_v.py) saem desta mesma função; a final só não leva "Rascunho, lote 140." no rodapé."""
    from types import SimpleNamespace
    a = SimpleNamespace(nome_cidade=nome_cidade, nome_vizinha=nome_vizinha, pais_vizinho=pais_vizinho)

    mun = carregar_area_estudo().to_crs(CRS)
    if str(mun["codarea"].iloc[0]) != cod:
        raise SystemExit(f"ERRO: config/area_estudo.geojson é de {mun['codarea'].iloc[0]}, não de {cod}")
    M = mun.union_all()
    intl, arq_mus = limite_internacional(mun, cod)

    arq_sgb = G / "cotas-inundacao.geojson"
    sgb = gpd.read_file(arq_sgb).to_crs(CRS)
    mancha = shapely.union_all(shapely.make_valid(sgb.geometry.values))  # cumulativa: todas as cotas
    cotas = sorted(int(c) for c in sgb["cota_cm"].unique())

    arq_agua = V / "hidrografia-area-agua_osm_atual_vetorial.gpkg"
    agua = gpd.read_file(arq_agua).to_crs(CRS)
    rio = agua[(agua["water"] == "river") & agua.intersects(intl.buffer(10))]
    RIO = shapely.union_all(rio.geometry.values)

    arq_dnit = V / "malha-viaria_dnit-snv_202607A_vetorial.gpkg"
    dnit = gpd.read_file(arq_dnit).to_crs(CRS)
    sel = dnit["ds_local_f"].fillna("").str.contains("PONTE INTERNACIONAL")
    if not sel.any():
        raise SystemExit("ERRO: nenhum trecho do SNV com destino 'PONTE INTERNACIONAL' no recorte")
    trecho = linemerge(shapely.union_all(dnit.loc[sel].geometry.values))  # códigos coincidentes: mesma geometria
    ponte = trecho.intersection(RIO)
    fim = Point(trecho.coords[-1]) if trecho.geom_type == "LineString" else None
    # quanto falta até a margem do outro lado, no prolongamento do último segmento (só para medir; não é desenhado)
    cc = np.asarray(trecho.coords)
    v = cc[-1] - cc[-5]
    v /= np.linalg.norm(v)
    falta = LineString([cc[-1], cc[-1] + v * 5000]).intersection(RIO)
    falta_m = float(falta.geoms[0].length if hasattr(falta, "geoms") else falta.length)
    ponte_m = float(ponte.length)
    dist_fim_limite = float(fim.distance(intl)) if fim is not None else None

    arq_ghsl = RS / f"superficie-construida_ghsl-r2023a_2018_10m_{cod}-fronteira.tif"
    if not arq_ghsl.exists():
        raise SystemExit(f"ERRO: {arq_ghsl.name} ausente; rode scripts/download/superficie-construida_ghsl_gee.py")
    meta_ghsl = json.loads(arq_ghsl.with_suffix(".json").read_text(encoding="utf-8"))
    with rasterio.open(arq_ghsl) as src:
        janela = gpd.GeoSeries([box(*src.bounds)], crs=src.crs).to_crs(CRS).total_bounds
    frac, ext = construido_31981(arq_ghsl, janela)
    nuc = nucleos(frac, ext)
    lado = [(M.contains(Point(x, y)), area, x, y) for area, x, y in nuc]
    cidade = next(n for n in lado if n[0])
    vizinha = next(n for n in lado if not n[0])

    # quadro: mancha + os dois núcleos urbanos, com folga
    caixa = shapely.union_all([box(*gpd.GeoSeries([mancha]).total_bounds),
                               Point(cidade[2], cidade[3]).buffer(3500), Point(vizinha[2], vizinha[3]).buffer(3000)])
    qx0, qy0, qx1, qy1 = caixa.bounds
    folga = 600
    qx0, qy0, qx1, qy1 = qx0 - folga, qy0 - folga, qx1 + folga, qy1 + folga
    jx0, jy0, jx1, jy1 = janela
    if qx0 < jx0 or qy0 < jy0 or qx1 > jx1 or qy1 > jy1:
        raise SystemExit("ERRO: o quadro sai da janela do GHSL; baixe de novo com --margem-km maior")

    # ------------------------------------------------------------ desenho
    fig, ax = E.nova_figura(12, rodape_cm=0.85)  # rodapé em duas linhas
    E.eixo_mapa(ax)
    ax.set_facecolor(TERRA)
    gpd.GeoSeries([RIO], crs=CRS).plot(ax=ax, color=AGUA, edgecolor="none", zorder=1)
    rgba = np.zeros(frac.shape + (4,), dtype="float32")
    rgba[..., :3] = to_rgb(COR_CONSTRUIDO)
    rgba[..., 3] = np.clip(frac, 0, 1) ** 0.7 * 0.95  # densidade: mais escuro = mais construído
    ax.imshow(rgba, extent=ext, origin="upper", interpolation="nearest", zorder=2)
    gpd.GeoSeries([mancha], crs=CRS).plot(ax=ax, color=COR_MANCHA, alpha=0.38, edgecolor="none", zorder=3)
    gpd.GeoSeries([mancha], crs=CRS).boundary.plot(ax=ax, color="#1f5c99", lw=0.5, zorder=4)
    gpd.GeoSeries([RIO], crs=CRS).boundary.plot(ax=ax, color="#7fa9c4", lw=0.35, zorder=4)  # margens do rio
    outras = dnit.loc[~sel]
    outras.plot(ax=ax, color=C["tinta2"], lw=0.6, zorder=5)
    gpd.GeoSeries([trecho.difference(RIO)], crs=CRS).plot(ax=ax, color=C["tinta2"], lw=0.6, zorder=5)
    gpd.GeoSeries([intl], crs=CRS).plot(ax=ax, color="white", lw=3.2, zorder=6)
    for g in getattr(intl, "geoms", [intl]):  # tracejado em tupla: o GeoPandas não aceita com MultiLineString
        ax.plot(*g.xy, color=COR_LIMITE, lw=1.6, ls=(0, (6, 2, 1.5, 2)), zorder=7)
    gpd.GeoSeries([ponte], crs=CRS).plot(ax=ax, color="white", lw=3.6, zorder=8)
    gpd.GeoSeries([ponte], crs=CRS).plot(ax=ax, color=C["tinta"], lw=2.0, zorder=9)
    if fim is not None:  # fim da linha na base: traço perpendicular curto
        n = np.array([-v[1], v[0]]) * 140
        ax.plot([fim.x - n[0], fim.x + n[0]], [fim.y - n[1], fim.y + n[1]], color=C["tinta"], lw=1.4, zorder=9,
                solid_capstyle="butt")
        ax.annotate("Ponte Internacional\n(a linha do DNIT termina no limite)", (fim.x, fim.y),
                    xytext=(fim.x + 5200, fim.y + 1500), fontsize=E.TAM_TEXTO - 1, color=C["tinta"], ha="center",
                    zorder=12, path_effects=_halo(), arrowprops=dict(arrowstyle="-", color=C["tinta"], lw=0.5))

    ax.set_xlim(qx0, qx1)
    ax.set_ylim(qy0, qy1)
    for (_, _, x, y), nome, dx, dy in ((cidade, a.nome_cidade, 3400, -3300), (vizinha, a.nome_vizinha, -1800, 1700)):
        ax.annotate(nome, (x, y), xytext=(x + dx, y + dy), fontsize=E.TAM_TEXTO, fontweight="bold", color=C["tinta"],
                    ha="center", zorder=12, path_effects=_halo(2.2),
                    arrowprops=dict(arrowstyle="-", color=C["tinta"], lw=0.5))
    ax.text(0.97, 0.06, "BRASIL", transform=ax.transAxes, ha="right", fontsize=E.TAM_TEXTO - 0.5, color=C["tinta2"],
            fontweight="bold", zorder=12, path_effects=_halo())
    ax.text(0.03, 0.94, a.pais_vizinho, transform=ax.transAxes, ha="left", va="top", fontsize=E.TAM_TEXTO - 0.5,
            color=C["tinta2"], fontweight="bold", zorder=12, path_effects=_halo())
    # rótulo do rio no meio do canal, alinhado ao limite
    meio = intl.intersection(box(qx0, qy0, qx1, qy1))
    meio = linemerge(meio) if meio.geom_type == "MultiLineString" else meio
    lin = max(getattr(meio, "geoms", [meio]), key=lambda g: g.length)
    p0, p1 = lin.interpolate(0.18, normalized=True), lin.interpolate(0.26, normalized=True)
    ang = np.degrees(np.arctan2(p1.y - p0.y, p1.x - p0.x))
    ang = ang - 180 if ang > 90 else ang + 180 if ang < -90 else ang
    ax.text(p0.x, p0.y, "rio Uruguai", rotation=ang, rotation_mode="anchor", ha="center", va="center",
            fontsize=E.TAM_TEXTO - 0.5, color=C["hidronimo"], zorder=12, path_effects=_halo())

    # encarte: o município inteiro (contorno IBGE) e o quadro do mapa
    paises = gpd.read_file(V / "paises_natural-earth_v5_10m.gpkg").to_crs(CRS)
    ins = ax.inset_axes([0.0, 0.0, 0.25, 0.30])
    E.eixo_mapa(ins)
    ins.set_facecolor("#e9e7e1")
    paises.plot(ax=ins, color="#e9e7e1", edgecolor=C["contexto"], lw=0.4, zorder=1)
    mun.plot(ax=ins, color=TERRA, edgecolor=C["tinta"], lw=0.6, ls="--", zorder=2)
    gpd.GeoSeries([intl], crs=CRS).plot(ax=ins, color=COR_LIMITE, lw=0.9, zorder=3)
    ins.add_patch(Rectangle((qx0, qy0), qx1 - qx0, qy1 - qy0, fill=False, edgecolor=C["tinta"], lw=0.8, zorder=4))
    mx0, my0, mx1, my1 = mun.total_bounds
    pad = 0.08 * (mx1 - mx0)
    ins.set_xlim(mx0 - pad, mx1 + pad)
    ins.set_ylim(my0 - pad, my1 + pad)
    ins.text(0.5, 0.03, f"município de {a.nome_cidade}", transform=ins.transAxes, ha="center", va="bottom",
             fontsize=E.TAM_TEXTO - 2.5, color=C["tinta"], path_effects=_halo())

    leg = [Patch(facecolor=COR_CONSTRUIDO, alpha=0.8, label="superfície construída, mesmo método nos dois países\n"
                                                             "(GHSL 2018, 10 m; mais escuro = mais construído)"),
           Patch(facecolor=COR_MANCHA, alpha=0.38, edgecolor="#1f5c99", lw=0.5,
                 label="mancha de inundação do SGB, cumulativa\n"
                       f"(cotas de {E.milhar(cotas[0])} a {E.milhar(cotas[-1])} cm), como publicada"),
           Patch(facecolor=AGUA, edgecolor="#7fa9c4", lw=0.35, label="rio Uruguai (OSM)"),
           Line2D([], [], color=COR_LIMITE, lw=1.6, ls=(0, (6, 2, 1.5, 2)),
                  label="limite internacional\n(divisa municipal, malha do IBGE;\nno encarte, também com o Uruguai)"),
           Line2D([], [], color=C["tinta"], lw=2.0, label="Ponte Internacional (DNIT, SNV)"),
           Line2D([], [], color=C["tinta2"], lw=0.6, label="rodovias federais (DNIT, SNV)"),
           Patch(facecolor=TERRA, edgecolor=C["tinta"], ls="--", lw=0.6, label="contorno do município (encarte)")]
    fig.legend(handles=leg, loc="outside right center", fontsize=E.TAM_TEXTO - 1.5, alignment="left",
               handlelength=2.4, labelspacing=0.9)
    E.barra_escala(ax, 2, pos=(0.50, 0.04))
    E.seta_norte(ax, pos=(0.96, 0.90))
    # lote 142: na final, o texto da projeção sai da borda do quadro (encostava e era cortado) e ganha
    # halo branco por cima do rio e do limite; o rascunho conferido no lote 140 fica como estava
    E.nota_crs(ax, pos=(0.99, 0.985) if rascunho else POS_CRS_FINAL)
    ax.texts[-1].set_va("top")
    if not rascunho:
        import matplotlib.patheffects as pe
        ax.texts[-1].set_path_effects([pe.withStroke(linewidth=2.0, foreground="white")])
    E.rodape(fig, "Fonte: JRC/Comissão Europeia, GHSL GHS-BUILT-S R2023A (2018); SGB, manchas de inundação; "
                  "IBGE, malha municipal;\nDNIT, SNV 202607A; © OpenStreetMap (ODbL); Natural Earth (encarte)."
                  + (" Rascunho, lote 140." if rascunho else ""))

    fora_limite = mancha.difference(M)
    meta = {
        "script": "scripts/figuras_livro/fig_14_1_duas_cidades_rascunho.py", "lote": "140",
        "figura": "14.1",
        "capitulo": "14 — As duas cidades (Parte V)",
        "status": ("rascunho conferido no mapa pelo responsável em 01/12/2026; congelado em 01/12/2026 como "
                   "fig_14-1_duas-cidades (PNG e PDF em 10_figuras_livro, figura 14.1); este arquivo é o rascunho, não o congelado"),  # lote 141
        "projecao": CRS, "codigo_ibge": cod, "sem_ponto_de_endereco": True,
        "tamanho_cm": [E.LARGURA_CM, 12.0], "dpi": E.DPI,
        "quadro_m": [round(v, 1) for v in (qx0, qy0, qx1, qy1)],
        "camadas": {
            "area_urbana": {
                "arquivo": str(arq_ghsl.relative_to(RAIZ)), "fonte": meta_ghsl["fonte"],
                "produto": meta_ghsl["produto"], "versao": meta_ghsl["versao"], "ano": meta_ghsl["epoca"],
                "resolucao": "10 m", "licenca": meta_ghsl["licenca"],
                "tratamento": "Mollweide → EPSG:31981 a 10 m pela média; densidade contínua (fração construída), "
                              "sem limiar; o mesmo tratamento nos dois países"},
            "mancha_sgb": {
                "arquivo": str(arq_sgb.relative_to(RAIZ)), "cotas_cm": cotas,
                "tratamento": "união das cotas (cumulativa), sem recorte e sem extensão",
                "area_km2": round(mancha.area / 1e6, 2),
                "alem_do_limite_internacional_km2": round(fora_limite.area / 1e6, 2),
                "alem_do_limite_fora_do_leito_osm_km2": round(fora_limite.difference(RIO).area / 1e6, 2),
                "nota": ("a mancha publicada NÃO termina no limite internacional: cobre o leito inteiro do rio e uma "
                         "faixa da margem argentina, cortada em linhas retas nas pontas (provável borda da área modelada; a confirmar no relatório do SGB)")},
            "rio": {"arquivo": str(arq_agua.relative_to(RAIZ)),
                    "selecao": "água 'river' do OSM que toca o limite internacional"},
            "limite_internacional": {
                "arquivo": "config/area_estudo.geojson e " + str(arq_mus.relative_to(RAIZ)),
                "regra": "divisa municipal (IBGE) menos o trecho comum com municípios brasileiros (folga de 50 m)",
                "comprimento_total_km": round(intl.length / 1000, 1)},
            "ponte": {
                "arquivo": str(arq_dnit.relative_to(RAIZ)),
                "trechos_snv": sorted(dnit.loc[sel, "vl_codigo"].tolist()),
                "destino_no_snv": sorted(set(dnit.loc[sel, "ds_local_f"])),
                "travessia_completa": False,
                "comprimento_sobre_o_rio_m": round(ponte_m, 0),
                "distancia_fim_ao_limite_m": round(dist_fim_limite, 1) if dist_fim_limite is not None else None,
                "agua_restante_ate_a_margem_oposta_m": round(falta_m, 0),
                "nota": ("a base do SNV termina no limite internacional, no meio do rio; o vão do lado argentino não "
                         "está na fonte e não foi desenhado (a linha não foi prolongada)")},
            "contorno_municipio": {"arquivo": "config/area_estudo.geojson", "onde": "encarte de localização"},
        },
        "fonte": ("JRC/Comissão Europeia, GHSL GHS-BUILT-S R2023A, época 2018, 10 m (CC BY 4.0); SGB, manchas de "
                  "inundação de Uruguaiana por cota; IBGE, malha municipal; DNIT, SNV 202607A; © colaboradores do "
                  "OpenStreetMap (ODbL); Natural Earth (encarte)"),
        "_entradas": [arq_ghsl, arq_sgb, arq_agua, arq_mus, arq_dnit, V / "paises_natural-earth_v5_10m.gpkg"],
    }
    return fig, meta


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--nome-cidade", default="Uruguaiana")
    ap.add_argument("--nome-vizinha", default="Paso de los Libres")
    ap.add_argument("--pais-vizinho", default="ARGENTINA")
    a = ap.parse_args(argv)
    fig, meta = desenhar(a.codigo_ibge, a.nome_cidade, a.nome_vizinha, a.pais_vizinho, rascunho=True)
    meta.pop("_entradas")
    saida = P / "rascunhos" / "fig_14-1_rascunho.png"
    saida.parent.mkdir(parents=True, exist_ok=True)
    r = conferencia.gravar_produto(saida, lambda p: fig.savefig(p, format="png", dpi=E.DPI), meta)
    print(saida, r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
