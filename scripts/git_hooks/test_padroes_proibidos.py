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
def test_contextual_barra_e_isento_ignora(texto):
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
def test_isencoes_sao_colunas_de_csv_rastreados():
    rastreados = set(subprocess.run(["git", "ls-files"], cwd=RAIZ, capture_output=True,
                                    text=True, check=True).stdout.split())
    isencoes = pp.carregar_isencoes(RAIZ)
    assert isencoes and set(isencoes) <= rastreados
    for caminho, colunas in isencoes.items():
        cabecalho = (RAIZ / caminho).read_text(encoding="utf-8").splitlines()[0].split(",")
        assert colunas <= set(cabecalho), caminho


def test_isencao_de_arquivo_inteiro_e_recusada(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / pp.ARQ_ISENCOES).write_text("docs/x.csv\n", encoding="utf-8")
    with pytest.raises(ValueError):
        pp.carregar_isencoes(tmp_path)


CONTEXTUAL = "texto sub" + "metido à revista"
CSV_ISENTO = ("id,referencia,observacao\n"
              f'1,"{CONTEXTUAL}",nada\n')
CSV_FORA = ("id,referencia,observacao\n"
            f'1,nada,"{CONTEXTUAL}"\n')
CONTEXTUAIS = [p for p in FORMAS if p.severidade == "contextual"]


def test_contextual_passa_so_na_coluna_isenta():
    assert not pp.violacoes(pp.texto_sem_colunas(CSV_ISENTO, {"referencia"}), CONTEXTUAIS)
    assert pp.violacoes(pp.texto_sem_colunas(CSV_FORA, {"referencia"}), CONTEXTUAIS)


def test_duro_na_coluna_isenta_continua_barrando():
    texto = "id,referencia\n" + '1,"dados em /ho' + 'me/fulano/x"\n'
    duras = [p for p in FORMAS if p.severidade == "duro"]
    assert pp.violacoes(texto, duras)  # a trava confere duras no texto inteiro


def test_coluna_isenta_ausente_e_erro():
    with pytest.raises(ValueError):
        pp.texto_sem_colunas("id,titulo\n1,x\n", {"referencia"})


# ---------------------------------------------------------------- regra g: identidade (lote 149)
# e-mails falsos; o arquivo local verdadeiro nunca é lido aqui
NOREPLY = "0000000+fulano@users.noreply." + "github.com"
OUTRO = "fulano@exemplo." + "invalid"


def _raiz_autor(tmp_path, conteudo=None):
    raiz = _raiz_falsa(tmp_path)
    if conteudo is not None:
        (raiz / ".git" / pp.NOME_AUTOR).parent.mkdir(parents=True, exist_ok=True)
        (raiz / ".git" / pp.NOME_AUTOR).write_text(conteudo, encoding="utf-8")
    return raiz


def test_autor_e_committer_certos_passam(tmp_path):
    esperado = pp.carregar_autor_esperado(_raiz_autor(tmp_path, f"# c\n{NOREPLY}\n"))
    assert pp.conferir_autor(esperado, NOREPLY, NOREPLY.upper()) == ([], [])


def test_autor_errado_barra_sem_repetir_o_email(tmp_path):
    esperado = pp.carregar_autor_esperado(_raiz_autor(tmp_path, NOREPLY + "\n"))
    avisos, bloqueios = pp.conferir_autor(esperado, OUTRO, NOREPLY)
    assert not avisos and len(bloqueios) == 1 and "autor" in bloqueios[0]
    assert "fulano" not in bloqueios[0]


def test_committer_errado_barra(tmp_path):
    esperado = pp.carregar_autor_esperado(_raiz_autor(tmp_path, NOREPLY + "\n"))
    avisos, bloqueios = pp.conferir_autor(esperado, NOREPLY, OUTRO)
    assert not avisos and len(bloqueios) == 1 and "committer" in bloqueios[0]


@pytest.mark.parametrize("conteudo", [None, "# só comentário\n\n"])
def test_camada_de_autor_ausente_avisa_e_segue(tmp_path, conteudo):
    esperado = pp.carregar_autor_esperado(_raiz_autor(tmp_path, conteudo))
    assert esperado is None
    avisos, bloqueios = pp.conferir_autor(esperado, OUTRO, OUTRO)
    assert avisos and not bloqueios


def test_camada_de_autor_com_duas_linhas_e_erro(tmp_path):
    with pytest.raises(ValueError):
        pp.carregar_autor_esperado(_raiz_autor(tmp_path, f"{NOREPLY}\n{OUTRO}\n"))
