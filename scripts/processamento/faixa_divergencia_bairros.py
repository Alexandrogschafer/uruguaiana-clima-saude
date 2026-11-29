"""Faixa de divergência entre a malha de bairros do IBGE (Censo 2022) e a da Prefeitura (mapa da cidade, 2017):
localização, entorno, endereços expostos e mapa de apoio para a decisão no terreno (rodada A34).

USO INTERNO. A malha da Prefeitura foi vetorizada do PDF do mapa da cidade (jan. 2017) e aguarda autorização da
Prefeitura para uso público (ativo TB35, "bloqueada"): os produtos e o PNG deste roteiro servem só à conferência;
não vão ao portal, aos painéis nem ao livro. O PNG não
mostra ponto de endereço.

1. Isola os pedaços em que o bairro do IBGE é --bairro-ibge e o da Prefeitura é --bairro-prefeitura, com a mesma
   interseção da rodada A27 (bairros_ibge_x_prefeitura_exposicao.correspondencia) e confere a área contra a tabela
   gravada. O maior pedaço é a faixa principal.
2. Descreve a faixa: área por parte, centroide (EPSG:31981 e EPSG:4674), caixa, lados do retângulo mínimo, logradouros
   do OSM que cruzam ou tangenciam e os do entorno, pontos de referência das bases já baixadas e o setor censitário.
3. Conta os endereços de domicílio particular do CNEFE 2022 na faixa por mancha cumulativa do SGB (833, 952, 1.205 e
   1.252 cm) e soma a população estimada pelo setor (pop_est_setor), o critério dos produtos de exposição (IN10).
4. PNG de apoio, 16 × 12 cm, 300 dpi: faixa, os dois limites, logradouros, manchas de 833 e 952 cm, escala e norte.

Código IBGE e recorte vêm de config/area_estudo.geojson. CRS de trabalho EPSG:31981.
Uso:
    .venv/bin/python scripts/processamento/faixa_divergencia_bairros.py --malha-prefeitura <gpkg extraído do PDF> \\
        --bairro-ibge "Francisca Tarragô" --bairro-prefeitura "Nova Esperança" --figura <png fora do repositório>
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import box

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "processamento"))
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
import conferencia  # noqa: E402  (lote 102: o .json não apaga a conferência do responsável)
sys.path.insert(0, str(RAIZ / "scripts" / "figuras_livro"))
import bairros_ibge_x_prefeitura_exposicao as bx  # noqa: E402
import exposicao_inundacao_cenarios as ec  # noqa: E402
import exposicao_inundacao_enderecos as ee  # noqa: E402

CRS, CRS_GEO = "EPSG:31981", "EPSG:4674"  # metros para medir; SIRGAS 2000 geográfico para o centroide em graus
SCRIPT = "scripts/processamento/faixa_divergencia_bairros.py"
P, R = RAIZ / "data" / "processed", RAIZ / "data" / "raw"
SAIDA = P / "bairros"
ARQ_CORR = SAIDA / f"{bx.NOME_CORR}.csv"
ARQ_VIAS = R / "vetor" / "viario_osm-geofabrik_2026-10-20_vetorial.gpkg"
ARQ_OSM = R / "osm_levantamento" / "osm_completo_2026-10-21.gpkg"
ARQ_ESCOLAS = R / "vetor" / "escolas_inep-catalogo-censo_atual_vetorial.gpkg"
ARQ_SAUDE = R / "vetor" / "saude-estabelecimentos_cnes-revisado-v4_2026_vetorial.gpkg"
ARQ_SETORES = R / "vetor" / "setores-censitarios_ibge_2022_vetorial.gpkg"
ARQ_EDIF = P / "edificacoes" / "edificacoes_overture-2026-09-23.1_2026_vetorial.gpkg"
COTAS = bx.COTAS
COTAS_FIGURA = (833, 952)
RUMOS = bx.RUMOS
USO = ("USO INTERNO: depende da malha de bairros vetorizada do PDF do mapa da cidade da Prefeitura (janeiro de 2017), que "
       "aguarda autorização da Prefeitura para uso público (ativo TB35, bloqueada). Não vai ao portal, aos painéis nem a "
       "figura do livro até a autorização.")


def slug(t: str) -> str:
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    return "-".join("".join(ch if ch.isalnum() else " " for ch in t).split())


def rumo(dx: float, dy: float) -> str:
    return RUMOS[int(((math.degrees(math.atan2(dy, dx)) + 360 + 22.5) % 360) // 45)]


def meta(caminho: Path, **kw) -> None:
    m = {"produto": caminho.name, "data_processamento": datetime.now(timezone.utc).isoformat(timespec="seconds"), "uso": USO,
         "crs": CRS, "script": SCRIPT, "status": conferencia.STATUS_PENDENTE, "ligado_ao_portal": False,
         "fora_do_git": "data/processed/ é ignorado; não publicar", **kw}
    conferencia.registrar_meta(caminho, m, destino_json=caminho.with_suffix(".json"))


# ---------------------------------------------------------------- 1. faixa
def isolar(ibge: gpd.GeoDataFrame, pref: gpd.GeoDataFrame, bi: str, bp: str) -> gpd.GeoDataFrame:
    """Mesma interseção da rodada A27; um pedaço contínuo por linha, do maior para o menor."""
    for nome, g, col in ((bi, ibge, "NM_BAIRRO"), (bp, pref, "bairro")):
        if nome not in set(g[col]):
            raise SystemExit(f"bairro ausente da malha: {nome!r}")
    a = ibge[["NM_BAIRRO", "geometry"]].rename(columns={"NM_BAIRRO": "bairro_ibge"})
    b = pref[["bairro", "geometry"]].rename(columns={"bairro": "bairro_prefeitura"})
    ov = gpd.overlay(a, b, how="intersection", keep_geom_type=True)
    d = ov[(ov.bairro_ibge == bi) & (ov.bairro_prefeitura == bp)].explode(index_parts=False).reset_index(drop=True)
    if d.empty:
        raise SystemExit(f"sem divergência entre {bi} (IBGE) e {bp} (Prefeitura)")
    d["area_m2"] = d.area
    d = d.sort_values("area_m2", ascending=False).reset_index(drop=True)
    d["parte"] = ["principal"] + [f"secundária {i}" for i in range(1, len(d))]
    return d


def conferir_com_a27(d: gpd.GeoDataFrame, bi: str, bp: str) -> dict:
    """A soma dos pedaços tem de ser a da tabela gravada da rodada A27 (linhas do par, inclusive as somadas)."""
    if not ARQ_CORR.exists():
        return {"aviso": f"{ARQ_CORR.name} ausente: sem conferência"}
    t = pd.read_csv(ARQ_CORR)
    t = t[(t.bairro_ibge == bi) & (t.bairro_prefeitura == bp)]
    gravada = float(t.area_km2.sum() * 1e6)
    dif = abs(gravada - d.area_m2.sum())
    if dif > 1.0:
        raise ValueError(f"área diferente da gravada na rodada A27: {d.area_m2.sum():.1f} × {gravada:.1f} m²")
    return {"area_gravada_m2": gravada, "area_aqui_m2": float(d.area_m2.sum()), "diferenca_m2": dif, "linhas_da_tabela": len(t)}


def descrever(d: gpd.GeoDataFrame) -> dict:
    p = d.geometry.iloc[0]
    c = p.centroid
    cg = gpd.GeoSeries([c], crs=CRS).to_crs(CRS_GEO).iloc[0]
    mrr = p.minimum_rotated_rectangle
    xs, ys = mrr.exterior.coords.xy
    lados = sorted((math.hypot(xs[i + 1] - xs[i], ys[i + 1] - ys[i]) for i in range(2)), reverse=True)
    partes = [{"parte": r.parte, "area_m2": r.area_m2, "area_ha": r.area_m2 / 1e4, "centroide_x": r.geometry.centroid.x,
               "centroide_y": r.geometry.centroid.y, "distancia_a_principal_m": r.geometry.distance(p)} for r in d.itertuples()]
    return {"partes": partes, "area_total_ha": float(d.area_m2.sum() / 1e4), "centroide_31981": [c.x, c.y], "centroide_4674": [cg.x, cg.y],
            "centroide_dentro_da_faixa": bool(p.contains(c)), "caixa_31981": list(p.bounds), "extensao_maior_m": lados[0], "extensao_menor_m": lados[1],
            "vertices": len(p.exterior.coords) - 1, "buracos": len(p.interiors)}


def logradouros(p, raio: float, toque: float) -> pd.DataFrame:
    v = gpd.read_file(ARQ_VIAS, layer="vias", bbox=tuple(p.buffer(raio + 50).bounds)).to_crs(CRS)
    v = v[v.name.notna()].copy()
    v["distancia_m"] = v.distance(p)
    v = v[v.distancia_m <= raio]
    linhas = []
    for nome, g in v.groupby("name"):
        geo = g.union_all()
        dentro = geo.intersection(p).length
        dist = float(g.distancia_m.min())
        rel = "cruza (trecho dentro da faixa)" if dentro > toque else ("tangencia" if dist <= toque else "entorno")
        perto = geo.intersection(p.buffer(toque)) if rel != "entorno" else geo
        ref = (perto if not perto.is_empty else geo).centroid
        linhas.append({"logradouro": nome, "relacao": rel, "comprimento_dentro_m": dentro, "distancia_m": dist,
                       "lado": rumo(ref.x - p.centroid.x, ref.y - p.centroid.y), "ways_osm": ", ".join(str(int(x)) for x in sorted(g.osm_id))})
    t = pd.DataFrame(linhas)
    t["ordem"] = t.relacao.map({"cruza (trecho dentro da faixa)": 0, "tangencia": 1, "entorno": 2})
    return t.sort_values(["ordem", "distancia_m"]).drop(columns="ordem").reset_index(drop=True)


def referencias(p, pd_dir: Path | None, raio: float) -> pd.DataFrame:
    c = p.centroid
    fontes = []
    esc = gpd.read_file(ARQ_ESCOLAS).to_crs(CRS)
    fontes.append(esc.assign(nome=esc["Escola"], tipo="escola (INEP)", base="INEP, catálogo de escolas (IF03, livre)"))
    sau = gpd.read_file(ARQ_SAUDE).to_crs(CRS)
    fontes.append(sau.assign(nome=sau.nome, tipo=sau.tipo_unidade.fillna(sau.categoria).str.lower().radd("saúde: "), base="CNES revisado v4, 2026"))
    caixa = tuple(c.buffer(raio + 100).bounds)
    pol = gpd.read_file(ARQ_OSM, layer="poligonos", bbox=caixa).to_crs(CRS)
    pol = pol[pol.leisure.notna() | pol.amenity.notna()]
    fontes.append(pol.assign(nome=pol.name.fillna("(sem nome)"), tipo=("OSM: " + pol.leisure.fillna(pol.amenity)), base="OpenStreetMap (Geofabrik 2026-10-20)"))
    pts = gpd.read_file(ARQ_OSM, layer="pontos", bbox=caixa).to_crs(CRS)
    pts = pts[pts.name.notna() & (pts.amenity.notna() | pts.leisure.notna() | pts.shop.notna() | pts.place.notna())]
    fontes.append(pts.assign(nome=pts.name, tipo="OSM: " + pts.amenity.fillna(pts.leisure).fillna(pts.shop).fillna(pts.place), base="OpenStreetMap (Geofabrik 2026-10-20)"))
    if pd_dir is not None:  # Plano Diretor 2013 extraído de PDF: TB20/TB30, bloqueadas; só referência no relatório interno
        av = pd_dir / "areas-verdes-e-patrimonio_plano-diretor-uruguaiana_2013_vetorial_extraido-de-pdf.gpkg"
        tp = pd_dir / "toponimia_plano-diretor-uruguaiana_2013_vetorial_extraido-de-pdf.gpkg"
        if av.exists():
            for cam, rot in (("pracas_e_parques", "Plano Diretor: praça/parque"), ("patrimonio_historico", "Plano Diretor: patrimônio histórico")):
                g = gpd.read_file(av, layer=cam).to_crs(CRS)
                fontes.append(g.assign(nome=g.rotulo_no_mapa, tipo=rot, base="Plano Diretor 2013 (TB20, bloqueada)"))
        if tp.exists():
            g = gpd.read_file(tp, layer="nomes_de_lugares").to_crs(CRS)
            fontes.append(g.assign(nome=g.texto, tipo="Plano Diretor: rótulo de " + g.tipo, base="Plano Diretor 2013 (TB30, bloqueada)"))
    t = pd.concat([f[["nome", "tipo", "base", "geometry"]] for f in fontes], ignore_index=True)
    t = gpd.GeoDataFrame(t, geometry="geometry", crs=CRS)
    t["distancia_ao_centroide_m"] = t.distance(c)
    t["distancia_a_faixa_m"] = t.distance(p)
    t["rumo"] = [rumo(g.centroid.x - c.x, g.centroid.y - c.y) for g in t.geometry]
    t = t[t.distancia_ao_centroide_m <= raio]
    return pd.DataFrame(t.drop(columns="geometry")).sort_values("distancia_ao_centroide_m").reset_index(drop=True)


def dentro(p) -> dict:
    """O que há na faixa: setor censitário de 2022, edificações (Overture) e manchas."""
    st = gpd.read_file(ARQ_SETORES, bbox=tuple(p.buffer(20).bounds)).to_crs(CRS)
    st = st.assign(m2=st.intersection(p).area)
    st = st[st.m2 > 1]
    out = {"setores_2022": [{"cd_setor": r.CD_SETOR, "bairro": getattr(r, "NM_BAIRRO", None), "area_na_faixa_m2": r.m2} for r in st.itertuples()]}
    if ARQ_EDIF.exists():
        e = gpd.read_file(ARQ_EDIF, bbox=tuple(p.buffer(10).bounds)).to_crs(CRS)
        e = e[e.centroid.within(p)]
        out["edificacoes_overture"] = {"n": int(len(e)), "area_construida_m2": float(e.area.sum())}
    return out


def enderecos(d: gpd.GeoDataFrame, manchas: dict) -> tuple[pd.DataFrame, dict]:
    """Endereços de domicílio particular (CNEFE 2022) na faixa por mancha cumulativa; população pelo setor (IN10)."""
    u = d.union_all()
    pts = gpd.read_file(bx.ARQ_PONTOS, bbox=tuple(u.buffer(5).bounds)).to_crs(CRS)
    pts = pts[pts.within(u)]
    linhas = [{"cota_cm": "todas (na faixa, com ou sem mancha)", "enderecos": int(len(pts)), "populacao_estimada": float(pts.pop_est_setor.sum()),
               "area_da_mancha_na_faixa_m2": np.nan}]
    for k in COTAS:
        x = pts[pts[f"exp_cum_{k}"]]
        linhas.append({"cota_cm": str(k), "enderecos": int(len(x)), "populacao_estimada": float(x.pop_est_setor.sum()),
                       "area_da_mancha_na_faixa_m2": float(manchas[k].intersection(u).area)})
    info = {"por_parte": {r.parte: int(pts.within(r.geometry).sum()) for r in d.itertuples()},
            "precisao_da_coordenada": pts.NV_GEO_COORD.value_counts().to_dict() if "NV_GEO_COORD" in pts else {},
            "setores_dos_enderecos": sorted(pts.setor_2022.astype(str).unique().tolist()) if "setor_2022" in pts else []}
    return pd.DataFrame(linhas), info


# ---------------------------------------------------------------- 4. PNG de apoio
def figura(arq: Path, d, ibge, pref, manchas, logr: pd.DataFrame, bi: str, bp: str, folga: float) -> None:
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    import estilo as E

    E.aplicar_padrao()
    C = E.CORES
    p = d.geometry.iloc[0]
    x0, y0, x1, y1 = p.bounds  # folga sobre a parte principal (as secundárias, de poucos m², podem ficar fora do quadro)
    q = box(x0 - folga, y0 - folga, x1 + folga, y1 + folga)
    fora = [r for r in d.iloc[1:].itertuples() if not r.geometry.within(q)]
    fig = plt.figure(figsize=(16 * E.CM, 12 * E.CM))
    ax = fig.add_axes([0.015, 0.075, 0.62, 0.83])
    E.eixo_mapa(ax)
    cor_mancha = {833: C["azul"], 952: C["primaria"]}
    for k in COTAS_FIGURA:
        g = manchas[k].intersection(q)
        if not g.is_empty:
            gpd.GeoSeries([g], crs=CRS).plot(ax=ax, color=cor_mancha[k], alpha=0.22 if k == 833 else 0.14, lw=0, zorder=1)
    vias = gpd.read_file(ARQ_VIAS, layer="vias", bbox=q.bounds).to_crs(CRS).clip(q)
    vias.plot(ax=ax, color=C["contexto"], lw=0.7, zorder=2)
    d.iloc[[0]].plot(ax=ax, color=C["amarelo"], alpha=0.55, edgecolor=C["tinta"], lw=0.9, zorder=3)
    if len(d) > 1:
        d.iloc[1:].plot(ax=ax, color=C["amarelo"], edgecolor=C["tinta"], lw=0.9, zorder=3)
    ibge.boundary.clip(q).plot(ax=ax, color=C["primaria"], lw=2.2, zorder=4)
    pref.boundary.clip(q).plot(ax=ax, color=C["destaque"], lw=1.1, ls="--", zorder=5)
    # nomes dos bairros de cada malha, no quadro
    cy = (y0 + y1) / 2
    for g, col, cor, dy, fonte in ((ibge, "NM_BAIRRO", C["primaria"], 28, "IBGE"), (pref, "bairro", C["destaque"], -28, "Prefeitura")):
        for x in (x0 - folga / 2, x1 + folga / 2):  # um rótulo de cada lado da faixa, no bairro de cada malha naquele ponto
            ponto = gpd.GeoSeries(gpd.points_from_xy([x], [cy + dy]), crs=CRS)
            hit = g[g.contains(ponto.iloc[0])]
            if hit.empty:
                continue
            ax.text(x, cy + dy, f"{hit[col].iloc[0]}\n({fonte})", ha="center", va="center", fontsize=E.TAM_TEXTO - 1.5, color=cor,
                    fontweight="bold", zorder=7, linespacing=1.0, bbox=dict(boxstyle="square,pad=0.15", facecolor="white", edgecolor="none", alpha=0.85))
    # rótulos dos logradouros que cruzam ou tangenciam a faixa, ao longo da via, fora da faixa quando possível
    for r in logr[logr.relacao != "entorno"].itertuples():
        g = vias[vias.name == r.logradouro].union_all()
        if g.is_empty:
            continue
        perto = g.intersection(p.buffer(6))
        if perto.is_empty or perto.length < 20:
            perto = g.intersection(p.buffer(25))
        seg = max(getattr(perto, "geoms", [perto]), key=lambda s: s.length)
        (ax_, ay_), (bx_, by_) = seg.coords[0], seg.coords[-1]
        ang = math.degrees(math.atan2(by_ - ay_, bx_ - ax_))
        ang = ang - 180 if ang > 90 else (ang + 180 if ang < -90 else ang)
        mid = seg.interpolate(0.5, normalized=True)
        nx, ny = -math.sin(math.radians(ang)), math.cos(math.radians(ang))
        s = 1 if (mid.x + 9 * nx - p.centroid.x) ** 2 + (mid.y + 9 * ny - p.centroid.y) ** 2 > (mid.x - 9 * nx - p.centroid.x) ** 2 + (mid.y - 9 * ny - p.centroid.y) ** 2 else -1
        ax.text(mid.x + s * 11 * nx, mid.y + s * 11 * ny, r.logradouro, rotation=ang, rotation_mode="anchor", ha="center", va="center",
                fontsize=E.TAM_TEXTO - 1.5, color=C["tinta"], zorder=8, bbox=dict(boxstyle="square,pad=0.08", facecolor="white", edgecolor="none", alpha=0.85))
    ax.set_xlim(q.bounds[0], q.bounds[2])
    ax.set_ylim(q.bounds[1], q.bounds[3])
    # escala em metros (a do estilo rotula em km inteiros)
    bxs, bys = q.bounds[0] + 0.05 * (q.bounds[2] - q.bounds[0]), q.bounds[1] + 0.05 * (q.bounds[3] - q.bounds[1])
    h = 0.012 * (q.bounds[3] - q.bounds[1])
    for i, cor in enumerate((C["tinta"], "white")):
        ax.add_patch(plt.Rectangle((bxs + i * 50, bys), 50, h, facecolor=cor, edgecolor=C["tinta"], lw=0.5, zorder=20))
    for xx, t in ((bxs, "0"), (bxs + 50, "50"), (bxs + 100, "100 m")):
        ax.text(xx, bys + 1.8 * h, t, ha="center", va="bottom", fontsize=E.TAM_TEXTO - 2, color=C["tinta"], zorder=20,
                bbox=dict(boxstyle="square,pad=0.1", facecolor="white", edgecolor="none", alpha=0.85))
    E.seta_norte(ax, pos=(0.94, 0.93))
    E.nota_crs(ax)
    # legenda à direita
    lg = fig.add_axes([0.655, 0.075, 0.33, 0.83])
    lg.axis("off")
    area = d.area_m2.sum() / 1e4
    h_ = [Patch(facecolor=C["amarelo"], alpha=0.55, edgecolor=C["tinta"], lw=0.9, label=f"faixa em divergência ({E.num(area, 2)} ha):\n{bi} no IBGE,\n{bp} na Prefeitura"),
          Line2D([], [], color=C["primaria"], lw=2.2, label="limite de bairro, IBGE (Censo 2022)"),
          Line2D([], [], color=C["destaque"], lw=1.1, ls="--", label="limite de bairro, Prefeitura\n(mapa da cidade, 2017)"),
          Line2D([], [], color=C["contexto"], lw=0.7, label="logradouro (OpenStreetMap)"),
          Patch(facecolor=C["azul"], alpha=0.22, lw=0, label="mancha do SGB, cota de 833 cm"),
          Patch(facecolor=C["primaria"], alpha=0.14, lw=0, label="mancha do SGB, cota de 952 cm\n(acumulada)")]
    lg.legend(handles=h_, loc="upper left", fontsize=E.TAM_TEXTO - 1, frameon=False, handlelength=2.2, labelspacing=0.9)
    lg.text(0.0, 0.30, "USO INTERNO — apoio à conferência no terreno.\nA malha da Prefeitura, vetorizada do PDF,\naguarda autorização (ativo TB35, bloqueada):\n"
            "não usar no livro, no portal nem nos painéis.", fontsize=E.TAM_TEXTO - 1.5, color=C["destaque"], fontweight="bold", va="top")
    nota = "Sem pontos de endereço."
    if fora:
        nota += "\n" + "\n".join(f"Parte secundária de {E.num(r.area_m2, 1)} m², {E.milhar(round(r.geometry.distance(p)))} m\na {rumo(r.geometry.centroid.x - p.centroid.x, r.geometry.centroid.y - p.centroid.y)} da faixa: fora do quadro." for r in fora)
    lg.text(0.0, 0.10, nota, fontsize=E.TAM_TEXTO - 1.5, color=C["tinta2"], va="top")
    fig.text(0.015, 0.95, f"Faixa {bi} (IBGE) × {bp} (Prefeitura)", fontsize=E.TAM_TEXTO + 1, fontweight="bold", color=C["tinta"], va="bottom")
    E.rodape(fig, "Fontes: IBGE, bairros do Censo 2022; Prefeitura de Uruguaiana, mapa da cidade (2017, não oficial);\n"
             "© OpenStreetMap (ODbL), Geofabrik 2026-10-20; SGB (2023), manchas por cota.")
    arq.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(arq, dpi=E.DPI)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--malha-prefeitura", required=True, type=Path, help="GeoPackage extraído do PDF (camada bairros), fora do repositório")
    ap.add_argument("--bairro-ibge", required=True)
    ap.add_argument("--bairro-prefeitura", required=True)
    ap.add_argument("--plano-diretor", type=Path, help="pasta das camadas do Plano Diretor 2013 (fora do repositório): só referências no relatório")
    ap.add_argument("--raio-logradouros-m", type=float, default=200.0, help="logradouros do entorno até esta distância da faixa")
    ap.add_argument("--tolerancia-toque-m", type=float, default=5.0, help="até esta distância o logradouro tangencia a faixa")
    ap.add_argument("--raio-referencias-m", type=float, default=800.0, help="pontos de referência até esta distância do centroide")
    ap.add_argument("--folga-figura-m", type=float, default=200.0)
    ap.add_argument("--figura", type=Path, help="PNG de apoio (fora do repositório)")
    a = ap.parse_args()
    if not a.malha_prefeitura.exists():
        raise SystemExit(f"ausente: {a.malha_prefeitura}")
    area = bx.carregar_area_estudo().to_crs(CRS)
    cod = str(area["codarea"].iloc[0])
    ibge = gpd.read_file(bx.ARQ_IBGE).to_crs(CRS)
    pref = gpd.read_file(a.malha_prefeitura, layer="bairros").to_crs(CRS)  # reprojeção explícita
    for g in (ibge, pref):
        g["geometry"] = g.geometry.buffer(0)
    d = isolar(ibge, pref, a.bairro_ibge, a.bairro_prefeitura)
    conf = conferir_com_a27(d, a.bairro_ibge, a.bairro_prefeitura)
    desc = descrever(d)
    p = d.geometry.iloc[0]
    cen = ec.carregar_cenarios(ee.ARQ_COTAS, "cotas_inundacao", "cota_cm").to_crs(CRS)  # manchas cumulativas, como no estudo
    manchas = {int(k): g for k, g in zip(cen.valor, cen.geometry)}
    logr = logradouros(p, a.raio_logradouros_m, a.tolerancia_toque_m)
    refs = referencias(p, a.plano_diretor, a.raio_referencias_m)
    cont = dentro(p)
    end, info_end = enderecos(d, manchas)

    nome = f"faixa-divergencia_{slug(a.bairro_ibge)}-x-{slug(a.bairro_prefeitura)}_ibge-prefeitura_2022-2017"
    SAIDA.mkdir(parents=True, exist_ok=True)
    arq_g = SAIDA / f"{nome}_partes.gpkg"
    d[["parte", "bairro_ibge", "bairro_prefeitura", "area_m2", "geometry"]].to_file(arq_g, driver="GPKG", layer="faixa")
    meta(arq_g, codigo_ibge=cod, descricao="pedaços da divergência entre os dois bairros, do maior para o menor", conferencia_com_a27=conf, **desc)
    for t, suf, desc_t in ((logr, "logradouros", "logradouros do OSM que cruzam, tangenciam ou cercam a faixa"),
                           (refs, "referencias", "pontos de referência das bases já baixadas, com distância ao centroide e à faixa"),
                           (end, "enderecos-por-cota", "endereços de domicílio particular (CNEFE 2022) na faixa por mancha cumulativa; população estimada pelo setor (pop_est_setor, critério do IN10)")):
        arq = SAIDA / f"{nome}_{suf}.csv"
        t.to_csv(arq, index=False)
        meta(arq, codigo_ibge=cod, descricao=desc_t, **({"enderecos": info_end, "dentro_da_faixa": cont} if suf == "enderecos-por-cota" else {}))
    if a.figura:
        figura(a.figura, d, ibge, pref, manchas, logr, a.bairro_ibge, a.bairro_prefeitura, a.folga_figura_m)
    print(json.dumps({"conferencia_com_a27": conf, **desc, "dentro": cont, "enderecos": end.to_dict("records"), "info_enderecos": info_end,
                      "logradouros": logr.to_dict("records"), "referencias": refs.head(25).to_dict("records")}, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
