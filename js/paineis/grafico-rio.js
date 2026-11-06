/* Gráficos do rio (rodada A10): nível e vazão, média diária da telemetria da ANA nos últimos 12 meses até o
   último dia completo, lidos do produto rio_ana-<estação>_telemetria-recente_diario. Usado nas telas de cheia
   e saúde e de clima (o mesmo componente nas duas).

   O que cada gráfico mostra:
   - linha da média diária (o dia parcial da última leitura fica fora; aparece só na nota, como última leitura);
   - faixa sombreada "provisório" nos dias depois de fim_serie_ana (fim da série histórica publicada pela ANA);
   - no nível, linhas tracejadas de referência nas cotas das manchas do SGB (inundacao_sgb_cotas) que cabem na
     faixa do eixo; as de cima viram nota. São referências das manchas, não limites;
   - rótulo do último ponto com unidade e data, e a maior leitura do período (leitura de 15 min, com data e hora),
     rotulada com o texto do produto (rotulo_maxima: "maior leitura do período (provisória)");
   - eixo x em meses (abreviação em português e ano), unidade no título do eixo y, legenda comum;
   - dica por cursor, toque e teclado (setas, Home/End) com data, valor, unidade e "provisório".
   Rótulos (último ponto, maior leitura, cotas e faixa) são postos sem sobreposição, dentro da área do gráfico.
   Nenhum número fica neste arquivo: valores, datas, textos e janela vêm do JSON. */
(function(){
  const P = window.Paineis = window.Paineis || {};
  const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'];
  const DIA = 864e5;
  const diaNum = iso => Math.round(Date.parse(String(iso).slice(0, 10) + 'T00:00:00Z') / DIA);
  const dataBR = iso => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ''); return m ? `${m[3]}/${m[2]}/${m[1]}` : (iso || ''); };
  const ddmm = iso => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;
  const dataHora = dh => `${dataBR(dh)} ${String(dh).slice(11, 16)}`.trim();
  P.rioDataBR = dataBR;

  // escala y: passo "redondo" (1, 2, 2,5 ou 5 × 10^n) para ~5 intervalos (eixo justo nos dados), limites múltiplos do passo
  function escalaY(min, max){
    if(max === min){ max += 1; min -= 1; }
    const bruto = (max - min) / 5, mag = Math.pow(10, Math.floor(Math.log10(bruto))), n = bruto / mag;
    const passo = (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * mag;
    const lo = Math.floor(min / passo) * passo, hi = Math.ceil(max / passo) * passo;
    const ticks = [];
    for(let v = lo; v <= hi + passo / 1e6; v += passo) ticks.push(Math.round(v * 1000) / 1000);
    return {lo, hi, ticks};
  }
  const cruza = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
  const areaCruzada = (a, b) => Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));

  // rótulo com fundo da cor do cartão (g.rotulo-final, como os rótulos finais dos outros gráficos)
  function criarRotulo(svg, linhas, cls, cor){
    const g = el('g', {class: 'rotulo-final'}, svg);
    const caixa = el('rect', {fill: cssVar('--surface-card'), opacity: 0.92, rx: 2}, g);
    const textos = linhas.map(l => { const t = el('text', {class: cls, fill: cor}, g); t.textContent = l; return t; });
    return {g, caixa, textos};
  }
  function posicionar(r, x, topo, ancora){
    r.textos.forEach((t, i) => { t.setAttribute('x', x); t.setAttribute('y', topo + 10 + i * 13); t.setAttribute('text-anchor', ancora); });
    const bs = r.textos.map(t => t.getBBox());
    const x0 = Math.min(...bs.map(b => b.x)), y0 = Math.min(...bs.map(b => b.y));
    const x1 = Math.max(...bs.map(b => b.x + b.width)), y1 = Math.max(...bs.map(b => b.y + b.height));
    const caixa = {x: x0 - 2, y: y0 - 1, w: x1 - x0 + 4, h: y1 - y0 + 2};
    r.caixa.setAttribute('x', caixa.x); r.caixa.setAttribute('y', caixa.y);
    r.caixa.setAttribute('width', caixa.w); r.caixa.setAttribute('height', caixa.h);
    return caixa;
  }
  // Põe o rótulo no candidato livre mais próximo do ponto de referência (px, py): candidatos em grade sobre a
  // área do gráfico, ordenados pela distância; obstáculos = rótulos já postos (peso 10), pontos da linha e
  // marcadores (peso 1). Sem candidato livre, fica o de menor sobreposição. Longe do ponto, ganha linha-guia.
  function colocar(svg, r, px, py, area, ocupados, obstaculos, preferidos){
    const m = posicionar(r, 0, 0, 'start');
    const caixaDe = (x, topo, ancora) => ({x: (ancora === 'end' ? x - m.w + 4 : ancora === 'middle' ? x - m.w / 2 + 2 : x) + m.x, y: topo + m.y, w: m.w, h: m.h});
    const cands = (preferidos || []).map(c => [...c, 0]);
    for(let x = area.x + 2; x <= area.x + area.w; x += 8)
      for(let topo = area.y; topo <= area.y + area.h; topo += 5) cands.push([x, topo, 'start', 0]);
    // distância do ponto até a borda mais próxima da caixa
    cands.forEach(c => { const b = caixaDe(c[0], c[1], c[2]); c[3] = Math.hypot(Math.max(b.x - px, 0, px - b.x - b.w), Math.max(b.y - py, 0, py - b.y - b.h)); });
    // custo = sobreposição com rótulos (×10, praticamente proibida) + linha de dados coberta (×3) + distância do ponto
    let melhor = null;
    for(const [x, topo, ancora, dist] of cands){
      const b = caixaDe(x, topo, ancora);
      if(b.x < area.x - 0.5 || b.x + b.w > area.x + area.w + 0.5 || b.y < area.y - 0.5 || b.y + b.h > area.y + area.h + 0.5) continue;
      let custo = Math.max(0, dist);
      for(const o of ocupados) custo += 1000 * areaCruzada(b, o);
      for(const o of obstaculos) if(cruza(b, o)) custo += 3 * areaCruzada(b, o);
      if(!melhor || custo < melhor.custo) melhor = {x, topo, ancora, custo};
    }
    const c = posicionar(r, melhor.x, melhor.topo, melhor.ancora);
    ocupados.push(c);
    // linha-guia do ponto até a borda mais próxima do rótulo, se o rótulo ficou longe
    const gx = Math.max(c.x, Math.min(c.x + c.w, px)), gy = Math.max(c.y, Math.min(c.y + c.h, py));
    if(Math.hypot(gx - px, gy - py) > 14)
      svg.insertBefore(el('line', {x1: px, y1: py, x2: gx, y2: gy, stroke: cssVar('--ink-secondary'), 'stroke-width': 1, opacity: 0.7, class: 'linha-guia'}), r.g);
    return c;
  }

  // candidatos na ordem dada (sem grade): o primeiro livre, ou o de menor sobreposição
  function colocarFixo(r, cands, area, ocupados, obstaculos){
    const m = posicionar(r, 0, 0, 'start');
    let melhor = null;
    for(const [x, topo] of cands){
      const b = {x: x + m.x, y: topo + m.y, w: m.w, h: m.h};
      if(b.x + b.w > area.x + area.w + 0.5 || b.y < area.y - 0.5 || b.y + b.h > area.y + area.h + 0.5) continue;
      let sobra = 0;
      for(const o of ocupados) sobra += 10 * areaCruzada(b, o);
      for(const o of obstaculos) if(cruza(b, o)) sobra += areaCruzada(b, o);
      if(!melhor || sobra < melhor.sobra) melhor = {x, topo, sobra};
      if(sobra === 0) break;
    }
    if(!melhor) melhor = {x: cands[0][0], topo: cands[0][1]};
    ocupados.push(posicionar(r, melhor.x, melhor.topo, 'start'));
  }

  function renderGraficoRio(containerId, tooltipId, o){
    exigirFonte([o.nome], containerId);
    const container = document.getElementById(containerId);
    const tooltip = document.getElementById(tooltipId);
    const width = container.clientWidth || 320, height = width < 500 ? (o.alturaCelular || 330) : (o.height || 250);
    const padL = 50, padR = 12, padT = 22, padB = 24;
    const innerW = width - padL - padR, innerH = height - padT - padB;
    const pts = o.pontos;
    const xs = pts.map(p => diaNum(p.dia));
    const minX = xs[0], maxX = xs[xs.length - 1];
    const fmt = v => `${(o.fmt || fmtInt)(v)} ${o.unidade}`;
    const maior = o.maior && diaNum(o.maior.dia) >= minX && diaNum(o.maior.dia) <= maxX ? o.maior : null;
    const ys = pts.map(p => p.y).concat(maior ? [maior.y] : []);
    const {lo, hi, ticks} = escalaY(Math.min(...ys), Math.max(...ys));
    const xAt = d => maxX === minX ? padL + innerW / 2 : padL + innerW * (d - minX) / (maxX - minX);
    const yAt = v => padT + innerH - innerH * (v - lo) / (hi - lo);
    const area = {x: padL, y: padT, w: innerW, h: innerH};

    container.innerHTML = '';
    const svg = el('svg', {viewBox: `0 0 ${width} ${height}`, width: '100%', height, class: 'chart-svg grafico-rio', tabindex: 0, role: 'img',
      'aria-label': `${o.titulo}: ${o.rotulo}, ${dataBR(pts[0].dia)} a ${dataBR(pts[pts.length - 1].dia)}. Setas do teclado percorrem os dias.`}, container);

    // eixo y: grade, valores e título com a unidade
    ticks.forEach(v => {
      el('line', {x1: padL, x2: padL + innerW, y1: yAt(v), y2: yAt(v), class: 'gridline'}, svg);
      const t = el('text', {x: padL - 7, y: yAt(v) + 3.5, class: 'axis-label', 'text-anchor': 'end'}, svg);
      t.textContent = (o.fmt || fmtInt)(v);
    });
    el('line', {x1: padL, x2: padL + innerW, y1: padT + innerH, y2: padT + innerH, class: 'baseline'}, svg);
    const tituloEixo = el('text', {x: 2, y: 11, class: 'axis-title', 'text-anchor': 'start'}, svg);
    tituloEixo.textContent = o.eixo;

    // eixo x: início de cada mês; passo de 1, 2, 3, 4 ou 6 meses, o menor que deixa ≥ 10 px entre os rótulos.
    // Ano escrito no primeiro rótulo e quando o ano muda ("nov 2025 · dez · jan 2026").
    const meses = [];
    for(let d = new Date(minX * DIA); ; ){
      const m = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + (d.getUTCDate() === 1 ? 0 : 1), 1);
      const n = Math.round(m / DIA);
      if(n > maxX) break;
      meses.push(n);
      d = new Date(Date.UTC(new Date(m).getUTCFullYear(), new Date(m).getUTCMonth() + 1, 1));
      if(meses.length > 40) break;
    }
    const medidor = el('text', {x: 0, y: -100, class: 'axis-label'}, svg);
    const largura = s => { medidor.textContent = s; return medidor.getComputedTextLength() || s.length * 6.5; };
    const rotulosMes = passo => {
      let anoAnt = null;
      return meses.filter((_, i) => i % passo === 0).map(n => {
        const d = new Date(n * DIA), ano = d.getUTCFullYear();
        const txt = ano !== anoAnt ? `${MESES[d.getUTCMonth()]} ${ano}` : MESES[d.getUTCMonth()];
        anoAnt = ano;
        const w = largura(txt), x = Math.max(padL + w / 2, Math.min(padL + innerW - w / 2, xAt(n)));
        return {n, txt, x, w};
      });
    };
    let escolhidos = [];
    for(const passo of [1, 2, 3, 4, 6, 12]){
      escolhidos = rotulosMes(passo);
      if(escolhidos.every((r, i) => i === 0 || r.x - r.w / 2 - (escolhidos[i - 1].x + escolhidos[i - 1].w / 2) >= 10)) break;
    }
    medidor.remove();
    escolhidos.forEach(r => {
      el('line', {x1: xAt(r.n), x2: xAt(r.n), y1: padT + innerH, y2: padT + innerH + 4, class: 'baseline'}, svg);
      const t = el('text', {x: r.x, y: height - 6, class: 'axis-label', 'text-anchor': 'middle'}, svg);
      t.textContent = r.txt;
    });

    // faixa provisória: dias depois do fim da série histórica da ANA
    const ocupados = [];
    let faixa = null;
    if(o.provisorioApos){
      const d0 = diaNum(o.provisorioApos) + 1;
      if(d0 <= maxX){
        const a = Math.max(padL, d0 > minX ? (xAt(d0) + xAt(d0 - 1)) / 2 : padL), b = padL + innerW;
        el('rect', {x: a, y: padT, width: b - a, height: innerH, fill: cssVar('--series-context'), opacity: 0.22, class: 'trecho'}, svg);
        faixa = {a, b};
      }
    }
    // linhas de referência (cotas das manchas do SGB) que cabem na faixa do eixo
    const refs = (o.referencias || []).filter(r => r.valor >= lo && r.valor <= hi);
    refs.forEach(r => el('line', {x1: padL, x2: padL + innerW, y1: yAt(r.valor), y2: yAt(r.valor), class: 'linha-referencia',
      stroke: cssVar('--ink-secondary'), 'stroke-width': 1, 'stroke-dasharray': '5 4'}, svg));

    // linha da média diária; dia sem leitura interrompe a linha (não liga dias distantes)
    let d = '';
    pts.forEach((p, i) => { d += `${i > 0 && xs[i] - xs[i - 1] <= 1 ? 'L' : 'M'}${xAt(xs[i]).toFixed(1)} ${yAt(p.y).toFixed(1)} `; });
    el('path', {d: d.trim(), fill: 'none', stroke: o.cor, 'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', class: 'linha-serie'}, svg);
    const ult = pts[pts.length - 1], xu = xAt(maxX), yu = yAt(ult.y);
    el('circle', {cx: xu, cy: yu, r: 4, fill: o.cor, stroke: cssVar('--surface-card'), 'stroke-width': 2}, svg);
    ocupados.push({x: xu - 5, y: yu - 5, w: 10, h: 10});
    let xm = null, ym = null;
    if(maior){
      xm = xAt(diaNum(maior.dia)); ym = yAt(maior.y);
      el('circle', {cx: xm, cy: ym, r: 4, fill: cssVar('--surface-card'), stroke: o.cor, 'stroke-width': 2, class: 'marcador-maior'}, svg);
      ocupados.push({x: xm - 9, y: ym - 9, w: 18, h: 18});
    }

    // rótulos: cotas (junto da própria linha), maior leitura, último ponto e faixa; nenhum cobre a linha de dados
    const cinza = cssVar('--ink-secondary');
    const obst = pts.map((p, i) => ({x: xAt(xs[i]) - 1.5, y: yAt(p.y) - 1.5, w: 3, h: 3}));
    // trecho vertical entre dias seguidos também é obstáculo (a linha sobe e desce muito em poucos dias)
    pts.forEach((p, i) => { if(i && xs[i] - xs[i - 1] <= 1){ const y0 = Math.min(yAt(p.y), yAt(pts[i - 1].y)), y1 = Math.max(yAt(p.y), yAt(pts[i - 1].y));
      obst.push({x: xAt(xs[i - 1]), y: y0, w: Math.max(1.5, xAt(xs[i]) - xAt(xs[i - 1])), h: y1 - y0}); } });
    refs.forEach(ref => {
      const y = yAt(ref.valor), r = criarRotulo(svg, [ref.rotulo], 'ref-label', cinza);
      // a cota fica junto da sua linha: só acima ou abaixo dela, em qualquer x
      const cands = [];
      for(let x = padL + 4; x < padL + innerW; x += 8){ cands.push([x, y - 15, 'start']); cands.push([x, y + 2, 'start']); }
      colocarFixo(r, cands, area, ocupados, obst);
    });
    if(maior){
      const linhas = innerW < 340 ? [...o.rotuloMaior.split(/ (?=\()/), `${fmt(maior.y)} · ${dataHora(maior.dataHora)}`]
                                  : [o.rotuloMaior, `${fmt(maior.y)} · ${dataHora(maior.dataHora)}`];
      const r = criarRotulo(svg, linhas, 'maior-label', cinza);
      colocar(svg, r, xm, ym, area, ocupados, obst, [[xm - 8, ym - 4, 'end'], [xm + 8, ym - 4, 'start']]);
      // zona livre em volta do marcador da maior leitura: o rótulo do último ponto não encosta nele
      ocupados.push({x: xm - 22, y: ym - 22, w: 44, h: 44});
    }
    {
      const r = criarRotulo(svg, [`${fmt(ult.y)} · ${ddmm(ult.dia)}`], 'end-label', cinza);
      colocar(svg, r, xu, yu, area, ocupados, obst, [[xu - 8, yu - 22, 'end'], [xu - 8, yu + 6, 'end']]);
    }
    if(faixa){
      const r = criarRotulo(svg, [o.rotuloProvisorio], 'axis-label trecho-rotulo', cinza);
      const cands = [];
      for(let x = faixa.a + 4; x < faixa.b; x += 8) for(let topo = padT + 1; topo < padT + innerH - 12; topo += 6) cands.push([x, topo, 'start']);
      colocarFixo(r, cands, area, ocupados, obst);
    }

    // legenda: série, faixa provisória e linhas de referência (estas não são série de dados)
    const itens = [{rotulo: o.rotulo, cor: o.cor}];
    if(faixa) itens.push({rotulo: o.legendaProvisoria, cor: cssVar('--series-context'), espessura: 8, opacidade: 0.55});
    if(refs.length) itens.push({rotulo: o.legendaReferencias, cor: cinza, traco: '4 3', espessura: 1.5});
    montarLegenda(container, itens);

    // dica: cursor, toque e teclado
    const hover = el('line', {x1: padL, x2: padL, y1: padT, y2: padT + innerH, class: 'crosshair'}, svg);
    hover.style.opacity = 0;
    const hit = el('rect', {x: padL, y: 0, width: innerW, height, fill: 'transparent', 'data-anos': xs.join(','), 'data-min': minX, 'data-max': maxX}, svg);
    let atual = pts.length - 1;
    function mostrar(i){
      atual = Math.max(0, Math.min(pts.length - 1, i));
      const p = pts[atual], x = xAt(xs[atual]);
      hover.setAttribute('x1', x); hover.setAttribute('x2', x); hover.style.opacity = 1;
      tooltip.innerHTML = `<div class="tt-x">${dataBR(p.dia)}</div><div class="tt-row"><span class="tt-key" style="border-color:${o.cor}"></span><span class="tt-val">${fmt(p.y)}</span><span class="tt-name">${o.nome}</span></div>` +
        (p.provisorio ? `<div class="tt-nota">${o.rotuloProvisorio}</div>` : '');
      tooltip.style.opacity = 1;
      posicionarDica(tooltip, (x / width) * 100);
    }
    function esconder(){ hover.style.opacity = 0; tooltip.style.opacity = 0; }
    const indice = clientX => {
      const rect = svg.getBoundingClientRect();
      const alvo = minX + ((clientX - rect.left) * (width / rect.width) - padL) / innerW * (maxX - minX);
      let k = 0;
      xs.forEach((v, i) => { if(Math.abs(v - alvo) < Math.abs(xs[k] - alvo)) k = i; });
      return k;
    };
    hit.addEventListener('pointermove', e => mostrar(indice(e.clientX)));
    hit.addEventListener('pointerdown', e => mostrar(indice(e.clientX)));
    hit.addEventListener('pointerleave', e => { if(e.pointerType === 'mouse') esconder(); });
    svg.addEventListener('focus', () => mostrar(atual));
    svg.addEventListener('blur', esconder);
    svg.addEventListener('keydown', e => {
      const passo = {ArrowLeft: -1, ArrowRight: 1, ArrowDown: -1, ArrowUp: 1, PageDown: -30, PageUp: 30}[e.key];
      if(passo !== undefined){ mostrar(atual + passo); e.preventDefault(); }
      else if(e.key === 'Home'){ mostrar(0); e.preventDefault(); }
      else if(e.key === 'End'){ mostrar(pts.length - 1); e.preventDefault(); }
      else if(e.key === 'Escape') esconder();
    });
    return {refsAcima: (o.referencias || []).filter(r => r.valor > hi), refsAbaixo: (o.referencias || []).filter(r => r.valor < lo)};
  }
  window.renderGraficoRio = renderGraficoRio;

  /* Preenche os dois cartões do rio e devolve a função que desenha (chamar de novo no resize).
     ids: elementos `titulo-<g>`, `sub-<g>`, `desc-<g>`, `meta-<g>`, `chart-<g>`, `tt-<g>`, `nota-<g>` para g em nivel e vazao.
     cotas: produto inundacao_sgb_cotas (opcional): referências no gráfico de nível. */
  P.graficosRio = function(rio, cotas, cores){
    const m = rio.meta, jan = m.janela_grafico, gr = m.graficos;
    const set = (id, t) => { const e = document.getElementById(id); if(e) e.textContent = t; };
    const pontosDe = campo => rio.dados.filter(r => r.dia >= jan.inicio && r.dia <= jan.fim && r[campo] !== null && r[campo] !== undefined)
      .map(r => ({dia: r.dia, y: r[campo], provisorio: m.provisorio === true && (!m.fim_serie_ana || r.dia > m.fim_serie_ana)}));
    const ultimo = rio.dados[rio.dados.length - 1];
    const parcial = m.dia_parcial && m.dia_parcial.parcial ? m.dia_parcial : null;
    const refsTodas = cotas ? cotas.dados.map(r => ({valor: r.cota_cm, rotulo: `mancha SGB ${fmtInt(r.cota_cm)} cm`})) : [];
    ['nivel', 'vazao'].forEach(g => {
      const t = document.getElementById(`titulo-${g}`);
      if(t){
        t.textContent = gr[g].titulo + ' ';
        const s = document.createElement('span'); s.className = 'rotulo-provisorio'; s.textContent = 'provisório'; t.appendChild(s);
      }
      set(`sub-${g}`, gr[g].subtitulo);
      set(`desc-${g}`, gr[g].descricao);
      set(`meta-${g}`, `${m.fonte_curta} · ${dataBR(jan.inicio)} a ${dataBR(jan.fim)}`);
    });
    const leituraFinal = (campo, un) => parcial
      ? ` Última leitura: ${dataHora(m.ultima_leitura)} · ${P.valor(ultimo[campo], fmtInt)} ${un} (dia parcial, fora da média diária) · provisório.` : '';
    return function desenhar(){
      const res = {};
      ['nivel', 'vazao'].forEach(g => {
        const c = gr[g], mx = m.maxima_periodo || {};
        const maior = g === 'nivel' ? (mx.nivel_cm != null ? {y: mx.nivel_cm, dataHora: mx.nivel_data_hora, dia: mx.nivel_data_hora.slice(0, 10)} : null)
                                    : (mx.vazao_m3s != null ? {y: mx.vazao_m3s, dataHora: mx.vazao_data_hora, dia: mx.vazao_data_hora.slice(0, 10)} : null);
        res[g] = renderGraficoRio(`chart-${g}`, `tt-${g}`, {
          titulo: c.titulo, nome: P.dica(c.serie, m.fonte_curta), rotulo: P.rotulo(rio, c.campo), eixo: c.eixo, unidade: c.unidade,
          cor: cores[g], pontos: pontosDe(c.campo), provisorioApos: m.provisorio === true ? m.fim_serie_ana : null, rotuloProvisorio: 'provisório',
          legendaProvisoria: 'Leitura provisória da telemetria', legendaReferencias: 'Cotas das manchas de inundação do SGB (referência)',
          referencias: g === 'nivel' ? refsTodas : [], maior, rotuloMaior: m.rotulo_maxima,
        });
        const notas = [];
        if(m.provisorio === true && m.fim_serie_ana) notas.push(`Faixa sombreada: leitura provisória da telemetria (dias depois de ${dataBR(m.fim_serie_ana)}, fim da série histórica publicada pela ANA).`);
        if(g === 'nivel' && refsTodas.length){
          notas.push('Linhas tracejadas: cotas das manchas de inundação do SGB, como referência das manchas.');
          if(res[g].refsAcima.length) notas.push(`Há manchas do SGB para cotas acima da maior leitura do período (${res[g].refsAcima.map(r => fmtInt(r.valor)).join(' e ')} cm).`);
        }
        const nota = notas.join(' ') + leituraFinal(g === 'nivel' ? 'nivel_ultimo_cm' : 'vazao_ultima_m3s', c.unidade);
        set(`nota-${g}`, nota.trim());
      });
      return res;
    };
  };
})();
