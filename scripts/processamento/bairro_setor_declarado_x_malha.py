"""Bairro pelo setor declarado no endereço (CNEFE 2022) × bairro pela malha que contém o ponto (rodada A36).

Duas regras: os mapas usam a malha de bairros do IBGE (agregação dos setores de 2022); a tabela de exposição por
bairro do IN10 usa o setor declarado em cada endereço do CNEFE. Este roteiro mede quanto as duas regras divergem na
cidade inteira e o efeito no IN10, sem alterá-lo.

Decisão do responsável (2026-11-28, registrada no lote 112; apuração do lote 111): a regra de bairro adotada pelo
livro é a (b), o polígono da malha de bairros do IBGE 2022 que contém o endereço; a figura 9.3 do livro é a
fig_9-3b_exposicao-por-bairro-malha (item renumerado em 2026-11-28; era 9.4, fig_9-4b). A decisão vale para o livro; o IN10 segue com a regra (a) e com a conferência
no QGIS pendente. O texto da decisão fica em DECISAO_LIVRO e vai aos .json da tabela (b) e dos pares de bairros.

Setor declarado: o COD_SETOR do registro do CNEFE é o código PRELIMINAR de 2022. Ele é levado ao código de divulgação
pela ligação oficial do histórico de formação dos setores (a mesma do roteiro dinamica_populacional_2022.py). Quando
o preliminar se dividiu em mais de um setor de divulgação, o registro não diz em qual parte o endereço está: esses
endereços ficam sem comparação possível (o roteiro antigo escolhia a parte pelo ponto, o que tornaria a comparação
circular).

1. Todos os endereços do CNEFE com coordenada (todas as espécies, contadas por registro: o mesmo código de endereço
   se repete quando o endereço tem mais de uma espécie; à parte, a espécie 1, universo do IN10):
   setor declarado × setor da malha de 2022 que contém o ponto; bairro de cada um; pares de bairros trocados.
2. Hipótese de resíduo de 2010: nos endereços em que o setor declarado não contém o ponto, o polígono de 2010 com o
   mesmo código contém?
3. Exposição por bairro (espécie 1, mancha cumulativa, população do setor repartida pelos endereços, como o IN10) nas
   duas regras: (a) setor declarado, o IN10 como está (o roteiro confere que reproduz o IN10); (b) bairro da malha que
   contém o ponto. A versão (b) é gravada como produto paralelo; o IN10 não é alterado.

Código IBGE lido de config/area_estudo.geojson. CRS de trabalho EPSG:31981 (o CNEFE vem em EPSG:4674).
Uso: .venv/bin/python scripts/processamento/bairro_setor_declarado_x_malha.py
"""
from __future__ import annotations

import json
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "processamento"))
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
import conferencia  # noqa: E402  (lote 102: o .json não apaga a conferência do responsável)
import dinamica_populacional_comum as c  # noqa: E402

CRS, CRS_CNEFE = "EPSG:31981", "EPSG:4674"
SCRIPT = "scripts/processamento/bairro_setor_declarado_x_malha.py"
P = RAIZ / "data" / "processed"
ARQ_CNEFE_DIR = RAIZ / "data" / "raw" / "cache_dinamica_populacional" / "cnefe_2022"
ARQ_SETORES_22 = c.CAMADAS / "populacao-setores_ibge-censo_2022_setor.gpkg"  # a mesma do IN10 (CD_SETOR, NM_BAIRRO, pop)
ARQ_SETORES_10 = RAIZ / "data" / "raw" / "vetor" / "setores-censitarios_ibge_2010_vetorial.gpkg"
ARQ_BAIRROS = P / "bairros" / "bairros_ibge_2022_vetorial.gpkg"
ARQ_PONTOS = P / "exposicao_inundacao" / "enderecos-exposicao-inundacao_sgb-ibge-cnefe_2022_pontos.gpkg"
ARQ_IN10 = RAIZ / "docs" / "exposicao_inundacao" / "tabelas" / "bairros-expostos-por-cota_sgb-ibge-cnefe_2022_bairro.csv"
SAIDA = P / "exposicao_inundacao"
NOME = "bairro-setor-declarado-x-malha_ibge-cnefe_2022"
NOME_B = "bairros-expostos-por-cota-pela-malha_sgb-ibge-cnefe_2022_bairro"
NOME_CMP = "bairros-expostos-por-cota-setor-declarado-x-malha_sgb-ibge-cnefe_2022_bairro-cota"
COTAS = (833, 952, 1205, 1252)
SEM_SETOR_RURAL = "(sem bairro — setor rural)"  # rótulo do IN10
FORA_MALHA = "(fora da malha de bairros)"
LIMIAR_PCT, LIMIAR_END = 1.0, 50
# lote 112: decisão do responsável sobre a regra de bairro do livro (gravada nos .json da tabela (b) e dos pares)
DECISAO_LIVRO = {
    "data": "2026-11-28",
    "registrada_em": "lote 112",
    "decidido_por": "responsável",
    "regra_adotada_pelo_livro": "(b) bairro pela malha: o polígono da malha de bairros do IBGE 2022 que contém o endereço",
    "alcance": ("regra adotada pelo livro (capítulo 9; a figura 9.3 do livro é a fig_9-3b_exposicao-por-bairro-malha; "
                 "item renumerado em 2026-11-28, era 9.4, fig_9-4b). "
                "Não é troca de regra do IN10 para todo e qualquer uso: o IN10 segue com a regra (a), o setor declarado "
                "no endereço."),
    "apuracao": ("lote 111 (09_registro_de_trabalho/relatorios_claude_code/lote_111_bairro_regra_fig94.md): os números "
                 "de bairro impressos no capítulo 9, na cota de 1.252 cm, são os da tabela (b)"),
    "continua_pendente": "conferência do IN10 no QGIS (fora desta decisão)",
}


def meta(caminho: Path, **kw) -> None:
    m = {"produto": caminho.name, "data_processamento": datetime.now(timezone.utc).isoformat(timespec="seconds"), "crs": CRS,
         "script": SCRIPT, "status": conferencia.STATUS_PENDENTE, "ligado_ao_portal": False,
         "fora_do_git": "data/processed/ é ignorado; não publicar", **kw}
    conferencia.registrar_meta(caminho, m, destino_json=caminho.with_suffix(".json"))


def dentro_de(pts: gpd.GeoDataFrame, pol: gpd.GeoDataFrame, campo: str) -> pd.Series:
    """Código do polígono que contém cada ponto (o primeiro, se o ponto cair numa divisa comum)."""
    j = gpd.sjoin(pts[["geometry"]], pol[[campo, "geometry"]], how="left", predicate="within")
    j = j[~j.index.duplicated(keep="first")]
    return j[campo].reindex(pts.index)


def ler_cnefe(cod: str) -> tuple[gpd.GeoDataFrame, dict]:
    arq = next(iter(sorted(ARQ_CNEFE_DIR.glob(f"{cod}_*.zip"))), None)
    if arq is None:
        raise FileNotFoundError(f"CNEFE do município {cod} ausente em {ARQ_CNEFE_DIR}: rode scripts/processamento/dinamica_populacional_2022.py")
    with zipfile.ZipFile(arq) as z:
        nome = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        df = pd.read_csv(z.open(nome), sep=";", dtype=str,
                         usecols=["COD_UNICO_ENDERECO", "COD_SETOR", "LATITUDE", "LONGITUDE", "NV_GEO_COORD", "COD_ESPECIE"])
    n = len(df)
    lat, lon = pd.to_numeric(df.LATITUDE.str.replace(",", "."), errors="coerce"), pd.to_numeric(df.LONGITUDE.str.replace(",", "."), errors="coerce")
    com = lat.notna() & lon.notna() & (lat != 0) & (lon != 0)
    df = df[com].copy()
    pts = gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(lon[com], lat[com]), crs=CRS_CNEFE).to_crs(CRS)  # reprojeção explícita
    pts["setor_preliminar"] = pts.COD_SETOR.str[:15]
    return pts, {"arquivo": str(arq.relative_to(RAIZ)), "registros": n, "sem_coordenada": int((~com).sum())}


def main() -> None:
    area = c.carregar_area_estudo()
    cod = str(area["codarea"].iloc[0])
    pts, info = ler_cnefe(cod)

    # ---------------- setor declarado: preliminar -> divulgação pela ligação oficial
    h = c.historico_setores(cod)[["GEOCODIGO_2022_PRELIMINAR", "GEOCODIGO_2022_DIVULGAÇÃO"]].drop_duplicates()
    lig = h.groupby("GEOCODIGO_2022_PRELIMINAR")["GEOCODIGO_2022_DIVULGAÇÃO"].agg(lambda s: sorted(set(s)))
    destinos = pts.setor_preliminar.map(lig)
    pts["setor_declarado"] = destinos.map(lambda d: d[0] if isinstance(d, list) and len(d) == 1 else None)
    pts["motivo_sem_comparacao"] = np.select(
        [destinos.isna(), destinos.map(lambda d: isinstance(d, list) and len(d) > 1)],
        ["setor preliminar sem ligação no histórico", "setor preliminar dividido em mais de um setor de divulgação (o registro não diz a parte)"], "")

    # ---------------- setor e bairro que contêm o ponto
    s22 = gpd.read_file(ARQ_SETORES_22).to_crs(CRS)
    s10 = gpd.read_file(ARQ_SETORES_10).to_crs(CRS)
    bai = gpd.read_file(ARQ_BAIRROS).to_crs(CRS)
    pts["setor_que_contem"] = dentro_de(pts, s22, "CD_SETOR")
    pts.loc[pts.setor_que_contem.isna() & (pts.motivo_sem_comparacao == ""), "motivo_sem_comparacao"] = "ponto fora da malha de setores de 2022"
    pts["setor_2010_que_contem"] = dentro_de(pts, s10, "cd_setor")
    nm = s22.set_index("CD_SETOR").NM_BAIRRO
    pts["bairro_pelo_setor_declarado"] = pts.setor_declarado.map(nm).fillna(SEM_SETOR_RURAL).where(pts.setor_declarado.notna())
    pts["bairro_pela_malha"] = dentro_de(pts, bai, "NM_BAIRRO").fillna(FORA_MALHA)
    ok = pts.motivo_sem_comparacao == ""
    pts["setor_diverge"] = ok & (pts.setor_declarado != pts.setor_que_contem)
    sem = lambda s: s.where(~s.isin([SEM_SETOR_RURAL, FORA_MALHA]), "(sem bairro)")  # noqa: E731
    pts["bairro_muda"] = ok & (sem(pts.bairro_pelo_setor_declarado) != sem(pts.bairro_pela_malha))
    # hipótese de resíduo de 2010: o polígono de 2010 com o código do registro (preliminar) ou com o de divulgação contém o ponto?
    pts["declarado_contem_em_2010_codigo_do_registro"] = pts.setor_preliminar == pts.setor_2010_que_contem
    pts["declarado_contem_em_2010_codigo_de_divulgacao"] = pts.setor_declarado == pts.setor_2010_que_contem

    # população pelo critério do IN10 (espécie 1): população do setor declarado repartida entre os seus endereços
    exp = gpd.read_file(ARQ_PONTOS).to_crs(CRS).set_index("COD_UNICO_ENDERECO")
    pts["pop_est_setor"] = pts.COD_UNICO_ENDERECO.map(exp.pop_est_setor).where(pts.COD_ESPECIE == "1")

    def resumo(t: gpd.GeoDataFrame, rot: str) -> dict:
        tc = t[t.motivo_sem_comparacao == ""]
        dv = tc[tc.setor_diverge]
        r = {"universo": rot, "enderecos_com_coordenada": int(len(t)), "sem_comparacao": int((t.motivo_sem_comparacao != "").sum()),
             "sem_comparacao_por_motivo": t.loc[t.motivo_sem_comparacao != "", "motivo_sem_comparacao"].value_counts().to_dict(),
             "comparados": int(len(tc)), "setor_declarado_diferente": int(len(dv)), "pct_diferente": 100 * len(dv) / len(tc) if len(tc) else np.nan,
             "mudam_de_bairro": int(tc.bairro_muda.sum()), "pct_mudam_de_bairro": 100 * tc.bairro_muda.sum() / len(tc) if len(tc) else np.nan,
             "divergentes_contidos_em_2010_codigo_do_registro": int(dv.declarado_contem_em_2010_codigo_do_registro.sum()),
             "divergentes_contidos_em_2010_codigo_de_divulgacao": int(dv.declarado_contem_em_2010_codigo_de_divulgacao.sum()),
             "divergentes_contidos_em_2010_algum": int((dv.declarado_contem_em_2010_codigo_do_registro | dv.declarado_contem_em_2010_codigo_de_divulgacao).sum()),
             "divergentes_com_codigo_do_registro_existente_em_2010": int(dv.setor_preliminar.isin(set(s10.cd_setor)).sum())}
        for k in ("codigo_do_registro", "codigo_de_divulgacao", "algum"):
            r[f"pct_divergentes_contidos_em_2010_{k}"] = 100 * r[f"divergentes_contidos_em_2010_{k}"] / len(dv) if len(dv) else np.nan
        if "pop_est_setor" in t and t.pop_est_setor.notna().any():
            r["pop_dos_que_mudam_de_bairro"] = float(tc.loc[tc.bairro_muda, "pop_est_setor"].sum())
        return r

    todos = resumo(pts, "todas as espécies")
    esp1 = pts[pts.COD_ESPECIE == "1"]
    um = resumo(esp1, "espécie 1 (domicílio particular, universo do IN10)")
    # pares de bairros trocados (malha -> setor declarado), espécie 1 com população; todas as espécies só contagem
    pares = []
    for rot, t in (("espécie 1", esp1), ("todas as espécies", pts)):
        g = t[t.bairro_muda].groupby(["bairro_pela_malha", "bairro_pelo_setor_declarado"]).agg(
            enderecos=("COD_UNICO_ENDERECO", "size"), pop_estimada=("pop_est_setor", "sum")).reset_index()
        g["universo"] = rot
        pares.append(g.sort_values("enderecos", ascending=False))
    pares = pd.concat(pares, ignore_index=True)
    pares.loc[pares.universo != "espécie 1", "pop_estimada"] = np.nan
    arq = SAIDA / f"{NOME}_pares-de-bairros.csv"
    pares[["universo", "bairro_pela_malha", "bairro_pelo_setor_declarado", "enderecos", "pop_estimada"]].to_csv(arq, index=False)
    meta(arq, codigo_ibge=cod, decisao_regra_bairro_livro=DECISAO_LIVRO,
         descricao="pares de bairros trocados entre as regras (bairro pela malha -> bairro pelo setor declarado); população só na espécie 1, pelo critério do IN10",
         resumo=[todos, um], cnefe=info)
    # por setor: onde se concentram os divergentes (espécie 1)
    por_setor = esp1[esp1.setor_diverge].groupby(["setor_declarado", "setor_que_contem", "bairro_pelo_setor_declarado", "bairro_pela_malha"]).agg(
        enderecos=("COD_UNICO_ENDERECO", "size"), pop_estimada=("pop_est_setor", "sum"),
        contidos_em_2010_pelo_codigo_do_registro=("declarado_contem_em_2010_codigo_do_registro", "sum")).reset_index().sort_values("enderecos", ascending=False)
    arq = SAIDA / f"{NOME}_setores.csv"
    por_setor.to_csv(arq, index=False)
    meta(arq, codigo_ibge=cod, descricao="espécie 1: endereços cujo setor declarado não os contém, por par setor declarado × setor que contém")

    # ---------------- exposição por bairro nas duas regras (espécie 1)
    um_por_codigo = pts[pts.COD_ESPECIE == "1"].set_index("COD_UNICO_ENDERECO")  # o código se repete entre espécies; na espécie 1 é único
    exp["bairro_b"] = exp.index.map(um_por_codigo.bairro_pela_malha)
    if exp.bairro_b.isna().any():  # endereço da camada do IN10 sem coordenada no bruto: não deve acontecer
        raise ValueError(f"{int(exp.bairro_b.isna().sum())} endereços do IN10 sem bairro pela malha")
    tabs = {}
    for regra, col in (("a", "bairro"), ("b", "bairro_b")):
        linhas = []
        for k in COTAS:
            e = exp[exp[f"exp_cum_{k}"]]
            b = e.groupby(col).agg(enderecos=("pop_est_setor", "size"), pop_estimada=("pop_est_setor", "sum")).sort_values("enderecos", ascending=False)
            b["pct_dos_enderecos_expostos"] = 100 * b.enderecos / len(e)
            b["enderecos_do_bairro"] = b.index.map(exp.groupby(col).size())
            b["pct_do_bairro_exposto"] = 100 * b.enderecos / b.enderecos_do_bairro
            linhas.append(b.rename_axis("bairro").reset_index().assign(cota_cm=k, posicao=range(1, len(b) + 1)))
        tabs[regra] = pd.concat(linhas)[["cota_cm", "posicao", "bairro", "enderecos", "pop_estimada", "pct_dos_enderecos_expostos", "enderecos_do_bairro", "pct_do_bairro_exposto"]]
    # conferência: a regra (a) reproduz o IN10
    in10 = pd.read_csv(ARQ_IN10)
    k10 = in10.merge(tabs["a"], on=["cota_cm", "bairro"], suffixes=("", "_aqui"))
    if len(k10) != len(in10) or (k10.enderecos != k10.enderecos_aqui).any() or (k10.pop_estimada - k10.pop_estimada_aqui).abs().max() > 0.06:
        raise ValueError("a regra (a) não reproduz o IN10")
    conf_in10 = {"linhas_in10": len(in10), "linhas_iguais": len(k10), "maior_diferenca_pop": float((k10.pop_estimada - k10.pop_estimada_aqui).abs().max())}
    arq_b = SAIDA / f"{NOME_B}.csv"
    tabs["b"].round(1).to_csv(arq_b, index=False)
    meta(arq_b, codigo_ibge=cod, regra="(b) bairro pela malha: polígono de bairro do IBGE 2022 que contém o endereço",
         produto_paralelo_de=str(ARQ_IN10.relative_to(RAIZ)), atencao=("Regra de bairro adotada pelo livro (decisão do responsável de 2026-11-28, lote 112; ver decisao_regra_bairro_livro). "
                 "O IN10 segue com a regra (a), o setor declarado no endereço, e com a conferência no QGIS pendente."),
         decisao_regra_bairro_livro=DECISAO_LIVRO,
         definicao_exposicao="cumulativa (união das manchas de cota <= X), como o IN10", metodo_populacao="população do setor 2022 (declarado) repartida igualmente entre os endereços do setor, como o IN10",
         rotulo_sem_bairro=f"{FORA_MALHA}: endereço fora de todo polígono de bairro (zona rural)", conferencia_regra_a=conf_in10)
    # comparação por bairro e cota
    cols = ["cota_cm", "bairro", "enderecos", "pop_estimada"]
    cmp = tabs["a"][cols].merge(tabs["b"][cols], on=["cota_cm", "bairro"], how="outer", suffixes=("_a_setor_declarado", "_b_malha")).fillna(0)
    cmp["dif_enderecos_b_menos_a"] = cmp.enderecos_b_malha - cmp.enderecos_a_setor_declarado
    cmp["dif_pop_b_menos_a"] = cmp.pop_estimada_b_malha - cmp.pop_estimada_a_setor_declarado
    base = cmp.enderecos_a_setor_declarado.where(cmp.enderecos_a_setor_declarado > 0, cmp.enderecos_b_malha)
    cmp["dif_enderecos_pct"] = 100 * cmp.dif_enderecos_b_menos_a / base
    cmp["destaque"] = (cmp.dif_enderecos_pct.abs() > LIMIAR_PCT) | (cmp.dif_enderecos_b_menos_a.abs() > LIMIAR_END)
    for x in ("enderecos_a_setor_declarado", "enderecos_b_malha", "dif_enderecos_b_menos_a"):
        cmp[x] = cmp[x].astype(int)
    cmp = cmp.sort_values(["cota_cm", "enderecos_a_setor_declarado"], ascending=[True, False]).reset_index(drop=True)
    arq = SAIDA / f"{NOME_CMP}.csv"
    cmp.round(2).to_csv(arq, index=False)
    meta(arq, codigo_ibge=cod, descricao="exposição por bairro e cota nas duas regras: (a) setor declarado no endereço (IN10, como está) e (b) polígono de bairro que contém o endereço",
         destaque=f"|diferença| > {LIMIAR_PCT:g} % dos endereços do bairro na regra (a) ou > {LIMIAR_END} endereços", conferencia_regra_a=conf_in10)

    print(json.dumps({"cnefe": info, "todas_as_especies": todos, "especie_1": um, "conferencia_in10": conf_in10,
                      "pares_especie_1": pares[pares.universo == "espécie 1"].head(10).to_dict("records"),
                      "pares_todas": pares[pares.universo == "todas as espécies"].head(10).to_dict("records"),
                      "setores_top": por_setor.head(12).to_dict("records"),
                      "destaques": cmp[cmp.destaque].to_dict("records")}, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
