"""
Janela por variável das séries da grade climática (lote 122, decisão do responsável).

Substitui a regra única do lote 91 ("descartar 2025 em todas as séries da grade porque a célula perde a estação de
entrada"). Cada variável termina no último ano em que a SUA estação de entrada alimentou o recorte, APURADO do dado
de entrada do BR-DWGD (observed_data/<var>.npz), e não escrito à mão:

  - critério: num dia, o recorte (pixel urbano) é alimentado se há estação com valor válido da variável na célula ou
    nas oito vizinhas (|Δlon| e |Δlat| ≤ 1,5 célula de 0,1°); o ano conta se isso vale em ≥ 80 % dos dias; o ano
    terminal é o último que conta; anos abaixo do limiar no meio da série NÃO são recortados;
  - Uruguaiana (4322400), apurado em 2026-11-28: temperatura (Tmax e Tmin) até 2024, chuva (e o SPI, que sai dela)
    até 2025.

Usado pela ficha do município (scripts/processamento/ficha_municipio.py), pelos produtos de chuva e seca até o ano
apurado (scripts/processamento/clima_chuva_seca_janela_por_variavel.py) e pelas figuras do livro.

Arquivos de entrada (sem pickle: dado de terceiro; 'ID' e 'name_code' não são lidos):
    data/raw/br_dwgd/observed_data/{Tmax,Tmin,pr}.npz
    data/processed/clima_br-dwgd_1961-2025_mensal.json   (centro do pixel urbano, por código IBGE)
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Geod

RAIZ = Path(__file__).resolve().parents[2]
RES_GRADE = 0.1           # BR-DWGD, 0,1°
LIMIAR_ALIMENTACAO = 0.8  # fração mínima de dias do ano com estação de entrada (mesma régua dos 80 % do projeto)
VARIAVEIS = ("pr", "Tmax", "Tmin")
NOME = {"pr": "chuva", "Tmax": "temperatura máxima", "Tmin": "temperatura mínima"}
_CACHE: dict[tuple[str, str], dict] = {}


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def apurar(codigo_ibge: str, var: str) -> dict:
    """Apura o ano terminal da variável `var` no pixel urbano do município; devolve o registro completo da apuração.

    Chaves principais: ultimo_ano_valido (int ou None, se o recorte nunca teve estação de entrada na vizinhança),
    raio_criterio_km, distancia_estacao_entrada_km_mediana_no_ano_terminal, fracao_de_dias_alimentados_por_ano,
    anos_abaixo_do_limiar, entradas (arquivo e sha256 lidos).
    """
    if var not in VARIAVEIS:
        raise ValueError(f"variável {var!r}: use uma de {VARIAVEIS}")
    chave = (str(codigo_ibge), var)
    if chave in _CACHE:
        return _CACHE[chave]
    rel_m = "data/processed/clima_br-dwgd_1961-2025_mensal.json"
    j = json.loads((RAIZ / rel_m).read_text(encoding="utf-8"))
    if str(j.get("codigo_ibge")) != str(codigo_ibge):
        raise SystemExit(f"o produto mensal do BR-DWGD é do município {j.get('codigo_ibge')}, não de {codigo_ibge}: "
                         f"rode scripts/download/clima_br_dwgd.py --codigo-ibge {codigo_ibge}")
    lon, lat = (float(x) for x in j["pixels"][var]["pixel_urbano_centro"])
    rel = f"data/raw/br_dwgd/observed_data/{var}.npz"
    p = RAIZ / rel
    if not p.exists():
        raise SystemExit(f"entrada ausente: {rel} (scripts/download/clima_br_dwgd_entradas_observadas.py --variavel {var}"
                         " ou, para Tmax, scripts/download/clima_br_dwgd_estacoes_entrada.py)")
    with np.load(p, allow_pickle=False) as f:
        ll = f["lat_lon_alt"]
        la, lo = ll[:, 0].astype(float), ll[:, 1].astype(float)
        tol = 1.5 * RES_GRADE + 1e-6
        idx = np.where((np.abs(lo - lon) <= tol) & (np.abs(la - lat) <= tol))[0]
        dados = f["data"]
        n_dias = dados.shape[0]
        dados = dados[:, idx]  # só a vizinhança (pr.npz tem 14 mil estações)
    dias = pd.date_range("1961-01-01", periods=n_dias, freq="D")
    if dias[-1] != pd.Timestamp("2025-12-31"):
        raise SystemExit(f"{var}.npz com {n_dias} dias: esperado 1961-01-01 a 2025-12-31")
    geod = Geod(ellps="WGS84")
    _, _, dist = geod.inv(np.full(len(idx), lon), np.full(len(idx), lat), lo[idx], la[idx])
    dist_km = dist / 1000
    valido = np.isfinite(dados)
    fr = pd.Series(valido.any(axis=1), index=dias).groupby(dias.year).mean()
    contam = fr.index[fr >= LIMIAR_ALIMENTACAO]
    fim = int(contam.max()) if len(contam) else None
    raio = max(geod.inv(lon, lat, lon + sx * 1.5 * RES_GRADE, lat + sy * 1.5 * RES_GRADE)[2]
               for sx in (-1, 1) for sy in (-1, 1)) / 1000
    d_dia = pd.Series(np.where(valido, dist_km[None, :], np.inf).min(axis=1), index=dias)
    d_fim = float(d_dia[(d_dia.index.year == fim) & np.isfinite(d_dia)].median()) if fim else None
    dentro = (np.abs(lo[idx] - lon) <= RES_GRADE / 2 + 1e-6) & (np.abs(la[idx] - lat) <= RES_GRADE / 2 + 1e-6)
    ultimo_dia = None
    if valido.any():
        ultimo_dia = str(dias[np.where(valido.any(axis=1))[0].max()].date())
    reg = {
        "variavel": var, "recorte": "pixel urbano do BR-DWGD", "centro_lonlat": [round(lon, 4), round(lat, 4)], "entrada": rel,
        "criterio": f"estação com {var} válido na célula ou nas oito vizinhas, em ≥ 80 % dos dias do ano",
        "raio_criterio_km": raio, "distancia_estacao_entrada_km_mediana_no_ano_terminal": d_fim,
        "estacoes_de_entrada_dentro_da_celula": int(dentro.sum()), "estacoes_de_entrada_na_vizinhanca": int(len(idx)),
        "distancias_km_das_estacoes_da_vizinhanca": sorted(float(x) for x in dist_km),
        "ultimo_dia_com_entrada_na_vizinhanca": ultimo_dia,
        "ultimo_ano_valido": fim,
        "anos_abaixo_do_limiar": [int(a) for a in fr.index[fr < LIMIAR_ALIMENTACAO]],
        "fracao_de_dias_alimentados_por_ano": {str(int(a)): float(v) for a, v in fr.items()},
        "entradas": [{"arquivo": rel, "sha256": _sha256(p)}, {"arquivo": rel_m, "sha256": _sha256(RAIZ / rel_m)}],
    }
    _CACHE[chave] = reg
    return reg


def fim(codigo_ibge: str, var: str) -> int | None:
    """Ano terminal da variável no município (atalho de apurar)."""
    return apurar(codigo_ibge, var)["ultimo_ano_valido"]


def declaracao(codigo_ibge: str, var: str) -> str:
    """Frase curta, montada do dado, que diz por que a série da variável termina onde termina (para .json e rodapé)."""
    r = apurar(codigo_ibge, var)
    a = r["ultimo_ano_valido"]
    seg = r["fracao_de_dias_alimentados_por_ano"].get(str(a + 1)) if a else None
    d = r["distancia_estacao_entrada_km_mediana_no_ano_terminal"]
    onde = "dentro da célula" if r["estacoes_de_entrada_dentro_da_celula"] else "na célula vizinha"
    base = (f"{NOME[var]}: série até {a}, último ano com estação de entrada {onde} (a {f"{d:.1f}".replace(".", ",")} km do centro) em ≥ 80 % dos dias"
            if a else f"{NOME[var]}: o recorte nunca teve estação de entrada na vizinhança em 80 % dos dias de um ano")
    if a and seg is not None:
        base += f"; em {a + 1}, {f'{100 * seg:.1f}'.replace('.', ',')} % dos dias com estação de entrada na vizinhança"
    return base
