"""Padrões proibidos no repositório público, em duas camadas (lote 125).

  A) LITERAIS SENSÍVEIS — arquivo LOCAL, fora do git:
     .git/info/padroes_proibidos_literais.txt (um regex por linha; '#' = comentário).
     Severidade dura, sem isenção. O conteúdo NUNCA é impresso: quem casar com um
     literal recebe só o número da linha do arquivo local.
  B) FORMAS — arquivo versionado config/padroes_proibidos_formas.txt
     (severidade <TAB> rótulo <TAB> regex), com a tabela de isenção das formas
     contextuais em config/padroes_proibidos_isencoes.txt.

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


def carregar_isencoes(raiz: Path = RAIZ) -> set[str]:
    arq = raiz / ARQ_ISENCOES
    return {l.strip() for l in arq.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.lstrip().startswith("#")}


def violacoes(texto: str, padroes: list[Padrao], isento: bool = False) -> list[str]:
    """Rótulos dos padrões que casam com o texto (nunca o trecho).

    isento=True ignora só os contextuais; duros e literais valem sempre.
    """
    return [p.rotulo for p in padroes
            if not (isento and p.severidade == "contextual") and p.regex.search(texto)]
