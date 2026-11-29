#!/bin/sh
# Instala a trava pré-commit neste clone (idempotente; lote 125).
#
# O gancho instalado em .git/hooks/ é só um repasse para o roteiro VERSIONADO
# scripts/git_hooks/pre-commit: mudança na trava vale no próximo commit, sem
# reinstalar. As listas lidas pela trava:
#   config/padroes_proibidos_formas.txt     formas (versionado)
#   config/padroes_proibidos_isencoes.txt   isenções das formas contextuais (versionado)
#   .git/info/padroes_proibidos_literais.txt  literais sensíveis (LOCAL, fora do git)
# O instalador NÃO cria o arquivo de literais: arquivo vazio pareceria lista
# presente, e o apêndice do livro tem de falhar quando a lista falta.
set -eu
destino=$(git rev-parse --git-path hooks/pre-commit)
literais=$(git rev-parse --git-path info/padroes_proibidos_literais.txt)
marca="# repasse da trava pré-commit versionada"

repasse=$(cat <<'FIM'
#!/bin/sh
# repasse da trava pré-commit versionada (scripts/git_hooks/instalar.sh)
raiz=$(git rev-parse --show-toplevel) || exit 1
exec python3 "$raiz/scripts/git_hooks/pre-commit" "$@"
FIM
)

if [ -f "$destino" ] && grep -q "$marca" "$destino"; then
  echo "repasse já instalado: $destino"
else
  if [ -f "$destino" ]; then
    cp "$destino" "$destino.anterior"
    echo "gancho anterior guardado em $destino.anterior"
  fi
  printf '%s\n' "$repasse" > "$destino"
  chmod +x "$destino"
  echo "repasse instalado: $destino"
fi

if [ -s "$literais" ]; then
  echo "camada de literais presente (conteúdo não exibido)"
else
  echo "AVISO: camada de literais ausente ($literais)."
  echo "  A trava segue só com as formas; o apêndice do livro vai recusar rodar."
  echo "  Preencha à mão, um regex por linha (ver scripts/git_hooks/README_hooks.md)."
fi
