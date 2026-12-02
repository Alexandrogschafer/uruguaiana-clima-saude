"""
Teste da voz do livro no apêndice A (lote 150).

O livro declara limite de método e nunca a cronologia do projeto (equipe, responsável, decisão interna, data de
adoção, lote). O catálogo fala assim com razão; o gerador tira essas marcas. Este teste impede que voltem:
  a) as regras de voz_do_livro() levam os textos do catálogo achados no lote 149 ao texto editado à mão no livro;
  b) o detector marcas_de_cronologia() acha as marcas e não confunde fato da fonte ("responsável ANA",
     "Rendimento do Responsável");
  c) a saída do gerador sobre o catálogo real não contém nenhuma marca (lote 152: nem "pendente"/"pendência").
     Sem a camada local de literais o gerador não roda, e o teste FALHA em vez de passar sem conferir (mesma regra de test_regras_publicas.py).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "livro"))
import apendice_a as ap  # noqa: E402

# (catálogo, como o livro diz) — os quatro primeiros são o texto que o livro já traz editado à mão
CASOS = [
    ("UF e municipal (qualidade intermediária); limite municipal da área de estudo do projeto",
     "UF e municipal (qualidade intermediária); limite municipal da área de estudo"),
    ("CNES (Ministério da Saúde), revisado e corrigido pela equipe do projeto com informações dos profissionais de "
     "saúde do município — versão 4, 2026",
     "CNES (Ministério da Saúde), revisado e corrigido com informações dos profissionais de saúde do município — "
     "versão 4, 2026"),
    ("MERGE (CPTEC/INPE), grade diária agregada para total mensal — fonte principal adotada pelo projeto desde "
     "02/11/2026; CHIRPS v2.0 (UCSB) avaliado e não utilizado",
     "MERGE (CPTEC/INPE), grade diária agregada para total mensal — fonte principal adotada neste livro; "
     "CHIRPS v2.0 (UCSB) avaliado e não utilizado"),
    ("ato oficial; liberada quanto a direito de uso no livro, na base de dados e no portal do projeto "
     "(decisão do responsável de 25/11/2026)",
     "ato oficial; liberada quanto a direito de uso no livro, na base de dados e no portal"),
    ("estático (v5) (lote 144)", "estático (v5)"),
    ("cópia local só para pesquisa, não redistribuída pelo projeto", "cópia local só para pesquisa, não redistribuída"),
    # lote 152: "pendente" é estado do trabalho; o livro diz o fato (células de licença como saem do passo 6)
    ("obra acadêmica em repositório institucional — autorização do autor pendente",
     "obra acadêmica em repositório institucional — autorização do autor não obtida"),
    ("não declarada pela fonte — autorização pendente", "não declarada pela fonte — autorização não obtida"),
    ("versão da CC-BY não declarada; a página geral de termos do MapBiomas fala em CC-BY-SA (não lida; divergência pendente)",
     "versão da CC-BY não declarada; a página geral de termos do MapBiomas fala em CC-BY-SA (termos gerais não lidos; "
     "divergência entre o fact sheet e os termos)"),
]


@pytest.mark.parametrize("catalogo,livro", CASOS)
def test_voz_do_livro_reescreve(catalogo, livro):
    assert ap.marcas_de_cronologia(catalogo), "o caso do catálogo deveria ter marca"
    assert ap.voz_do_livro(catalogo) == livro
    assert ap.marcas_de_cronologia(livro) == []


@pytest.mark.parametrize("fato_da_fonte", [
    'estação pluviométrica 02957003 "URUGUAIANA" (responsável ANA, operadora SGB-CPRM)',
    "IBGE — Censo 2022, Agregados por Setores Censitários: Rendimento do Responsável",
    "estático (Censo 2022; camada de não setorizadas atualizada pelo IBGE em 10/04/2026)",
    "fonte principal adotada neste livro",
    # lote 152: "pendente" dentro de palavra não é marca (glossário do apêndice)
    "os testes de tendência tratam anos dependentes como independentes",
    "o teste supõe um modelo independente",
    "**Autocorrelação.** Dependência entre valores vizinhos de uma série",
])
def test_fato_da_fonte_nao_e_marca(fato_da_fonte):
    assert ap.marcas_de_cronologia(fato_da_fonte) == []
    assert ap.voz_do_livro(fato_da_fonte) == fato_da_fonte


def test_saida_do_gerador_sem_cronologia(tmp_path):
    tabela, registro = tmp_path / "apendice_a.md", tmp_path / "apendice_a.json"
    r = subprocess.run([sys.executable, str(RAIZ / "scripts" / "livro" / "apendice_a.py"), "--codigo-ibge", "4322400",
                        "--tabela", str(tabela), "--registro", str(registro)], capture_output=True, text=True)
    assert r.returncode == 0, f"gerador falhou: {r.stderr[-400:]}"
    achados = [(n, m) for n, linha in enumerate(tabela.read_text(encoding="utf-8").splitlines(), 1)
               for m in ap.marcas_de_cronologia(linha)]
    assert achados == [], f"cronologia de projeto na saída: {achados}"
    # lote 152: nenhuma forma de "pendente"/"pendência" na tabela (o glossário fica fora da saída do gerador)
    assert re.findall(r"(?i)\bpendentes?\b|\bpendências?\b", tabela.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("marca", ["autorização pendente", "duas pendentes", "uma pendência", "pendências de leitura"])
def test_pendente_e_marca(marca):
    """Lote 152: a palavra inteira é marca (estado do trabalho), no singular e no plural."""
    assert ap.marcas_de_cronologia(marca)
