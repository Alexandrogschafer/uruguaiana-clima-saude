"""Testes da conversão régua × altitude (rodada A44). Valores conferidos na rodada A43."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import zero_regua as Z  # noqa: E402


@pytest.mark.parametrize("zero, qual, esperado", [
    ("sgb", "media_diaria", 52.19), ("sgb", "leitura_17h", 52.21),
    ("estudos", "media_diaria", 53.02), ("estudos", "leitura_17h", 53.04),
])
def test_pico_1983(zero, qual, esperado):
    r = Z.altitude_da_regua(Z.leitura_1983(qual)["cota_cm"], zero)
    assert round(r["altitude_m"], 2) == esperado
    assert {"zero", "zero_m", "procedencia_zero"} <= r.keys()


def test_leitura_1983_sem_padrao():
    # rodada A46: não há leitura padrão; quem converte declara qual leitura usa
    assert not hasattr(Z, "LEITURA_1983_PADRAO")
    with pytest.raises(TypeError):
        Z.leitura_1983()
    with pytest.raises(KeyError):
        Z.leitura_1983("maxima")


@pytest.mark.parametrize("zero, cm, rel", [("sgb", 1437, 81), ("estudos", 1354, -2)])
def test_cota_53_do_plano_diretor(zero, cm, rel):
    r = Z.regua_da_altitude(53.0, zero)
    assert round(r["cota_cm"]) == cm
    assert round(r["cota_cm"] - Z.leitura_1983("media_diaria")["cota_cm"]) == rel  # distâncias da média diária
    assert r["procedencia_zero"]


def test_diferenca_dos_zeros():
    assert round(Z.diferenca_zeros_cm(), 1) == 83.3


def test_zero_desconhecido():
    with pytest.raises(KeyError):
        Z.altitude_da_regua(100, "outro")
