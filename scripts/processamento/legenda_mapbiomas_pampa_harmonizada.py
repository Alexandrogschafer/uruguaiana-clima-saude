"""
Tabela de reclassificação entre a legenda do MapBiomas Pampa Trinacional
(Coleção 4) e a legenda do MapBiomas Brasil (Coleção 10) usada no projeto
(scripts/download/uso-solo_mapbiomas.py), para comparar o lado argentino com
a área de estudo.

As duas legendas NÃO se sobrepõem classe a classe:
  - o Pampa Trinacional separa "Bosque abierto / Formação savânica" (4) de
    "Bosque cerrado" (3); o MapBiomas Brasil não discrimina formação
    savânica no Pampa → as duas viram "vegetação lenhosa natural";
  - o MapBiomas Brasil usa "Mosaico de Usos" (21) e separa soja, arroz e
    outras lavouras temporárias (39, 40, 41); o Trinacional tem só "Cultivo
    anual" (19), "Pastura" (15) e "Cultivo arbustivo" (36) → tudo vira
    "agropecuária (sem silvicultura)";
  - área urbana, afloramento rochoso e outras áreas não vegetadas do Brasil
    (24, 29, 25) correspondem a uma só classe trinacional (22).
A comparação deve ser feita na classe harmonizada, depois de reclassificar
os dois rasters, nunca sobrepondo os códigos originais.

Fonte da legenda trinacional: MBPampa_Col4_pdf_LegendCode.pdf
(https://pampa.mapbiomas.org/descargas/informacion-de-las-leyendas/), em
data/raw/mapbiomas_pampa/.

Saída: data/processed/uso-solo_mapbiomas-pampa-trinacional_col4_legenda-harmonizada.csv (+ .json)
"""

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
DESTINO = RAIZ / "data" / "processed" / "uso-solo_mapbiomas-pampa-trinacional_col4_legenda-harmonizada.csv"

# (código, nome ES na Coleção 4 trinacional, classe harmonizada)
TRINACIONAL = [
    (3, "Bosque y arbustal cerrados", "vegetacao_lenhosa_natural"),
    (4, "Bosque abierto (formación savánica)", "vegetacao_lenhosa_natural"),
    (11, "Pantano y pastizal inundable", "campo_alagado"),
    (12, "Pastizal", "campo_natural"),
    (19, "Cultivo anual", "agropecuaria_sem_silvicultura"),
    (15, "Pastura", "agropecuaria_sem_silvicultura"),
    (36, "Cultivo arbustivo", "agropecuaria_sem_silvicultura"),
    (9, "Silvicultura", "silvicultura"),
    (22, "Área sin vegetación", "area_nao_vegetada"),
    (33, "Río, lago u océano", "agua"),
    (27, "No observado", "nao_observado"),
]
# (código, nome PT no MapBiomas Brasil Col. 10, classe harmonizada) — classes presentes na área de estudo
BRASIL = [
    (3, "Formação Florestal", "vegetacao_lenhosa_natural"),
    (11, "Campo Alagado e Área Pantanosa", "campo_alagado"),
    (12, "Formação Campestre", "campo_natural"),
    (21, "Mosaico de Usos", "agropecuaria_sem_silvicultura"),
    (39, "Soja", "agropecuaria_sem_silvicultura"),
    (40, "Arroz", "agropecuaria_sem_silvicultura"),
    (41, "Outras Lavouras Temporárias", "agropecuaria_sem_silvicultura"),
    (15, "Pastagem", "agropecuaria_sem_silvicultura"),
    (9, "Silvicultura", "silvicultura"),
    (24, "Área Urbanizada", "area_nao_vegetada"),
    (25, "Outras Áreas não Vegetadas", "area_nao_vegetada"),
    (29, "Afloramento Rochoso", "area_nao_vegetada"),
    (33, "Rio, Lago e Oceano", "agua"),
    (27, "Não observado", "nao_observado"),
]


def main() -> None:
    linhas = [{"legenda": "MapBiomas Pampa Trinacional Col. 4", "codigo": c, "classe": n, "classe_harmonizada": h}
              for c, n, h in TRINACIONAL]
    linhas += [{"legenda": "MapBiomas Brasil Col. 10", "codigo": c, "classe": n, "classe_harmonizada": h}
               for c, n, h in BRASIL]
    df = pd.DataFrame(linhas)
    df.to_csv(DESTINO, index=False)
    DESTINO.with_suffix(".json").write_text(json.dumps({
        "fonte": "MapBiomas Pampa Trinacional — códigos de legenda da Coleção 4 (PDF oficial); MapBiomas Brasil "
                 "Coleção 10 (legenda já usada no projeto)",
        "url_legenda": "https://pampa.mapbiomas.org/wp-content/uploads/sites/13/2026/10/MBPampa_Col4_pdf_LegendCode.pdf",
        "licenca": "CC BY 4.0 (MapBiomas)", "data_processamento_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "transformacao": "tabela de reclassificação para 8 classes harmonizadas; ver docstring do script",
        "script": "scripts/processamento/legenda_mapbiomas_pampa_harmonizada.py",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(df.pivot_table(index="classe_harmonizada", columns="legenda", values="codigo",
                         aggfunc=lambda s: ",".join(map(str, s))).to_string())


if __name__ == "__main__":
    main()
