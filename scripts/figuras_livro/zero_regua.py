"""Conversão entre leitura da régua (cm) e altitude (m) — rodada A44.

Há duas referências de zero em uso para a régua da estação 77150000 (rio
Uruguai em Uruguaiana); nenhuma é tratada aqui como "a correta", e toda
conversão devolve, junto com o valor, o zero usado e a procedência dele:

  - "sgb": 38,627 m — SGB/CPRM, levantamento GNSS (PPP) referido ao datum de
    Imbituba (hgeoHNOR_IMBITUBA / MAPGEO2015), nota técnica de 2024
    (Marcuzzo, Silva e Mendes; acervo D013, p. 3);
  - "estudos": 39,46 m — zero implícito nos estudos anteriores (Aimon, 2017,
    Quadro 1: cota topográfica − leitura de régua = 39,46 m nas dez linhas);
    nenhuma fonte localizada declara a sua origem (rodada A43).

A leitura do pico de 1983 também tem duas versões na própria base da ANA:
1.356 cm é a média diária de 19/07/1983 (valor da tabela do SGB e o usado
pelos estudos) e 1.358 cm é a leitura das 17h do mesmo dia. Não há padrão
(rodada A46): quem pede a leitura de 1983 declara qual quer.

Parametrizado por código de estação: outro município entra acrescentando a
sua estação em ZEROS_REGUA.
"""

from __future__ import annotations

ESTACAO_PADRAO = "77150000"

ZEROS_REGUA = {
    "77150000": {
        "sgb": {
            "zero_m": 38.627,
            "rotulo": "zero do SGB",
            "procedencia": "SGB/CPRM, GNSS referido ao datum de Imbituba (nota técnica de 2024)",
            "declarado": True,
        },
        "estudos": {
            "zero_m": 39.46,
            "rotulo": "zero dos estudos anteriores",
            "procedencia": "usado em estudos anteriores (Aimon, 2017); origem não declarada em nenhuma fonte localizada",
            "declarado": False,
        },
    },
}

LEITURAS_1983 = {
    "77150000": {
        "media_diaria": {"cota_cm": 1356, "descricao": "média diária de 19/07/1983"},
        "leitura_17h": {"cota_cm": 1358, "descricao": "leitura das 17h de 19/07/1983"},
    },
}


def _zero(zero: str, estacao: str) -> dict:
    try:
        return ZEROS_REGUA[estacao][zero]
    except KeyError as e:
        raise KeyError(f"zero '{zero}' não definido para a estação {estacao}") from e


def leitura_1983(qual: str, estacao: str = ESTACAO_PADRAO) -> dict:
    """Leitura de régua do pico de 1983: 'media_diaria' (1.356 cm) ou 'leitura_17h' (1.358 cm).
    Sem padrão (rodada A46): chamar sem `qual` levanta TypeError; leitura desconhecida, KeyError."""
    try:
        return {"qual": qual, **LEITURAS_1983[estacao][qual]}
    except KeyError as e:
        raise KeyError(f"leitura de 1983 '{qual}' não definida para a estação {estacao}; "
                       f"use uma de {sorted(LEITURAS_1983.get(estacao, {}))}") from e


def altitude_da_regua(cota_cm: float, zero: str, estacao: str = ESTACAO_PADRAO) -> dict:
    """Altitude da água (m) para uma leitura de régua, com o zero e a procedência no mesmo retorno."""
    z = _zero(zero, estacao)
    return {"altitude_m": z["zero_m"] + cota_cm / 100.0, "cota_cm": cota_cm, "zero": zero, "zero_m": z["zero_m"],
            "procedencia_zero": z["procedencia"], "zero_declarado": z["declarado"], "estacao": estacao}


def regua_da_altitude(altitude_m: float, zero: str, estacao: str = ESTACAO_PADRAO) -> dict:
    """Leitura de régua (cm) que corresponde a uma altitude, com o zero e a procedência no mesmo retorno."""
    z = _zero(zero, estacao)
    return {"cota_cm": (altitude_m - z["zero_m"]) * 100.0, "altitude_m": altitude_m, "zero": zero, "zero_m": z["zero_m"],
            "procedencia_zero": z["procedencia"], "zero_declarado": z["declarado"], "estacao": estacao}


def diferenca_zeros_cm(a: str = "estudos", b: str = "sgb", estacao: str = ESTACAO_PADRAO) -> float:
    return (_zero(a, estacao)["zero_m"] - _zero(b, estacao)["zero_m"]) * 100.0
