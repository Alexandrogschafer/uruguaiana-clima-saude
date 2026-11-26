"""
Favelas e Comunidades Urbanas (FCU) do Censo Demográfico 2022, IBGE — rodada A76.

O IBGE substituiu "aglomerados subnormais" por "favelas e comunidades urbanas" (Nota
Metodológica nº 01/2024). Este script baixa, da área de divulgação do IBGE, os arquivos
nacionais (polígonos, unidades não setorizadas, planilha de setores e a apresentação) e,
para comparação, os aglomerados subnormais de 2010 e 2019, e diz se o município pedido
tem alguma unidade delimitada. "Não tem" é resultado válido e fica registrado.

Regras de coleta do projeto (as mesmas de scripts/download/documentos_licencas_fontes.py,
cujo coletor é reutilizado): pausa mínima de 2 s por servidor contada do fim da
requisição anterior, agente identificado, robots.txt consultado (404/410 = sem restrição),
401/403/429 registrados e não contornados. Idempotente: arquivo existente não é baixado
de novo (use --forcar). Cada arquivo baixado ganha um .json irmão com URL, data de
acesso, status, tamanho e sha256.

Uso:
    python scripts/download/favelas_comunidades_urbanas_ibge.py --codigo-ibge 4322400
    python scripts/download/favelas_comunidades_urbanas_ibge.py --codigo-ibge 4322400 --so-verificar
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "download"))
import documentos_licencas_fontes as coleta  # noqa: E402  (coletor com pausa, robots.txt e agente identificado)

PASTA = RAIZ / "data" / "raw" / "vetor" / "favelas-comunidades-urbanas_ibge_2022"
SAIDA_VERIFICACAO = RAIZ / "data" / "processed" / "favelas-comunidades-urbanas_ibge_2022_verificacao-municipio.json"
UA = "uruguaiana-clima-saude/0.1 (pesquisa academica; favelas e comunidades urbanas; python-requests)"

FCU = "https://ftp.ibge.gov.br/Censos/Censo_Demografico_2022/Favelas_e_comunidades_urbanas_Resultados_do_universo"
# (nome local, URL, descrição); os nomes são os da fonte
ALVOS = [
    ("poligonos_FCUs_shp.zip", f"{FCU}/arquivos_vetoriais/poligonos_FCUs_shp.zip",
     "polígonos das favelas e comunidades urbanas de 2022, Brasil (shapefile)"),
    ("FCUs_nao_setorizadas_shp_20260410.zip", f"{FCU}/arquivos_vetoriais/FCUs_nao_setorizadas_shp_20260410.zip",
     "favelas e comunidades urbanas não setorizadas (atualização de 10/04/2026)"),
    ("FavelaseComunidadesUrbanas2022Setores_20250417.xlsx", f"{FCU}/Anexos/FavelaseComunidadesUrbanas2022Setores_20250417.xlsx",
     "planilha de setores censitários de favelas e comunidades urbanas"),
    ("FavelasComunidadesUrbanas_Apresentacao_20250417.pdf", f"{FCU}/Anexos/FavelasComunidadesUrbanas_Apresentacao_20250417.pdf",
     "apresentação de divulgação dos resultados do universo (17/04/2025)"),
]
# SIDRA (API de valores): número de FCU (9883), população residente (9884) e domicílios (9887),
# para o município, a UF e o Brasil. Os níveis por unidade de FCU não são consultados: a
# descrição da tabela (desctabela) respondeu 403 na rodada A76 e não foi contornada; a conta
# por unidade sai da soma dos setores (Agregados por Setores), que fecha com o total municipal.
SIDRA = "https://apisidra.ibge.gov.br/values/t/{t}/{nivel}/v/all/p/all"


def alvos_sidra(codigo: str) -> list[tuple[str, str, str]]:
    niveis = {"municipio": f"n6/{codigo}", "uf": f"n3/{codigo[:2]}", "brasil": "n1/all"}
    return [(f"sidra_{t}_{k}_{codigo if k == 'municipio' else (codigo[:2] if k == 'uf' else 'br')}.json",
             SIDRA.format(t=t, nivel=v), f"SIDRA, tabela {t}, nível {k}")
            for t in (9883, 9884, 9887) for k, v in niveis.items()]


# Comparação com os recortes anteriores: aglomerados subnormais do Censo 2010 e a
# classificação preliminar de 2019 (fora do censo). Pasta própria, para não misturar.
PASTA_AGSN = RAIZ / "data" / "raw" / "vetor" / "aglomerados-subnormais_ibge_2010-2019"
A10 = "https://ftp.ibge.gov.br/Censos/Censo_Demografico_2010/Aglomerados_subnormais/Primeiros_resultados"
A19 = "https://geoftp.ibge.gov.br/organizacao_do_territorio/tipologias_do_territorio/aglomerados_subnormais/resultados_preliminares_2019"
ALVOS_AGSN = [
    ("SHPs_AglomeradosSubnormais2010_Limites.zip", f"{A10}/SHPs_AglomeradosSubnormais2010_Limites.zip",
     "limites dos aglomerados subnormais do Censo 2010 (shapefile)"),
    ("Setores_Censitarios_agsn_2010.zip", f"{A10}/Setores_Censitarios_agsn_2010.zip",
     "setores censitários de aglomerados subnormais do Censo 2010"),
    ("base_grafica_20200519_110000.zip", f"{A19}/base_grafica_20200519_110000.zip",
     "aglomerados subnormais 2019, classificação preliminar (base gráfica)"),
    ("base_tabular_20200519_110000.zip", f"{A19}/base_tabular_20200519_110000.zip",
     "aglomerados subnormais 2019, classificação preliminar (base tabular)"),
    ("leia_me_agsn_2019.pdf", f"{A19}/leia_me.pdf", "leia-me da classificação preliminar de 2019"),
]


def agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def baixar(c: coleta.Coletor, alvos, pasta: Path, forcar: bool) -> list[dict]:
    res = []
    for nome, url, desc in alvos:
        try:
            res.append(c.baixar(url, pasta / nome, desc, forcar))
        except Exception as e:  # rede instável no IBGE: registra e segue
            logging.error("%s: %s", url, e)
            res.append({"url": url, "situacao": f"falha: {e}"})
    return res


def ler_shp_zip(zp: Path):
    """Lê o(s) shapefile(s) de dentro do zip sem extrair para a árvore do projeto."""
    import geopandas as gpd
    with zipfile.ZipFile(zp) as z:
        shps = [n for n in z.namelist() if n.lower().endswith(".shp")]
    return {s: gpd.read_file(f"zip://{zp}!{s}") for s in shps}


def colunas_municipio(df) -> list[str]:
    return [c for c in df.columns if any(k in c.upper() for k in ("CD_MUN", "COD_MUN", "CD_GEOCMU", "CD_GEOCODM", "GEOCODIGO", "CD_MUNIC"))]


def verificar(codigo: str, pasta: Path) -> dict:
    out = {"codigo_ibge": codigo, "data_verificacao": agora(), "arquivos": {}}
    for zp in sorted(pasta.glob("*.zip")) + sorted(PASTA_AGSN.glob("*.zip")):
        for shp, g in ler_shp_zip(zp).items():
            cols = colunas_municipio(g)
            info = {"feicoes_total": int(len(g)), "colunas": list(g.columns), "colunas_de_municipio": cols}
            if cols:
                col = cols[0]
                cod = g[col].astype(str).str[:7]
                info["municipios_distintos"] = int(cod.nunique())
                info["feicoes_do_municipio"] = int((cod == codigo).sum())
                info["municipios_distintos_uf"] = int(cod[cod.str[:2] == codigo[:2]].nunique())
                info["feicoes_uf"] = int((cod.str[:2] == codigo[:2]).sum())
            out["arquivos"][f"{zp.name}!{shp}"] = info
    for xp in sorted(pasta.glob("*.xlsx")):
        import pandas as pd
        abas = pd.read_excel(xp, sheet_name=None, dtype=str)
        for aba, t in abas.items():
            hits = int(t.apply(lambda s: s.astype(str).str.startswith(codigo)).to_numpy().sum())
            out["arquivos"][f"{xp.name}!{aba}"] = {"linhas": int(len(t)), "celulas_com_codigo": hits,
                                                   "colunas": list(t.columns)[:30]}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--codigo-ibge", required=True)
    ap.add_argument("--pasta", type=Path, default=PASTA)
    ap.add_argument("--forcar", action="store_true")
    ap.add_argument("--so-verificar", action="store_true", help="não baixa; só lê o que já está em disco")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    coleta.UA = UA
    c = coleta.Coletor()
    c.s.headers["User-Agent"] = UA
    c.script = "scripts/download/favelas_comunidades_urbanas_ibge.py"
    if not a.so_verificar:
        a.pasta.mkdir(parents=True, exist_ok=True)
        res = (baixar(c, ALVOS, a.pasta, a.forcar) + baixar(c, alvos_sidra(a.codigo_ibge), a.pasta, a.forcar)
               + baixar(c, ALVOS_AGSN, PASTA_AGSN, a.forcar))
        print(json.dumps(res, ensure_ascii=False, indent=1))
        logging.info("%d requisições", c.n)
    v = verificar(a.codigo_ibge, a.pasta)
    v["fonte"] = FCU
    SAIDA_VERIFICACAO.parent.mkdir(parents=True, exist_ok=True)
    SAIDA_VERIFICACAO.write_text(json.dumps(v, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(v, ensure_ascii=False, indent=1)[:4000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
