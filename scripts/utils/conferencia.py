"""
Gravação do .json irmão de produto sem apagar a conferência do responsável.

Regra do projeto: produto derivado só é congelado depois da conferência no
mapa. Um script que regrava o .json com status fixo ("pendente de
conferência") apaga esse registro. Toda escrita de .json de produto passa
por aqui.

Duas entradas:

- ``gravar_produto(caminho, escrever, meta)``: o script entrega uma função que
  escreve o produto num caminho; ela escreve num temporário ao lado, compara
  com o que já existe e só então decide. É a forma completa: o arquivo
  anterior nunca é perdido e o congelado nunca é sobrescrito.
- ``registrar_meta(caminho, meta)``: para scripts que já escreveram o produto
  no lugar e só gravam o .json. Mesma decisão, mas a comparação usa o sha256
  registrado no .json anterior (``sha256_congelado`` ou ``sha256``); como o
  arquivo anterior já foi substituído, ele não pode ser guardado. Se o .json
  anterior estava congelado e o produto mudou, para com erro.

Decisão, quando existe .json anterior com campos de conferência:

- produto IGUAL ao conferido: os campos de conferência e de congelamento
  ficam como estavam (e os campos que só existem no .json anterior, como
  notas acrescentadas à mão); entra uma linha em ``nota_regeneracao``;
- DIFERENTE: o arquivo e o .json anteriores vão para ``_anteriores_conferencia/``
  com sufixo de data; o novo .json sai com status pendente e o campo
  ``conferencia_invalidada``; um aviso em destaque sai no log e no fim da
  execução;
- DIFERENTE e congelado: nada é gravado; ``ProdutoCongeladoError`` com o
  produto, o sha256 esperado e o obtido.

GeoPackage — comparação pelo conteúdo (decisão do responsável, lote 104):
o GDAL grava a hora da escrita em ``gpkg_contents.last_change`` (e, quando
há metadado, em ``gpkg_metadata_reference.timestamp``), então o mesmo conteúdo
dá bytes diferentes a cada gravação e o sha256 do arquivo nunca se repete.
Por isso, quando os bytes diferem e o produto é .gpkg, "regerado idêntico"
quer dizer, nesta ordem:

1. mesma lista de camadas (``gpkg_contents.table_name``) — camada a menos ou a
   mais é DIFERENTE, mesmo que as linhas das outras camadas sejam iguais;
2. mesmo CRS em cada camada (organização e código em ``gpkg_spatial_ref_sys``,
   via ``srs_id`` de ``gpkg_contents``) — CRS trocado é DIFERENTE, mesmo com as
   mesmas coordenadas;
3. mesmo conteúdo de todas as tabelas do arquivo (linhas das camadas, esquema,
   ``gpkg_contents``, ``gpkg_geometry_columns``, ``gpkg_spatial_ref_sys``,
   extensões).

Ficam fora da comparação só: as colunas ``last_change`` e ``timestamp`` (carimbo
de data da gravação) e as tabelas ``rtree_*`` (índice espacial, derivado da
geometria) e ``sqlite_*`` (controle interno do SQLite). A comparação por
conteúdo só vale quando o arquivo em disco ainda tem o sha256 de referência;
aí o arquivo anterior fica no lugar e o ``sha256_congelado`` continua valendo.
A nota de regeração diz qual comparação foi usada.

Liberação (lote 105): há dois caminhos, e o congelamento exige um deles.

- conferência no mapa (``conferido_por_responsavel``, ``data_conferencia``, ``meio``,
  ``nota_conferencia``; LST: ``conferido_em``/``conferido_por``): obrigatória para
  produto com geometria (vetor ou raster);
- verificação por recálculo (``verificado_por_recalculo``, ``data_verificacao``,
  ``meio``, ``contra_o_que``): só para produto sem geometria (tabela de teste
  estatístico, resumo numérico), em que não há o que conferir num mapa. Gravada por
  ``registrar_verificacao_recalculo``, que recusa produto com geometria.

O que conta como recálculo (critério do responsável, lote 106):

- CONTA: recalcular por caminho independente (outro código, outra ordem de
  operações) ou comparar contra fonte independente (produto anterior do
  projeto, valor publicado pela fonte, transcrição de documento), cobrindo
  TODAS as linhas e TODAS as colunas que o produto afirma.
- NÃO CONTA: reexecutar o mesmo script e obter o mesmo arquivo (isso mede
  determinismo, não correção); conferir uma coluna ou um subconjunto de
  linhas; qualquer recálculo feito sobre versão anterior do produto.
- Cobertura parcial: o campo ``meio`` tem de dizer o que ficou fora
  (``fora_da_cobertura``), e a liberação NÃO vale para congelamento. O
  registro leva ``cobertura`` = "total" ou "parcial"; ``congelar`` só aceita
  recálculo com cobertura "total" e com o ``sha256_verificado`` igual ao do
  arquivo (recálculo de versão anterior não vale).

Fonte bruta baixada (lote 110): terceiro caminho de liberação, "integridade_e_procedencia",
por ``congelar_fonte_bruta``. Arquivo baixado de terceiro não se recalcula: o que o atesta é
integridade (o arquivo é o que foi baixado) e procedência (de onde, quando, com que consulta,
por qual script). Vale SOMENTE para arquivo sob ``data/raw/``; é recusado explicitamente para
``data/processed/``, ``data/paineis/`` e ``docs/`` (trava, com teste), e para qualquer outro
lugar fora de ``data/raw/``. Também recusa arquivo com geometria, mesmo em ``data/raw/``
(leitura conservadora de "nenhuma das duas vale para produto geográfico"; se fonte bruta
geográfica puder congelar por esta via é decisão do responsável). Exige, todas, recusando se faltar qualquer uma:

- sha256 do arquivo registrado no .json e conferido no momento do congelamento;
- data E hora do acesso;
- origem: endpoint ou URL da consulta e os parâmetros usados;
- intervalo coberto pelos dados (início e fim) e número de linhas — conferidos contra o arquivo
  quando é CSV (contagem de linhas; mínimo e máximo da coluna de data, se houver);
- o script que baixou o arquivo, por caminho no repositório (tem de existir).

Não exige ``forma_gravacao`` completa (o arquivo bruto é gravado pelo script de download), mas
registra no .json qual script gravou (``integridade_e_procedencia.script_download``). Quando
há download anterior da mesma fonte, ``comparar_downloads`` registra a estabilidade (linhas em
comum, quantas conferem por chave e por valor, quantas são novas sem termo de comparação) em
``comparacao_download_anterior``: campo INFORMATIVO, não é cobertura e não bloqueia.

Resumo dos três caminhos:

- produto derivado sem geometria: libera por recálculo independente com cobertura total;
- fonte bruta baixada (data/raw/): libera por integridade e procedência;
- produto geográfico (vetor, raster, tabela com geometria): nenhum dos dois vale; só é
  congelado depois da conferência no mapa pelo responsável.

Figura gerada por roteiro (lotes 116–118, 2026-11-28; critério do PNG revisto no lote 130,
2026-11-29): a conferência por recálculo de uma figura do livro (``scripts/figuras_livro/``)
contra a que está em ``10_figuras_livro/`` é feita por ``comparar_figura``:

- PDF: sha256 IDÊNTICO, sem tolerância. Manteve-se estável em 20 de 20 rodadas completas no
  lote 128.
- PNG: sha256 idêntico OU, com o MESMO tamanho em pixels, no máximo ``TOLERANCIA_PNG_PIXELS`` (4)
  pixels diferentes, com diferença máxima de ``TOLERANCIA_PNG_DIFERENCA`` (1) unidade por canal.
  É tolerância de antisserrilhado: o lote 128 mediu que o ``constrained_layout`` resolve a posição
  dos eixos com variação de 1 ulp conforme o estado da memória do processo, e isso às vezes vira
  2 pixels de 1 unidade numa borda (figura 2.3, nos lotes 118, 127 e 128). Tamanho diferente
  nunca é tolerado. Sempre que tolera, ``comparar_figura`` registra o que tolerou (pixels, máximo
  por canal e caixa envolvente). Antes do lote 130 a exigência era sha256 idêntico também no PNG,
  e ela não se sustentava para a 2.3.
- A tolerância vale só para figura regerada por roteiro. Produto de dado (``gravar_produto``,
  ``registrar_meta``) segue exato; o PNG diferente só é descrito (lote 129).

Desde o lote 116, ``estilo.salvar`` grava o PDF
sem ``/CreationDate`` e com ``SOURCE_DATE_EPOCH`` fixo (315532800, 1980-01-01T00:00:00Z), também
nas instâncias TTF da fonte embutida, e o PDF passou a reproduzir byte a byte. Ressalva datada:
ATÉ 2026-11-28 (lote 115 e anteriores) o PDF não reproduzia por causa dos carimbos de tempo, e o
critério aceito nessa janela foi "PNG com sha256 idêntico e PDF idêntico objeto a objeto,
ignorando só a ``/CreationDate`` e as datas da tabela ``head`` das fontes embutidas (created,
modified, checkSumAdjustment)". As conferências de figura feitas até essa data seguem esse critério.
Os PDF de ``10_figuras_livro/`` foram regravados com carimbos fixos no lote 118 (PNG inalterados,
exceto o da figura 2.3, que diferia em 2 pixels de antisserrilhado, com os números conferidos).

Congelamento (lote 104): ``congelar(caminho)`` (também pela linha de comando,
``python scripts/utils/conferencia.py congelar <produto>``) e o
``lst_congelamento.py`` chamam ``exigir_forma_completa``, que recusa congelar
produto gravado por ``registrar_meta`` (o arquivo é escrito antes do .json, e
um congelado que mudasse já estaria sobrescrito quando o erro aparecesse). O
.json registra ``forma_gravacao``; .json antigo, sem esse campo, só passa se o
script dele estiver em ``SCRIPTS_FORMA_COMPLETA``.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import logging
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

STATUS_PENDENTE = "pendente de conferência"
PASTA_ANTERIORES = "_anteriores_conferencia"

# campos que registram a conferência feita pelo responsável (lotes 98 e 101; LST: lst_congelamento.py)
CAMPOS_CONFERENCIA = ("conferido_por_responsavel", "data_conferencia", "meio", "nota_conferencia",
                      "conferido_em", "conferido_por", "pontes_conferidas")
# conferência no mapa: os mesmos campos menos "meio", que é comum aos dois caminhos de liberação
CAMPOS_CONFERENCIA_MAPA = tuple(k for k in CAMPOS_CONFERENCIA if k != "meio")
# verificação por recálculo (lote 105), só para produto sem geometria
CAMPOS_RECALCULO = ("verificado_por_recalculo", "data_verificacao", "contra_o_que", "sha256_verificado", "nota_verificacao",
                    "cobertura", "fora_da_cobertura")
EXT_GEOGRAFICAS = {".gpkg", ".geojson", ".shp", ".tif", ".tiff", ".kml", ".kmz", ".fgb", ".gml", ".geoparquet"}
COLUNAS_GEOMETRIA = {"geometry", "geom", "wkt", "the_geom"}
CAMPOS_CONGELAMENTO = ("congelado", "congelado_em", "sha256_congelado", "congelamento")
# campos que este módulo mantém e que atravessam qualquer regeração idêntica
CAMPOS_REGISTRO = ("nota_regeneracao", "conferencia_invalidada")
# colunas de carimbo de data que o GDAL renova a cada escrita de GeoPackage
_COLUNAS_CARIMBO = {"last_change", "timestamp"}

_invalidacoes: list[str] = []

# forma de gravação registrada no .json (campo forma_gravacao)
FORMA_COMPLETA = "completa (temporário comparado antes de trocar o arquivo)"
FORMA_REGISTRO = "registrar_meta (arquivo escrito antes do .json)"
# scripts cujos produtos conferidos/congeláveis já passam por gravar_produto/efetivar/gravar_json_produto.
# Vale para .json gravado antes do lote 104 (sem forma_gravacao). Para habilitar outro script: migrar a escrita
# dele para gravar_produto (ou c.gravar_produto_meta) e acrescentá-lo aqui.
SCRIPTS_FORMA_COMPLETA = ("acessibilidade_inundacao.py", "extrair_camadas_de_pdf_vetorial.py", "lst_composicao.py")


class CongelamentoRecusadoError(RuntimeError):
    """Produto não pode ser congelado (gravado na forma que escreve o arquivo antes do .json, ou sem conferência)."""


class ProdutoCongeladoError(RuntimeError):
    """Regeração de produto congelado saiu diferente do congelado."""


# ------------------------------------------------------------------ utilidades
def sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def sha256_conteudo_gpkg(caminho: Path) -> str:
    """sha256 do conteúdo de um GeoPackage, sem carimbos de data nem índices espaciais (rtree_*)."""
    h = hashlib.sha256()
    con = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True)
    try:
        tabelas = sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")
                         if not r[0].startswith(("rtree_", "sqlite_")))
        for t in tabelas:
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{t}")') if r[1] not in _COLUNAS_CARIMBO]
            h.update(f"\x00T{t}\x00{cols}".encode())
            if not cols:
                continue
            sel = ", ".join(f'"{c}"' for c in cols)
            for linha in con.execute(f'SELECT {sel} FROM "{t}" ORDER BY {sel}'):
                for v in linha:
                    h.update(v if isinstance(v, bytes) else repr(v).encode())
                    h.update(b"\x1f")
                h.update(b"\x1e")
    finally:
        con.close()
    return h.hexdigest()


def estrutura_gpkg(caminho: Path) -> dict[str, str | None]:
    """{camada: CRS} de um GeoPackage, pela gpkg_contents; CRS como 'ORGANIZAÇÃO:código' (None se sem CRS)."""
    con = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True)
    try:
        linhas = con.execute(
            "SELECT c.table_name, c.srs_id, s.organization, s.organization_coordsys_id, s.definition "
            "FROM gpkg_contents c LEFT JOIN gpkg_spatial_ref_sys s ON s.srs_id = c.srs_id").fetchall()
    finally:
        con.close()
    out = {}
    for nome, srs_id, org, cod, definicao in linhas:
        if srs_id is None or srs_id in (-1, 0):
            out[nome] = None if srs_id is None else f"indefinido ({srs_id})"
        elif org and cod is not None and str(org).upper() != "NONE":
            out[nome] = f"{str(org).upper()}:{cod}"
        else:  # CRS sem código: compara pela definição
            out[nome] = "WKT:" + hashlib.sha256(str(definicao).encode()).hexdigest()[:16]
    return dict(sorted(out.items()))


def diferenca_estrutura(antes: dict, depois: dict) -> str | None:
    """Descrição da diferença de camadas/CRS, ou None se iguais."""
    faltam, sobram = sorted(set(antes) - set(depois)), sorted(set(depois) - set(antes))
    if faltam or sobram:
        return "lista de camadas diferente" + (f"; faltam {faltam}" if faltam else "") + (f"; sobram {sobram}" if sobram else "")
    trocados = [f"{k}: {antes[k]} → {depois[k]}" for k in antes if antes[k] != depois[k]]
    return ("CRS trocado (" + "; ".join(trocados) + ")") if trocados else None


def irmao(caminho: Path) -> Path:
    """Convenção mais comum do projeto: <nome>.json (mesmo stem). Scripts com outra convenção passam destino_json."""
    return Path(caminho).with_suffix(".json")


def ler_json(caminho: Path) -> dict | None:
    if not caminho.exists():
        return None
    try:
        d = json.loads(caminho.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        # .json ilegível não pode ser tratado como "sem conferência": para.
        raise RuntimeError(f"{caminho}: .json anterior ilegível ({e}); conferir à mão antes de regravar") from e
    return d if isinstance(d, dict) else None


def tem_conferencia(meta: dict | None) -> bool:
    if not meta:
        return False
    return (any(k in meta for k in CAMPOS_CONFERENCIA + CAMPOS_RECALCULO + CAMPOS_CONGELAMENTO)
            or str(meta.get("status", "")).startswith(("conferido", "verificado por recálculo")))


def congelado(meta: dict | None) -> bool:
    return bool(meta) and (meta.get("congelado") is True or "congelamento" in meta)


def _data_conferencia(meta: dict) -> str:
    return str(meta.get("data_conferencia") or meta.get("conferido_em") or meta.get("congelado_em") or "data não registrada")


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hoje() -> str:
    return datetime.now().date().isoformat()


def _gravar_json(destino: Path, meta: dict, indent: int) -> None:
    tmp = destino.with_name(f".{destino.name}.tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=indent, default=str), encoding="utf-8")
    tmp.replace(destino)  # troca atômica: nunca fica .json pela metade


def _rel(p: Path) -> str:
    for base in Path(p).resolve().parents:
        if (base / ".git").exists():
            return str(Path(p).resolve().relative_to(base))
    return str(p)


# ------------------------------------------------------------------ decisão
def _mesclar_igual(novo: dict, anterior: dict, comparacao: str) -> dict:
    """Produto idêntico: base nova; conferência, congelamento, status e o que só existia no anterior ficam."""
    out = dict(novo)
    for k, v in anterior.items():
        if k in CAMPOS_CONFERENCIA or k in CAMPOS_RECALCULO or k in CAMPOS_CONGELAMENTO or k in CAMPOS_REGISTRO or k not in novo:
            out[k] = v
    # o arquivo em disco é o anterior: data, tamanho e sha256 dele continuam valendo
    for k in ("status", "data_processamento", "gerado_em", "sha256", "sha256_conteudo", "tamanho_bytes"):
        if k in anterior:
            out[k] = anterior[k]
    notas = list(anterior.get("nota_regeneracao", []))
    notas.append(f"produto regerado idêntico em {_hoje()} ({comparacao}) por {novo.get('script', 'script não informado')}; "
                 "conferência e congelamento mantidos")
    out["nota_regeneracao"] = notas
    return out


def _aviso_invalidacao(caminho: Path, anterior: dict, guardado: str | None) -> None:
    msg = (f"CONFERÊNCIA INVALIDADA: {_rel(caminho)} — havia conferência de {_data_conferencia(anterior)} sobre uma versão "
           f"diferente do produto; o novo saiu com status '{STATUS_PENDENTE}'."
           + (f" Versão anterior guardada em {guardado}." if guardado else " A versão anterior não pôde ser guardada."))
    linha = "!" * 100
    logger.warning("\n%s\n%s\n%s", linha, msg, linha)
    if not _invalidacoes:
        atexit.register(_resumo_final)
    _invalidacoes.append(msg)


def _resumo_final() -> None:
    if not _invalidacoes:
        return
    linha = "!" * 100
    print(f"\n{linha}\nATENÇÃO — {len(_invalidacoes)} conferência(s) do responsável invalidada(s) nesta execução:", file=sys.stderr)
    for m in _invalidacoes:
        print(f"  - {m}", file=sys.stderr)
    print(f"Conferir de novo antes de usar esses produtos.\n{linha}", file=sys.stderr)


def invalidacoes() -> list[str]:
    """Mensagens das conferências invalidadas nesta execução (para o relatório do script)."""
    return list(_invalidacoes)


def _pasta_anteriores(caminho: Path) -> Path:
    p = caminho.parent / PASTA_ANTERIORES
    p.mkdir(exist_ok=True)
    return p


def _nome_com_data(pasta: Path, nome: str, sufixo_data: str) -> Path:
    """<stem>_anterior-AAAA-MM-DD<ext>; se já existir, acrescenta a hora."""
    base = Path(nome)
    ext = "".join(base.suffixes) if base.name.endswith(".csv.json") else base.suffix
    stem = base.name[: len(base.name) - len(ext)] if ext else base.name
    alvo = pasta / f"{stem}_anterior-{sufixo_data}{ext}"
    if alvo.exists():
        alvo = pasta / f"{stem}_anterior-{sufixo_data}T{datetime.now().strftime('%Hh%M%S')}{ext}"
    return alvo


def _completar(meta: dict, caminho: Path, arquivo_real: Path, forma: str | None = None) -> dict:
    out = dict(meta) if ("produto" in meta or "arquivo" in meta) else {"produto": caminho.name, **meta}
    if forma:
        out["forma_gravacao"] = forma
    out.setdefault("data_processamento", _agora())
    out.setdefault("status", STATUS_PENDENTE)
    if arquivo_real.exists() and arquivo_real.is_file() and arquivo_real != caminho.with_suffix(".json"):
        out["tamanho_bytes"] = arquivo_real.stat().st_size
        out["sha256"] = sha256(arquivo_real)
        if arquivo_real.suffix.lower() == ".gpkg":
            # permite comparar regerações futuras mesmo depois que o arquivo anterior for substituído
            out["sha256_conteudo"] = sha256_conteudo_gpkg(arquivo_real)
            out["estrutura_gpkg"] = estrutura_gpkg(arquivo_real)
    return out


def _comparar(novo: Path, anterior_arq: Path, anterior_meta: dict) -> tuple[bool, str, str, str]:
    """(igual, como comparou, sha esperado, sha obtido)."""
    sha_novo = sha256(novo)
    esperado = anterior_meta.get("sha256_congelado")
    disco = sha256(anterior_arq) if anterior_arq.exists() and anterior_arq.is_file() else None
    ref = esperado or disco or anterior_meta.get("sha256")
    if ref is None:
        return False, "sem sha256 de referência", "não registrado", sha_novo
    if sha_novo == ref:
        return True, "sha256 dos bytes", ref, sha_novo
    # GeoPackage: bytes mudam só pelo carimbo de data; compara o conteúdo com o arquivo em disco,
    # desde que o arquivo em disco seja o de referência (o congelado, quando houver).
    if novo.suffix.lower() == ".gpkg":
        como_gpkg = "conteúdo do GeoPackage (mesmas camadas, mesmo CRS, mesmas tabelas); os bytes diferem só no carimbo de data do GDAL"
        # verificações explícitas antes do conteúdo: camadas e CRS de cada camada (ver o docstring do módulo)
        est_novo = estrutura_gpkg(novo)
        est_ant = estrutura_gpkg(anterior_arq) if disco is not None else anterior_meta.get("estrutura_gpkg")
        if est_ant is not None:
            dif = diferenca_estrutura(est_ant, est_novo)
            if dif:
                return False, f"GeoPackage: {dif}", ref, sha_novo
        if disco is not None and disco == ref:
            if sha256_conteudo_gpkg(novo) == sha256_conteudo_gpkg(anterior_arq):
                return True, como_gpkg, ref, sha_novo
        elif disco is None and anterior_meta.get("sha256_conteudo") and not anterior_meta.get("sha256_congelado") and est_ant is not None:
            # registrar_meta: o anterior já foi sobrescrito; vale o conteúdo e a estrutura registrados no .json
            if sha256_conteudo_gpkg(novo) == anterior_meta["sha256_conteudo"]:
                return True, como_gpkg, ref, sha_novo
    como = "sha256 dos bytes" + (" e conteúdo do GeoPackage" if novo.suffix.lower() == ".gpkg" else "")
    if novo.suffix.lower() == ".png":
        # lote 129: PNG diferente é descrito (quantos pixels, quanto, onde), não só reprovado; o critério não muda
        como += "; " + (descrever_diferenca_png(diferenca_png(novo, anterior_arq)) if disco is not None
                        else "diferença em pixels não medida (o PNG de referência não está mais em disco)")
    return False, como, ref, sha_novo


def diferenca_png(novo: Path, referencia: Path) -> dict:
    """Diferença pixel a pixel entre dois PNG (lote 129), em RGBA de 8 bits.

    Devolve tamanho de cada um em pixels; se iguais, o número de pixels com algum canal diferente, a
    diferença máxima por canal (R, G, B, A) e a caixa envolvente (x0, y0, x1, y1, inclusiva). Só informa:
    não aprova nem reprova. Tamanho diferente é registrado como tal (mudaria a paginação do livro)."""
    import numpy as np
    from PIL import Image
    with Image.open(novo) as a_img, Image.open(referencia) as b_img:
        a = np.asarray(a_img.convert("RGBA"), dtype=np.int16)
        b = np.asarray(b_img.convert("RGBA"), dtype=np.int16)
    out = {"tamanho_novo_px": [int(a.shape[1]), int(a.shape[0])], "tamanho_referencia_px": [int(b.shape[1]), int(b.shape[0])]}
    if a.shape != b.shape:
        out["mesmo_tamanho"] = False
        return out
    d = np.abs(a - b)
    mascara = d.max(axis=2) > 0
    ys, xs = np.nonzero(mascara)
    out.update(mesmo_tamanho=True, pixels_diferentes=int(mascara.sum()), pixels_total=int(mascara.size),
               diferenca_maxima_por_canal=[int(v) for v in d.reshape(-1, 4).max(axis=0)],
               caixa_envolvente=[int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())] if len(xs) else None)
    return out


def descrever_diferenca_png(dif: dict) -> str:
    """Frase curta para mensagem de erro e para o campo de invalidação (lote 129)."""
    if not dif.get("mesmo_tamanho"):
        return (f"PNG com tamanho diferente: {dif['tamanho_novo_px'][0]}x{dif['tamanho_novo_px'][1]} px "
                f"contra {dif['tamanho_referencia_px'][0]}x{dif['tamanho_referencia_px'][1]} px da referência")
    if not dif["pixels_diferentes"]:
        return "PNG com os mesmos pixels (os bytes diferem só na codificação ou nos metadados)"
    x0, y0, x1, y1 = dif["caixa_envolvente"]
    return (f"PNG difere em {dif['pixels_diferentes']} de {dif['pixels_total']} pixels; diferença máxima por canal "
            f"(R, G, B, A) {dif['diferenca_maxima_por_canal']}; caixa envolvente x {x0}–{x1}, y {y0}–{y1}")


TOLERANCIA_PNG_PIXELS = 4      # lote 130: o dobro do único desvio espontâneo medido (2.3: 2 pixels)
TOLERANCIA_PNG_DIFERENCA = 1   # lote 130: 1 unidade por canal, o que a variação de 1 ulp do layout produz


def comparar_figura(novo: Path, referencia: Path) -> dict:
    """Figura REGERADA POR ROTEIRO contra a do livro (lotes 129 e 130). Não usar para produto de dado.

    Devolve sha256 dos dois, "identico" (só sha256) e "aprovado" com "criterio":
    - PDF (e qualquer formato que não seja PNG): aprovado só com sha256 idêntico;
    - PNG: aprovado com sha256 idêntico, ou por tolerância de antisserrilhado se o tamanho em pixels for
      o mesmo e no máximo TOLERANCIA_PNG_PIXELS pixels diferirem, com no máximo TOLERANCIA_PNG_DIFERENCA
      unidade por canal (ver o cabeçalho). Quando tolera, "tolerado" registra pixels, máximo e caixa.
    Para PNG diferente, "diferenca_png" e "descricao" saem sempre, aprovado ou não."""
    novo, referencia = Path(novo), Path(referencia)
    out = {"arquivo": novo.name, "sha256_novo": sha256(novo), "sha256_referencia": sha256(referencia)}
    out["identico"] = out["sha256_novo"] == out["sha256_referencia"]
    if out["identico"]:
        out.update(aprovado=True, criterio="sha256 idêntico")
        return out
    if novo.suffix.lower() != ".png":
        out.update(aprovado=False, criterio="reprovado: sha256 diferente (formato sem tolerância)")
        return out
    dif = diferenca_png(novo, referencia)
    out["diferenca_png"] = dif
    out["descricao"] = descrever_diferenca_png(dif)
    if not dif.get("mesmo_tamanho"):
        out.update(aprovado=False, criterio="reprovado: tamanho em pixels diferente (nunca tolerado)")
    elif dif["pixels_diferentes"] > TOLERANCIA_PNG_PIXELS:
        out.update(aprovado=False, criterio=f"reprovado: {dif['pixels_diferentes']} pixels diferentes, acima de {TOLERANCIA_PNG_PIXELS}")
    elif max(dif["diferenca_maxima_por_canal"]) > TOLERANCIA_PNG_DIFERENCA:
        out.update(aprovado=False, criterio=(f"reprovado: diferença máxima {max(dif['diferenca_maxima_por_canal'])} por canal, "
                                             f"acima de {TOLERANCIA_PNG_DIFERENCA}"))
    else:
        out.update(aprovado=True, criterio=(f"tolerância de antisserrilhado (lote 130): até {TOLERANCIA_PNG_PIXELS} pixels "
                                            f"de até {TOLERANCIA_PNG_DIFERENCA} unidade, mesmo tamanho"),
                   tolerado={"pixels_diferentes": dif["pixels_diferentes"],
                             "diferenca_maxima_por_canal": dif["diferenca_maxima_por_canal"],
                             "caixa_envolvente": dif["caixa_envolvente"]})
        logger.info("%s: aprovado por tolerância de antisserrilhado — %s", novo.name, out["descricao"])
    return out


def _decidir(caminho: Path, novo_arq: Path, meta: dict, destino_json: Path, indent: int, anterior_guardavel: bool) -> str:
    """Núcleo comum. novo_arq é o temporário (gravar_produto) ou o próprio caminho (registrar_meta)."""
    anterior = ler_json(destino_json)
    temporario = novo_arq != caminho
    forma = FORMA_COMPLETA if temporario else FORMA_REGISTRO

    if not tem_conferencia(anterior):
        if temporario:
            novo_arq.replace(caminho)
        _gravar_json(destino_json, _completar(meta, caminho, caminho, forma), indent)
        return "novo"

    # há conferência: compara com o conferido
    referencia_arq = caminho if temporario else Path("/nonexistent")  # em registrar_meta o anterior já foi sobrescrito
    igual, como, esperado, obtido = _comparar(novo_arq, referencia_arq, anterior)

    if igual:
        if temporario:
            if caminho.exists():
                novo_arq.unlink()  # fica o arquivo anterior, byte a byte
            else:
                novo_arq.replace(caminho)  # o arquivo tinha sumido do disco; volta o idêntico ao conferido
        final = _mesclar_igual(_completar(meta, caminho, caminho, forma), anterior, como)
        _gravar_json(destino_json, final, indent)
        logger.info("%s: regerado idêntico (%s); conferência de %s mantida", caminho.name, como, _data_conferencia(anterior))
        return "igual"

    if congelado(anterior):
        if temporario:
            novo_arq.unlink()
            situacao = "Nada foi gravado: o arquivo congelado e o .json seguem intactos."
        else:
            situacao = ("O script já tinha escrito o produto no lugar antes de gravar o .json (registrar_meta): "
                        "o .json congelado ficou intacto, mas o arquivo precisa ser restaurado; passe esse script para gravar_produto.")
        raise ProdutoCongeladoError(
            f"produto congelado mudou: {_rel(caminho)} (congelado em {anterior.get('congelado_em') or _data_conferencia(anterior)}). "
            f"sha256 esperado {esperado}; obtido {obtido} (comparação: {como}). {situacao}")

    # DIFERENTE, não congelado: guarda o anterior e grava o novo como pendente
    stamp = _hoje()
    pasta = _pasta_anteriores(caminho)
    guardado_arq = None
    if anterior_guardavel and caminho.exists():
        guardado_arq = _nome_com_data(pasta, caminho.name, stamp)
        shutil.move(str(caminho), guardado_arq)
    guardado_json = _nome_com_data(pasta, destino_json.name, stamp)
    shutil.copy2(destino_json, guardado_json)
    if temporario:
        novo_arq.replace(caminho)
    final = _completar(meta, caminho, caminho, forma)
    # quem lê e regrava o .json (ex.: dinamica_populacional_relativo.py) traria a conferência antiga junto
    for k in CAMPOS_CONFERENCIA + CAMPOS_RECALCULO + CAMPOS_CONGELAMENTO + ("nota_regeneracao",):
        final.pop(k, None)
    final["status"] = STATUS_PENDENTE
    final["conferencia_invalidada"] = {
        "nota": (f"havia conferência de {_data_conferencia(anterior)} sobre uma versão diferente deste produto; "
                 f"ela foi invalidada pela regeração de {stamp}. Conferir de novo."),
        "data_conferencia_invalidada": _data_conferencia(anterior),
        "status_anterior": anterior.get("status"),
        "sha256_anterior": esperado,
        "sha256_novo": obtido,
        "comparacao": como,
        "arquivo_anterior": _rel(guardado_arq) if guardado_arq else "não guardado (o script escreveu o produto no lugar)",
        "json_anterior": _rel(guardado_json),
        "registrado_em": _agora(),
    }
    _gravar_json(destino_json, final, indent)
    _aviso_invalidacao(caminho, anterior, _rel(guardado_arq) if guardado_arq else None)
    return "diferente"


# ------------------------------------------------------------------ API
def caminho_temporario(caminho: Path) -> Path:
    """Temporário ao lado do produto, com a mesma extensão (o driver escolhe o formato por ela)."""
    caminho = Path(caminho)
    tmp = caminho.with_name(f".{caminho.stem}.tmp-conferencia{caminho.suffix}")
    if tmp.exists():
        tmp.unlink()
    return tmp


def efetivar(caminho: Path, tmp: Path, meta: dict, *, destino_json: Path | None = None, indent: int = 2) -> str:
    """Decide sobre um produto já escrito em ``tmp`` (de ``caminho_temporario``). Devolve 'novo', 'igual' ou 'diferente'."""
    caminho, tmp = Path(caminho), Path(tmp)
    if not tmp.exists():
        raise FileNotFoundError(f"{tmp}: o produto não foi escrito no temporário")
    try:
        return _decidir(caminho, tmp, meta, Path(destino_json) if destino_json else irmao(caminho), indent, anterior_guardavel=True)
    finally:
        if tmp.exists() and tmp != caminho:
            tmp.unlink()


def gravar_produto(caminho: Path, escrever, meta: dict, *, destino_json: Path | None = None, indent: int = 2) -> str:
    """Escreve o produto com ``escrever(caminho_temporario)`` e grava o .json sem apagar conferência."""
    tmp = caminho_temporario(caminho)
    try:
        escrever(tmp)
    except BaseException:
        if tmp.exists():
            tmp.unlink()
        raise
    return efetivar(caminho, tmp, meta, destino_json=destino_json, indent=indent)


def registrar_meta(caminho: Path, meta: dict, *, destino_json: Path | None = None, indent: int = 2) -> str:
    """Grava o .json de um produto já escrito no lugar, sem apagar conferência (ver o docstring do módulo)."""
    caminho = Path(caminho)
    return _decidir(caminho, caminho, meta, Path(destino_json) if destino_json else irmao(caminho), indent, anterior_guardavel=False)


def gravar_json_produto(caminho: Path, conteudo: dict, *, indent: int = 2) -> str:
    """Produto que é o próprio .json (ex.: resumo): compara o conteúdo, sem os campos de conferência e de registro."""
    caminho = Path(caminho)
    anterior = ler_json(caminho)
    ignorar = set(CAMPOS_CONFERENCIA + CAMPOS_RECALCULO + CAMPOS_CONGELAMENTO + CAMPOS_REGISTRO) | {"status", "data_processamento", "forma_gravacao"}

    def chave(d):
        return json.dumps({k: v for k, v in d.items() if k not in ignorar}, ensure_ascii=False, sort_keys=True, default=str)

    novo = {**conteudo}
    novo.setdefault("status", STATUS_PENDENTE)
    novo.setdefault("data_processamento", _agora())
    novo["forma_gravacao"] = FORMA_COMPLETA
    if not tem_conferencia(anterior):
        _gravar_json(caminho, novo, indent)
        return "novo"
    # round-trip pelo JSON para comparar como ficaria gravado (tuplas viram listas etc.)
    igual = chave(json.loads(json.dumps(novo, default=str))) == chave(anterior)
    if igual:
        _gravar_json(caminho, _mesclar_igual(novo, anterior, "conteúdo do .json"), indent)
        return "igual"
    h_ant = hashlib.sha256(chave(anterior).encode()).hexdigest()
    h_novo = hashlib.sha256(chave(json.loads(json.dumps(novo, default=str))).encode()).hexdigest()
    if congelado(anterior):
        raise ProdutoCongeladoError(f"produto congelado mudou: {_rel(caminho)}. sha256 do conteúdo esperado {h_ant}; obtido {h_novo}. "
                                    "Nada foi gravado.")
    guardado = _nome_com_data(_pasta_anteriores(caminho), caminho.name, _hoje())
    shutil.copy2(caminho, guardado)
    for k in CAMPOS_CONFERENCIA + CAMPOS_RECALCULO + CAMPOS_CONGELAMENTO + ("nota_regeneracao",):
        novo.pop(k, None)
    novo["status"] = STATUS_PENDENTE
    novo["conferencia_invalidada"] = {
        "nota": (f"havia conferência de {_data_conferencia(anterior)} sobre uma versão diferente deste produto; "
                 f"ela foi invalidada pela regeração de {_hoje()}. Conferir de novo."),
        "data_conferencia_invalidada": _data_conferencia(anterior), "status_anterior": anterior.get("status"),
        "sha256_anterior": h_ant, "sha256_novo": h_novo, "comparacao": "conteúdo do .json",
        "json_anterior": _rel(guardado), "registrado_em": _agora()}
    _gravar_json(caminho, novo, indent)
    _aviso_invalidacao(caminho, anterior, _rel(guardado))
    return "diferente"


# ------------------------------------------------------------------ congelamento (lote 104)
def exigir_forma_completa(caminho: Path, meta: dict) -> None:
    """Recusa congelar produto cujo .json não veio da forma completa (ver o docstring do módulo)."""
    script = str(meta.get("script") or "")
    nome_script = Path(script).name if script else ""
    forma = meta.get("forma_gravacao")
    como_migrar = (f"Migre a escrita deste produto em {script or 'o script que o gera'} para a forma completa "
                   "(conferencia.gravar_produto / efetivar, ou c.gravar_produto_meta nos scripts que usam dinamica_populacional_comum), "
                   "regere o produto e confira de novo"
                   + ("" if nome_script in SCRIPTS_FORMA_COMPLETA else
                      f"; depois acrescente '{nome_script or '<script>'}' a SCRIPTS_FORMA_COMPLETA em scripts/utils/conferencia.py") + ".")
    if forma == FORMA_COMPLETA:
        return
    if forma == FORMA_REGISTRO:
        raise CongelamentoRecusadoError(
            f"congelamento recusado: {_rel(caminho)} foi gravado por {script or 'script não informado'} na forma {FORMA_REGISTRO}; "
            f"se uma regeração saísse diferente, o arquivo congelado já estaria sobrescrito quando o erro aparecesse. {como_migrar}")
    if forma is None and nome_script in SCRIPTS_FORMA_COMPLETA:
        return  # .json anterior ao lote 104, de script já migrado
    raise CongelamentoRecusadoError(
        f"congelamento recusado: {_rel(caminho)} não registra forma_gravacao e o script dele "
        f"({script or 'não informado no .json'}) não está em SCRIPTS_FORMA_COMPLETA. {como_migrar}")


def tem_geometria(caminho: Path) -> bool:
    """Produto geográfico: extensão de vetor/raster, ou tabela com coluna de geometria."""
    caminho = Path(caminho)
    if caminho.suffix.lower() in EXT_GEOGRAFICAS:
        return True
    if caminho.suffix.lower() == ".csv" and caminho.is_file():
        with open(caminho, encoding="utf-8", errors="ignore") as f:
            cab = {c.strip().strip('"').lower() for c in f.readline().split(",")}
        return bool(cab & COLUNAS_GEOMETRIA)
    if caminho.suffix.lower() == ".json" and caminho.is_file():  # GeoJSON com extensão .json
        try:
            return json.loads(caminho.read_text(encoding="utf-8")).get("type") in ("FeatureCollection", "Feature")
        except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
            return False
    return False


def exigir_liberacao(caminho: Path, meta: dict) -> str:
    """Devolve qual liberação vale ('mapa' ou 'recálculo') ou recusa, dizendo por quê."""
    if meta.get("liberacao") == LIBERACAO_FONTE_BRUTA or LIBERACAO_FONTE_BRUTA in meta:
        # lote 110: a via de fonte bruta não serve a produto; em data/raw/ ela tem a sua própria função
        exigir_caminho_fonte_bruta(caminho)
        raise CongelamentoRecusadoError(
            f"congelamento recusado: {_rel(caminho)} traz liberação {LIBERACAO_FONTE_BRUTA}, que só se registra e congela por "
            "congelar_fonte_bruta (fonte bruta em data/raw/)")
    mapa = any(k in meta for k in CAMPOS_CONFERENCIA_MAPA)
    recalculo = meta.get("verificado_por_recalculo") is True
    geo = tem_geometria(caminho)
    if mapa:
        return "mapa"
    if recalculo and geo:
        raise CongelamentoRecusadoError(
            f"congelamento recusado: {_rel(caminho)} tem geometria e só traz verificação por recálculo. Recálculo confere números, "
            "não posição: produto geográfico exige conferência no mapa (conferido_por_responsavel, data_conferencia, meio, "
            "nota_conferencia) antes de congelar")
    if recalculo:
        if meta.get("cobertura") != "total":
            fora = meta.get("fora_da_cobertura") or "cobertura não registrada (registro anterior ao lote 106)"
            raise CongelamentoRecusadoError(
                f"congelamento recusado: {_rel(caminho)} tem verificação por recálculo com cobertura "
                f"'{meta.get('cobertura', 'não registrada')}' ({fora}); pelo critério do lote 106, só recálculo que cobre todas "
                "as linhas e colunas do produto libera para congelamento")
        if not meta.get("sha256_verificado") or meta["sha256_verificado"] != sha256(caminho):
            raise CongelamentoRecusadoError(
                f"congelamento recusado: {_rel(caminho)} mudou depois da verificação por recálculo "
                f"(verificado {meta.get('sha256_verificado') or 'sem registro da versão'}, arquivo {sha256(caminho)}); recalcular de novo")
        return "recálculo"
    raise CongelamentoRecusadoError(
        f"congelamento recusado: {_rel(caminho)} sem liberação registrada; "
        + ("produto com geometria: conferir no mapa antes de congelar" if geo else
           "produto sem geometria: conferir no mapa ou registrar a verificação por recálculo (registrar_verificacao_recalculo)"))


def registrar_verificacao_recalculo(caminho: Path, *, meio: str, contra_o_que: list | dict | str, cobertura: str,
                                    fora_da_cobertura: str | None = None, data: str | None = None,
                                    destino_json: Path | None = None, nota: str | None = None) -> dict:
    """Libera produto SEM geometria pela verificação por recálculo independente (lote 105).

    contra_o_que: o(s) arquivo(s) ou produto(s) da comparação; caminhos existentes ganham sha256.
    cobertura: "total" (todas as linhas e colunas) ou "parcial" (fora_da_cobertura obrigatório; não libera congelamento).
    Não mexe em campos de conferência no mapa nem de congelamento; status passa a "verificado por recálculo".
    """
    caminho = Path(caminho)
    destino = Path(destino_json) if destino_json else irmao(caminho)
    if not caminho.is_file():
        raise FileNotFoundError(f"{caminho}: produto não encontrado")
    if tem_geometria(caminho):
        raise CongelamentoRecusadoError(
            f"verificação por recálculo recusada: {_rel(caminho)} tem geometria; produto geográfico exige conferência no mapa")
    meta = ler_json(destino)
    if meta is None:
        raise CongelamentoRecusadoError(f"verificação por recálculo recusada: {_rel(caminho)} sem .json irmão ({destino.name})")
    if not meio or not contra_o_que:
        raise ValueError("meio e contra_o_que são obrigatórios")
    if cobertura not in ("total", "parcial"):
        raise ValueError("cobertura deve ser 'total' ou 'parcial'")
    if cobertura == "parcial" and not fora_da_cobertura:
        raise ValueError("cobertura parcial: diga em fora_da_cobertura o que ficou fora (critério do lote 106)")

    def ref(x):
        if isinstance(x, dict):
            return x
        cand = Path(x)
        if not cand.is_absolute():
            for base in [Path.cwd()] + list(Path(__file__).resolve().parents):
                if (base / cand).is_file():
                    cand = base / cand
                    break
        return {"arquivo": str(x), "sha256": sha256(cand)} if cand.is_file() else {"referencia": str(x)}

    itens = contra_o_que if isinstance(contra_o_que, list) else [contra_o_que]
    meta.update(verificado_por_recalculo=True, data_verificacao=data or _hoje(), meio=meio,
                contra_o_que=[ref(x) for x in itens], status="verificado por recálculo", cobertura=cobertura)
    if fora_da_cobertura:
        meta["fora_da_cobertura"] = fora_da_cobertura
    else:
        meta.pop("fora_da_cobertura", None)
    if nota:
        meta["nota_verificacao"] = nota
    meta["sha256_verificado"] = sha256(caminho)  # a verificação vale para esta versão do arquivo
    _gravar_json(destino, meta, _indent_de(destino.read_text(encoding="utf-8")))
    logger.info("%s: verificado por recálculo em %s", caminho.name, meta["data_verificacao"])
    return meta


def _indent_de(texto: str) -> int:
    linhas = texto.splitlines()
    return len(linhas[1]) - len(linhas[1].lstrip(" ")) if len(linhas) > 1 and linhas[1].startswith(" ") else 2


def congelar(caminho: Path, *, destino_json: Path | None = None, data: str | None = None, simular: bool = False) -> dict:
    """Marca congelado/congelado_em/sha256_congelado no .json de produto já conferido; recusa se não puder.
    simular=True faz as mesmas verificações sem gravar."""
    caminho = Path(caminho)
    destino = Path(destino_json) if destino_json else irmao(caminho)
    if not caminho.is_file():
        raise FileNotFoundError(f"{caminho}: produto não encontrado")
    meta = ler_json(destino)
    if meta is None:
        raise CongelamentoRecusadoError(f"congelamento recusado: {_rel(caminho)} sem .json irmão ({destino.name})")
    exigir_liberacao(caminho, meta)
    exigir_forma_completa(caminho, meta)
    s = sha256(caminho)
    if meta.get("congelado") is True:
        if meta.get("sha256_congelado") != s:
            raise CongelamentoRecusadoError(f"congelamento recusado: {_rel(caminho)} já está congelado com sha256 "
                                            f"{meta.get('sha256_congelado')}, e o arquivo tem {s}")
        return meta
    if simular:
        return meta
    meta.update(congelado=True, congelado_em=data or _hoje(), sha256_congelado=s)
    _gravar_json(destino, meta, _indent_de(destino.read_text(encoding="utf-8")))
    logger.info("%s: congelado em %s (sha256 %s)", caminho.name, meta["congelado_em"], s)
    return meta


# ------------------------------------------------------------------ fonte bruta baixada (lote 110)
LIBERACAO_FONTE_BRUTA = "integridade_e_procedencia"
PASTA_FONTE_BRUTA = ("data", "raw")
# trava: estas pastas guardam produto (derivado ou publicado), nunca fonte bruta
PASTAS_PROIBIDAS_FONTE_BRUTA = (("data", "processed"), ("data", "paineis"), ("docs",))
STATUS_FONTE_BRUTA = "congelado — fonte bruta, integridade e procedência"
# nomes de campo aceitos no .json gravado pelo script de download (variam entre scripts)
_CHAVES_SHA = ("sha256",)
_CHAVES_ACESSO = ("data_acesso", "acessado_em", "data_download", "baixado_em", "data_coleta")
_CHAVES_URL = ("endereco_consultado", "endpoint", "url_consulta", "url", "fonte_url", "url_download")
_CHAVES_PARAMETROS = ("parametros", "parametros_consulta", "params")
_CHAVES_LINHAS = ("n_linhas", "linhas", "n_registros")
_CHAVES_SCRIPT = ("script_download", "script")
_COLUNAS_DATA = ("data", "date", "data_hora", "datahora")


def _primeiro(meta: dict, chaves: tuple) -> tuple[str | None, object]:
    for k in chaves:
        if meta.get(k) not in (None, "", {}, []):
            return k, meta[k]
    return None, None


def raiz_repositorio(caminho: Path) -> Path | None:
    for base in [Path(caminho).resolve()] + list(Path(caminho).resolve().parents):
        if (base / ".git").exists():
            return base
    return None


def exigir_caminho_fonte_bruta(caminho: Path, *, raiz: Path | None = None) -> tuple[Path, str]:
    """Trava da via integridade_e_procedencia: só arquivo sob data/raw/. Devolve (raiz, caminho relativo)."""
    caminho = Path(caminho).resolve()  # resolve: link simbólico não escapa da trava
    raiz = Path(raiz).resolve() if raiz else raiz_repositorio(caminho)
    if raiz is None:
        raise CongelamentoRecusadoError(f"via {LIBERACAO_FONTE_BRUTA} recusada: {caminho} está fora de um repositório git")
    try:
        partes = caminho.relative_to(raiz).parts
    except ValueError:
        raise CongelamentoRecusadoError(f"via {LIBERACAO_FONTE_BRUTA} recusada: {caminho} está fora do repositório {raiz}") from None
    rel = "/".join(partes)
    for proibida in PASTAS_PROIBIDAS_FONTE_BRUTA:
        if partes[:len(proibida)] == proibida:
            raise CongelamentoRecusadoError(
                f"via {LIBERACAO_FONTE_BRUTA} recusada: {rel} está em {'/'.join(proibida)}/, que guarda produto, não fonte bruta. "
                "Produto derivado libera por recálculo com cobertura total (registrar_verificacao_recalculo + congelar); "
                "produto geográfico, só por conferência no mapa")
    if partes[:len(PASTA_FONTE_BRUTA)] != PASTA_FONTE_BRUTA or len(partes) <= len(PASTA_FONTE_BRUTA):
        raise CongelamentoRecusadoError(
            f"via {LIBERACAO_FONTE_BRUTA} recusada: {rel} não está em data/raw/; a via vale só para fonte bruta baixada")
    return raiz, rel


def _contar_csv(caminho: Path, coluna_data: str | None) -> tuple[int, str | None, str | None, str | None]:
    """(linhas de dados, coluna de data usada, mínimo, máximo) — sem pandas, para não reinterpretar valores."""
    import csv as _csv
    n, mn, mx, col = 0, None, None, None
    with open(caminho, newline="", encoding="utf-8-sig") as f:
        r = _csv.reader(f)
        cab = next(r, [])
        alvo = [coluna_data] if coluna_data else list(_COLUNAS_DATA)
        idx = next((cab.index(c) for c in alvo if c in cab), None)
        col = cab[idx] if idx is not None else None
        for linha in r:
            if not linha:
                continue
            n += 1
            if idx is not None and idx < len(linha) and linha[idx]:
                v = linha[idx][:10]
                mn = v if mn is None or v < mn else mn
                mx = v if mx is None or v > mx else mx
    return n, col, mn, mx


def avaliar_fonte_bruta(caminho: Path, meta: dict | None, *, script: str | None = None, raiz: Path | None = None,
                        coluna_data: str | None = None) -> tuple[dict, list[str]]:
    """Confere as exigências da via integridade_e_procedencia. Devolve (registro, faltas); faltas vazia = atende.
    Não grava nada (serve ao congelamento e à lista do passo 4 do lote 110)."""
    caminho = Path(caminho)
    raiz, rel = exigir_caminho_fonte_bruta(caminho, raiz=raiz)
    faltas: list[str] = []
    if tem_geometria(caminho):
        faltas.append("arquivo com geometria: produto geográfico só congela por conferência no mapa")
    if meta is None:
        return {"arquivo": rel}, ["sem .json irmão"] + faltas
    reg: dict = {"arquivo": rel}

    # integridade: sha256 registrado no download e conferido agora
    _, sha_reg = _primeiro(meta, _CHAVES_SHA)
    sha_agora = sha256(caminho) if sha_reg else None
    if not sha_reg:
        faltas.append("sha256 não registrado no .json")
    elif sha_reg != sha_agora:
        faltas.append(f"sha256 do .json ({sha_reg}) diferente do arquivo ({sha_agora})")
    reg.update(sha256_conferido=sha_agora, conferido_em=_agora(), tamanho_bytes=caminho.stat().st_size)

    # data e hora do acesso
    k, acesso = _primeiro(meta, _CHAVES_ACESSO)
    if not acesso:
        faltas.append("data de acesso não registrada")
    else:
        try:
            dt = datetime.fromisoformat(str(acesso).replace("Z", "+00:00"))
            if "T" not in str(acesso) and " " not in str(acesso).strip():
                faltas.append(f"acesso só com data, sem hora ({k} = {acesso})")
            reg["data_acesso"] = dt.isoformat()
        except ValueError:
            faltas.append(f"data de acesso ilegível ({k} = {acesso})")

    # origem: endpoint/URL e parâmetros
    ku, url = _primeiro(meta, _CHAVES_URL)
    kp, par = _primeiro(meta, _CHAVES_PARAMETROS)
    if not url:
        faltas.append("origem: endpoint/URL da consulta não registrado")
    if par is None and url and "?" in str(url):
        from urllib.parse import parse_qsl, urlsplit
        par = dict(parse_qsl(urlsplit(str(url)).query, keep_blank_values=True)) or None
        kp = "query string da URL" if par else None
    if par is None:
        faltas.append("origem: parâmetros da consulta não registrados")
    reg["origem"] = {"endereco": url, "campo_endereco": ku, "parametros": par, "campo_parametros": kp}

    # intervalo e número de linhas
    per = meta.get("periodo") or meta.get("intervalo") or {}
    ini = (per.get("inicio") if isinstance(per, dict) else None) or meta.get("periodo_inicio")
    fim = (per.get("fim") if isinstance(per, dict) else None) or meta.get("periodo_fim")
    _, n_decl = _primeiro(meta, _CHAVES_LINHAS)
    if not (ini and fim):
        faltas.append("intervalo coberto (início e fim) não registrado")
    if n_decl is None:
        faltas.append("número de linhas não registrado")
    intervalo = {"inicio": ini, "fim": fim, "conferido_no_arquivo": False}
    linhas = {"declarado": n_decl, "contado": None}
    if caminho.suffix.lower() == ".csv":
        try:
            n, col, mn, mx = _contar_csv(caminho, coluna_data)
            linhas["contado"] = n
            if n_decl is not None and int(n_decl) != n:
                faltas.append(f"número de linhas: .json diz {n_decl}, o arquivo tem {n}")
            if col and ini and fim:
                intervalo.update(conferido_no_arquivo=True, coluna=col, minimo_no_arquivo=mn, maximo_no_arquivo=mx)
                if (mn, mx) != (str(ini)[:10], str(fim)[:10]):
                    faltas.append(f"intervalo: .json diz {ini} a {fim}, a coluna {col} vai de {mn} a {mx}")
        except (UnicodeDecodeError, OSError, ValueError) as e:
            faltas.append(f"CSV ilegível para conferir linhas e intervalo ({e})")
    reg["intervalo"], reg["n_linhas"] = intervalo, linhas

    # script que baixou, por caminho no repositório
    _, scr_meta = _primeiro(meta, _CHAVES_SCRIPT)
    if not scr_meta and isinstance(meta.get(LIBERACAO_FONTE_BRUTA), dict):
        scr_meta = meta[LIBERACAO_FONTE_BRUTA].get("script_download")
    scr = script or scr_meta
    if script and scr_meta and Path(str(scr_meta)).as_posix() != Path(script).as_posix():
        faltas.append(f"script informado ({script}) diferente do registrado no .json ({scr_meta})")
    if not scr:
        faltas.append("script de download não registrado")
    elif not (raiz / str(scr)).is_file():
        faltas.append(f"script de download {scr} não existe no repositório (caminho relativo à raiz)")
    else:
        reg["script_download"] = Path(str(scr)).as_posix()
        reg["sha256_script_no_congelamento"] = sha256(raiz / str(scr))
        reg["gravado_por"] = (f"{Path(str(scr)).as_posix()}, que grava o arquivo e o .json direto (fonte bruta: "
                              "forma_gravacao completa não se aplica, lote 110)")
    return reg, faltas


def comparar_downloads(atual: Path, anterior: Path, chave: list[str] | tuple[str, ...], *, raiz: Path | None = None) -> dict:
    """Estabilidade da fonte entre dois downloads em CSV (lote 110, campo informativo): linhas em comum pela chave,
    quantas conferem em todos os valores, quantas são novas sem termo de comparação e quantas só existem no anterior."""
    import csv as _csv
    raiz_a, rel_a = exigir_caminho_fonte_bruta(atual, raiz=raiz)
    _, rel_b = exigir_caminho_fonte_bruta(anterior, raiz=raiz_a)
    if Path(atual).resolve() == Path(anterior).resolve():
        raise ValueError("comparar_downloads: o download anterior é o mesmo arquivo")

    def ler(p):
        with open(p, newline="", encoding="utf-8-sig") as f:
            r = _csv.DictReader(f)
            cab = list(r.fieldnames or [])
            falta = [c for c in chave if c not in cab]
            if falta:
                raise ValueError(f"{p}: colunas da chave ausentes {falta}")
            d = {}
            for linha in r:
                k = tuple(linha[c] for c in chave)
                if k in d:
                    raise ValueError(f"{p}: chave repetida {k}; escolher chave que identifique a linha")
                d[k] = linha
        return cab, d

    cab_a, a = ler(atual)
    cab_b, b = ler(anterior)
    if cab_a != cab_b:
        raise ValueError(f"cabeçalhos diferentes: {cab_a} × {cab_b}")
    comum = a.keys() & b.keys()
    divergentes = sorted(k for k in comum if a[k] != b[k])
    meta_b = None
    for cand in (Path(anterior).with_suffix(".json"), Path(str(anterior) + ".json")):
        if cand.is_file():
            meta_b = ler_json(cand)
            break
    return {
        "natureza": ("informativo: evidência de estabilidade da fonte entre downloads; não é cobertura de verificação "
                     "e não condiciona o congelamento (lote 110)"),
        "download_anterior": {"arquivo": rel_b, "sha256": sha256(anterior),
                              "data_acesso": (_primeiro(meta_b, _CHAVES_ACESSO)[1] if meta_b else None)},
        "chave": list(chave),
        "valores_comparados": [c for c in cab_a if c not in chave],
        "linhas_atual": len(a), "linhas_anterior": len(b),
        "linhas_em_comum": len(comum),
        "conferem_por_chave_e_valor": len(comum) - len(divergentes),
        "divergem_no_valor": len(divergentes),
        "exemplos_divergentes": [list(k) for k in divergentes[:10]],
        "novas_sem_termo_de_comparacao": len(a.keys() - b.keys()),
        "so_no_anterior": len(b.keys() - a.keys()),
        "comparado_em": _agora(),
    }


def congelar_fonte_bruta(caminho: Path, *, script: str | None = None, esperado: dict | None = None,
                         comparacao: dict | None = None, destino_json: Path | None = None, data: str | None = None,
                         raiz: Path | None = None, coluna_data: str | None = None, simular: bool = False) -> dict:
    """Congela fonte bruta baixada pela via integridade_e_procedencia (lote 110). Recusa se faltar qualquer exigência.

    esperado: valores levantados antes (sha256, data_acesso, inicio, fim, n_linhas); qualquer divergência recusa.
    comparacao: saída de comparar_downloads, gravada como campo informativo (não bloqueia).
    """
    caminho = Path(caminho)
    exigir_caminho_fonte_bruta(caminho, raiz=raiz)  # a trava vem antes de qualquer leitura
    if not caminho.is_file():
        raise FileNotFoundError(f"{caminho}: arquivo não encontrado")
    destino = Path(destino_json) if destino_json else irmao(caminho)
    meta = ler_json(destino)
    if meta is None:
        raise CongelamentoRecusadoError(f"congelamento recusado: {_rel(caminho)} sem .json irmão ({destino.name})")
    reg, faltas = avaliar_fonte_bruta(caminho, meta, script=script, raiz=raiz, coluna_data=coluna_data)
    for k, v in (esperado or {}).items():
        obtido = {"sha256": reg.get("sha256_conferido"), "data_acesso": reg.get("data_acesso"),
                  "inicio": reg["intervalo"].get("inicio") if "intervalo" in reg else None,
                  "fim": reg["intervalo"].get("fim") if "intervalo" in reg else None,
                  "n_linhas": (reg.get("n_linhas") or {}).get("contado") or (reg.get("n_linhas") or {}).get("declarado")}.get(k, "chave desconhecida")
        iguais = (datetime.fromisoformat(str(v)) == datetime.fromisoformat(str(obtido))) if k == "data_acesso" and obtido else str(v) == str(obtido)
        if not iguais:
            faltas.append(f"esperado {k} = {v}, obtido {obtido}")
    if faltas:
        raise CongelamentoRecusadoError(f"congelamento recusado ({LIBERACAO_FONTE_BRUTA}): {reg['arquivo']}: " + "; ".join(faltas))
    s = reg["sha256_conferido"]
    if meta.get("congelado") is True:
        if meta.get("sha256_congelado") != s:
            raise CongelamentoRecusadoError(f"congelamento recusado: {reg['arquivo']} já está congelado com sha256 "
                                            f"{meta.get('sha256_congelado')}, e o arquivo tem {s}")
        return meta
    if simular:
        return {**meta, LIBERACAO_FONTE_BRUTA: reg}
    # script que gravou, também no nível de cima do .json, para o rastreio não depender do bloco da via
    meta.update({"liberacao": LIBERACAO_FONTE_BRUTA, "script_download": reg["script_download"], LIBERACAO_FONTE_BRUTA: reg})
    if comparacao is not None:
        meta["comparacao_download_anterior"] = comparacao
    meta.update(status=STATUS_FONTE_BRUTA, congelado=True, congelado_em=data or _hoje(), sha256_congelado=s)
    _gravar_json(destino, meta, _indent_de(destino.read_text(encoding="utf-8")))
    logger.info("%s: congelado (%s) em %s (sha256 %s)", caminho.name, LIBERACAO_FONTE_BRUTA, meta["congelado_em"], s)
    return meta


# ------------------------------------------------------------------ edição de nota (lote 122)
# Campos de nota que o responsável ou o registro gravam e que esta função NÃO edita (são registro, não texto livre).
NOTAS_PROTEGIDAS = ("nota_conferencia", "nota_regeneracao")


def editar_nota(caminho_json: Path, campo: str, texto: str, *, motivo: str, data: str | None = None) -> dict:
    """Edita UM campo de nota de um .json de produto e preserva todos os outros (lote 122).

    Para corrigir texto de nota (ex.: caminho local com nome de usuário que escapou para uma nota de verificação) sem
    regravar o .json à mão. Só aceita campo existente cujo nome começa com "nota" e cujo valor é texto, fora de
    NOTAS_PROTEGIDAS. Nada mais muda: ordem das chaves, indentação, sha256, status, conferência e congelamento ficam
    como estavam (uma nota não muda o produto). A edição fica registrada em "historico_de_notas", com o campo, a data,
    o motivo e o sha256 do texto anterior — o texto anterior não é copiado, porque a razão da edição pode ser
    justamente tirá-lo do arquivo. Devolve o .json gravado.
    """
    caminho_json = Path(caminho_json)
    bruto = caminho_json.read_text(encoding="utf-8")
    meta = json.loads(bruto)
    if not campo.startswith("nota") or campo in NOTAS_PROTEGIDAS:
        raise ValueError(f"{campo!r} não é campo de nota editável (só 'nota…', fora de {NOTAS_PROTEGIDAS})")
    if campo not in meta:
        raise KeyError(f"{_rel(caminho_json)}: campo {campo!r} não existe; editar_nota não cria campo")
    if not isinstance(meta[campo], str) or not isinstance(texto, str):
        raise TypeError(f"{campo!r}: só nota de texto")
    if not motivo or not motivo.strip():
        raise ValueError("motivo é obrigatório")
    anterior = meta[campo]
    if anterior == texto:
        return meta
    meta[campo] = texto
    hist = meta.get("historico_de_notas", [])
    hist.append({"campo": campo, "data": data or _hoje(), "motivo": motivo,
                 "sha256_texto_anterior": hashlib.sha256(anterior.encode("utf-8")).hexdigest()})
    meta["historico_de_notas"] = hist
    _gravar_json(caminho_json, meta, _indent_de(bruto))
    logger.info("nota editada: %s, campo %s (%s)", _rel(caminho_json), campo, motivo)
    return meta


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Congela produto já conferido (recusa produto gravado por registrar_meta); "
                                             "fonte bruta de data/raw/ pela via integridade_e_procedencia (lote 110).")
    ap.add_argument("etapa", choices=["congelar", "verificar", "congelar-bruto", "avaliar-bruto"],
                    help="verificar = só diz se o produto pode ser congelado; avaliar-bruto = só lista o que falta à fonte bruta")
    ap.add_argument("produto", type=Path)
    ap.add_argument("--json", type=Path, help="o .json irmão, se não for <nome>.json")
    ap.add_argument("--data", help="data do congelamento (AAAA-MM-DD); padrão: hoje")
    ap.add_argument("--script", help="fonte bruta: script que baixou o arquivo, por caminho no repositório")
    ap.add_argument("--anterior", type=Path, help="fonte bruta: download anterior da mesma fonte, para a comparação informativa")
    ap.add_argument("--chave", help="fonte bruta: colunas que identificam a linha, separadas por vírgula (com --anterior)")
    ap.add_argument("--sha256", help="fonte bruta: sha256 esperado (recusa se não bater)")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        if a.etapa == "verificar":
            congelar(a.produto, destino_json=a.json, simular=True)
            print(f"pode congelar: {a.produto}")
        elif a.etapa == "congelar":
            congelar(a.produto, destino_json=a.json, data=a.data)
        elif a.etapa == "avaliar-bruto":
            reg, faltas = avaliar_fonte_bruta(a.produto, ler_json(a.json or irmao(a.produto)), script=a.script)
            print(json.dumps({"registro": reg, "faltas": faltas}, ensure_ascii=False, indent=2, default=str))
        else:
            comp = comparar_downloads(a.produto, a.anterior, a.chave.split(",")) if a.anterior else None
            congelar_fonte_bruta(a.produto, script=a.script, esperado={"sha256": a.sha256} if a.sha256 else None,
                                 comparacao=comp, destino_json=a.json, data=a.data)
    except (CongelamentoRecusadoError, FileNotFoundError, ValueError) as e:
        sys.exit(str(e))
