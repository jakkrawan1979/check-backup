"""Visual system for the Cloud daily-check dashboard.

Follows the team's component sheet: white navbar with logo mark + dropdown + outline button,
deep-teal hero with a mint second headline line, orange primary CTA and outline secondary CTA,
a white "modal" card in the hero, pill tabs, icon cards with status badges, navy tooltips,
white pill toast with a green check, and a navy footer.
"""

STYLE = '''<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+Thai:wght@400;500;600;700;800&display=swap');
:root{
  --bg:#f3f6f8;--surface:#fff;--ink:#17283a;--muted:#62728a;--line:#e1e7ee;
  --teal:#0e6b5e;--teal-dark:#0a5249;--teal-soft:#e2f4ef;--mint:#8fe3c6;
  --orange:#f5a524;--orange-dark:#dc8d0f;--navy:#1c2a3b;
  --pass:#1f8a5b;--pass-soft:#e3f5ec;--fail:#d6453d;--fail-soft:#fdeceb;--pending:#b7791f;--pending-soft:#fdf3e1;
  --violet:#7c5cd6;--violet-soft:#eeeafc;
  --r-xl:18px;--r-lg:14px;--r-md:10px;--shadow:0 6px 24px rgba(23,40,58,.08);
  color-scheme:light;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth;-webkit-text-size-adjust:100%}
@media (prefers-reduced-motion:reduce){html{scroll-behavior:auto}*{transition:none!important;animation:none!important}}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 "Noto Sans Thai",system-ui,sans-serif;font-variant-numeric:tabular-nums}
a{color:var(--teal);text-underline-offset:3px}
h1,h2,h3,h4{line-height:1.25;margin:0}
p{margin:0}
:focus-visible{outline:3px solid var(--orange);outline-offset:2px}
.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.skip{position:absolute;left:-999px;top:8px;background:#fff;padding:8px 12px;border-radius:8px;z-index:60}
.skip:focus{left:8px}
.wrap{max-width:1180px;margin:0 auto;padding:0 24px}
svg.i{width:1.1em;height:1.1em;vertical-align:-.18em;flex:none}

/* Buttons (CTA) */
.btn{white-space:nowrap;display:inline-flex;align-items:center;gap:8px;font:inherit;font-weight:700;text-decoration:none;cursor:pointer;
  min-height:44px;padding:9px 20px;border-radius:var(--r-md);border:2px solid transparent;transition:background .15s,border-color .15s}
.btn-primary{background:var(--orange);color:#3a2300;border-color:var(--orange)}
.btn-primary:hover{background:var(--orange-dark);border-color:var(--orange-dark)}
.btn-ghost{background:transparent;color:#fff;border-color:rgba(255,255,255,.75)}
.btn-ghost:hover{background:rgba(255,255,255,.12)}
.btn-outline{background:#fff;color:var(--teal);border-color:var(--teal)}
.btn-outline:hover{background:var(--teal-soft)}
.btn-teal{background:var(--teal);color:#fff;border-color:var(--teal)}
.btn-teal:hover{background:var(--teal-dark)}
.btn-quiet{background:#fff;color:var(--ink);border-color:var(--line)}
.btn-sm{min-height:36px;padding:5px 14px;font-size:.92rem}
input,select{font:inherit;color:var(--ink);min-height:42px;padding:8px 12px;border:1px solid #cdd6e0;border-radius:var(--r-md);background:#fff;width:100%}
input:hover,select:hover{border-color:#9fb0c2}

/* 1 Navbar */
.navbar{background:var(--surface);border-bottom:1px solid var(--line);position:sticky;top:0;z-index:40}
.navbar .wrap{display:flex;align-items:center;gap:18px;min-height:66px}
.brandbox{display:flex;align-items:flex-end;gap:8px;margin-right:auto}
.logo{display:flex;align-items:center;gap:10px;text-decoration:none;color:var(--ink)}
.ver-btn{font:inherit;font-size:.74rem;font-weight:700;line-height:1;color:var(--teal-dark);background:#e6f4ef;border:1px solid #b9ddd0;border-radius:999px;padding:4px 9px;cursor:pointer;white-space:nowrap}
.ver-panel{margin:auto;width:min(560px,calc(100vw - 32px));max-height:80vh;overflow:auto;padding:20px 22px;border:1px solid var(--line);border-radius:14px;background:#fff;color:var(--ink);box-shadow:0 18px 50px rgba(23,40,58,.22)}
.ver-panel::backdrop{background:rgba(23,40,58,.35)}
.ver-head{display:flex;justify-content:space-between;align-items:center;gap:12px}
.ver-head h2{margin:0;font-size:1.15rem}
.ver-panel h3{margin:16px 0 6px;font-size:1rem}
.ver-panel h3 small{font-weight:400;color:var(--muted)}
.ver-panel ul{margin:0;padding-left:20px}
.ver-panel li{margin:3px 0}
.logo-mark{display:grid;place-items:center;width:38px;height:38px;border-radius:10px;background:var(--teal);color:#fff}
.logo-mark svg{width:22px;height:22px}
.logo b{white-space:nowrap;font-size:1.1rem;font-weight:800;display:block;line-height:1.15}
.logo small{font-size:.78rem;color:var(--muted);display:block}
.navlinks{display:flex;align-items:center;gap:4px}
.navlinks>a,.dropdown>summary{color:var(--ink);text-decoration:none;font-weight:500;padding:8px 12px;border-radius:8px;cursor:pointer}
.navlinks>a:hover,.dropdown>summary:hover{background:var(--bg)}

/* 2 Dropdown */
.dropdown{position:relative}
.bi{display:inline-flex;flex-direction:column;line-height:1.15;text-align:left;white-space:nowrap}
.navlinks>a.bi{display:inline-flex}
.bi small{font-weight:400;font-size:.7rem;color:var(--muted)}
.navlinks .dropdown-menu{width:max-content;min-width:min(300px,calc(100vw - 32px));max-width:calc(100vw - 32px);max-height:calc(100vh - 90px);overflow:auto}
.dropdown>summary{list-style:none;display:flex;align-items:center;gap:4px}
.dropdown>summary::-webkit-details-marker{display:none}
.dropdown>summary::after{content:"";width:7px;height:7px;border-right:2px solid currentColor;border-bottom:2px solid currentColor;transform:rotate(45deg) translateY(-3px);margin-left:6px}
.dropdown[open]>summary{background:var(--bg)}
.dropdown-menu{position:absolute;top:calc(100% + 8px);left:0;min-width:230px;background:#fff;border:1px solid var(--line);border-radius:var(--r-lg);box-shadow:0 14px 40px rgba(23,40,58,.16);padding:6px;display:grid;z-index:50}
.dropdown-menu a{padding:9px 12px;border-radius:8px;color:var(--ink);text-decoration:none;font-weight:500}
.dropdown-menu a:hover,.dropdown-menu a:focus-visible{background:var(--teal-soft);color:var(--teal-dark)}
.dropdown-menu small{display:block;color:var(--muted);font-weight:400;font-size:.8rem}

/* 3 Hero */
.hero{background:linear-gradient(120deg,var(--teal-dark),var(--teal) 60%,#13806f);color:#fff}
.hero .wrap{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(280px,1fr);gap:40px;align-items:center;padding-top:44px;padding-bottom:48px}
.hero h1{font-size:clamp(1.8rem,4vw,2.7rem);font-weight:800;letter-spacing:-.01em}
.hero h1 span{display:block;color:var(--mint)}
.hero .sub{margin-top:12px;color:#d4ede7;font-size:1.02rem;max-width:56ch}
.hero .actions{display:flex;flex-wrap:wrap;gap:12px;margin-top:24px}

/* 8 Modal-style card in the hero, and the real dialog */
.hero-card{background:#fff;color:var(--ink);border-radius:var(--r-xl);padding:20px;box-shadow:0 20px 50px rgba(0,30,25,.35)}
.hero-card h2{font-size:1rem;font-weight:700;margin-bottom:4px}
.hero-card p{font-size:.88rem;color:var(--muted);margin-bottom:14px}
.daypicker{display:grid;grid-template-columns:44px 1fr 44px;gap:8px}
.daypicker a.step{display:grid;place-items:center;height:42px;border:1px solid #cdd6e0;border-radius:var(--r-md);color:var(--ink);text-decoration:none;font-size:1.2rem}
.daypicker a.step:hover{background:var(--teal-soft)}
.daypicker a.step[aria-disabled="true"]{opacity:.35;pointer-events:none}
.hero-card .btn{width:100%;justify-content:center;margin-top:10px}
.hero-card .quick{display:flex;gap:6px;margin-top:12px;flex-wrap:wrap}
.hero-card .quick a{font-size:.85rem;padding:4px 10px;border-radius:999px;background:var(--bg);color:var(--ink);text-decoration:none}
.hero-card .quick a:hover{background:var(--teal-soft)}

main{padding:32px 0 56px}
.section-head{display:flex;align-items:end;justify-content:space-between;gap:16px;flex-wrap:wrap;margin:36px 0 14px}
.section-head:first-child{margin-top:0}
.section-head h2{font-size:1.4rem;font-weight:800}
.section-head h2 small{display:block;font-size:.9rem;font-weight:500;color:var(--muted)}
.section-head p{color:var(--muted);font-size:.95rem;max-width:70ch}

/* 5 Cards */
.cards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}
.card{position:relative;background:var(--surface);border:1px solid var(--line);border-radius:var(--r-xl);padding:22px;box-shadow:var(--shadow);min-width:0}
.card-top{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}
.card-icon{display:grid;place-items:center;width:46px;height:46px;border-radius:12px;background:var(--teal-soft);color:var(--teal)}
.card-icon.violet{background:var(--violet-soft);color:var(--violet)}
.card-icon svg{width:24px;height:24px}
.badge{display:inline-flex;align-items:center;gap:4px;font-size:.8rem;font-weight:700;padding:3px 10px;border-radius:999px;white-space:nowrap}
.badge.pass{background:var(--pass-soft);color:var(--pass)}
.badge.fail{background:var(--fail-soft);color:var(--fail)}
.badge.pending{background:var(--pending-soft);color:var(--pending)}
.badge.none{background:#eef1f5;color:var(--muted)}
.card h3{font-size:1.2rem;font-weight:700;margin-top:14px}
.card .meta{display:flex;align-items:center;gap:6px;color:var(--muted);font-size:.9rem;margin-top:2px}
.card .figure{display:flex;align-items:baseline;gap:8px;margin-top:14px}
.card .figure b{font-size:2rem;font-weight:800;line-height:1}
.card .figure .of{color:var(--muted);font-weight:600}
.card .figure .fail-n{color:var(--fail);font-weight:700;margin-left:auto}
.tape{display:flex;flex-wrap:wrap;gap:3px;margin-top:14px;padding:10px;background:var(--bg);border-radius:var(--r-md)}
.tape a{position:relative;display:block;width:13px;height:22px;border-radius:3px;background:var(--pass)}
.tape a.fail{background:var(--fail)}
.card .place{display:flex;justify-content:space-between;gap:8px;margin-top:14px;font-size:.92rem}
.card .place span{color:var(--muted)}
.card .place+.tape{margin-top:6px}
.card .foot{margin-top:12px;font-size:.84rem;color:var(--muted)}
.card .error{margin-top:12px;padding:10px 12px;border-radius:var(--r-md);background:var(--pending-soft);color:var(--pending);font-size:.9rem}

/* 7 Tooltip */
[data-tip]:hover::after,[data-tip]:focus-visible::after{content:attr(data-tip);position:absolute;bottom:calc(100% + 8px);left:50%;transform:translateX(-50%);
  background:var(--navy);color:#fff;font-size:.8rem;font-weight:500;line-height:1.4;padding:7px 10px;border-radius:8px;white-space:nowrap;z-index:30;pointer-events:none;box-shadow:0 8px 20px rgba(0,0,0,.2)}
[data-tip]:hover::before,[data-tip]:focus-visible::before{content:"";position:absolute;bottom:calc(100% + 3px);left:50%;transform:translateX(-50%);border:5px solid transparent;border-top-color:var(--navy);z-index:30}
.help{position:relative;display:inline-block}
.help>button{width:22px;height:22px;border-radius:50%;border:1px solid #c3cdd8;background:#fff;color:var(--muted);font:700 .75rem/1 inherit;cursor:help;padding:0}
.help [role="tooltip"]{display:none;position:absolute;bottom:calc(100% + 10px);left:50%;transform:translateX(-50%);width:min(280px,78vw);background:var(--navy);color:#fff;padding:12px 14px;border-radius:12px;font-size:.84rem;line-height:1.5;z-index:30;box-shadow:0 12px 30px rgba(0,0,0,.25)}
.help:hover [role="tooltip"],.help:focus-within [role="tooltip"]{display:block}

/* Panels */
.panel{background:var(--surface);border:1px solid var(--line);border-radius:var(--r-xl);padding:22px;box-shadow:var(--shadow);min-width:0;scroll-margin-top:86px}
.panel+.panel{margin-top:18px}
.panel h3{font-size:1.05rem;font-weight:700;margin:22px 0 10px}
.panel h3:first-child{margin-top:0}
.attention{border-left:5px solid var(--fail)}
.attention.clear{border-left-color:var(--pass)}
.attention h2{font-size:1.15rem;font-weight:800}
.attention .lead{color:var(--muted);margin-top:4px}
.attention ul{list-style:none;margin:14px 0 0;padding:0;display:grid;gap:8px}
.attention li{display:grid;grid-template-columns:110px 130px 1fr auto;gap:12px;padding:10px 14px;border-radius:var(--r-md);background:var(--fail-soft);align-items:baseline}
.attention li b{font-weight:700}
.attention li .svc{font-size:.85rem;color:var(--muted)}

/* 6 Tabs (pill) — used for period tabs and for filters */
.pills{display:inline-flex;gap:4px;padding:4px;background:#e9eef3;border-radius:12px;flex-wrap:wrap}
.pills button{font:inherit;font-weight:500;color:var(--muted);background:transparent;border:0;border-radius:9px;min-height:36px;padding:5px 16px;cursor:pointer}
.pills button[aria-selected="true"],.pills button[aria-pressed="true"]{background:#fff;color:var(--ink);font-weight:700;box-shadow:0 1px 4px rgba(23,40,58,.14)}
.tabpanel{padding-top:16px}
.tabpanel[hidden]{display:none}
.summary{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.summary article{border:1px solid var(--line);border-radius:var(--r-lg);padding:16px}
.summary h4{font-size:.98rem}
.bar{display:flex;height:8px;border-radius:4px;overflow:hidden;background:var(--fail);margin:10px 0}
.bar i{display:block;background:var(--pass)}
.summary p{font-size:.9rem;color:var(--muted)}
.note{display:flex;align-items:center;gap:8px;font-size:.9rem;color:var(--muted);padding:10px 14px;background:var(--bg);border-radius:var(--r-md);margin-bottom:14px}

/* Tables */
.toolbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
.toolbar input[type=search]{flex:1 1 240px;width:auto}
.count{font-size:.85rem;color:var(--muted)}
.tablewrap{overflow:auto;max-height:460px;border:1px solid var(--line);border-radius:var(--r-lg)}
table{border-collapse:collapse;width:100%;font-size:.92rem}
th,td{text-align:left;vertical-align:top;padding:10px 14px;border-bottom:1px solid var(--line)}
th{white-space:nowrap;background:#f7f9fb;font-weight:700;color:#41536a;position:sticky;top:0;z-index:2;box-shadow:inset 0 -1px 0 var(--line)}
tbody tr:last-child td{border-bottom:0}
tbody tr:hover{background:#f7fbfa}
tbody tr:target{background:#fff6e5}
td.num{text-align:right}
td.wrap-any{overflow-wrap:anywhere;min-width:200px}
.ledger td{white-space:nowrap}
.ledger td.wrap-any{white-space:normal}
.noresult{color:var(--muted);padding:14px}
.service-table+.service-table{margin-top:24px}
.history{display:flex;flex-wrap:wrap;gap:8px}
.history a{padding:6px 12px;border:1px solid var(--line);border-radius:999px;text-decoration:none;color:var(--ink);font-size:.9rem;background:#fff}
.history a:hover{border-color:var(--teal)}
.history a[aria-current="date"]{background:var(--teal);border-color:var(--teal);color:#fff}

/* Manual entry form */
.entry form{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.entry label{display:grid;gap:4px;font-size:.9rem;font-weight:600}
.entry label small{color:var(--muted);font-weight:400}
.entry .wide{grid-column:span 2}
.entry .backup-only{display:contents}
.entry .backup-only[hidden]{display:none}
.entry .actions{grid-column:1/-1;display:flex;justify-content:flex-end;gap:10px}
.entry .hint{grid-column:1/-1;font-size:.86rem;color:var(--muted)}

/* 8 Modal */
dialog{width:min(480px,calc(100vw - 32px));border:0;border-radius:var(--r-xl);padding:0;color:var(--ink);box-shadow:0 30px 80px rgba(10,30,40,.35)}
dialog::backdrop{background:rgba(16,36,48,.55)}
dialog .dlg-head{background:var(--teal);color:#fff;padding:18px 22px}
dialog .dlg-head h2{font-size:1.15rem}
dialog .dlg-head p{color:#d4ede7;font-size:.88rem;margin-top:2px}
dialog dl{display:grid;grid-template-columns:auto 1fr;gap:6px 16px;margin:0;padding:18px 22px;font-size:.92rem}
dialog dt{color:var(--muted)}
dialog dd{margin:0;font-weight:600;overflow-wrap:anywhere}
.dialog-actions{display:flex;gap:10px;justify-content:flex-end;flex-wrap:wrap;padding:0 22px 20px}

/* 9 Toast */
.toast{position:fixed;right:20px;bottom:20px;z-index:70;display:flex;align-items:center;gap:10px;background:#fff;color:var(--ink);font-weight:600;
  padding:12px 18px 12px 12px;border-radius:999px;box-shadow:0 12px 34px rgba(23,40,58,.22);border:1px solid var(--line)}
.toast .tick{display:grid;place-items:center;width:28px;height:28px;border-radius:50%;background:var(--pass-soft);color:var(--pass)}
.toast[hidden]{display:none}

/* 10 Footer */
footer.site{background:var(--navy);color:#c5d0dd;margin-top:24px}
footer.site .wrap{padding-top:26px;padding-bottom:28px;text-align:center}
footer.site p{font-size:.88rem;line-height:1.9;margin:0}
footer.site .brand{color:#fff;font-weight:700;font-size:.95rem}
footer.site a{color:#fff;text-decoration-color:rgba(255,255,255,.4);overflow-wrap:anywhere}
footer.site span[aria-hidden]{color:#6f8299;margin:0 4px}

/* Trend charts (small multiples, one per service) */
.chart-filters{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin-bottom:16px}
.chart-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.chart-card{--c-pass:#2aa874;--c-fail:#c23b33;--c-grid:#e7ecf1;--c-axis:#c3ccd6;border:1px solid var(--line);border-radius:var(--r-lg);padding:16px 18px;min-width:0;background:#fff}
.chart-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px}
.chart-head h3{margin:0;font-size:1.05rem}
.chart-sub{font-size:.85rem;color:var(--muted);margin-top:2px}
.chart-stat{text-align:right}
.chart-stat b{display:block;font-size:1.6rem;font-weight:800;line-height:1.1;font-variant-numeric:normal}
.chart-stat span{font-size:.8rem;color:var(--muted)}
.chart-legend{display:flex;gap:16px;font-size:.84rem;color:var(--muted);margin:10px 0 4px}
.chart-legend span{display:inline-flex;align-items:center;gap:6px}
.sw{display:inline-block;width:12px;height:12px;border-radius:3px}
.sw.pass{background:var(--c-pass)}.sw.fail{background:var(--c-fail)}
.chart-plot{position:relative;min-height:250px}
.chart-plot svg{display:block;width:100%;height:250px;overflow:visible}
.chart-plot .grid line{stroke:var(--c-grid);stroke-width:1}
.chart-plot .baseline{stroke:var(--c-axis);stroke-width:1}
.chart-plot text{font:12px "Noto Sans Thai",system-ui,sans-serif;fill:var(--muted);font-variant-numeric:tabular-nums}
.chart-plot .pass{fill:var(--c-pass)}.chart-plot .fail{fill:var(--c-fail)}
.chart-plot .col{cursor:default;outline:none}
.chart-plot .col .hit{fill:transparent}
.chart-plot .col:hover .hit,.chart-plot .col:focus-visible .hit{fill:rgba(14,107,94,.07)}
.chart-plot .col:focus-visible .hit{stroke:var(--orange);stroke-width:2}
.chart-plot .empty{position:absolute;inset:0;display:grid;place-items:center;color:var(--muted);font-size:.92rem}
.chart-tip{position:absolute;z-index:5;pointer-events:none;background:var(--navy);color:#fff;border-radius:10px;padding:9px 12px;font-size:.82rem;line-height:1.5;box-shadow:0 10px 26px rgba(0,0,0,.22);white-space:nowrap;transform:translate(-50%,-100%)}
.chart-tip[hidden]{display:none}
.chart-tip .t{color:#b9c6d4;margin-bottom:2px}
.chart-tip .row{display:flex;align-items:center;gap:8px}
.chart-tip .row i{display:inline-block;width:12px;height:2px;border-radius:1px}
.chart-tip .row b{font-weight:700;min-width:3ch;text-align:right}
.sw.line{width:16px;height:3px;border-radius:2px}
.chart-legend{flex-wrap:wrap;row-gap:4px}
.pills button:disabled{opacity:.45;cursor:not-allowed}
.chart-plot .crosshair{stroke:#9aa8b6;stroke-width:1}
.chart-plot .endlabel{fill:var(--ink);font-weight:700}
.chart-plot .heat{transition:none}
.chart-plot .col:focus-visible .heat{stroke:var(--orange);stroke-width:2}
.toplist{list-style:none;margin:6px 0 0;padding:0;display:grid;gap:6px}
.toplist li{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr) 3.5ch;gap:10px;align-items:center;padding:4px 6px;border-radius:8px}
.toplist li:hover,.toplist li:focus-visible{background:#f4f7f9}
.toplist .who{display:flex;flex-direction:column;min-width:0;font-size:.86rem;line-height:1.3}
.toplist .who b{font-weight:700}
.toplist .who span{color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.toplist .track{height:14px}
.toplist .track i{display:block;height:14px;border-radius:0 4px 4px 0}
.toplist .val{text-align:right;font-weight:700;font-variant-numeric:tabular-nums}
#charts.is-calendar .chart-grid{grid-template-columns:1fr}
#charts.is-calendar .chart-plot{min-height:0;overflow-x:auto;overflow-y:visible;padding-top:4px}
#charts.is-calendar .chart-plot svg{width:auto}
.chart-stat span{white-space:nowrap}
.chart-table{margin-top:10px;max-height:300px}
.chart-card [data-table-toggle]{margin-top:8px}
.chart-note{margin-top:12px}
@media (max-width:900px){.chart-grid{grid-template-columns:1fr}}

@media (max-width:900px){
  .hero .wrap{grid-template-columns:1fr;gap:26px;padding-top:30px;padding-bottom:34px}
  .cards,.summary{grid-template-columns:1fr}
  .entry form{grid-template-columns:1fr 1fr}
  .attention li{grid-template-columns:1fr;gap:2px}
  .navlinks>a,.navlinks>a.bi{display:none}
}
@media (max-width:560px){
  .wrap{padding:0 16px}
  .navbar{position:static}
  .logo small{display:none}
  .navbar .btn .lbl{display:none}
  .navbar .wrap{gap:4px}
  .navbar .btn{padding:6px 8px;min-height:38px}
  .navbar .dropdown>summary{padding:8px 6px}
  .navbar .wrap{position:relative}
  .navlinks .dropdown{position:static}
  .navlinks .dropdown-menu{left:16px;right:16px;width:auto;min-width:0;max-width:none}
  .entry form{grid-template-columns:1fr}
  .entry .wide{grid-column:auto}
  .dropdown-menu{left:auto;right:-60px}
}
.bell>summary{position:relative;padding:8px 10px}
.bell>summary::after{display:none}
.bell-badge{position:absolute;top:2px;right:0;min-width:18px;height:18px;padding:0 5px;border-radius:9px;background:#d64545;color:#fff;font-size:.7rem;font-weight:700;line-height:18px;text-align:center}
.bell-badge[hidden]{display:none}
.alert-menu{left:auto;right:0;width:min(380px,calc(100vw - 24px));max-height:min(70vh,520px);overflow:auto;padding:0;display:block}
.alert-head{display:flex;align-items:baseline;gap:8px;padding:12px 14px;border-bottom:1px solid var(--line);position:sticky;top:0;background:#fff}
.alert-head small{color:var(--muted)}
.alert-head .linkish{margin-left:auto;background:none;border:0;color:var(--teal-dark);font:inherit;font-size:.85rem;cursor:pointer;padding:0;min-height:0}
.alert-list{padding:6px}
.dropdown-menu a.alert-item{display:flex;gap:10px;align-items:flex-start;padding:10px;font-weight:400}
.alert-dot{flex:none;width:10px;height:10px;border-radius:50%;margin-top:6px;background:#2e9e6b}
.alert-item.warn .alert-dot{background:#e0a020}
.alert-item.bad .alert-dot{background:#d64545}
.alert-body{display:grid;gap:2px;min-width:0}
.alert-body b{font-weight:600}
.alert-body small{color:var(--muted);font-size:.8rem;overflow-wrap:anywhere}
.alert-item:not(.unread){opacity:.72}
.alert-item.unread .alert-body b::after{content:"ใหม่";margin-left:6px;padding:1px 6px;border-radius:6px;background:#fdecea;color:#9b2c24;font-size:.7rem;font-weight:700}
.alert-empty{padding:14px;color:var(--muted);margin:0}
.alert-toast{position:fixed;right:18px;bottom:18px;z-index:80;display:flex;align-items:center;gap:12px;max-width:min(460px,calc(100vw - 24px));padding:12px 14px;border-radius:var(--r-lg);background:#fff;border:1px solid #f1c3bd;border-left:5px solid #d64545;box-shadow:0 14px 40px rgba(23,40,58,.2)}
.alert-toast[hidden]{display:none}
.alert-toast div{display:grid;gap:2px;min-width:0}
.alert-toast small{color:var(--muted);font-size:.82rem;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.toast-x{background:none;border:0;font-size:1.4rem;line-height:1;color:var(--muted);cursor:pointer;padding:2px 4px;min-height:0}
@media print{.bell,.alert-toast{display:none!important}}
@media (max-width:560px){.navbar .btn{padding:6px 10px}.bell>summary{padding:8px 6px}.alert-menu{position:fixed;top:64px;left:12px;right:12px;width:auto}.alert-toast{left:12px;right:12px;bottom:12px;max-width:none}}
@media (max-width:430px){.logo b{display:none}.dropdown>summary{padding:8px 8px}}
.btn[hidden]{display:none}
.btn-xs{padding:4px 10px;min-height:32px;font-size:.82rem;line-height:1.3}
.btn-danger{background:#fff;color:#b3261e;border:1px solid #e9b4ae}
.btn-danger:hover{background:#fdecea}
.cust-bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;margin:0 0 14px}
.cust-bar>small{color:var(--muted)}
.cust-deleted{flex:1 1 100%}
.cust-deleted summary{cursor:pointer;color:var(--teal-dark);font-weight:600;font-size:.9rem}
.cust-deleted ul{list-style:none;margin:8px 0 0;padding:0;display:grid;gap:6px}
.cust-deleted li{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:6px 10px;border:1px solid var(--line);border-radius:var(--r-md)}
.cust-deleted li small{color:var(--muted)}
.cust-deleted form{margin:0}
.cust-fields label[hidden]{display:none}
.bucket-test pre{margin:8px 0 0;padding:10px 12px;border:1px solid var(--line);border-radius:var(--r-md);background:#f4f7f9;white-space:pre-wrap;word-break:break-word;font:inherit;font-size:.9rem}
.bucket-test pre.ok{border-color:#9bd3b4;background:#e8f6ee}
.bucket-test pre.bad{border-color:#efb0b0;background:#fdecec}
.cust-gone{display:flex;gap:6px;flex-shrink:0}
.cust-bulk{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
.cust-bulk input[name=reason]{flex:1 1 220px;width:auto}
.cust-bulk .bulk-edit{flex-basis:100%;display:flex;gap:10px 18px;align-items:center;flex-wrap:wrap}
.cust-bulk .bulk-field{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.cust-bulk .bulk-field select,.cust-bulk .bulk-field input{width:auto;max-width:220px}
.cust-bulk .bulk-field input[name=year_from]{width:6em}
.cust-restore{display:flex;gap:12px;align-items:center;margin:10px 0}
.cust-deleted li[hidden]{display:none}
.find-hint{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:0 0 12px;color:var(--fail);font-weight:600}
.find-hint[hidden]{display:none}
.cust-bulk .pick-all{display:flex;gap:8px;align-items:center;font-weight:600}
input[type=checkbox][data-pick-all],td.pick input,.cust-deleted input[type=checkbox]{width:18px;height:18px;min-height:0;padding:0;flex:none}
.cust-deleted label{display:flex;flex-direction:row;gap:8px;align-items:center;margin:0}
.cust-deleted summary.btn{display:inline-block;color:var(--teal-dark)}
.toolbar select.group-filter{width:auto;min-width:150px}
#cust-dlg{width:min(620px,calc(100vw - 24px))}
.cust-fields{display:grid;grid-template-columns:1fr 1fr;gap:12px 14px;padding:18px 22px}
.cust-fields label{display:grid;gap:4px;font-weight:600;font-size:.9rem;min-width:0}
.cust-fields label small{font-weight:400;color:var(--muted)}
.cust-fields .wide{grid-column:1/-1}
.cust-form .dialog-actions .grow{flex:1}
@media (max-width:560px){.cust-fields{grid-template-columns:1fr}}
textarea{font:inherit;color:var(--ink);padding:8px 12px;border:1px solid #cdd6e0;border-radius:var(--r-md);background:#fff;width:100%;resize:vertical}
.customer-page .wrap{display:grid;gap:18px;padding-top:22px;padding-bottom:30px}
.customer-page h2{font-size:1.1rem;margin:0 0 12px}
.customer-page h2 small{font-weight:400;color:var(--muted);font-size:.85rem}
.crumb{margin:0}
.crumb a{color:var(--teal-dark);font-weight:600;text-decoration:none}
.customer-title{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:flex-start;gap:12px}
.customer-title h1{font-size:1.5rem;margin:2px 0 4px;overflow-wrap:anywhere}
.eyebrow{margin:0;color:var(--teal-dark);font-weight:700;font-size:.85rem}
.customer-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.customer-grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}
.customer-grid>.panel{margin:0}
dl.facts{display:grid;grid-template-columns:max-content 1fr;gap:8px 16px;margin:0}
dl.facts dt{color:var(--muted)}
dl.facts dd{margin:0;min-width:0;overflow-wrap:anywhere}
dl.facts ul{margin:0;padding-left:18px}
dl.facts code,.customer-page code{font-size:.85rem;background:var(--bg);padding:1px 6px;border-radius:6px;overflow-wrap:anywhere}
.reason{color:var(--fail);font-size:.9rem}
.sizebar{display:block;height:5px;background:var(--bg);border-radius:3px;margin-top:4px;min-width:60px}
.sizebar i{display:block;height:100%;background:var(--teal);border-radius:3px}
@media (max-width:900px){.customer-grid{grid-template-columns:1fr}}
@media (max-width:560px){dl.facts{grid-template-columns:1fr;gap:2px}dl.facts dd{margin-bottom:8px}}
th.num,td.num{text-align:right;white-space:nowrap}
.files-table td:first-child code{white-space:nowrap}
.files-table td.zero{color:var(--fail);font-weight:700}
.files-list{margin-top:12px;max-height:340px}
.files-list td,.files-list th{font-size:.85rem;padding:6px 10px}
tr.empty-file td{background:var(--fail-soft);color:var(--fail)}
.day-files summary{cursor:pointer;color:var(--teal-dark);font-weight:600;white-space:nowrap}
.day-files[open] summary{margin-bottom:6px}
.day-files .files-list{margin-top:4px;min-width:420px}
@media print{.day-files .files-list{max-height:none}}
.csv-menu>summary.btn{list-style:none}
.csv-menu>summary.btn::after{display:none}
.csv-menu .dropdown-menu{left:auto;right:0;min-width:260px}
@media print{.csv-menu{display:none!important}}
@media (max-width:560px){.csv-menu .dropdown-menu{position:fixed;top:64px;left:12px;right:12px;min-width:0}}
.followup{display:inline-flex;flex-wrap:wrap;align-items:center;gap:6px;margin-left:6px}
.attention li .btn-xs{justify-self:start}
.followup-bulk{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:14px}
.followup-bulk input{max-width:260px}
.settings fieldset{grid-column:1/-1;min-width:0;max-width:100%;border:1px solid var(--line);border-radius:var(--r-lg);padding:12px 16px 16px;margin:0;display:flex;flex-wrap:wrap;gap:10px 18px;align-items:end}
.settings legend{font-weight:700;padding:0 6px;max-width:100%;white-space:normal}
.settings legend small{color:var(--muted);font-weight:400}
.settings .times{display:grid;grid-template-columns:repeat(4,minmax(110px,160px));gap:10px}
.settings .radio{display:flex;align-items:center;gap:8px;font-weight:500;min-height:36px;min-width:0}
.settings .actions{flex-wrap:wrap}
.settings .notify-test{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;width:100%}
.settings .notify-test span{font-weight:600;white-space:pre-line}
.settings .notify-test .ok{color:var(--teal-dark)}
.settings .notify-test .bad{color:var(--fail)}
.settings .radio input{width:18px;height:18px;min-height:0;accent-color:var(--teal);margin:0}
.settings fieldset>label.wide{flex:1 1 420px}
#providers table.providers td{vertical-align:top}
#providers table.providers code{font-size:.85em;word-break:break-all}
#providers td.provider-actions{white-space:nowrap;text-align:right;width:1%}
#providers .provider-actions form{display:inline-block;margin:0 0 0 6px;padding:0;border:0;background:none;box-shadow:none}
#providers tr.provider-more td{padding-top:0;border-top:0}
#providers tr.provider-more details summary{cursor:pointer;color:var(--teal);font-weight:600;padding:4px 0}
#providers .provider-form{display:flex;flex-direction:column;gap:12px;margin-top:10px;padding:14px;border:1px solid var(--line);border-radius:var(--r-lg)}
#providers .provider-add{margin-top:14px}
#providers .provider-add>summary{list-style:none;display:inline-flex;cursor:pointer}
#providers .provider-add>summary::-webkit-details-marker{display:none}
#providers .lead{margin-bottom:12px}
@media (max-width:720px){#providers .grid3{grid-template-columns:1fr}#providers .grid3 .wide{grid-column:auto}
#providers table.providers thead{display:none}#providers table.providers tr,#providers table.providers td{display:block;width:100%}
#providers td.provider-actions{text-align:left;white-space:normal}#providers .provider-actions form{margin:0 6px 6px 0}}
.settings .grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;width:100%}
.settings .grid3 .wide{grid-column:span 3}
.settings-status{display:flex;flex-wrap:wrap;gap:8px 22px;margin:0 0 14px;color:var(--muted);font-size:.92rem}
.settings-status b{color:var(--ink)}
.settings-msg{margin:0 0 14px;padding:10px 14px;border-radius:var(--r-md);font-weight:600}
.settings-msg.ok{background:#e6f5ee;color:#16603f}
.settings-msg.bad{background:#fdecea;color:#9b2c24}
@media (max-width:900px){.settings fieldset{padding:10px 12px 14px}.settings fieldset>label.wide{flex:1 1 100%;min-width:0}.settings .actions .btn{flex:1 1 220px}.settings .times{grid-template-columns:repeat(2,minmax(0,1fr))}.settings .grid3{grid-template-columns:1fr}.settings .grid3 .wide{grid-column:auto}}
.print-head{display:none}
.print-parts{border:0;margin:0;padding:18px 22px 6px;display:grid;grid-template-columns:1fr 1fr;gap:10px 16px}
.check{display:flex;gap:10px;align-items:center;font-weight:500;cursor:pointer;min-height:32px}
.check input{width:18px;height:18px;accent-color:var(--teal);margin:0}
.print-hint{padding:4px 22px 14px;color:var(--muted);font-size:.85rem}
.print-error{padding:0 22px 12px;color:#b3261e;font-weight:600;font-size:.9rem}
.dialog-actions .btn svg{width:16px;height:16px}
@media (max-width:560px){.print-parts{grid-template-columns:1fr}}

/* Printed report: what is on screen, filters shown as labels, controls removed */
@page{size:A4;margin:12mm 11mm 14mm}
@media print{
  html{font-size:12px}
  body{background:#fff;-webkit-print-color-adjust:exact;print-color-adjust:exact}
  .navbar,.hero,.entry,.skip,.no-print,footer.site,dialog,.toast,.help,[data-table-toggle],
  .print-part.is-off,.toolbar input[type=search]:placeholder-shown,.chart-tip{display:none!important}
  .wrap{max-width:none;padding:0}
  main{padding:0!important}
  .print-head{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;border-bottom:2px solid var(--teal);padding-bottom:8px;margin-bottom:6px}
  .print-head div{display:flex;flex-direction:column}
  .print-head div:last-child{text-align:right}
  .print-head b{font-size:1.25rem;color:var(--ink)}
  .print-head span{color:var(--muted);font-size:.9rem}
  .section-head{margin:16px 0 8px;break-after:avoid}
  .section-head p{display:none}
  .panel,.card,.chart-card{box-shadow:none;border:1px solid #d5dde4}
  .card,.attention li,tr,.chart-head,.chart-plot{break-inside:avoid}
  .chart-card{break-inside:auto}
  .chart-head,.chart-legend{break-after:avoid}
  .ledger{font-size:.78rem}
  .ledger th,.ledger td{white-space:normal;padding:4px 5px}
  td.wrap-any{min-width:0}
  table{width:100%;table-layout:auto}
  .cards{grid-template-columns:1fr 1fr}
  .chart-grid{display:block}
  .chart-card{margin-bottom:10px}
  .chart-plot{min-height:0;overflow:visible!important}
  .chart-plot svg{width:100%!important;height:auto!important}
  .chart-table[hidden]{display:block}
  .chart-table{margin-top:8px}
  .pills{background:none;padding:0;gap:0}
  .pills button{display:none}
  .pills button[aria-pressed="true"],.pills button[aria-selected="true"]{display:inline-block;box-shadow:none;background:#eef2f5;color:var(--ink);min-height:0;padding:2px 10px;border-radius:6px;font-size:.9rem}
  .pills button:disabled{opacity:1}
  #charts.is-calendar [data-chart-period]{display:none}
  .toolbar,.chart-filters{gap:6px;margin-bottom:8px}
  .toolbar input[type=search]{flex:0 1 auto;border:0;background:#eef2f5;padding:2px 10px;min-height:0;font-size:.9rem}
  .tablewrap{max-height:none;overflow:visible;border:0}
  th{position:static}
  thead{display:table-header-group}
  table{font-size:.92rem}
  a{color:inherit;text-decoration:none}
}
</style>'''
