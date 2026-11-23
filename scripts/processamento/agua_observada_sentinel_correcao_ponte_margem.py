"""
Correção de duas fontes de área indevida na "inundação em terra" vista por satélite
(rodada A33): a ponte internacional e a margem do rio entre o leito de referência e
a barranca cheia.

Parte dos polígonos já gravados pelas três rodadas da série (área urbana 2017–2024,
cheias novas 2016–2026 e cheia de outubro de 2026), sem reclassificar nenhuma cena:
mesma grade de 10 m, mesmo domínio (janela urbana do SGB ∩ lado brasileiro), mesmo
leito de referência comum. A série antiga não é alterada; a corrigida vai para uma
pasta própria, ao lado, para comparação.

  M  máscaras, na grade de 10 m:
       ponte  = eixo da Ponte Internacional Getúlio Vargas–Agustín P. Justo
                (OSM: pista 296067124 e 25678410, ferrovia 87420613) ± --meia-largura-ponte-m;
                a meia-largura vem do perfil da frequência de "inundação em terra" em
                função da distância ao eixo (o sinal some a 50 m)
       aterro = acessos rodoviário (highway=trunk) e ferroviário (railway=*) a até
                --alcance-aterro-m da cabeceira brasileira ± --meia-largura-aterro-m
       margem do rio em barranca cheia = polígono do rio Uruguai no OSM
                (relação 1101792, water=river) alargado em --folga-margem-m (15 m,
                rodada A35: absorve a imprecisão do traçado, que deixava uma franja de
                1 a 3 pixels no "resto") menos o leito de referência; conferido contra
                a água das cenas de radar com o rio entre a cota de alerta (750 cm) e a
                de inundação (850 cm) do SAH Uruguai (SGB 2023)
       ligação no domínio (rodada A35): a água só conta como ligada ao rio se tocar o
                leito dentro do domínio. Na cena de 29/07/2026 um grupo de 0,80 km²
                se ligava por uma linha de pixels na borda da grade, fora do domínio,
                a uma lagoa do leito de referência, e não ao rio
  C1 por cena: a inundação em terra gravada, partida em sem ligação no domínio, ponte,
     aterro, margem do rio e o resto (as cinco somam a área gravada); o efeito da folga
     da margem; a área que perderia a ligação com o leito se a ponte saísse; a área dos
     polígonos gravados fora do domínio (lado argentino)
  C2 resumo por sensor: mediana e máximo da ponte+aterro e da margem (km² e %)
  C3 curva nível × área (regressão isotônica, a mesma das rodadas anteriores) nas três
     versões: original, sem ponte, sem ponte e sem margem
  C4 nível equivalente de cada mancha do SGB nas três versões (a mancha também perde a
     ponte e a margem nas versões corrigidas, para comparar igual com igual)
  G  série corrigida: duas camadas (sem ponte; sem ponte e sem margem), recortadas ao
     domínio, uma linha por cena

Uso:
    python scripts/processamento/agua_observada_sentinel_correcao_ponte_margem.py \\
        --figuras /caminho/fora/do/repositorio
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from rasterio import features  # noqa: E402
from rasterio.transform import from_origin  # noqa: E402
from scipy import ndimage  # noqa: E402
from shapely.geometry import Point  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agua_observada_sentinel as ao  # noqa: E402
import agua_observada_sentinel_area_urbana as au  # noqa: E402
import agua_observada_sentinel_cheia_2026_10 as ch  # noqa: E402
import agua_observada_sentinel_cheias_novas as cn  # noqa: E402
import agua_observada_sentinel_curva_nivel_area as cna  # noqa: E402
import dinamica_populacional_comum as c  # noqa: E402
import exposicao_inundacao_cenarios as ec  # noqa: E402
import exposicao_inundacao_enderecos as ee  # noqa: E402

logger = logging.getLogger(__name__)

SCRIPT = "scripts/processamento/agua_observada_sentinel_correcao_ponte_margem.py"
MOTIVO = "rodadas A33 e A35: tirar da inundação em terra a ponte internacional, a margem do rio e a água sem ligação no domínio"
PROC = c.RAIZ / "data" / "processed" / "agua_observada_sentinel_corrigida"
RES, RADAR, OPTICO = au.RES, au.RADAR, au.OPTICO
PX_KM2 = RES * RES / 1e6

# as três rodadas da série e os seus polígonos (sensor, arquivo)
SERIES = {
    "area_urbana_2017_2024": [(RADAR, au.PROC / "agua-observada-area-urbana_sentinel1-rtc_2017-2024_10m.gpkg"),
                              (OPTICO, au.PROC / "agua-observada-area-urbana_sentinel2-l2a_2017-2024_10m.gpkg")],
    "cheias_novas_2016_2026": [(RADAR, cn.PROC / "agua-observada-cenas-novas_sentinel1-rtc_2016-2026_10m.gpkg"),
                               (OPTICO, cn.PROC / "agua-observada-cenas-novas_sentinel2-l2a_2016-2026_10m.gpkg")],
    "cheia_2026_10": [(RADAR, ch.PROC / "agua-observada-cenas-da-cheia_sentinel1-rtc_2026-09-2026-10_10m.gpkg")],
}
ARQ_REF = au.PROC / "referencia-por-orbita_sentinel1-rtc_2017-2024_10m.gpkg"
ARQ_URBANO = au.PROC / "area-urbana_sgb_2023_retangulo.gpkg"
ARQ_OSM = c.RAW / "osm_levantamento" / "osm_completo_2026-10-21.gpkg"
ARQ_HIDRO = c.RAW / "vetor" / "hidrografia-area-agua_osm_atual_vetorial.gpkg"
ARQ_C4_GRAVADO = ch.PROC / "curva-nivel-x-area-antes-e-depois_sentinel-ana_2016-2026_ponto.csv"
ARQ_EQ_GRAVADO = ch.PROC / "nivel-equivalente-das-manchas-antes-e-depois_sentinel-sgb_2016-2026_cota.csv"
COTA_ALERTA_CM, COTA_INUNDACAO_CM = 750.0, 850.0  # SGB, SAH Uruguai 2023, tabela 2 (Uruguaiana)
VERSOES = {"original": "inundação em terra como gravada", "sem_ponte": "sem a ponte e o aterro (e sem a água sem ligação no domínio)",
           "sem_ponte_e_margem": "sem a ponte, o aterro e a margem do rio (e sem a água sem ligação no domínio): a versão do livro"}

FONTES = ["Microsoft Planetary Computer — coleções sentinel-1-rtc e sentinel-2-l2a (dados Copernicus Sentinel), via as rodadas anteriores da série",
          "OpenStreetMap — extrato regional do Geofabrik (Região Sul, 2026-10-20T20:23:47Z): ponte, acessos e rio (© contribuidores do OpenStreetMap, ODbL)",
          "SGB — manchas de inundação por cota, janela da área urbana e cotas de alerta e inundação do SAH Uruguai (2023)",
          "ANA — nível da régua das cenas (das rodadas anteriores)", "IBGE — limite municipal"]
LIMITACOES = ["a ponte e o aterro vêm do OSM: erro de posição de alguns metros, absorvido pela meia-largura",
              "a margem em barranca cheia é o polígono do rio no OSM (traçado sobre imagem de data e nível não informados); conferido contra o radar a 750–850 cm",
              "a partição é por máscara: a água que só se ligava ao leito pela ponte continua contada no resto (medida à parte, em desconectada_sem_ponte_km2)",
              "o leito de referência inclui lagoas e açudes do dia de rio baixo: a ligação ao leito não é ligação só ao rio (efeito medido na rodada A35, não aplicado)",
              "só a definição A1 (água ligada ao rio fora do leito) é corrigida; A2 não",
              "a mancha de 1.053 cm (extraída de figura, fora do repositório) não entra"]
AVISOS: list[str] = []
ARGS: argparse.Namespace


def rel(p: Path) -> str:
    return str(Path(p).relative_to(c.RAIZ))


def meta(caminho: Path, **kw) -> None:
    c.gravar_meta(caminho, crs=c.CRS_PADRAO, status=c.STATUS_CONFERENCIA, ligado_ao_portal=False, script=SCRIPT, motivo=MOTIVO, fontes=FONTES,
                  fora_do_git="data/processed/ é ignorado; produto derivado, para conferência", limitacoes=LIMITACOES, avisos=AVISOS or None,
                  argumentos={k: (str(v) if isinstance(v, Path) else v) for k, v in vars(ARGS).items() if k != "figuras"}, **kw)


def gravar(t: pd.DataFrame, nome: str, titulo: str, colunas: dict, nota: str = "", casas: dict | None = None, **kw) -> Path:
    """Tabela: .csv (sem arredondar) + .md (leitura) + .json com a descrição de cada coluna."""
    faltam = [x for x in t.columns if x not in colunas]
    if faltam:
        raise KeyError(f"{nome}: coluna sem descrição: {faltam}")
    casas = casas or {}
    arq = PROC / f"{nome}.csv"
    t.to_csv(arq, index=False)
    lin = [f"**{titulo}**", "", "| " + " | ".join(t.columns) + " |", "|" + "|".join("---:" if pd.api.types.is_numeric_dtype(t[x]) and not pd.api.types.is_bool_dtype(t[x]) else "---" for x in t.columns) + "|"]
    lin += ["| " + " | ".join(ao.fmt(v, casas.get(col, 2)) for col, v in zip(t.columns, r)) + " |" for r in t.itertuples(index=False)]
    arq.with_suffix(".md").write_text("\n".join(lin + (["", nota] if nota else []) + [""]), encoding="utf-8")
    meta(arq, titulo=titulo, nota=nota or None, colunas={k: colunas[k] for k in t.columns}, **kw)
    logger.info("Tabela: %s (%d linhas)", rel(arq), len(t))
    return arq


# ---------------------------------------------------------------- grade e máscaras
def grade_da_serie() -> dict:
    """A mesma grade e o mesmo domínio das rodadas da série (janela urbana do SGB, origem múltipla de 10 m)."""
    urbano = gpd.read_file(ARQ_URBANO, layer="area_urbana").to_crs(c.CRS_PADRAO).geometry.iloc[0]
    x0, y0, x1, y1 = urbano.bounds
    gx0, gy1 = np.floor(x0 / RES) * RES, np.ceil(y1 / RES) * RES
    w, h = int(np.ceil((x1 - gx0) / RES)), int(np.ceil((gy1 - y0) / RES))
    tr = from_origin(gx0, gy1, RES, RES)
    forma = (h, w)
    limite = c.carregar_area_estudo().to_crs(c.CRS_PADRAO).union_all()  # lado brasileiro: o limite municipal (no meio do rio)
    dom = cna.rasterizar(urbano, forma, tr) & cna.rasterizar(limite, forma, tr)
    leito_geom = gpd.read_file(ARQ_REF, layer="leito_de_referencia_comum").geometry.union_all()
    leito = cna.rasterizar(leito_geom, forma, tr)
    rot, n = ndimage.label(leito, structure=ao.VIZINHOS_8)
    tam = np.bincount(rot.ravel())
    tam[0] = 0
    return {"rio_do_leito": rot == int(tam.argmax()), "urbano": urbano, "forma": forma, "tr": tr, "dom": dom, "leito": leito, "leito_geom": leito_geom,
            "grade": {"transform": tr, "width": w, "height": h}, "ext": (gx0, gx0 + w * RES, gy1 - h * RES, gy1)}


def linhas_osm() -> gpd.GeoDataFrame:
    if not ARQ_OSM.exists():
        raise FileNotFoundError(f"{rel(ARQ_OSM)} ausente: rode scripts/exploracao/osm_levantamento.py --fonte geofabrik")
    lin = gpd.read_file(ARQ_OSM, layer="linhas", where="highway IS NOT NULL OR railway IS NOT NULL").to_crs(c.CRS_PADRAO)
    lin["osm_id"] = lin.osm_id.astype("int64")
    return lin


def mascaras(g: dict) -> dict:
    lin = linhas_osm()
    ponte = lin[lin.osm_id.isin(ARGS.ways_ponte)]
    faltam = set(ARGS.ways_ponte) - set(ponte.osm_id)
    if faltam:
        raise ValueError(f"ways da ponte ausentes do extrato OSM: {sorted(faltam)}")
    # cabeceira brasileira: a ponta dos ways da ponte que cai dentro do município
    limite = c.carregar_area_estudo().to_crs(c.CRS_PADRAO).union_all()
    pontas = [Point(geom.coords[i]) for geom in ponte.geometry for i in (0, -1)]
    pontas_br = [p for p in pontas if limite.contains(p)]
    # a ponta brasileira mais afastada do rio (a de maior distância ao leito)
    cabeceira = max(pontas_br, key=lambda p: p.distance(g["leito_geom"]))
    eixo_ponte = ponte.geometry.union_all()
    geo_ponte = eixo_ponte.buffer(ARGS.meia_largura_ponte_m, cap_style="flat")
    # aterro: acessos de rodovia tronco e ferrovia que chegam à cabeceira, até o alcance
    raio = cabeceira.buffer(ARGS.alcance_aterro_m)
    acessos = lin[~lin.osm_id.isin(ARGS.ways_ponte) & ((lin.highway == "trunk") | lin.railway.notna()) & lin.intersects(raio)]
    eixo_aterro = acessos.geometry.intersection(raio).union_all()
    geo_aterro = eixo_aterro.buffer(ARGS.meia_largura_aterro_m).difference(geo_ponte)
    hidro = gpd.read_file(ARQ_HIDRO).to_crs(c.CRS_PADRAO)
    rio = hidro[(hidro.element == "relation") & (hidro.id.astype("int64") == ARGS.relacao_rio)]
    if rio.empty:
        raise ValueError(f"relação {ARGS.relacao_rio} (rio) ausente de {rel(ARQ_HIDRO)}")
    rio_geom = rio.geometry.buffer(0).union_all()
    m_ponte = cna.rasterizar(geo_ponte, g["forma"], g["tr"])
    m_aterro = cna.rasterizar(geo_aterro, g["forma"], g["tr"]) & ~m_ponte
    m_rio = cna.rasterizar(rio_geom, g["forma"], g["tr"])
    m_rio_folga = cna.rasterizar(rio_geom.buffer(ARGS.folga_margem_m), g["forma"], g["tr"]) if ARGS.folga_margem_m > 0 else m_rio
    m_margem = m_rio_folga & ~g["leito"] & ~m_ponte & ~m_aterro
    m_margem_sem_folga = m_rio & ~g["leito"] & ~m_ponte & ~m_aterro
    return {"ponte": m_ponte, "aterro": m_aterro, "margem": m_margem, "margem_sem_folga": m_margem_sem_folga, "rio": m_rio, "eixo_ponte": eixo_ponte, "cabeceira": cabeceira,
            "acessos": acessos, "ways_acessos": sorted(int(x) for x in acessos.osm_id)}


def perfil_da_ponte(g: dict, eixo, cenas: list[dict]) -> pd.DataFrame:
    """Frequência de 'inundação em terra' por distância ao eixo da ponte, no trecho sobre o rio (leito fechado)."""
    eixo_px = features.rasterize([(eixo, 1)], out_shape=g["forma"], transform=g["tr"], all_touched=True).astype(bool)
    dist = ndimage.distance_transform_edt(~eixo_px) * RES
    fechado = ndimage.binary_closing(g["leito"], structure=np.ones((9, 9)))  # fecha o entalhe da ponte no leito
    freq = np.mean([k["terra"] for k in cenas], axis=0)
    linhas = []
    for a, b in [(0, 10), (10, 20), (20, 30), (30, 40), (40, 50), (50, 60), (60, 80), (80, 120), (120, 200)]:
        z = fechado & g["dom"] & (dist >= a) & (dist < b)
        linhas.append({"distancia_ao_eixo_m": f"{a}–{b}", "pixels": int(z.sum()), "frequencia_media": float(freq[z].mean()) if z.any() else np.nan,
                       "fracao_no_leito": float(g["leito"][z].mean()) if z.any() else np.nan})
    return pd.DataFrame(linhas)


# ---------------------------------------------------------------- cenas
def ler_cenas(g: dict) -> list[dict]:
    cenas = []
    for serie, arquivos in SERIES.items():
        for sensor, arq in arquivos:
            if not arq.exists():
                raise FileNotFoundError(f"{rel(arq)} ausente: rode a rodada da série que o grava")
            t = gpd.read_file(arq, layer="inundacao_em_terra").to_crs(c.CRS_PADRAO)
            for r in t.itertuples():
                terra = cna.rasterizar(r.geometry, g["forma"], g["tr"])
                cenas.append({"serie": serie, "sensor": sensor, "identificador": r.identificador, "data": str(r.data), "hora_local": str(r.hora_local),
                              "nivel_regua_cm": float(r.nivel_regua_cm), "area_gravada_km2": float(r.area_km2), "terra": terra,
                              "poligonos_fora_do_dominio_km2": float((terra & ~g["dom"]).sum() * PX_KM2)})
    # conferência: a área no domínio tem de ser a gravada
    dif = max(abs((k["terra"] & g["dom"]).sum() * PX_KM2 - k["area_gravada_km2"]) for k in cenas)
    if dif > 1e-6:
        raise ValueError(f"a área reconstruída difere da gravada em até {dif:.6f} km²: grade ou domínio diferentes")
    logger.info("%d cenas lidas; área reconstruída = gravada (maior diferença %.1e km²)", len(cenas), dif)
    return cenas


def componentes(k: dict, g: dict, m: dict) -> dict:
    dom, terra = g["dom"], k["terra"] & g["dom"]
    a = lambda x: float(x.sum() * PX_KM2)  # noqa: E731
    # ligação refeita só dentro do domínio: o que não toca o leito no domínio sai (rodada A35)
    leito_d = g["leito"] & dom
    base = ao.ligada_ao((k["terra"] | g["leito"]) & dom, leito_d) & ~g["leito"]
    sem_lig = terra & ~base
    ok = terra & base
    ponte, aterro = ok & m["ponte"], ok & m["aterro"]
    margem, margem0 = ok & m["margem"], ok & m["margem_sem_folga"]
    resto = ok & ~m["ponte"] & ~m["aterro"] & ~m["margem"]
    # se a ponte sai, a água que só tocava o leito pela ponte perde a ligação (medida à parte, não tirada)
    sem = ok & ~m["ponte"] & ~m["aterro"]
    lig = ao.ligada_ao(sem | leito_d, leito_d) & ~g["leito"]
    # sensibilidade (não aplicada): ligação só ao rio, o maior componente do leito, e não às lagoas do dia de referência
    so_rio = ao.ligada_ao((k["terra"] | g["leito"]) & dom, g["rio_do_leito"] & dom) & ~g["leito"]
    tot = a(terra)
    pct = lambda x: 100 * x / tot if tot > 0 else np.nan  # noqa: E731
    out = {"inundacao_em_terra_km2": tot, "sem_ligacao_no_dominio_km2": a(sem_lig), "ponte_km2": a(ponte), "aterro_km2": a(aterro)}
    out["ponte_e_aterro_km2"] = out["ponte_km2"] + out["aterro_km2"]
    out["ponte_e_aterro_pct"] = pct(out["ponte_e_aterro_km2"])
    out["margem_do_rio_km2"], out["fora_da_margem_km2"] = a(margem), a(resto)
    out["margem_do_rio_pct"] = pct(out["margem_do_rio_km2"])
    out["efeito_da_folga_da_margem_km2"] = a(margem) - a(margem0)
    out["sem_ponte_km2"] = tot - out["sem_ligacao_no_dominio_km2"] - out["ponte_e_aterro_km2"]
    out["sem_ponte_e_margem_km2"] = out["fora_da_margem_km2"]
    out["desconectada_sem_ponte_km2"] = a(sem & ~lig)
    out["sensibilidade_ligada_so_ao_rio_sai_km2"] = a(resto & ~so_rio)
    out["poligonos_fora_do_dominio_km2"] = k["poligonos_fora_do_dominio_km2"]
    k["mascara_sem_ponte"] = sem
    k["mascara_sem_ponte_e_margem"] = resto
    return out


# ---------------------------------------------------------------- figuras
def figura_mascaras(arq: Path, g: dict, m: dict, k: dict, titulo: str) -> None:
    fig, eixos = plt.subplots(1, 2, figsize=(15, 6.6), gridspec_kw={"width_ratios": [1.45, 1]})
    cx, cy = m["cabeceira"].x, m["cabeceira"].y
    for ax, lim in zip(eixos, [g["ext"], (cx - 1300, cx + 700, cy - 700, cy + 1300)]):
        terra = k["terra"] & g["dom"]
        img = np.zeros((*g["forma"], 4))
        cores = {"resto": ((0.12, 0.47, 0.71, 0.85), terra & ~m["ponte"] & ~m["aterro"] & ~m["margem"]),
                 "margem": ((1.0, 0.6, 0.0, 0.9), terra & m["margem"]), "ponte": ((0.85, 0.1, 0.1, 1.0), terra & (m["ponte"] | m["aterro"]))}
        for cor, mm in cores.values():
            img[mm] = cor
        ax.imshow(img, extent=g["ext"], interpolation="nearest", zorder=2)
        for mm, cor, ls, lw in ((g["leito"], "#000000", "-", 0.7), (m["margem"] | g["leito"], "#7a4a00", "--", 0.6), (g["dom"], "#555555", ":", 0.8),
                                (m["ponte"] | m["aterro"], "#c00000", "-", 0.8)):
            ax.contour(mm.astype("uint8"), levels=[0.5], colors=cor, linestyles=ls, linewidths=lw, extent=g["ext"], origin="upper", zorder=3)
        gpd.GeoSeries([m["eixo_ponte"]], crs=c.CRS_PADRAO).plot(ax=ax, color="#c00000", lw=0.6, zorder=4)
        m["acessos"].plot(ax=ax, color="#555555", lw=0.5, zorder=4)
        ax.set_xlim(lim[0], lim[1])
        ax.set_ylim(lim[2], lim[3])
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_aspect("equal")
    eixos[0].legend(handles=[Patch(color=v[0], label=f"inundação em terra: {n}") for n, v in
                             (("fora da margem", cores["resto"]), ("na margem do rio", cores["margem"]), ("na ponte e no aterro", cores["ponte"]))]
                    + [Line2D([], [], color="#000000", lw=0.8, label="leito de referência (30/04/2020, 91 cm)"),
                       Line2D([], [], color="#7a4a00", lw=0.8, ls="--", label="rio em barranca cheia (OSM)"),
                       Line2D([], [], color="#c00000", lw=0.8, label=f"máscara da ponte (±{ARGS.meia_largura_ponte_m:g} m) e do aterro"),
                       Line2D([], [], color="#555555", lw=0.8, ls=":", label="domínio (janela urbana, lado brasileiro)")], loc="lower left", fontsize=7.5, framealpha=0.9)
    eixos[1].set_title("cabeceira brasileira da ponte", fontsize=9)
    fig.suptitle(titulo, fontsize=10)
    fig.text(0.01, 0.01, "Fontes: Copernicus Sentinel (Planetary Computer); OSM (Geofabrik 2026-10-20, ODbL); SGB; ANA; IBGE. SIRGAS 2000 / UTM 21S. "
             "Produto derivado, para conferência.", fontsize=7, color="#555555")
    fig.tight_layout(rect=(0, 0.03, 1, 0.96))
    fig.savefig(arq, dpi=150)
    plt.close(fig)


def figura_curva(arq: Path, tab: pd.DataFrame, curvas: dict, sgb: pd.DataFrame) -> None:
    fig, eixos = plt.subplots(1, 2, figsize=(14, 5.8), sharey=True)
    cor = {"original": "#999999", "sem_ponte": "#e08214", "sem_ponte_e_margem": "#2166ac"}
    for ax, sensor in zip(eixos, ("radar", "óptico")):
        sens = cna.SENSORES[sensor]
        t = tab[tab.sensor.isin(sens)]
        for v in VERSOES:
            col = f"{'inundacao_em_terra' if v == 'original' else v}_km2"
            ax.scatter(t.nivel_regua_cm, t[col], s=12, color=cor[v], alpha=0.55, edgecolor="none")
            xs, ys = curvas[(sensor, v)]
            ax.plot(xs, ys, color=cor[v], lw=1.6, label=f"{VERSOES[v]}")
        for v, mk in (("original", "D"), ("sem_ponte_e_margem", "s")):
            s = sgb[sgb.versao == v]
            ax.scatter(s.cota_cm, s.mancha_em_terra_km2, marker=mk, s=40, color="black" if v == "original" else cor[v], zorder=5,
                       label=f"mancha do SGB na própria cota ({'original' if v == 'original' else 'sem ponte e margem'})")
        for x, rot in ((COTA_ALERTA_CM, "alerta"), (COTA_INUNDACAO_CM, "inundação")):
            ax.axvline(x, color="#bbbbbb", lw=0.7, ls="--")
            ax.text(x, 0.3, rot, rotation=90, fontsize=7, color="#888888", ha="right")
        e28 = t[t.data == "2026-10-15"]
        ax.scatter(e28.nivel_regua_cm, e28.sem_ponte_e_margem_km2, s=60, facecolor="none", edgecolor="red", lw=1.2, zorder=6, label="15/10/2026 (corrigida)")
        ax.set_title(f"{sensor}: inundação em terra × nível da régua", fontsize=10)
        ax.set_xlabel("nível da régua (cm)")
        ax.grid(alpha=0.3)
    eixos[0].set_ylabel("km² (janela urbana, lado brasileiro)")
    eixos[0].legend(fontsize=7.5, loc="upper left")
    fig.text(0.01, 0.01, "Curvas: regressão isotônica (crescente). Cotas de alerta e inundação: SAH Uruguai (SGB, 2023). Produto derivado, para conferência.", fontsize=7, color="#555555")
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(arq, dpi=150)
    plt.close(fig)


# ---------------------------------------------------------------- principal
def main() -> None:
    if PROC.exists() and any(PROC.iterdir()) and not ARGS.refazer:
        raise SystemExit(f"{rel(PROC)} já tem arquivos (use --refazer para gerar de novo)")
    PROC.mkdir(parents=True, exist_ok=True)
    if ARGS.figuras:
        ARGS.figuras.mkdir(parents=True, exist_ok=True)
    g = grade_da_serie()
    m = mascaras(g)
    cenas = ler_cenas(g)
    ref = json.loads(ARQ_REF.with_suffix(".json").read_text(encoding="utf-8"))
    comum = [r for r in ref["referencias"] if r.get("e_o_leito_de_referencia_comum")][0]

    # ---- M: máscaras
    dom = g["dom"]
    arq_m = PROC / "mascaras-ponte-aterro-margem_osm-sentinel_atual_10m.gpkg"
    camadas_m = {"ponte": m["ponte"] & dom, "aterro": m["aterro"] & dom, "margem_do_rio": m["margem"] & dom}
    for cam, mm in camadas_m.items():
        gpd.GeoDataFrame([{"camada": cam, "area_km2": float(mm.sum() * PX_KM2), "geometry": ao.poligonos(mm, g["grade"])}], crs=c.CRS_PADRAO).to_file(arq_m, driver="GPKG", layer=cam)
    gpd.GeoDataFrame([{"camada": "eixo_da_ponte", "ways_osm": ", ".join(map(str, ARGS.ways_ponte)), "geometry": m["eixo_ponte"]},
                      {"camada": "acessos_do_aterro", "ways_osm": ", ".join(map(str, m["ways_acessos"])), "geometry": m["acessos"].geometry.union_all()},
                      {"camada": "cabeceira_brasileira", "ways_osm": "", "geometry": m["cabeceira"]}], crs=c.CRS_PADRAO).to_file(arq_m, driver="GPKG", layer="linhas_osm")
    leito_br = g["leito"] & dom
    perfil = perfil_da_ponte(g, m["eixo_ponte"], cenas)
    bf = [k for k in cenas if k["sensor"] == RADAR and COTA_ALERTA_CM <= k["nivel_regua_cm"] <= COTA_INUNDACAO_CM]
    freq_bf = np.mean([k["terra"] for k in bf], axis=0) if bf else np.zeros(g["forma"])
    persistente = (freq_bf >= 0.5) & dom & ~g["leito"]
    conf_margem = {"cenas_de_radar_entre_alerta_e_inundacao": len(bf), "niveis_cm": sorted(round(k["nivel_regua_cm"]) for k in bf),
                   "fracao_da_margem_que_e_agua_em_metade_ou_mais_dessas_cenas": float((freq_bf[camadas_m["margem_do_rio"]] >= 0.5).mean()),
                   "agua_persistente_nessas_cenas_fora_do_leito_km2": float(persistente.sum() * PX_KM2),
                   "dela_dentro_do_rio_osm_km2": float((persistente & m["rio"]).sum() * PX_KM2)}
    meta(arq_m, descricao="máscaras da correção, na grade de 10 m da série, recortadas ao domínio (janela urbana do SGB, lado brasileiro)",
         camadas={"ponte": f"eixo da ponte (ways OSM {ARGS.ways_ponte}) ± {ARGS.meia_largura_ponte_m:g} m",
                  "aterro": f"acessos (highway=trunk e railway=*) a até {ARGS.alcance_aterro_m:g} m da cabeceira brasileira ± {ARGS.meia_largura_aterro_m:g} m, menos a ponte",
                  "margem_do_rio": f"rio Uruguai no OSM (relação {ARGS.relacao_rio}) alargado em {ARGS.folga_margem_m:g} m, menos o leito de referência, a ponte e o aterro: o rio entre o leito de rio baixo e a barranca cheia",
                  "linhas_osm": "eixo da ponte, acessos e cabeceira brasileira, como lidos do OSM"},
         areas_km2={k: float(v.sum() * PX_KM2) for k, v in camadas_m.items()} | {"leito_de_referencia_lado_brasileiro": float(leito_br.sum() * PX_KM2)},
         leito_de_referencia={"cena": comum["cena_de_referencia"], "data_hora_local": comum["data_hora_local"], "orbita_relativa": comum["orbita_relativa"],
                              "nivel_regua_cm": comum["nivel_regua_cm"], "regra": "a cena de radar de menor nível da régua abaixo de 300 cm, entre as duas órbitas descendentes; a sua água (VV <= -18 dB) inteira"},
         perfil_da_ponte=perfil.to_dict("records"), conferencia_da_margem=conf_margem,
         cotas_sah_uruguai_cm={"atencao": 650, "alerta": COTA_ALERTA_CM, "inundacao": COTA_INUNDACAO_CM, "fonte": "SGB, SAH Uruguai 2023, tabela 2"})
    logger.info("Máscaras: %s", {k: round(float(v.sum() * PX_KM2), 4) for k, v in camadas_m.items()})

    # ---- C1: componentes por cena
    linhas = []
    for k in cenas:
        linhas.append({"serie_de_origem": k["serie"], "sensor": k["sensor"], "identificador": k["identificador"], "data": k["data"], "hora_local": k["hora_local"],
                       "nivel_regua_cm": k["nivel_regua_cm"], **componentes(k, g, m)})
    tab = pd.DataFrame(linhas).sort_values(["nivel_regua_cm", "data"]).reset_index(drop=True)
    col_c1 = {"serie_de_origem": "rodada que gravou a cena", "sensor": "sensor e produto", "identificador": "identificador da cena", "data": "data local", "hora_local": "hora local",
              "nivel_regua_cm": "nível da régua do dia (o mesmo da série)", "inundacao_em_terra_km2": "inundação em terra gravada (A1): água ligada ao rio fora do leito, no domínio",
              "ponte_km2": "parte sobre a máscara da ponte", "aterro_km2": "parte sobre a máscara do aterro", "ponte_e_aterro_km2": "ponte + aterro",
              "ponte_e_aterro_pct": "ponte + aterro, em % da inundação em terra da cena", "margem_do_rio_km2": "parte na margem do rio (entre o leito e a barranca cheia, com a folga), fora da ponte",
              "fora_da_margem_km2": "o resto: ligado no domínio, fora da ponte, do aterro e da margem", "margem_do_rio_pct": "margem, em % da inundação em terra da cena",
              "sem_ponte_km2": "série corrigida, com a margem: gravada − sem ligação no domínio − ponte − aterro", "sem_ponte_e_margem_km2": "série corrigida, sem a margem (= fora_da_margem_km2): a versão do livro",
              "desconectada_sem_ponte_km2": "sensibilidade: água que deixaria de tocar o leito se a ponte saísse também da ligação (continua contada em sem_ponte_km2)",
              "poligonos_fora_do_dominio_km2": "área dos polígonos gravados fora do domínio (lado argentino e fora da janela): nunca entrou na área, mas aparece nos mapas",
              "sem_ligacao_no_dominio_km2": "parte que não toca o leito dentro do domínio (ligada só por pixels fora dele): sai das versões corrigidas",
              "efeito_da_folga_da_margem_km2": f"quanto a folga de {ARGS.folga_margem_m:g} m da margem tira do resto (incluído em margem_do_rio_km2)",
              "sensibilidade_ligada_so_ao_rio_sai_km2": "sensibilidade, não aplicada: quanto do resto sairia se a ligação contasse só com o rio (o maior componente do leito) e não com as lagoas do dia de referência"}
    gravar(tab, "componentes-da-inundacao-em-terra_sentinel_2016-2026_cena", "C1 — Inundação em terra de cada cena, partida em sem ligação no domínio, ponte, aterro, margem do rio e resto", col_c1,
           casas={"nivel_regua_cm": 1, "ponte_e_aterro_pct": 1, "margem_do_rio_pct": 1, **{x: 3 for x in col_c1 if x.endswith("_km2")}},
           nota="As cinco partes (sem ligação no domínio, ponte, aterro, margem, fora da margem) somam a inundação em terra gravada.")

    # ---- C2: resumo por sensor
    res = []
    for nome, sens in cna.SENSORES.items():
        t = tab[tab.sensor.isin(sens)]
        pos = t[t.inundacao_em_terra_km2 > 0]
        for comp in ("ponte_e_aterro", "margem_do_rio"):
            i_max = t[f"{comp}_km2"].idxmax()
            res.append({"sensor": nome, "componente": comp, "cenas": len(t), "cenas_com_area": int((t[f"{comp}_km2"] > 0).sum()),
                        "mediana_km2": float(t[f"{comp}_km2"].median()), "maximo_km2": float(t[f"{comp}_km2"].max()),
                        "data_do_maximo_km2": t.loc[i_max, "data"], "nivel_do_maximo_km2": float(t.loc[i_max, "nivel_regua_cm"]),
                        "mediana_pct": float(pos[f"{comp}_pct"].median()), "maximo_pct": float(pos[f"{comp}_pct"].max()),
                        "data_do_maximo_pct": pos.loc[pos[f"{comp}_pct"].idxmax(), "data"]})
    gravar(pd.DataFrame(res), "resumo-ponte-e-margem_sentinel_2016-2026_sensor", "C2 — Ponte+aterro e margem do rio: mediana e máximo entre as cenas", {
        "sensor": "sensor", "componente": "ponte_e_aterro ou margem_do_rio", "cenas": "cenas", "cenas_com_area": "cenas com área > 0 no componente",
        "mediana_km2": "mediana entre as cenas (km²)", "maximo_km2": "máximo (km²)", "data_do_maximo_km2": "data da cena do máximo em km²", "nivel_do_maximo_km2": "nível da régua dessa cena",
        "mediana_pct": "mediana do % da inundação em terra da cena (cenas com área > 0)", "maximo_pct": "máximo do %", "data_do_maximo_pct": "data da cena do máximo em %"},
        casas={"mediana_km2": 3, "maximo_km2": 3, "nivel_do_maximo_km2": 1, "mediana_pct": 1, "maximo_pct": 1})

    # ---- G: série corrigida, ao lado da antiga
    arq_g = PROC / "agua-observada-corrigida-area-urbana_sentinel_2016-2026_10m.gpkg"
    for v in ("sem_ponte", "sem_ponte_e_margem"):
        gdf = gpd.GeoDataFrame([{"serie_de_origem": k["serie"], "sensor": k["sensor"], "identificador": k["identificador"], "data": k["data"], "hora_local": k["hora_local"],
                                 "nivel_regua_cm": k["nivel_regua_cm"], "area_km2": float(k[f"mascara_{v}"].sum() * PX_KM2), "geometry": ao.poligonos(k[f"mascara_{v}"], g["grade"])}
                                for k in cenas], crs=c.CRS_PADRAO)
        gdf[gdf.geometry.notna()].to_file(arq_g, driver="GPKG", layer=f"inundacao_em_terra_{v}")
    meta(arq_g, descricao="série corrigida da inundação em terra (A1), uma linha por cena, recortada ao domínio (os polígonos param no limite municipal, no meio do rio)",
         camadas={f"inundacao_em_terra_{v}": VERSOES[v] for v in ("sem_ponte", "sem_ponte_e_margem")}, cenas=len(cenas),
         series_de_origem={s: [rel(a) for _, a in arqs] for s, arqs in SERIES.items()}, serie_antiga="não alterada")

    # ---- C3/C4: curva nível × área e nível equivalente das manchas, nas três versões
    ref_linha = {"sensor": RADAR, "data": comum["data_hora_local"][:10], "nivel_regua_cm": float(comum["nivel_regua_cm"]), "inundacao_em_terra_km2": 0.0, "sem_ponte_km2": 0.0, "sem_ponte_e_margem_km2": 0.0}
    curva_tab = pd.concat([tab, pd.DataFrame([ref_linha])], ignore_index=True)  # a cena de referência (área 0) também é ponto da curva, como nas rodadas anteriores
    manchas = ec.carregar_cenarios(ee.ARQ_COTAS, ao.CAMADA_COTAS, ao.ATRIBUTO_COTAS)
    sgb = []
    for cota, geo in zip(manchas.valor, manchas.geometry):
        mm = cna.rasterizar(geo, g["forma"], g["tr"]) & ~g["leito"] & dom
        sgb += [{"cota_cm": int(cota), "versao": "original", "mancha_em_terra_km2": float(mm.sum() * PX_KM2)},
                {"cota_cm": int(cota), "versao": "sem_ponte", "mancha_em_terra_km2": float((mm & ~m["ponte"] & ~m["aterro"]).sum() * PX_KM2)},
                {"cota_cm": int(cota), "versao": "sem_ponte_e_margem", "mancha_em_terra_km2": float((mm & ~m["ponte"] & ~m["aterro"] & ~m["margem"]).sum() * PX_KM2)}]
    sgb = pd.DataFrame(sgb)
    pontos, equiv, curvas = [], [], {}
    for nome, sens in cna.SENSORES.items():
        t = curva_tab[curva_tab.sensor.isin(sens)]
        for v in VERSOES:
            col = "inundacao_em_terra_km2" if v == "original" else f"{v}_km2"
            xs, ys, n = cna.isotonica(t.nivel_regua_cm.to_numpy(), t[col].to_numpy())
            curvas[(nome, v)] = (xs, ys)
            pontos += [{"sensor": nome, "versao": v, "nivel_regua_cm": x, "cenas_no_nivel": int(q), "area_ajustada_km2": float(y)} for x, y, q in zip(xs, ys, n)]
            for r in sgb[sgb.versao == v].itertuples():
                nivel, situacao = cna.nivel_em_que_atinge(xs, ys, r.mancha_em_terra_km2)
                equiv.append({"cota_cm": r.cota_cm, "sensor": nome, "versao": v, "cenas": len(t), "mancha_em_terra_km2": r.mancha_em_terra_km2,
                              "nivel_equivalente_cm": nivel, "situacao": situacao, "cm_acima_da_cota": nivel - r.cota_cm if np.isfinite(nivel) else np.nan, "maior_valor_da_curva_km2": float(ys[-1])})
    pontos, equiv = pd.DataFrame(pontos), pd.DataFrame(equiv)
    # conferência: a versão original tem de repetir a curva e o nível equivalente gravados (rodada da cheia de outubro de 2026, "depois", A1)
    gr = pd.read_csv(ARQ_C4_GRAVADO).query("definicao == 'A1' and conjunto == 'depois'")
    po = pontos[pontos.versao == "original"].merge(gr, on=["sensor", "nivel_regua_cm"], suffixes=("", "_gravado"))
    dif_curva = float((po.area_ajustada_km2 - po.area_ajustada_km2_gravado).abs().max())
    eg = pd.read_csv(ARQ_EQ_GRAVADO).query("definicao == 'A1'")
    eo = equiv[equiv.versao == "original"].merge(eg[["cota_cm", "sensor", "nivel_equivalente_depois_cm", "mancha_em_terra_km2"]], on=["cota_cm", "sensor"], suffixes=("", "_gravado"))
    dif_eq = float((eo.nivel_equivalente_cm - eo.nivel_equivalente_depois_cm).abs().max())
    dif_mancha = float((eo.mancha_em_terra_km2 - eo.mancha_em_terra_km2_gravado).abs().max())
    conferencia = {"pontos_da_curva_comparados": len(po), "pontos_da_curva_gravada": len(gr), "maior_diferenca_da_curva_km2": dif_curva,
                   "maior_diferenca_do_nivel_equivalente_cm": dif_eq, "maior_diferenca_da_mancha_em_terra_km2": dif_mancha}
    logger.info("Conferência da versão original contra a gravada: %s", conferencia)
    if len(po) != len(gr) or dif_curva > 1e-3 or dif_mancha > 1e-3:
        AVISOS.append(f"a versão original não repete a curva gravada: {conferencia}")
    col_pontos = {"sensor": "radar, óptico ou os dois", "versao": "; ".join(f"{k}: {v}" for k, v in VERSOES.items()), "nivel_regua_cm": "nível da régua",
                  "cenas_no_nivel": "cenas nesse nível", "area_ajustada_km2": "valor da curva crescente (regressão isotônica)"}
    gravar(pontos, "curva-nivel-x-area-corrigida_sentinel-ana_2016-2026_ponto", "C3 — Curva nível × área (A1) nas três versões", col_pontos,
           casas={"nivel_regua_cm": 1, "area_ajustada_km2": 3}, conferencia_com_a_curva_gravada=conferencia)
    col_eq = {"cota_cm": "cota da mancha acumulada do SGB", "sensor": "radar, óptico ou os dois", "versao": col_pontos["versao"], "cenas": "cenas na curva",
              "mancha_em_terra_km2": "mancha fora do leito, no domínio (nas versões corrigidas, também fora da ponte/aterro e da margem)",
              "nivel_equivalente_cm": "nível em que a curva chega à área da mancha", "situacao": "onde a área da mancha cai na curva",
              "cm_acima_da_cota": "nível equivalente menos a cota da mancha (positivo: o rio precisa subir mais do que a cota para a água vista chegar à área da mancha)",
              "maior_valor_da_curva_km2": "maior valor da curva"}
    gravar(equiv, "nivel-equivalente-das-manchas-corrigido_sentinel-sgb_2016-2026_cota", "C4 — Nível equivalente de cada mancha do SGB, nas três versões", col_eq,
           casas={"nivel_equivalente_cm": 0, "cm_acima_da_cota": 0, "mancha_em_terra_km2": 3, "maior_valor_da_curva_km2": 3}, conferencia_com_o_gravado=conferencia,
           nota="Mancha de 1.053 cm (extraída de figura, fora do repositório) não entra.")

    # ---- figuras (fora do repositório)
    if ARGS.figuras:
        alvo = next((k for k in cenas if k["data"] == ARGS.cena_da_figura), max(cenas, key=lambda k: k["nivel_regua_cm"]))
        figura_mascaras(ARGS.figuras / f"mascaras-e-componentes_{alvo['data']}_10m.png", g, m, alvo,
                        f"Inundação em terra de {alvo['data']} ({alvo['sensor']}, régua {alvo['nivel_regua_cm']:.0f} cm), partida em ponte, margem do rio e resto")
        figura_curva(ARGS.figuras / "curva-nivel-x-area-original-e-corrigida_2016-2026.png", tab, curvas, sgb)
        logger.info("Figuras em %s", ARGS.figuras)
    print(json.dumps({"mascaras_km2": {k: round(float(v.sum() * PX_KM2), 4) for k, v in camadas_m.items()}, "conferencia": conferencia, "avisos": AVISOS}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", force=True)
    _p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    _p.add_argument("--ways-ponte", type=int, nargs="+", default=[296067124, 25678410, 87420613], help="ways OSM da ponte (pista, lado brasileiro e argentino, e ferrovia)")
    _p.add_argument("--meia-largura-ponte-m", type=float, default=50.0, help="meia-largura da máscara da ponte (o perfil da frequência zera a 50 m do eixo)")
    _p.add_argument("--alcance-aterro-m", type=float, default=400.0, help="até onde, a partir da cabeceira brasileira, os acessos contam como aterro")
    _p.add_argument("--meia-largura-aterro-m", type=float, default=30.0, help="meia-largura da máscara do aterro")
    _p.add_argument("--folga-margem-m", type=float, default=15.0, help="folga da margem do rio sobre o traçado do OSM (rodada A35; 0 repete a rodada A33)")
    _p.add_argument("--relacao-rio", type=int, default=1101792, help="relação OSM do rio Uruguai (water=river)")
    _p.add_argument("--cena-da-figura", default="2026-10-15", help="data da cena desenhada na figura das máscaras")
    _p.add_argument("--figuras", type=Path, help="pasta (fora do repositório) das figuras")
    _p.add_argument("--refazer", action="store_true", help="regrava os produtos")
    ARGS = _p.parse_args()
    main()
