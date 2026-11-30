"""
Coleta dos documentos primários da Parte V do livro: instâncias que podem decidir sobre o
rio Uruguai e a fronteira (atos constitutivos, normas, o que cada instância publica) e
eventos no rio com dimensão de saúde. Lote 138.

Só coleta: não interpreta nem resume documento. Cada arquivo guardado ganha .json irmão
(URL pedida e final, status, tipo de conteúdo, tamanho, sha256, data de acesso).

Entrada:  docs/documentos/lista_parte_v.csv (id, passo, instância, órgão, referência,
          recorte, período, URL, nome do arquivo, termos de conferência, licença, guardar).
Saídas:   data/raw/documentos/parte-v/ (FORA do git: data/raw/ está no .gitignore; vários
          documentos têm direito autoral) e docs/documentos/manifesto_parte_v.csv
          (versionável: só endereço, situação, tamanho e sha256, nunca o conteúdo).

Regras (as do coletor de documentos_licencas_fontes.py, reutilizado):
  - robots.txt consultado antes do primeiro pedido a cada servidor (404/410 = sem
    restrição, RFC 9309); caminho proibido não é pedido e fica "proibido pelo robots.txt";
  - nada de contornar bloqueio: 401/403/429 ficam "recusado (HTTP n); não contornado";
  - pausa de 2 s entre pedidos ao mesmo servidor; agente identificado;
  - coluna "guardar" = "não": a URL é só registrada (documento com direito autoral que a
    licença não deixa copiar, ou página que basta citar); nada é pedido ao servidor;
  - idempotente: arquivo que já existe não é pedido de novo (--forcar pede);
  - PDF pedido que chega como página HTML é gravado como .html e a situação diz isso;
  - conferência: os termos da lista (separados por ";") são procurados no texto das 3
    primeiras páginas do PDF (pdftotext) ou no HTML; "sim" se algum aparece.

Uso:
  python scripts/download/documentos_parte_v_instancias.py
  python scripts/download/documentos_parte_v_instancias.py --so PV01 PV02 --forcar
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import logging
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import documentos_licencas_fontes as coletor_base  # noqa: E402
from documentos_licencas_fontes import Coletor, agora  # noqa: E402  (mesmas regras de coleta)

RAIZ = Path(__file__).resolve().parents[2]
PASTA = RAIZ / "data" / "raw" / "documentos" / "parte-v"
LISTA = RAIZ / "docs" / "documentos" / "lista_parte_v.csv"
MANIFESTO = RAIZ / "docs" / "documentos" / "manifesto_parte_v.csv"
COLUNAS = ["id", "passo", "instancia", "orgao", "referencia", "url", "url_final", "arquivo", "status_http",
           "tipo_de_conteudo", "tamanho_bytes", "sha256", "paginas", "termos_conferem", "data_acesso", "situacao",
           "licenca", "observacao"]

log = logging.getLogger("parte_v")


class ColetorParteV(Coletor):
    script = "scripts/download/documentos_parte_v_instancias.py"

    def _pausa(self, host: str) -> None:
        # além dos 2 s do projeto, respeita o Crawl-delay do robots.txt (argentina.gob.ar pede 10 s)
        super()._pausa(host)
        rp = next((v for k, v in self.robots.items() if k.endswith("//" + host)), None)
        atraso = rp.crawl_delay(self.s.headers["User-Agent"]) if rp else None
        t = self.ultimo.get(host)
        if atraso and t is not None:
            falta = float(atraso) - (time.monotonic() - t)
            if falta > 0:
                time.sleep(falta)


def sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).lower()


def texto_de(caminho: Path) -> tuple[int | None, str]:
    """(páginas, texto) do PDF (3 primeiras páginas) ou do HTML (sem marcação)."""
    if caminho.suffix == ".pdf":
        try:
            info = subprocess.run(["pdfinfo", str(caminho)], capture_output=True, text=True, timeout=60).stdout
            m = re.search(r"Pages:\s+(\d+)", info)
            txt = subprocess.run(["pdftotext", "-l", "3", str(caminho), "-"], capture_output=True, text=True,
                                 timeout=120).stdout
            return (int(m.group(1)) if m else None), txt
        except (OSError, subprocess.SubprocessError):
            return None, ""
    bruto = caminho.read_bytes().decode("utf-8", "replace")
    if "charset=iso-8859-1" in bruto[:3000].lower() or "charset=windows-1252" in bruto[:3000].lower():
        bruto = caminho.read_bytes().decode("cp1252", "replace")
    return None, html.unescape(re.sub(r"<[^>]+>", " ", bruto))


def conferir(caminho: Path, termos: str) -> tuple[int | None, str]:
    pag, txt = texto_de(caminho)
    lista = [sem_acento(t.strip()) for t in termos.split(";") if t.strip()]
    if not lista:
        return pag, "sem termos"
    if len(txt.strip()) < 30:
        return pag, "não verificado (sem texto extraível)"
    t = " ".join(sem_acento(txt).split())
    return pag, "sim" if any(x in t for x in lista) else "não"


def eh_pdf(b: bytes) -> bool:
    return b[:1024].lstrip()[:4] == b"%PDF"


def irma(caminho: Path) -> Path:
    return caminho.with_name(caminho.name + ".json")


def processar(e: dict, c: ColetorParteV, forcar: bool) -> dict:
    base = {k: e.get(k, "") for k in ("id", "passo", "instancia", "orgao", "referencia", "url", "licenca", "observacao")}
    linha = {k: "" for k in COLUNAS} | base
    if (e.get("guardar") or "sim").strip().lower() == "não":
        return linha | {"situacao": "só registrado (não guardado: ver licença/observação)", "data_acesso": ""}
    destino = PASTA / e["arquivo"]
    candidatos = [destino, destino.with_suffix(".html")]
    existente = next((p for p in candidatos if p.exists() and irma(p).exists()), None)
    if existente and not forcar:
        meta = json.loads(irma(existente).read_text(encoding="utf-8"))
        pag, conf = conferir(existente, e.get("conferir", ""))
        return linha | {k: meta.get(k, "") for k in ("url_final", "status_http", "tipo_de_conteudo", "tamanho_bytes",
                                                         "sha256", "data_acesso", "situacao")} | {
            "arquivo": str(existente.relative_to(RAIZ / "data" / "raw")), "paginas": pag or "", "termos_conferem": conf}
    try:
        if not c.permitido(e["url"]):
            log.warning("%s: robots.txt proíbe %s", e["id"], e["url"])
            return linha | {"situacao": "proibido pelo robots.txt; não pedido", "data_acesso": agora()}
        r = c._get(e["url"], allow_redirects=True)
    except (requests.RequestException, RuntimeError) as erro:
        log.error("%s: %s", e["id"], erro)
        return linha | {"situacao": f"falha: {erro}"[:300], "data_acesso": agora()}
    meta = {"arquivo": "", "id": e["id"], "referencia": e["referencia"], "url": e["url"], "url_final": r.url,
            "status_http": r.status_code, "tipo_de_conteudo": r.headers.get("Content-Type", ""),
            "data_acesso": agora(), "user_agent": c.s.headers["User-Agent"], "script": c.script,
            "licenca_declarada": e.get("licenca", "")}
    if r.status_code in (401, 403, 407, 429, 451):
        log.warning("%s: HTTP %s; não contorno", e["id"], r.status_code)
        return linha | {k: meta[k] for k in ("url_final", "status_http", "tipo_de_conteudo", "data_acesso")} | {
            "situacao": f"recusado (HTTP {r.status_code}); não contornado"}
    if not r.ok:
        return linha | {k: meta[k] for k in ("url_final", "status_http", "tipo_de_conteudo", "data_acesso")} | {
            "situacao": f"erro HTTP {r.status_code}"}
    corpo = r.content
    situacao = "baixado"
    if destino.suffix == ".pdf" and not eh_pdf(corpo):
        destino = destino.with_suffix(".html")
        situacao = "baixado, mas o servidor devolveu página, não PDF"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(corpo)
    meta |= {"arquivo": destino.name, "tamanho_bytes": len(corpo), "sha256": hashlib.sha256(corpo).hexdigest(),
             "situacao": situacao}
    irma(destino).write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pag, conf = conferir(destino, e.get("conferir", ""))
    log.info("%s: %s (%d bytes, %s, termos: %s)", e["id"], destino.name, len(corpo), meta["tipo_de_conteudo"], conf)
    return linha | {k: meta[k] for k in ("url_final", "status_http", "tipo_de_conteudo", "tamanho_bytes", "sha256",
                                         "data_acesso", "situacao")} | {
        "arquivo": str(destino.relative_to(RAIZ / "data" / "raw")), "paginas": pag or "", "termos_conferem": conf}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--lista", type=Path, default=LISTA)
    ap.add_argument("--manifesto", type=Path, default=MANIFESTO)
    ap.add_argument("--so", nargs="*", help="só estes ids (o manifesto mantém as linhas dos outros)")
    ap.add_argument("--forcar", action="store_true", help="pede de novo o que já está em disco")
    ap.add_argument("--tempo-limite", type=int, default=coletor_base.TIMEOUT,
                    help="segundos por pedido (o planalto.gov.br passou de 60 s em 2026-11-30)")
    a = ap.parse_args(argv)
    coletor_base.TIMEOUT = a.tempo_limite
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with a.lista.open(encoding="utf-8", newline="") as f:
        entradas = list(csv.DictReader(f))
    ids = [e["id"] for e in entradas]
    if len(ids) != len(set(ids)):
        raise SystemExit("ids repetidos na lista")
    anteriores: dict[str, dict] = {}
    if a.manifesto.exists():
        with a.manifesto.open(encoding="utf-8", newline="") as f:
            anteriores = {r["id"]: r for r in csv.DictReader(f)}
    c = ColetorParteV()
    linhas = []
    for e in entradas:
        if a.so and e["id"] not in a.so:
            if e["id"] in anteriores:
                linhas.append({k: anteriores[e["id"]].get(k, "") for k in COLUNAS})
            continue
        linhas.append(processar(e, c, a.forcar))
    a.manifesto.parent.mkdir(parents=True, exist_ok=True)
    with a.manifesto.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS, lineterminator="\n")
        w.writeheader()
        w.writerows(linhas)
    contagem: dict[str, int] = {}
    for li in linhas:
        chave = li["situacao"].split(";")[0].split(",")[0]
        contagem[chave] = contagem.get(chave, 0) + 1
    log.info("%d entradas, %d pedidos HTTP; situações: %s", len(linhas), c.n, contagem)
    return 0


if __name__ == "__main__":
    sys.exit(main())
