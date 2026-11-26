/* 群益看盤工具：上方導覽＋群益連線狀態（每 3 秒更新） */
(function () {
  'use strict';
  var nav = document.getElementById('topnav');
  if (!nav) return;
  nav.innerHTML = '<span class="brand">群益股期看盤</span>' +
    '<span class="mk" id="mkStock" title="證券報價">證券 <i></i><em></em></span><span class="mk" id="mkFut" title="期貨報價">期貨 <i></i><em></em></span>' +
    '<button type="button" class="logout" id="logoutBtn" hidden>登出</button>' + '<span class="conn"><span class="dot" id="connDot"></span><span id="connTxt">讀取中…</span></span>';
  var alert = document.createElement('div');
  alert.className = 'alert'; alert.hidden = true; alert.id = 'connAlert';
  nav.parentNode.insertBefore(alert, nav.nextSibling);
  // 群益登入：身分證字號＋密碼，只送到這台電腦上的看盤工具（127.0.0.1），由它交給群益元件
  var login = document.createElement('form');
  login.className = 'login'; login.hidden = true; login.autocomplete = 'on';
  login.innerHTML = '<b>登入群益</b>' +
    '<label>身分證字號<input name="id" autocomplete="username" maxlength="10" required placeholder="A123456789"></label>' +
    '<label>密碼<input name="password" type="password" autocomplete="current-password" maxlength="64" required></label>' +
    '<label class="chk"><input name="remember" type="checkbox" checked>記住（存在這台電腦的 Windows 認證管理員）</label>' +
    '<button type="submit">登入</button><span class="msg"></span>' +
    '<div class="note">跟登入策略王用同一組帳密。帳密只交給這台電腦上的群益元件，不會傳到其他地方。連錯 5 次會被鎖住，不確定時先停下來。</div>';
  alert.parentNode.insertBefore(login, alert.nextSibling);
  login.addEventListener('submit', function (e) {
    e.preventDefault();
    var f = login.elements, msg = login.querySelector('.msg');
    msg.textContent = '送出中…';
    fetch('/api/login', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Token': window.TOKEN },
      body: JSON.stringify({ id: f.id.value.trim().toUpperCase(), password: f.password.value, remember: f.remember.checked }) })
      .then(function (r) { return r.json(); })
      .then(function (d) { msg.textContent = d.error ? d.error : '登入中，請稍候…'; if (!d.error) { f.password.value = ''; login.hidden = true; } })
      .catch(function () { msg.textContent = '送不出去：看盤工具沒有在執行？'; });
  });
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  var loggingOut = false;
  document.getElementById('logoutBtn').addEventListener('click', function () {
    if (!confirm('要登出群益嗎？\n\n會清掉這台電腦記住的帳密，看盤工具會自動重新啟動，回到登入畫面。')) return;
    loggingOut = true;
    fetch('/api/logout', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Token': window.TOKEN }, body: '{}' });
    alert.hidden = false; alert.innerHTML = '<b>已登出群益</b>，看盤工具重新啟動中，畫面會自動回到登入頁…';
  });
  function mk(id, m) {
    var el = document.getElementById(id);
    el.className = 'mk ' + (m ? m.level : 'bad');
    el.title = (id === 'mkStock' ? '證券報價：' : '期貨報價：') + (m ? m.text : '未連線');
    el.querySelector('em').textContent = (m && m.short) || { ok: '正常', warn: '沒報價', bad: m ? '異常' : '未連線', idle: '收盤' }[m ? m.level : 'bad'];
  }
  function poll() {
    fetch('/api/status', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Token': window.TOKEN }, body: '{}' })
      .then(function (r) { if (r.status === 403) throw new Error('reload'); return r.json(); })
      .then(function (d) {
        var dot = document.getElementById('connDot');
        dot.className = 'dot ' + (d.ok ? 'ok' : d.error ? 'bad' : '');
        document.getElementById('connTxt').textContent = d.status + (d.pending ? '｜K 線排隊 ' + d.pending : '');
        var busy = /中…/.test(d.status || '');
        var bad = d.ok && d.markets ? ['stock', 'fut'].filter(function (k) { return d.markets[k] && d.markets[k].level === 'bad'; }) : [];
        alert.hidden = !!d.ok && !bad.length;
        if (d.need_login && login.hidden) { login.hidden = false; login.elements.id.focus(); }
        if (d.need_login) {                      // 上一次登入失敗的原因（密碼錯、身分證錯、鎖定、憑證…）大字顯示在登入框
          var lm = login.querySelector('.msg');
          lm.innerHTML = /^登入失敗/.test(d.status || '') ? '<b class="loginerr">' + esc(d.status) + '</b><br>' + esc(d.error || '') : '';
        }
        if (!d.need_login) login.hidden = true;
        alert.innerHTML = d.ok ? bad.map(function (k) { return '<b>' + (k === 'stock' ? '證券' : '期貨') + '：</b>' + esc(d.markets[k].text); }).join('<br>') : (busy ? '<b>正在連線群益 API</b>，連上之前無法取得盤中即時報價。'
          : '<b>還未登入群益 API，無法取得盤中即時報價。</b>') + (d.error ? '<br>' + esc(d.status) + '：' + esc(d.error) : '');
        window.KANPAN_STATUS = d;
        if (loggingOut) { alert.hidden = false; alert.innerHTML = '<b>已登出群益</b>，看盤工具重新啟動中，畫面會自動回到登入頁…'; }
        mk('mkStock', d.ok && d.markets ? d.markets.stock : null);
        mk('mkFut', d.ok && d.markets ? d.markets.fut : null);
        document.getElementById('logoutBtn').hidden = !(d.ok || (d.error && !d.need_login));
      })
      .catch(function (e) {
        document.getElementById('connDot').className = 'dot bad';
        if (loggingOut) {                       // 登出後程式重開：等它回來就自動重新整理
          fetch('/ping').then(function (r) { if (r.ok) location.reload(); }).catch(function () { });
          return;
        }
        if (e && e.message === 'reload') {
          document.getElementById('connTxt').textContent = '看盤工具重新開過了';
          alert.hidden = false; alert.innerHTML = '<b>看盤工具重新開過了</b>：請按 <b>F5</b> 重新整理這一頁。';
        } else {
          document.getElementById('connTxt').textContent = '看盤工具已關閉（黑色視窗關掉了）';
          alert.hidden = false; alert.innerHTML = '<b>看盤工具沒有在執行</b>：重新雙擊「2_啟動看盤工具.bat」，再按 F5。';
        }
      })
      .then(function () { setTimeout(poll, 3000); });
  }
  poll();
})();
