"""Tabela de referência das áreas das manchas de inundação do SGB por cota (rodada A25).

Três áreas circulam no projeto para a mesma cota, e cada uma mede uma coisa:
  1. mancha completa       — cumulativa (união das cotas <= X), sem recorte: base das tabelas IN14/IN15;
  2. mancha no limite      — a mesma, recortada no limite municipal: o que as figuras e o QGIS desenham;
  3. área do relatório     — a camada da própria cota, sem acumular e sem recorte: a coluna area_camada_isolada_da_cota_km2
                             da tabela de endereços por cota (até a A25: area_mancha_km2) e a "Área da mancha" do relatório de população.
Grava CSV (longo, uma linha por cota e área, com a definição) + .md (largo, para a nota de método) + .json.
O documento do SGB não publica área (só cota e tempo de retorno); todas as áreas são medidas nos vetores.

Código IBGE e recorte lidos de config/area_estudo.geojson (nada fixo de município).
Uso: .venv/bin/python scripts/processamento/exposicao_inundacao_areas_por_cota.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
import conferencia  # noqa: E402  (lote 102: o .json não apaga a conferência do responsável)
from recorte_municipio import carregar_area_estudo  # noqa: E402  referência única do recorte

CRS = "EPSG:31981"  # SIRGAS 2000 / UTM 21S: área medida em metros
SCRIPT = "scripts/processamento/exposicao_inundacao_areas_por_cota.py"
ARQ_COTAS = RAIZ / "data" / "raw" / "vetor" / "cotas-inundacao_sgb_atual_vetorial.gpkg"
TAB_ENDERECOS = RAIZ / "docs" / "exposicao_inundacao" / "tabelas" / "enderecos-populacao-por-cota_sgb-ibge-cnefe_2022_municipal.csv"
TAB_IN15 = RAIZ / "data" / "processed" / "exposicao_inundacao_sintese" / "sintese-delimitacoes-e-contagem_sgb-ibge-fepam-cnefe_2022_delimitacao.csv"
SAIDA = RAIZ / "data" / "processed" / "exposicao_inundacao_sintese"
NOME = "areas-das-manchas-por-cota-tres-definicoes_sgb-ibge_atual_cota"
# Relatório técnico 3 (população, inundação e acesso à saúde, 2026-10-20), p. 29, quadro "As manchas de inundação":
# valores como impressos (uma casa); o arquivo do relatório fica fora do repositório
RELATORIO = "relatório técnico 3 — População, inundação e acesso à saúde (2026-10-20), p. 29, quadro 'As manchas de inundação'"
IMPRESSO_NO_RELATORIO = {833: 28.9, 952: 39.4, 1205: 40.6, 1252: 41.1}

DEF = {
    "mancha_completa": ("mancha completa (cumulativa, sem recorte)",
                        "união das manchas do SGB de cota menor ou igual à indicada, inteira, inclusive a parte fora do limite municipal (outra margem do rio)",
                        "tabelas IN14 e IN15 (coluna area_km2; recorte = 'mancha inteira, sem recorte no limite municipal'); contagem de endereços e população"),
    "mancha_no_limite": ("mancha recortada pelo limite municipal (cumulativa)",
                         "a mesma união cumulativa, cortada pelo limite municipal (config/area_estudo.geojson)",
                         "figuras dos mapas (recorte só para exibição) e projeto do QGIS de conferência do livro"),
    "relatorio_populacao": ("área citada no relatório de população (camada da própria cota)",
                            "só a camada do SGB daquela cota, sem somar as cotas menores e sem recorte; a camada de uma cota não contém toda a de cota menor, "
                            "por isso fica abaixo da mancha completa a partir de 952 cm",
                            "relatório técnico 3, p. 29 ('Área da mancha'); coluna area_camada_isolada_da_cota_km2 da tabela de endereços por cota (até a A25 chamada area_mancha_km2, ao lado de contagens cumulativas)"),
}


def main() -> None:
    for a in (ARQ_COTAS, TAB_ENDERECOS, TAB_IN15):
        if not a.exists():
            raise SystemExit(f"ausente: {a}")
    area = carregar_area_estudo().to_crs(CRS)
    cod = str(area["codarea"].iloc[0])
    lim = area.union_all()
    cotas = gpd.read_file(ARQ_COTAS).to_crs(CRS)  # já vem em 31981; reprojeção explícita por segurança
    cotas["geometry"] = cotas.geometry.buffer(0)
    tab_end = pd.read_csv(TAB_ENDERECOS).set_index("cota_cm")
    in15 = pd.read_csv(TAB_IN15)
    in15 = in15[in15.linha.str.startswith("cheia de ")]
    in15 = in15.set_index(in15.cota_cm.astype(int))

    linhas, largo = [], []
    for v in sorted(int(x) for x in cotas.cota_cm.unique()):
        cum = cotas[cotas.cota_cm <= v].geometry.union_all()
        propria = cotas[cotas.cota_cm == v].geometry.union_all()
        tr = float(cotas.loc[cotas.cota_cm == v, "tr_anos"].iloc[0])
        a = {"mancha_completa": cum.area / 1e6, "mancha_no_limite": cum.intersection(lim).area / 1e6, "relatorio_populacao": propria.area / 1e6}
        # conferências com o que já está publicado (falha se divergir)
        if abs(a["mancha_completa"] - float(in15.loc[v, "area_km2"])) > 1e-6:
            raise ValueError(f"{v} cm: mancha completa {a['mancha_completa']:.6f} ≠ IN15 {in15.loc[v, 'area_km2']:.6f}")
        if abs(a["relatorio_populacao"] - float(tab_end.loc[v, "area_camada_isolada_da_cota_km2"])) > 0.005:
            raise ValueError(f"{v} cm: camada da cota {a['relatorio_populacao']:.4f} ≠ tabela de endereços {tab_end.loc[v, 'area_camada_isolada_da_cota_km2']}")
        if abs(a["mancha_completa"] - float(tab_end.loc[v, "area_mancha_cumulativa_da_contagem_km2"])) > 0.005:
            raise ValueError(f"{v} cm: mancha completa {a['mancha_completa']:.4f} ≠ tabela de endereços {tab_end.loc[v, 'area_mancha_cumulativa_da_contagem_km2']}")
        if round(a["relatorio_populacao"], 1) != IMPRESSO_NO_RELATORIO[v]:
            raise ValueError(f"{v} cm: {a['relatorio_populacao']:.2f} não arredonda para o impresso {IMPRESSO_NO_RELATORIO[v]}")
        for k, (nome, definicao, onde) in DEF.items():
            linhas.append({"cota_cm": v, "tr_anos": tr, "area": k, "nome": nome, "area_km2": a[k], "definicao": definicao, "onde_aparece": onde,
                           "valor_publicado_km2": {"mancha_completa": float(in15.loc[v, "area_km2"]), "mancha_no_limite": None,
                                                   "relatorio_populacao": IMPRESSO_NO_RELATORIO[v]}[k]})
        largo.append({"cota_cm": v, "tr_anos": tr, **a, "fora_do_limite_km2": a["mancha_completa"] - a["mancha_no_limite"],
                      "completa_menos_relatorio_km2": a["mancha_completa"] - a["relatorio_populacao"]})

    t = pd.DataFrame(linhas)
    arq = SAIDA / f"{NOME}.csv"
    t.to_csv(arq, index=False)

    w = pd.DataFrame(largo)
    br = lambda x, c=2: f"{x:,.{c}f}".replace(",", "X").replace(".", ",").replace("X", ".")  # noqa: E731
    md = ["**Áreas das manchas de inundação do SGB por cota — três definições (km²)**", "",
          "| Cota (cm) | TR (anos) | Mancha completa | Mancha no limite municipal | Camada da própria cota (relatório) | Fora do limite |",
          "|---:|---:|---:|---:|---:|---:|"]
    md += [f"| {br(r.cota_cm, 0)} | {br(r.tr_anos, 1)} | {br(r.mancha_completa)} | {br(r.mancha_no_limite)} | {br(r.relatorio_populacao)} | {br(r.fora_do_limite_km2)} |"
           for r in w.itertuples()]
    md += ["", "Definições:", ""] + [f"- **{n}**: {d}. Aparece em: {o}." for n, d, o in DEF.values()]
    md += ["", "Nota: o documento do SGB (2023) publica cota e tempo de retorno de cada mancha, não a área; todas as áreas acima foram medidas "
           f"nos vetores do SGB em {CRS}. A contagem de endereços não depende do recorte no limite (o CNEFE só tem endereços do lado brasileiro). "
           "A parte fora do limite é a outra margem do rio; na conferência da rodada A25, só 0,14 km² dela caíam dentro do município pela malha "
           "municipal da UF (IBGE Malhas), diferença de traçado do limite entre as duas malhas, e nada em município vizinho.", ""]
    arq.with_suffix(".md").write_text("\n".join(md), encoding="utf-8")

    meta = {"produto": arq.name, "data_processamento": datetime.now(timezone.utc).isoformat(timespec="seconds"), "codigo_ibge": cod, "crs": CRS,
            "status": conferencia.STATUS_PENDENTE, "ligado_ao_portal": False, "script": SCRIPT,
            "fontes": ["SGB — manchas de inundação por cota (data/raw/vetor/cotas-inundacao_sgb_atual_vetorial.gpkg)", "IBGE — limite municipal (config/area_estudo.geojson)",
                       f"conferência: {TAB_IN15.relative_to(RAIZ)}", f"conferência: {TAB_ENDERECOS.relative_to(RAIZ)}", f"conferência: {RELATORIO}"],
            "descricao": "para cada cota do SGB, as três áreas que circulam no projeto, com a definição de cada uma; insumo da nota de método do livro",
            "transformacao": "buffer(0) nas geometrias; união das cotas <= X (cumulativa) ou só da cota X (própria); interseção com o limite municipal; área em EPSG:31981",
            "definicoes": {k: {"nome": n, "definicao": d, "onde_aparece": o} for k, (n, d, o) in DEF.items()},
            "colunas": {"cota_cm": "cota da régua (cm)", "tr_anos": "tempo de retorno, atributo do serviço do SGB", "area": "chave da definição", "nome": "nome da área",
                        "area_km2": "área medida, sem arredondar", "definicao": "o que a área mede", "onde_aparece": "onde esse número circula",
                        "valor_publicado_km2": "valor como está na tabela IN15 (completa) ou como impresso no relatório (uma casa); vazio na mancha no limite, que não é publicada em tabela"},
            "conferencias": "mancha completa = area_km2 da IN15 (tolerância 1e-6 km²); camada da própria cota = area_camada_isolada_da_cota_km2 da tabela de endereços; mancha completa = area_mancha_cumulativa_da_contagem_km2 (±0,005) (±0,005) e arredonda para o valor impresso no relatório",
            "achados": ["o relatório de população diz que o SGB 'publica a área alagada'; o documento do SGB não publica área: o número foi medido pelo projeto na camada da própria cota",
                        "na tabela de endereços por cota, a antiga area_mancha_km2 era da camada da própria cota, ao lado de endereços e população cumulativos; desde a A26 a tabela traz as duas áreas com nomes explícitos",
                        "parte fora do limite: outra margem do rio; 0,14 km² caem dentro do município pela malha municipal da UF (diferença de traçado entre malhas), nada em município vizinho (conferido na A25)"],
            "formatos": ["csv (longo, valores não arredondados)", "md (largo, para leitura, duas casas)"],
            "fora_do_git": "data/processed/ é ignorado"}
    conferencia.registrar_meta(arq, meta, destino_json=arq.with_suffix(".json"))
    print(w.round(4).to_string(index=False))
    print("gravado", arq.relative_to(RAIZ), "(+ .md, .json)")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError) as e:
        raise SystemExit(f"erro: {e}")
