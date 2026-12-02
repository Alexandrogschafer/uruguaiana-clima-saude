# Trava pré-commit

`scripts/git_hooks/pre-commit` roda antes de cada commit e examina **só os
arquivos em stage**. Bloqueia o commit e diz o arquivo e a regra, sem mostrar o
trecho encontrado.

## Instalação (uma vez por clone)

```bash
sh scripts/git_hooks/instalar.sh
```

O instalador é idempotente. Ele põe em `.git/hooks/pre-commit` um repasse que
executa o roteiro versionado, de modo que mudança na trava vale no commit
seguinte sem reinstalar (lote 125). Ele **não** cria o arquivo de literais
(ver abaixo): só avisa se faltar.

## Duas camadas de padrões (lote 125)

| Camada | Arquivo | No git? | O que tem |
|---|---|---|---|
| A, literais | `.git/info/padroes_proibidos_literais.txt` | **não** | termos sensíveis, um regex por linha (`#` é comentário). O conteúdo não se copia para arquivo versionado, log, relatório nem mensagem de erro |
| B, formas | `config/padroes_proibidos_formas.txt` | sim | formas inócuas em si: caminho de pasta pessoal, atribuição de credencial e formatos de chave, frases de processo editorial |
| isenções | `config/padroes_proibidos_isencoes.txt` | sim | **colunas** de CSV (`caminho<TAB>coluna`) isentas das formas **contextuais**; isenção de arquivo inteiro é recusada (lote 148) |

Severidade:

- **duro**: literais, formas de caminho e de credencial. Barram sempre, em
  qualquer arquivo de texto, sem isenção.
- **contextual**: frases de processo editorial. Barram em todo lugar, menos
  nas colunas que guardam referência bibliográfica de terceiro (`fonte` do
  catálogo de fontes; `referencia` das listas de documentos). As outras colunas
  desses arquivos seguem conferidas, e o duro vale também nas colunas isentas.
  Risco não coberto: frase de processo editorial deste projeto escrita dentro
  de uma coluna isenta passa; a defesa ali é o literal local e a leitura do diff.

Vocabulário solto de bibliografia (nome de revista, a palavra "artigo" etc.)
não é bloqueado: citação de obra publicada por terceiros é procedência de
método e tem de ficar no repositório. Se um padrão barrar uma citação, o
errado é o padrão. Cada regex do arquivo de formas é escrito de modo a não
casar com o próprio texto (letra entre colchetes).

### Sem a camada A

Num clone sem o arquivo de literais (clone de terceiro, por exemplo), a trava
**avisa em destaque** e segue com as demais regras: perde-se só essa checagem.
O apêndice A do livro (`scripts/livro/apendice_a.py`) faz o contrário e
**recusa rodar**, porque sem a lista não há filtro e o conteúdo sairia no
livro. A assimetria é proposital.

## Regras

| Regra | Bloqueia |
|---|---|
| a | qualquer caminho em `data/campo/` ou `data/auditoria_cnes/` |
| b | formas da camada B no conteúdo de qualquer arquivo de texto (contextuais também no caminho), conforme a severidade |
| c | texto (.py .js .html .md .csv .json .yml .txt .geojson) com padrão de CPF; em CSV/GeoJSON, telefone com DDD 53 (formatado, ou só dígitos numa coluna de contato). Coordenadas e códigos numéricos não casam |
| d | PDF, .qgz, .gpkg, .shp, .tif/.tiff, .zip, salvo exceção por caminho exato (`EXCECOES_BINARIOS`) |
| e | arquivo maior que 5 MB, salvo exceção por caminho exato (`EXCECOES_GRANDES`) |
| f | literais da camada A, no caminho e no conteúdo; a mensagem diz só a linha do arquivo local |
| g | e-mail do **autor** ou do **committer** diferente do noreply do GitHub guardado em `.git/info/padroes_proibidos_autor.txt` (ver abaixo) |

As listas de exceção de d/e foram tiradas do `git ls-files` em 2026-10-21 e
estão vazias.

## Regra g — e-mail do autor (lote 149)

**O que faz.** Antes de cada commit, a trava pergunta ao git (`git var
GIT_AUTHOR_IDENT` e `GIT_COMMITTER_IDENT`) qual autor e qual committer o commit
vai levar — o que já resolve `user.email`, as variáveis `GIT_AUTHOR_EMAIL` /
`GIT_COMMITTER_EMAIL` e `--author` — e recusa o commit se algum dos dois e-mails
não for o esperado. A mensagem não repete o e-mail recusado. Em
`--commit <sha>`, confere o autor e o committer daquele commit; em `--todos`,
não confere (não há commit).

**De onde vem o esperado.** De `.git/info/padroes_proibidos_autor.txt`, ao lado
dos literais, na mesma camada local fora do git: uma linha com o e-mail noreply
(`#` é comentário). Não fica no código nem no arquivo de literais (lá cada linha
é termo proibido). Sem o arquivo, a regra **avisa em destaque e segue**, como a
camada A na trava: travar o commit de quem acabou de clonar seria pior que o
problema. Num clone novo, criar o arquivo e fixar a configuração local:

```bash
git config --local user.email <noreply do GitHub>
git config --local user.name  "<nome>"
git config --local user.email > .git/info/padroes_proibidos_autor.txt
```

**Por que existe.** Configuração do git se perde (basta clonar de novo ou cair
no nível global de outra máquina), e e-mail pessoal em autor de commit fica
público com o push. A configuração local é a primeira camada; a trava é a
segunda, porque roda em todo commit.

**O que não alcança.** O histórico já publicado: os commits de julho e agosto
de 2026 com e-mail pessoal no autor ficam como estão (decisão de 02/12/2026,
sem reescrita). A regra também não roda com `git commit --no-verify`, nem nos
commits que o git cria sem passar pelo gancho pre-commit (rebase, cherry-pick,
`git commit-tree`).

## Conferência sem commitar

```bash
python3 scripts/git_hooks/pre-commit --todos          # todos os arquivos rastreados no HEAD
python3 scripts/git_hooks/pre-commit --commit <sha>   # arquivos de um commit
python -m pytest scripts/git_hooks/                   # testes da trava
```

## Contorno consciente

Quando o bloqueio for falso positivo conferido:

```bash
git commit --no-verify
```

Use só depois de abrir o arquivo e confirmar que nada sensível vai junto. Se o
falso positivo se repetir, ajuste o padrão em `config/padroes_proibidos_formas.txt`
(ou a isenção), nunca o conteúdo citado de terceiros.
