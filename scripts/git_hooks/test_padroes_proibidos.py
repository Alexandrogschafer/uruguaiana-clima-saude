"""Testes da trava em duas camadas (lote 125). Rodar: python -m pytest scripts/git_hooks/

As cadeias que a trava barra são montadas por concatenação, para este arquivo
passar pela própria trava. Os literais (camada A) são falsos, gravados numa raiz
temporária: o arquivo local verdadeiro nunca é lido aqui.
"""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
import padroes_proibidos as pp  # noqa: E402

FORMAS = pp.carregar_formas(RAIZ)


def casa(texto, isento=False):
    return pp.violacoes(texto, FORMAS, isento)


@pytest.mark.parametrize("texto", [
    "dados em /ho" + "me/fulano/projeto",
    "C:" + "\\Users\\fulano\\Downloads",
    "/mnt/c/" + "Users/fulano",
    "/User" + "s/fulano/Desktop",
    "ver ~" + "/projetos/x",
    "tok" + 'en = "' + "a1B2c3D4e5F6g7H8i9" + '"',
    "sen" + "ha=abc",
    "-----BEGIN RSA PRIVATE " + "KEY-----",
])
def test_duro_barra_mesmo_isento(texto):
    assert casa(texto, isento=True)


@pytest.mark.parametrize("texto", [
    "o texto foi sub" + "metido à revista",
    "prazo da sub" + "missão",
    "parecer do " + "revisor",
    "resposta ao revisor " + "2",
    "artigo " + "em revisão",
    "carta ao " + "editor",
    "versão do manus" + "crito",
])
def test_contextual_barra_fora_da_isencao_e_passa_na_isencao(texto):
    assert casa(texto)
    assert not casa(texto, isento=True)


@pytest.mark.parametrize("texto", [
    "Xavier et al. 2022, International Journal of Climatology",
    "Revista Brasileira de Cartografia; o artigo de Laipelt et al.",
    "periódico trimestral",
    "versão preliminar, ainda em revisão visual",
    '{"texto": "Clima", "token": "--cor-1"}',
    "Secretaria Municipal de Saúde; desenhar a planta",
    "~/.config/earthengine/credentials",
    "token = os.environ['PC_TOKEN']",
])
def test_vocabulario_e_falsos_positivos_conhecidos_passam(texto):
    assert not casa(texto)


def test_arquivo_de_formas_passa_pela_propria_trava():
    texto = (RAIZ / pp.ARQ_FORMAS).read_text(encoding="utf-8")
    assert not casa(texto)


def _raiz_falsa(tmp_path, conteudo=None):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    if conteudo is not None:
        arq = tmp_path / ".git" / pp.NOME_LITERAIS
        arq.parent.mkdir(parents=True, exist_ok=True)
        arq.write_text(conteudo, encoding="utf-8")
    return tmp_path


def test_literais_ausentes_trava_segue_apendice_falha(tmp_path):
    raiz = _raiz_falsa(tmp_path)
    assert pp.carregar_literais(raiz, obrigatorio=False) == []
    with pytest.raises(pp.LiteraisAusentes):
        pp.carregar_literais(raiz, obrigatorio=True)


def test_literais_so_comentario_contam_como_ausentes(tmp_path):
    raiz = _raiz_falsa(tmp_path, "# só comentário\n\n")
    with pytest.raises(pp.LiteraisAusentes):
        pp.carregar_literais(raiz)


def test_literal_casa_sem_revelar_termo_e_ignora_isencao(tmp_path):
    raiz = _raiz_falsa(tmp_path, "# c\ntermofalsoxyz\n")
    lit = pp.carregar_literais(raiz)
    rot = pp.violacoes("um TermoFalsoXyz aqui", lit, isento=True)
    assert rot == ["literal local, linha 2"]
    assert "termofalso" not in rot[0].lower()


@pytest.mark.skipif(shutil.which("git") is None, reason="sem git")
def test_isencoes_sao_arquivos_rastreados():
    rastreados = set(subprocess.run(["git", "ls-files"], cwd=RAIZ, capture_output=True,
                                    text=True, check=True).stdout.split())
    assert pp.carregar_isencoes(RAIZ) <= rastreados
