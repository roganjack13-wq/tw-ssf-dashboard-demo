/* 群益看盤工具：股期看盤（客戶版，只看盤、沒有下單） */
(function () {
  'use strict';
  var LC = window.LightweightCharts;
  var $ = function (s) { return document.querySelector(s); };
  var $$ = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };
  var TYPE_COLOR = { ex: '#ffa940', meeting: '#b48cff', disposal: '#ff4d4f', margin: '#ffd84d', news: '#38d6ff' };
  var TYPE_NAME = { ex: '除權息', meeting: '股東會', disposal: '處置', margin: '停券', news: '新聞' };

  function ls(k, v) {
    try { if (v === undefined) return JSON.parse(localStorage.getItem('ssf_' + k)); localStorage.setItem('ssf_' + k, JSON.stringify(v)); }
    catch (e) { return null; }
  }
  var S = {
    mode: ls('mode') || 'fut', view: 'list', rows: [], sort: ls('sort') || { key: 'sid', dir: 1 },
    fut: null, res: ls('res') || 'D', detail: null, bars: [], news: [], cal: [], tab: 'news'
  };

  // ------------------------------------------------------------ 工具
  function api(path, body) {
    return fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Token': window.TOKEN }, body: JSON.stringify(body || {}) })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status)); return j; }); });
  }
  function nightTag(r) {
  // 清單成交價旁：夜盤時段才有
  if (r.night) {
    var ch = r.night.last && r.last ? r.night.last - r.last : null;
    return ' <span class="night-tag ' + cls(ch) + '" title="群益夜盤價，對比日盤收盤">夜 ' + fp(r.night.last) + (ch == null ? '' : ' ' + sign(ch, fp(ch))) + '</span>';
  }
  return r.night_tag ? ' <span class="night-tag mute">' + esc(r.night_tag) + '</span>' : '';
}
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function fp(x) { return x == null || !isFinite(x) ? '—' : Number(x).toLocaleString('en-US', { maximumFractionDigits: 2 }); }
  function fi(x) { return x == null || !isFinite(x) ? '—' : Math.round(x).toLocaleString('en-US'); }
  function sign(x, s) { return x == null ? '—' : (x > 0 ? '+' : '') + s; }
  function cls(x) { return x > 0 ? 'up' : x < 0 ? 'down' : ''; }
  function money(x) { return x == null ? '—' : (x > 0 ? '+' : '') + fi(x); }
  function todayStr() { var d = new Date(); return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2); }
  function dateOfTime(t) { if (typeof t === 'string') return t; var d = new Date(t * 1000); return d.toISOString().slice(0, 10); }

  // ------------------------------------------------------------ 畫面切換
  function show(view) {
    S.view = view;
    $('#vList').hidden = view !== 'list';
    $('#vDetail').hidden = view !== 'detail';
    $('#backBtn').hidden = view === 'list';
    $('#q').hidden = view !== 'list';
    $('#onlyHigh').parentNode.hidden = view !== 'list';
    if (view === 'list') { if (location.hash) history.replaceState(null, '', location.pathname); loadList(); }
  }
  function setMode(m) {
    S.mode = m; ls('mode', m);
    $$('#modeSeg button').forEach(function (b) { b.classList.toggle('on', b.dataset.mode === m); });
    if (S.view === 'list') loadList();
    if (S.view === 'detail') openDetail(S.fut);
  }

  // ------------------------------------------------------------ 清單
  var COLS = {
    stock: [['sid', '代號', 'l'], ['name', '名稱', 'l'], ['futs', '股期', 'l'], ['last', '成交價'], ['chg', '漲跌'], ['pct', '漲跌幅%'],
      ['vol', '成交量(張)'], ['high', '最高'], ['low', '最低'], ['amp5', '5日均振幅%'], ['amp_pct', '今日振幅%'], ['newhigh', '47日新高']],
    fut: [['fut', '契約', 'l'], ['sid', '代號', 'l'], ['name', '名稱', 'l'], ['ym', '月份'], ['last', '成交價'], ['chg', '漲跌'], ['pct', '漲跌幅%'],
      ['vol', '成交量(口)'], ['high', '最高'], ['low', '最低'], ['amp5', '5日均振幅%'], ['amp_pct', '今日振幅%'], ['newhigh', '47日新高']]
  };
  var listTimer = null;
  function loadList() {
    clearTimeout(listTimer);
    api('/api/list', { mode: S.mode }).then(function (d) {
      S.rows = d.rows; S.listSrc = d;
      renderList();
    }).catch(function (e) { $('#src').innerHTML = '<span class="err">' + esc(e.message) + '</span>'; })
      .then(function () { if (S.view === 'list') listTimer = setTimeout(loadList, 5000); });
  }
  function sortVal(r, k) {
    var v = r[k];
    if (k === 'newhigh') return v ? 1 : 0;
    if (k === 'futs') return (v || []).join(',');
    return v;
  }
  function renderList() {
    var cols = COLS[S.mode], so = S.sort;
    $('#tbl thead').innerHTML = '<tr>' + cols.map(function (c) {
      return '<th class="' + (c[2] || '') + '" data-k="' + c[0] + '">' + c[1] + (so.key === c[0] ? ' <span class="arr">' + (so.dir > 0 ? '▲' : '▼') + '</span>' : '') + '</th>';
    }).join('') + '</tr>';
    var q = $('#q').value.trim().toUpperCase(), only = $('#onlyHigh').checked;
    var wl = S.wl >= 0 && S.watch.lists[S.wl] ? S.watch.lists[S.wl].sids : null;
    $('#wlNote').textContent = wl && !wl.length ? '這個清單還沒有標的：點進個股頁按「☆ 加入自選」' : '';
    var rows = S.rows.filter(function (r) {
      if (wl && wl.indexOf(r.sid) < 0) return false;
      if (only && !r.newhigh) return false;
      return !q || r.sid.indexOf(q) >= 0 || r.fut.indexOf(q) >= 0 || r.name.toUpperCase().indexOf(q) >= 0;
    });
    rows.sort(function (a, b) {
      var x = sortVal(a, so.key), y = sortVal(b, so.key);
      if (x == null && y == null) return 0; if (x == null) return 1; if (y == null) return -1;
      if (typeof x === 'string') return so.dir * x.localeCompare(y, 'zh-Hant');
      return so.dir * (x - y);
    });
    $('#tbl tbody').innerHTML = rows.map(function (r) {
      var c = cls(r.chg);
      var tds = cols.map(function (col) {
        var k = col[0], v = r[k];
        if (k === 'name') return '<td class="l">' + esc(v) + (r.small ? '<span class="small-tag">小型</span>' : '') + (r.etf ? '<span class="small-tag">ETF</span>' : '') + '</td>';
        if (k === 'sid' || k === 'fut') return '<td class="l num">' + esc(v) + '</td>';
        if (k === 'futs') return '<td class="l num mute">' + esc((v || []).join(' ')) + '</td>';
        if (k === 'ym') return '<td class="num mute">' + esc(v ? v.slice(2, 4) + '/' + v.slice(4) : '') + '</td>';
        if (k === 'last') return '<td class="num ' + c + '">' + fp(v) + (r.delay ? ' <span class="delay" title="' + esc(r.delay) + '">延遲</span>' : '') + nightTag(r) + '</td>';
        if (k === 'chg') return '<td class="num ' + c + '">' + sign(v, fp(v)) + '</td>';
        if (k === 'pct') return '<td class="num ' + c + '">' + sign(v, fp(v) + '%').replace('%%', '%') + '</td>';
        if (k === 'vol') return '<td class="num">' + fi(v) + '</td>';
        if (k === 'amp5' && !r.has_k) return '<td class="num mute">—</td>';
        if (k === 'amp5') return '<td class="num" title="平均 ' + fp(r.amp5_pts) + ' 元">' + fp(v) + '</td>';
        if (k === 'amp_pct') return v == null ? '<td class="num mute">—</td>' :
          '<td class="num ' + (r.amp_used >= 100 ? 'up' : '') + '" title="今日振幅（最高−最低）÷昨收；已走 5 日平均振幅的 ' + fp(r.amp_used) + '%；' + (r.amp_left > 0 ? '還差 ' + fp(r.amp_left) + ' 元' : '已超過 ' + fp(-r.amp_left) + ' 元') + '">' + fp(v) + '</td>';
        if (k === 'newhigh') return '<td>' + (!r.has_k ? '<span class="mute" title="還沒有日 K">—</span>' : '') + (v ? '<span class="badge hi" title="前 46 日最高 ' + fp(r.hi46) + '（' + esc(r.hi46_date) + '）">新高</span>' : '') + '</td>';
        return '<td class="num">' + fp(v) + '</td>';
      }).join('');
      return '<tr data-fut="' + esc(r.fut) + '">' + tds + '</tr>';
    }).join('');
    var d = S.listSrc || {};
    var live = S.rows.filter(function (r) { return r.live; }).length;
    $('#src').innerHTML = esc(d.src || '') + '<br>更新 ' + esc(d.time || '') +
      '｜' + rows.length + ' 檔' + (live ? '' : '（今天還沒有盤中資料，顯示最近交易日）');
    renderUpdate(d);
    $('#listNote').textContent = '5 日均振幅＝最近 5 個已收盤交易日的（最高－最低）÷ 前一日收盤 平均；47 日新高＝今天最高價 > 前 46 個交易日最高價（盤前／假日用最近一個交易日判斷）。現股模式的漲跌、量是現股；股期模式是近月契約。';
  }
  function renderUpdate(d) {
    var u = d.update || {}, cov = d.coverage || 0;
    var txt = u.running ? '正在用你的群益帳號抓全部日 K：' + u.done + ' / ' + u.total + '（可以繼續看盤）'
      : cov ? '本機已有 ' + cov + ' 檔日 K' + (u.finished ? '（' + u.finished + ' 更新完成' + (u.failed ? '，' + u.failed + ' 檔失敗' : '') + '）' : '') + '。新高、均振幅欄是用這些日 K 算的。'
      : '新高、5 日均振幅要先有日 K：群益連上後會自動在背景抓（約 540 檔，第一次要幾分鐘）；也可以按右邊「更新全部日 K」。';
    $('#updNote').textContent = txt + (u.msg ? '｜' + u.msg : '');
    $('#updBtn').disabled = !!u.running;
  }
  $('#updBtn').addEventListener('click', function () {
    api('/api/update_all').then(function (u) { renderUpdate({ update: u, coverage: 0 }); }).catch(function (e) { $('#updNote').textContent = e.message; });
  });
  $('#tbl').addEventListener('click', function (e) {
    var th = e.target.closest('th');
    if (th) {
      var k = th.dataset.k;
      S.sort = S.sort.key === k ? { key: k, dir: -S.sort.dir } : { key: k, dir: (k === 'sid' || k === 'fut' || k === 'name') ? 1 : -1 };
      ls('sort', S.sort); renderList(); return;
    }
    var tr = e.target.closest('tr[data-fut]');
    if (tr) openDetail(tr.dataset.fut);
  });
  $('#q').addEventListener('input', renderList);
  $('#onlyHigh').addEventListener('change', renderList);

  // ------------------------------------------------------------ 個股頁
  var detTimer = null, barTimer = null;
  function openDetail(fut) {
    clearTimeout(listTimer);
    S.fut = fut; S.view = 'detail';
    location.hash = fut;
    pushRecent(fut, S.mode);
    show('detail');
    renderQuick();
    S.news = []; S.cal = []; S.detail = null;
    loadDetail(true);
    loadBars();
    loadEvents();
  }
  function loadDetail(first) {
    clearTimeout(detTimer);
    if (S.view !== 'detail') return;
    var fut = S.fut;
    api('/api/detail', { fut: fut, mode: S.mode }).then(function (d) {
      if (fut !== S.fut) return;
      S.detail = d; renderDetail(first);
      if (S.res === 'D' && d.live && S.candle && d.quote && d.quote.last) {
        var q = d.quote, t = todayStr();
        try { S.candle.update({ time: t, open: q.open || q.last, high: q.high || q.last, low: q.low || q.last, close: q.last }); } catch (e) { }
      }
    }).catch(function (e) { $('#dBasis').innerHTML = '<span class="err">' + esc(e.message) + '</span>'; })
      .then(function () { if (S.view === 'detail') detTimer = setTimeout(loadDetail, 5000); });
  }
  function renderDetail(first) {
    var d = S.detail, c = d.contract, q = d.quote || {}, st = d.stats || {};
    $('#dName').textContent = c.name;
    $('#dCode').textContent = c.sid + '｜' + S.fut + (c.small ? '（小型）' : '') + '｜契約乘數 ' + fi(c.mult);
    var last = d.live ? q.last : (S.bars.length ? null : null);
    var ref = q.ref;
    if (!d.live && st.date) { last = null; }
    var showLast = d.live ? q.last : (q.last || q.ref);
    var chg = d.live && q.last && ref ? q.last - ref : null;
    $('#dLast').textContent = fp(showLast);
    $('#dLast').className = 'big num ' + cls(chg);
    $('#dChg').innerHTML = chg == null ? '<span class="mute">' + (d.live ? '尚未成交' : '非盤中') + '</span>' :
      '<span class="' + cls(chg) + '">' + sign(chg, fp(chg)) + '（' + sign(chg, fp(chg / ref * 100)) + '%）</span>';
    $('#dNew').innerHTML = st.newhigh ? '<span class="badge hi">47 日新高</span>' : '';
    $('#dBasis').innerHTML = (d.delay ? '<span class="delay big">⚠ 報價延遲：' + esc(d.delay) + '</span> ' : '') + esc((S.mode === 'fut' ? '股期近月' + (d.fut_quote && d.fut_quote.ym ? ' ' + d.fut_quote.ym.slice(0, 4) + '/' + d.fut_quote.ym.slice(4) : '') : '現股') + '｜' + (d.src || ''));
    var rs = d.rs_diff || {};
    function rsChip(k, label) {
      var x = rs[k];
      if (!x) return '';
      return '<div class="chip"><label>' + label + '（個股 − 大盤）</label><b class="' + cls(x.diff) + '">' + sign(x.diff, fp(x.diff)) + ' 點</b>' +
        '<div class="note">' + sign(x.stock, fp(x.stock)) + '% vs ' + sign(x.index, fp(x.index)) + '%</div></div>';
    }
    function ampChips(a, live) {
      if (!a || a.used == null) return '';
      var day = '今日';
      var over = a.left_pts <= 0;
      return '<div class="chip"><label>' + day + '振幅（最高 − 最低）</label><b>' + fp(a.today_pct) + '%</b>' +
          '<div class="note">' + fp(a.today_pts) + ' 元；已走平均振幅的 <b class="' + (over ? 'up' : '') + '">' + fp(a.used) + '%</b></div></div>' +
        '<div class="chip"><label>對比' + (live ? '' : '前') + ' 5 日平均振幅（' + fp(a.avg_pts) + ' 元／' + fp(a.avg_pct) + '%）</label>' +
          '<b class="' + (over ? 'up' : '') + '">' + (over ? '多 ' + fp(-a.left_pct) + '%' : '少 ' + fp(a.left_pct) + '%') + '</b>' +
          '<div class="note">' + (over ? '已超過平均 ' + fp(-a.left_pts) + ' 元' : '還差 ' + fp(a.left_pts) + ' 元達到平均') + '</div></div>';   // 示範版：不顯示「振幅達 5 日平均的位置」
    }
    function nightChip() {
      // 夜盤時段：有夜盤的股期顯示群益夜盤價（對比日盤收盤），沒有夜盤的寫「沒夜盤」
      if (S.mode !== 'fut' || !(d.night || d.night_tag)) return '';
      if (!d.night) return '<div class="chip"><label>夜盤</label><b class="mute">' + esc(d.night_tag) + '</b></div>';
      var dayPx = d.fut_quote && (d.fut_quote.last || d.fut_quote.ref), n = d.night.last;
      var ch = n && dayPx ? n - dayPx : null;
      return '<div class="chip"><label>夜盤價（群益）</label><b class="' + cls(ch) + '">' + fp(n) + '</b>' +
        '<div class="note">' + (ch == null ? '' : '對比日盤收盤 ' + sign(ch, fp(ch)) + '（' + sign(ch, fp(ch / dayPx * 100)) + '%）') + '</div></div>';
    }
    function pairChip() {
      // 股期頁顯示現股股價、現股頁顯示股期近月價；價差＝股期－現股
      var o = S.mode === 'fut' ? d.stock_quote : d.fut_quote, me = S.mode === 'fut' ? d.fut_quote : d.stock_quote;
      if (!o) return '';
      var px = o.last || o.ref, ch = o.last && o.ref ? o.last - o.ref : null;
      var mePx = me && (me.last || me.ref);
      var basis = px && mePx ? (S.mode === 'fut' ? mePx - px : px - mePx) : null;
      return '<div class="chip"><label>' + (S.mode === 'fut' ? '現股股價' : '股期近月價') + '</label><b class="' + cls(ch) + '">' + fp(px) + '</b>' +
        '<div class="note">' + (ch == null ? '' : sign(ch, fp(ch)) + '（' + sign(ch, fp(ch / o.ref * 100)) + '%）') +
        (basis == null ? '' : '；價差（股期－現股）' + sign(basis, fp(basis))) + '</div></div>';
    }
    $('#dChips').innerHTML =
      pairChip() + nightChip() +
      '<div class="chip"><label>' + (d.live ? '當日最高' : '最高（' + esc(st.date || '') + '）') + '</label><b>' + fp(st.high) + '</b></div>' +
      '<div class="chip"><label>' + (d.live ? '當日最低' : '最低（' + esc(st.date || '') + '）') + '</label><b>' + fp(st.low) + '</b></div>' +
      '<div class="chip"><label>5 日平均振幅</label><b>' + fp(st.amp5) + '%</b><div class="note">平均 ' + fp(st.amp5_pts) + ' 元</div></div>' +
      ampChips(st.amp_today, d.live) +
      '<div class="chip"><label>47 日新高</label><b class="' + (st.newhigh ? 'up' : '') + '">' + (st.enough === false ? '資料不足' : st.newhigh ? '是' : '否') + '</b>' +
      '<div class="note">前 46 日最高 ' + fp(st.hi46) + '（' + esc((st.hi46_date || '').slice(5)) + '）</div></div>' +
      rsChip('1', '今日') + rsChip('5', '5 日') + rsChip('20', '20 日');
    if (first) renderQuick();
    drawPriceLines();
  }


  // ------------------------------------------------------------ K 線
  var chart = null;
  function loadBars() {
    clearTimeout(barTimer);
    if (S.view !== 'detail') return;
    var fut = S.fut, res = S.res;
    $$('#resSeg button').forEach(function (b) { b.classList.toggle('on', b.dataset.res === res); });
    api('/api/bars', { fut: fut, mode: S.mode, res: res }).then(function (d) {
      if (fut !== S.fut || res !== S.res) return;
      S.bars = d.bars; S.rs = d.rs;
      $('#barSrc').innerHTML = (d.delayed ? '<span class="delay big">⚠ 延遲：群益未連線，暫用公開資料</span> ' : '') +
        esc((d.src || '') + (d.bars.length ? '' : '｜沒有資料') + (d.rs_src ? '｜大盤：' + d.rs_src : ''));
      $('#maChk').parentNode.hidden = res === '1';
      drawChart();
    }).catch(function (e) { $('#barSrc').innerHTML = '<span class="err">' + esc(e.message) + '</span>'; })
      .then(function () { if (S.view === 'detail') barTimer = setTimeout(loadBars, res === 'D' ? 60000 : 30000); });
  }
  function sma(bars, n) {
    var out = [], sum = 0;
    for (var i = 0; i < bars.length; i++) {
      sum += bars[i].c; if (i >= n) sum -= bars[i - n].c;
      if (i >= n - 1) out.push({ time: bars[i].time, value: +(sum / n).toFixed(2) });
    }
    return out;
  }
  function tf(t) {
    if (typeof t === 'string') return t;
    if (typeof t === 'object' && t.year) return t.year + '-' + t.month + '-' + t.day;
    var d = new Date(t * 1000);
    return (d.getUTCMonth() + 1) + '/' + d.getUTCDate() + ' ' + ('0' + d.getUTCHours()).slice(-2) + ':' + ('0' + d.getUTCMinutes()).slice(-2);
  }
  function drawChart() {
    var el = $('#chart');
    if (chart) { chart.remove(); chart = null; }
    var intraday = S.res !== 'D';
    var allBars = S.bars, bars = S.bars;
    if (S.res === '1' && allBars.length) {     // 走勢圖只畫今天（均線用前幾天的資料接著算）
      var lastDay = dateOfTime(allBars[allBars.length - 1].time);
      bars = allBars.filter(function (b) { return dateOfTime(b.time) === lastDay; });
    }
    S.shown = bars;
    chart = LC.createChart(el, {
      autoSize: true,
      layout: { background: { type: 'solid', color: '#0a1222' }, textColor: '#cfe6ff', fontSize: 12, panes: { separatorColor: '#1d3a5c' } },
      grid: { vertLines: { color: '#0f2238' }, horzLines: { color: '#0f2238' } },
      rightPriceScale: { borderColor: '#1d3a5c' },
      timeScale: { borderColor: '#1d3a5c', timeVisible: intraday, secondsVisible: false, rightOffset: 4 },
      crosshair: { mode: 0 },
      localization: { locale: 'zh-TW', timeFormatter: tf }
    });
    var data = bars.map(function (b) { return { time: b.time, open: b.o, high: b.h, low: b.l, close: b.c }; });
    // 未來的事件日期：補空白 K 棒，讓標記畫得出來
    if (!intraday) data = data.concat(futureSlots());
    if (S.res === '1') {
      S.candle = chart.addSeries(LC.AreaSeries, { lineColor: '#38d6ff', topColor: 'rgba(56,214,255,.25)', bottomColor: 'rgba(56,214,255,0)', lineWidth: 2 });
      S.candle.setData(bars.map(function (b) { return { time: b.time, value: b.c }; }));
      var ref = S.detail && S.detail.quote && S.detail.quote.ref;
      if (ref) S.candle.createPriceLine({ price: ref, color: '#7d97b6', lineStyle: 2, lineWidth: 1, title: '昨收' });
    } else {
      S.candle = chart.addSeries(LC.CandlestickSeries, {
        upColor: '#ff5277', downColor: '#2ee6a8', borderUpColor: '#ff5277', borderDownColor: '#2ee6a8',
        wickUpColor: '#ff5277', wickDownColor: '#2ee6a8'
      });
      S.candle.setData(data);
    }
    if ($('#maChk').checked && S.res !== '1') {        // 技術分析（日K／5分K）：5／20／60 均線；走勢只畫均價
      [[5, '#ffd84d'], [20, '#b48cff'], [60, '#ffa940']].forEach(function (m) {
        var s = chart.addSeries(LC.LineSeries, { color: m[1], lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
        var t0 = bars.length ? bars[0].time : null;
        s.setData(sma(allBars, m[0]).filter(function (x) { return t0 === null || x.time >= t0; }));
      });
    }
    if (S.res === '1' && bars.length) {
      // 均價線：當日成交量加權平均價（每根用 (高＋低＋收)÷3）
      var day = dateOfTime(bars[bars.length - 1].time), pv = 0, vv = 0, vw = [];
      bars.forEach(function (b) {
        if (dateOfTime(b.time) !== day) return;
        pv += (b.h + b.l + b.c) / 3 * (b.v || 0); vv += b.v || 0;
        if (vv > 0) vw.push({ time: b.time, value: +(pv / vv).toFixed(2) });
      });
      if (vw.length) {
        var vs = chart.addSeries(LC.LineSeries, { color: '#ffffff', lineWidth: 1.5, lineStyle: 0, priceLineVisible: false, lastValueVisible: true, title: '均價', crosshairMarkerVisible: false });
        vs.setData(vw);
      }
    }
    // 事件色帶（掛在隱藏的價格軸）
    S.band = chart.addSeries(LC.HistogramSeries, { priceScaleId: 'ev', priceLineVisible: false, lastValueVisible: false, base: 0 });
    S.band.priceScale().applyOptions({ scaleMargins: { top: 0, bottom: 0 }, visible: false });
    var vol = chart.addSeries(LC.HistogramSeries, { priceFormat: { type: 'volume' }, priceLineVisible: false, lastValueVisible: false }, 1);
    vol.setData(bars.map(function (b) { return { time: b.time, value: b.v || 0, color: b.c >= b.o ? 'rgba(255,82,119,.55)' : 'rgba(46,230,168,.55)' }; }));
    var panes = chart.panes();
    var rsData = (S.rs || []).filter(function (x) { return !bars.length || x.time >= bars[0].time; });
    if ($('#rsChk').checked && rsData.length) {
      var rs = chart.addSeries(LC.LineSeries, { color: '#38d6ff', lineWidth: 1.5, priceLineVisible: false, title: '相對大盤' }, 2);
      rs.setData(rsData);
      rs.createPriceLine({ price: 100, color: '#7d97b6', lineStyle: 2, lineWidth: 1, title: '' });
      panes = chart.panes();
      if (panes[2]) panes[2].setStretchFactor(1.3);
    }
    if (panes[0]) panes[0].setStretchFactor(4);
    if (panes[1]) panes[1].setStretchFactor(1);
    S.markerApi = LC.createSeriesMarkers(S.candle, []);
    S.ampLines = []; drawPriceLines();
    var n = bars.length;
    var extra = intraday ? 2 : Math.max(4, futureSlots().length + 2);   // 有標記未來事件就把右邊留出來
    if (n) chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - (intraday ? (S.res === '1' ? 280 : 270) : 120)), to: n + extra });
    chart.subscribeCrosshairMove(function (p) {
      var lg = $('#legend');
      if (!p || !p.time) { lg.textContent = ''; return; }
      var b = bars.find(function (x) { return x.time === p.time; });
      if (!b) { lg.textContent = tf(p.time); return; }
      lg.innerHTML = tf(p.time) + '　開 ' + fp(b.o) + '　高 ' + fp(b.h) + '　低 ' + fp(b.l) + '　收 <span class="' + cls(b.c - b.o) + '">' + fp(b.c) + '</span>　量 ' + fi(b.v);
    });
    applyMarks();
    drawPriceLines();
  }
  function futureSlots() {
    // 從最後一根往後補到最遠的「已標記未來事件」（最多 90 天，跳過週末）
    var marks = getMarks(), last = S.bars.length ? S.bars[S.bars.length - 1].time : todayStr(), far = last;
    Object.keys(marks).forEach(function (k) { var m = marks[k], e = m.end || m.date; if (e > far) far = e; });
    var out = [], d = new Date(last + 'T00:00:00Z'), end = new Date(far + 'T00:00:00Z'), lim = 0;
    while (d < end && lim < 90) {
      d.setUTCDate(d.getUTCDate() + 1); lim++;
      if (d.getUTCDay() === 0 || d.getUTCDay() === 6) continue;
      out.push({ time: d.toISOString().slice(0, 10) });
    }
    return out;
  }

  // ------------------------------------------------------------ 事件標記
  function marksKey() { return 'marks_' + (S.detail ? S.detail.contract.sid : S.fut); }
  function getMarks() { return ls(marksKey()) || {}; }
  function setMarks(m) { ls(marksKey(), m); }
  function markId(r) { return (r.type || 'news') + '|' + r.date + '|' + (r.title || '').slice(0, 40); }
  function toggleMark(r, color) {
    var m = getMarks(), id = markId(r);
    if (m[id] && !color) delete m[id];
    else m[id] = { date: r.date, end: r.end || null, type: r.type || 'news', label: r.type === 'news' || !r.type ? '新聞' : (r.title || TYPE_NAME[r.type]).slice(0, 6), color: color || (m[id] && m[id].color) || TYPE_COLOR[r.type || 'news'] };
    setMarks(m);
    var needFuture = (r.end || r.date) > (S.bars.length ? dateOfTime(S.bars[S.bars.length - 1].time) : '');
    if (needFuture && S.res === 'D') drawChart(); else applyMarks();
    renderEvents();
  }
  function applyMarks() {
    if (!chart || !S.candle) return;
    var marks = getMarks(), ids = Object.keys(marks);
    var shown = S.shown || S.bars;
    var times = shown.map(function (b) { return b.time; });
    if (S.res === 'D') times = times.concat(futureSlots().map(function (x) { return x.time; }));
    var band = [], mk = [], firstOfDay = {};
    times.forEach(function (t) {
      var d = dateOfTime(t), col = null;
      if (!(d in firstOfDay)) firstOfDay[d] = t;
      ids.forEach(function (id) { var m = marks[id]; if (d >= m.date && d <= (m.end || m.date)) col = m.color; });
      band.push(col ? { time: t, value: 1, color: col + '38' } : { time: t });
    });
    S.band.setData(band);
    var lastBarDate = S.bars.length ? dateOfTime(S.bars[S.bars.length - 1].time) : '';
    ids.forEach(function (id) {
      var m = marks[id], t = firstOfDay[m.date];
      if (m.date > lastBarDate) return;          // 未來的日期只畫色帶（空白 K 棒上不能放箭頭）
      if (t === undefined) { // 那天不在圖上（假日或範圍外）→ 標在之後第一根
        var d2 = Object.keys(firstOfDay).sort().find(function (x) { return x >= m.date && x <= (m.end || m.date); });
        t = d2 ? firstOfDay[d2] : undefined;
      }
      if (t !== undefined) mk.push({ time: t, position: 'aboveBar', color: m.color, shape: 'arrowDown', text: m.label });
    });
    mk.sort(function (a, b) { var x = typeof a.time === 'string' ? a.time : String(a.time), y = typeof b.time === 'string' ? b.time : String(b.time); return typeof a.time === 'number' ? a.time - b.time : (x < y ? -1 : x > y ? 1 : 0); });
    S.markerApi.setMarkers(mk);
  }
  function drawPriceLines() {
    // 振幅達 5 日平均的位置：最低＋平均振幅（上）、最高－平均振幅（下）。統計參考，不是目標價。
    if (!S.candle) return;
    (S.ampLines || []).forEach(function (l) { try { l.series.removePriceLine(l.line); } catch (e) { } });
    S.ampLines = [];
    return;   // 示範版：K 線圖不畫均振幅上緣／下緣
    var a = S.detail && S.detail.stats && S.detail.stats.amp_today;
    if (!a || a.used == null || a.left_pts <= 0) return;
    [[a.up_at, '均振幅上緣'], [a.down_at, '均振幅下緣']].forEach(function (x) {
      S.ampLines.push({ series: S.candle, line: S.candle.createPriceLine({ price: x[0], color: '#ffb020', lineStyle: 1, lineWidth: 1, axisLabelVisible: true, title: x[1] }) });
    });
  }
  $('#resSeg').addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    S.res = b.dataset.res; ls('res', S.res); loadBars();
  });
  $('#maChk').addEventListener('change', drawChart);
  $('#rsChk').addEventListener('change', drawChart);
  $('#clearMarks').addEventListener('click', function () { setMarks({}); drawChart(); renderEvents(); });

  // ------------------------------------------------------------ 新聞與行事曆
  function loadEvents() {
    var fut = S.fut;
    $('#newsList').innerHTML = $('#calList').innerHTML = '<p class="note">讀取中…</p>';
    api('/api/events', { fut: fut }).then(function (d) {
      if (fut !== S.fut) return;
      S.news = d.news.map(function (n) { return Object.assign({ type: 'news' }, n); });
      S.cal = d.calendar;
      renderEvents(d.offline);
    }).catch(function (e) { $('#newsList').innerHTML = $('#calList').innerHTML = '<p class="err">' + esc(e.message) + '</p>'; });
  }
  function itemHtml(r, i, kind) {
    var m = getMarks()[markId(r)], col = m ? m.color : TYPE_COLOR[r.type] || '#38d6ff';
    var when = kind === 'news' ? r.date + ' ' + r.hm : r.date + (r.end && r.end !== r.date ? ' ～ ' + r.end : '');
    return '<div class="item' + (m ? ' on' : '') + '" data-kind="' + kind + '" data-i="' + i + '">' +
      '<span class="dot" style="background:' + col + '"></span>' +
      '<div class="t" data-act="toggle"><div>' + (kind === 'cal' ? '<b>' + esc(r.title) + '</b> ' : '') + (kind === 'news' ? esc(r.title) : esc(r.detail || '')) + '</div>' +
      '<small>' + esc(when) + '｜' + esc(r.src || '') + (m ? '｜已標記' : '') + '</small></div>' +
      '<input type="color" value="' + col + '" title="換顏色（並標記）" data-act="color">' +
      (r.url && /^https:\/\//.test(r.url) ? '<a href="' + esc(r.url) + '" target="_blank" rel="noopener noreferrer" title="開原文">↗</a>' : '') + '</div>';
  }
  function renderEvents(offline) {
    $('#newsList').innerHTML = S.news.length ? S.news.map(function (r, i) { return itemHtml(r, i, 'news'); }).join('') : '<p class="note">' + '找不到最近的新聞' + '</p>';
    var today = todayStr();
    var cal = S.cal.slice().sort(function (a, b) { return a.date < b.date ? 1 : -1; });
    $('#calList').innerHTML = cal.length ? cal.map(function (r) {
      var i = S.cal.indexOf(r);
      return (r.date >= today ? '' : '') + itemHtml(r, i, 'cal');
    }).join('') : '<p class="note">沒有找到這檔的除權息、股東會、處置、停券資料</p>';
  }
  function eventClick(e) {
    var it = e.target.closest('.item'); if (!it) return;
    var a = e.target.closest('[data-act]');
    if (!a || a.dataset.act !== 'toggle') return;
    toggleMark((it.dataset.kind === 'news' ? S.news : S.cal)[+it.dataset.i]);
  }
  function eventColor(e) {
    var it = e.target.closest('.item'); if (!it || e.target.dataset.act !== 'color') return;
    var r = (it.dataset.kind === 'news' ? S.news : S.cal)[+it.dataset.i];
    toggleMark(r, e.target.value);
  }
  ['#newsList', '#calList'].forEach(function (s) { $(s).addEventListener('click', eventClick); $(s).addEventListener('change', eventColor); });
  $('#sideTabs').addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    S.tab = b.dataset.tab;
    $$('#sideTabs button').forEach(function (x) { x.classList.toggle('on', x === b); });
    $('#tab-news').hidden = S.tab !== 'news'; $('#tab-cal').hidden = S.tab !== 'cal';
    $('#tab-idx').hidden = S.tab !== 'idx';
    if (S.tab === 'idx') loadIdx();
  });

  // ------------------------------------------------------------ 右側「大盤」分頁：加權、櫃買指數（群益報價＋今天走勢）
  var IDXC = {}, idxTimer = null;
  function loadIdx() {
    clearTimeout(idxTimer);
    if (S.view !== 'detail' || S.tab !== 'idx') return;
    if (document.hidden) { idxTimer = setTimeout(loadIdx, 5000); return; }
    api('/api/indices').then(function (d) {
      renderIdx(d);
    }).catch(function (e) { $('#idxNote').textContent = '指數讀取失敗：' + e.message; })
      .then(function () { if (S.view === 'detail' && S.tab === 'idx') idxTimer = setTimeout(loadIdx, 5000); });
  }
  function renderIdx(d) {
    var box = $('#idxList');
    (d.indices || []).forEach(function (x) {
      var c = IDXC[x.code];
      if (!c) {
        var el = document.createElement('div'); el.className = 'icard';
        el.innerHTML = '<div class="ihead"><span class="iname"></span><span class="ilast num"></span><span class="ichg num"></span></div>' +
          '<div class="isub num"></div><div class="ichart"></div>';
        box.appendChild(el);
        var ch = LC.createChart(el.querySelector('.ichart'), {
          autoSize: true,
          layout: { background: { type: 'solid', color: '#0a1222' }, textColor: '#cfe6ff', fontSize: 11 },
          grid: { vertLines: { color: '#0f2238' }, horzLines: { color: '#0f2238' } },
          rightPriceScale: { borderColor: '#1d3a5c' },
          timeScale: { borderColor: '#1d3a5c', timeVisible: true, secondsVisible: false },
          handleScroll: false, handleScale: false, crosshair: { mode: 0 }
        });
        var se = ch.addSeries(LC.AreaSeries, { lineColor: '#38d6ff', topColor: 'rgba(56,214,255,.25)', bottomColor: 'rgba(56,214,255,0)', lineWidth: 2 });
        c = IDXC[x.code] = { el: el, chart: ch, series: se, refLine: null, ref: null, n: -1 };
      }
      var q = x.quote || {};
      c.el.querySelector('.iname').textContent = x.name;
      var lastEl = c.el.querySelector('.ilast'), chgEl = c.el.querySelector('.ichg');
      lastEl.textContent = q.last ? fp(q.last) : '—';
      chgEl.textContent = x.chg == null ? '' : (x.chg > 0 ? '▲' : x.chg < 0 ? '▼' : '') + fp(Math.abs(x.chg)) + '（' + (x.pct > 0 ? '+' : '') + x.pct.toFixed(2) + '%）';
      lastEl.className = 'ilast num ' + cls(x.chg); chgEl.className = 'ichg num ' + cls(x.chg);
      c.el.querySelector('.isub').textContent = '開 ' + (q.open ? fp(q.open) : '—') + '　高 ' + (q.high ? fp(q.high) : '—') +
        '　低 ' + (q.low ? fp(q.low) : '—') + '　昨收 ' + (q.ref ? fp(q.ref) : '—');
      var bars = x.bars || [];
      c.series.setData(bars.map(function (b) { return { time: b.time, value: b.c }; }));
      if (q.ref && q.ref !== c.ref) {
        if (c.refLine) c.series.removePriceLine(c.refLine);
        c.refLine = c.series.createPriceLine({ price: q.ref, color: '#8aa0b8', lineWidth: 1, lineStyle: 2, title: '昨收' });
        c.ref = q.ref;
      }
      if (bars.length !== c.n) { c.chart.timeScale().fitContent(); c.n = bars.length; }
    });
    var src = (d.indices || []).map(function (x) { return x.name + '：' + (x.quote && x.quote.src || '—'); }).join('｜');
    $('#idxNote').textContent = '每 5 秒更新（' + (d.time || '') + '）｜報價 ' + src + '｜走勢：' + ((d.indices || [])[0] || {}).src;
  }


  // ------------------------------------------------------------ 代號搜尋、最近搜尋、自選股
  S.univ = []; S.stdFut = {}; S.watch = { lists: [] };
  S.wl = ls('wl'); if (S.wl == null) S.wl = -1;          // -1＝清單頁顯示全部標的
  function loadUniv() {
    return api('/api/universe').then(function (u) {
      S.univ = u; S.stdFut = {}; S.nameOf = {};
      u.forEach(function (c) { S.nameOf[c.sid] = c.name; if (!c.small && !S.stdFut[c.sid]) S.stdFut[c.sid] = c.fut; });   // 標準型優先
      u.forEach(function (c) { if (!S.stdFut[c.sid]) S.stdFut[c.sid] = c.fut; });                                         // 只有小型的
      if (S.view === 'detail') renderQuick();
    });
  }
  function goTo(fut, mode) {
    if (mode && mode !== S.mode) {
      S.mode = mode; ls('mode', mode);
      $$('#modeSeg button').forEach(function (b) { b.classList.toggle('on', b.dataset.mode === mode); });
    }
    openDetail(fut);
  }
  function searchUniv(q) {
    q = q.trim().toUpperCase();
    if (!q) return [];
    var out = [], seen = {};
    S.univ.forEach(function (c) {
      var nm = c.name.toUpperCase(), hs = c.sid.indexOf(q) === 0, hf = c.fut.indexOf(q) === 0, hn = nm.indexOf(q) >= 0;
      if ((hs || hn) && !seen[c.sid]) {
        seen[c.sid] = 1;
        out.push({ kind: 'stock', fut: S.stdFut[c.sid], sid: c.sid, name: c.name, score: c.sid === q ? 0 : hs ? 1 : 2 });
      }
      if (hf || hs || hn) out.push({ kind: 'fut', fut: c.fut, sid: c.sid, name: c.name, small: c.small, score: c.fut === q ? 0 : hf ? 1 : 3 });
    });
    out.sort(function (a, b) { return a.score - b.score || (a.sid < b.sid ? -1 : a.sid > b.sid ? 1 : 0) || (a.kind === 'stock' ? -1 : 1); });
    return out.slice(0, 14);
  }
  var sugg = [], suggI = 0;
  function renderSugg() {
    var box = $('#dqList');
    if (!sugg.length) { box.hidden = true; return; }
    box.hidden = false;
    box.innerHTML = sugg.map(function (x, i) {
      return '<div data-i="' + i + '" class="' + (i === suggI ? 'on' : '') + '"><span><b class="num">' + esc(x.kind === 'stock' ? x.sid : x.fut) + '</b> ' +
        esc(x.name) + (x.kind === 'fut' ? '期' + (x.small ? '（小型）' : '') : '') + '</span><span class="note">' + (x.kind === 'stock' ? '現股' : '股期') + '</span></div>';
    }).join('');
  }
  function pickSugg(x) {
    if (!x) return;
    $('#dq').value = ''; sugg = []; renderSugg();
    goTo(x.fut, x.kind === 'stock' ? 'stock' : 'fut');
  }
  $('#dq').addEventListener('input', function () { sugg = searchUniv(this.value); suggI = 0; renderSugg(); });
  $('#dq').addEventListener('keydown', function (e) {
    if (e.key === 'ArrowDown') { suggI = Math.min(suggI + 1, sugg.length - 1); renderSugg(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { suggI = Math.max(suggI - 1, 0); renderSugg(); e.preventDefault(); }
    else if (e.key === 'Enter') { pickSugg(sugg[suggI]); }
    else if (e.key === 'Escape') { sugg = []; renderSugg(); }
  });
  $('#dq').addEventListener('blur', function () { setTimeout(function () { sugg = []; renderSugg(); }, 200); });
  $('#dqList').addEventListener('mousedown', function (e) { var d = e.target.closest('[data-i]'); if (d) pickSugg(sugg[+d.dataset.i]); });

  function pushRecent(fut, mode) {
    var r = (ls('recent') || []).filter(function (x) { return !(x.fut === fut && x.mode === mode); });
    r.unshift({ fut: fut, mode: mode });
    ls('recent', r.slice(0, 12));
  }
  function chipLabel(fut, mode) {
    var c = S.univ.find(function (x) { return x.fut === fut; });
    if (!c) return fut;
    return mode === 'fut' ? fut + ' ' + c.name + '期' + (c.small ? '小' : '') : c.sid + ' ' + c.name;
  }
  function renderQuick() {
    $('#recent').innerHTML = (ls('recent') || []).map(function (x) {
      var cur = x.fut === S.fut && x.mode === S.mode;
      return '<button class="qchip' + (cur ? ' cur' : '') + '" data-fut="' + esc(x.fut) + '" data-mode="' + x.mode + '">' + esc(chipLabel(x.fut, x.mode)) + '</button>';
    }).join('') || '<span class="note">（還沒有）</span>';
    var L = S.watch.lists[curList()];
    $('#wlQuickName').textContent = '自選（' + (L ? L.name : '') + '）：';
    $('#wlQuick').innerHTML = L && L.sids.length ? L.sids.map(function (sid) {
      var f = S.stdFut[sid], cur = S.detail && S.detail.contract.sid === sid;
      return '<button class="qchip' + (cur ? ' cur' : '') + '" data-fut="' + esc(f) + '" data-mode="' + S.mode + '">' + esc(sid + ' ' + (S.nameOf[sid] || '')) + '</button>';
    }).join('') : '<span class="note">（按「☆ 加入自選」把這檔加進來）</span>';
    var sid = S.detail ? S.detail.contract.sid : null;
    var inAny = sid && S.watch.lists.some(function (l) { return l.sids.indexOf(sid) >= 0; });
    $('#starBtn').textContent = inAny ? '★ 已在自選' : '☆ 加入自選';
    $('#starBtn').classList.toggle('star-on', !!inAny);
  }
  $('.dnav').addEventListener('click', function (e) {
    var b = e.target.closest('.qchip'); if (b) goTo(b.dataset.fut, b.dataset.mode);
  });

  function curList() { return S.wl >= 0 && S.wl < S.watch.lists.length ? S.wl : 0; }
  function loadWatch() { return api('/api/watch/get').then(function (d) { S.watch = d; renderWl(); }); }
  function saveWatch(lists) {
    return api('/api/watch/save', { lists: lists }).then(function (d) { S.watch = d; renderWl(); if (S.view === 'list') renderList(); })
      .catch(function (e) { alert(e.message); });
  }
  function renderWl() {
    if (S.wl >= S.watch.lists.length) S.wl = -1;
    $('#wlSel').innerHTML = '<option value="-1">全部標的</option>' + S.watch.lists.map(function (l, i) {
      return '<option value="' + i + '"' + (i === S.wl ? ' selected' : '') + '>★ ' + esc(l.name) + '（' + l.sids.length + '）</option>';
    }).join('');
    $('#wlSel').value = String(S.wl);
    $('#wlRen').hidden = $('#wlDel').hidden = S.wl < 0;
    if (S.view === 'detail') renderQuick();
  }
  $('#wlSel').addEventListener('change', function () { S.wl = +this.value; ls('wl', S.wl); renderWl(); renderList(); });
  $('#wlNew').addEventListener('click', function () {
    var n = (prompt('新自選清單的名稱：') || '').trim();
    if (!n) return;
    var lists = S.watch.lists.concat([{ name: n, sids: [] }]);
    saveWatch(lists).then(function () { S.wl = S.watch.lists.length - 1; ls('wl', S.wl); renderWl(); renderList(); });
  });
  $('#wlRen').addEventListener('click', function () {
    var L = S.watch.lists[S.wl]; if (!L) return;
    var n = (prompt('清單改名：', L.name) || '').trim();
    if (!n || n === L.name) return;
    saveWatch(S.watch.lists.map(function (x, i) { return i === S.wl ? { name: n, sids: x.sids } : x; }));
  });
  $('#wlDel').addEventListener('click', function () {
    var L = S.watch.lists[S.wl]; if (!L) return;
    if (S.watch.lists.length <= 1) { alert('至少要留一個自選清單'); return; }
    if (!confirm('刪除自選清單「' + L.name + '」（' + L.sids.length + ' 檔）？')) return;
    var lists = S.watch.lists.filter(function (x, i) { return i !== S.wl; });
    S.wl = -1; ls('wl', -1);
    saveWatch(lists);
  });
  $('#starBtn').addEventListener('click', function (e) {
    e.stopPropagation();
    var m = $('#starMenu'), sid = S.detail && S.detail.contract.sid;
    if (!sid) return;
    if (!m.hidden) { m.hidden = true; return; }
    m.innerHTML = S.watch.lists.map(function (l, i) {
      return '<label><input type="checkbox" data-i="' + i + '"' + (l.sids.indexOf(sid) >= 0 ? ' checked' : '') + '> ' + esc(l.name) + '</label>';
    }).join('') + '<div data-new="1">＋ 新增清單並加入</div>';
    m.hidden = false;
  });
  $('#starMenu').addEventListener('click', function (e) { e.stopPropagation(); });
  $('#starMenu').addEventListener('change', function (e) {
    var i = +e.target.dataset.i, sid = S.detail.contract.sid;
    saveWatch(S.watch.lists.map(function (l, j) {
      if (j !== i) return l;
      var s = l.sids.filter(function (x) { return x !== sid; });
      if (e.target.checked) s.push(sid);
      return { name: l.name, sids: s };
    }));
  });
  $('#starMenu').addEventListener('mousedown', function (e) {
    if (!e.target.closest('[data-new]')) return;
    var n = (prompt('新自選清單的名稱：') || '').trim();
    if (!n) return;
    saveWatch(S.watch.lists.concat([{ name: n, sids: [S.detail.contract.sid] }])).then(function () { $('#starMenu').hidden = true; });
  });
  document.addEventListener('click', function () { $('#starMenu').hidden = true; });


  // ------------------------------------------------------------ 啟動
  loadUniv().catch(function () { });
  loadWatch().catch(function () { });
  $('#modeSeg').addEventListener('click', function (e) { var b = e.target.closest('button'); if (b) setMode(b.dataset.mode); });
  $('#backBtn').addEventListener('click', function () { show('list'); });
  window.addEventListener('hashchange', function () {
    var h = location.hash.slice(1);
    if (!h && S.view !== 'list') show('list');
    else if (/^[A-Z0-9]{3}$/.test(h) && h !== S.fut) openDetail(h);
  });
  $$('#modeSeg button').forEach(function (b) { b.classList.toggle('on', b.dataset.mode === S.mode); });
  $$('#sideTabs button')[0].classList.add('on');
  var h0 = location.hash.slice(1);
  if (/^[A-Z0-9]{3}$/.test(h0)) openDetail(h0);
  else show('list');
})();
