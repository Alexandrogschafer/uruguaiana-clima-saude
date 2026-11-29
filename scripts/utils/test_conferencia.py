"""Teste de scripts/utils/conferencia.py em pasta temporária (lote 102): os três caminhos (sem .json anterior, igual,
diferente), o congelado, o GeoPackage com carimbo de data, registrar_meta e produto que é o próprio .json;
desde o lote 110, a via integridade_e_procedencia (fonte bruta em data/raw/) e a trava que a recusa fora dela.
Não toca em nenhum dado do projeto. Uso: python scripts/utils/test_conferencia.py"""
import json, sys, tempfile, time, logging
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import conferencia as cf
import geopandas as gpd
from shapely.geometry import Point
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
R = []
def ok(nome, cond, det=""):
    R.append((nome, bool(cond), det)); print(("OK   " if cond else "FALHA"), nome, det)
def csv(txt): return lambda p: Path(p).write_text(txt, encoding="utf-8")
CONF = {"conferido_por_responsavel": True, "data_conferencia": "2026-11-27", "meio": "mapa", "nota_conferencia": "conferido"}
J = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
with tempfile.TemporaryDirectory() as d:
    d = Path(d); meta = {"script": "teste", "descricao": "x"}
    # 1) sem .json anterior
    a = d / "tab_a.csv"
    r = cf.gravar_produto(a, csv("v\n1\n"), dict(meta))
    m = J(d / "tab_a.json")
    ok("1 sem .json anterior: resultado 'novo'", r == "novo", r)
    ok("1 status pendente", m["status"] == cf.STATUS_PENDENTE, m["status"])
    ok("1 sha256 registrado", m["sha256"] == cf.sha256(a))
    ok("1 sem temporário sobrando", not list(d.glob(".*tmp*")))
    # registra conferência à mão (como nos lotes 98/101), com campo extra feito à mão
    m.update(status="conferido", nota_dependencia="nota à mão", **CONF); (d / "tab_a.json").write_text(json.dumps(m, ensure_ascii=False, indent=2))
    antes = J(d / "tab_a.json")
    # 2) IGUAL
    r = cf.gravar_produto(a, csv("v\n1\n"), {**meta, "descricao": "x nova"})
    m = J(d / "tab_a.json")
    ok("2 igual: resultado 'igual'", r == "igual", r)
    ok("2 campos de conferência intactos", all(m[k] == antes[k] for k in list(CONF) + ["status", "nota_dependencia"]))
    ok("2 nota de regeração com a data", len(m.get("nota_regeneracao", [])) == 1 and cf._hoje() in m["nota_regeneracao"][0], m.get("nota_regeneracao"))
    ok("2 nenhuma cópia em _anteriores", not (d / cf.PASTA_ANTERIORES).exists())
    # 3) DIFERENTE
    r = cf.gravar_produto(a, csv("v\n2\n"), dict(meta))
    m = J(d / "tab_a.json"); ant = d / cf.PASTA_ANTERIORES
    ok("3 diferente: resultado 'diferente'", r == "diferente", r)
    ok("3 novo com status pendente", m["status"] == cf.STATUS_PENDENTE)
    ci = m.get("conferencia_invalidada", {})
    ok("3 campo conferencia_invalidada com a data", ci.get("data_conferencia_invalidada") == "2026-11-27" and "2026-11-27" in ci.get("nota", ""), ci.get("nota"))
    ok("3 campos de conferência fora do novo", not any(k in m for k in CONF))
    arq_ant = sorted(ant.glob("tab_a_anterior-*.csv")); js_ant = sorted(ant.glob("tab_a_anterior-*.json"))
    ok("3 arquivo anterior guardado com data", len(arq_ant) == 1 and arq_ant[0].read_text() == "v\n1\n", [p.name for p in arq_ant])
    ok("3 .json anterior guardado com conferência", len(js_ant) == 1 and J(js_ant[0])["data_conferencia"] == "2026-11-27", [p.name for p in js_ant])
    ok("3 produto novo no lugar", a.read_text() == "v\n2\n")
    ok("3 aviso em destaque registrado", len(cf.invalidacoes()) == 1 and "CONFERÊNCIA INVALIDADA" in cf.invalidacoes()[0])
    # 4) congelado + diferente → erro, nada tocado
    b = d / "tab_b.csv"; cf.gravar_produto(b, csv("k\n1\n"), dict(meta))
    mb = J(d / "tab_b.json"); mb.update(status="conferido", congelado=True, congelado_em="2026-11-27", sha256_congelado=cf.sha256(b), **CONF)
    (d / "tab_b.json").write_text(json.dumps(mb, ensure_ascii=False, indent=2)); jb = (d / "tab_b.json").read_bytes()
    try:
        cf.gravar_produto(b, csv("k\n9\n"), dict(meta)); ok("4 congelado diferente: para com erro", False, "não levantou")
    except cf.ProdutoCongeladoError as e:
        msg = str(e)
        ok("4 congelado diferente: para com erro", True, msg[:200])
        ok("4 erro cita produto, esperado e obtido", "tab_b.csv" in msg and mb["sha256_congelado"] in msg and "obtido" in msg)
    ok("4 arquivo congelado intacto", b.read_text() == "k\n1\n" and (d / "tab_b.json").read_bytes() == jb)
    ok("4 sem temporário sobrando", not list(d.glob(".*tmp*")))
    # 4b) congelado + igual
    r = cf.gravar_produto(b, csv("k\n1\n"), dict(meta)); m = J(d / "tab_b.json")
    ok("4b congelado igual: mantém congelamento", r == "igual" and m["congelado"] is True and m["sha256_congelado"] == mb["sha256_congelado"])
    # 5) GeoPackage: mesmo conteúdo, bytes diferentes (carimbo do GDAL)
    g = gpd.GeoDataFrame({"a": [1, 2]}, geometry=[Point(0, 0), Point(1, 1)], crs=31981)
    c = d / "camada.gpkg"; cf.gravar_produto(c, lambda p: g.to_file(p, layer="t", driver="GPKG"), dict(meta))
    mc = J(d / "camada.json"); s0 = cf.sha256(c)
    mc.update(status="conferido", congelado=True, congelado_em="2026-11-27", sha256_congelado=s0, **CONF); (d / "camada.json").write_text(json.dumps(mc, ensure_ascii=False, indent=2))
    time.sleep(1.1)
    r = cf.gravar_produto(c, lambda p: g.to_file(p, layer="t", driver="GPKG"), dict(meta))
    ok("5 gpkg igual em conteúdo: 'igual' e arquivo congelado mantido", r == "igual" and cf.sha256(c) == s0, J(d / "camada.json")["nota_regeneracao"][-1])
    g2 = g.copy(); g2.loc[1, "a"] = 3
    try:
        cf.gravar_produto(c, lambda p: g2.to_file(p, layer="t", driver="GPKG"), dict(meta)); ok("5b gpkg congelado diferente: erro", False)
    except cf.ProdutoCongeladoError as e:
        ok("5b gpkg congelado diferente: erro e arquivo intacto", cf.sha256(c) == s0, str(e)[:160])
    # 5c) camada a menos: as linhas da camada que ficou são iguais, mas não pode passar por idêntico
    duas = d / "duas.gpkg"
    def escrever_duas(p):
        g.to_file(p, layer="t", driver="GPKG"); g.to_file(p, layer="u", driver="GPKG")
    cf.gravar_produto(duas, escrever_duas, dict(meta))
    m2 = J(d / "duas.json"); m2.update(status="conferido", **CONF); (d / "duas.json").write_text(json.dumps(m2, ensure_ascii=False, indent=2))
    time.sleep(1.1)
    r = cf.gravar_produto(duas, lambda p: g.to_file(p, layer="t", driver="GPKG"), dict(meta)); m = J(d / "duas.json")
    ok("5c gpkg com camada a menos (linhas iguais): 'diferente', não 'idêntico'",
       r == "diferente" and "faltam ['u']" in m["conferencia_invalidada"]["comparacao"], m["conferencia_invalidada"]["comparacao"])
    # 5d) CRS trocado: mesmas coordenadas e atributos, CRS diferente
    crs = d / "crs.gpkg"; cf.gravar_produto(crs, lambda p: g.to_file(p, layer="t", driver="GPKG"), dict(meta))
    m3 = J(d / "crs.json"); m3.update(status="conferido", **CONF); (d / "crs.json").write_text(json.dumps(m3, ensure_ascii=False, indent=2))
    time.sleep(1.1)
    g_outro = g.set_crs(4674, allow_override=True)
    r = cf.gravar_produto(crs, lambda p: g_outro.to_file(p, layer="t", driver="GPKG"), dict(meta)); m = J(d / "crs.json")
    ok("5d gpkg com CRS trocado (mesmas coordenadas): 'diferente', não 'idêntico'",
       r == "diferente" and "CRS trocado" in m["conferencia_invalidada"]["comparacao"] and "EPSG:31981 → EPSG:4674" in m["conferencia_invalidada"]["comparacao"],
       m["conferencia_invalidada"]["comparacao"])
    # 6) registrar_meta (produto escrito no lugar): igual pelo sha registrado, diferente sem cópia do arquivo
    e = d / "tab_e.csv"; e.write_text("z\n1\n"); cf.registrar_meta(e, dict(meta))
    me = J(d / "tab_e.json"); me.update(status="conferido", **CONF); (d / "tab_e.json").write_text(json.dumps(me, ensure_ascii=False, indent=2))
    e.write_text("z\n1\n"); r1 = cf.registrar_meta(e, dict(meta))
    e.write_text("z\n2\n"); r2 = cf.registrar_meta(e, dict(meta)); m = J(d / "tab_e.json")
    ok("6 registrar_meta igual/diferente", r1 == "igual" and r2 == "diferente" and m["status"] == cf.STATUS_PENDENTE and "não guardado" in m["conferencia_invalidada"]["arquivo_anterior"], (r1, r2))
    # 6b) script que lê o .json, acrescenta campo e regrava (dinamica_populacional_relativo.py) com produto mudado
    e.write_text("z\n3\n"); m = J(d / "tab_e.json"); m.update(status="conferido", **CONF); (d / "tab_e.json").write_text(json.dumps(m))
    e.write_text("z\n4\n"); lido = J(d / "tab_e.json"); lido["campo_novo"] = 1
    r = cf.registrar_meta(e, lido); m = J(d / "tab_e.json")
    ok("6b leitura-e-regravação com produto mudado: conferência antiga não sobrevive", r == "diferente" and not any(k in m for k in CONF) and m["campo_novo"] == 1, r)
    # 7) produto que é o próprio .json
    f = d / "resumo.json"; cf.gravar_json_produto(f, {"produto": "resumo.json", "n": 1})
    mf = J(f); mf.update(status="conferido", **CONF); f.write_text(json.dumps(mf, ensure_ascii=False, indent=2))
    r1 = cf.gravar_json_produto(f, {"produto": "resumo.json", "n": 1}); r2 = cf.gravar_json_produto(f, {"produto": "resumo.json", "n": 2})
    ok("7 json-produto igual/diferente", r1 == "igual" and r2 == "diferente" and J(f)["conferencia_invalidada"]["data_conferencia_invalidada"] == "2026-11-27", (r1, r2))
# 8) congelamento: recusa produto gravado por registrar_meta; aceita o da forma completa
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    x = d / "reg.csv"; x.write_text("a\n1\n"); cf.registrar_meta(x, {"script": "scripts/processamento/exposicao_inundacao_sintese.py"})
    mx = J(d / "reg.json"); mx.update(status="conferido", **CONF); (d / "reg.json").write_text(json.dumps(mx, ensure_ascii=False, indent=2))
    antes = (d / "reg.json").read_bytes()
    try:
        cf.congelar(x); ok("8 congelar produto de registrar_meta: recusa", False, "não recusou")
    except cf.CongelamentoRecusadoError as e:
        msg = str(e)
        ok("8 congelar produto de registrar_meta: recusa automática", True, msg[:150])
        ok("8 mensagem diz qual script migrar e para qual forma",
           "exposicao_inundacao_sintese.py" in msg and "gravar_produto" in msg and "SCRIPTS_FORMA_COMPLETA" in msg)
    ok("8 .json intacto depois da recusa", (d / "reg.json").read_bytes() == antes)
    # .json antigo (sem forma_gravacao) de script fora da lista: recusa
    v = d / "velho.csv"; v.write_text("a\n1\n")
    (d / "velho.json").write_text(json.dumps({"produto": "velho.csv", "script": "scripts/processamento/outro.py", **CONF}))
    try:
        cf.congelar(v); ok("8b .json antigo de script fora da lista: recusa", False)
    except cf.CongelamentoRecusadoError as e:
        ok("8b .json antigo de script fora da lista: recusa", "outro.py" in str(e), str(e)[:120])
    # forma completa: congela
    y = d / "comp.csv"; cf.gravar_produto(y, lambda p: Path(p).write_text("a\n1\n"), {"script": "teste"})
    my = J(d / "comp.json"); my.update(status="conferido", **CONF); (d / "comp.json").write_text(json.dumps(my, ensure_ascii=False, indent=2))
    m = cf.congelar(y, data="2026-11-28")
    ok("8c forma completa: congela com sha256_congelado", m["congelado"] is True and m["sha256_congelado"] == cf.sha256(y) and J(d / "comp.json")["congelado_em"] == "2026-11-28")
    # sem conferência: recusa
    z = d / "semconf.csv"; cf.gravar_produto(z, lambda p: Path(p).write_text("a\n1\n"), {"script": "teste"})
    try:
        cf.congelar(z); ok("8d sem conferência: recusa", False)
    except cf.CongelamentoRecusadoError as e:
        ok("8d sem conferência: recusa", "sem liberação registrada" in str(e) and "conferir no mapa" in str(e))
# 9) liberação por recálculo (lote 105): só para produto sem geometria
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    ref = d / "referencia.csv"; ref.write_text("x\n1\n")
    tab = d / "teste.csv"; cf.gravar_produto(tab, lambda p: Path(p).write_text("p\n0.09\n"), {"script": "teste"})
    m = cf.registrar_verificacao_recalculo(tab, meio="recalculado e comparado linha a linha", contra_o_que=[str(ref)], cobertura="total", data="2026-11-27")
    ok("9a recálculo registrado em tabela sem geometria", m["verificado_por_recalculo"] is True and m["status"] == "verificado por recálculo"
       and m["contra_o_que"][0]["sha256"] == cf.sha256(ref) and m["sha256_verificado"] == cf.sha256(tab))
    m = cf.congelar(tab, data="2026-11-28")
    ok("9b congelar tabela liberada por recálculo: aceita", m["congelado"] is True and m["sha256_congelado"] == cf.sha256(tab))
    # recálculo preservado em regeração idêntica
    tab2 = d / "teste2.csv"; cf.gravar_produto(tab2, lambda p: Path(p).write_text("p\n1\n"), {"script": "teste"})
    cf.registrar_verificacao_recalculo(tab2, meio="m", contra_o_que="consolidado", cobertura="total")
    r = cf.gravar_produto(tab2, lambda p: Path(p).write_text("p\n1\n"), {"script": "teste"}); m = J(d / "teste2.json")
    ok("9c regeração idêntica preserva a verificação por recálculo", r == "igual" and m["verificado_por_recalculo"] is True and m["status"] == "verificado por recálculo")
    r = cf.gravar_produto(tab2, lambda p: Path(p).write_text("p\n2\n"), {"script": "teste"}); m = J(d / "teste2.json")
    ok("9d regeração diferente invalida a verificação por recálculo", r == "diferente" and "verificado_por_recalculo" not in m and m["status"] == cf.STATUS_PENDENTE)
    # produto com geometria: recálculo recusado no registro e no congelamento
    g = gpd.GeoDataFrame({"a": [1]}, geometry=[Point(0, 0)], crs=31981)
    gp = d / "pontos.gpkg"; cf.gravar_produto(gp, lambda p: g.to_file(p, layer="t", driver="GPKG"), {"script": "teste"})
    try:
        cf.registrar_verificacao_recalculo(gp, meio="m", contra_o_que="x", cobertura="total"); ok("9e recálculo em produto com geometria: recusa no registro", False)
    except cf.CongelamentoRecusadoError as e:
        ok("9e recálculo em produto com geometria: recusa no registro", "conferência no mapa" in str(e), str(e)[:110])
    mg = J(d / "pontos.json"); mg.update(verificado_por_recalculo=True, data_verificacao="2026-11-27", meio="m", contra_o_que=["x"], cobertura="total")
    (d / "pontos.json").write_text(json.dumps(mg, ensure_ascii=False, indent=2))
    try:
        cf.congelar(gp); ok("9f congelar produto com geometria só com recálculo: recusa", False)
    except cf.CongelamentoRecusadoError as e:
        ok("9f congelar produto com geometria só com recálculo: recusa dizendo por quê", "tem geometria" in str(e) and "não posição" in str(e), str(e)[:120])
    csvgeo = d / "comwkt.csv"; cf.gravar_produto(csvgeo, lambda p: Path(p).write_text("id,wkt\n1,POINT (0 0)\n"), {"script": "teste"})
    ok("9g CSV com coluna de geometria conta como produto geográfico", cf.tem_geometria(csvgeo) and not cf.tem_geometria(tab))
    # produto sem nenhuma liberação: recusa
    nada = d / "nada.csv"; cf.gravar_produto(nada, lambda p: Path(p).write_text("p\n1\n"), {"script": "teste"})
    try:
        cf.congelar(nada); ok("9h sem nenhuma liberação: recusa", False)
    except cf.CongelamentoRecusadoError as e:
        ok("9h sem nenhuma liberação: recusa", "sem liberação registrada" in str(e) and "registrar_verificacao_recalculo" in str(e))
    # mapa continua aceito para produto geográfico
    mg = J(d / "pontos.json"); mg.update(**CONF); (d / "pontos.json").write_text(json.dumps(mg, ensure_ascii=False, indent=2))
    ok("9i produto geográfico com conferência no mapa: aceita", cf.congelar(gp, simular=True) is not None)
    # recálculo vale só para a versão verificada
    ver = d / "ver.csv"; cf.gravar_produto(ver, lambda p: Path(p).write_text("p\n1\n"), {"script": "teste"})
    cf.registrar_verificacao_recalculo(ver, meio="m", contra_o_que="x", cobertura="total"); ver.write_text("p\n9\n")
    try:
        cf.congelar(ver); ok("9j arquivo mudado depois do recálculo: recusa", False)
    except cf.CongelamentoRecusadoError as e:
        ok("9j arquivo mudado depois do recálculo: recusa", "mudou depois da verificação" in str(e))
# 10) critério do lote 106: cobertura parcial não libera congelamento; parcial exige dizer o que ficou fora
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    pa = d / "parcial.csv"; cf.gravar_produto(pa, lambda p: Path(p).write_text("a,b\n1,2\n3,4\n"), {"script": "teste"})
    try:
        cf.registrar_verificacao_recalculo(pa, meio="m", contra_o_que="x", cobertura="parcial"); ok("10a parcial sem dizer o que ficou fora: erro", False)
    except ValueError as e:
        ok("10a parcial sem dizer o que ficou fora: erro", "fora_da_cobertura" in str(e))
    m = cf.registrar_verificacao_recalculo(pa, meio="só a coluna a conferida", contra_o_que="x", cobertura="parcial", fora_da_cobertura="coluna b")
    ok("10b parcial registrado com o que ficou fora", m["cobertura"] == "parcial" and m["fora_da_cobertura"] == "coluna b")
    try:
        cf.congelar(pa); ok("10c congelar com recálculo parcial: recusa", False)
    except cf.CongelamentoRecusadoError as e:
        ok("10c congelar com recálculo parcial: recusa", "cobertura 'parcial'" in str(e) and "coluna b" in str(e), str(e)[:120])
    # registro antigo (lote 105), sem campo cobertura: não libera congelamento
    an = d / "antigo.csv"; cf.gravar_produto(an, lambda p: Path(p).write_text("a\n1\n"), {"script": "teste"})
    ma = J(d / "antigo.json"); ma.update(verificado_por_recalculo=True, data_verificacao="2026-11-27", meio="m", contra_o_que=["x"],
                                          sha256_verificado=cf.sha256(an), status="verificado por recálculo")
    (d / "antigo.json").write_text(json.dumps(ma, ensure_ascii=False, indent=2))
    try:
        cf.congelar(an); ok("10d recálculo sem cobertura registrada: recusa", False)
    except cf.CongelamentoRecusadoError as e:
        ok("10d recálculo sem cobertura registrada: recusa", "não registrada" in str(e))
    # recálculo de versão anterior (sem sha256_verificado ou com outro) não vale
    ma.update(cobertura="total"); ma.pop("sha256_verificado"); (d / "antigo.json").write_text(json.dumps(ma, ensure_ascii=False, indent=2))
    try:
        cf.congelar(an); ok("10e recálculo sem sha256 da versão verificada: recusa", False)
    except cf.CongelamentoRecusadoError as e:
        ok("10e recálculo sem sha256 da versão verificada: recusa", "recalcular de novo" in str(e))
# 11) lote 110: via integridade_e_procedencia — só data/raw/; trava para data/processed, data/paineis e docs
with tempfile.TemporaryDirectory() as d:
    raiz = Path(d); (raiz / ".git").mkdir()
    (raiz / "scripts" / "download").mkdir(parents=True); (raiz / "scripts" / "download" / "baixa.py").write_text("# baixa\n")
    CORPO = "id,data,v\n1,2020-01-01,5\n2,2020-01-02,6\n3,2020-01-03,7\n"
    def bruto(rel, corpo=CORPO, **mudar):
        p = raiz / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(corpo, encoding="utf-8")
        m = {"arquivo": p.name, "data_acesso": "2026-11-02T16:41:34+00:00", "sha256": cf.sha256(p), "n_linhas": corpo.count("\n") - 1,
             "endereco_consultado": "https://exemplo.invalid/servico", "parametros": {"cod": "1"},
             "periodo": {"inicio": "2020-01-01", "fim": "2020-01-03"}, "script": "scripts/download/baixa.py"}
        for k, v in mudar.items():
            if v is None: m.pop(k, None)
            else: m[k] = v
        p.with_suffix(".json").write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
        return p
    # trava: as três pastas de produto, recusadas explicitamente, com o nome da pasta na mensagem
    for pasta in ("data/processed", "data/paineis", "docs"):
        p = bruto(f"{pasta}/sub/tab.csv")
        try:
            cf.congelar_fonte_bruta(p, raiz=raiz); ok(f"11a via fonte bruta em {pasta}/: recusa", False)
        except cf.CongelamentoRecusadoError as e:
            ok(f"11a via fonte bruta em {pasta}/: recusa explícita", f"está em {pasta}/" in str(e) and "não fonte bruta" in str(e), str(e)[:100])
        ok(f"11a {pasta}/: .json intacto (nada congelado)", "congelado" not in J(p.with_suffix(".json")))
        try:
            cf.avaliar_fonte_bruta(p, J(p.with_suffix(".json")), raiz=raiz); ok(f"11a avaliar em {pasta}/: recusa", False)
        except cf.CongelamentoRecusadoError:
            ok(f"11a avaliar em {pasta}/: recusa também", True)
    # fora de data/raw/ (outra pasta qualquer) e link simbólico de data/raw/ para data/processed/
    p = bruto("data/geoportal/tab.csv")
    try:
        cf.congelar_fonte_bruta(p, raiz=raiz); ok("11b fora de data/raw/: recusa", False)
    except cf.CongelamentoRecusadoError as e:
        ok("11b fora de data/raw/: recusa", "não está em data/raw/" in str(e))
    alvo = bruto("data/processed/link_alvo.csv"); lk = raiz / "data" / "raw" / "link.csv"; lk.parent.mkdir(parents=True, exist_ok=True)
    lk.symlink_to(alvo); lk.with_suffix(".json").write_text(alvo.with_suffix(".json").read_text())
    try:
        cf.congelar_fonte_bruta(lk, raiz=raiz); ok("11b link em data/raw/ apontando para data/processed/: recusa", False)
    except cf.CongelamentoRecusadoError as e:
        ok("11b link em data/raw/ apontando para data/processed/: recusa", "data/processed/" in str(e))
    # produto derivado com .json forjado com a liberação de fonte bruta: congelar() comum recusa
    p = raiz / "data" / "processed" / "deriv.csv"; cf.gravar_produto(p, csv("a\n1\n"), {"script": "teste"})
    m = J(p.with_suffix(".json")); m.update(liberacao=cf.LIBERACAO_FONTE_BRUTA, integridade_e_procedencia={"sha256_conferido": cf.sha256(p)})
    p.with_suffix(".json").write_text(json.dumps(m, ensure_ascii=False, indent=2))
    try:
        cf.congelar(p); ok("11c produto derivado com liberação de fonte bruta forjada: congelar() recusa", False)
    except cf.CongelamentoRecusadoError as e:
        ok("11c produto derivado com liberação de fonte bruta forjada: congelar() recusa", "data/processed/" in str(e), str(e)[:100])
    # caminho feliz em data/raw/, sem forma_gravacao
    p = bruto("data/raw/serie.csv")
    m = cf.congelar_fonte_bruta(p, raiz=raiz, esperado={"sha256": cf.sha256(p), "data_acesso": "2026-11-02T16:41:34+00:00",
                                                        "inicio": "2020-01-01", "fim": "2020-01-03", "n_linhas": 3}, data="2026-11-28")
    r = m[cf.LIBERACAO_FONTE_BRUTA]
    ok("11d fonte bruta completa em data/raw/: congela sem forma_gravacao", m["congelado"] is True and m["liberacao"] == cf.LIBERACAO_FONTE_BRUTA
       and "forma_gravacao" not in m and m["sha256_congelado"] == cf.sha256(p))
    ok("11d registra script que gravou, origem, intervalo conferido e linhas contadas",
       r["script_download"] == m["script_download"] == "scripts/download/baixa.py" and "gravado_por" in r and r["origem"]["parametros"] == {"cod": "1"}
       and r["intervalo"]["conferido_no_arquivo"] and r["n_linhas"]["contado"] == 3)
    ok("11d congelar de novo, mesmo arquivo: idempotente", cf.congelar_fonte_bruta(p, raiz=raiz)["congelado_em"] == "2026-11-28")
    p.write_text(CORPO + "4,2020-01-04,8\n")
    try:
        cf.congelar_fonte_bruta(p, raiz=raiz); ok("11e congelado e arquivo mudou: recusa", False)
    except cf.CongelamentoRecusadoError as e:
        ok("11e congelado e arquivo mudou: recusa", "sha256" in str(e))
    # cada exigência que falta recusa, dizendo qual
    casos = {"sha256 ausente": ({"sha256": None}, "sha256 não registrado"),
             "sha256 divergente": ({"sha256": "0" * 64}, "diferente do arquivo"),
             "acesso ausente": ({"data_acesso": None}, "data de acesso não registrada"),
             "acesso sem hora": ({"data_acesso": "2026-11-02"}, "sem hora"),
             "sem endpoint": ({"endereco_consultado": None}, "endpoint/URL"),
             "sem parâmetros": ({"parametros": None}, "parâmetros da consulta"),
             "sem intervalo": ({"periodo": None}, "intervalo coberto"),
             "intervalo divergente": ({"periodo": {"inicio": "2019-01-01", "fim": "2020-01-03"}}, "a coluna data vai de"),
             "sem linhas": ({"n_linhas": None}, "número de linhas não registrado"),
             "linhas divergentes": ({"n_linhas": 99}, "o arquivo tem 3"),
             "sem script": ({"script": None}, "script de download não registrado"),
             "script inexistente": ({"script": "scripts/download/nao_existe.py"}, "não existe no repositório")}
    for i, (nome, (mudar, trecho)) in enumerate(casos.items()):
        p = bruto(f"data/raw/falta_{i}.csv", **mudar)
        try:
            cf.congelar_fonte_bruta(p, raiz=raiz); ok(f"11f {nome}: recusa", False)
        except cf.CongelamentoRecusadoError as e:
            ok(f"11f {nome}: recusa", trecho in str(e) and "congelado" not in J(p.with_suffix(".json")), str(e)[-90:])
    p = bruto("data/raw/esperado.csv")
    try:
        cf.congelar_fonte_bruta(p, raiz=raiz, esperado={"sha256": "f" * 64}); ok("11g sha256 esperado divergente: recusa", False)
    except cf.CongelamentoRecusadoError as e:
        ok("11g sha256 esperado divergente: recusa", "esperado sha256" in str(e))
    p = bruto("data/raw/geo.csv", corpo="id,wkt\n1,POINT (0 0)\n", periodo={"inicio": "x", "fim": "y"}, n_linhas=1)
    try:
        cf.congelar_fonte_bruta(p, raiz=raiz); ok("11h fonte bruta com geometria: recusa", False)
    except cf.CongelamentoRecusadoError as e:
        ok("11h fonte bruta com geometria: recusa", "conferência no mapa" in str(e))
    # comparação com download anterior: informativa, não bloqueia mesmo com divergência
    ant = bruto("data/raw/ant.csv", corpo="id,data,v\n1,2020-01-01,5\n2,2020-01-02,0\n9,2019-12-31,1\n")
    atu = bruto("data/raw/atu.csv")
    c = cf.comparar_downloads(atu, ant, ["id", "data"], raiz=raiz)
    ok("11i comparação: em comum, conferem, divergem, novas e só no anterior",
       (c["linhas_em_comum"], c["conferem_por_chave_e_valor"], c["divergem_no_valor"], c["novas_sem_termo_de_comparacao"], c["so_no_anterior"]) == (2, 1, 1, 1, 1), c)
    m = cf.congelar_fonte_bruta(atu, raiz=raiz, comparacao=c)
    ok("11i comparação com divergência não bloqueia e fica como campo informativo",
       m["congelado"] is True and m["comparacao_download_anterior"]["divergem_no_valor"] == 1 and "não condiciona" in m["comparacao_download_anterior"]["natureza"])
    dup = bruto("data/raw/dup.csv", corpo="id,data,v\n1,2020-01-01,5\n1,2020-01-01,6\n")
    try:
        cf.comparar_downloads(atu, dup, ["id"], raiz=raiz); ok("11j chave repetida: erro", False)
    except ValueError as e:
        ok("11j chave repetida na comparação: erro", "chave repetida" in str(e))
    try:
        cf.comparar_downloads(atu, raiz / "data" / "processed" / "deriv.csv", ["a"], raiz=raiz); ok("11j comparar com produto: recusa", False)
    except cf.CongelamentoRecusadoError:
        ok("11j comparar com arquivo de data/processed/: recusa", True)
# 12) lote 122: editar_nota — muda só a nota, preserva o resto, registra a edição, recusa o que não é nota
with tempfile.TemporaryDirectory() as d:
    d = Path(d); jj = d / "prod.json"
    orig = {"produto": "p.csv", "sha256": "abc", "status": "verificado por recálculo", "congelado": True,
            "nota_verificacao": "comparação em /caminho/local/com/usuario/x.csv", "nota_conferencia": "do responsável", "lista": [1, 2]}
    jj.write_text(json.dumps(orig, ensure_ascii=False, indent=1), encoding="utf-8")
    m = cf.editar_nota(jj, "nota_verificacao", "comparação em x.csv (fora do repositório)", motivo="tirar caminho local")
    g = J(jj)
    ok("12 nota trocada", g["nota_verificacao"] == "comparação em x.csv (fora do repositório)")
    ok("12 demais campos intactos", all(g[k] == orig[k] for k in orig if k != "nota_verificacao"))
    ok("12 ordem das chaves preservada", list(g)[:len(orig)] == list(orig))
    ok("12 indentação preservada", jj.read_text(encoding="utf-8").splitlines()[1].startswith(' "'))
    ok("12 histórico sem o texto anterior", len(g["historico_de_notas"]) == 1 and "/caminho/local" not in json.dumps(g["historico_de_notas"]))
    for campo, erro in (("status", ValueError), ("nota_conferencia", ValueError), ("nota_inexistente", KeyError)):
        try:
            cf.editar_nota(jj, campo, "x", motivo="teste"); ok(f"12 recusa {campo}", False)
        except erro:
            ok(f"12 recusa {campo}", True)
    try:
        cf.editar_nota(jj, "nota_verificacao", "y", motivo=" "); ok("12 recusa motivo vazio", False)
    except ValueError:
        ok("12 recusa motivo vazio", True)
# 13) lote 129: PNG diferente é descrito (pixels, diferença máxima, caixa), sem mudar o critério
with tempfile.TemporaryDirectory() as d:
    import numpy as np
    from PIL import Image
    d = Path(d); base = np.full((40, 60, 4), 255, dtype=np.uint8)
    def png(arr): return lambda p: Image.fromarray(arr, "RGBA").save(p, format="PNG")
    fig = d / "fig.png"
    cf.gravar_produto(fig, png(base), dict(meta))
    mj = J(d / "fig.json"); mj.update(CONF); (d / "fig.json").write_text(json.dumps(mj), encoding="utf-8")
    um = base.copy(); um[10, 20, 1] = 254; um[12, 25, :3] = 254  # 2 pixels, 1 unidade
    r = cf.gravar_produto(fig, png(um), dict(meta))
    ci = J(d / "fig.json").get("conferencia_invalidada", {})
    ok("13 PNG 1 LSB em 2 pixels: continua 'diferente' (critério inalterado)", r == "diferente", r)
    ok("13 comparação descreve pixels, máximo e caixa",
       "2 de 2400 pixels" in ci.get("comparacao", "") and "[1, 1, 1, 0]" in ci.get("comparacao", "") and "x 20–25, y 10–12" in ci.get("comparacao", ""),
       ci.get("comparacao"))
    c = cf.comparar_figura(fig, list((d / cf.PASTA_ANTERIORES).glob("fig*.png"))[0])
    ok("13 comparar_figura: não idêntico, com diferença em pixels",
       c["identico"] is False and c["diferenca_png"]["pixels_diferentes"] == 2 and c["diferenca_png"]["diferenca_maxima_por_canal"] == [1, 1, 1, 0], c)
    outro = d / "outro.png"; png(np.full((41, 60, 4), 255, dtype=np.uint8))(outro)
    dif = cf.diferenca_png(outro, fig)
    ok("13 tamanho diferente é registrado como tal", dif["mesmo_tamanho"] is False and "tamanho diferente" in cf.descrever_diferenca_png(dif), dif)
    igual = d / "igual.png"; png(um)(igual)
    ok("13 comparar_figura idêntica: sem campo de diferença", cf.comparar_figura(igual, fig)["identico"] and "diferenca_png" not in cf.comparar_figura(igual, fig))
# 14) lote 130: tolerância de antisserrilhado só no PNG de figura regerada (comparar_figura); PDF exato
with tempfile.TemporaryDirectory() as d:
    import numpy as np
    from PIL import Image
    d = Path(d); livro = np.full((60, 80, 4), 255, dtype=np.uint8); livro[20:40, 10:70, :3] = 180
    def png(nome, arr):
        p = d / nome; Image.fromarray(arr, "RGBA").save(p, format="PNG"); return p
    def mudar(pontos, dv=1, base=livro):
        a = base.copy()
        for (y, x) in pontos: a[y, x, 1] = a[y, x, 1] - dv if a[y, x, 1] >= dv else a[y, x, 1] + dv
        return a
    ref = png("ref.png", livro)
    # os dois estados conhecidos da 2.3: o do livro (idêntico) e o desvio de 2 pixels de 1 unidade
    c0 = cf.comparar_figura(png("estado_livro.png", livro.copy()), ref)
    ok("14 2.3 estado do livro: aprovado por sha256", c0["aprovado"] and c0["criterio"] == "sha256 idêntico" and "tolerado" not in c0, c0["criterio"])
    c1 = cf.comparar_figura(png("estado_desvio.png", mudar([(39, 25), (40, 30)])), ref)
    ok("14 2.3 desvio de 2 pixels: aprovado por tolerância", c1["aprovado"] and c1["criterio"].startswith("tolerância"), c1["criterio"])
    ok("14 tolerância registrada: pixels, máximo e caixa", c1["tolerado"] == {"pixels_diferentes": 2, "diferenca_maxima_por_canal": [0, 1, 0, 0],
                                                                                "caixa_envolvente": [25, 39, 30, 40]}, c1.get("tolerado"))
    c2 = cf.comparar_figura(ref, png("estado_desvio_inverso.png", mudar([(39, 25), (40, 30)])))
    ok("14 2.3 no sentido inverso (livro contra desvio): aprovado", c2["aprovado"] and "tolerado" in c2)
    c3 = cf.comparar_figura(png("terceiro_estado.png", mudar([(20 + i, 10 + 3 * i) for i in range(17)])), ref)
    ok("14 terceiro estado do lote 129 (17 pixels de 1): REPROVADO", not c3["aprovado"] and "17 pixels" in c3["criterio"], c3["criterio"])
    c4 = cf.comparar_figura(png("cinco.png", mudar([(5, 5), (5, 6), (5, 7), (5, 8), (5, 9)])), ref)
    ok("14 5 pixels de 1 unidade: reprovado (passa de N)", not c4["aprovado"] and "acima de 4" in c4["criterio"], c4["criterio"])
    c5 = cf.comparar_figura(png("um_de_dois.png", mudar([(30, 30)], dv=2)), ref)
    ok("14 1 pixel de 2 unidades: reprovado (passa da diferença)", not c5["aprovado"] and "diferença máxima 2" in c5["criterio"], c5["criterio"])
    c6 = cf.comparar_figura(png("tamanho.png", np.full((61, 80, 4), 255, dtype=np.uint8)), ref)
    ok("14 tamanho diferente: reprovado", not c6["aprovado"] and "tamanho" in c6["criterio"], c6["criterio"])
    ok("14 reprovado também traz a diferença medida", "diferenca_png" in c3 and c3["diferenca_png"]["pixels_diferentes"] == 17)
    pa, pb = d / "a.pdf", d / "b.pdf"; pa.write_bytes(b"%PDF-1.4\n1\n"); pb.write_bytes(b"%PDF-1.4\n2\n")
    c7 = cf.comparar_figura(pa, pb)
    ok("14 PDF diferente em 1 byte: reprovado (sem tolerância)", not c7["aprovado"] and "sem tolerância" in c7["criterio"], c7["criterio"])
    ok("14 PDF idêntico: aprovado", cf.comparar_figura(pa, pa)["aprovado"])
    # produto de dado continua exato: PNG de 2 pixels de 1 unidade via gravar_produto é 'diferente'
    prod = d / "prod.png"
    cf.gravar_produto(prod, lambda p: Image.fromarray(livro, "RGBA").save(p, format="PNG"), dict(meta))
    mj = J(d / "prod.json"); mj.update(CONF); (d / "prod.json").write_text(json.dumps(mj), encoding="utf-8")
    r = cf.gravar_produto(prod, lambda p: Image.fromarray(mudar([(39, 25), (40, 30)]), "RGBA").save(p, format="PNG"), dict(meta))
    ok("14 produto de dado (gravar_produto): sem tolerância, 'diferente'", r == "diferente", r)
falhas = [n for n, c, _ in R if not c]
print(f"\n{len(R) - len(falhas)}/{len(R)} verificações ok" + (f"; falhas: {falhas}" if falhas else ""))
sys.exit(1 if falhas else 0)
