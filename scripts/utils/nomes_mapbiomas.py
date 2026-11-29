"""
Normalização de grafia dos nomes de classe do MapBiomas (lote 87).

A legenda oficial da Coleção 11 (legend_code_mapbiomas_brazil_collection_11.csv), como publicada, traz erros de
grafia em classes que a Coleção 10 grafa corretamente. O arquivo bruto fica como baixado
(data/raw/tabular/mapbiomas_legendas/); a correção é aplicada aqui, na leitura, para que os produtos derivados
usem um nome só por classe nas duas coleções.

Só entra aqui erro de grafia (letra, plural, caixa) de uma classe que não está em dúvida. Mudança de nome ou de
escopo entre coleções (ex.: 50 "Restinga Herbácea" × "Restinga Herbácea ou Arbustiva", 75 com e sem "(beta)")
NÃO é corrigida: fica como a fonte publicou e vai para decisão do responsável.
"""

from __future__ import annotations

# (código, nome como publicado) -> nome corrigido. Chave pelo par para não trocar um nome certo de outro código.
CORRECOES_PT_BR: dict[tuple[int, str], str] = {
    (21, "Mosaico de usos"): "Mosaico de Usos",                         # caixa, como na C10
    (25, "Outras Área não Vegetadas"): "Outras Áreas não Vegetadas",    # plural, como na C10
    (91, "Parque eólico (beta)"): "Parque Eólico (beta)",               # caixa, padrão dos demais nomes
}
CORRECOES_EN: dict[tuple[int, str], str] = {
    (29, "Rocky Outrcrop"): "Rocky Outcrop",
    (46, "Coffe"): "Coffee",
}


def normalizar(codigo: int, nome: str, idioma: str = "pt_br") -> str:
    """Nome com a grafia corrigida (espaços das pontas removidos); devolve o próprio nome se não houver correção."""
    nome = str(nome).strip()
    tabela = CORRECOES_PT_BR if idioma == "pt_br" else CORRECOES_EN
    return tabela.get((int(codigo), nome), nome)
