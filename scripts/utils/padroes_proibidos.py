"""Padrões proibidos no repositório público, em duas camadas (lote 125).

  A) LITERAIS SENSÍVEIS — arquivo LOCAL, fora do git:
     .git/info/padroes_proibidos_literais.txt (um regex por linha; '#' = comentário).
     Severidade dura, sem isenção. O conteúdo NUNCA é impresso: quem casar com um
     literal recebe só o número da linha do arquivo local.
  B) FORMAS — arquivo versionado config/padroes_proibidos_formas.txt
     (severidade <TAB> rótulo <TAB> regex), com a tabela de isenção das formas
     contextuais em config/padroes_proibidos_isencoes.txt — POR COLUNA de CSV
     (caminho <TAB> coluna), nunca por arquivo inteiro (lote 148).

Usado pela trava pré-commit (scripts/git_hooks/pre-commit) e pelo apêndice A do
livro (scripts/livro/apendice_a.py). Os dois tratam a falta da camada A de modo
OPOSTO, de propósito — ver `carregar_literais`.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
ARQ_FORMAS = "config/padroes_proibidos_formas.txt"
ARQ_ISENCOES = "config/padroes_proibidos_isencoes.txt"
NOME_LITERAIS = "info/padroes_proibidos_literais.txt"
# lote 149: e-mail esperado do autor e do committer, na mesma camada local (fora do git)
NOME_AUTOR = "info/padroes_proibidos_autor.txt"
SEVERIDADES = ("duro", "contextual")


class LiteraisAusentes(RuntimeError):
    """A camada A (literais locais) não existe ou não tem nenhum padrão."""


@dataclass(frozen=True)
class Padrao:
    severidade: str  # "duro" | "contextual"
    rotulo: str      # para literal: "literal local, linha N" (nunca o termo)
    regex: re.Pattern


def caminho_literais(raiz: Path = RAIZ) -> Path:
    """Caminho do arquivo local de literais (respeita worktree via git rev-parse)."""
    try:
        p = subprocess.run(["git", "rev-parse", "--git-path", NOME_LITERAIS], cwd=raiz,
                           check=True, capture_output=True, text=True).stdout.strip()
        return (raiz / p).resolve() if not Path(p).is_absolute() else Path(p)
    except (OSError, subprocess.CalledProcessError):
        return raiz / ".git" / NOME_LITERAIS


def carregar_literais(raiz: Path = RAIZ, obrigatorio: bool = True) -> list[Padrao]:
    """Literais da camada A, como padrões duros.

    obrigatorio=True  -> levanta LiteraisAusentes se o arquivo faltar ou estiver vazio
                         (uso do apêndice: sem a lista, não há filtro e o conteúdo vazaria);
    obrigatorio=False -> devolve [] (uso da trava: sem a lista, perde-se só uma checagem).
    A mensagem de erro cita o caminho do arquivo, nunca o conteúdo.
    """
    arq = caminho_literais(raiz)
    padroes: list[Padrao] = []
    try:
        linhas = arq.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        linhas = []
    for n, linha in enumerate(linhas, 1):
        s = linha.strip()
        if not s or s.startswith("#"):
            continue
        try:
            rx = re.compile(s, re.IGNORECASE)
        except re.error:
            # não repete o termo na mensagem
            raise ValueError(f"regex inválido em {arq}, linha {n}") from None
        padroes.append(Padrao("duro", f"literal local, linha {n}", rx))
    if not padroes and obrigatorio:
        raise LiteraisAusentes(f"camada de literais ausente ou vazia: {arq}")
    return padroes


def carregar_autor_esperado(raiz: Path = RAIZ) -> str | None:
    """E-mail esperado do autor e do committer (camada local, lote 149); None se o arquivo faltar ou só tiver comentário."""
    arq = caminho_literais(raiz).with_name(Path(NOME_AUTOR).name)
    try:
        linhas = arq.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return None
    validas = [s.strip() for s in linhas if s.strip() and not s.strip().startswith("#")]
    if len(validas) > 1:
        raise ValueError(f"{arq}: esperada uma só linha com o e-mail")
    return validas[0].lower() if validas else None


def conferir_autor(esperado: str | None, email_autor: str, email_committer: str) -> tuple[list[str], list[str]]:
    """(avisos, bloqueios) da conferência de identidade do commit.

    Sem e-mail esperado (camada local ausente): só AVISA — travar o commit de quem acabou de clonar
    seria pior que o problema. As mensagens nunca repetem o e-mail recusado (pode ser pessoal).
    """
    if esperado is None:
        return ([f"conferência de autor DESLIGADA: {NOME_AUTOR} ausente ou vazio dentro de .git/"], [])
    bloqueios = []
    for papel, email in (("autor", email_autor), ("committer", email_committer)):
        if email.strip().lower() != esperado:
            bloqueios.append(f"e-mail do {papel} não é o noreply esperado (camada local {NOME_AUTOR})")
    return ([], bloqueios)


def carregar_formas(raiz: Path = RAIZ) -> list[Padrao]:
    """Formas da camada B (versionada). Falha se o arquivo faltar ou tiver linha malformada."""
    arq = raiz / ARQ_FORMAS
    padroes = []
    for n, linha in enumerate(arq.read_text(encoding="utf-8").splitlines(), 1):
        if not linha.strip() or linha.lstrip().startswith("#"):
            continue
        partes = linha.split("\t")
        if len(partes) != 3 or partes[0] not in SEVERIDADES:
            raise ValueError(f"{ARQ_FORMAS}, linha {n}: esperado severidade<TAB>rótulo<TAB>regex")
        padroes.append(Padrao(partes[0], partes[1], re.compile(partes[2], re.IGNORECASE)))
    if not padroes:
        raise ValueError(f"{ARQ_FORMAS} sem nenhum padrão")
    return padroes


def carregar_isencoes(raiz: Path = RAIZ) -> dict[str, set[str]]:
    """Isenção POR COLUNA: {caminho de CSV: {colunas isentas das formas contextuais}}.

    Cada linha do arquivo é ``caminho<TAB>coluna``. Linha só com caminho (isenção do
    arquivo inteiro) é recusada: a exceção é por campo nomeado, nunca por arquivo.
    """
    arq = raiz / ARQ_ISENCOES
    isencoes: dict[str, set[str]] = {}
    for n, linha in enumerate(arq.read_text(encoding="utf-8").splitlines(), 1):
        if not linha.strip() or linha.lstrip().startswith("#"):
            continue
        partes = [x.strip() for x in linha.split("\t")]
        if len(partes) != 2 or not all(partes) or not partes[0].endswith(".csv"):
            raise ValueError(f"{ARQ_ISENCOES}, linha {n}: esperado caminho.csv<TAB>coluna "
                             "(isenção de arquivo inteiro não é aceita)")
        isencoes.setdefault(partes[0], set()).add(partes[1])
    return isencoes


def texto_sem_colunas(texto: str, colunas: set[str]) -> str | None:
    """O CSV com as colunas isentas esvaziadas, para conferir as formas contextuais no resto.

    Devolve None se o texto não se lê como CSV (aí quem chama confere o texto inteiro, sem
    isenção). Coluna isenta que não existe no cabeçalho é erro de configuração: ValueError.
    """
    import csv
    import io
    try:
        linhas = list(csv.reader(io.StringIO(texto)))
    except csv.Error:
        return None
    if not linhas:
        return texto
    cabecalho = linhas[0]
    faltam = colunas - set(cabecalho)
    if faltam:
        raise ValueError(f"coluna isenta ausente do cabeçalho: {sorted(faltam)}")
    idx = {i for i, c in enumerate(cabecalho) if c in colunas}
    saida = io.StringIO()
    w = csv.writer(saida, lineterminator="\n")
    w.writerow(cabecalho)
    for linha in linhas[1:]:
        w.writerow(["" if i in idx else v for i, v in enumerate(linha)])
    return saida.getvalue()


def violacoes(texto: str, padroes: list[Padrao], isento: bool = False) -> list[str]:
    """Rótulos dos padrões que casam com o texto (nunca o trecho).

    isento=True ignora só os contextuais; duros e literais valem sempre.
    """
    return [p.rotulo for p in padroes
            if not (isento and p.severidade == "contextual") and p.regex.search(texto)]
