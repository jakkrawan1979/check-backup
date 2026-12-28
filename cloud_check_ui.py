"""Accessible interactions for the cloud-check dashboard (no external JS)."""

_DIALOG = '''<dialog id="entry-confirm" aria-labelledby="entry-confirm-title">
<div class="dlg-head"><h2 id="entry-confirm-title">ตรวจทานก่อนบันทึก</h2><p>ตรวจสอบข้อมูลด้านล่าง แล้วกดบันทึกรายการ</p></div>
<dl id="entry-confirm-list"></dl>
<div class="dialog-actions"><button type="button" class="btn btn-quiet" id="entry-cancel">กลับไปแก้ไข</button><button type="button" class="btn btn-primary" id="entry-accept">บันทึกรายการ</button></div>
</dialog>
<div id="save-toast" class="toast" role="status" aria-live="polite" hidden><span class="tick" aria-hidden="true">
<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg></span>บันทึกรายการแล้ว</div>
<div id="alert-toast" class="alert-toast" role="status" aria-live="polite" hidden><div><b data-toast-title></b><small data-toast-text></small></div>
<a class="btn btn-sm btn-teal" data-toast-link href="#attention">ดูรายละเอียด</a><button type="button" class="toast-x" data-toast-close aria-label="ปิดการแจ้งเตือน">×</button></div>'''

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

  /* Daily in-page notifications: unread badge on the bell + one toast per new problem day */
  (() => {
    const box = $('[data-alerts]');
    if (!box) return;
    const KEY = 'cc-alerts-seen';
    let seen;
    try { seen = new Set(JSON.parse(localStorage.getItem(KEY) || '[]')); } catch (e) { seen = new Set(); }
    const items = $$('[data-alert-key]', box);
    const save = () => { try { localStorage.setItem(KEY, JSON.stringify([...seen].slice(-100))); } catch (e) {} };
    const badge = $('[data-alert-badge]', box);
    const paint = () => {
      const unread = items.filter(a => a.dataset.alertLevel !== 'ok' && !seen.has(a.dataset.alertKey));
      items.forEach(a => a.classList.toggle('unread', !seen.has(a.dataset.alertKey)));
      badge.hidden = !unread.length;
      badge.textContent = unread.length > 9 ? '9+' : String(unread.length);
      return unread;
    };
    const readAll = () => { items.forEach(a => seen.add(a.dataset.alertKey)); save(); paint(); };
    const unread = paint();
    items.forEach(a => a.addEventListener('click', () => { seen.add(a.dataset.alertKey); save(); }));
    const all = $('[data-alert-readall]', box);
    if (all) all.addEventListener('click', e => { e.preventDefault(); readAll(); });
    const toast = $('#alert-toast');
    const newest = unread[0];
    const shown = 'cc-alert-toasted';
    let toasted = null;
    try { toasted = sessionStorage.getItem(shown); } catch (e) {}
    if (toast && newest && toasted !== newest.dataset.alertKey) {
      $('[data-toast-title]', toast).textContent = $('b', newest).textContent;
      $('[data-toast-text]', toast).textContent = $$('small', newest).map(x => x.textContent).join(' · ');
      $('[data-toast-link]', toast).href = newest.getAttribute('href');
      toast.hidden = false;
      try { sessionStorage.setItem(shown, newest.dataset.alertKey); } catch (e) {}
      const close = () => { toast.hidden = true; };
      $('[data-toast-close]', toast).addEventListener('click', close);
      $('[data-toast-link]', toast).addEventListener('click', () => { seen.add(newest.dataset.alertKey); save(); paint(); close(); });
    }
  })();

  $$('[data-print-now]').forEach(b => b.addEventListener('click', () => window.print()));

  /* Follow-up note on a failed result */
  (() => {
    const dlg = $('#fu-dlg');
    if (!dlg) return;
    const f = $('form', dlg);
    $$('[data-followup]').forEach(b => b.addEventListener('click', () => {
      let c;
      try { c = JSON.parse(b.dataset.followup); } catch (e) { return; }
      f.reset();
      ['service', 'serial', 'date', 'status', 'note', 'by'].forEach(k => { if (f.elements[k]) f.elements[k].value = c[k] || ''; });
      $('[data-fu-who]', dlg).textContent = c.serial + ' ' + c.name;
      $('[data-fu-clear]', dlg).hidden = !c.has;
      if (typeof dlg.showModal === 'function') dlg.showModal(); else dlg.setAttribute('open', '');
      f.elements.note.focus();
    }));
    $('[data-fu-cancel]', dlg).addEventListener('click', () => dlg.close());
  })();

  /* Customer master list: add / edit / delete dialog */
  (() => {
    const dlg = $('#cust-dlg');
    if (!dlg) return;
    const f = $('form', dlg);
    const keys = ['service', 'serial', 'accid', 'company', 'add_1', 'add_2', 'size', 'group', 'storage', 'bucket', 'items', 'retention', 'note'];
    /* only the storages that check the chosen service are offered */
    const forService = () => {
      const service = f.elements.service.value, picked = f.elements.storage.value;
      $$('option[data-for-service]', dlg).forEach(o => {
        const on = o.dataset.forService === service;
        o.hidden = o.disabled = !on;
      });
      pick(picked);
    };
    /* the same id can appear once per service: choose the one that is offered now */
    const pick = value => {
      const found = Array.from(f.elements.storage.options).find(o => o.value === value && !o.disabled);
      if (found) found.selected = true; else f.elements.storage.value = '';
      /* one bucket box per storage would be a long list: show the chosen one (or the group's own) */
      $$('label[data-storage]', dlg).forEach(l => {
        const chosen = f.elements.storage.value;
        const on = l.dataset.forService === f.elements.service.value &&
          (chosen ? l.dataset.storage === chosen : l.dataset.borrowed !== '1');
        l.hidden = !on;
        $('input', l).disabled = !on;
      });
    };
    f.elements.storage.addEventListener('change', () => pick(f.elements.storage.value));
    const testButton = $('[data-bucket-test]', dlg), testResult = $('[data-test-result]', dlg);
    testButton.addEventListener('click', () => {
      const body = new URLSearchParams(new FormData(f));
      body.set('action', 'testbucket');
      testButton.disabled = true;
      testResult.hidden = false; testResult.className = ''; testResult.textContent = 'กำลังทดสอบ…';
      fetch('/customers', { method: 'POST', body })
        .then(r => r.json())
        .then(r => { testResult.textContent = r.text; testResult.className = r.ok ? 'ok' : 'bad'; })
        .catch(() => { testResult.textContent = 'ทดสอบไม่สำเร็จ — โหลดหน้าใหม่แล้วลองอีกครั้ง'; testResult.className = 'bad'; })
        .finally(() => { testButton.disabled = false; });
    });
    f.elements.service.addEventListener('change', forService);
    const open = c => {
      f.reset();
      testResult.hidden = true;
      const edit = !!c;
      c = c || {};
      keys.forEach(k => { if (f.elements[k]) f.elements[k].value = c[k] !== undefined ? c[k] : (k === 'service' ? f.elements[k].value : ''); });
      Array.from(f.elements).filter(el => el.name.startsWith('bucket_')).forEach(el => { el.value = c[el.name] || ''; });
      f.elements.storage.value = '';
      forService();
      pick(c.storage || '');
      f.elements.orig_service.value = edit ? c.service : '';
      f.elements.orig_serial.value = edit ? c.serial : '';
      $('[data-cust-title]', dlg).textContent = edit ? 'แก้ไขลูกค้า ' + c.serial : 'เพิ่มลูกค้า';
      $('[data-cust-delete]', dlg).hidden = !edit;
      if (typeof dlg.showModal === 'function') dlg.showModal(); else dlg.setAttribute('open', '');
      f.elements[edit ? 'company' : 'serial'].focus();
    };
    $$('[data-cust-add]').forEach(b => b.addEventListener('click', () => open(null)));
    $$('[data-cust-edit]').forEach(b => b.addEventListener('click', () => {
      try { open(JSON.parse(b.dataset.custEdit)); } catch (e) { open(null); }
    }));
    $('[data-cust-cancel]', dlg).addEventListener('click', () => dlg.close());
    $$('[data-cust-purge]').forEach(b => b.addEventListener('click', e => {
      if (!window.confirm('ลบ ' + b.dataset.custPurge + ' ถาวร?\nชื่อ ที่อยู่ กลุ่ม และหมายเหตุจะหายและกู้คืนจากหน้าเว็บไม่ได้ (ประวัติผลตรวจยังอยู่)')) e.preventDefault();
    }));
    $('[data-cust-delete]', dlg).addEventListener('click', e => {
      if (!window.confirm('ลบ ' + f.elements.orig_serial.value + ' ออกจากแฟ้มหลัก?\n(ประวัติผลตรวจยังอยู่ และกู้คืนได้ภายหลัง)')) e.preventDefault();
    });
  })();

  /* Other cloud providers: preset fills endpoint / region / URL style; confirm before delete */
  (function () {
    const box = $('#providers');
    if (!box) return;
    let presets = {};
    try { presets = JSON.parse(box.dataset.presets || '{}'); } catch (e) { presets = {}; }
    $$('[data-provider-form]', box).forEach(f => {
      const sel = $('[data-preset]', f), region = $('[data-region]', f), ep = $('[data-endpoint]', f),
            style = $('[data-style]', f), help = $('[data-help]', f), label = $('[data-label]', f);
      const fill = (p, r) => (p.endpoint || '').replace('{region}', r || p.region || '');
      let last = ep.value;
      const update = changedPreset => {
        const p = presets[sel.value] || {};
        if (changedPreset) { region.value = p.region || ''; style.value = p.url_style || 'path'; label.placeholder = p.label || ''; }
        if (help) help.textContent = p.help || '';
        if (ep.value === last || changedPreset) { ep.value = fill(p, region.value); last = ep.value; }
      };
      sel.addEventListener('change', () => update(true));
      region.addEventListener('input', () => update(false));
    });
    $$('[data-confirm-msg]', box).forEach(b => b.addEventListener('click', e => {
      if (!window.confirm(b.dataset.confirmMsg)) e.preventDefault();
    }));
  })();

  /* Try a notification channel with the typed values, before saving */
  $$('[data-notify-test]').forEach(button => button.addEventListener('click', () => {
    const form = button.closest('form'), result = $('[data-notify-result]', button.parentElement);
    const body = new URLSearchParams(new FormData(form));
    body.set('action', 'testchannel');
    body.set('channel', button.dataset.notifyTest);
    button.disabled = true;
    result.hidden = false; result.className = ''; result.textContent = 'กำลังส่ง…';
    fetch('/settings', { method: 'POST', body })
      .then(r => r.json())
      .then(r => { result.textContent = r.text; result.className = r.ok ? 'ok' : 'bad'; })
      .catch(() => { result.textContent = 'ทดสอบไม่สำเร็จ — โหลดหน้าใหม่แล้วลองอีกครั้ง'; result.className = 'bad'; })
      .finally(() => { button.disabled = false; });
  }));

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

  /* Tick customers, then pause or resume them together */
  (() => {
    const form = $('#cust-bulk'), tables = $('#customer-tables');
    if (!form || !tables) return;
    const all = $('[data-pick-all]', form), label = $('[data-pick-count]', form);
    const boxes = () => $$('input[name=pick]', tables);
    const update = () => {
      const visible = boxes().filter(b => !b.closest('tr').hidden), n = visible.filter(b => b.checked).length;
      label.textContent = 'เลือก ' + n + ' ราย';
      all.checked = n > 0 && n === visible.length;
      all.indeterminate = n > 0 && n < visible.length;
    };
    all.addEventListener('change', () => {
      boxes().forEach(b => { b.checked = all.checked && !b.closest('tr').hidden; });
      update();
    });
    tables.addEventListener('change', update);
    tables.addEventListener('filtered', update);
    /* Enter in a box presses its own button, not the first button of the form (pause) */
    form.addEventListener('keydown', e => {
      if (e.key !== 'Enter' || e.target.tagName !== 'INPUT' || e.target.type === 'checkbox') return;
      e.preventDefault();
      const own = e.target.parentElement.querySelector('button');
      if (own) form.requestSubmit(own);
    });
    form.addEventListener('submit', e => {
      const n = boxes().filter(b => b.checked).length;
      const act = e.submitter && e.submitter.value, to = form.elements.bulk_storage;
      let ask = (act === 'pause' ? 'หยุดตรวจ ' : 'กลับมาตรวจ ') + n + ' ราย?';
      if (act === 'storage') ask = 'เปลี่ยนที่เก็บของ ' + n + ' ราย เป็น ' + to.options[to.selectedIndex].text + '?';
      const change = (what, v) => v ? 'เปลี่ยน' + what + 'ของ ' + n + ' ราย เป็น ' + v + '?'
        : 'ล้าง' + what + 'ของ ' + n + ' ราย?';
      if (act === 'bulk-group') ask = change('กลุ่ม', form.elements.bulk_group.value.trim());
      if (act === 'bulk-retention') ask = change('ระยะเวลาเก็บ', form.elements.bulk_retention.value.trim());
      if (act === 'bulk-year') {
        const year = form.elements.year_to;
        ask = 'เปลี่ยนปี ' + form.elements.year_from.value + ' ในโฟลเดอร์ Bucket ของ ' + n + ' ราย เป็น ' +
          year.options[year.selectedIndex].text + '?';
      }
      if (act === 'bulk-delete') ask = 'ลบลูกค้า ' + n + ' ราย? (กู้คืนได้จาก “ลูกค้าที่ลบแล้ว”)';
      if (!n) { window.alert('ยังไม่ได้เลือกลูกค้า'); e.preventDefault(); }
      else if (act === 'storage' && !to.value) { window.alert('ยังไม่ได้เลือกที่เก็บใหม่'); e.preventDefault(); }
      else if (!window.confirm(ask)) e.preventDefault();
    });
    update();
  })();

  /* Client-side table filter: text + status pills */
  $$('[data-filter-for]').forEach(bar => {
    const scope = document.getElementById(bar.dataset.filterFor);
    if (!scope) return;
    const input = $('input[type=search]', bar);
    const pills = $$('.pills button', bar);
    const count = $('[data-count]', bar);
    const group = $('[data-group-filter]', bar);
    const store = $('[data-storage-filter]', bar);
    let mode = 'all';
    const press = c => pills.forEach(x => x.setAttribute('aria-pressed', String(x === c)));
    /* saving a customer reloads the page: keep the chosen group, status and search for this tab */
    const keep = bar.dataset.filterFor === 'customer-tables' ? 'cust-filter' : '';
    if (keep) {
      let old = {};
      try { old = JSON.parse(sessionStorage.getItem(keep)) || {}; } catch (e) {}
      if (input && old.q) input.value = old.q;
      if (group && Array.from(group.options).some(o => o.value === old.group)) group.value = old.group;
      if (store && Array.from(store.options).some(o => o.value === old.store)) store.value = old.store;
      const pill = pills.find(c => c.dataset.mode === old.mode);
      if (pill) { mode = old.mode; press(pill); }
    }
    /* A search that shows nothing says why: hidden by a filter, or deleted (and can be restored) */
    const find = (q, shown) => {
      const hint = $('[data-find-hint]'), box = $('.cust-deleted');
      let gone = 0;
      $$('li[data-gone]').forEach(li => {
        li.hidden = !!q && !li.textContent.toLocaleLowerCase('th').includes(q);
        if (!li.hidden && q) gone++;
      });
      if (box && gone) box.open = true;
      if (!hint) return;
      hint.hidden = !q || shown > 0;
      if (hint.hidden) return;
      const hiddenRows = $$('tbody tr[data-status]', scope).filter(tr => tr.textContent.toLocaleLowerCase('th').includes(q)).length;
      $('span', hint).textContent = hiddenRows ? 'พบ ' + hiddenRows + ' ราย แต่ตัวกรองซ่อนอยู่'
        : gone ? 'ลูกค้านี้ถูกลบ — ติ๊กในรายการด้านบน แล้วกด “กู้คืนที่เลือก”'
        : 'ไม่มีในแฟ้มลูกค้า — อาจถูกลบถาวรแล้ว';
      $('[data-find-clear]', hint).hidden = !hiddenRows;
    };
    const apply = () => {
      const q = (input ? input.value : '').trim().toLocaleLowerCase('th');
      let shown = 0;
      $$('tbody tr[data-status]', scope).forEach(tr => {
        const okText = !q || tr.textContent.toLocaleLowerCase('th').includes(q);
        const okMode = mode === 'all' || tr.dataset.status === mode;
        const okGroup = !group || !group.value || tr.dataset.group === group.value;
        const okStore = !store || !store.value || tr.dataset.storage === store.value;
        tr.hidden = !(okText && okMode && okGroup && okStore);
        const tick = $('input[name=pick]', tr);
        if (tick && tr.hidden && tick.checked) tick.checked = false;   /* never act on a row that is out of sight */
        if (!tr.hidden) shown++;
      });
      $$('.service-table', scope).forEach(t => {
        const visible = $$('tbody tr[data-status]:not([hidden])', t).length;
        const none = $('.noresult', t);
        if (none) none.hidden = visible > 0;
      });
      if (count) count.textContent = 'แสดง ' + shown + ' รายการ';
      if (keep) find(q, shown);
      scope.dispatchEvent(new Event('filtered'));
      if (keep) {
        try {
          sessionStorage.setItem(keep, JSON.stringify({ q: input ? input.value : '', mode, group: group ? group.value : '',
            store: store ? store.value : '' }));
        } catch (e) {}
      }
    };
    pills.forEach(c => c.addEventListener('click', () => {
      mode = c.dataset.mode;
      press(c);
      apply();
    }));
    if (input) input.addEventListener('input', apply);
    if (group) group.addEventListener('change', apply);
    if (store) store.addEventListener('change', apply);
    const clear = keep && $('[data-find-clear]');
    if (clear) clear.addEventListener('click', () => {
      if (group) group.value = '';
      if (store) store.value = '';
      mode = 'all';
      press(pills.find(c => c.dataset.mode === 'all'));
      apply();
    });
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

  /* Charts: four views (counts, pass rate, calendar, top failing customers), small multiples per service,
     hover/keyboard tooltips, and a table view under each chart. Labels come from data: textContent only. */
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
    const state = {view: 'count', period: 'day', source: grand('ledger') > 0 || grand('auto') === 0 ? 'ledger' : 'auto'};
    const HEAT = ['#ec9d94', '#de7166', '#c4443c', '#932622'];   /* validated one-hue ordinal ramp */
    const HEAT_BINS = [[0.05, '≤ 5%'], [0.10, '≤ 10%'], [0.20, '≤ 20%'], [Infinity, '> 20%']];
    const ZERO = '#dfe6ec', NODATA = '#f3f5f7', RATE = '#0e6b5e';
    const VIEW_NOTE = {
      count: 'จำนวนรายการผ่านและไม่ผ่านในแต่ละช่วง',
      rate: 'อัตราผ่าน (%) ในแต่ละช่วง — ช่วงที่ไม่มีข้อมูลเส้นจะขาด แกนตั้งไม่ได้เริ่มที่ 0',
      calendar: 'หนึ่งช่องคือหนึ่งวัน ย้อนหลัง 53 สัปดาห์ สียิ่งเข้มยิ่งมีสัดส่วนไม่ผ่านสูง',
      top: 'ลูกค้าที่มีรายการไม่ผ่านมากที่สุด 10 อันดับในช่วงที่เลือก',
    };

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
    const heatColor = (p, f) => {
      if (!p && !f) return NODATA;
      if (!f) return ZERO;
      const rate = f / (p + f);
      return HEAT[HEAT_BINS.findIndex(([limit]) => rate <= limit)];
    };

    /* tooltip: first line is the period, then rows of [color, value, label], then an optional footer */
    const tipShow = (tip, x, y, W, title, rows, foot) => {
      tip.replaceChildren(div('t', title));
      rows.forEach(([color, value, label]) => {
        const row = div('row'), key = document.createElement('i'), b = document.createElement('b'), s = document.createElement('span');
        key.style.background = color; b.textContent = value; s.textContent = label;
        row.append(key, b, s); tip.appendChild(row);
      });
      if (foot) tip.appendChild(div('t', foot));
      tip.hidden = false;
      tip.style.left = Math.min(Math.max(x, 80), W - 80) + 'px';
      tip.style.top = Math.max(y, 96) + 'px';
    };
    /* one tab stop per chart; arrow keys move between items */
    const roving = (items, keys) => {
      if (!items.length) return;
      let at = items.length - 1;
      items[at].setAttribute('tabindex', '0');
      items.forEach((item, i) => item.addEventListener('keydown', e => {
        const next = keys(e.key, i);
        if (next == null || next < 0 || next >= items.length) return;
        e.preventDefault();
        items[at].setAttribute('tabindex', '-1'); at = next;
        items[at].setAttribute('tabindex', '0'); items[at].focus();
      }));
    };
    const linear = (key, i, last) => ({ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: last})[key];
    const hook = (node, show, hide) => {
      node.addEventListener('pointerenter', show); node.addEventListener('pointerleave', hide);
      node.addEventListener('focus', show); node.addEventListener('blur', hide);
    };
    let printWidth = 0;
    const frame = (plot, H, minW = 0) => {
      const W = printWidth ? Math.max(printWidth, minW) : Math.max(plot.clientWidth, 280, minW);
      const svg = el('svg', {viewBox: `0 0 ${W} ${H}`, width: W, height: H}, plot);
      svg.style.height = H + 'px';
      const tip = div('chart-tip'); tip.hidden = true; tip.setAttribute('role', 'status');
      plot.appendChild(tip);
      return {W, svg, tip};
    };
    const yAxis = (svg, m, W, base, ih, ticks, step, label, lo = 0) => {
      const grid = el('g', {class: 'grid'}, svg);
      for (let i = 0; i <= ticks; i++) {
        const v = lo + step * i, y = base - ih * i / ticks;
        if (i) el('line', {x1: m.l, x2: W - m.r, y1: y, y2: y}, grid);
        el('text', {x: m.l - 8, y: y + 4, 'text-anchor': 'end'}, svg).textContent = label(v);
      }
      el('line', {class: 'baseline', x1: m.l, x2: W - m.r, y1: base, y2: base}, svg);
    };
    const legend = (card, items) => {
      const box = $('[data-legend]', card);
      box.replaceChildren();
      items.forEach(([kind, color, text]) => {
        const s = document.createElement('span'), i = document.createElement('i');
        i.className = kind === 'line' ? 'sw line' : 'sw';
        i.style.background = color;
        if (kind === 'none') i.style.boxShadow = 'inset 0 0 0 1px #c3ccd6';
        s.append(i, document.createTextNode(text));
        box.appendChild(s);
      });
    };

    /* View 1: stacked pass/fail columns */
    const drawCount = (card, plot, d, series, colors) => {
      legend(card, [['bar', colors.pass, 'ผ่าน'], ['bar', colors.fail, 'ไม่ผ่าน']]);
      const H = 250, m = {t: 14, r: 6, b: 30, l: 48}, {W, svg, tip} = frame(plot, H);
      const iw = W - m.l - m.r, ih = H - m.t - m.b, base = m.t + ih;
      const {step, ticks} = niceAxis(Math.max(...series.map(([p, f]) => p + f))), top = step * ticks;
      yAxis(svg, m, W, base, ih, ticks, step, v => v >= 10000 ? fmt(v / 1000) + 'K' : fmt(v));
      const n = series.length, band = iw / n, bw = Math.min(24, Math.max(3, band * 0.62));
      const every = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(iw / 58))));
      const cols = series.map(([p, f], i) => {
        const cx = m.l + band * i + band / 2, x = cx - bw / 2;
        const hp = p ? Math.max(1.5, ih * p / top) : 0, hf = f ? Math.max(1.5, ih * f / top) : 0, gap = p && f ? 2 : 0;
        const col = el('g', {class: 'col', tabindex: '-1', role: 'img', 'aria-label': `${d.full[i]}: ผ่าน ${p} ไม่ผ่าน ${f}`}, svg);
        el('rect', {class: 'hit', x: m.l + band * i, y: m.t, width: band, height: ih, rx: 4}, col);
        if (p && f) el('rect', {fill: colors.pass, x, y: base - hp, width: bw, height: hp}, col);
        else if (p) el('path', {fill: colors.pass, d: topRound(x, base - hp, bw, hp)}, col);
        if (f) el('path', {fill: colors.fail, d: topRound(x, base - hp - gap - hf, bw, hf)}, col);
        if ((n - 1 - i) % every === 0) el('text', {x: cx, y: H - 9, 'text-anchor': 'middle'}, svg).textContent = d.labels[i];
        hook(col, () => tipShow(tip, cx, base - hp - gap - hf - 10, W, d.full[i],
          [[colors.pass, fmt(p), 'ผ่าน'], [colors.fail, fmt(f), 'ไม่ผ่าน']],
          p + f ? `รวม ${fmt(p + f)} · ผ่าน ${pct(p, p + f)}` : 'ไม่มีรายการ'), () => { tip.hidden = true; });
        return col;
      });
      roving(cols, (k, i) => linear(k, i, cols.length - 1));
    };

    /* View 2: pass-rate line with crosshair */
    const drawRate = (card, plot, d, series) => {
      legend(card, [['line', RATE, 'อัตราผ่าน (%)']]);
      const H = 250, m = {t: 18, r: 44, b: 30, l: 48}, {W, svg, tip} = frame(plot, H);
      const iw = W - m.l - m.r, ih = H - m.t - m.b, base = m.t + ih;
      const rates = series.map(([p, f]) => p + f ? p * 100 / (p + f) : null);
      const known = rates.filter(v => v != null);
      const minRate = Math.min(...known);
      const step = minRate >= 80 ? 5 : minRate >= 50 ? 10 : 20;
      const lo = Math.max(0, Math.floor((minRate - 1) / step) * step), ticks = (100 - lo) / step;
      yAxis(svg, m, W, base, ih, ticks, step, v => v + '%', lo);
      const n = series.length, band = iw / n;
      const X = i => m.l + band * i + band / 2, Y = v => base - ih * (v - lo) / (100 - lo);
      const every = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(iw / 58))));
      for (let i = 0; i < n; i++) if ((n - 1 - i) % every === 0) el('text', {x: X(i), y: H - 9, 'text-anchor': 'middle'}, svg).textContent = d.labels[i];
      /* segments break where a bucket has no data */
      let seg = [];
      const flush = () => {
        if (seg.length > 1) {
          const line = seg.map(([x, y], j) => `${j ? 'L' : 'M'}${x},${y}`).join('');
          el('path', {d: `${line}L${seg[seg.length - 1][0]},${base}L${seg[0][0]},${base}Z`, fill: RATE, 'fill-opacity': '0.1'}, svg);
          el('path', {d: line, fill: 'none', stroke: RATE, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round'}, svg);
        } else if (seg.length === 1) {
          el('circle', {cx: seg[0][0], cy: seg[0][1], r: 3, fill: RATE}, svg);
        }
        seg = [];
      };
      rates.forEach((v, i) => { if (v == null) flush(); else seg.push([X(i), Y(v)]); });
      flush();
      /* end marker + direct label on the latest known value */
      const last = rates.map((v, i) => [v, i]).filter(([v]) => v != null).pop();
      if (last) {
        el('circle', {cx: X(last[1]), cy: Y(last[0]), r: 4.5, fill: RATE, stroke: '#fff', 'stroke-width': 2}, svg);
        el('text', {x: X(last[1]) + 8, y: Y(last[0]) + 4, class: 'endlabel'}, svg).textContent = Math.round(last[0]) + '%';
      }
      const cross = el('line', {class: 'crosshair', y1: m.t, y2: base, x1: 0, x2: 0, visibility: 'hidden'}, svg);
      const dot = el('circle', {r: 4.5, fill: RATE, stroke: '#fff', 'stroke-width': 2, cx: 0, cy: 0, visibility: 'hidden'}, svg);
      const show = i => {
        const [p, f] = series[i], v = rates[i];
        cross.setAttribute('x1', X(i)); cross.setAttribute('x2', X(i)); cross.setAttribute('visibility', 'visible');
        if (v != null) { dot.setAttribute('cx', X(i)); dot.setAttribute('cy', Y(v)); dot.setAttribute('visibility', 'visible'); }
        else dot.setAttribute('visibility', 'hidden');
        tipShow(tip, X(i), v != null ? Y(v) - 12 : m.t + 40, W, d.full[i],
          v != null ? [[RATE, (Math.round(v * 10) / 10) + '%', 'ผ่าน']] : [], v != null ? `ผ่าน ${fmt(p)} จาก ${fmt(p + f)}` : 'ไม่มีข้อมูล');
      };
      const hide = () => { tip.hidden = true; cross.setAttribute('visibility', 'hidden'); dot.setAttribute('visibility', 'hidden'); };
      const cols = series.map((_, i) => {
        const g = el('g', {class: 'col', tabindex: '-1', role: 'img',
          'aria-label': `${d.full[i]}: ${rates[i] == null ? 'ไม่มีข้อมูล' : 'ผ่าน ' + Math.round(rates[i]) + '%'}`}, svg);
        el('rect', {class: 'hit', x: m.l + band * i, y: m.t, width: band, height: ih}, g);
        hook(g, () => show(i), hide);
        return g;
      });
      roving(cols, (k, i) => linear(k, i, cols.length - 1));
    };

    /* View 3: calendar heatmap, weeks as columns, Monday..Sunday as rows */
    const drawCalendar = (card, plot, d, series) => {
      legend(card, [['none', NODATA, 'ไม่มีข้อมูล'], ['bar', ZERO, 'ไม่มีรายการไม่ผ่าน'],
        ...HEAT_BINS.map(([, text], i) => ['bar', HEAT[i], 'ไม่ผ่าน ' + text])]);
      const weeks = Math.ceil(series.length / 7), m = {t: 20, r: 4, b: 4, l: 26};
      const W0 = printWidth || Math.max(plot.clientWidth, 280), cell = Math.max(10, Math.min(16, Math.floor((W0 - m.l - m.r) / weeks) - 2));
      const H = m.t + 7 * (cell + 2) + m.b, {W, svg, tip} = frame(plot, H, m.l + weeks * (cell + 2) + m.r);
      requestAnimationFrame(() => { plot.scrollLeft = plot.scrollWidth; });
      ['จ', '', 'พ', '', 'ศ', '', 'อา'].forEach((t, r) => {
        if (t) el('text', {x: 0, y: m.t + r * (cell + 2) + cell - 1}, svg).textContent = t;
      });
      let lastMonth = '';
      const cells = series.map(([p, f], i) => {
        const w = Math.floor(i / 7), r = i % 7, x = m.l + w * (cell + 2), y = m.t + r * (cell + 2);
        if (r === 0 && d.labels[i] !== lastMonth) {
          lastMonth = d.labels[i];
          if (w < weeks - 1) el('text', {x, y: m.t - 7}, svg).textContent = d.labels[i];
        }
        const g = el('g', {class: 'col', tabindex: '-1', role: 'img',
          'aria-label': `${d.full[i]}: ${p + f ? `ผ่าน ${p} ไม่ผ่าน ${f}` : 'ไม่มีข้อมูล'}`}, svg);
        el('rect', {x: x - 1, y: y - 1, width: cell + 2, height: cell + 2, fill: 'transparent'}, g);
        const box = el('rect', {x, y, width: cell, height: cell, rx: 2, fill: heatColor(p, f), class: 'heat'}, g);
        if (!p && !f) { box.setAttribute('stroke', '#dde3ea'); box.setAttribute('stroke-width', '1'); }
        hook(g, () => tipShow(tip, x + cell / 2, y - 8, W, d.full[i],
          p + f ? [['#2aa874', fmt(p), 'ผ่าน'], ['#c23b33', fmt(f), 'ไม่ผ่าน']] : [],
          p + f ? `ไม่ผ่าน ${pct(f, p + f)}` : 'ไม่มีข้อมูล'), () => { tip.hidden = true; });
        return g;
      });
      roving(cells, (k, i) => ({ArrowRight: i + 7, ArrowLeft: i - 7, ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: cells.length - 1})[k]);
    };

    /* View 4: top failing customers as a ranked horizontal bar list (HTML) */
    const drawTop = (card, plot, rows, colors) => {
      legend(card, [['bar', colors.fail, 'จำนวนรายการไม่ผ่าน']]);
      const list = document.createElement('ol');
      list.className = 'toplist';
      const max = Math.max(...rows.map(r => r[2]));
      rows.forEach(([serial, name, fails, total]) => {
        const li = document.createElement('li');
        li.tabIndex = 0;
        li.setAttribute('aria-label', `${serial} ${name}: ไม่ผ่าน ${fails} จาก ${total} รายการ`);
        li.title = `${serial} ${name} · ไม่ผ่าน ${fails} จาก ${total} (${pct(fails, total)})`;
        const who = div('who'), s = document.createElement('b'), nm = document.createElement('span');
        s.textContent = serial; nm.textContent = name;
        who.append(s, nm);
        const track = div('track'), bar = document.createElement('i');
        bar.style.width = Math.max(2, fails * 100 / max) + '%'; bar.style.background = colors.fail;
        track.appendChild(bar);
        li.append(who, track, div('val', fmt(fails)));
        list.appendChild(li);
      });
      plot.appendChild(list);
    };

    const table = (card, head, rows) => {
      const t = document.createElement('table');
      const hr = t.createTHead().insertRow();
      head.forEach(h => { const th = document.createElement('th'); th.textContent = h; hr.appendChild(th); });
      const tb = t.createTBody();
      rows.forEach(r => { const tr = tb.insertRow(); r.forEach((v, j) => { const c = tr.insertCell(); c.textContent = v; if (j && /^[\d,.%]+$/.test(v)) c.className = 'num'; }); });
      if (!rows.length) { const c = tb.insertRow().insertCell(); c.colSpan = head.length; c.className = 'noresult'; c.textContent = 'ไม่มีข้อมูลในช่วงนี้'; }
      $('[data-table]', card).replaceChildren(t);
    };

    const draw = card => {
      const service = card.dataset.service, src = chartData[state.source];
      const period = state.view === 'calendar' ? 'calendar' : state.period;
      const d = src[period], series = d.series[service];
      const plot = $('[data-plot]', card);
      const colors = {pass: getComputedStyle(card).getPropertyValue('--c-pass').trim(), fail: getComputedStyle(card).getPropertyValue('--c-fail').trim()};
      plot.replaceChildren();
      let sp = 0, sf = 0;
      series.forEach(([p, f]) => { sp += p; sf += f; });
      const sum = sp + sf;
      $('[data-rate]', card).textContent = sum ? pct(sp, sum) : '–';
      $('[data-totals]', card).textContent = sum ? `ผ่าน ${fmt(sp)} · ไม่ผ่าน ${fmt(sf)} · รวม ${fmt(sum)}` : 'ไม่มีข้อมูลในช่วงนี้';
      const filled = series.map((v, i) => [d.full[i], ...v]).filter(([, p, f]) => p + f).reverse();
      if (state.view === 'top') {
        const rows = src.top[state.period][service];
        table(card, ['Serial', 'ลูกค้า', 'ไม่ผ่าน', 'ทั้งหมด', '% ไม่ผ่าน'],
          rows.map(([s, n, f, t]) => [s, n, fmt(f), fmt(t), pct(f, t)]));
        if (!rows.length) { legend(card, []); plot.appendChild(div('empty', sum ? 'ไม่มีลูกค้าที่ไม่ผ่านในช่วงนี้' : 'ไม่มีข้อมูลในช่วงนี้')); return; }
        drawTop(card, plot, rows, colors);
        return;
      }
      if (state.view === 'rate') table(card, ['ช่วง', '% ผ่าน', 'ผ่าน', 'รวม'], filled.map(([l, p, f]) => [l, pct(p, p + f), fmt(p), fmt(p + f)]));
      else table(card, ['ช่วง', 'ผ่าน', 'ไม่ผ่าน', 'รวม', '% ผ่าน'], filled.map(([l, p, f]) => [l, fmt(p), fmt(f), fmt(p + f), pct(p, p + f)]));
      if (!sum) { legend(card, []); plot.appendChild(div('empty', 'ไม่มีข้อมูลในช่วงนี้ — ลองเปลี่ยนช่วงเวลาหรือแหล่งข้อมูล')); return; }
      if (state.view === 'rate') drawRate(card, plot, d, series);
      else if (state.view === 'calendar') drawCalendar(card, plot, d, series);
      else drawCount(card, plot, d, series, colors);
    };

    const cards = $$('.chart-card', chartRoot);
    const periodGroup = $('[data-chart-period]', chartRoot);
    const drawAll = () => {
      const calendar = state.view === 'calendar';
      chartRoot.classList.toggle('is-calendar', calendar);
      const d = chartData[state.source][calendar ? 'calendar' : state.period];
      $('[data-chart-range]', chartRoot).textContent = d.full[0] + ' – ' + d.full[d.full.length - 1];
      $('[data-chart-note]', chartRoot).textContent = VIEW_NOTE[state.view] + ' · ชี้หรือกด Tab แล้วใช้ปุ่มลูกศรเพื่อดูตัวเลข';
      $$('button', periodGroup).forEach(b => { b.disabled = calendar; });
      periodGroup.title = calendar ? 'มุมมองปฏิทินแสดง 53 สัปดาห์ล่าสุดเสมอ' : '';
      cards.forEach(draw);
    };
    [['[data-chart-view]', 'view'], ['[data-chart-period]', 'period'], ['[data-chart-source]', 'source']].forEach(([sel, key]) => {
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
    window.addEventListener('resize', () => { if (printWidth) return; clearTimeout(resizeTimer); resizeTimer = setTimeout(drawAll, 150); });
    /* A4 portrait content is about 700px wide; printed charts are stacked one per row */
    window.addEventListener('cc:print', () => { printWidth = 680; drawAll(); });
    window.addEventListener('cc:print-done', () => { printWidth = 0; drawAll(); });
    drawAll();
  }

  /* Print report: choose sections, stamp the print time, redraw charts at paper width */
  const printDlg = $('#print-dlg');
  const printedAt = $('[data-printed-at]');
  const stamp = () => {
    if (printedAt) printedAt.textContent = 'พิมพ์เมื่อ ' + new Date().toLocaleString('th-TH', {dateStyle: 'medium', timeStyle: 'short'});
  };
  window.addEventListener('beforeprint', () => { stamp(); window.dispatchEvent(new Event('cc:print')); });
  window.addEventListener('afterprint', () => window.dispatchEvent(new Event('cc:print-done')));
  if (printDlg) {
    const boxes = $$('input[name="part"]', printDlg);
    const error = $('.print-error', printDlg);
    $$('[data-print]').forEach(b => b.addEventListener('click', () => {
      error.hidden = true;
      if (typeof printDlg.showModal === 'function') printDlg.showModal(); else window.print();
    }));
    $('[data-print-cancel]', printDlg).addEventListener('click', () => printDlg.close());
    boxes.forEach(b => b.addEventListener('change', () => { error.hidden = true; }));
    $('#print-form').addEventListener('submit', e => {
      e.preventDefault();
      const on = new Set(boxes.filter(b => b.checked).map(b => b.value));
      if (!on.size) { error.hidden = false; return; }
      $$('.print-part').forEach(p => p.classList.toggle('is-off', !on.has(p.dataset.part)));
      printDlg.close();
      setTimeout(() => window.print(), 50);
    });
    window.addEventListener('afterprint', () => $$('.print-part').forEach(p => p.classList.remove('is-off')));
  }

  /* Saving a customer reloads the page: put the row that was worked on back where it was on the screen */
  (() => {
    const KEY = 'cust-pos';
    const wraps = () => $$('#customer-tables .tablewrap');       /* each table scrolls inside its own box */
    const rowOf = id => {
      const box = id && $('#customer-tables input[name=pick][value="' + CSS.escape(id) + '"]');
      return box ? box.closest('tr') : null;
    };
    window.addEventListener('submit', e => {
      const form = e.target;
      if (e.defaultPrevented || form.getAttribute('action') !== '/customers') return;
      let id = '';
      if (form.classList.contains('cust-form')) id = form.elements.service.value + '|' + form.elements.serial.value;
      else { const first = $('#customer-tables tr:not([hidden]) input[name=pick]:checked'); id = first ? first.value : ''; }
      const row = rowOf(id);
      try {
        sessionStorage.setItem(KEY, JSON.stringify({ id, top: row ? row.getBoundingClientRect().top : 0,
          y: window.scrollY, inner: wraps().map(w => w.scrollTop), at: Date.now() }));
      } catch (err) {}
    });
    let saved = null;
    try { saved = JSON.parse(sessionStorage.getItem(KEY)); sessionStorage.removeItem(KEY); } catch (err) {}
    if (!saved || location.hash !== '#customers' || Date.now() - saved.at > 30000) return;
    /* drop "#customers" so the browser does not then scroll to the top of the section, and jump without animation */
    history.replaceState(null, '', location.pathname + location.search);
    history.scrollRestoration = 'manual';
    document.documentElement.style.scrollBehavior = 'auto';
    const restore = () => {
      wraps().forEach((w, i) => { w.scrollTop = (saved.inner || [])[i] || 0; });
      const row = rowOf(saved.id);       /* deleted or filtered out: fall back to the old scroll position */
      const to = row && !row.hidden ? window.scrollY + row.getBoundingClientRect().top - saved.top : saved.y;
      window.scrollTo({ top: to, behavior: 'instant' });
    };
    window.addEventListener('load', () => requestAnimationFrame(() => {
      restore();
      const done = () => { restore(); document.documentElement.style.scrollBehavior = ''; };
      if (document.fonts) document.fonts.ready.then(done); else done();   /* the web font can change row heights */
    }));
  })();

  (() => {
    const all = $('[data-gone-all]');
    if (all) all.addEventListener('change', () => {
      $$('input[name=gone]').forEach(b => { b.checked = all.checked && !b.closest('li').hidden; });
    });
  })();

  /* "Open that customer" link from the already-exists page: show the row and its edit dialog */
  (() => {
    const params = new URLSearchParams(location.search), id = params.get('edit');
    if (!id) return;
    params.delete('edit');
    history.replaceState(null, '', location.pathname + (params.toString() ? '?' + params : '') + location.hash);
    const tick = $('#customer-tables input[name=pick][value="' + CSS.escape(id) + '"]');
    const bar = $('[data-filter-for="customer-tables"]');
    if (!tick || !bar) return;
    const input = $('input[type=search]', bar);
    ['[data-group-filter]', '[data-storage-filter]'].forEach(s => { const el = $(s, bar); if (el) el.value = ''; });
    const all = $('[data-mode=all]', bar);
    if (all) all.click();
    input.value = id.split('|')[1];
    input.dispatchEvent(new Event('input'));
    const row = tick.closest('tr');
    window.addEventListener('load', () => {
      row.scrollIntoView({ block: 'center' });
      const button = $('[data-cust-edit]', row);
      if (button) button.click();
    });
  })();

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
