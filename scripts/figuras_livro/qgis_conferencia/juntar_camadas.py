"""Projeto do QGIS de conferência das figuras pendentes do livro (rodada A24), passo 1: junta as camadas.

Lê, SOMENTE LEITURA, os arquivos dos ativos PD03, PD07, IN10, IN14, IN15, IN16, IN19, IN20, IN23, IN32 e IN33
(config/paineis_ativos.csv) e as camadas de origem das tabelas, e grava UM .gpkg novo em EPSG:31981
na pasta de destino (fora do git). Não toca em portal, painéis nem em projeto .qgz existente.

- Tabelas sem geometria (PD03, IN14, IN15, IN20, IN10) entram como tabelas do .gpkg.
- IN14/IN15 também entram como polígonos: uma feição por linha da tabela, com a geometria
  refeita pelas mesmas regras de scripts/processamento/exposicao_inundacao_estimativas_oficiais.py
  (manchas cumulativas = união das cotas <= X; FEPAM recortada no limite; "na cidade" = setores 2022
  urbanos do distrito-sede) e a área recalculada ao lado da área publicada.
- IN16 (PNG) é refeito em vetor (contornos S1–S4, A1–A3, FEPAM e mancha de 1.252 cm) e o PNG é copiado.
- IN10 entra também ligado aos polígonos dos bairros (colunas por cota).
- Nenhum ponto de endereço (CNEFE) entra no projeto.

Rodada A36: --data põe a data no nome do .gpkg (o de 2026-11-08 não é tocado). Entram também, no 9.2, a série corrigida
das rodadas A33/A35 (a que a figura gerada por script fig_9-2 usa: sem a ponte, o aterro e a margem do rio, e sem água sem
ligação no domínio), as máscaras da correção e as tabelas da curva corrigida; no 9.4, a exposição por bairro pela regra
da malha (produto paralelo da A36, que não substitui o IN10) e a comparação com o setor declarado.

Código IBGE lido de config/area_estudo.geojson (nada fixo de município).
Uso: .venv/bin/python scripts/figuras_livro/qgis_conferencia/juntar_camadas.py --destino PASTA_NOVA_OU_VAZIA [--data AAAA-MM-DD]
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
import conferencia  # noqa: E402  (lote 102: o .json não apaga a conferência do responsável)
from recorte_municipio import carregar_area_estudo  # noqa: E402  referência única do recorte

CRS = "EPSG:31981"  # SIRGAS 2000 / UTM 21S, padrão do projeto: área e sobreposição medidas em metros
ATIVOS = ("PD03", "PD07", "IN10", "IN14", "IN15", "IN16", "IN19", "IN20", "IN23", "IN32", "IN33")
# IN19 (A25), IN32 e IN33 (A26): os pontos cinza da figura 9.2 (radar e óptico 2017–2024 na área urbana; cenas novas 2016–2026)
NOME_GPKG = "conferencia-livro_varias-fontes_{data}_vetorial.gpkg"  # rodada A36: a data vem de --data

P = RAIZ / "data" / "processed"
ARQ = {
    "bairros": P / "bairros" / "bairros_ibge_2022_vetorial.gpkg",
    "setores_2022": P / "dinamica_populacional" / "populacao-setores_ibge-censo_2022_setor.gpkg",
    "cotas": RAIZ / "data" / "raw" / "vetor" / "cotas-inundacao_sgb_atual_vetorial.gpkg",
    "setorizacao": RAIZ / "data" / "raw" / "vetor" / "setorizacao-risco_sgb_atual_vetorial.geojson",
    "areas_risco": P / "conferencia_fontes_inundacao" / "populacao-areas-de-risco_ibge_2018_recorte-municipio.gpkg",
    "fepam": P / "conferencia_fontes_inundacao" / "area-diretamente-atingida_fepam_2024-05_recorte-municipio-e-vizinhos.gpkg",
    "retangulo_sgb": P / "agua_observada_sentinel_area_urbana" / "area-urbana_sgb_2023_retangulo.gpkg",
}
# A36: série corrigida (A33/A35) e regra de bairro pela malha (A36). Derivados dos ativos IN19/IN23/IN32/IN33 e IN10;
# não têm código próprio no registro
COR = P / "agua_observada_sentinel_corrigida"
ARQ_A36 = {
    "serie_corrigida": COR / "agua-observada-corrigida-area-urbana_sentinel_2016-2026_10m.gpkg",
    "mascaras": COR / "mascaras-ponte-aterro-margem_osm-sentinel_atual_10m.gpkg",
    "componentes": COR / "componentes-da-inundacao-em-terra_sentinel_2016-2026_cena.csv",
    "curva_corrigida": COR / "curva-nivel-x-area-corrigida_sentinel-ana_2016-2026_ponto.csv",
    "nivel_equivalente": COR / "nivel-equivalente-das-manchas-corrigido_sentinel-sgb_2016-2026_cota.csv",
    "in10_pela_malha": P / "exposicao_inundacao" / "bairros-expostos-por-cota-pela-malha_sgb-ibge-cnefe_2022_bairro.csv",
    "in10_regras": P / "exposicao_inundacao" / "bairros-expostos-por-cota-setor-declarado-x-malha_sgb-ibge-cnefe_2022_bairro-cota.csv",
}


def ler_ativos() -> dict[str, dict]:
    t = pd.read_csv(RAIZ / "config" / "paineis_ativos.csv", dtype=str).fillna("")
    t = t[t["id"].isin(ATIVOS)].set_index("id")
    faltam = set(ATIVOS) - set(t.index)
    if faltam:
        raise SystemExit(f"ativos ausentes em paineis_ativos.csv: {sorted(faltam)}")
    out = {}
    for i in ATIVOS:
        arqs = [RAIZ / a.strip() for a in t.loc[i, "arquivo_origem"].split(";") if a.strip()]  # ";" separa arquivos do mesmo ativo
        for arq in arqs:
            if not arq.exists():
                raise FileNotFoundError(f"{i}: {arq}")
        out[i] = {"nome": t.loc[i, "nome"], "arquivo": arqs[0], "arquivos": arqs}
    return out


def sem_geometria(df: pd.DataFrame) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(df, geometry=gpd.GeoSeries([None] * len(df)), crs=None)


def gravar(gpkg: Path, nome: str, g: gpd.GeoDataFrame, registro: list) -> None:
    if g.crs is not None:
        assert g.crs.to_string() == CRS, (nome, g.crs)
    if g.geometry.notna().any():
        g.to_file(gpkg, layer=nome, driver="GPKG")
    else:  # tabela pura: gravada sem coluna de geometria (o QGIS abre como tabela)
        pyogrio.write_dataframe(pd.DataFrame(g.drop(columns=g.geometry.name)), gpkg, layer=nome, driver="GPKG")
    registro.append({"camada": nome, "feicoes": len(g)})
    print(f"  {nome}: {len(g)}")


def cumulativas(cotas: gpd.GeoDataFrame, lim) -> tuple[gpd.GeoDataFrame, dict]:
    """Mancha cumulativa de cada cota = união das cotas <= ela (regra do estudo).
    Devolve a versão recortada no limite municipal (só exibição, como nas figuras) e, à parte, as geometrias
    sem recorte: é sobre elas que as tabelas IN14/IN15 medem a área (o dado do SGB cobre também a outra margem)."""
    linhas, inteiras = [], {}
    for v in sorted(cotas.cota_cm.unique()):
        geo = cotas[cotas.cota_cm <= v].geometry.buffer(0).union_all()
        inteiras[int(v)] = geo
        tr = float(cotas.loc[cotas.cota_cm == v, "tr_anos"].iloc[0])
        linhas.append({"cota_cm": int(v), "tr_anos": tr, "area_km2_sem_recorte": geo.area / 1e6, "geometry": geo.intersection(lim)})
    g = gpd.GeoDataFrame(linhas, crs=CRS)
    g["area_km2_no_limite"] = g.area / 1e6
    return g, inteiras


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--destino", required=True, type=Path, help="pasta de dados do projeto do QGIS (nova ou vazia)")
    ap.add_argument("--data", default=datetime.now().date().isoformat(), help="data no nome do .gpkg (AAAA-MM-DD)")
    a = ap.parse_args()
    dest = a.destino
    nome_gpkg = NOME_GPKG.format(data=a.data)
    gpkg = dest / nome_gpkg
    for k, arq in ARQ_A36.items():
        if not arq.exists():
            raise FileNotFoundError(f"{k}: {arq}")
    if gpkg.exists():
        raise SystemExit(f"já existe, não sobrescrevo: {gpkg}")
    dest.mkdir(parents=True, exist_ok=True)

    ativos = ler_ativos()
    area = carregar_area_estudo().to_crs(CRS)
    cod = str(area["codarea"].iloc[0])
    lim = area.union_all()
    reg: list = []
    print(f"município {cod}; gravando {gpkg}")

    # ------------------------------------------------ referência
    gravar(gpkg, "ref_limite_municipal", area[["codarea", "geometry"]], reg)
    bai = gpd.read_file(ARQ["bairros"]).to_crs(CRS)
    gravar(gpkg, "ref_bairros_ibge_2022", bai, reg)

    # ------------------------------------------------ 5.2 pirâmides (PD03: tabela municipal)
    gravar(gpkg, "pd03_piramide_etaria_tabela", sem_geometria(pd.read_csv(ativos["PD03"]["arquivo"])), reg)

    # ------------------------------------------------ 5.4 variação intraurbana (PD07)
    pd07 = gpd.read_file(ativos["PD07"]["arquivo"], layer="areas_comparaveis_2010_2022").to_crs(CRS)
    pd07["area_ha_recalculada"] = pd07.area / 1e4
    gravar(gpkg, "pd07_areas_comparaveis_2010_2022", pd07, reg)

    # ------------------------------------------------ 9.2 água por satélite (IN23 camadas, IN20 tabela)
    for cam in ("agua_total", "agua_ligada_ao_rio", "inundacao_em_terra"):
        g = gpd.read_file(ativos["IN23"]["arquivo"], layer=cam).to_crs(CRS)
        g["area_km2_geometria_inteira"] = g.area / 1e6  # inclui a margem argentina; area_km2 do produto é só o lado brasileiro no retângulo
        gravar(gpkg, f"in23_{cam}", g, reg)
    ret = gpd.read_file(ARQ["retangulo_sgb"]).to_crs(CRS)
    gravar(gpkg, "in23_retangulo_area_urbana_sgb", ret, reg)
    gravar(gpkg, "in20_curva_nivel_area_tabela", sem_geometria(pd.read_csv(ativos["IN20"]["arquivo"])), reg)
    # IN19: água das cenas boas de radar 2017–2024 na área urbana = os pontos cinza ("já existentes") da figura 9.2
    for cam in ("agua_total", "agua_ligada_ao_rio", "inundacao_em_terra"):
        g = gpd.read_file(ativos["IN19"]["arquivo"], layer=cam).to_crs(CRS)
        g["area_km2_geometria_inteira"] = g.area / 1e6
        gravar(gpkg, f"in19_{cam}", g, reg)
    # IN32 (óptico 2017–2024, área urbana) e IN33 (cenas novas 2016–2026, radar e óptico): as demais fontes dos pontos cinza
    fontes_92 = [("in32", ativos["IN32"]["arquivo"])] + [
        (f"in33_{'radar' if 'sentinel1' in a.name else 'optico'}", a) for a in ativos["IN33"]["arquivos"]]
    for pref, arq in fontes_92:
        for cam in ("agua_total", "agua_ligada_ao_rio", "inundacao_em_terra"):
            g = gpd.read_file(arq, layer=cam).to_crs(CRS)
            g["area_km2_geometria_inteira"] = g.area / 1e6
            gravar(gpkg, f"{pref}_{cam}", g, reg)

    # A33/A35: série corrigida (a versão do livro é "sem ponte e margem") e máscaras; uma feição por cena
    for cam in ("inundacao_em_terra_sem_ponte_e_margem", "inundacao_em_terra_sem_ponte"):
        g = gpd.read_file(ARQ_A36["serie_corrigida"], layer=cam).to_crs(CRS)
        gravar(gpkg, f"a35_{cam}", g, reg)
    for cam in ("ponte", "aterro", "margem_do_rio"):
        gravar(gpkg, f"a35_mascara_{cam}", gpd.read_file(ARQ_A36["mascaras"], layer=cam).to_crs(CRS), reg)
    gravar(gpkg, "a35_componentes_por_cena_tabela", sem_geometria(pd.read_csv(ARQ_A36["componentes"])), reg)
    gravar(gpkg, "a35_curva_nivel_area_corrigida_tabela", sem_geometria(pd.read_csv(ARQ_A36["curva_corrigida"])), reg)
    gravar(gpkg, "a35_nivel_equivalente_corrigido_tabela", sem_geometria(pd.read_csv(ARQ_A36["nivel_equivalente"])), reg)

    # ------------------------------------------------ 9.3 delimitações (IN14, IN15, IN16)
    cotas = gpd.read_file(ARQ["cotas"], layer="cotas_inundacao").to_crs(CRS)
    cum, cum_inteiras = cumulativas(cotas, lim)
    gravar(gpkg, "in16_manchas_sgb_cumulativas", cum, reg)

    st = gpd.read_file(ARQ["setores_2022"]).to_crs(CRS)
    sede = st.loc[st["pop"].idxmax(), "CD_DIST"]  # distrito-sede = o do setor mais populoso (regra dos scripts do estudo)
    cidade = st[(st.SITUACAO == "Urbana") & (st.CD_DIST == sede)].union_all()

    def fonte(arq, campo_mun, atributo, prefixo=None, recortar=False):
        g = gpd.read_file(arq).to_crs(CRS)  # fontes em graus (4326/4674): reprojetar antes de recortar e medir
        g = g[g[campo_mun].astype(str).str.startswith(cod)].copy()
        if g.empty:
            raise ValueError(f"{arq.name}: nenhuma feição do município {cod}")
        g["geometry"] = g.geometry.buffer(0)
        if recortar:
            g["geometry"] = g.geometry.intersection(lim)
        g = g.sort_values(atributo)
        if prefixo:  # mesmo rótulo curto do script do estudo (último grupo de dígitos): S1–S4, A1–A3
            g["rotulo"] = [prefixo + str(int(re.findall(r"\d+", str(v))[-1][-4:])) for v in g[atributo]]
        g["area_km2_recalculada"] = g.area / 1e6
        return g

    seto = fonte(ARQ["setorizacao"], "cd_geocmu", "num_setor", "S")
    aris = fonte(ARQ["areas_risco"], "GEO_MUN", "GEO_BATER", "A")
    fep = fonte(ARQ["fepam"], "cd_mun", "cd_mun", recortar=True)
    gravar(gpkg, "in16_setorizacao_risco_sgb_2014", seto, reg)
    gravar(gpkg, "in16_areas_de_risco_ibge_2018", aris, reg)
    gravar(gpkg, "in16_area_atingida_fepam_2024_municipio", fep, reg)
    fep_c = fep.copy()
    fep_c["geometry"] = fep_c.geometry.intersection(cidade)
    fep_c["area_km2_recalculada"] = fep_c.area / 1e6
    gravar(gpkg, "in16_area_atingida_fepam_2024_cidade", fep_c, reg)

    # uma feição por linha das tabelas IN15/IN14, na ordem das tabelas
    t15 = pd.read_csv(ativos["IN15"]["arquivo"])
    t14 = pd.read_csv(ativos["IN14"]["arquivo"]).add_prefix("in14_").rename(columns={"in14_linha": "linha"})
    geo = {f"cheia de {v} cm": g_ for v, g_ in cum_inteiras.items()}  # sem recorte: mesma base de área das tabelas
    geo["área diretamente atingida (maio de 2024), na cidade"] = fep_c.union_all()
    geo["área diretamente atingida (maio de 2024), no município"] = fep.union_all()
    geo["setorização de risco"] = seto.union_all()
    geo["áreas de risco (2018)"] = aris.union_all()
    faltam = set(t15.linha) - set(geo)
    if faltam:
        raise ValueError(f"linhas da IN15 sem geometria: {faltam}")
    d = t15.merge(t14, on="linha", how="left", validate="1:1")
    d = gpd.GeoDataFrame(d, geometry=[geo[x] for x in d.linha], crs=CRS)
    d.insert(0, "ordem", range(1, len(d) + 1))
    d["area_km2_recalculada"] = d.area / 1e6
    d["dif_area_km2"] = d.area_km2_recalculada - d.area_km2
    gravar(gpkg, "in14_in15_delimitacoes_por_linha", d, reg)
    gravar(gpkg, "in15_delimitacoes_contagem_tabela", sem_geometria(t15), reg)
    gravar(gpkg, "in14_tres_metodos_tabela", sem_geometria(pd.read_csv(ativos["IN14"]["arquivo"])), reg)
    png = ativos["IN16"]["arquivo"]
    shutil.copy2(png, dest / png.name)
    if png.with_suffix(".json").exists():
        shutil.copy2(png.with_suffix(".json"), dest / png.with_suffix(".json").name)

    # ------------------------------------------------ 9.4 exposição por bairro (IN10)
    t10 = pd.read_csv(ativos["IN10"]["arquivo"])
    gravar(gpkg, "in10_bairros_expostos_tabela", sem_geometria(t10), reg)
    larg = t10.pivot(index="bairro", columns="cota_cm", values=["posicao", "enderecos", "pop_estimada", "pct_do_bairro_exposto"])
    larg.columns = [f"{v}_{c}" for v, c in larg.columns]
    larg = larg.reset_index()
    b10 = bai.merge(larg, left_on="NM_BAIRRO", right_on="bairro", how="left")
    sem_poligono = sorted(set(t10.bairro) - set(bai.NM_BAIRRO))
    b10["na_tabela_in10"] = b10.bairro.notna()
    gravar(gpkg, "in10_bairros_expostos_por_cota", b10.drop(columns="bairro"), reg)
    # A36: regra (b), bairro pela malha (produto paralelo, NÃO substitui o IN10), e a comparação das duas regras
    gravar(gpkg, "a36_bairros_expostos_pela_malha_tabela", sem_geometria(pd.read_csv(ARQ_A36["in10_pela_malha"])), reg)
    cmp = pd.read_csv(ARQ_A36["in10_regras"])
    gravar(gpkg, "a36_setor_declarado_x_malha_tabela", sem_geometria(cmp), reg)
    c1252 = cmp[cmp.cota_cm == 1252].drop(columns="cota_cm").add_suffix("_1252").rename(columns={"bairro_1252": "bairro"})
    b36 = bai.merge(c1252, left_on="NM_BAIRRO", right_on="bairro", how="left").drop(columns="bairro")
    gravar(gpkg, "a36_diferenca_entre_regras_1252", b36, reg)

    # ------------------------------------------------ metadados (irmão .json)
    meta = {
        "produto": nome_gpkg,
        "data_processamento": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "codigo_ibge": cod, "crs": CRS, "status": "apoio à conferência no QGIS (rodadas A24 a A26; A36: série corrigida e regra de bairro pela malha)",
        "script": str(Path(__file__).relative_to(RAIZ)),
        "ativos": {k: {"nome": v["nome"], "arquivos": [str(a.relative_to(RAIZ)) for a in v["arquivos"]]} for k, v in ativos.items()},
        "camadas_de_origem": {k: str(v.relative_to(RAIZ)) for k, v in {**ARQ, **ARQ_A36}.items()},
        "transformacao": "reprojeção para EPSG:31981; manchas SGB cumulativas (união das cotas <= X) recortadas no limite; "
                         "setorização SGB e áreas de risco IBGE filtradas pelo código do município, buffer(0); FEPAM recortada "
                         "no limite e, na linha 'na cidade', nos setores 2022 urbanos do distrito-sede; IN10 ligado aos bairros pelo nome; "
                         "áreas recalculadas em EPSG:31981 ao lado das publicadas; sem pontos de endereço",
        "bairros_da_in10_sem_poligono": sem_poligono,
        "distrito_sede": str(sede),
        "camadas": reg,
        "fora_do_git": "derivado de data/processed/ (ignorado); não publicar",
    }
    conferencia.registrar_meta(dest / nome_gpkg, meta, destino_json=(dest / nome_gpkg).with_suffix(".json"), indent=1)
    print("ok;", len(reg), "camadas; bairros da IN10 sem polígono:", sem_poligono)


if __name__ == "__main__":
    try:
        main()
    except (FileNotFoundError, ValueError) as e:
        raise SystemExit(f"erro: {e}")
