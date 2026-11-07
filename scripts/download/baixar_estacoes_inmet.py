"""
Inventário das estações meteorológicas do INMET num raio em torno de um
município e medida da cobertura real de dados de cada uma.

Saídas
------
data/raw/inmet/
    estacoes_inmet-automaticas_atual.json      lista bruta da API (/estacoes/T)
    estacoes_inmet-convencionais_atual.json    lista bruta da API (/estacoes/M)
    horario/{CODIGO}_{ANO}.csv                 CSV horário da estação, como está no zip anual
    _manifesto.json                            fonte, data de acesso, tamanho, Last-Modified dos zips
data/processed/
    clima_inmet-estacoes_{a0}-{a1}_pontual.geojson   ponto por estação (EPSG:31981)
    clima_inmet-estacoes_{a0}-{a1}_pontual.csv       mesma tabela, sem geometria
    clima_inmet-estacoes-cobertura_{a0}-{a1}_mensal.csv
    clima_inmet-estacoes-cobertura_{a0}-{a1}_diario.csv
    (cada um com .json irmão)

Endpoints (testados em 2026-11-07; ver relatório da rodada A11)
----------------------------------------------------------------
- https://apitempo.inmet.gov.br/estacoes/T  -> 200, lista de automáticas
- https://apitempo.inmet.gov.br/estacoes/M  -> 200, lista de convencionais
- https://apitempo.inmet.gov.br/estacao/{ini}/{fim}/{cod}         -> 204 (sem
  conteúdo: rota legada sem token desativada, como já visto na rodada de
  scripts/download/clima_inmet.py)
- https://apitempo.inmet.gov.br/estacao/diaria/{ini}/{fim}/{cod}  -> 404
  (E_ROUTE_NOT_FOUND: rota não existe mais)
Substituto público, sem token: zips anuais do portal de dados históricos,
https://portal.inmet.gov.br/uploads/dadoshistoricos/{ano}.zip (um CSV
horário por estação automática). Lidos por HTTP Range, só o CSV de cada
estação. O zip do ano corrente é atualizado pelo INMET (mensalmente); o
script compara o Last-Modified e só rebaixa se mudou.

Regras de cobertura (parametrizáveis)
-------------------------------------
- Dia = dia civil local, UTC−3 (o Brasil não tem horário de verão desde 2019).
- Dia com temperatura máxima válida: >= --min-horas (padrão 20) valores
  horários de "temperatura máxima na hora anterior" presentes e plausíveis
  (-15 a 50 °C).
- Dia com precipitação válida: >= --min-horas valores horários de
  precipitação presentes e plausíveis (0 a 200 mm/h).
- Dia completo: 24 de 24 horas com temperatura máxima e precipitação.
- O denominador vai de --inicio até a data de execução; dias depois do
  último dia publicado no portal contam como sem dado.

Distância: do centroide do limite municipal (config/area_estudo.geojson)
até a estação, ambos em EPSG:31981 (UTM 21S, métrico). O centroide do
polígono não coincide com a sede urbana; por isso a tabela também traz se
a estação está dentro do limite municipal e a distância até ele.

Uso:
    python scripts/download/baixar_estacoes_inmet.py
    python scripts/download/baixar_estacoes_inmet.py --codigo-ibge 4322400 --raio-km 150 --forcar
"""

import argparse
import hashlib
import io
import json
import logging
import sys
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import requests

RAIZ = Path(__file__).resolve().parents[2]
sys.path.append(str(RAIZ / "scripts" / "utils"))
sys.path.append(str(RAIZ / "scripts" / "download"))
from recorte_municipio import CRS_PADRAO, carregar_area_estudo  # noqa: E402
# reaproveita a leitura por HTTP Range, o retry e o mapeamento de colunas já
# validados em clima_inmet.py (mesmo formato de CSV de 2019 em diante)
from clima_inmet import (  # noqa: E402
    COLUNAS_NUMERICAS, COLUNAS_RENOMEADAS, HEADERS, HTTPRangeFile,
    _normalizar_data_hora, _requisitar_com_retry,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("baixar_estacoes_inmet")

CODIGO_IBGE_DEFAULT = "4322400"
RAIO_KM_DEFAULT = 150.0
INICIO_DEFAULT = "2024-01-01"
REFERENCIA_DEFAULT = "2025-08-01"  # recorte "desde agosto de 2025" para ranquear vizinhas
MIN_HORAS_DEFAULT = 20

URL_API = "https://apitempo.inmet.gov.br"
URL_LISTAS = {"T": f"{URL_API}/estacoes/T", "M": f"{URL_API}/estacoes/M"}
NOME_LISTA = {"T": "automaticas", "M": "convencionais"}
TIPO_LEGIVEL = {"T": "automática", "M": "convencional"}
URL_ZIP = "https://portal.inmet.gov.br/uploads/dadoshistoricos/{ano}.zip"

DIR_RAW = RAIZ / "data" / "raw" / "inmet"
DIR_HORARIO = DIR_RAW / "horario"
DIR_PROC = RAIZ / "data" / "processed"
MANIFESTO = DIR_RAW / "_manifesto.json"

FUSO_LOCAL_H = -3
LIMITES = {"temp_max_c": (-15.0, 50.0), "precipitacao_mm": (0.0, 200.0)}


# ---------------------------------------------------------------- utilidades
def _sha256(caminho: Path) -> str:
    return hashlib.sha256(caminho.read_bytes()).hexdigest()


def _ler_manifesto() -> dict:
    if MANIFESTO.exists():
        try:
            return json.loads(MANIFESTO.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            logger.warning("Manifesto ilegível; será refeito.")
    return {"listas": {}, "zips": {}, "arquivos_horarios": {}}


def _gravar_json(caminho: Path, conteudo: dict) -> None:
    caminho.write_text(json.dumps(conteudo, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


# ------------------------------------------------------------- a) listas
def baixar_listas(sessao: requests.Session, manifesto: dict, forcar: bool) -> dict[str, list[dict]]:
    listas = {}
    for tipo, url in URL_LISTAS.items():
        destino = DIR_RAW / f"estacoes_inmet-{NOME_LISTA[tipo]}_atual.json"
        if destino.exists() and not forcar:
            logger.info("Lista %s já existe (%s, %d bytes) — reaproveitando", tipo, destino.name, destino.stat().st_size)
        else:
            resp = _requisitar_com_retry(sessao, "GET", url)
            dados = resp.json()  # falha aqui se a API devolver algo que não é JSON
            if not isinstance(dados, list) or not dados:
                raise RuntimeError(f"Resposta inesperada de {url}: {str(dados)[:200]}")
            destino.write_bytes(resp.content)
            manifesto["listas"][tipo] = {
                "url": url, "arquivo": str(destino.relative_to(RAIZ)), "http": resp.status_code,
                "bytes": len(resp.content), "n_estacoes": len(dados),
                "acesso_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            logger.info("Lista %s baixada: %s — %d estações, %d bytes", tipo, url, len(dados), len(resp.content))
        listas[tipo] = json.loads(destino.read_text(encoding="utf-8"))
    return listas


# ------------------------------------------------------------- b) seleção
def selecionar(listas: dict, codigo_ibge: str, raio_km: float) -> tuple[gpd.GeoDataFrame, dict]:
    area = carregar_area_estudo()  # já em EPSG:31981
    if "codarea" in area.columns and str(area["codarea"].iloc[0]) != str(codigo_ibge):
        raise ValueError(
            f"config/area_estudo.geojson é do município {area['codarea'].iloc[0]}, não de {codigo_ibge}. "
            f"Rode scripts/download/vetor_ibge.py --codigo-ibge {codigo_ibge} antes."
        )
    poligono = area.geometry.union_all() if hasattr(area.geometry, "union_all") else area.geometry.unary_union
    centroide = poligono.centroid  # centroide calculado em UTM (métrico), não em graus

    linhas = []
    for tipo, estacoes in listas.items():
        for e in estacoes:
            try:
                lat, lon = float(e["VL_LATITUDE"]), float(e["VL_LONGITUDE"])
            except (TypeError, ValueError):
                logger.warning("Estação %s sem coordenada válida — ignorada", e.get("CD_ESTACAO"))
                continue
            linhas.append({**e, "_tipo": tipo, "_lat": lat, "_lon": lon})
    gdf = gpd.GeoDataFrame(
        linhas, geometry=gpd.points_from_xy([l["_lon"] for l in linhas], [l["_lat"] for l in linhas]), crs="EPSG:4326"
    ).to_crs(CRS_PADRAO)  # listas vêm em graus (WGS84/SIRGAS); distância só depois de reprojetar
    gdf["distancia_km"] = gdf.geometry.distance(centroide) / 1000
    gdf["dentro_municipio"] = gdf.geometry.within(poligono)
    gdf["distancia_limite_km"] = gdf.geometry.distance(poligono) / 1000
    sel = gdf[gdf["distancia_km"] <= raio_km].sort_values("distancia_km").reset_index(drop=True)
    logger.info("%d estações dentro de %.0f km do centroide: %s", len(sel), raio_km, sel["CD_ESTACAO"].tolist())
    centro_geo = gpd.GeoSeries([centroide], crs=CRS_PADRAO).to_crs("EPSG:4326").iloc[0]
    info = {"centroide_utm": [round(centroide.x, 1), round(centroide.y, 1)],
            "centroide_lonlat": [round(centro_geo.x, 6), round(centro_geo.y, 6)]}
    return sel, info


# ------------------------------------------------- c) dados horários (portal)
def baixar_horarios(codigos: list[str], anos: list[int], sessao: requests.Session,
                    manifesto: dict, forcar: bool) -> dict[tuple[str, int], Path]:
    """Extrai do zip anual o CSV de cada estação; rebaixa só se o zip mudou."""
    DIR_HORARIO.mkdir(parents=True, exist_ok=True)
    caminhos = {}
    for ano in anos:
        url = URL_ZIP.format(ano=ano)
        try:
            head = _requisitar_com_retry(sessao, "HEAD", url)
        except RuntimeError as erro:
            logger.warning("Zip %d indisponível: %s", ano, erro)
            continue
        last_mod = head.headers.get("Last-Modified")
        anterior = manifesto["zips"].get(str(ano), {})
        zip_igual = anterior.get("last_modified") == last_mod
        faltando = [c for c in codigos if not (DIR_HORARIO / f"{c}_{ano}.csv").exists()
                    and c not in anterior.get("sem_arquivo", [])]
        precisa = forcar or not zip_igual or faltando
        if not precisa:
            logger.info("Zip %d inalterado (Last-Modified %s) — CSVs locais reaproveitados", ano, last_mod)
        else:
            alvo = codigos if (forcar or not zip_igual) else faltando
            logger.info("Lendo zip %d por HTTP Range (%s bytes, Last-Modified %s) para %d estações",
                        ano, head.headers.get("Content-Length"), last_mod, len(alvo))
            sem_arquivo = set(anterior.get("sem_arquivo", [])) if zip_igual else set()
            with zipfile.ZipFile(HTTPRangeFile(url, sessao)) as zf:
                nomes = zf.namelist()
                for cod in alvo:
                    membros = [n for n in nomes if f"_{cod}_" in Path(n).name]
                    if not membros:
                        sem_arquivo.add(cod)
                        continue
                    destino = DIR_HORARIO / f"{cod}_{ano}.csv"
                    destino.write_bytes(zf.read(membros[0]))
                    sem_arquivo.discard(cod)
                    manifesto["arquivos_horarios"][destino.name] = {
                        "zip": url, "membro": membros[0], "bytes": destino.stat().st_size,
                        "sha256": _sha256(destino), "zip_last_modified": last_mod,
                        "acesso_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    }
                    logger.info("  %s <- %s (%d bytes)", destino.name, membros[0], destino.stat().st_size)
            manifesto["zips"][str(ano)] = {"url": url, "last_modified": last_mod,
                                           "bytes": head.headers.get("Content-Length"),
                                           "sem_arquivo": sorted(sem_arquivo)}
        for cod in codigos:
            p = DIR_HORARIO / f"{cod}_{ano}.csv"
            if p.exists():
                caminhos[(cod, ano)] = p
    return caminhos


def ler_horario(caminho: Path) -> pd.DataFrame:
    df = pd.read_csv(caminho, sep=";", decimal=",", encoding="latin1", skiprows=8, header=0)
    if len(df.columns) < len(COLUNAS_RENOMEADAS):
        raise ValueError(f"{caminho.name}: {len(df.columns)} colunas, esperado >= {len(COLUNAS_RENOMEADAS)}")
    df = df.iloc[:, : len(COLUNAS_RENOMEADAS)].copy()
    df.columns = COLUNAS_RENOMEADAS
    for c in COLUNAS_NUMERICAS:
        df[c] = pd.to_numeric(df[c], errors="coerce").replace(-9999, np.nan)
    df["datetime_utc"] = _normalizar_data_hora(df)
    return df[["datetime_utc", "temp_max_c", "precipitacao_mm"]]


def cobertura_diaria(df: pd.DataFrame, inicio: date, fim: date, min_horas: int) -> tuple[pd.DataFrame, int]:
    """Uma linha por dia civil local, de inicio a fim, com contagem de horas válidas."""
    df = df.dropna(subset=["datetime_utc"]).copy()
    descartados = 0
    for col, (lo, hi) in LIMITES.items():
        fora = df[col].notna() & ~df[col].between(lo, hi)
        descartados += int(fora.sum())
        df.loc[fora, col] = np.nan
    df["dia"] = (df["datetime_utc"] + pd.Timedelta(hours=FUSO_LOCAL_H)).dt.date
    g = df.groupby("dia").agg(horas_tmax=("temp_max_c", "count"), horas_prec=("precipitacao_mm", "count"))
    dias = pd.Index(pd.date_range(inicio, fim, freq="D").date, name="dia")
    g = g.reindex(dias, fill_value=0).reset_index()
    g["tmax_valida"] = g["horas_tmax"] >= min_horas
    g["prec_valida"] = g["horas_prec"] >= min_horas
    g["completo"] = (g["horas_tmax"] >= 24) & (g["horas_prec"] >= 24)
    return g, descartados


def _data_api(valor) -> str | None:
    """Data da API vem como '2006-09-27T21:00:00.000-03:00' ou nula (None/NaN no GeoDataFrame)."""
    return str(valor)[:10] if isinstance(valor, str) and valor else None


def _primeira_ultima(d: pd.DataFrame, col: str) -> tuple[str | None, str | None]:
    v = d.loc[d[col], "dia"]
    return (str(v.min()), str(v.max())) if len(v) else (None, None)


# ----------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--codigo-ibge", default=CODIGO_IBGE_DEFAULT)
    ap.add_argument("--raio-km", type=float, default=RAIO_KM_DEFAULT)
    ap.add_argument("--inicio", default=INICIO_DEFAULT, help="início da medida de cobertura (AAAA-MM-DD)")
    ap.add_argument("--referencia", default=REFERENCIA_DEFAULT, help="início do recorte usado para ranquear vizinhas")
    ap.add_argument("--min-horas", type=int, default=MIN_HORAS_DEFAULT)
    ap.add_argument("--forcar", action="store_true", help="rebaixa listas e CSVs mesmo se já existirem")
    a = ap.parse_args()

    inicio = date.fromisoformat(a.inicio)
    referencia = date.fromisoformat(a.referencia)
    hoje = date.today()
    anos = list(range(inicio.year, hoje.year + 1))
    sufixo = f"{anos[0]}-{anos[-1]}"

    DIR_RAW.mkdir(parents=True, exist_ok=True)
    DIR_PROC.mkdir(parents=True, exist_ok=True)
    sessao = requests.Session()
    sessao.headers.update(HEADERS)
    manifesto = _ler_manifesto()

    listas = baixar_listas(sessao, manifesto, a.forcar)
    sel, info_centro = selecionar(listas, a.codigo_ibge, a.raio_km)
    if sel.empty:
        logger.error("Nenhuma estação no raio de %.0f km — nada a medir.", a.raio_km)
        sys.exit(1)

    caminhos = baixar_horarios(sel["CD_ESTACAO"].tolist(), anos, sessao, manifesto, a.forcar)
    manifesto["ultima_execucao_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    _gravar_json(MANIFESTO, manifesto)

    linhas, diarios, mensais = [], [], []
    ultimo_publicado = None
    for _, e in sel.iterrows():
        cod = e["CD_ESTACAO"]
        partes = []
        for ano in anos:
            if (cod, ano) in caminhos:
                try:
                    partes.append(ler_horario(caminhos[(cod, ano)]))
                except (ValueError, pd.errors.ParserError) as erro:
                    logger.warning("Falha ao ler %s_%d: %s", cod, ano, erro)
        if partes:
            horario = pd.concat(partes, ignore_index=True)
            ult = horario["datetime_utc"].max()
            ultimo_publicado = max(filter(None, [ultimo_publicado, ult]))
        else:
            horario = pd.DataFrame(columns=["datetime_utc", "temp_max_c", "precipitacao_mm"])
            horario["datetime_utc"] = pd.to_datetime(horario["datetime_utc"], utc=True)
        d, descartados = cobertura_diaria(horario, inicio, hoje, a.min_horas)
        d.insert(0, "codigo", cod)
        diarios.append(d)

        d_ref = d[d["dia"] >= referencia]
        qualquer = d.assign(qualquer=d["tmax_valida"] | d["prec_valida"])
        pi, ui = _primeira_ultima(qualquer, "qualquer")
        pt, ut = _primeira_ultima(d, "tmax_valida")
        pp, up = _primeira_ultima(d, "prec_valida")

        m = d.assign(mes=pd.to_datetime(d["dia"]).dt.strftime("%Y-%m")).groupby("mes").agg(
            dias_no_mes=("dia", "count"), dias_tmax_valida=("tmax_valida", "sum"),
            dias_prec_valida=("prec_valida", "sum"), dias_completos=("completo", "sum")).reset_index()
        m["pct_dias_completos"] = (100 * m["dias_completos"] / m["dias_no_mes"]).round(1)
        m["pct_dias_tmax_valida"] = (100 * m["dias_tmax_valida"] / m["dias_no_mes"]).round(1)
        m.insert(0, "codigo", cod)
        mensais.append(m)

        linhas.append({
            "codigo": cod, "nome": e["DC_NOME"], "uf": e["SG_ESTADO"], "tipo": TIPO_LEGIVEL[e["_tipo"]],
            "latitude": e["_lat"], "longitude": e["_lon"],
            "altitude": pd.to_numeric(e["VL_ALTITUDE"], errors="coerce"),
            "data_inicio_operacao": _data_api(e["DT_INICIO_OPERACAO"]),
            "data_fim_operacao": _data_api(e["DT_FIM_OPERACAO"]),
            "situacao_api": e["CD_SITUACAO"],
            "distancia_km": round(float(e["distancia_km"]), 1),
            "dentro_municipio": bool(e["dentro_municipio"]),
            "distancia_limite_km": round(float(e["distancia_limite_km"]), 1),
            "primeira_data_valida": pi, "ultima_data_valida": ui,
            "dias_tmax_valida": int(d["tmax_valida"].sum()), "dias_prec_valida": int(d["prec_valida"].sum()),
            "primeira_data_tmax": pt, "ultima_data_tmax": ut,
            "primeira_data_prec": pp, "ultima_data_prec": up,
            "dias_completos": int(d["completo"].sum()),
            "dias_tmax_valida_desde_ref": int(d_ref["tmax_valida"].sum()),
            "dias_prec_valida_desde_ref": int(d_ref["prec_valida"].sum()),
            "dias_completos_desde_ref": int(d_ref["completo"].sum()),
            "dias_periodo_desde_ref": int(len(d_ref)),
            "anos_com_arquivo_portal": ",".join(str(y) for y in anos if (cod, y) in caminhos) or None,
            "valores_fora_faixa_descartados": descartados,
        })
        logger.info("%s %-28s %5.1f km  tmax %4d d  prec %4d d  últ. %s", cod, e["DC_NOME"], e["distancia_km"],
                    linhas[-1]["dias_tmax_valida"], linhas[-1]["dias_prec_valida"], ui)

    tab = pd.DataFrame(linhas)
    gdf = gpd.GeoDataFrame(tab, geometry=gpd.points_from_xy(tab["longitude"], tab["latitude"]),
                           crs="EPSG:4326").to_crs(CRS_PADRAO)

    base = DIR_PROC / f"clima_inmet-estacoes_{sufixo}_pontual"
    gdf.to_file(base.with_suffix(".geojson"), driver="GeoJSON")
    tab.to_csv(base.with_suffix(".csv"), index=False)
    cob_m = DIR_PROC / f"clima_inmet-estacoes-cobertura_{sufixo}_mensal.csv"
    cob_d = DIR_PROC / f"clima_inmet-estacoes-cobertura_{sufixo}_diario.csv"
    pd.concat(mensais).to_csv(cob_m, index=False)
    pd.concat(diarios).to_csv(cob_d, index=False)

    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    regras = {
        "dia": f"dia civil local (UTC{FUSO_LOCAL_H:+d})",
        "tmax_valida": f">= {a.min_horas} valores horários de temperatura máxima na hora anterior, entre "
                       f"{LIMITES['temp_max_c'][0]} e {LIMITES['temp_max_c'][1]} °C",
        "prec_valida": f">= {a.min_horas} valores horários de precipitação, entre "
                       f"{LIMITES['precipitacao_mm'][0]} e {LIMITES['precipitacao_mm'][1]} mm/h",
        "completo": "24/24 horas com temperatura máxima e precipitação",
        "denominador": f"{inicio} a {hoje} (data de execução); dias após o último dado publicado contam como sem dado",
        "desde_ref": f"colunas *_desde_ref contam a partir de {referencia}",
    }
    meta_comum = {
        "fonte": "INMET — lista de estações (API apitempo) e portal de dados históricos (zips anuais horários)",
        "endpoints_usados": {"estacoes_automaticas": URL_LISTAS["T"], "estacoes_convencionais": URL_LISTAS["M"],
                             "dados": URL_ZIP.format(ano="{ano}")},
        "endpoints_testados_indisponiveis": {
            f"{URL_API}/estacao/{{ini}}/{{fim}}/{{cod}}": "HTTP 204 sem conteúdo (rota legada sem token desativada)",
            f"{URL_API}/estacao/diaria/{{ini}}/{{fim}}/{{cod}}": "HTTP 404 E_ROUTE_NOT_FOUND",
        },
        "zips": {k: {"last_modified": v.get("last_modified"), "bytes": v.get("bytes")}
                 for k, v in manifesto["zips"].items() if int(k) in anos},
        "ultimo_registro_horario_publicado_utc": str(ultimo_publicado) if ultimo_publicado is not None else None,
        "data_acesso": agora[:10], "data_processamento_utc": agora,
        "script": "scripts/download/baixar_estacoes_inmet.py",
        "parametros": {"codigo_ibge": a.codigo_ibge, "raio_km": a.raio_km, "inicio": str(inicio),
                       "referencia": str(referencia), "min_horas": a.min_horas},
        "centro_da_busca": {**info_centro, "definicao": "centroide do limite municipal (config/area_estudo.geojson) "
                            "em EPSG:31981; não é a sede urbana"},
        "licenca": "dados abertos (INMET)",
        "regras_cobertura": regras,
    }
    _gravar_json(base.with_suffix(".json"), {
        **meta_comum, "produto": [base.with_suffix(".geojson").name, base.with_suffix(".csv").name],
        "crs": CRS_PADRAO, "n_estacoes": len(tab),
        "transformacao": "estações das listas T e M a até raio_km do centroide; coordenadas reprojetadas para "
                         "EPSG:31981; distância euclidiana em UTM; cobertura diária calculada do CSV horário do portal",
        "colunas": list(tab.columns),
        "observacao": "estações convencionais não têm CSV nos zips do portal; para elas a cobertura fica zerada",
    })
    for p, desc in [(cob_m, "uma linha por estação e mês: dias válidos, completos e percentuais"),
                    (cob_d, "uma linha por estação e dia: horas válidas de tmax e precipitação e flags")]:
        _gravar_json(p.with_suffix(".json"), {**meta_comum, "produto": p.name, "transformacao": desc})
    logger.info("Gravados: %s(.geojson/.csv/.json), %s, %s", base.name, cob_m.name, cob_d.name)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, FileNotFoundError, requests.RequestException) as erro:
        logger.error("%s", erro)
        sys.exit(1)
