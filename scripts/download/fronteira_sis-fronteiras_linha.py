"""
SIS-Fronteiras x linha de fronteira (lote 147): baixa as fontes oficiais e extrai a lista
de municípios do anexo da Portaria nº 1.189/GM/MS, de 5 de junho de 2006.

Fontes (todas oficiais; nenhum agregador privado):

1. ``prt1189`` — Portaria 1.189/GM/MS/2006, Saúde Legis (Ministério da Saúde). Os anexos II
   (região Sul e MS, Etapa I) e III (região Norte e MT, Etapa II) distribuem os recursos do
   SIS-Fronteiras município a município. Página HTML (ISO-8859-1).
2. ``ibge2018`` — IBGE, Municípios na Faixa de Fronteira 2018 (.xls), aba
   ``Mun_Faixa_Linha_Fronteira``: campo ENC_LIN_FRONT ("Município encontra a linha de
   fronteira"). É a edição mais antiga do IBGE no geoftp.
3. ``ibge2024`` — IBGE, Municípios da Faixa de Fronteira e Cidades Gêmeas 2024 (.xls): campo
   TOCA_LIM ("Indica se o limite municipal toca o limite internacional"; malha municipal 2024).
4. ``mi_cnpq`` — Lista dos municípios da Faixa de Fronteira do Ministério da Integração
   Nacional (endereço de origem mi.gov.br/programas/programasregionais/faixa, fora do ar),
   reproduzida pelo CNPq como anexo AEX25 (PDF gerado em 20/09/2010, população de 2007).
   Classifica cada município em "faixa de fronteira", "linha de fronteira" ou
   "cidade-gêmea". É a lista oficial mais próxima de 2006 que se localizou.

Idempotente: arquivo bruto que já existe não é pedido de novo (``--forcar`` pede). Cada
bruto ganha .json irmão (URL, data de acesso, tamanho, sha256). robots.txt: bvsms permite
tudo menos /wp-admin/; geoftp.ibge.gov.br não tem robots.txt (404); www.gov.br não proíbe
/cnpq/. Pausa de 2 s entre pedidos.

Extração do anexo (automatizável, sem passo manual): o HTML é reduzido a texto, uma célula
por linha; cada município é a sequência N / código de 6 dígitos / nome / 4 valores. A UF vem
do cabeçalho "Nome da UF - SG" que abre cada bloco. Conferências que param o script: 121
municípios, códigos distintos, prefixo do código igual ao código da UF, Fase I + Fase II =
Total em cada linha e soma de cada UF igual ao subtotal publicado (até R$ 0,05 de
arredondamento do próprio ato, registrado no .json).

Saídas:
  data/raw/fronteira/   brutos + .json
  data/processed/sis-fronteiras-municipios_ms-prt1189_2006_municipal.csv (+ .json, via
  scripts/utils/conferencia.py)

Uso:
    python scripts/download/fronteira_sis-fronteiras_linha.py [--forcar]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import logging
import re
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
import conferencia  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("fronteira_sis_fronteiras_linha")

BRUTO = RAIZ / "data" / "raw" / "fronteira"
PRODUTO = RAIZ / "data" / "processed" / "sis-fronteiras-municipios_ms-prt1189_2006_municipal.csv"
UA = {"User-Agent": "climapampa-pesquisa/1.0"}
IBGE = "https://geoftp.ibge.gov.br/organizacao_do_territorio/estrutura_territorial/municipios_da_faixa_de_fronteira"

FONTES = {
    "prt1189": {
        "url": "https://bvsms.saude.gov.br/bvs/saudelegis/gm/2006/prt1189_05_06_2006.html",
        "arquivo": "portaria-1189-2006_saudelegis_ms.html",
        "orgao": "Ministério da Saúde — Saúde Legis",
        "titulo": "Portaria nº 1.189/GM, de 5 de junho de 2006 (aprova o Termo de Adesão ao SIS FRONTEIRAS)",
    },
    "ibge2018": {
        "url": f"{IBGE}/2018/Municipios_na_Faixa_de_Fronteira_2018.xls",
        "arquivo": "municipios-faixa-fronteira_ibge_2018.xls",
        "orgao": "IBGE — Diretoria de Geociências",
        "titulo": "Municípios na Faixa de Fronteira 2018",
    },
    "ibge2024": {
        "url": f"{IBGE}/2024/Mun_Faixa_de_Fronteira_Cidades_Gemeas_2024.xls",
        "arquivo": "municipios-faixa-fronteira-cidades-gemeas_ibge_2024.xls",
        "orgao": "IBGE — Diretoria de Geociências",
        "titulo": "Municípios da Faixa de Fronteira e Cidades Gêmeas 2024 (malha municipal 2024)",
    },
    "mi_cnpq": {
        "url": "https://www.gov.br/cnpq/pt-br/acesso-a-informacao/acoes-e-programas/servicos/copy_of_expedicao-cientifica/aex_25.pdf",
        "arquivo": "municipios-faixa-fronteira_mi-via-cnpq_2007.pdf",
        "orgao": "Ministério da Integração Nacional (lista), reproduzida pelo CNPq (anexo AEX25)",
        "titulo": "Lista dos Municípios pertencentes a Faixa de Fronteira (população 2007)",
    },
}

# código IBGE de UF -> sigla (prefixo de 2 dígitos do código de município)
UF_CODIGO = {"11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP",
             "41": "PR", "42": "SC", "43": "RS", "50": "MS", "51": "MT"}
COLUNAS = ["anexo", "etapa", "uf", "n_no_anexo", "codigo_ibge_6", "municipio_no_ato",
           "valor_projeto", "valor_fase_i", "valor_fase_ii", "valor_total_fases_i_ii"]


def agora() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def baixar(chave: str, forcar: bool, sessao: requests.Session) -> Path:
    """Baixa o bruto se ainda não existe; grava .json irmão com procedência."""
    f = FONTES[chave]
    destino = BRUTO / f["arquivo"]
    if destino.exists() and not forcar:
        log.info("%s: já existe (%s, %d bytes); não pedido de novo", chave, destino.name, destino.stat().st_size)
        return destino
    BRUTO.mkdir(parents=True, exist_ok=True)
    for tentativa in range(1, 5):
        try:
            r = sessao.get(f["url"], timeout=180)
            break
        except requests.RequestException as e:  # o geoftp do IBGE às vezes reseta a conexão
            log.warning("%s: tentativa %d falhou (%s)", chave, tentativa, e.__class__.__name__)
            time.sleep(10)
    else:
        raise RuntimeError(f"{chave}: sem resposta de {f['url']}")
    if r.status_code != 200:
        raise RuntimeError(f"{chave}: HTTP {r.status_code} em {f['url']}; não contornado")
    destino.write_bytes(r.content)
    meta = {"fonte": f["orgao"], "titulo": f["titulo"], "url": f["url"], "url_final": r.url,
            "status_http": r.status_code, "tipo_de_conteudo": r.headers.get("Content-Type"),
            "data_acesso": agora(), "tamanho_bytes": len(r.content), "sha256": sha256(destino),
            "script": "scripts/download/fronteira_sis-fronteiras_linha.py",
            "transformacao": "nenhuma (gravado como baixado)"}
    destino.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log.info("%s: %s (%d bytes, sha256 %s…) de %s", chave, destino.name, len(r.content), meta["sha256"][:12], f["url"])
    time.sleep(2)
    return destino


def celulas(caminho: Path) -> list[str]:
    """HTML do Saúde Legis -> lista de células de texto (uma por linha, vazias fora)."""
    t = caminho.read_bytes().decode("iso-8859-1")
    t = re.sub(r"(?is)<(script|style).*?</\1>", "", t)
    # quebra de linha crua dentro da célula é espaço em HTML ("Marechal Cândido \r\n Rondon")
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"(?i)<br\s*/?>|</p>|</tr>|</td>|</th>|</h\d>|</div>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    # defeito do HTML publicado: uma célula (Princesa/SC) traz "13.140,40</span>/font>", sem o "<"
    t = t.replace("/font>", " ")
    t = html.unescape(t)
    return [x for x in (re.sub(r"\s+", " ", ln).strip() for ln in t.split("\n")) if x]


def valor(s: str) -> Decimal:
    return Decimal(s.replace(".", "").replace(",", "."))


def extrair_anexo(caminho: Path) -> list[dict]:
    L = celulas(caminho)
    i2 = next(i for i, x in enumerate(L) if x == "ANEXO II")
    i3 = next(i for i, x in enumerate(L) if x == "ANEXO III")
    VAL = re.compile(r"\d{1,3}(\.\d{3})*,\d{2}")
    linhas, subtotais = [], {}
    for anexo, etapa, ini, fim in (("II", "Etapa I", i2, i3), ("III", "Etapa II", i3, len(L))):
        uf = None
        k = ini
        while k < fim:
            m = re.fullmatch(r"(.+?) - ([A-Z]{2})", L[k])
            if m and k + 4 < fim and all(VAL.fullmatch(x) for x in L[k + 1:k + 5]):
                uf = m.group(2)
                subtotais[uf] = [valor(x) for x in L[k + 1:k + 5]]
                k += 5
                continue
            if (re.fullmatch(r"\d{1,3}", L[k]) and k + 6 < fim and re.fullmatch(r"\d{6}", L[k + 1])
                    and all(VAL.fullmatch(x) for x in L[k + 3:k + 7])):
                if uf is None:
                    raise ValueError(f"município antes de cabeçalho de UF: {L[k:k + 3]}")
                v = [valor(x) for x in L[k + 3:k + 7]]
                linhas.append({"anexo": anexo, "etapa": etapa, "uf": uf, "n_no_anexo": int(L[k]),
                               "codigo_ibge_6": L[k + 1], "municipio_no_ato": L[k + 2],
                               "valor_projeto": v[0], "valor_fase_i": v[1], "valor_fase_ii": v[2],
                               "valor_total_fases_i_ii": v[3]})
                k += 7
                continue
            k += 1
    # conferências (param o script se falharem)
    if len(linhas) != 121:
        raise ValueError(f"esperados 121 municípios, extraídos {len(linhas)}")
    if len({r["codigo_ibge_6"] for r in linhas}) != 121:
        raise ValueError("código repetido no anexo")
    for r in linhas:
        if UF_CODIGO.get(r["codigo_ibge_6"][:2]) != r["uf"]:
            raise ValueError(f"prefixo do código não bate com a UF: {r}")
    # O ato arredonda centavos: diferença de até R$ 0,05 é registrada (não corrigida); acima disso, para.
    TOL = Decimal("0.05")
    divergencias = []
    for r in linhas:
        d = r["valor_fase_i"] + r["valor_fase_ii"] - r["valor_total_fases_i_ii"]
        if abs(d) > TOL:
            raise ValueError(f"Fase I + Fase II != Total além do arredondamento: {r}")
        if d:
            divergencias.append(f"{r['uf']} {r['codigo_ibge_6']} {r['municipio_no_ato']}: Fase I + Fase II - Total = {d}")
    for uf, sub in subtotais.items():
        for c, publicado in zip(COLUNAS[6:], sub):
            d = sum(r[c] for r in linhas if r["uf"] == uf) - publicado
            if abs(d) > TOL:
                raise ValueError(f"{uf} {c}: soma das linhas difere do subtotal publicado em {d}")
            if d:
                divergencias.append(f"{uf} {c}: soma das linhas - subtotal publicado = {d}")
    if len(subtotais) != 11:
        raise ValueError(f"esperados 11 subtotais de UF, lidos {len(subtotais)}")
    log.info("anexo: %d municípios; subtotais de %d UFs conferem (%d diferenças de centavos registradas)",
             len(linhas), len(subtotais), len(divergencias))
    return linhas, divergencias


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--forcar", action="store_true", help="pede de novo os brutos já gravados")
    a = ap.parse_args()
    s = requests.Session()
    s.headers.update(UA)
    brutos = {k: baixar(k, a.forcar, s) for k in FONTES}

    linhas, divergencias = extrair_anexo(brutos["prt1189"])

    def escrever(tmp: Path) -> None:
        with tmp.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=COLUNAS, lineterminator="\n")
            w.writeheader()
            for r in linhas:
                w.writerow({c: (f"{r[c]:.2f}" if isinstance(r[c], Decimal) else r[c]) for c in COLUNAS})

    meta_bruto = json.loads(brutos["prt1189"].with_suffix(".json").read_text(encoding="utf-8"))
    por_uf = {}
    for r in linhas:
        por_uf[r["uf"]] = por_uf.get(r["uf"], 0) + 1
    meta = {
        "produto": PRODUTO.name,
        "fonte": "Ministério da Saúde — Portaria nº 1.189/GM, de 5 de junho de 2006, anexos II e III (Saúde Legis)",
        "url": FONTES["prt1189"]["url"],
        "data_acesso": meta_bruto["data_acesso"],
        "sha256_bruto": meta_bruto["sha256"],
        "bruto": "data/raw/fronteira/" + FONTES["prt1189"]["arquivo"],
        "licenca": "ato oficial: texto fora da proteção autoral (Lei 9.610/1998, art. 8º, IV)",
        "data_processamento": agora(),
        "script": "scripts/download/fronteira_sis-fronteiras_linha.py",
        "transformacao": ("anexos II (região Sul e Mato Grosso do Sul, Etapa I) e III (região Norte e Mato "
                          "Grosso, Etapa II) somados numa só tabela; HTML reduzido a células de texto; UF tirada "
                          "do cabeçalho de cada bloco; valores convertidos de 1.234,56 para 1234.56; nada mais "
                          "alterado (nome e código como publicados no ato). Extração automática, sem passo manual."),
        "conferencias": ["121 municípios, 121 códigos distintos",
                         "prefixo de 2 dígitos do código = código da UF do bloco",
                         "valor_fase_i + valor_fase_ii = valor_total_fases_i_ii em todas as linhas, com tolerância de R$ 0,05",
                         "soma das 4 colunas de valor por UF = subtotal publicado da UF, com tolerância de R$ 0,05"],
        "diferencas_de_arredondamento_no_ato": divergencias,
        "colunas": {
            "anexo": "anexo da portaria de onde veio a linha (II ou III)",
            "etapa": "etapa de implantação do anexo (Etapa I = Sul e MS; Etapa II = Norte e MT; art. 2º)",
            "uf": "sigla da UF, do cabeçalho do bloco no anexo",
            "n_no_anexo": "número de ordem do município dentro da UF, como no anexo",
            "codigo_ibge_6": ("código do município como no ato: 6 dígitos, SEM o dígito verificador; "
                              "comparar com o código de 7 dígitos do IBGE pelos 6 primeiros, nunca pelo nome"),
            "municipio_no_ato": "nome como grafado no ato (só para leitura; não usar como chave)",
            "valor_projeto": "Valor Projeto, R$ (40% do PAB fixo do município, ref. dez/2005, conforme a observação do anexo)",
            "valor_fase_i": "Fase I, R$",
            "valor_fase_ii": "Fase II, R$",
            "valor_total_fases_i_ii": "Total (Fase I + Fase II), R$",
        },
        "contagem_por_uf": dict(sorted(por_uf.items())),
        "observacoes": ["o art. 3º, § 1º, remete a 'Anexo III e IV', mas o ato só traz tabelas nos anexos II e III",
                        "o ato não usa a expressão 'linha de fronteira'; diz 'municípios brasileiros fronteiriços'"],
    }
    conferencia.gravar_produto(PRODUTO, escrever, meta)
    log.info("gravado %s (%d linhas)", PRODUTO.relative_to(RAIZ), len(linhas))


if __name__ == "__main__":
    main()
