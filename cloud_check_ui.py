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
