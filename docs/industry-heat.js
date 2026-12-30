/* The heatmap uses only the verified sidecar for the current ranking date. */
window.DC30Heat = (() => {
  'use strict';
  const { $, date, set, visible, datere } = window.DC30View;
  const dialog = $('heatDialog');
  const pageSize = 12;
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  };
  function button(cls, text, click) {
    const node = el('button', cls, text);
    node.type = 'button';
    node.onclick = click;
    return node;
  }
  function paintTile(node, score) {
    const stops = [[0,255,246,243],[33,255,229,222],[55,255,191,174],
      [70,255,150,130],[85,241,107,91],[86,214,50,46],[100,198,19,31]];
    const i = stops.findIndex(s => s[0] >= score);
    const a = stops[i-1], b = stops[i];
    const rgb = b.slice(1).map((v,k) => Math.round(a[k+1] + (v-a[k+1])*(score-a[0])/(b[0]-a[0])));
    node.style.setProperty('--heat-bg', 'rgb(' + rgb.join(',') + ')');
    node.style.setProperty('--heat-ink', score >= 86 ? '#fff' : '#35140e');
  }
  function counts(s) {
    return '涨停 ' + s.up + ' 家，其中连板 ' + s.run + ' 家' + (s.pending ? ' · 连板待核 ' + s.pending + ' 家' : '');
  }
  function trend(item) {
    const points = item.points;
    const summary = points.map(p => date(p.day).slice(5) + ' ' + (p.score ?? '缺数据')).join(' · ');
    const wrap = el('div', 'dh-trend');
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox', '0 0 164 46');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', summary);
    const draw = (parent, tag, attrs) => {
      const part = document.createElementNS(svg.namespaceURI,tag);
      Object.entries(attrs).forEach(([k,v]) => part.setAttribute(k,v));
      parent.append(part);
      return part;
    };
    const fill = draw(svg,'linearGradient',{id:'dh-fade',x1:0,y1:0,x2:0,y2:1});
    draw(fill,'stop',{offset:0,'stop-color':'#ff6149','stop-opacity':.38});
    draw(fill,'stop',{offset:1,'stop-color':'#ff6149','stop-opacity':0});
    let last;
    points.forEach(({score}, i) => {
      if (score == null) { last = null; return; }
      const x = 6 + (5 - points.length + i)*38, y = 40 - score*.34;
      if (last) {
        draw(svg,'polygon',{points:[last.x,last.y,x,y,x,46,last.x,46].join(' '),fill:'url(#dh-fade)'});
        draw(svg,'line',{x1:last.x,y1:last.y,x2:x,y2:y,stroke:'#e32117','stroke-width':1.8});
      }
      draw(svg,'circle',{cx:x,cy:y,r:i===points.length-1?3.5:2,fill:'#e32117'});
      last = {x,y};
    });
    wrap.title = summary;
    wrap.append(svg, el('span','',points.length < 5 || points.some(p=>p.score==null) ? '近 5 日热度 · 有缺口' : '近 5 日热度'));
    return wrap;
  }

  function checkedMarket(heat, ranked) {
    const require = ok => { if (!ok) throw Error('行业热度数据与名单不符'); };
    const blob = v => typeof v === 'string' && /^[a-f0-9]{40}$/.test(v);
    const count = n => Number.isSafeInteger(n) && n >= 0;
    require(blob(heat.source_blob) && Array.isArray(heat.sectors) && heat.sectors.length);
    require(Array.isArray(heat.prior) && heat.prior.length <= 4);
    let previous = '';
    for (const p of heat.prior) {
      require(datere.test(p.D) && previous < p.D && p.D < ranked.D);
      previous = p.D;
      require(p.scores === null ? p.source_blob === null :
        blob(p.source_blob) && typeof p.scores === 'object' && !Array.isArray(p.scores) &&
        Object.values(p.scores).every(n => count(n) && n >= 1 && n <= 100));
    }
    const byCode = new Map(), names = new Set();
    const peak = heat.sectors[0].codes.length;
    const items = heat.sectors.map(({name, codes, run, pending}) => {
      require(typeof name === 'string' && name.trim() && !names.has(name));
      names.add(name);
      require(Array.isArray(codes) && codes.length > 0 && codes.length <= peak &&
        count(run) && count(pending) && run + pending <= codes.length);
      const score = Math.max(1, Math.round(100 * codes.length / peak));
      const points = heat.prior.map(p => ({day:p.D, score:p.scores === null ? null :
        Object.hasOwn(p.scores, name) ? p.scores[name] : 0}));
      points.push({day:ranked.D,score});
      const item = {name, up:codes.length, run, pending, score, points, stocks:[]};
      for (const code of codes) {
        require(/^\d{6}\.(SH|SZ|BJ)$/.test(code) && !byCode.has(code));
        byCode.set(code, item);
      }
      return item;
    });
    // The whole frozen roster, including rows below the collapsed top ten.
    for (const row of ranked.rows.slice().sort((a,b) => a.profit_rank - b.profit_rank)) {
      require(byCode.has(row.code));
      byCode.get(row.code).stocks.push(row);
    }
    return {items, byCode};
  }

  function show(d, items, locate, chosen) {
    set('heatDate', date(d));
    visible('heatContent', !!items.length);
    visible('heatMissing', !items.length);
    dialog.querySelector('details').open = false;
    dialog.showModal();
    dialog.scrollTop = 0;
    if (!items.length) return;
    const total = key => items.reduce((n,item) => n + item[key], 0);
    const pending = total('pending');
    set('heatTotal', total('up'));
    set('heatChain', total('run'));
    set('heatCount', items.length);
    set('heatChainLabel', pending ? '已确认连板' : '其中连板');
    visible('heatPending', !!pending);
    set('heatPending', '另有 ' + pending + ' 家涨停股的连板次数待核验。');
    const listed = items.filter(s => s.stocks.length);
    let selected = chosen || items[0], inside = !!chosen, page = 0;
    const grid = $('heatGrid'), detail = $('heatDetails');
    function select(item) {
      selected = item;
      for (const tile of grid.children) {
        tile.setAttribute('aria-pressed', String(tile.dataset.industry === item.name));
      }
      const desc = el('div','dh-desc');
      const current = el('strong','',item.name);
      const score = el('span','dh-points','热度 ');
      score.append(el('b','',item.score), ' 分');
      current.append(score);
      desc.append(current, el('span','',counts(item)));
      const stocks = el('div','dh-stocks');
      stocks.append(el('span','',item.stocks.length ? '首板榜内 ' + item.stocks.length + ' 只' : '该行业暂无首板上榜股'));
      const names = el('div','dh-names');
      for (const s of item.stocks) {
        const name = el('div','',s.name);
        name.append(el('small','',s.code), el('b','','盈'+s.profit_rank), el('b','dh-promo','晋'+s.promotion_rank));
        names.append(name);
      }
      stocks.append(names);
      detail.replaceChildren(desc, trend(item), stocks);
      if (item.stocks.length) {
        detail.append(button('dh-goto', '查看名单 →', () => {
          dialog.close();
          locate(item.name);
        }));
      }
    }
    function change(filter, index) {
      inside = filter;
      const pool = inside ? listed : items;
      page = index ?? Math.floor(Math.max(0, pool.indexOf(selected)) / pageSize);
      const shown = pool.slice(page * pageSize, (page + 1) * pageSize);
      $('heatAll').setAttribute('aria-pressed', String(!inside));
      $('heatListed').setAttribute('aria-pressed', String(inside));
      set('heatHint', inside ? '榜内 ' + pool.length + ' 个行业' : '点击行业查看明细');
      visible('heatPages', pool.length > pageSize);
      $('heatPrev').disabled = !page;
      $('heatNext').disabled = (page + 1) * pageSize >= pool.length;
      set('heatPage', (page+1) + '/' + Math.ceil(pool.length / pageSize));
      grid.replaceChildren();
      detail.replaceChildren();
      if (!shown.length) {
        grid.append(el('span','dh-empty','当日暂无匹配的榜内行业'));
        return;
      }
      for (const item of shown) {
        const tile = button('dc-heat-tile',null,()=>select(item));
        tile.dataset.industry = item.name;
        tile.title = item.name + ' · ' + counts(item) + ' · 热度 ' + item.score + ' 分';
        tile.setAttribute('aria-label',tile.title);
        const count = el('span','dh-up');
        count.append(el('b','',item.up), ' 家');
        tile.append(el('strong','',item.name), count);
        paintTile(tile,item.score);
        grid.append(tile);
      }
      select(shown.includes(selected) ? selected : shown[0]);
    }
    $('heatAll').onclick = () => change(false);
    $('heatListed').onclick = () => change(true);
    $('heatPrev').onclick = () => change(inside, page-1);
    $('heatNext').onclick = () => change(inside, page+1);
    change(inside);
  }

  $('heatClose').onclick = () => dialog.close();
  dialog.onclick = e => {
    const r = dialog.getBoundingClientRect();
    if (e.target === dialog && (e.clientX < r.left || e.clientX > r.right ||
        e.clientY < r.top || e.clientY > r.bottom)) dialog.close();
  };
  function reset() {
    if (dialog.open) dialog.close();
    $('heatOpen').disabled = true;
    $('heatOpen').onclick = null;
    $('heatOpen').title = '';
    $('heatGrid').replaceChildren();
    $('heatDetails').replaceChildren();
  }
  function attach(heat, ranked, locate) {
    let market;
    try {
      if (heat) market = checkedMarket(heat, ranked);
    } catch (error) {
      console.warn('行业热度待核验', error);
    }
    const open = item => show(ranked.D, market?.items || [], locate, item);
    $('heatOpen').disabled = false;
    $('heatOpen').title = market ? '查看全市场行业热度' : '当日涨停池待核验';
    $('heatOpen').onclick = () => open();
    if (!market) return null;
    return {
      item: code => market.byCode.get(code),
      chip(code) {
        const item = market.byCode.get(code);
        const chip = button('dc-heat-badge',null,()=>open(item));
        const score = el('b','dc-heat-score',item.score);
        score.style.setProperty('--heat-score',item.score);
        chip.append(score,' ',el('span','dc-heat-name',item.name));
        chip.dataset.industry = item.name;
        chip.title = item.name + ' · 热度 ' + item.score + ' 分 · ' + counts(item);
        chip.setAttribute('aria-label',chip.title + '，查看行业热力图');
        chip.setAttribute('aria-haspopup','dialog');
        return chip;
      }
    };
  }
  return {reset, attach};
})();
