"""
Cobertura anual (percentual de dias com valor) das estações automáticas do
INMET de referência do capítulo 2, separando temperatura de precipitação
(rodada A69, Parte D).

Aquisição: CSV horário de cada estação dentro do zip anual do portal de dados
históricos do INMET (https://portal.inmet.gov.br/uploads/dadoshistoricos/{ano}.zip),
lido por HTTP Range, como em baixar_estacoes_inmet.py, e gravado em
data/raw/inmet/horario/{COD}_{ANO}.csv. Regras de coleta do projeto:
  - robots.txt do portal lido antes; 404/410 = inexistente, sem restrição
    (RFC 9309); 5xx, tempo esgotado ou regra que proíba /uploads/ param a
    aquisição;
  - pausa mínima de 2 s entre requisições ao mesmo servidor (sessão com
    intervalo forçado; leitura bufferizada para reduzir o número de Range);
  - agente identificado (HEADERS de clima_inmet.py);
  - qualquer recusa (HTTP 4xx/5xx), arquivo ausente ou tempo acima do
    limite para a aquisição inteira: o que já foi gravado fica, o resto é
    registrado no .json como não obtido. Nada é contornado.
Idempotente: CSV já existente não é rebaixado. A A809 de 2006-2025 já está no
repositório (data/raw/clima_inmet_historico-completo_horario.parquet, rodada
de 2026-07-27, mesmo portal) e é lida de lá, sem nova requisição.

Cobertura, com as regras da rodada A11: dia civil local (UTC−3); dia válido =
>= 20 horas com valor; dia com algum dado = >= 1 hora; faixas de valor de
baixar_estacoes_inmet.py.

Saída: data/processed/clima_inmet-estacoes-cobertura_{a0}-{a1}_anual.csv + .json

Uso:
    python scripts/download/clima_inmet_cobertura_anual.py --anos 2015 2023 --estacoes A809 A826 A830 A831
"""

from __future__ import annotations

import argparse
import calendar
import io
import json
import logging
import sys
import time
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.robotparser import RobotFileParser

import pandas as pd
import requests

RAIZ = Path(__file__).resolve().parents[2]
sys.path.append(str(RAIZ / "scripts" / "download"))
from clima_inmet import HEADERS, HTTPRangeFile  # noqa: E402
from baixar_estacoes_inmet import DIR_HORARIO, URL_ZIP, cobertura_diaria, ler_horario  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("clima_inmet_cobertura_anual")

P = RAIZ / "data" / "processed"
PARQUET_A809 = RAIZ / "data" / "raw" / "clima_inmet_historico-completo_horario.parquet"
URL_ROBOTS = "https://portal.inmet.gov.br/robots.txt"
PAUSA_S = 2.0
LIMITE_TOTAL_S = 20 * 60
MIN_HORAS = 20


class SessaoPausada(requests.Session):
    """Sessão que garante PAUSA_S entre requisições e para em qualquer recusa."""

    def __init__(self):
        super().__init__()
        self.headers.update(HEADERS)
        self._ultima = 0.0
        self.n = 0

    def request(self, method, url, **kw):
        espera = PAUSA_S - (time.monotonic() - self._ultima)
        if espera > 0:
            time.sleep(espera)
        kw.setdefault("timeout", 60)
        try:
            return super().request(method, url, **kw)
        finally:
            self._ultima = time.monotonic()
            self.n += 1


class Recusa(RuntimeError):
    pass


def checar_robots(s: SessaoPausada) -> dict:
    # o servidor do portal demora ~1 min para responder ao robots.txt (rodada A71): prazo de leitura maior só aqui
    r = s.get(URL_ROBOTS, timeout=(15, 150))
    info = {"url": URL_ROBOTS, "http": r.status_code, "retry_after": r.headers.get("Retry-After"),
            "quando_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if r.status_code in (404, 410):
        # RFC 9309, 2.3.1.3: robots.txt inexistente (4xx) = sem restrição de coleta
        info["interpretacao"] = "robots.txt inexistente (HTTP 4xx): sem restrição (RFC 9309)"
        return info
    if r.status_code != 200:
        info["trecho"] = " ".join(r.text.split())[:300]
        raise Recusa(f"robots.txt respondeu HTTP {r.status_code}", info)
    rp = RobotFileParser()
    rp.parse(r.text.splitlines())
    if not rp.can_fetch(HEADERS["User-Agent"], URL_ZIP.format(ano=2015)):
        raise Recusa("robots.txt proíbe /uploads/dadoshistoricos/", info)
    return info


def adquirir(estacoes: list[str], anos: list[int], log: dict) -> None:
    alvo = [(c, a) for a in anos for c in estacoes if not (DIR_HORARIO / f"{c}_{a}.csv").exists()]
    log["ja_existentes"] = sorted(f"{c}_{a}" for a in anos for c in estacoes if (DIR_HORARIO / f"{c}_{a}.csv").exists())
    if not alvo:
        log["situacao"] = "nada a baixar (todos os CSV já existem)"
        return
    s = SessaoPausada()
    t0 = time.monotonic()
    try:
        log["robots"] = checar_robots(s)
        for ano in sorted({a for _, a in alvo}):
            if time.monotonic() - t0 > LIMITE_TOTAL_S:
                raise Recusa(f"tempo acima de {LIMITE_TOTAL_S // 60} min", {})
            url = URL_ZIP.format(ano=ano)
            h = s.head(url, allow_redirects=True)
            if h.status_code != 200 or "zip" not in (h.headers.get("Content-Type") or "zip"):
                raise Recusa(f"{url}: HTTP {h.status_code} ({h.headers.get('Content-Type')})",
                             {"retry_after": h.headers.get("Retry-After")})
            bruto = io.BufferedReader(HTTPRangeFile(url, s), buffer_size=1 << 20)
            with zipfile.ZipFile(bruto) as zf:
                nomes = zf.namelist()
                for cod in [c for c, a in alvo if a == ano]:
                    membros = [n for n in nomes if f"_{cod}_" in Path(n).name]
                    if not membros:
                        log.setdefault("sem_arquivo_no_zip", []).append(f"{cod}_{ano}")
                        continue
                    destino = DIR_HORARIO / f"{cod}_{ano}.csv"
                    destino.write_bytes(zf.read(membros[0]))
                    log.setdefault("baixados", []).append({"arquivo": destino.name, "membro": membros[0],
                                                           "bytes": destino.stat().st_size,
                                                           "zip_last_modified": h.headers.get("Last-Modified")})
                    logger.info("  %s (%d bytes)", destino.name, destino.stat().st_size)
        log["situacao"] = "concluída"
    except Recusa as e:
        log["situacao"] = f"interrompida: {e.args[0]}"
        if len(e.args) > 1:
            log["detalhe"] = e.args[1]
        logger.warning("Aquisição interrompida: %s", e.args[0])
    except (requests.RequestException, zipfile.BadZipFile, RuntimeError) as e:
        log["situacao"] = f"interrompida: {type(e).__name__}: {e}"
        logger.warning("Aquisição interrompida: %s", e)
    finally:
        log["requisicoes"] = s.n
        log["duracao_s"] = round(time.monotonic() - t0, 1)


def horario_a809(ano: int) -> pd.DataFrame | None:
    if not PARQUET_A809.exists():
        return None
    p = pd.read_parquet(PARQUET_A809, columns=["codigo_estacao", "datetime_utc", "temp_max_c", "precipitacao_mm"])
    p = p[(p.codigo_estacao == "A809")]
    # dia local de ano vai de 03h UTC de 01/01 a 02h UTC de 01/01 do ano seguinte
    ini, fim = pd.Timestamp(f"{ano}-01-01 03:00", tz="UTC"), pd.Timestamp(f"{ano + 1}-01-01 02:59", tz="UTC")
    return p[(p.datetime_utc >= ini) & (p.datetime_utc <= fim)][["datetime_utc", "temp_max_c", "precipitacao_mm"]]


def cobertura(estacoes: list[str], anos: list[int]) -> pd.DataFrame:
    linhas = []
    for cod in estacoes:
        for ano in anos:
            arq = DIR_HORARIO / f"{cod}_{ano}.csv"
            if arq.exists():
                h, origem = ler_horario(arq), f"data/raw/inmet/horario/{arq.name}"
                # o CSV do ano tem 00h-23h UTC; o dia local 31/12 termina às 02h UTC do ano seguinte
                prox = DIR_HORARIO / f"{cod}_{ano + 1}.csv"
                if prox.exists():
                    h = pd.concat([h, ler_horario(prox)], ignore_index=True)
            elif cod == "A809":
                h, origem = horario_a809(ano), "data/raw/clima_inmet_historico-completo_horario.parquet"
            else:
                h, origem = None, None
            n = 366 if calendar.isleap(ano) else 365
            l = {"codigo": cod, "ano": ano, "dias_no_ano": n, "arquivo_bruto": origem}
            if h is None:
                l.update({"situacao": "sem arquivo bruto"})
            else:
                d, _ = cobertura_diaria(h, date(ano, 1, 1), date(ano, 12, 31), MIN_HORAS)
                l.update({"situacao": "medido",
                          "dias_tmax_valida": int(d.tmax_valida.sum()), "pct_dias_tmax_valida": round(100 * d.tmax_valida.sum() / n, 1),
                          "dias_prec_valida": int(d.prec_valida.sum()), "pct_dias_prec_valida": round(100 * d.prec_valida.sum() / n, 1),
                          "dias_tmax_algum_dado": int((d.horas_tmax > 0).sum()),
                          "pct_dias_tmax_algum_dado": round(100 * (d.horas_tmax > 0).sum() / n, 1),
                          "dias_prec_algum_dado": int((d.horas_prec > 0).sum()),
                          "pct_dias_prec_algum_dado": round(100 * (d.horas_prec > 0).sum() / n, 1)})
            linhas.append(l)
    return pd.DataFrame(linhas)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--anos", nargs=2, type=int, default=[2015, 2023], metavar=("INICIO", "FIM"))
    ap.add_argument("--estacoes", nargs="+", default=["A809", "A826", "A830", "A831"])
    ap.add_argument("--sem-rede", action="store_true", help="só mede o que já está no disco")
    a = ap.parse_args()
    anos = list(range(a.anos[0], a.anos[1] + 1))
    # a A809 já tem bruto local (parquet); só as demais são pedidas ao portal
    remotas = [c for c in a.estacoes if c != "A809" or not PARQUET_A809.exists()]
    log = {"estacoes_pedidas_ao_portal": remotas, "anos": [anos[0], anos[-1]],
           "regras": {"pausa_s": PAUSA_S, "user_agent": HEADERS["User-Agent"], "limite_total_min": LIMITE_TOTAL_S // 60}}
    if a.sem_rede:
        log["situacao"] = "não tentada (--sem-rede)"
    else:
        DIR_HORARIO.mkdir(parents=True, exist_ok=True)
        adquirir(remotas, anos, log)
    c = cobertura(a.estacoes, anos)
    nome = f"clima_inmet-estacoes-cobertura_{anos[0]}-{anos[-1]}_anual"
    c.to_csv(P / f"{nome}.csv", index=False)
    meta = {"fonte": "INMET, portal de dados históricos (zips anuais horários), leitura por HTTP Range",
            "url": URL_ZIP, "licenca": "dados abertos (INMET)",
            "aquisicao": log,
            "regras_cobertura": {"dia": "dia civil local (UTC−3)", "dia_valido": f">= {MIN_HORAS} horas com valor",
                                 "algum_dado": ">= 1 hora com valor", "faixas": "as de baixar_estacoes_inmet.py",
                                 "denominador": "dias do ano civil"},
            "a809": "lida de data/raw/clima_inmet_historico-completo_horario.parquet (já no repositório), sem nova requisição",
            "data_processamento_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "script": "scripts/download/clima_inmet_cobertura_anual.py", "produto": f"{nome}.csv"}
    (P / f"{nome}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("gravado %s (%s)", nome, log.get("situacao"))


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.exception("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
