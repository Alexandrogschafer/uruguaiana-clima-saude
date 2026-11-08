"""
AdaptaBrasil MCTI — índices de risco climático por município, por setor
estratégico, no ano de referência ("presente") e nas projeções.

Fonte: a API pública que alimenta a plataforma https://sistema.adaptabrasil.mcti.gov.br
(base https://sistema.adaptabrasil.mcti.gov.br/api, conferida em 2026-11-07
no código da própria plataforma; sem cadastro):
    GET /hierarquia                                        árvore de indicadores
    GET /mapa-dados/{UF}/municipio/{indicador}/{ano}/{cenario}   valores por município
cenario = "null" no ano presente; nos anos projetados, cada setor tem seus
próprios ids de cenário (ex.: recursos hídricos 49/50 = SSP2-4.5/SSP5-8.5;
saúde 35/36 = RCP4.5/8.5; biodiversidade 51/52 = aquecimento global de
1,5/2,0 °C), lidos da hierarquia.

Nível 2 da hierarquia = índice de risco de cada impacto (ex.: "Risco de
estresse hídrico"); nível 3 = seus componentes (ameaça, exposição,
vulnerabilidade...). O script baixa os níveis pedidos em --niveis (padrão
2 e 3), para todos os anos e cenários de cada indicador, e guarda a linha do
município. Uma chamada por indicador/ano/cenário traz a UF inteira.

Saídas:
    data/raw/adaptabrasil/hierarquia.json
    data/processed/risco-climatico_adaptabrasil_atual_municipal.csv (+ .json)

Uso:
    python scripts/download/risco_adaptabrasil.py --codigo-ibge 4322400
"""

import argparse
import json
import logging
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("risco_adaptabrasil")

RAIZ = Path(__file__).resolve().parents[2]
DIR_RAW = RAIZ / "data" / "raw" / "adaptabrasil"
DIR_PROC = RAIZ / "data" / "processed"
API = "https://sistema.adaptabrasil.mcti.gov.br/api"
HEADERS = {"User-Agent": "uruguaiana-clima-saude/1.0 (pesquisa academica)"}
URL_IBGE = "https://servicodados.ibge.gov.br/api/v1/localidades/municipios/{}"
PAUSA_S = 0.3  # gentileza com o servidor


def get_json(s: requests.Session, caminho: str):
    for t in range(3):
        try:
            r = s.get(API + caminho, timeout=180)
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as erro:
            if t == 2:
                raise
            logger.warning("%s: %s — nova tentativa", caminho, erro)
            time.sleep(2 * (t + 1))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--niveis", nargs="+", type=int, default=[2, 3])
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()
    DIR_RAW.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.headers.update(HEADERS)
    uf = requests.get(URL_IBGE.format(a.codigo_ibge), headers=HEADERS, timeout=60).json()[
        "microrregiao"]["mesorregiao"]["UF"]["sigla"]

    p_hier = DIR_RAW / "hierarquia.json"
    if a.forcar or not p_hier.exists():
        p_hier.write_text(json.dumps(get_json(s, "/hierarquia"), ensure_ascii=False), encoding="utf-8")
    hier = json.loads(p_hier.read_text(encoding="utf-8"))
    por_id = {int(x["id"]): x for x in hier}  # ids vêm ora como número, ora como texto

    def setor(x):  # sobe até o nível 1
        while x["level"] > 1:
            x = por_id[int(x["indicator_id_master"])]
        return x

    def cenarios(x):  # o cenário fica no nível 1 (setor) quando o indicador não traz o seu
        c = x.get("scenarios") or setor(x).get("scenarios") or []
        return [i["value"] for i in c if isinstance(i, dict)]

    # rótulo de cada cenário pelo id: cada setor tem os seus (RCP4.5/8.5, SSP2-4.5/5-8.5, SWL 1,5/2,0 °C)
    rotulo = {None: "presente"}
    for x in hier:
        for c in (x.get("scenarios") or []):
            if isinstance(c, dict):
                m = re.search(r"(SSP\d-\d\.\d|RCP\d\.\d|SWL\s?\d\.\d|\d,\d\s?°C)", c.get("description") or "")
                rotulo[c["value"]] = f"{c.get('label')} ({m.group(1) if m else 'sem sigla'})"

    linhas, falhas = [], []
    alvos = [x for x in hier if x["level"] in a.niveis and x.get("years")]
    logger.info("%d indicadores nos níveis %s", len(alvos), a.niveis)
    for x in alvos:
        anos = sorted(x["years"])
        for ano in anos:
            cens = [None] if ano == anos[0] else cenarios(x)
            for cen in cens:
                caminho = f"/mapa-dados/{uf}/municipio/{x['id']}/{ano}/{'null' if cen is None else cen}"
                try:
                    dados = get_json(s, caminho)
                except Exception as erro:  # um indicador falhar não para o resto
                    falhas.append({"caminho": caminho, "erro": str(erro)[:200]})
                    continue
                for d in dados:
                    if str(d.get("geocod_ibge")) == a.codigo_ibge:
                        st = setor(x)
                        linhas.append({
                            "setor": st["shortname"], "nivel": x["level"], "indicador_id": x["id"],
                            "indicador": x["shortname"], "indicador_pai": por_id[int(x["indicator_id_master"])]["shortname"],
                            "ano": ano, "ano_referencia_presente": anos[0],
                            "cenario_id": cen, "cenario": rotulo.get(cen, str(cen)),
                            "valor": d.get("value"), "classe": d.get("rangelabel"),
                            "maior_e_pior": x.get("pessimist") == 1,
                        })
                time.sleep(PAUSA_S)
    df = pd.DataFrame(linhas)
    destino = DIR_PROC / "risco-climatico_adaptabrasil_atual_municipal.csv"
    df.to_csv(destino, index=False)
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    destino.with_suffix(".json").write_text(json.dumps({
        "fonte": "AdaptaBrasil MCTI — Sistema de Informações e Análises sobre Impactos das Mudanças Climáticas",
        "api": API, "rotas": ["/hierarquia", "/mapa-dados/{UF}/municipio/{indicador}/{ano}/{cenario}"],
        "codigo_ibge": a.codigo_ibge, "uf": uf, "niveis": a.niveis, "data_acesso": agora[:10],
        "data_processamento_utc": agora,
        "licenca": "CC BY-SA (conforme registros AdaptaBrasil no catálogo BIG/INPE; a plataforma não traz "
                   "licença na API)",
        "cenarios": {str(k): v for k, v in rotulo.items()},
        "anos_referencia_por_setor": {setor(x)["shortname"]: sorted(x["years"])
                                      for x in hier if x["level"] == 2 and x.get("years")},
        "falhas": falhas, "n_linhas": len(df),
        "transformacao": "linha do município em cada chamada por UF; valores e classes como publicados "
                         "(índices de 0 a 1)",
        "script": "scripts/download/risco_adaptabrasil.py",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Gravado %s (%d linhas, %d falhas)", destino.relative_to(RAIZ), len(df), len(falhas))


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s", erro)
        sys.exit(1)
