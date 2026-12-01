"""
Figura RASCUNHO da Parte V (lote 139): a bacia do rio Uruguai nos três países, com os
limites nacionais, Uruguaiana marcada e a área a montante da régua 77150000 destacada.

Figura 13.1 (fig_13-1_rascunho.png; lote 140: numeração da Parte V decidida, 13 = "A bacia
que não para na fronteira"; antes fig_pv-1_rascunho.png). Rascunho para conferência no mapa: não é congelado, não entra na
lista de figuras do livro. Sem ponto de endereço: só o contorno do município (Censo 2022)
e a estação fluviométrica.

Entrada: data/processed/bacia_uruguai_tres_paises.gpkg (scripts/processamento/bacia_uruguai_tres_paises.py),
Natural Earth (países e localidades) e a malha do Censo 2022.
Saída:   data/processed/rascunhos/fig_13-1_rascunho.png (+ .json com status de rascunho)

Projeção do mapa: ESRI:102033 (Albers equivalente da América do Sul), a mesma das áreas.

Uso:
  python scripts/processamento/bacia_uruguai_figura_rascunho.py --codigo-ibge 4322400 --estacao 77150000
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))
import conferencia  # noqa: E402
from recorte_municipio import carregar_municipio_censo2022  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
V = RAIZ / "data" / "raw" / "vetor"
P = RAIZ / "data" / "processed"
CRS = "ESRI:102033"
CIDADES = {"Porto Alegre": (4, 3), "Florianópolis": (-40, 6), "Salto": (5, -8), "Concordia": (-48, 3)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--estacao", default="77150000")
    a = ap.parse_args(argv)
    gp = P / "bacia_uruguai_tres_paises.gpkg"
    med = json.loads((P / "bacia_uruguai_tres_paises_medicoes.json").read_text(encoding="utf-8"))
    bacia = gpd.read_file(gp, layer="bacia").to_crs(CRS)
    mont = gpd.read_file(gp, layer=f"montante_{a.estacao}").to_crs(CRS)
    est = gpd.read_file(gp, layer="estacao").to_crs(CRS)
    paises = gpd.read_file(V / "paises_natural-earth_v5_10m.gpkg").to_crs(CRS)
    cid = gpd.read_file(V / "localidades_natural-earth_v5_10m.gpkg")
    cid = cid[cid["NAME"].isin(list(CIDADES))].to_crs(CRS)
    mun = carregar_municipio_censo2022(a.codigo_ibge).to_crs(CRS)

    fig, ax = plt.subplots(figsize=(7.5, 8.5), dpi=200)
    x0, y0, x1, y1 = bacia.total_bounds
    mx, my = (x1 - x0) * 0.12, (y1 - y0) * 0.08
    paises.plot(ax=ax, color="#f2efe9", edgecolor="#7a7a7a", linewidth=0.6, zorder=1)
    bacia.plot(ax=ax, color="#cfe3f2", edgecolor="#1f5f8b", linewidth=0.9, zorder=2)
    mont.plot(ax=ax, color="#5b9bd5", alpha=0.85, edgecolor="#1f4e79", linewidth=0.6, zorder=3)
    paises.boundary.plot(ax=ax, color="#4d4d4d", linewidth=0.7, linestyle="--", zorder=4)
    mun.plot(ax=ax, facecolor="none", edgecolor="#c0392b", linewidth=1.2, zorder=5)
    est.plot(ax=ax, marker="^", color="#c0392b", markersize=40, zorder=6)
    c = mun.geometry.iloc[0].centroid
    ax.annotate("Uruguaiana", (c.x, c.y), xytext=(-75, -30), textcoords="offset points", fontsize=9,
                color="#c0392b", fontweight="bold", arrowprops=dict(arrowstyle="-", color="#c0392b", lw=0.8))
    for r in cid.itertuples():
        ax.plot(r.geometry.x, r.geometry.y, "o", color="#333333", markersize=2.5, zorder=6)
        ax.annotate(r.NAME, (r.geometry.x, r.geometry.y), xytext=CIDADES[r.NAME], textcoords="offset points", fontsize=7,
                    color="#333333")
    for nome, lon, lat in (("BRASIL", -52.5, -27.6), ("ARGENTINA", -59.3, -29.6), ("URUGUAI", -56.0, -32.9)):
        p = gpd.GeoSeries.from_xy([lon], [lat], crs="EPSG:4326").to_crs(CRS).iloc[0]
        ax.text(p.x, p.y, nome, fontsize=9, color="#555555", ha="center", style="italic", zorder=7)
    ax.set_xlim(x0 - mx, x1 + mx)
    ax.set_ylim(y0 - my, y1 + my)
    ax.set_axis_off()
    def br(v: float, casas: int = 0) -> str:  # número no padrão brasileiro
        return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")

    b = med["passo1_bacia"]["area_km2"]
    m = med["passo2_montante"]
    leg = [Patch(facecolor="#cfe3f2", edgecolor="#1f5f8b", label=f"bacia do rio Uruguai ({br(b)} km²)"),
           Patch(facecolor="#5b9bd5", edgecolor="#1f4e79",
                 label=f"a montante da régua {a.estacao} ({br(m['area_km2'])} km², "
                       f"{br(m['proporcao_da_bacia_pct'], 1)} %)"),
           Line2D([], [], color="#4d4d4d", linestyle="--", label="limites nacionais (Natural Earth 10 m)"),
           Line2D([], [], color="#c0392b", lw=1.2, label="município de Uruguaiana (IBGE, Censo 2022)"),
           Line2D([], [], marker="^", color="#c0392b", lw=0, label=f"estação fluviométrica {a.estacao} (ANA)")]
    ax.legend(handles=leg, loc="lower right", fontsize=7, frameon=True)
    ax.set_title("RASCUNHO — bacia do rio Uruguai nos três países", fontsize=10)
    ax.text(0.0, -0.02, "Fontes: HydroBASINS v1c (Lehner & Grill 2013); Natural Earth; IBGE; ANA. "
                         "Albers equivalente (ESRI:102033). Rascunho para conferência, lote 139.", fontsize=6,
            transform=ax.transAxes, va="top")

    saida = P / "rascunhos" / "fig_13-1_rascunho.png"
    saida.parent.mkdir(parents=True, exist_ok=True)
    r = conferencia.gravar_produto(saida, lambda p: fig.savefig(p, format="png", bbox_inches="tight"), {
        "script": "scripts/processamento/bacia_uruguai_figura_rascunho.py", "lote": "139",
        "status": ("rascunho conferido no mapa pelo responsável em 01/12/2026; congelado em 01/12/2026 como "
                   "fig_13-1_bacia-uruguai-tres-paises (PNG e PDF em 10_figuras_livro, figura 13.1); este arquivo é o rascunho, não o congelado"),  # lote 141
        "figura": "13.1",
        "nome_anterior": "fig_pv-1_rascunho (lote 139; renomeado no lote 140, numeração da Parte V decidida)",
        "projecao": CRS, "entrada": str(gp.relative_to(RAIZ)),
        "sem_ponto_de_endereco": True})
    print(saida, r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
