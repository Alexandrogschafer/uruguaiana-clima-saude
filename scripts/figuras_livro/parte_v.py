"""
Figuras da Parte V do livro (lote 141): 13.1 e 14.1, no padrão de estilo.py.

Cada função devolve (fig, meta), como em mapas_livro.py, e figuras_livro.py as registra (FIGURAS): PNG a 300 dpi e PDF
pela mesma figura e pelo mesmo processo (estilo.salvar), .json irmão com o `registro` e linha no CSV de controle.

- 13.1 — a bacia do rio Uruguai nos três países. Mesmas camadas, cores, extensão e legenda do rascunho conferido
  (scripts/processamento/bacia_uruguai_figura_rascunho.py, lote 139); muda só o que o padrão do livro pede: 16 x 15 cm,
  300 dpi, fonte dos painéis, sem título dentro da imagem, fonte no rodapé, escala e norte. Projeção ESRI:102033
  (Albers equivalente da América do Sul), a mesma das áreas medidas.
- 14.1 — as duas cidades. Desenhada pela MESMA função do rascunho conferido
  (fig_14_1_duas_cidades_rascunho.desenhar); a final só não leva "Rascunho, lote 140." no rodapé. EPSG:31981.

Conferência no mapa pelo responsável em 2026-12-01 (lote 141), registrada no .json de cada figura.
Nenhum ponto de endereço.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import geopandas as gpd
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))
import estilo as E  # noqa: E402
import fig_14_1_duas_cidades_rascunho as F14  # noqa: E402
from recorte_municipio import carregar_area_estudo, carregar_municipio_censo2022  # noqa: E402

RAIZ = E.RAIZ
V = RAIZ / "data" / "raw" / "vetor"
P = RAIZ / "data" / "processed"
C = E.CORES

DATA_CONFERENCIA = "2026-12-01"
CONFERENCIA = {"conferido_por_responsavel": True, "data_conferencia": DATA_CONFERENCIA, "meio": "mapa",
               "nota_conferencia": "o responsável conferiu a figura no mapa em 01/12/2026 e aprovou; liberada para "
                                   "congelamento (lote 141)"}


# lote 142: três ajustes de desenho pedidos depois do congelamento do lote 141 (só legenda e texto da projeção;
# camadas, cores, extensão e números iguais). O sha256 congelado no lote 141 fica registrado no .json.
AJUSTES_142 = {
    "13.1": {"lote": "142", "data": "2026-12-01",
             "mudancas": ["legenda: 'limites nacionais (Natural Earth 10 m)' passou a 'limites nacionais "
                          "(Natural Earth 1:10 milhões)' (10 m lia-se como resolução de 10 metros)",
                          "legenda: o símbolo dos limites nacionais passou de tracejado a linha contínua, como "
                          "eles saem no mapa",
                          "texto da projeção afastado da borda direita do quadro (encostava e era cortado), com "
                          "halo branco por cima da costa"],
             "sha256_lote141": {
                 "fig_13-1_bacia-uruguai-tres-paises.png": "2e825346024f98364d09bde7cce2e9c0a0a31e02e65b6cc9c5873cefd5ea0d29",
                 "fig_13-1_bacia-uruguai-tres-paises.pdf": "96af3a1f3e9b5f0f8cbf330aef8d6986f6590954a0837cb00acb3ea7347f807e"}},
    "14.1": {"lote": "142", "data": "2026-12-01",
             "mudancas": ["texto da projeção afastado da borda superior direita do quadro (encostava e era "
                          "cortado), com halo branco por cima do rio e do limite"],
             "sha256_lote141": {
                 "fig_14-1_duas-cidades.png": "3fb4a3cabb0dea983fe44cc07a24b3042dfb09faef344db01cf66cd32271effc",
                 "fig_14-1_duas-cidades.pdf": "57184538d1534e03d604411d79c637a7d1a87563b9a92ddf01294fc71a97846b"}},
}


def _rel(p: Path) -> str:
    return str(Path(p).resolve().relative_to(RAIZ))


def _halo(w=1.6):
    import matplotlib.patheffects as pe
    return [pe.withStroke(linewidth=w, foreground="white")]


def _br(v: float, casas: int = 0) -> str:
    return E.num(v, casas)


# ---------------------------------------------------------------- 13.1 a bacia nos três países
CRS_13 = "ESRI:102033"
CIDADES_13 = {"Porto Alegre": (4, 3), "Florianópolis": (-44, 6), "Salto": (5, -8), "Concordia": (-42, 3)}


def fig_13_1(saida, estacao: str = "77150000"):
    cod = str(carregar_area_estudo()["codarea"].iloc[0])
    gp = P / "bacia_uruguai_tres_paises.gpkg"
    arq_med = P / "bacia_uruguai_tres_paises_medicoes.json"
    arq_pa = V / "paises_natural-earth_v5_10m.gpkg"
    arq_lo = V / "localidades_natural-earth_v5_10m.gpkg"
    med = json.loads(arq_med.read_text(encoding="utf-8"))
    bacia = gpd.read_file(gp, layer="bacia").to_crs(CRS_13)
    mont = gpd.read_file(gp, layer=f"montante_{estacao}").to_crs(CRS_13)
    est = gpd.read_file(gp, layer="estacao").to_crs(CRS_13)
    paises = gpd.read_file(arq_pa).to_crs(CRS_13)
    cid = gpd.read_file(arq_lo)
    cid = cid[cid["NAME"].isin(list(CIDADES_13))].to_crs(CRS_13)
    mun = carregar_municipio_censo2022(cod).to_crs(CRS_13)

    fig, ax = E.nova_figura(15)
    E.eixo_mapa(ax)
    x0, y0, x1, y1 = bacia.total_bounds
    mx, my = (x1 - x0) * 0.12, (y1 - y0) * 0.06
    paises.plot(ax=ax, color="#f2efe9", edgecolor="#7a7a7a", linewidth=0.5, zorder=1)
    bacia.plot(ax=ax, color="#cfe3f2", edgecolor="#1f5f8b", linewidth=0.8, zorder=2)
    mont.plot(ax=ax, color="#5b9bd5", alpha=0.85, edgecolor="#1f4e79", linewidth=0.5, zorder=3)
    paises.boundary.plot(ax=ax, color="#4d4d4d", linewidth=0.6, linestyle="--", zorder=4)
    mun.plot(ax=ax, facecolor="none", edgecolor="#c0392b", linewidth=1.0, zorder=5)
    est.plot(ax=ax, marker="^", color="#c0392b", markersize=26, zorder=6)
    c = mun.geometry.iloc[0].centroid
    ax.annotate("Uruguaiana", (c.x, c.y), xytext=(-62, -26), textcoords="offset points", fontsize=E.TAM_TEXTO,
                color="#c0392b", fontweight="bold", zorder=8, path_effects=_halo(),
                arrowprops=dict(arrowstyle="-", color="#c0392b", lw=0.7))
    for r in cid.itertuples():
        ax.plot(r.geometry.x, r.geometry.y, "o", color=C["tinta"], markersize=2.2, zorder=6)
        ax.annotate(r.NAME, (r.geometry.x, r.geometry.y), xytext=CIDADES_13[r.NAME], textcoords="offset points",
                    fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"], zorder=7, path_effects=_halo())
    for nome, lon, lat in (("BRASIL", -52.5, -27.6), ("ARGENTINA", -59.3, -29.6), ("URUGUAI", -56.0, -32.9)):
        p = gpd.GeoSeries.from_xy([lon], [lat], crs="EPSG:4326").to_crs(CRS_13).iloc[0]
        ax.text(p.x, p.y, nome, fontsize=E.TAM_TEXTO - 0.5, color=C["tinta2"], fontweight="bold", ha="center",
                zorder=7, path_effects=_halo())
    ax.set_xlim(x0 - mx, x1 + mx)
    ax.set_ylim(y0 - my, y1 + my)

    b = med["passo1_bacia"]["area_km2"]
    m = med["passo2_montante"]
    leg = [Patch(facecolor="#cfe3f2", edgecolor="#1f5f8b", label=f"bacia do rio Uruguai ({_br(b)} km²)"),
           Patch(facecolor="#5b9bd5", edgecolor="#1f4e79",
                 label=f"a montante da régua {estacao} ({_br(m['area_km2'])} km², "
                       f"{_br(m['proporcao_da_bacia_pct'], 1)} %)"),
           # lote 142: no mapa conferido os limites saem como linha cinza contínua (o tracejado não se vê na
           # escala da figura); a legenda passa a mostrar o que o mapa mostra. "10 m" virou 1:10 milhões
           Line2D([], [], color="#4d4d4d", lw=0.6, label="limites nacionais (Natural Earth 1:10 milhões)"),
           Line2D([], [], color="#c0392b", lw=1.0, label="município de Uruguaiana (IBGE, Censo 2022)"),
           Line2D([], [], marker="^", color="#c0392b", lw=0, label=f"estação fluviométrica {estacao} (ANA)")]
    ax.legend(handles=leg, loc="lower right", fontsize=E.TAM_TEXTO - 1.5, frameon=True, facecolor="white",
              edgecolor="none", framealpha=0.92).set_zorder(30)
    E.barra_escala(ax, 200, pos=(0.70, 0.19))  # sobre o oceano, acima da legenda: fora das linhas
    E.seta_norte(ax, pos=(0.95, 0.92))
    # lote 142: afastado da borda direita (encostava no quadro e era cortado), com halo sobre a costa
    ax.text(0.955, 0.972, "Albers equivalente da América do Sul (ESRI:102033)", transform=ax.transAxes, ha="right",
            va="top", fontsize=E.TAM_TEXTO - 2.5, color=C["tinta2"], zorder=20, path_effects=_halo(2.0))
    E.rodape(fig, "Fonte: HydroSHEDS, HydroBASINS v1c (Lehner & Grill, 2013); Natural Earth 1:10m v5; "
                  "IBGE, malha do Censo 2022; ANA, estação 77150000.")
    registro = {
        "figura": "13.1",
        "capitulo": "13 — A bacia que não para na fronteira (Parte V)",
        "titulo_curto": "a bacia do rio Uruguai nos três países",
        "script": "scripts/figuras_livro/parte_v.py", "funcao": "fig_13_1",
        "altura_cm": "15,0",
        "projecao": f"{CRS_13} (South America Albers Equal Area Conic), para todas as camadas",
        "camadas": {
            "bacia_e_montante": {"arquivo": _rel(gp), "fonte": "HydroSHEDS — HydroBASINS v1c (Lehner & Grill 2013), "
                                 "catálogo do Google Earth Engine (WWF/HydroSHEDS/v1/Basins/hybas_4 e hybas_12)",
                                 "versao": "v1c", "projecao": CRS_13,
                                 "areas": {"bacia_km2": b, "montante_km2": m["area_km2"],
                                           "montante_pct": m["proporcao_da_bacia_pct"]},
                                 "nota": "produto do lote 139 (status de rascunho no próprio .json)"},
            "limites_nacionais": {"arquivo": _rel(arq_pa), "fonte": "Natural Earth 1:10m v5 (admin 0 countries)",
                                  "versao": "v5", "projecao": CRS_13},
            "localidades": {"arquivo": _rel(arq_lo), "fonte": "Natural Earth 1:10m v5 (populated places)",
                            "versao": "v5", "projecao": CRS_13},
            "municipio": {"fonte": "IBGE, malha de setores do Censo 2022 dissolvida pelo município "
                                   "(scripts/utils/recorte_municipio.py)", "ano": "2022", "projecao": CRS_13},
            "estacao": {"fonte": f"ANA, estação fluviométrica {estacao} (coordenadas do inventário)",
                        "projecao": CRS_13},
        },
        "fonte_a_citar": "HydroSHEDS, HydroBASINS v1c (Lehner & Grill 2013); Natural Earth 1:10m v5 (domínio público); "
                         "IBGE, malha do Censo 2022; ANA, estação fluviométrica 77150000",
        "conferencia": CONFERENCIA,
        "rascunho_conferido": "data/processed/rascunhos/fig_13-1_rascunho.png (lote 139; renomeado no lote 140)",
        "mudancas_em_relacao_ao_rascunho": "só o padrão do livro: 16 x 15 cm a 300 dpi, fonte dos painéis, sem título "
                                           "'RASCUNHO', fonte no rodapé, barra de escala e norte; camadas, cores, "
                                           "extensão e números da legenda iguais",
        "ajustes_depois_da_conferencia": AJUSTES_142["13.1"],
        "sem_ponto_de_endereco": True,
    }
    return fig, {"produto": [gp, arq_med, arq_pa, arq_lo],
                 "fonte": registro["fonte_a_citar"], "ativos": "sem ativo do registro (Parte V, lote 141)",
                 "registro": registro}


# ---------------------------------------------------------------- 14.1 as duas cidades
def fig_14_1(saida):
    cod = str(carregar_area_estudo()["codarea"].iloc[0])
    fig, meta = F14.desenhar(cod, rascunho=False)
    entradas = meta.pop("_entradas")
    cam = meta["camadas"]
    ghsl = cam["area_urbana"]
    for k in cam:
        cam[k]["projecao_no_desenho"] = F14.CRS
    ghsl["projecao_da_fonte"] = "Mollweide (ESRI:54009), grade nativa; reprojetada pela média para EPSG:31981"
    cam["mancha_sgb"]["fonte"] = "SGB — Serviço Geológico do Brasil, manchas de inundação de Uruguaiana por cota"
    cam["rio"]["fonte"] = "© colaboradores do OpenStreetMap (ODbL)"
    cam["limite_internacional"]["fonte"] = "IBGE, API de Malhas Territoriais (malha municipal)"
    cam["ponte"]["fonte"] = "DNIT, Sistema Nacional de Viação, SNV 202607A"
    cam["contorno_municipio"]["fonte"] = "IBGE, API de Malhas Territoriais (config/area_estudo.geojson)"
    cam["encarte_paises"] = {"arquivo": "data/raw/vetor/paises_natural-earth_v5_10m.gpkg",
                             "fonte": "Natural Earth 1:10m v5", "versao": "v5", "projecao_no_desenho": F14.CRS}
    mancha = cam["mancha_sgb"]
    registro = {
        "figura": "14.1",
        "capitulo": "14 — As duas cidades (Parte V)",
        "titulo_curto": "as duas cidades",
        "script": "scripts/figuras_livro/parte_v.py", "funcao": "fig_14_1",
        "desenho": "scripts/figuras_livro/fig_14_1_duas_cidades_rascunho.py, função desenhar (a mesma do rascunho)",
        "altura_cm": "12,0",
        "projecao": f"{F14.CRS} (SIRGAS 2000 / UTM 21S), para todas as camadas no desenho",
        "codigo_ibge": cod,
        "quadro_m": meta["quadro_m"],
        "camadas": cam,
        "travessia_completa": False,
        "nota_travessia": (f"a linha do DNIT (SNV 202607A) termina a {E.num(cam['ponte']['distancia_fim_ao_limite_m'], 0)} "
                           "m do limite internacional, no meio do rio; o vão do lado argentino não está na fonte e não "
                           "foi desenhado"),
        "nota_mancha_sgb": (f"a mancha cumulativa do SGB cruza o limite internacional em "
                            f"{E.num(mancha['alem_do_limite_internacional_km2'], 2)} km², dos quais "
                            f"{E.num(mancha['alem_do_limite_fora_do_leito_osm_km2'], 2)} km² em terra argentina (fora "
                            "do leito do rio no OSM); a borda reta junto a Paso de los Libres é provavelmente o fim da "
                            "área modelada, ainda não confirmado no relatório técnico do SGB"),
        "fonte_a_citar": ("JRC/Comissão Europeia, GHSL GHS-BUILT-S R2023A, época 2018, 10 m (CC BY 4.0); SGB, manchas "
                          "de inundação de Uruguaiana por cota; IBGE, malha municipal; DNIT, SNV 202607A; © "
                          "colaboradores do OpenStreetMap (ODbL); Natural Earth 1:10m v5 (encarte)"),
        "conferencia": CONFERENCIA,
        "rascunho_conferido": "data/processed/rascunhos/fig_14-1_rascunho.png (lote 140)",
        "mudancas_em_relacao_ao_rascunho": "só o rodapé: sai 'Rascunho, lote 140.'",
        "ajustes_depois_da_conferencia": AJUSTES_142["14.1"],
        "sem_ponto_de_endereco": True,
    }
    return fig, {"produto": entradas, "fonte": registro["fonte_a_citar"],
                 "ativos": "sem ativo do registro (Parte V, lote 141)", "registro": registro}
