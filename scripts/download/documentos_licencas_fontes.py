"""
Coleta de páginas e documentos que declaram licença ou direitos de fontes de terceiros,
e da documentação oficial de coleções (ex.: MapBiomas Coleção 10). Rodada A74.

Só levanta e guarda o que a fonte publica: não interpreta licença nem altera registro de
autorização. Cada arquivo baixado ganha um .json irmão com URL, data de acesso, status,
tipo de conteúdo, tamanho e sha256.

Regras de coleta do projeto:
    - pausa mínima de 2 s entre requisições ao mesmo servidor;
    - agente identificado;
    - robots.txt consultado antes da primeira requisição a cada servidor (404/410 = sem
      restrição, RFC 9309); caminho proibido não é pedido;
    - sem contornar bloqueio: 401/403/429 interrompem o alvo e ficam registrados.
Idempotente: arquivo já existente não é baixado de novo (use --forcar).

Uso:
    python scripts/download/documentos_licencas_fontes.py            # alvos fixos
    python scripts/download/documentos_licencas_fontes.py --so mapbiomas
    python scripts/download/documentos_licencas_fontes.py --url URL --nome arquivo.html --pasta /tmp/x
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import requests

RAIZ = Path(__file__).resolve().parents[2]
PASTA_PADRAO = RAIZ / "data" / "raw" / "documentos"
PAUSA_S = 2.0
UA = "uruguaiana-clima-saude/0.1 (pesquisa academica; levantamento de licencas de fontes; python-requests)"
TIMEOUT = 60

# (grupo, nome do arquivo, URL, descrição). As URLs são as páginas e documentos que a
# própria fonte publica; a lista é a da rodada A74.
MB = "https://brasil.mapbiomas.org/wp-content/uploads/sites/4"
RG = "https://rigeo.sgb.gov.br/server/api/core"
GP = "https://geoportal.sgb.gov.br/server/rest/services"
ALVOS: list[tuple[str, str, str, str]] = [
    # MapBiomas Brasil, Coleção 10 (documentação oficial; os nomes são os da fonte)
    ("mapbiomas", "mapbiomas-colecao-10/ATBD-Collection-10.1.pdf", f"{MB}/2026/02/ATBD-Collection-10.1.pdf",
     "ATBD geral da Coleção 10.1 (histórico das coleções e mudanças da Coleção 10)"),
    ("mapbiomas", "mapbiomas-colecao-10/Pampa-Appendix-ATBD-Collection-10-v1.pdf",
     f"{MB}/2025/08/Pampa-Appendix-ATBD-Collection-10-v1.pdf", "apêndice do bioma Pampa, Coleção 10, versão 1"),
    ("mapbiomas", "mapbiomas-colecao-10/Agriculture-and-Forest-Plantation-Appendix-ATBD-Collection-10-v2.pdf",
     f"{MB}/2025/08/Agriculture-and-Forest-Plantation-Appendix-ATBD-Collection-10-v2.pdf",
     "apêndice dos temas transversais de agricultura e silvicultura, Coleção 10, versão 2"),
    ("mapbiomas", "mapbiomas-colecao-10/Pasture-Appendix-ATBD-Collection-10-V2.pdf",
     f"{MB}/2026/01/Pasture-Appendix-ATBD-Collection-10-V2.pdf", "apêndice do tema transversal pastagem, Coleção 10, versão 2"),
    ("mapbiomas", "mapbiomas-colecao-10/Legenda-Colecao-10-Descricao-Detalhada-PDF_PT-BR_EN.pdf",
     f"{MB}/2025/08/Legenda-Colecao-10-Descricao-Detalhada-PDF_PT-BR_EN.pdf", "descrição detalhada da legenda, Coleção 10"),
    ("mapbiomas", "mapbiomas-colecao-10/Fact_Colecao10_22.08.2025_v9.pdf",
     f"{MB}/2025/08/Fact_Colecao10_22.08.2025_v9.pdf", "fact sheet de lançamento da Coleção 10"),
    # SGB: metadados do item do RIGEO (relatório de manchas de 2023) e dos serviços de mapa
    ("sgb", "licencas-fontes-a74/rigeo_item_doc-24616.json", f"{RG}/items/45dc0f45-4676-4b29-8740-44c5b6649bae",
     "metadados do item do RIGEO do relatório de manchas de Uruguaiana (2023)"),
    ("sgb", "licencas-fontes-a74/rigeo_licenca_doc-24616.json", f"{RG}/bundles/a5cb79a1-39fa-48c0-b8d0-d13a3f23e039/bitstreams",
     "pacote LICENSE do item do RIGEO"),
    ("sgb", "licencas-fontes-a74/rigeo_license-txt_doc-24616.txt",
     f"{RG}/bitstreams/6e9b8999-290d-40ad-8ea4-0835c790f85d/content", "license.txt do item do RIGEO (licença de depósito)"),
    ("sgb", "licencas-fontes-a74/geoportal-sgb_bacia-uruguai-uruguaiana_mapserver.json",
     f"{GP}/hidrologia/BACIA_DO_URUGUAI_URUGUAIANA/MapServer?f=pjson", "serviço de mapa das manchas de Uruguaiana"),
    ("sgb", "licencas-fontes-a74/geoportal-sgb_bacia-uruguai-uruguaiana_iteminfo.json",
     f"{GP}/hidrologia/BACIA_DO_URUGUAI_URUGUAIANA/MapServer/info/iteminfo?f=pjson", "item do serviço das manchas"),
    ("sgb", "licencas-fontes-a74/geoportal-sgb_risco_mapserver.json",
     f"{GP}/gestaoterritorial/risco/MapServer?f=pjson", "serviço de mapa da setorização de risco"),
    # UFRGS: registro do LUME (Righi); a resposta pode ser página de verificação, que não é contornada
    ("ufrgs", "licencas-fontes-a74/lume_handle-10183-231120.html", "https://lume.ufrgs.br/handle/10183/231120?show=full",
     "registro do LUME de Righi (zoneamento de risco, Uruguaiana)"),
    # UFSM: registros do Manancial (Aimon 2017 e 2023)
    ("ufsm", "licencas-fontes-a74/ufsm_handle-1-12166.html", "https://repositorio.ufsm.br/handle/1/12166?show=full",
     "registro do Manancial de Aimon (2017)"),
    ("ufsm", "licencas-fontes-a74/ufsm_handle-1-30800.html", "https://repositorio.ufsm.br/handle/1/30800?show=full",
     "registro do Manancial de Aimon (2023)"),
]

log = logging.getLogger("licencas")


class Coletor:
    # script registrado no .json irmão; quem reutiliza o coletor troca pelo próprio nome
    script = "scripts/download/documentos_licencas_fontes.py"

    def __init__(self) -> None:
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA
        self.ultimo: dict[str, float] = {}
        self.robots: dict[str, RobotFileParser | None | bool] = {}
        self.n = 0

    def _pausa(self, host: str) -> None:
        # a pausa conta do FIM da requisição anterior ao mesmo servidor
        t = self.ultimo.get(host)
        if t is not None:
            falta = PAUSA_S - (time.monotonic() - t)
            if falta > 0:
                time.sleep(falta)

    def _get(self, url: str, **kw) -> requests.Response:
        host = urlsplit(url).netloc
        self._pausa(host)
        self.n += 1
        try:
            return self.s.get(url, timeout=TIMEOUT, **kw)
        finally:
            self.ultimo[host] = time.monotonic()

    def permitido(self, url: str) -> bool:
        p = urlsplit(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self.robots:
            r = self._get(base + "/robots.txt")
            if r.status_code in (404, 410):
                self.robots[base] = None  # RFC 9309: sem robots.txt, sem restrição
                log.info("robots.txt de %s: %s (sem restrição)", base, r.status_code)
            elif r.ok:
                rp = RobotFileParser()
                rp.parse(r.text.splitlines())
                self.robots[base] = rp
                log.info("robots.txt de %s lido", base)
            else:
                self.robots[base] = False  # recusa guardada: o servidor não é pedido de novo nesta execução
                log.warning("robots.txt de %s respondeu %s; não sigo sem ele", base, r.status_code)
        rp = self.robots[base]
        if rp is False:
            raise RuntimeError(f"robots.txt de {base} recusado; servidor não consultado")
        return True if rp is None else rp.can_fetch(UA, url)

    def baixar(self, url: str, destino: Path, descricao: str = "", forcar: bool = False) -> dict:
        meta_arq = destino.with_name(destino.name + ".json") if destino.suffix != ".json" else destino.with_suffix(".meta.json")
        if destino.exists() and not forcar:
            log.info("já existe, não baixo de novo: %s", destino.name)
            return {"arquivo": destino.name, "situacao": "já existia"}
        if not self.permitido(url):
            log.warning("robots.txt proíbe %s; não pedido", url)
            meta = {"url": url, "situacao": "proibido pelo robots.txt", "data_acesso": agora()}
            return meta
        r = self._get(url, allow_redirects=True)
        meta = {
            "arquivo": destino.name, "descricao": descricao, "url": url, "url_final": r.url,
            "status_http": r.status_code, "tipo_de_conteudo": r.headers.get("Content-Type"),
            "data_acesso": agora(), "user_agent": UA, "pausa_s": PAUSA_S,
            "script": self.script,
        }
        if r.status_code in (401, 403, 429):
            meta["situacao"] = f"recusado ({r.status_code}); não contornado"
            log.warning("%s respondeu %s; não contorno", url, r.status_code)
            return meta
        if "Verificação de segurança" in r.content[:20000].decode("utf-8", "replace") and "text/html" in (meta["tipo_de_conteudo"] or ""):
            meta["observacao"] = "a resposta é uma página de verificação (captcha); não contornada, gravada como prova"
        if not r.ok:
            meta["situacao"] = f"erro {r.status_code}"
            log.warning("%s respondeu %s", url, r.status_code)
            return meta
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(r.content)
        meta.update(situacao="baixado", tamanho_bytes=len(r.content), sha256=hashlib.sha256(r.content).hexdigest())
        meta_arq.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        log.info("baixado %s (%d bytes, %s)", destino.name, len(r.content), meta["tipo_de_conteudo"])
        return meta


def agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--so", help="só os alvos deste grupo")
    ap.add_argument("--url", action="append", help="baixa só esta URL (repetível; exige um --nome para cada)")
    ap.add_argument("--nome", action="append", help="nome do arquivo de saída de cada --url, na mesma ordem")
    ap.add_argument("--pasta", type=Path, default=PASTA_PADRAO)
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    c = Coletor()
    if a.url and len(a.url) != len(a.nome or []):
        ap.error("cada --url exige um --nome")
    alvos = [("avulso", n, u, "") for u, n in zip(a.url, a.nome)] if a.url else [x for x in ALVOS if not a.so or x[0] == a.so]
    resultados = []
    for grupo, nome, url, desc in alvos:
        try:
            resultados.append(c.baixar(url, a.pasta / nome, desc, a.forcar))
        except (requests.RequestException, RuntimeError) as e:
            log.error("%s: %s", url, e)
            resultados.append({"url": url, "situacao": f"falha: {e}"})
    log.info("%d requisições", c.n)
    print(json.dumps(resultados, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
