"""
Apêndice A do livro: tabela das FONTES do catálogo (data/catalogo_fontes.csv), em Markdown, sem truncamento (lote 96).

Colunas: Fonte | Recorte | Período | Acesso | Licença
  Recorte = resolucao_espacial; Período = resolucao_temporal; Acesso = data_acesso; Licença = licenca.

Passos (na ordem; cada um contado no registro):
  1. exclusão: produtos do próprio levantamento (fonte começando por "Derivado"), o ponteiro para o inventário interno
     de documentos ("Diversas …") e o rastro da pesquisa de licença ("Registros das fontes de terceiros …");
  2. linhas genéricas antigas ("IBGE (malhas territoriais)", "INMET"): ficam se algum .json de produto do
     repositório as cita no campo "fonte"; senão são absorvidas pela linha específica correspondente;
  3. limpeza de jargão de repositório (lista explícita TROCAS: cada trecho antigo tem de existir uma vez na célula);
  4. licença sem declaração -> "não declarada pela fonte", com o que o catálogo acrescenta entre parênteses
     (lista explícita LICENCAS; nenhuma licença inventada, nenhuma ausência vira permissão);
  5. junção de linhas com o MESMO texto de Fonte e de Licença (depois da grafia única de NOMES_UNICOS): Recorte e Período
     concatenados com "; " na ordem do catálogo, sem repetir valor; Acesso = a data mais recente;
  6. datas em dd/mm/aaaa (mês sem dia: mm/aaaa), também no meio das células; intervalo só de anos com travessão;
  7. voz do livro (lote 150): sai a cronologia do projeto (equipe, responsável, decisão interna, data de adoção, lote),
     fica a substância; o que sobrar dela barra a geração. Lote 152: "pendente"/"pendência" (estado do trabalho) entram
     na mesma regra, pela lista nomeada, com fronteira de palavra ("independente" do glossário não casa).
Ordem final: alfabética por Fonte, sem distinguir acento nem maiúscula.

Nunca lê data/campo/ nem data/auditoria_cnes/.

Uso:
    python scripts/livro/apendice_a.py --codigo-ibge 4322400 --tabela <saida.md> --registro <saida.json>
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
import padroes_proibidos as pp  # noqa: E402  (lote 125)

CATALOGO = RAIZ / "data" / "catalogo_fontes.csv"
PROIBIDAS = ("data/campo", "data/auditoria_cnes")  # nunca lidas nem listadas
COLS = {"fonte": "Fonte", "resolucao_espacial": "Recorte", "resolucao_temporal": "Período", "licenca": "Licença"}

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("apendice_a")

# ---------------------------------------------------------------- 1. exclusões
EXCLUI_PREFIXO = re.compile(r"^Derivado")
EXCLUI_INICIO = ("Diversas (relatórios, teses, artigos, leis e páginas oficiais citados nos estudos)",
                 "Registros das fontes de terceiros consultados para a licença")

# ---------------------------------------------------------------- 2. linhas genéricas: linha específica que as absorve
GENERICAS = {
    "IBGE (malhas territoriais)": "IBGE — Malha Municipal digital 2025, recorte RS (RS_Municipios_2025.zip, shapefile SIRGAS 2000)",
    "INMET": "INMET (estações automáticas + portal de dados históricos)",
}

# ---------------------------------------------------------------- 3. limpeza de jargão (texto original do catálogo -> leitor)
# chave: (texto da Fonte no catálogo, coluna); os trechos de nome de município e de estação NÃO são jargão (lote 96)
PD_LIC_A = "liberada quanto a direito de uso no livro, no git e no portal (decisão do responsável de 25/11/2026; rodada A75)"
PD_LIC_N = "liberada quanto a direito de uso no livro, na base de dados e no portal do projeto (decisão do responsável de 25/11/2026)"
TROCAS_POR_COLUNA = {  # vale para toda linha em que o trecho aparecer
    "licenca": [(PD_LIC_A, PD_LIC_N)],
}
TROCAS = {
    ("MapBiomas Brasil — Coleção 10, coverage_v2 (bucket collection_10)", "fonte"):
        [("(bucket collection_10)", "(arquivos públicos da Coleção 10)")],
    ("MapBiomas Brasil — Coleção 10, coverage_v2 (bucket collection_10)", "licenca"):
        [("(Fact_Colecao10_22.08.2025_v9.pdf, p. 59, https://brasil.mapbiomas.org/wp-content/uploads/sites/4/2025/08/Fact_Colecao10_22.08.2025_v9.pdf, acesso em 2026-11-25)",
          "(p. 59, acesso em 2026-11-25)"),
         ("; corrigido na rodada A75 (antes: \"dados abertos (uso não comercial)\", sem fonte)", "")],
    ("MERGE (CPTEC/INPE), grade diária agregada para total mensal — fonte padrão do script desde 2026-11-02; CHIRPS v2.0 (UCSB) opcional", "fonte"):
        [("fonte padrão do script desde 2026-11-02; CHIRPS v2.0 (UCSB) opcional",
          "fonte principal adotada pelo projeto desde 2026-11-02; CHIRPS v2.0 (UCSB) avaliado e não utilizado")],
    ("MERGE (CPTEC/INPE), grade diária agregada para total mensal — fonte padrão do script desde 2026-11-02; CHIRPS v2.0 (UCSB) opcional", "resolucao_espacial"):
        [(" — CHIRPS teria ~0,05° (~5,5 km) mas não foi usado (bloqueio persistente)",
          "; o CHIRPS v2.0 (~0,05°, ~5,5 km) foi avaliado e não utilizado")],
    ("DNIT — Sistema Nacional de Viação (SNV), base geométrica oficial das rodovias federais", "resolucao_temporal"):
        [("script sempre pega a mais recente", "a coleta usa sempre a mais recente")],
    ("DAER-RS (Departamento Autônomo de Estradas de Rodagem do Rio Grande do Sul)", "resolucao_espacial"):
        [("n/a — não baixado", "não se aplica (dado não obtido)")],
    ("DAER-RS (Departamento Autônomo de Estradas de Rodagem do Rio Grande do Sul)", "resolucao_temporal"):
        [("n/a", "não se aplica (dado não obtido)")],
    ("SGB — setorização de risco (MapServer gestaoterritorial/risco, camada 0)", "fonte"):
        [("(MapServer gestaoterritorial/risco, camada 0)", "(serviço de mapas de setorização de risco do SGB)")],
    ("SGB — setorização de risco (MapServer gestaoterritorial/risco, camada 0)", "resolucao_temporal"):
        [("(data de cada setor no atributo data_setor)", "(data de cada setor registrada na própria camada)")],
    ("SGB — serviços de manchas de inundação da pasta hidrologia (MapServer)", "fonte"):
        [("serviços de manchas de inundação da pasta hidrologia (MapServer)",
          "serviços de mapas de manchas de inundação (seção de hidrologia do servidor de mapas do SGB)")],
    ("Copernicus Emergency Management Service — GloFAS, Global river flood hazard maps v2.1.2 (JRC Data Store)", "licenca"):
        [("(ver copyright.txt da pasta)", "(conforme o aviso de direitos autorais que acompanha os arquivos)")],
    # lote 154: licença declarada sai como "sigla e versão (de onde vem; condição)", a forma das demais CC do apêndice
    # ("CC BY 4.0 (conforme o aviso …)"); o catálogo escreve a procedência depois de vírgula
    ("SEMA-RS, Departamento de Recursos Hídricos e Saneamento (DRHS/DIPLA): Bacias Hidrográficas do RS (25 unidades de "
     "planejamento, G010–U110) e Município por Bacia Hidrográfica (cruzamento dos limites municipais com as bacias), na IEDE-RS",
     "licenca"):
        [("CC BY-NC 4.0, declarada pela SEMA-RS no portal da IEDE-RS (uso não comercial, com crédito)",
          "CC BY-NC 4.0 (declarada pela SEMA-RS no portal da IEDE-RS; uso não comercial, com crédito)")],
    ("IBGE — Base de Faces de Logradouros, versão Censo Demográfico 2022 (arquivo da UF: RS_faces_de_logradouros_2022_shp.zip)", "fonte"):
        [("(arquivo da UF: RS_faces_de_logradouros_2022_shp.zip)", "(arquivo do Rio Grande do Sul)")],
    # lote 150: o livro diz o limite (a subversão não se recupera do arquivo), não o que a página exibia em tal dia nem
    # quando o arquivo foi baixado (a data de acesso tem coluna própria)
    ("Natural Earth 1:10m v5 — países e localidades", "resolucao_temporal"):
        [("; a página da fonte exibe, em 2026-12-01, países 5.1.1 e localidades 5.1.2; o arquivo baixado em 2026-11-08 "
          "não guarda a subversão", "; a subversão exata do arquivo usado não é recuperável do próprio arquivo")],
    ("Portal da Prefeitura de Uruguaiana — legislação (decretos)", "resolucao_temporal"):
        [("são de carga em lote: 23/04/2019", "são a da carga conjunta no sistema: 23/04/2019")],
    ("Atlas Digital de Desastres no Brasil — Sedec/MIDR e Ceped/UFSC (base consolidada)", "resolucao_espacial"):
        [("(Cod_IBGE_Mun)", "(código IBGE do município)")],
    ("IBGE — Malha Municipal digital 2025, recorte RS (RS_Municipios_2025.zip, shapefile SIRGAS 2000)", "fonte"):
        [("(RS_Municipios_2025.zip, shapefile SIRGAS 2000)", "(arquivo do Rio Grande do Sul, SIRGAS 2000)")],
    ("IBGE — Censo 2022, Resultados Gerais da Amostra por Áreas de Ponderação, tabelas 8.1, 8.2 e 8.3; malha APONDs2022_Geometrias", "fonte"):
        [("malha APONDs2022_Geometrias", "malha das áreas de ponderação 2022")],
    ("IBGE — De-para Setor Censitário 2022 × Área de Ponderação 2022 (DePara_SetorCensit22xAPOND22, arquivo da UF)", "fonte"):
        [("(DePara_SetorCensit22xAPOND22, arquivo da UF)", "(arquivo do Rio Grande do Sul)")],
    # lote 96: nome de município vizinho e de estação não é jargão; só sai o formato de arquivo ("CSV das")
    ("INA (Argentina) — informes diários de alerta hidrológico da bacia do Prata", "resolucao_espacial"):
        [("trecho do rio Uruguai (Paso de los Libres)",
          "régua de Paso de los Libres (margem argentina, em frente à sede do município)")],
    ("INMET — portal de dados históricos, zips anuais horários de 2015 a 2023 (CSV das estações automáticas A826 Alegrete, A830 São Borja e A831 Quaraí)", "fonte"):
        [("(CSV das estações automáticas", "(estações automáticas")],
    ("INMET — lista de estações automáticas e convencionais (API apitempo) + portal de dados históricos (zips anuais horários)", "resolucao_temporal"):
        [("até a data de execução", "até a data da coleta")],
    ("MapBiomas Brasil — Coleção 10, coverage_v2 (série anual municipal via Google Earth Engine)", "licenca"):
        [("(Fact_Colecao10_22.08.2025_v9.pdf, p. 59)", "(p. 59)"),
         ("(não lida nesta rodada; divergência pendente)", "(não lida; divergência pendente)")],
    ("MapBiomas Brasil — Coleção 11, coverage_v3 (série anual municipal via Google Earth Engine)", "licenca"):
        [("(Factsheet-Colecao-11-12082026-1.pdf, p. 33, https://brasil.mapbiomas.org/wp-content/uploads/sites/3/2026/08/Factsheet-Colecao-11-12082026-1.pdf, acesso em 2026-11-26)",
          "(p. 33, acesso em 2026-11-26)"),
         ("(não lida nesta rodada; divergência pendente)", "(não lida; divergência pendente)")],
}

# ---------------------------------------------------------------- 4. licença sem declaração (texto já limpo -> padronizado)
LICENCAS = {
    "n/a": "não declarada pela fonte",
    "não informada": "não declarada pela fonte",
    "não informada — autorização pendente": "não declarada pela fonte — autorização pendente",
    "dados abertos (cadastro público, sem licença explícita)": "não declarada pela fonte (dados abertos; cadastro público)",
    "dados públicos do CNES com revisão local (sem licença explícita)": "não declarada pela fonte (dados públicos do CNES com revisão local)",
    "dados públicos do SGB (sem licença explícita)": "não declarada pela fonte (dados públicos do SGB)",
    "documento público de órgão federal (sem licença explícita)":
        "não declarada pela fonte (documento público de órgão federal)",
    "documento público do INA (licença não informada no arquivo)": "não declarada pela fonte (documento público do INA)",
    "conteúdo público do portal municipal (sem licença declarada); só agregados no produto":
        "não declarada pela fonte (conteúdo público do portal municipal; só dados agregados usados)",
    "dados públicos oficiais (sem licença declarada; sem cadastro)": "não declarada pela fonte (dados públicos oficiais; acesso sem cadastro)",
    "dados públicos oficiais (sem licença declarada na página de downloads)":
        "não declarada pela fonte na página de downloads (dados públicos oficiais)",
}
AUSENCIA = re.compile(r"^n/a$|não informad|sem licença (explícita|declarada)|licença não informada", re.I)

# ---------------------------------------------------------------- 5. grafia única antes da junção (mesma fonte, nomes diferentes no catálogo)
NOMES_UNICOS = {
    "OpenStreetMap (via osmnx/Overpass API)": "OpenStreetMap (via Overpass API) — contribuidores do OpenStreetMap",
    "OpenStreetMap (via osmnx / Overpass API) — contribuidores do OpenStreetMap": "OpenStreetMap (via Overpass API) — contribuidores do OpenStreetMap",
    "ANA — Base Hidrográfica Ottocodificada Multiescalas 6 (BHO 6)":
        "ANA — Base Hidrográfica Ottocodificada Multiescalas 6 (BHO 6), versão 6.2.4 (publicada em 2022-10-20): ottobacias e camadas de "
        "cursos d'água, de trechos de drenagem e de pontos de drenagem",
    "ANA — Base Hidrográfica Ottocodificada Multiescalas 6 (BHO 6), versão 6.2.4 (publicada em 2022-10-20); camadas curso_dagua, trecho_drenagem e ponto_drenagem":
        "ANA — Base Hidrográfica Ottocodificada Multiescalas 6 (BHO 6), versão 6.2.4 (publicada em 2022-10-20): ottobacias e camadas de "
        "cursos d'água, de trechos de drenagem e de pontos de drenagem",
    "USGS — Landsat Collection 2 Level-2 (Landsat 8 e 9 OLI/TIRS), via Microsoft Planetary Computer: recortes das cenas de verão":
        "USGS — Landsat Collection 2 Level-2 (Landsat 8 e 9 OLI/TIRS; Landsat 5 e 7 só inventário), via Microsoft Planetary Computer",
}
# lote 99: células que a junção deixou repetitivas, reescritas à mão (aplicadas depois da junção e das datas)
REESCRITAS = {
    ("OpenStreetMap (via Overpass API) — contribuidores do OpenStreetMap", "resolucao_espacial"):
        "feições pontuais, lineares e prediais (mapeamento colaborativo)",
    ("OpenStreetMap (via Overpass API) — contribuidores do OpenStreetMap", "resolucao_temporal"):
        "atual (consulta na data de acesso)",
    ("Plano Diretor de Uruguaiana, LC nº 3/2014, Mapa 10 (planta de 10/11/2013)", "resolucao_espacial"):
        "curvas de nível de 1 em 1 m (mestras de 5 em 5 m), traço, preenchimento e hachura da planta (linhas e polígonos) e faixa "
        "de 5 m até 150 m de uma curva (32,451 km²); posição ajustada às quadras da malha de ruas (RMS 2,75 m)",
    ("Plano Diretor de Uruguaiana, LC nº 3/2014, Mapa 13 (planta de 10/11/2013)", "resolucao_espacial"):
        "polígonos por zona obtidos da hachura, traço da planta, pontos de símbolo e ponto na origem do texto; posição ajustada "
        "às quadras da malha de ruas (RMS 2,75 m)",
    ("USGS — Landsat Collection 2 Level-2 (Landsat 8 e 9 OLI/TIRS; Landsat 5 e 7 só inventário), via Microsoft Planetary Computer",
     "resolucao_temporal"):
        "passagem a cada 16 dias por satélite (8 dias com L8+L9), ~13h43 UTC (~10h hora solar local), 2013–2026; 77 cenas de "
        "dez–mar (59 L8, 18 L9), de 16/12/2013 a 31/03/2026",
}
# lote 100: junções manuais. EXCEÇÃO à regra da junção automática (Fonte e Licença idênticas): aqui os textos de Fonte
# diferem, mas a fonte é a mesma (outra coleta). As células da linha juntada são escritas à mão; o Acesso lista as datas
# das linhas juntadas (do catálogo), em ordem, e é conferido contra o texto esperado.
FUSOES_MANUAIS = [
    {"fontes": ["IBGE (malhas territoriais)", "IBGE — API de Malhas Territoriais (UFs do Brasil e municípios da UF)"],
     "fonte": "IBGE — API de Malhas Territoriais",
     "resolucao_espacial": "UF e municipal (qualidade intermediária); limite municipal da área de estudo do projeto",
     "resolucao_temporal": "estático (versão vigente da API)",
     "acesso_esperado": "27/07/2026 e 08/11/2026",
     "licenca": "dados abertos",
     "nota": "mesma fonte (API de Malhas Territoriais do IBGE) em duas coletas: o limite municipal da área de estudo (2026-07-27) "
             "e as UFs e municípios do RS para o contexto regional (2026-11-08)"},
]
JUNCOES_ESPERADAS = ["Mapa 10", "Mapa 13", "OpenStreetMap (via Overpass API)", "Base Hidrográfica Ottocodificada", "Landsat Collection 2"]

# ---------------------------------------------------------------- 7. voz do livro (lote 150)
# O livro declara limite de método e nunca a cronologia do projeto. O catálogo é artefato de projeto e fala de equipe,
# responsável, decisão interna, data de adoção e lote; o apêndice não. Aplicado a toda célula, depois das reescritas
# (datas já em dd/mm/aaaa). Primeiro a lista nomeada (só onde o sentido muda, não só some), depois as regras gerais.
DATA_BR = r"\d{2}/\d{2}/\d{4}"
VOZ_LISTA = [
    # "adotada pelo projeto desde <data>": a data é de adoção interna; o que o leitor precisa é que o livro usa esta fonte
    (re.compile(rf"adotada pelo projeto desde {DATA_BR}"), "adotada neste livro"),
    # lote 152: "pendente" diz quem está esperando o quê (o estado do trabalho); o livro diz o fato: a autorização
    # não foi obtida. Os padrões têm fronteira de palavra para não alcançar "independente"/"Dependência" do glossário.
    # AIMON (UFSM 2017) e RIGHI (UFRGS 2016): licença de obra acadêmica
    (re.compile(r"\bautorização do autor pendente\b"), "autorização do autor não obtida"),
    # Defesa Civil do RS, previsão de eventos hidrológicos críticos: o "do autor" não existe aqui, a regra acima não casa
    (re.compile(r"\bautorização pendente\b"), "autorização não obtida"),
    # MapBiomas Coleções 10 e 11 via GEE: a divergência é entre dois textos da fonte (o fact sheet, citado antes na
    # célula, e a página geral de termos); "não lida" e "pendente" falavam do trabalho. "fact sheet" com a grafia da
    # própria célula. O "nesta rodada" do catálogo já saiu na limpeza (passo 3, TROCAS).
    (re.compile(r"\(não lida; divergência pendente\)"),
     "(termos gerais não lidos; divergência entre o fact sheet e os termos)"),
]
VOZ_REGRAS = [
    # sufixo "(lote N)" / "(rodada N)": registro de trabalho
    (re.compile(r"\s*\((?:lotes?|rodadas?) [^()]*\)"), ""),
    # "(decisão do responsável de <data>)": decisão interna datada; a liberação em si fica no texto
    (re.compile(rf"\s*\(decisão d[oa] responsável(?: de {DATA_BR})?\)"), ""),
    # "do projeto", "pelo projeto", "pela equipe do projeto" em posição de adjunto: o sujeito é o livro, implícito
    (re.compile(r"\s+(?:pela equipe d[oa] |pel[oa] |d[oa] )projeto\b"), ""),
]
# marcas que não podem sobrar (sensível a maiúscula: "Rendimento do Responsável" é variável do IBGE e "responsável ANA"
# é atribuição da fonte, e nenhum dos dois casa)
CRONOLOGIA = re.compile(r"\bprojeto\b|\bequipe\b|\blotes? \d|\brodadas?\b|decisão d[oa] responsável|"
                        r"\bd[oa] responsável\b|adotad[ao] pel[oa]|\(lotes?\b|"
                        # lote 152: estado do trabalho; fronteira de palavra para não casar com "independente(s)" e
                        # "Dependência", que o glossário usa
                        r"\bpendentes?\b|\bpendências?\b")


def voz_do_livro(texto: str) -> str:
    """Tira do texto a cronologia do projeto (lista nomeada, depois regras gerais); a substância fica."""
    for rx, novo in VOZ_LISTA + VOZ_REGRAS:
        texto = rx.sub(novo, texto)
    return texto


def marcas_de_cronologia(texto: str) -> list[str]:
    return [m.group(0) for m in CRONOLOGIA.finditer(texto)]


# ---------------------------------------------------------------- jargão que não pode sobrar
JARGAO = re.compile(r"\bgit\b|script|pipeline|rodada|\blote\b|osmnx|\bAOI\b|(?<![A-Za-z])data/|(?<![A-Za-z])docs/|"
                    r"\w+/\w+\.\w{2,4}\b|\.(py|csv|zip|pdf|txt|npz|gpkg|json|tif)\b|data de execução|bloqueio persistente", re.I)
# lote 125: os TERMOS PROIBIDOS (nome de usuário, outros projetos etc.) saíram do código. Vêm da camada local de
# literais (.git/info, fora do git) e das formas versionadas (config/padroes_proibidos_formas.txt: caminho local,
# credencial, frase de processo editorial), todas aplicadas sem isenção — ver termos_proibidos().


def termos_proibidos() -> list:
    """Literais locais + formas versionadas. FALHA se a camada de literais não existir ou estiver vazia.

    ASSIMETRIA PROPOSITAL — não "consertar": a trava pré-commit, sem os literais, avisa e segue (falhar aberto lá
    só perde uma checagem); aqui, falhar aberto geraria o apêndice SEM filtro e publicaria o conteúdo no livro.
    """
    try:
        literais = pp.carregar_literais(RAIZ, obrigatorio=True)
    except pp.LiteraisAusentes as err:
        raise SystemExit(f"apêndice não gerado: {err}. Sem a lista local de literais não há filtro "
                         "(ver scripts/git_hooks/README_hooks.md).") from None
    return literais + pp.carregar_formas(RAIZ)


# ---------------------------------------------------------------- 6. datas
# lote 99: nome de versão publicado pela fonte não é data e não entra na conversão (release do Overture, edição do SNV)
VERSOES_PUBLICADAS = re.compile(r"release \d{4}-\d{2}-\d{2}\.\d+|\b\d{6}[A-Z]\b")


def sem_versoes(texto: str) -> tuple[str, list[str]]:
    achados = VERSOES_PUBLICADAS.findall(texto)
    for k, v in enumerate(achados):
        texto = texto.replace(v, f"\x00{k}\x00", 1)
    return texto, achados


def com_versoes(texto: str, achados: list[str]) -> str:
    for k, v in enumerate(achados):
        texto = texto.replace(f"\x00{k}\x00", v)
    return texto


def datas(texto: str, registro: list, onde: str) -> str:
    orig = texto
    amb = []
    texto, versoes = sem_versoes(texto)

    def dt_hora(m):
        d = datetime.strptime(m.group(1), "%Y-%m-%d")
        amb.append(m.group(0))
        return f"{d:%d/%m/%Y}, {m.group(2)} UTC"

    t = re.sub(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})Z", dt_hora, texto)
    t = re.sub(r"publicada (\d{4}-\d{2}-\d{2})", r"publicada em \1", t)
    t = re.sub(r"(?<![\d.])(\d{4})-(\d{2})-(\d{2})(?![\d])",
               lambda m: datetime(int(m[1]), int(m[2]), int(m[3])).strftime("%d/%m/%Y"), t)
    t = re.sub(r"(?<![\d.,/])((?:18|19|20)\d{2})-(0[1-9]|1[0-2])(?![\d\-])", r"\2/\1", t)  # mês sem dia
    t = re.sub(r"(?<![\d.,/])((?:18|19|20)\d{2})-((?:18|19|20)\d{2})(?![\d])", r"\1–\2", t)  # intervalo de anos
    resto = re.findall(r"\d{4}-\d{1,2}(?:-\d{1,2})?|\d{1,2}-\d{4}", t)
    t = com_versoes(t, versoes)
    if amb or resto or versoes:
        registro.append({"onde": onde, "antes": orig, "depois": t, "convertido_com_interpretacao": amb,
                         "sobrou_sem_converter": resto, "versao_publicada_mantida": versoes})
    return t


def acesso(v: str) -> str:
    v = v.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return datetime.strptime(v, "%Y-%m-%d").strftime("%d/%m/%Y")
    if re.fullmatch(r"\d{4}-\d{2}", v):
        return f"{v[5:7]}/{v[:4]}"
    if not v:
        return "não registrada"
    raise SystemExit(f"data de acesso fora do formato: {v}")


def chave(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().casefold()


def jsons_que_citam(fontes: set[str]) -> dict[str, list[str]]:
    """Produtos (.json em data/, docs/ e config/) que citam cada fonte no campo "fonte"; pula as pastas proibidas."""
    achados = {f: set() for f in fontes}

    def anda(o, arq):
        if isinstance(o, dict):
            if isinstance(o.get("fonte"), str) and o["fonte"] in achados:
                achados[o["fonte"]].add(arq)
            for v in o.values():
                anda(v, arq)
        elif isinstance(o, list):
            for v in o:
                anda(v, arq)

    n = 0
    for base in ("data", "docs", "config"):
        for dp, dn, fn in os.walk(RAIZ / base):
            rel = Path(dp).relative_to(RAIZ).as_posix()
            dn[:] = [d for d in dn if f"{rel}/{d}" not in PROIBIDAS]
            for f in fn:
                if f.endswith(".json"):
                    n += 1
                    try:
                        anda(json.loads((Path(dp) / f).read_text(encoding="utf-8")), f"{rel}/{f}")
                    except (ValueError, UnicodeDecodeError):
                        pass
    log.info("item 7: %d .json lidos", n)
    return {k: sorted(v) for k, v in achados.items()}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", required=True)
    ap.add_argument("--tabela", required=True, type=Path)
    ap.add_argument("--registro", required=True, type=Path, help=".json com as contagens e listas do relatório")
    a = ap.parse_args()
    proibidos = termos_proibidos()  # antes de tudo: sem a lista, nada é gerado
    area = json.loads((RAIZ / "config" / "area_estudo.geojson").read_text(encoding="utf-8"))
    cods = {str(f["properties"].get("codarea", ""))[:7] for f in area["features"]}
    if a.codigo_ibge not in cods:
        raise SystemExit(f"config/area_estudo.geojson é de {sorted(cods)}, não de {a.codigo_ibge}")

    c = pd.read_csv(CATALOGO, dtype=str, keep_default_na=False)
    reg = {"codigo_ibge": a.codigo_ibge, "catalogo": str(CATALOGO.relative_to(RAIZ)), "linhas_catalogo": len(c)}

    # 1. exclusão
    fora = c["fonte"].str.match(EXCLUI_PREFIXO) | c["fonte"].str.startswith(EXCLUI_INICIO)
    reg["excluidas"] = {"derivado": int(c["fonte"].str.match(EXCLUI_PREFIXO).sum()),
                        "outras": c.loc[fora & ~c["fonte"].str.match(EXCLUI_PREFIXO), "fonte"].tolist()}
    t = c[~fora].copy()
    t["ordem"] = t.index
    reg["depois_exclusao"] = len(t)

    # 2. genéricas
    citam = jsons_que_citam(set(GENERICAS))
    reg["genericas"] = {}
    for gen, alvo in GENERICAS.items():
        if citam[gen]:
            reg["genericas"][gen] = {"decisao": "mantida", "citada_por": citam[gen]}
        else:
            if (t["fonte"] == alvo).sum() != 1:
                raise SystemExit(f"linha específica não encontrada para absorver '{gen}': {alvo}")
            linha = t[t["fonte"] == gen].iloc[0]
            reg["genericas"][gen] = {"decisao": "absorvida", "por": alvo, "citada_por": [],
                                     "conteudo_absorvido": {COLS[k]: linha[k] for k in COLS} | {"Acesso": linha["data_acesso"] or "vazio"}}
            t = t[t["fonte"] != gen]
    reg["depois_genericas"] = len(t)

    # 3. limpeza
    reg["limpezas"] = []
    for i in t.index:
        f0 = t.at[i, "fonte"]
        for col in COLS:
            v = antes = t.at[i, col]
            for a_, b_ in TROCAS.get((f0, col), []):
                if v.count(a_) != 1:
                    raise SystemExit(f"'{f0[:50]}', {col}: trecho não encontrado uma vez: {a_[:60]}")
                v = v.replace(a_, b_)
            for a_, b_ in TROCAS_POR_COLUNA.get(col, []):
                v = v.replace(a_, b_)
            if v != antes:
                t.at[i, col] = v
                reg["limpezas"].append({"fonte": f0, "coluna": COLS[col], "antes": antes, "depois": v})
    usadas = {k for k in TROCAS if (t["fonte"] == k[0]).any() or (c["fonte"] == k[0]).any()}
    if usadas != set(TROCAS):
        raise SystemExit(f"trocas sem linha no catálogo: {set(TROCAS) - usadas}")

    # 4. licenças
    reg["licencas"] = []
    for i in t.index:
        v = t.at[i, "licenca"].strip()
        if v in LICENCAS:
            reg["licencas"].append({"fonte": t.at[i, "fonte"], "antes": v, "depois": LICENCAS[v]})
            t.at[i, "licenca"] = LICENCAS[v]
        elif AUSENCIA.search(v):
            raise SystemExit(f"licença com ausência sem regra de padronização: {v}")

    # 5. junção
    for i in t.index:
        if t.at[i, "fonte"] in NOMES_UNICOS:
            reg.setdefault("nomes_unificados", []).append({"antes": t.at[i, "fonte"], "depois": NOMES_UNICOS[t.at[i, "fonte"]]})
            t.at[i, "fonte"] = NOMES_UNICOS[t.at[i, "fonte"]]
    t["acesso_iso"] = t["data_acesso"]
    juntas, linhas = [], []
    for (f, lic), g in t.groupby(["fonte", "licenca"], sort=False):
        g = g.sort_values("ordem")

        def uniq(col):
            vals = []
            for x in g[col]:
                if x not in vals:
                    vals.append(x)
            return "; ".join(vals)

        datas_ok = sorted(d for d in g["acesso_iso"] if d)
        linhas.append({"ordem": g["ordem"].min(), "fonte": f, "licenca": lic, "resolucao_espacial": uniq("resolucao_espacial"),
                       "resolucao_temporal": uniq("resolucao_temporal"), "data_acesso": datas_ok[-1] if datas_ok else ""})
        if len(g) > 1:
            juntas.append({"fonte": f, "linhas": len(g), "linhas_do_catalogo": [int(x) + 2 for x in g["ordem"]],
                           "recortes": list(g["resolucao_espacial"]), "periodos": list(g["resolucao_temporal"]),
                           "acessos": list(g["acesso_iso"]), "acesso_usado": datas_ok[-1] if datas_ok else ""})
    t = pd.DataFrame(linhas)
    reg["juntas"] = juntas
    reg["depois_juncao"] = len(t)
    for alvo in JUNCOES_ESPERADAS:
        if not any(alvo in j["fonte"] for j in juntas):
            raise SystemExit(f"junção esperada não aconteceu: {alvo}")

    # 6. datas
    reg["datas"] = []
    for i in t.index:
        for col in COLS:
            t.at[i, col] = datas(t.at[i, col], reg["datas"], f"{t.at[i, 'fonte'][:70]} | {COLS[col]}")
    t["Acesso"] = t["data_acesso"].map(acesso)
    # lote 99: reescritas à mão das células repetitivas da junção
    # lote 100: junções manuais (exceção à regra de Fonte e Licença idênticas)
    reg["fusoes_manuais"] = []
    for fm in FUSOES_MANUAIS:
        sel = t[t["fonte"].isin(fm["fontes"])]
        if len(sel) != len(fm["fontes"]):
            raise SystemExit(f"junção manual: esperadas {len(fm['fontes'])} linhas, achei {len(sel)}: {fm['fontes']}")
        if (sel["data_acesso"] == "").any():
            raise SystemExit(f"junção manual com linha sem data de acesso: {fm['fontes']}")
        acesso_txt = " e ".join(acesso(d) for d in sorted(sel["data_acesso"]))
        if acesso_txt != fm["acesso_esperado"]:
            raise SystemExit(f"Acesso da junção manual difere: {acesso_txt} ≠ {fm['acesso_esperado']}")
        reg["fusoes_manuais"].append({"antes": sel[["fonte", "resolucao_espacial", "resolucao_temporal", "Acesso", "licenca"]].to_dict("records"),
                                      "depois": {"fonte": fm["fonte"], "Recorte": fm["resolucao_espacial"], "Período": fm["resolucao_temporal"],
                                                 "Acesso": acesso_txt, "Licença": fm["licenca"]}, "nota": fm["nota"]})
        nova = {"ordem": sel["ordem"].min(), "fonte": fm["fonte"], "licenca": fm["licenca"],
                "resolucao_espacial": fm["resolucao_espacial"], "resolucao_temporal": fm["resolucao_temporal"],
                "data_acesso": max(sel["data_acesso"]), "Acesso": acesso_txt}
        t = pd.concat([t[~t["fonte"].isin(fm["fontes"])], pd.DataFrame([nova])], ignore_index=True)
    reg["depois_fusoes_manuais"] = len(t)
    reg["reescritas"] = []
    for (f, col), novo in REESCRITAS.items():
        sel = t.index[t["fonte"] == f]
        if len(sel) != 1:
            raise SystemExit(f"reescrita sem linha única: {f[:60]}")
        reg["reescritas"].append({"fonte": f, "coluna": COLS[col], "antes": t.at[sel[0], col], "depois": novo})
        t.at[sel[0], col] = novo
    reg["sem_acesso"] = t.loc[t["Acesso"] == "não registrada", "fonte"].tolist()

    # 7. voz do livro (lote 150)
    reg["voz_do_livro"] = []
    for i in t.index:
        for col in COLS:
            antes = t.at[i, col]
            depois = voz_do_livro(antes)
            if depois != antes:
                reg["voz_do_livro"].append({"fonte": t.at[i, "fonte"] if col != "fonte" else antes,
                                            "coluna": COLS[col], "antes": antes, "depois": depois})
                t.at[i, col] = depois

    # conferências finais
    for i in t.index:
        for col in COLS:
            v = t.at[i, col]
            m = JARGAO.search(v)
            if m:
                raise SystemExit(f"sobrou jargão: '{m.group(0)}' em {v[:100]}")
            achou = pp.violacoes(v, proibidos)
            if achou:
                # sem trecho nem termo na mensagem: o rótulo de literal diz só a linha do arquivo local
                raise SystemExit(f"termo proibido ({', '.join(achou)}) na coluna {COLS[col]}, linha {i} do catálogo")
            marcas = marcas_de_cronologia(v)
            if marcas:
                raise SystemExit(f"cronologia de projeto no apêndice: {marcas} em {v[:100]}")
            if "…" in v:
                raise SystemExit(f"reticências: {v[:80]}")
            if re.search(r"\b(19|20)\d{2}-\d{2}-\d{2}\b", sem_versoes(v)[0]):
                raise SystemExit(f"data ISO sobrou: {v[:100]}")
        if AUSENCIA.search(t.at[i, "licenca"]):
            raise SystemExit(f"licença com ausência não padronizada: {t.at[i, 'licenca']}")

    t["_k"] = t["fonte"].map(chave)
    t = t.sort_values(["_k", "ordem"], kind="stable")

    def cel(s: str) -> str:
        return " ".join(s.split()).replace("|", "\\|")

    md = ["| Fonte | Recorte | Período | Acesso | Licença |", "|---|---|---|---|---|"]
    md += ["| " + " | ".join(cel(r[k]) for k in ("fonte", "resolucao_espacial", "resolucao_temporal", "Acesso", "licenca")) + " |"
           for _, r in t.iterrows()]
    a.tabela.write_text("\n".join(md) + "\n", encoding="utf-8")
    reg["linhas_tabela"] = len(t)
    a.registro.write_text(json.dumps(reg, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    log.info("tabela: %d linhas (catálogo %d; após exclusão %d; após genéricas %d; após junção %d)",
             len(t), len(c), reg["depois_exclusao"], reg["depois_genericas"], reg["depois_juncao"])


if __name__ == "__main__":
    try:
        main()
    except Exception as err:
        log.exception("%s", err)
        sys.exit(1)
