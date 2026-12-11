"""Visual system for the Cloud daily-check dashboard.

Design notes
- One family (IBM Plex Sans Thai) with tabular numerals for counts.
- Cool paper background, slate ink, a single steel-blue accent; pass/fail/
  pending colours are reserved for status only.
- The memorable element is the per-service "tape": one cell per customer,
  so a failure is visible before any number is read.
"""

STYLE = '''<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Thai:wght@400;500;600;700&display=swap');
:root{
  --paper:#eef1f0;--surface:#ffffff;--sunk:#f5f7f6;--ink:#1d2b36;--muted:#5b6b75;--line:#d4dbdd;
  --accent:#2b5c8a;--accent-soft:#e3ecf4;--pass:#2f7d5b;--pass-soft:#e2f1ea;--fail:#c2413a;--fail-soft:#fbe7e5;
  --pending:#a86c12;--pending-soft:#fbf0dc;--focus:#e09b2d;--radius-lg:12px;--radius-sm:6px;
  color-scheme:light dark;
}
@media (prefers-color-scheme:dark){:root{
  --paper:#141b20;--surface:#1c252c;--sunk:#222d35;--ink:#e3e9ec;--muted:#9aa9b2;--line:#33414b;
  --accent:#8db8e0;--accent-soft:#233646;--pass:#5cc192;--pass-soft:#1d3a2e;--fail:#f07f77;--fail-soft:#40221f;
  --pending:#e8b155;--pending-soft:#3d301a;
}}
*{box-sizing:border-box}
html{scroll-behavior:smooth;-webkit-text-size-adjust:100%}
@media (prefers-reduced-motion:reduce){html{scroll-behavior:auto}*{transition:none!important;animation:none!important}}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 "IBM Plex Sans Thai","Noto Sans Thai",system-ui,sans-serif;font-variant-numeric:tabular-nums}
a{color:var(--accent);text-underline-offset:3px}
:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.skip{position:absolute;left:-999px;top:8px;background:var(--surface);padding:8px 12px;border-radius:var(--radius-sm);z-index:30}
.skip:focus{left:8px}
.wrap{max-width:1180px;margin:0 auto;padding:0 24px}
h1,h2,h3{line-height:1.25;margin:0}
p{margin:0}

/* Top bar */
.topbar{background:var(--surface);border-bottom:1px solid var(--line);position:sticky;top:0;z-index:20}
.topbar .wrap{display:flex;align-items:center;gap:20px;min-height:64px;flex-wrap:wrap}
.brand{display:flex;flex-direction:column;margin-right:auto;padding:8px 0}
.brand h1{font-size:1.15rem;font-weight:700}
.brand span{font-size:.85rem;color:var(--muted)}
.jump{display:flex;gap:4px}
.jump a{text-decoration:none;color:var(--ink);font-weight:500;padding:6px 12px;border-radius:var(--radius-sm)}
.jump a:hover{background:var(--accent-soft)}

/* Date navigator */
.daynav{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:8px 0}
.daynav a.step{display:inline-grid;place-items:center;width:40px;height:40px;border:1px solid var(--line);border-radius:var(--radius-sm);text-decoration:none;color:var(--ink);font-size:1.1rem}
.daynav a.step:hover{background:var(--accent-soft)}
.daynav a.step[aria-disabled="true"]{opacity:.35;pointer-events:none}
.daynav form{display:flex;gap:6px}
input,select,button{font:inherit;color:var(--ink);min-height:40px;padding:7px 11px;border:1px solid var(--line);border-radius:var(--radius-sm);background:var(--surface)}
input:hover,select:hover{border-color:var(--muted)}
button{cursor:pointer;font-weight:600;background:var(--accent);border-color:var(--accent);color:#fff;padding:7px 18px}
@media (prefers-color-scheme:dark){button{color:#0f1a22}}
button:hover{filter:brightness(1.08)}
button.quiet{background:var(--surface);color:var(--ink);border-color:var(--line)}

main{padding:28px 0 48px}
.headline{display:flex;align-items:baseline;justify-content:space-between;gap:16px;flex-wrap:wrap;margin-bottom:18px}
.headline h2{font-size:clamp(1.5rem,3.2vw,2.1rem);font-weight:700;letter-spacing:-.01em}
.headline p{color:var(--muted);max-width:60ch}

/* Service verdict panels */
.verdicts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.verdict{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius-lg);padding:20px 22px;min-width:0}
.verdict header{display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin-bottom:12px}
.verdict h3{font-size:1.2rem}
.verdict time{font-size:.85rem;color:var(--muted)}
.state{display:inline-block;font-size:.85rem;font-weight:600;padding:2px 10px;border-radius:999px}
.state.pass{background:var(--pass-soft);color:var(--pass)}
.state.fail{background:var(--fail-soft);color:var(--fail)}
.state.pending{background:var(--pending-soft);color:var(--pending)}
.counts{display:flex;gap:28px;margin:4px 0 16px;flex-wrap:wrap}
.counts div{display:flex;flex-direction:column}
.counts b{font-size:2rem;line-height:1.1;font-weight:700}
.counts span{font-size:.85rem;color:var(--muted)}
.counts .fail b{color:var(--fail)}
.counts .pass b{color:var(--pass)}
.tape{display:flex;flex-wrap:wrap;gap:3px;padding:10px;background:var(--sunk);border-radius:var(--radius-sm)}
.tape a{display:block;width:14px;height:22px;border-radius:2px;background:var(--pass)}
.tape a.fail{background:var(--fail)}
.tape a:hover{transform:scaleY(1.15)}
.tape-legend{font-size:.82rem;color:var(--muted);margin-top:8px}
.verdict .empty{color:var(--muted);margin-top:4px}
.verdict .error{margin-top:12px;padding:10px 12px;border-radius:var(--radius-sm);background:var(--pending-soft);color:var(--pending);font-size:.92rem}

/* Generic blocks */
.block{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius-lg);padding:22px;margin-top:20px;min-width:0;scroll-margin-top:84px}
.block>h2{font-size:1.3rem;margin-bottom:6px}
.block>.lead{color:var(--muted);margin-bottom:14px;max-width:72ch}
.block h3{font-size:1.05rem;margin:22px 0 10px}

/* Attention list */
.attention{border-left:4px solid var(--fail)}
.attention.clear{border-left-color:var(--pass)}
.attention ul{list-style:none;margin:0;padding:0;display:grid;gap:8px}
.attention li{display:grid;grid-template-columns:120px 150px 1fr;gap:12px;padding:10px 12px;border-radius:var(--radius-sm);background:var(--fail-soft);align-items:baseline}
.attention li span:first-child{font-weight:600}
.attention .svc{font-size:.85rem;color:var(--muted)}

/* Table toolbar + tables */
.toolbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:6px 0 12px}
.toolbar input[type=search]{flex:1 1 240px}
.chips{display:flex;gap:4px;padding:3px;background:var(--sunk);border-radius:8px}
.chips button{background:transparent;color:var(--muted);border:0;min-height:34px;padding:4px 14px;font-weight:500}
.chips button[aria-pressed="true"]{background:var(--surface);color:var(--ink);font-weight:600;box-shadow:0 0 0 1px var(--line)}
.tablewrap{overflow-x:auto;border:1px solid var(--line);border-radius:var(--radius-sm)}
table{border-collapse:collapse;width:100%;font-size:.92rem}
th,td{text-align:left;vertical-align:top;padding:9px 12px;border-bottom:1px solid var(--line)}
th{white-space:nowrap;background:var(--sunk);font-weight:600;position:sticky;top:0}
tbody tr:last-child td{border-bottom:0}
tbody tr:hover{background:var(--sunk)}
tbody tr:target{background:var(--accent-soft)}
td.num{text-align:right}
.ledger td{white-space:nowrap}
.ledger td.wrap-any{white-space:normal;min-width:200px}
td.wrap-any{overflow-wrap:anywhere;min-width:180px}
.tag{font-weight:600;white-space:nowrap}
.tag.pass{color:var(--pass)}
.tag.fail{color:var(--fail)}
.noresult{color:var(--muted);padding:14px 12px}
.service-table+.service-table{margin-top:26px}

/* Ledger period summary */
.tabs{display:flex;gap:2px;border-bottom:1px solid var(--line)}
.tabs button{background:transparent;color:var(--muted);border:0;border-bottom:3px solid transparent;border-radius:0;padding:8px 18px;font-weight:500}
.tabs button[aria-selected="true"]{color:var(--accent);border-bottom-color:var(--accent);font-weight:600}
.panel{padding:16px 0 4px}
.panel[hidden]{display:none}
.summary{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.summary article{border:1px solid var(--line);border-radius:var(--radius-sm);padding:14px 16px}
.summary h4{margin:0 0 6px;font-size:.95rem}
.bar{display:flex;height:8px;border-radius:4px;overflow:hidden;background:var(--fail);margin:8px 0}
.bar i{display:block;background:var(--pass)}
.summary p{font-size:.9rem;color:var(--muted)}
.note{font-size:.9rem;color:var(--muted);padding:10px 12px;background:var(--sunk);border-radius:var(--radius-sm);margin-bottom:14px}
.history{display:flex;flex-wrap:wrap;gap:6px}
.history a{padding:5px 10px;border:1px solid var(--line);border-radius:var(--radius-sm);text-decoration:none;color:var(--ink);font-size:.9rem}
.history a[aria-current="date"]{background:var(--accent);border-color:var(--accent);color:#fff}

/* Manual entry */
.entry details>summary{cursor:pointer;font-weight:600;font-size:1.1rem;list-style:none;display:flex;align-items:center;gap:10px}
.entry details>summary::-webkit-details-marker{display:none}
.entry details>summary::before{content:"+";display:inline-grid;place-items:center;width:28px;height:28px;border-radius:50%;background:var(--accent-soft);color:var(--accent);font-weight:700}
.entry details[open]>summary::before{content:"−"}
.entry form{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin-top:18px}
.entry label{display:grid;gap:4px;font-size:.9rem;font-weight:500}
.entry label.wide{grid-column:span 2}
.entry .backup-only{display:contents}
.entry .backup-only[hidden]{display:none}
.entry .actions{grid-column:1/-1;display:flex;justify-content:flex-end;gap:10px}
.entry small{color:var(--muted);font-weight:400}

/* Dialog / toast / tooltip */
dialog{max-width:min(460px,calc(100vw - 32px));border:1px solid var(--line);border-radius:var(--radius-lg);padding:24px;background:var(--surface);color:var(--ink)}
dialog::backdrop{background:#0d1a2399}
dialog h2{font-size:1.2rem;margin-bottom:8px}
dialog dl{display:grid;grid-template-columns:auto 1fr;gap:4px 14px;margin:14px 0 20px;font-size:.92rem}
dialog dt{color:var(--muted)}
dialog dd{margin:0;font-weight:500;overflow-wrap:anywhere}
.dialog-actions{display:flex;gap:10px;justify-content:flex-end;flex-wrap:wrap}
.toast{position:fixed;right:18px;bottom:18px;z-index:40;background:var(--pass);color:#fff;padding:12px 18px;border-radius:8px;box-shadow:0 8px 24px #0003}
.toast[hidden]{display:none}

footer.site{border-top:1px solid var(--line);color:var(--muted);font-size:.88rem;padding:22px 0 32px}
footer.site strong{color:var(--ink)}

@media (max-width:820px){
  .verdicts,.summary{grid-template-columns:1fr}
  .entry form{grid-template-columns:1fr 1fr}
  .attention li{grid-template-columns:1fr;gap:2px}
  .jump{display:none}
}
@media (max-width:560px){
  .wrap{padding:0 14px}
  .topbar{position:static}
  .entry form{grid-template-columns:1fr}
  .entry label.wide{grid-column:auto}
  .daynav{width:100%}
  .daynav form{flex:1}
  .daynav input{flex:1;min-width:0}
  .counts b{font-size:1.6rem}
}
@media print{
  body{background:#fff;color:#000}
  .topbar{position:static;border:0}
  .jump,.daynav,.toolbar,.entry,.tabs,.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.skip{display:none!important}
  .panel[hidden]{display:block}
  .block,.verdict{break-inside:avoid;border-color:#bbb}
  th{position:static}
}
</style>'''
