"""
INDEC (Argentina) — Censo Nacional de Población, Hogares y Viviendas 2022,
resultados definitivos, quadros por província em
https://www.indec.gob.ar/Nivel4/Tema/2/41/165 (xlsx em /ftp/cuadros/poblacion/).

Recortes obtidos (não são a mesma coisa):
  1. DEPARTAMENTO — quadro "est_c4" (Cuadro 4.7.N): população total por sexo
     registrado ao nascer e idade simples (0 a 100 e mais).
  2. GOBIERNO LOCAL (município) — quadro "gobierno_local_c1": só total de
     viviendas e população (em viviendas particulares, colectivas e em
     situação de rua), sem sexo e idade.
O INDEC não publica quadro por LOCALIDAD (aglomerado urbano) nesses
resultados; a cidade de Paso de los Libres fica dentro do gobierno local
de mesmo nome, que inclui área rural.

Saídas:
    data/raw/indec_censo2022/{quadros}.xlsx
    data/processed/populacao-sexo-idade_indec-censo_2022_departamento.csv (+ .json)
    data/processed/populacao_indec-censo_2022_gobierno-local.csv (+ .json)

Uso:
    python scripts/download/populacao_indec_censo2022.py --provincia corrientes --departamento "Paso de los Libres"
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("populacao_indec_censo2022")

RAIZ = Path(__file__).resolve().parents[2]
DIR_RAW = RAIZ / "data" / "raw" / "indec_censo2022"
DIR_PROC = RAIZ / "data" / "processed"
BASE = "https://www.indec.gob.ar/ftp/cuadros/poblacion/"
HEADERS = {"User-Agent": "uruguaiana-clima-saude/1.0 (pesquisa academica)"}
# sufixo numérico das planilhas por província (Corrientes = 7 nos nomes do INDEC)
SUFIXO = {"corrientes": "7"}


def baixar(nome: str, forcar: bool) -> Path:
    destino = DIR_RAW / nome
    if destino.exists() and not forcar:
        return destino
    r = requests.get(BASE + nome, headers=HEADERS, timeout=120)
    r.raise_for_status()
    if "html" in r.headers.get("content-type", ""):
        raise RuntimeError(f"{nome}: o servidor devolveu HTML")
    destino.write_bytes(r.content)
    logger.info("Baixado %s (%d bytes)", nome, len(r.content))
    return destino


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provincia", default="corrientes")
    ap.add_argument("--departamento", default="Paso de los Libres")
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()
    DIR_RAW.mkdir(parents=True, exist_ok=True)
    suf = SUFIXO[a.provincia]
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    comum = {"fonte": "INDEC — Censo 2022, resultados definitivos", "pagina": "https://www.indec.gob.ar/Nivel4/Tema/2/41/165",
             "data_acesso": agora[:10], "data_processamento_utc": agora, "licenca": "dados públicos do INDEC (citar a fonte)",
             "script": "scripts/download/populacao_indec_censo2022.py"}

    # 1) departamento, sexo × idade
    p = baixar(f"c2022_{a.provincia}_est_c4_{suf}.xlsx", a.forcar)
    abas = pd.read_excel(p, header=None, sheet_name=None)
    # os títulos usam espaço não separável (\xa0): normaliza antes de comparar
    alvo_tit = f"departamento {a.departamento}".lower()
    achados = [(s, d) for s, d in abas.items()
               if len(d) > 1 and alvo_tit in str(d.iloc[1, 0]).replace("\xa0", " ").lower()]
    if not achados:
        raise RuntimeError(f"departamento '{a.departamento}' não encontrado em {p.name}")
    aba, df = achados[0]
    corpo = df.iloc[4:].copy()
    corpo = corpo[corpo[1].apply(lambda v: str(v).strip().replace("-", "0").isdigit())]
    tab = pd.DataFrame({"idade": corpo[0].astype(str).str.strip(),
                        "total": pd.to_numeric(corpo[1].replace("-", 0)),
                        "mulheres": pd.to_numeric(corpo[2].replace("-", 0)),
                        "homens": pd.to_numeric(corpo[3].replace("-", 0))})
    tab["tipo_linha"] = tab["idade"].map(lambda s: "total" if s == "Total" else ("grupo" if "-" in s else "idade_simples"))
    tab.insert(0, "departamento", a.departamento)
    d1 = DIR_PROC / "populacao-sexo-idade_indec-censo_2022_departamento.csv"
    tab.to_csv(d1, index=False)
    tot = tab[tab.tipo_linha == "total"].iloc[0]
    d1.with_suffix(".json").write_text(json.dumps({**comum, "quadro": f"{p.name} / {aba}",
        "recorte": "DEPARTAMENTO (não é a cidade)", "total": int(tot.total), "mulheres": int(tot.mulheres),
        "homens": int(tot.homens),
        "transformacao": "linhas Total, grupos quinquenais e idades simples do quadro; '-' = 0; o INDEC "
                         "redistribui a categoria X de sexo e exclui a população em situação de rua deste quadro",
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    # 2) gobiernos locales do departamento (total, sem sexo e idade)
    p2 = baixar(f"c2022_{a.provincia}_gobierno_local_c1.xlsx", a.forcar)
    g = pd.read_excel(p2, header=None, sheet_name="Cuadro 1.7")
    cab = ["cod_jurisdicao", "jurisdicao", "cod_gobierno_local", "categoria", "gobierno_local", "viviendas",
           "populacao", "viviendas_particulares", "populacao_viv_particulares", "viviendas_colectivas",
           "populacao_viv_colectivas", "populacao_situacao_rua"]
    g = g.iloc[6:, :12]
    g.columns = cab
    g = g[pd.to_numeric(g["cod_gobierno_local"], errors="coerce").notna()]
    # o quadro não traz o departamento; os gobiernos locales do departamento são escolhidos pelo
    # código (Paso de los Libres 180294, Bonpland 180280, Tapebicuá 180301 — conferidos no quadro)
    alvo = {"Paso de los Libres": [180294, 180280, 180301]}.get(a.departamento)
    if alvo:
        g = g[g["cod_gobierno_local"].astype(int).isin(alvo)]
    d2 = DIR_PROC / "populacao_indec-censo_2022_gobierno-local.csv"
    g.replace("-", 0).to_csv(d2, index=False)
    d2.with_suffix(".json").write_text(json.dumps({**comum, "quadro": p2.name,
        "recorte": "GOBIERNO LOCAL (município); não há recorte por localidad urbana nem sexo/idade",
        "transformacao": "linhas dos gobiernos locales selecionados; '-' = 0",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(tab.head(3).to_string(index=False)); print(g.to_string(index=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s", erro)
        sys.exit(1)
