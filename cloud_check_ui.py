"""Accessible interactions for the cloud-check dashboard (no external JS)."""

_DIALOG = '''<dialog id="entry-confirm" aria-labelledby="entry-confirm-title">
<div class="dlg-head"><h2 id="entry-confirm-title">ตรวจทานก่อนบันทึก</h2><p>ตรวจสอบข้อมูลด้านล่าง แล้วกดบันทึกรายการ</p></div>
<dl id="entry-confirm-list"></dl>
<div class="dialog-actions"><button type="button" class="btn btn-quiet" id="entry-cancel">กลับไปแก้ไข</button><button type="button" class="btn btn-primary" id="entry-accept">บันทึกรายการ</button></div>
</dialog>
<div id="save-toast" class="toast" role="status" aria-live="polite" hidden><span class="tick" aria-hidden="true">
<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg></span>บันทึกรายการแล้ว</div>'''

_JS = r'''
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];

  /* Dropdown: close on outside click, Escape, or choosing an item */
  $$('details.dropdown').forEach(d => {
    document.addEventListener('click', e => { if (d.open && !d.contains(e.target)) d.open = false; });
    d.addEventListener('keydown', e => { if (e.key === 'Escape' && d.open) { d.open = false; $('summary', d).focus(); } });
    $$('a', d).forEach(a => a.addEventListener('click', () => { d.open = false; }));
  });

  /* Period tabs (WAI-ARIA tabs pattern) */
  const tabs = $$('[role="tablist"] [role="tab"]');
  const select = tab => tabs.forEach(t => {
    const on = t === tab;
    t.setAttribute('aria-selected', String(on));
    t.tabIndex = on ? 0 : -1;
    const panel = document.getElementById(t.getAttribute('aria-controls'));
    if (panel) panel.hidden = !on;
  });
  tabs.forEach((t, i) => {
    t.addEventListener('click', () => select(t));
    t.addEventListener('keydown', e => {
      const keys = {ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1};
      if (!(e.key in keys)) return;
      e.preventDefault();
      const next = tabs[(keys[e.key] + tabs.length) % tabs.length];
      select(next); next.focus();
    });
  });
  if (tabs.length) select(tabs[0]);

  /* Client-side table filter: text + status pills */
  $$('[data-filter-for]').forEach(bar => {
    const scope = document.getElementById(bar.dataset.filterFor);
    if (!scope) return;
    const input = $('input[type=search]', bar);
    const pills = $$('.pills button', bar);
    const count = $('[data-count]', bar);
    let mode = 'all';
    const apply = () => {
      const q = (input ? input.value : '').trim().toLocaleLowerCase('th');
      let shown = 0;
      $$('tbody tr[data-status]', scope).forEach(tr => {
        const okText = !q || tr.textContent.toLocaleLowerCase('th').includes(q);
        const okMode = mode === 'all' || tr.dataset.status === mode;
        tr.hidden = !(okText && okMode);
        if (!tr.hidden) shown++;
      });
      $$('.service-table', scope).forEach(t => {
        const visible = $$('tbody tr[data-status]:not([hidden])', t).length;
        const none = $('.noresult', t);
        if (none) none.hidden = visible > 0;
      });
      if (count) count.textContent = 'แสดง ' + shown + ' รายการ';
    };
    pills.forEach(c => c.addEventListener('click', () => {
      mode = c.dataset.mode;
      pills.forEach(x => x.setAttribute('aria-pressed', String(x === c)));
      apply();
    }));
    if (input) input.addEventListener('input', apply);
    apply();
  });

  /* Entry form: Cloud-Backup-only fields, serial suggestions and customer name from the master list */
  const form = $('#manual form');
  let names = {};
  try { names = JSON.parse(($('#customer-names') || {}).textContent || '{}'); } catch (e) { names = {}; }
  if (form) {
    const service = form.elements.service, serial = form.elements.serial, customer = form.elements.customer;
    const sync = () => {
      const backup = service.value === 'cloud-backup';
      $$('.backup-only', form).forEach(el => {
        el.hidden = !backup;
        $$('input', el).forEach(i => { i.disabled = !backup; });
      });
      serial.setAttribute('list', 'serials-' + service.value);
    };
    const fill = () => {
      const name = (names[service.value] || {})[serial.value.trim()];
      if (name && (!customer.value || customer.dataset.auto === '1')) {
        customer.value = name; customer.dataset.auto = '1';
      }
    };
    service.addEventListener('change', () => { sync(); fill(); });
    serial.addEventListener('input', fill);
    customer.addEventListener('input', () => { customer.dataset.auto = '0'; });
    sync();
  }

  /* Modal listing what will be saved */
  const dialog = $('#entry-confirm');
  if (form && dialog) {
    form.addEventListener('submit', e => {
      if (!form.checkValidity()) return;
      e.preventDefault();
      const list = $('#entry-confirm-list');
      list.replaceChildren();
      $$('label', form).forEach(label => {
        const field = $('input,select', label);
        if (!field || field.disabled || !field.value) return;
        const dt = document.createElement('dt');
        dt.textContent = label.firstChild.textContent.trim();
        const dd = document.createElement('dd');
        dd.textContent = field.tagName === 'SELECT' ? field.selectedOptions[0].textContent : field.value;
        list.append(dt, dd);
      });
      if (typeof dialog.showModal === 'function') dialog.showModal();
      else if (window.confirm('ยืนยันการบันทึกรายการนี้?')) form.submit();
    });
    $('#entry-cancel').addEventListener('click', () => dialog.close());
    $('#entry-accept').addEventListener('click', () => { dialog.close(); form.submit(); });
  }

  /* Trend charts: stacked pass/fail columns, small multiples per service, hover/focus tooltip, table view */
  const chartRoot = $('#charts');
  let chartData = null;
  try { chartData = JSON.parse(($('#chart-data') || {}).textContent || 'null'); } catch (e) { chartData = null; }
  if (chartRoot && chartData) {
    const NS = 'http://www.w3.org/2000/svg';
    const el = (tag, attrs, parent) => {
      const n = document.createElementNS(NS, tag);
      for (const k in attrs) n.setAttribute(k, attrs[k]);
      if (parent) parent.appendChild(n);
      return n;
    };
    const div = (cls, text) => { const d = document.createElement('div'); if (cls) d.className = cls; if (text != null) d.textContent = text; return d; };
    const fmt = n => n.toLocaleString('th-TH');
    const pct = (p, t) => Math.round(p * 100 / t) + '%';
    const grand = src => Object.values(chartData[src].year.series).flat().reduce((a, [p, f]) => a + p + f, 0);
    const state = {period: 'day', source: grand('ledger') > 0 || grand('auto') === 0 ? 'ledger' : 'auto'};
    /* smallest 1/2/5 x 10^k step that covers the max in 3-5 ticks (whole numbers only) */
    const niceAxis = v => {
      v = Math.max(v, 1);
      for (let k = 0; ; k++) {
        for (const m of [1, 2, 5]) {
          const step = m * Math.pow(10, k), ticks = Math.max(3, Math.ceil(v / step));
          if (ticks <= 5) return {step, ticks};
        }
      }
    };
    const topRound = (x, y, w, h) => {
      const r = Math.min(4, h, w / 2);
      return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
    };

    const buildTable = (card, d, series) => {
      const wrap = $('[data-table]', card);
      const t = document.createElement('table');
      const head = t.createTHead().insertRow();
      ['ช่วง', 'ผ่าน', 'ไม่ผ่าน', 'รวม', '% ผ่าน'].forEach(h => { const th = document.createElement('th'); th.textContent = h; head.appendChild(th); });
      const tb = t.createTBody();
      for (let i = series.length - 1; i >= 0; i--) {
        const [p, f] = series[i];
        if (!p && !f) continue;
        const r = tb.insertRow();
        [d.full[i], fmt(p), fmt(f), fmt(p + f), pct(p, p + f)].forEach((v, j) => { const c = r.insertCell(); c.textContent = v; if (j) c.className = 'num'; });
      }
      if (!tb.rows.length) { const c = tb.insertRow().insertCell(); c.colSpan = 5; c.className = 'noresult'; c.textContent = 'ไม่มีข้อมูลในช่วงนี้'; }
      wrap.replaceChildren(t);
    };

    const draw = card => {
      const service = card.dataset.service;
      const d = chartData[state.source][state.period];
      const series = d.series[service];
      const plot = $('[data-plot]', card);
      plot.replaceChildren();
      let sp = 0, sf = 0;
      series.forEach(([p, f]) => { sp += p; sf += f; });
      const sum = sp + sf;
      $('[data-rate]', card).textContent = sum ? pct(sp, sum) : '–';
      $('[data-totals]', card).textContent = sum ? `ผ่าน ${fmt(sp)} · ไม่ผ่าน ${fmt(sf)} · รวม ${fmt(sum)}` : 'ไม่มีข้อมูลในช่วงนี้';
      buildTable(card, d, series);
      if (!sum) { plot.appendChild(div('empty', 'ไม่มีข้อมูลในช่วงนี้ — ลองเปลี่ยนช่วงเวลาหรือแหล่งข้อมูล')); return; }

      const W = Math.max(plot.clientWidth, 280), H = 250, m = {t: 14, r: 6, b: 30, l: 44};
      const iw = W - m.l - m.r, ih = H - m.t - m.b, base = m.t + ih;
      const {step, ticks} = niceAxis(Math.max(...series.map(([p, f]) => p + f))), top = step * ticks;
      const svg = el('svg', {viewBox: `0 0 ${W} ${H}`, width: W, height: H}, plot);
      const grid = el('g', {class: 'grid'}, svg);
      for (let i = 0; i <= ticks; i++) {
        const v = step * i, y = base - ih * v / top;
        if (i) el('line', {x1: m.l, x2: W - m.r, y1: y, y2: y}, grid);
        el('text', {x: m.l - 8, y: y + 4, 'text-anchor': 'end'}, svg).textContent = v >= 10000 ? fmt(v / 1000) + 'K' : fmt(v);
      }
      el('line', {class: 'baseline', x1: m.l, x2: W - m.r, y1: base, y2: base}, svg);
      const n = series.length, band = iw / n, bw = Math.min(24, Math.max(3, band * 0.62));
      const every = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(iw / 58))));
      const tip = div('chart-tip'); tip.hidden = true; tip.setAttribute('role', 'status');
      plot.appendChild(tip);
      const colors = {pass: getComputedStyle(card).getPropertyValue('--c-pass'), fail: getComputedStyle(card).getPropertyValue('--c-fail')};
      const cols = [];
      series.forEach(([p, f], i) => {
        const cx = m.l + band * i + band / 2, x = cx - bw / 2;
        const hp = p ? Math.max(1.5, ih * p / top) : 0, hf = f ? Math.max(1.5, ih * f / top) : 0, gap = p && f ? 2 : 0;
        const col = el('g', {class: 'col', tabindex: '-1', role: 'img', 'aria-label': `${d.full[i]}: ผ่าน ${p} ไม่ผ่าน ${f}`}, svg);
        el('rect', {class: 'hit', x: m.l + band * i, y: m.t, width: band, height: ih, rx: 4}, col);
        if (p && f) el('rect', {class: 'pass', x, y: base - hp, width: bw, height: hp}, col);
        else if (p) el('path', {class: 'pass', d: topRound(x, base - hp, bw, hp)}, col);
        if (f) el('path', {class: 'fail', d: topRound(x, base - hp - gap - hf, bw, hf)}, col);
        if ((n - 1 - i) % every === 0) el('text', {x: cx, y: H - 9, 'text-anchor': 'middle'}, svg).textContent = d.labels[i];
        const show = () => {
          tip.replaceChildren(div('t', d.full[i]));
          [['pass', 'ผ่าน', p], ['fail', 'ไม่ผ่าน', f]].forEach(([c, label, v]) => {
            const row = div('row'), key = document.createElement('i'), b = document.createElement('b'), s = document.createElement('span');
            key.style.background = colors[c]; b.textContent = fmt(v); s.textContent = label;
            row.append(key, b, s); tip.appendChild(row);
          });
          tip.appendChild(div('t', p + f ? `รวม ${fmt(p + f)} · ผ่าน ${pct(p, p + f)}` : 'ไม่มีรายการ'));
          tip.hidden = false;
          tip.style.left = Math.min(Math.max(cx, 80), W - 80) + 'px';
          tip.style.top = Math.max(base - hp - gap - hf - 10, 96) + 'px';
        };
        const hide = () => { tip.hidden = true; };
        col.addEventListener('pointerenter', show);
        col.addEventListener('pointerleave', hide);
        col.addEventListener('focus', show);
        col.addEventListener('blur', hide);
        cols.push(col);
      });
      /* one tab stop per chart; arrow keys move between columns */
      let at = cols.length - 1;
      cols[at].setAttribute('tabindex', '0');
      cols.forEach((col, i) => col.addEventListener('keydown', e => {
        const next = {ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: cols.length - 1}[e.key];
        if (next == null || next < 0 || next >= cols.length) return;
        e.preventDefault();
        cols[at].setAttribute('tabindex', '-1'); at = next;
        cols[at].setAttribute('tabindex', '0'); cols[at].focus();
      }));
    };

    const cards = $$('.chart-card', chartRoot);
    const drawAll = () => {
      const d = chartData[state.source][state.period];
      $('[data-chart-range]', chartRoot).textContent = d.full[0] + ' – ' + d.full[d.full.length - 1];
      cards.forEach(draw);
    };
    [['[data-chart-period]', 'period'], ['[data-chart-source]', 'source']].forEach(([sel, key]) => {
      const group = $(sel, chartRoot);
      const sync = () => $$('button', group).forEach(b => b.setAttribute('aria-pressed', String(b.dataset.value === state[key])));
      $$('button', group).forEach(b => b.addEventListener('click', () => { state[key] = b.dataset.value; sync(); drawAll(); }));
      sync();
    });
    cards.forEach(card => {
      const btn = $('[data-table-toggle]', card), wrap = $('[data-table]', card);
      btn.addEventListener('click', () => {
        wrap.hidden = !wrap.hidden;
        btn.setAttribute('aria-expanded', String(!wrap.hidden));
        btn.textContent = wrap.hidden ? 'ดูเป็นตาราง' : 'ซ่อนตาราง';
      });
    });
    let resizeTimer;
    window.addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(drawAll, 150); });
    drawAll();
  }

  /* Toast after a successful save */
  const params = new URLSearchParams(location.search);
  if (params.get('saved') === '1') {
    const toast = $('#save-toast');
    toast.hidden = false;
    setTimeout(() => { toast.hidden = true; }, 5000);
    params.delete('saved');
    history.replaceState(null, '', location.pathname + (params.toString() ? '?' + params : '') + location.hash);
  }
})();
'''


def script(nonce):
    """Return the dialog/toast markup plus the inline script tagged with a CSP nonce."""
    return f'{_DIALOG}<script nonce="{nonce}">{_JS}</script>'
