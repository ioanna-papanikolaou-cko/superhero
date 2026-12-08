"""Render the superhero dashboard to a self-contained HTML page.

The page is one shift view plus an on-demand metrics view, with a side nav.

* Live sections (Open PRs, 2nd review, Drifts) come from gh / spacectl. When
  served they load right after the page opens and re-pull on Refresh.
* Claude sections (alerts, questions, leftovers) start unchecked when served:
  each has a button that queues the work for the Claude session (see jobs.py)
  and the page fills the section in when the result arrives.
* Metrics are never loaded unless asked for from the Metrics view.

The PR table is interactive: rows are embedded as JSON and a small vanilla-JS
module filters, sorts, and paginates them client-side.
"""

import json
import re
import sys
import webbrowser
from datetime import datetime, timezone
from html import escape
from zoneinfo import ZoneInfo

import config
from second_review import nudge_text

_CSS = """
:root{
  color-scheme:light;
  --bg:#fffdf6; --panel:#f6f0de; --fg:#17142a; --muted:#5d5870; --line:#e6dfcb;
  --edge:#17142a; --shadow:#17142a; --yellow:#ffd23f; --on-yellow:#17142a; --hero:#e0282e;
  --accent:#1d4ed8; --red:#c2313a; --amber:#a85a08; --green:#1f7a45;
  --dot-red:#e5484d; --dot-amber:#e08a1e; --dot-green:#2e9e5b; --dot-off:#a8a3b5;
}
/* Dark palette ("night city"), shared by an explicit toggle (data-theme="dark")
   and, when the user hasn't forced a theme, the OS preference. data-theme="light"
   always wins so the toggle can override a dark OS. */
:root[data-theme="dark"]{
  color-scheme:dark;
  --bg:#13121d; --panel:#1f1d2e; --fg:#f1eee4; --muted:#a8a3ba; --line:#2f2c42;
  --edge:#f1eee4; --shadow:#000; --hero:#ff5a5f;
  --accent:#8da2fb; --red:#f0787d; --amber:#e2a04a; --green:#5fc08a;
  --dot-off:#6a657c;
}
@media (prefers-color-scheme: dark){
  :root:not([data-theme="light"]){
    color-scheme:dark;
    --bg:#13121d; --panel:#1f1d2e; --fg:#f1eee4; --muted:#a8a3ba; --line:#2f2c42;
    --edge:#f1eee4; --shadow:#000; --hero:#ff5a5f;
    --accent:#8da2fb; --red:#f0787d; --amber:#e2a04a; --green:#5fc08a;
    --dot-off:#6a657c;
  }
}
*{box-sizing:border-box}
[hidden]{display:none !important;}
::selection{background:var(--yellow);color:var(--on-yellow);}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:4px;}
body{margin:0;background:var(--bg);color:var(--fg);accent-color:var(--hero);
  font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
  font-variant-numeric:tabular-nums;}
.wrap{max-width:1320px;margin:0 auto;padding:0 24px 72px;}
a{color:inherit;text-decoration:none;}
a:hover{text-decoration:underline;text-decoration-thickness:1.5px;text-underline-offset:3px;}
code{font:12px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace;background:var(--panel);
  padding:1px 5px;border-radius:4px;}
.muted{color:var(--muted)} .nowrap{white-space:nowrap} .num{white-space:nowrap}
/* comic lettering: the masthead and every section title, nothing else */
.comic{font-family:"Bangers","Arial Narrow",sans-serif;font-weight:400;letter-spacing:.045em;line-height:1;}

/* masthead */
.topbar{position:sticky;top:0;z-index:5;background:var(--bg);isolation:isolate;display:flex;
  align-items:center;justify-content:space-between;gap:12px 24px;flex-wrap:wrap;padding:12px 0;
  border-bottom:2px solid var(--edge);}
.topbar::before{content:"";position:absolute;inset:0 -24px;z-index:-1;opacity:.5;
  background-image:radial-gradient(var(--hero) 1.3px,transparent 1.7px);background-size:9px 9px;
  -webkit-mask-image:linear-gradient(90deg,transparent,#000 70px,transparent 440px);
  mask-image:linear-gradient(90deg,transparent,#000 70px,transparent 440px);}
.mast{display:flex;align-items:center;gap:12px;}
.mast svg{width:72px;height:72px;flex:0 0 auto;margin:-4px 0;filter:drop-shadow(2.5px 2.5px 0 var(--shadow));}
.title{display:flex;align-items:center;gap:12px;flex-wrap:wrap;}
.wordmark{font-size:36px;color:var(--yellow);padding-right:4px;
  text-shadow:-1px -1px 0 var(--shadow),1px -1px 0 var(--shadow),-1px 1px 0 var(--shadow),1px 1px 0 var(--shadow),3px 3px 0 var(--shadow);}
.title .team{font-size:12px;font-weight:700;background:var(--bg);color:var(--fg);border:1.5px solid var(--edge);
  padding:1px 8px;border-radius:3px;transform:rotate(-1.5deg);}
.window{color:var(--muted);font-size:12px;margin-top:3px;background:var(--bg);width:fit-content;padding-right:6px;}
.top-actions{display:flex;align-items:center;gap:10px;}
.stamp{color:var(--muted);font-size:12px;margin-right:2px;}

/* buttons: one vocabulary, inked like a comic panel */
.btn{font:inherit;font-size:13px;font-weight:600;line-height:1.3;padding:5px 12px;border:1.5px solid var(--edge);
  border-radius:6px;background:var(--bg);color:var(--fg);cursor:pointer;white-space:nowrap;
  display:inline-flex;align-items:center;gap:6px;box-shadow:2px 2px 0 var(--shadow);
  transition:background .12s ease,color .12s ease,transform .08s ease,box-shadow .08s ease;}
.btn:hover{background:var(--yellow);color:var(--on-yellow);}
.btn:active{transform:translate(2px,2px);box-shadow:0 0 0 var(--shadow);}
.btn:disabled{cursor:default;opacity:.5;}
.btn:disabled:hover{background:var(--bg);color:var(--fg);}
.btn svg{width:14px;height:14px;flex:0 0 auto;}
.btn-sm{font-size:12px;padding:2px 10px;box-shadow:1.5px 1.5px 0 var(--shadow);}
.btn-quiet,.btn-quiet:active{border-color:transparent;background:transparent;color:var(--muted);box-shadow:none;
  transform:none;font-weight:500;padding-left:6px;padding-right:6px;}
.btn-quiet:hover{color:var(--fg);background:transparent;text-decoration:underline;text-underline-offset:3px;}
.btn-primary{background:var(--yellow);color:var(--on-yellow);}
.btn-primary:hover{filter:brightness(1.06);}
.btn-icon{padding:6px;}
.btn.failed{color:var(--red);border-color:var(--red);}

/* shell: side nav + content */
.shell{display:grid;grid-template-columns:200px minmax(0,1fr);gap:44px;padding-top:24px;}
.side{position:sticky;top:116px;align-self:start;display:flex;flex-direction:column;gap:4px;}
.side a{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:5px 10px;
  border:1.5px solid transparent;border-radius:6px;color:var(--muted);font-weight:500;
  transition:background .12s ease,color .12s ease;}
.side a:hover{background:var(--panel);color:var(--fg);text-decoration:none;}
.side a.is-current{background:var(--yellow);color:var(--on-yellow);font-weight:700;
  border-color:var(--edge);box-shadow:2px 2px 0 var(--shadow);}
.side hr{border:0;border-top:1.5px dashed var(--line);margin:8px 6px;align-self:stretch;}
.nav-n{font-size:11px;font-weight:700;min-width:20px;height:18px;line-height:18px;padding:0 6px;text-align:center;
  border-radius:9px;background:var(--fg);color:var(--bg);}
.nav-n:empty{background:none;}
.nav-n[data-state="zero"],.nav-n[data-state="old"]{background:none;color:var(--muted);font-weight:500;}
.nav-n[data-state="error"]{background:var(--hero);color:#fff;}
.side a.is-current .nav-n[data-state="done"]{background:var(--on-yellow);color:var(--yellow);}
.side a.is-current .nav-n[data-state="zero"]{color:var(--on-yellow);}
.nav-n[data-state="busy"]{min-width:8px;width:8px;height:8px;padding:0;border-radius:50%;
  background:var(--hero);animation:pulse 1.2s ease-in-out infinite;}
@keyframes pulse{50%{opacity:.25}}
#metrics{display:none;}
body[data-view="metrics"] #metrics{display:block;}
body[data-view="metrics"] #shift-view{display:none;}

/* sections: every one has the same header (caption title, hint, meta, chevron) */
.section{scroll-margin-top:116px;margin:0;padding:0 0 26px;}
details.section>summary{display:flex;align-items:center;gap:8px 12px;flex-wrap:wrap;min-height:34px;
  list-style:none;cursor:pointer;padding-bottom:8px;border-bottom:1.5px solid var(--line);}
details.section>summary::-webkit-details-marker{display:none;}
details.section>summary::after{content:"";width:7px;height:7px;flex:0 0 auto;margin:0 4px 3px 2px;
  border-right:2px solid var(--fg);border-bottom:2px solid var(--fg);
  transform:rotate(45deg);transition:transform .18s ease;}
details.section:not([open])>summary::after{transform:rotate(-45deg);margin-bottom:0;}
.se-title{display:inline-block;font-size:20px;background:var(--yellow);color:var(--on-yellow);
  border:1.5px solid var(--edge);box-shadow:2px 2px 0 var(--shadow);padding:4px 10px 2px;border-radius:3px;
  transform:rotate(-1.2deg);white-space:nowrap;margin:0;}
.hint{color:var(--muted);font-size:13px;}
.sec-meta{margin-left:auto;display:flex;align-items:center;gap:10px;flex-wrap:wrap;justify-content:flex-end;}
.sec-sum{font-size:12px;font-weight:600;white-space:nowrap;}
.sec-stamp{color:var(--muted);font-size:12px;white-space:nowrap;}
.sec-body{padding-top:10px;}
.quiet{padding:4px 0;}
/* Alfred speaks: the butler's face and a short line in a speech bubble */
.alfred{display:flex;align-items:center;gap:10px;}
.alfred svg{width:30px;height:30px;flex:0 0 auto;}
.says{position:relative;margin:0;padding:4px 12px;font-size:13px;color:var(--fg);background:var(--panel);
  border:1.5px solid var(--edge);border-radius:12px;box-shadow:1.5px 1.5px 0 var(--shadow);}
.says::before{content:"";position:absolute;left:-6px;top:50%;width:8px;height:8px;margin-top:-4px;
  background:var(--panel);border-left:1.5px solid var(--edge);border-bottom:1.5px solid var(--edge);
  transform:rotate(45deg);}
/* the briefing: a bigger Alfred with one bubble per topic (GitHub, Slack, recap) */
.brief{display:flex;align-items:flex-start;gap:14px;margin:0 0 28px;}
.brief-face{width:56px;height:56px;flex:0 0 auto;filter:drop-shadow(2px 2px 0 var(--shadow));}
.brief-lines{display:flex;flex-direction:column;align-items:flex-start;gap:8px;min-width:0;padding-top:4px;}
.brief .says{font-size:14px;padding:6px 14px;line-height:1.5;}
.brief .says+.says::before{display:none;}
.brief .says:first-child::before{top:18px;}
.say-acts{display:inline-flex;gap:6px;margin-left:10px;vertical-align:middle;}
.jump{font-weight:700;white-space:nowrap;text-decoration:underline;text-decoration-color:var(--hero);text-decoration-thickness:2px;
  text-underline-offset:3px;}
.jump:hover{background:var(--yellow);color:var(--on-yellow);}
/* questions marked "not ours": one folded line under the table */
.left-out{margin-top:10px;font-size:12px;color:var(--muted);}
.left-out>summary{cursor:pointer;width:fit-content;}
.left-out>summary:hover{color:var(--fg);}
.left-out ul{list-style:none;margin:6px 0 0;padding:0 0 0 14px;display:flex;flex-direction:column;gap:2px;}
.left-out a{color:var(--muted);}
.not-ours{margin-left:10px;font-size:11px;padding:1px 8px;font-weight:600;}
.age-note{margin:0 0 6px;color:var(--muted);font-size:12px;}
/* row titles read as links */
td a:not(.btn),.q-row>a{text-decoration:underline;text-decoration-color:var(--line);text-decoration-thickness:1.5px;
  text-underline-offset:3px;}
td a:not(.btn):hover,.q-row>a:hover{text-decoration-color:currentColor;}
.tag{display:inline-block;margin-left:8px;font-size:11px;font-weight:600;padding:0 6px;border-radius:3px;
  border:1px solid var(--line);color:var(--muted);vertical-align:1px;}
/* Alfred folded: one line of counts beside his face */
/* your reply: a bubble from the other side, tail on the right */
.reply{align-self:flex-end;position:relative;font:inherit;font-size:14px;font-weight:600;cursor:pointer;
  padding:5px 14px;margin:2px 8px 0 0;color:var(--on-yellow);background:var(--yellow);
  border:1.5px solid var(--edge);border-radius:12px;box-shadow:1.5px 1.5px 0 var(--shadow);
  transition:transform .08s ease,box-shadow .08s ease;}
.reply::after{content:"";position:absolute;right:-6px;top:50%;width:8px;height:8px;margin-top:-4px;
  background:var(--yellow);border-right:1.5px solid var(--edge);border-top:1.5px solid var(--edge);
  transform:rotate(45deg);}
.reply:hover{filter:brightness(1.05);}
.reply:active{transform:translate(1.5px,1.5px);box-shadow:0 0 0 var(--shadow);}
.brief-unfold{display:none;align-items:center;gap:10px;font:inherit;font-size:13px;color:var(--fg);background:none;
  border:0;padding:0;cursor:pointer;text-align:left;}
.brief-unfold svg{width:30px;height:30px;flex:0 0 auto;}
.unfold-cue{color:var(--muted);font-size:12px;margin-left:4px;}
.brief-unfold:hover .unfold-cue{color:var(--fg);text-decoration:underline;}
.brief.is-folded{margin-bottom:20px;}
.brief.is-folded>.brief-face,.brief.is-folded>.brief-lines{display:none;}
.brief.is-folded>.brief-unfold{display:inline-flex;}
/* nav: a Slack section not checked yet is greyed (Alfred asks for it at the top) */
.side a:has(.nav-n[data-state="idle"]){opacity:.55;}
/* recap coverage, after the recap is drafted */
.rc{display:inline-block;margin-left:8px;font-size:11px;font-weight:700;padding:0 6px;border-radius:3px;
  border:1px solid;vertical-align:1px;white-space:nowrap;}
.rc-in{color:var(--green);border-color:var(--green);}
.rc-out{color:var(--hero);border-color:var(--hero);}
/* a drift's plan, terraform style */
.delta{display:inline-flex;gap:6px;margin:0 8px;font-size:12px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;}
.delta .d-add{color:var(--green);} .delta .d-chg{color:var(--amber);} .delta .d-del{color:var(--red);}
.delta .zero{color:var(--muted);font-weight:400;}
.job-status{display:inline-flex;align-items:center;gap:7px;color:var(--muted);font-size:12px;}
.spin{width:11px;height:11px;border-radius:50%;border:2px solid var(--line);
  border-top-color:var(--hero);animation:spin .8s linear infinite;flex:0 0 auto;}
@keyframes spin{to{transform:rotate(360deg)}}
.notice{border:1.5px solid var(--amber);color:var(--amber);border-radius:6px;padding:8px 12px;
  margin:4px 0 8px;font-size:13px;background:color-mix(in srgb,var(--amber) 8%,transparent);}
.err{border:1.5px solid var(--red);color:var(--red);border-radius:6px;padding:8px 12px;margin:4px 0 8px;
  background:color-mix(in srgb,var(--red) 8%,transparent);}
.nothing{color:var(--muted);padding:6px 0;}
.is-refreshing{opacity:.5;transition:opacity .15s;pointer-events:none;}
.sk{height:11px;border-radius:5px;margin:13px 0;background:var(--panel);position:relative;overflow:hidden;}
.sk::after{content:"";position:absolute;inset:0;transform:translateX(-100%);
  background:linear-gradient(90deg,transparent,var(--line),transparent);animation:shimmer 1.4s ease-in-out infinite;}
@keyframes shimmer{to{transform:translateX(100%)}}

/* tables and rows stay calm: the data is the point */
.table-wrap{overflow-x:auto;-webkit-overflow-scrolling:touch;}
table{width:100%;border-collapse:collapse;font-size:13px;}
th{text-align:left;color:var(--muted);font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.05em;
  border-bottom:1px solid var(--line);padding:4px 10px 6px 0;white-space:nowrap;}
td{padding:7px 10px 7px 0;border-bottom:1px solid var(--line);vertical-align:top;}
#pr-tbody td{vertical-align:middle;height:36px;padding-top:4px;padding-bottom:4px;}
tbody tr:last-child td{border-bottom:0;}
tbody tr:hover td{background:color-mix(in srgb,var(--yellow) 16%,transparent);}
.when{color:var(--muted);white-space:nowrap;}
td.chan{white-space:nowrap;}
.age-row td{color:var(--muted);font-size:12px;padding-top:14px;background:none !important;}
/* a fold under a table: older alerts, the blocked bot PRs */
.age-toggle{display:inline-flex;align-items:center;gap:8px;font:inherit;font-size:12px;font-weight:600;
  color:var(--muted);background:none;border:0;padding:4px 0;cursor:pointer;}
.age-toggle::after{content:"";width:6px;height:6px;border-right:1.5px solid currentColor;border-bottom:1.5px solid currentColor;
  transform:rotate(-45deg);transition:transform .18s ease;}
.age-toggle[aria-expanded="true"]::after{transform:rotate(45deg);margin-top:-3px;}
.age-toggle:hover{color:var(--fg);text-decoration:underline;text-underline-offset:3px;}
.age-toggle:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:3px;}
.pr-quiet{border-top:1px solid var(--line);padding-top:6px;}
/* repeats of one alert, folded under the newest */
.grp{margin-top:3px;font-size:12px;color:var(--muted);}
.grp>summary{cursor:pointer;width:fit-content;}
.grp>summary:hover{color:var(--fg);}
.grp ul{list-style:none;margin:4px 0 0;padding:0;display:flex;flex-wrap:wrap;gap:2px 14px;}
.grp a{color:var(--muted);}
tr.aged td,tr.aged a{color:var(--muted);}
.q-row{display:flex;gap:10px;align-items:baseline;padding:7px 0;border-bottom:1px solid var(--line);font-size:13px;}
.q-row:last-child{border-bottom:0;}
.q-row .kind{color:var(--muted);flex:0 0 68px;}
.q-row .when{margin-left:auto;}
/* a leftover another section already lists: muted, with the way there */
.q-row.is-dup>a[data-item],.q-row.is-dup>span:not(.kind){color:var(--muted);}
.also{font-size:11px;font-weight:600;white-space:nowrap;color:var(--muted);text-decoration:underline;
  text-decoration-color:var(--line);text-underline-offset:3px;}
.also:hover{color:var(--fg);text-decoration-color:currentColor;}

/* status: dot + word, one vocabulary for checks, mergeability, verdicts */
.st{display:inline-flex;align-items:center;gap:6px;white-space:nowrap;}
.st::before{content:"";width:8px;height:8px;border-radius:50%;background:var(--dot-off);flex:0 0 auto;}
.st-ok::before{background:var(--dot-green)} .st-bad::before{background:var(--dot-red)}
.st-warn::before{background:var(--dot-amber)}
.st-off{color:var(--muted)}
/* one meaning per colour: green ready, red failing, amber waiting or conflicting, grey blocked */
.appr{font-weight:600;} .appr-ok{color:var(--green);} .appr-warn{color:var(--amber);}
/* PR rows that need you get an inked bar: green ready, red failing, amber conflicting */
#pr-tbody td:first-child{padding-left:10px;}
#pr-tbody tr.row-ok td:first-child{box-shadow:inset 4px 0 0 var(--dot-green);}
#pr-tbody tr.row-bad td:first-child{box-shadow:inset 4px 0 0 var(--dot-red);}
#pr-tbody tr.row-warn td:first-child{box-shadow:inset 4px 0 0 var(--dot-amber);}
#pr-tbody tr td:first-child+td a{font-weight:500;}

/* PR filter bar: toggle chips, no raw checkboxes */
.pr-controls{display:flex;flex-wrap:wrap;gap:10px 22px;align-items:center;margin:2px 0 12px;}
.f-group{display:flex;align-items:center;gap:6px;flex-wrap:wrap;}
.f-label{color:var(--muted);font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.05em;margin-right:2px;}
.chip{position:relative;display:inline-flex;cursor:pointer;}
.chip input{position:absolute;inset:0;opacity:0;margin:0;cursor:pointer;}
.chip span{font-size:12px;font-weight:500;line-height:1.3;padding:3px 11px;border:1.5px solid var(--line);
  border-radius:999px;background:var(--bg);color:var(--fg);white-space:nowrap;
  transition:background .12s ease,border-color .12s ease,box-shadow .12s ease;}
.chip:hover span{border-color:var(--edge);}
.chip input:checked+span{background:var(--yellow);color:var(--on-yellow);border-color:var(--edge);
  font-weight:700;box-shadow:1.5px 1.5px 0 var(--shadow);}
.chip input:focus-visible+span{outline:2px solid var(--accent);outline-offset:2px;}
.chip b{font-weight:700;margin-left:5px;color:var(--muted);}
.chip input:checked+span b{color:var(--on-yellow);}
.pr-controls select,.pager select,.metrics-ask select{font:inherit;font-size:12px;
  font-weight:500;color:var(--fg);background-color:var(--bg);border:1.5px solid var(--line);border-radius:999px;
  padding:3px 11px;line-height:1.3;transition:border-color .12s ease;}
.pr-controls select,.pager select,.metrics-ask select{appearance:none;-webkit-appearance:none;cursor:pointer;
  padding-right:28px;background-repeat:no-repeat;background-position:right 10px center;
  background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6' viewBox='0 0 10 6' fill='none' stroke='%23888' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M1 1l4 4 4-4'/%3E%3C/svg%3E");}
.pr-controls select:hover,.pager select:hover,.metrics-ask select:hover{border-color:var(--edge);}
.pr-sort{margin-left:auto;}
.pager{display:flex;align-items:center;gap:10px;margin-top:12px;font-size:12px;color:var(--muted);}
.pager .per{margin-left:auto;display:inline-flex;align-items:center;gap:6px;}
.merge-cell{display:inline-flex;align-items:center;gap:10px;white-space:nowrap;}
.merge-err{color:var(--red);font-size:12px;}
.login-btn{margin:0 2px 0 8px;color:var(--fg);}
body:not([data-served]) .login-btn{display:none;}
.reconnect-btn{font:inherit;font-size:12px;margin-left:8px;padding:2px 10px;white-space:nowrap;
  border:1.5px solid var(--red);border-radius:6px;background:var(--bg);color:var(--red);cursor:pointer;}
.reconnect-btn:hover{background:color-mix(in srgb,var(--red) 14%,transparent);}

/* metrics view */
.metrics-head{display:flex;align-items:center;gap:10px;flex-wrap:wrap;min-height:34px;padding-bottom:8px;
  border-bottom:1.5px solid var(--line);}
.metrics-intro{max-width:68ch;color:var(--muted);margin:12px 0 14px;}
.metrics-ask{display:flex;align-items:center;gap:10px;flex-wrap:wrap;}
.metrics-ask label{display:inline-flex;align-items:center;gap:6px;color:var(--muted);font-size:13px;}
.metrics-progress{list-style:none;padding:0;margin:12px 0 0;display:flex;flex-direction:column;gap:6px;
  font-size:13px;color:var(--muted);}
.metrics-progress li{display:flex;align-items:center;gap:8px;}
.m-block{padding:26px 0 0;}
.m-lede{margin:12px 0 10px;max-width:75ch;}
.m-note{color:var(--muted);font-size:12px;max-width:80ch;margin:8px 0 0;}
td.r,th.r{text-align:right;padding-right:18px;}
.bar-cell{min-width:150px;}
.bar-cell .bar{display:inline-block;height:9px;border-radius:2px;background:var(--hero);
  vertical-align:middle;margin-right:8px;min-width:2px;}

@media (prefers-reduced-motion: reduce){
  .spin,.sk::after,.nav-n[data-state="busy"]{animation:none;}
  .btn:active{transform:none;}
}
@media(max-width:860px){
  .wrap{padding:0 14px 48px;}
  .topbar::before{inset:0 -14px;}
  .wordmark{font-size:28px;} .mast svg{width:52px;height:52px;}
  .shell{grid-template-columns:minmax(0,1fr);gap:14px;padding-top:12px;}
  .side{position:static;flex-direction:row;flex-wrap:wrap;gap:4px;}
  .side a{padding:3px 9px;}
  .side hr{display:none;}
  .section{scroll-margin-top:150px;}
  details.section>summary{flex-wrap:nowrap;}
  .se-title{white-space:normal;font-size:18px;}
  th,td{padding-right:8px;}
  .pr-sort{margin-left:0;}
  .q-row{flex-wrap:wrap;gap:4px 10px;}
  .q-row>a{min-width:0;overflow-wrap:anywhere;}
}
/* phones: each table row becomes a short card, the row's subject first and
   its status on a line under it, so nothing hides off to the right */
@media(max-width:600px){
  .table-wrap table,.table-wrap tbody,.table-wrap tr{display:block;}
  .table-wrap tbody[hidden]{display:none;}
  .table-wrap thead{display:none;}
  .table-wrap tr{display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 12px;padding:8px 0;
    border-bottom:1px solid var(--line);}
  .table-wrap tbody tr:last-child{border-bottom:0;}
  .table-wrap td{display:block;border:0;padding:0;height:auto !important;font-size:12px;}
  .table-wrap td.main{order:-1;flex:1 0 100%;font-size:13px;overflow-wrap:anywhere;}
  .table-wrap td[colspan]{flex:1 0 100%;}
  .table-wrap td[data-label]::before{content:attr(data-label);color:var(--muted);margin-right:6px;}
  .table-wrap td.chan{white-space:normal;}
  #pr-tbody td,#pr-tbody td:first-child{padding:0;}
  .q-row .kind{flex:0 0 auto;min-width:56px;}
  .q-row>a[data-item],.q-row>span:not(.kind){flex:1 1 220px;}
  #pr-tbody tr.row-ok td:first-child,#pr-tbody tr.row-bad td:first-child,
  #pr-tbody tr.row-warn td:first-child{box-shadow:none;}
  tbody tr:hover td{background:none;}
}
"""

_ICON_REFRESH = ('<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" '
                 'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
                 '<path d="M13.5 8a5.5 5.5 0 1 1-1.6-3.9"/><path d="M13.5 2.5v3h-3"/></svg>')
_ICON_SUN = ('<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" '
             'stroke-linecap="round" aria-hidden="true"><circle cx="8" cy="8" r="3"/>'
             '<path d="M8 1.5v1.5M8 13v1.5M1.5 8H3M13 8h1.5M3.4 3.4l1 1M11.6 11.6l1 1M3.4 12.6l1-1M11.6 4.4l1-1"/></svg>')
_ICON_MOON = ('<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" '
              'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
              '<path d="M13.5 9.5A5.5 5.5 0 0 1 6.5 2.5a5.5 5.5 0 1 0 7 7z"/></svg>')

# Masthead emblem, drawn here so the page needs no icon font or image.
def _burst_points(n: int = 12, cx: float = 24, cy: float = 24, outer: float = 23, inner: float = 16.5) -> str:
    import math
    pts = []
    for i in range(n * 2):
        r = outer if i % 2 == 0 else inner
        ang = math.pi * i / n - math.pi / 2
        pts.append(f"{cx + r * math.cos(ang):.1f},{cy + r * math.sin(ang):.1f}")
    return " ".join(pts)


# The butler behind the hero: an original head-and-shoulders mark in the spirit
# of the classic gentleman's gentleman (long lean face, bald crown with white
# hair swept back at the sides, one raised brow, pencil moustache, wing collar,
# black bow tie and tailcoat). `hero` / `yellow` / `ring` are parameters so the
# same drawing serves the page (CSS variables) and the favicon (fixed colours).
_INK = "#17142a"
_SKIN = "#f3cfae"
_HAIR = "#f4f4f8"


def _butler_svg(hero: str = "var(--hero)", yellow: str = "var(--yellow)", ring: str = "var(--shadow)",
                extra: str = 'role="img" aria-label="The butler"', cid: str = "logo-clip") -> str:
    k = _INK
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" {extra}>'
        f'<defs><clipPath id="{cid}"><circle cx="24" cy="24" r="20.2"/></clipPath></defs>'
        f'<circle cx="24" cy="24" r="22.6" fill="{hero}" stroke="{ring}" stroke-width="1.4"/>'
        f'<circle cx="24" cy="24" r="20.2" fill="{yellow}" stroke="{k}" stroke-width="1.2"/>'
        f'<g clip-path="url(#{cid})" stroke-linejoin="round" stroke-linecap="round">'
        # tailcoat, with satin lapels
        f'<path d="M3 48Q5 36.500 17.500 34.200L24 41l6.500-6.800Q43 36.500 45 48z" fill="{k}"/>'
        f'<path d="M17.500 34.200 14.500 39.500 20 38 24 45M30.500 34.200 33.500 39.500 28 38 24 45" fill="none" '
        'stroke="#4a4763" stroke-width=".9"/>'
        # shirt front and wing collar
        f'<path d="M18.300 33.800 24 45l5.700-11.200z" fill="#fff" stroke="{k}" stroke-width=".9"/>'
        f'<path d="M19.600 31.400 17.800 34.600 22.200 35.600zM28.400 31.400 30.200 34.600 25.800 35.600z" fill="#fff" stroke="{k}" stroke-width=".9"/>'
        # neck
        f'<path d="M20.800 28.500h6.400v4L24 35.400 20.800 32.500z" fill="#e4bb97" stroke="{k}" stroke-width=".9"/>'
        # ears
        f'<path d="M17.200 18.600c-1.700-.600-2.500.700-2.200 2.400.300 1.700 1.300 3 2.700 2.800z" fill="{_SKIN}" stroke="{k}" stroke-width=".9"/>'
        f'<path d="M30.800 18.600c1.700-.600 2.500.700 2.200 2.400-.300 1.700-1.300 3-2.700 2.800z" fill="{_SKIN}" stroke="{k}" stroke-width=".9"/>'
        # long, lean head
        f'<path d="M17.300 17.200C17.300 10.800 20.200 6.600 24 6.600s6.700 4.200 6.700 10.600c0 3.300-.500 6.600-1.700 9.300-1.200 2.800-3 4.800-5 4.800s-3.800-2-5-4.800c-1.200-2.700-1.700-6-1.700-9.300z" '
        f'fill="{_SKIN}" stroke="{k}" stroke-width="1.100"/>'
        # white hair swept back at the temples, bald crown between
        f'<path d="M17.300 18.200c-1-4.800.300-9 3.500-11-.300.900-1.600 2-1.900 4.300-.200 1.800.100 3.800-.300 5.200z" fill="{_HAIR}" stroke="{k}" stroke-width=".8"/>'
        f'<path d="M30.700 18.200c1-4.800-.300-9-3.500-11 .300.900 1.600 2 1.900 4.300.200 1.800-.100 3.800.300 5.200z" fill="{_HAIR}" stroke="{k}" stroke-width=".8"/>'
        # forehead lines
        f'<path d="M21.700 11.300q2.300-.700 4.600 0M22.200 13.100q1.800-.500 3.600 0" fill="none" stroke="#c99f7c" stroke-width=".6"/>'
        # brows: the left one raised
        f'<path d="M19.400 15.300q1.600-1.700 3.400-.700" fill="none" stroke="{_HAIR}" stroke-width="1.700"/>'
        f'<path d="M25.200 15.700q1.700-.700 3.400.300" fill="none" stroke="{_HAIR}" stroke-width="1.700"/>'
        f'<path d="M19.400 15.300q1.600-1.700 3.400-.700M25.200 15.700q1.700-.700 3.400.300" fill="none" stroke="{k}" stroke-width=".7"/>'
        # heavy-lidded eyes
        f'<path d="M19.900 18.200q1.300-.900 2.600 0M25.500 18.200q1.300-.900 2.600 0" fill="none" stroke="{k}" stroke-width=".8"/>'
        f'<circle cx="21.200" cy="18.700" r=".7" fill="{k}"/><circle cx="26.800" cy="18.700" r=".7" fill="{k}"/>'
        f'<path d="M20 20.200q1.200.500 2.400 0M25.600 20.200q1.200.500 2.400 0" fill="none" stroke="#c99f7c" stroke-width=".5"/>'
        # long nose
        f'<path d="M24.300 17.800c.300 2 .900 3.500.800 4.700-.500.500-1.300.500-1.900.200" fill="none" stroke="{k}" stroke-width=".8"/>'
        # cheek lines
        f'<path d="M20.300 22.600q-.700 1.500-.200 3M27.700 22.600q.700 1.500.200 3" fill="none" stroke="#c99f7c" stroke-width=".6"/>'
        # pencil moustache and a level mouth
        f'<path d="M20.600 24.800q1.900-1.300 3.400-.400 1.500-.900 3.400.400-1.800.300-3.400-.100-1.600.400-3.400.100z" fill="{k}"/>'
        f'<path d="M22.300 26.900q1.700.400 3.400 0" fill="none" stroke="{k}" stroke-width=".7"/>'
        # black bow tie
        f'<path d="M24 34.100l-4.400-2.200v4.600zM24 34.100l4.400-2.200v4.600z" fill="{k}" stroke="{k}" stroke-width=".8"/>'
        f'<rect x="22.900" y="32.900" width="2.200" height="2.400" rx=".5" fill="#4a4763" stroke="{k}" stroke-width=".6"/>'
        '</g></svg>')


_LOGO = _butler_svg()
# Alfred's face beside his lines; one shared clip id is fine, every copy is the same shape.
_ALFRED_FACE = _butler_svg(extra='aria-hidden="true" focusable="false"', cid="alfred-clip")
_LOGO_BRIEF = _butler_svg(extra='aria-hidden="true" focusable="false" class="brief-face"', cid="brief-clip")


def _alfred(line: str) -> str:
    """A short line from the butler, in a speech bubble."""
    return f'<div class="alfred">{_ALFRED_FACE}<p class="says">{escape(line)}</p></div>'


def _favicon_href() -> str:
    """The same butler as a browser-tab icon. A favicon cannot read the page's
    CSS variables, so the colours are fixed; base64 keeps the page one file."""
    import base64
    svg = _butler_svg(hero="#e0282e", yellow="#ffd23f", ring=_INK, extra="")
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


def _font_face() -> str:
    """The comic display face, embedded so the page stays one self-contained file."""
    import base64
    import os
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "bangers-400-latin.woff2")
    try:
        with open(path, "rb") as fh:
            data = base64.b64encode(fh.read()).decode()
    except OSError:
        return ""
    return ('@font-face{font-family:"Bangers";font-style:normal;font-weight:400;font-display:swap;'
            f'src:url(data:font/woff2;base64,{data}) format("woff2");}}')


_FONT_FACE = _font_face()

_VERDICT_TONE = {"unanswered": "bad", "partial": "warn", "answered": "ok"}

# Dark/light toggle. No forced theme → the page follows the OS (prefers-color-scheme).
# Clicking sets an explicit data-theme on <html> and remembers it in localStorage,
# which overrides the OS until toggled back. Shown everywhere (served or not).
_THEME_JS = r"""
(function(){
  var root = document.documentElement, btn = document.getElementById('theme-btn');
  var KEY = 'superhero-theme';
  var SUN = __SUN__, MOON = __MOON__;
  function sysDark(){ return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches; }
  function effective(){ var t = root.getAttribute('data-theme'); return t || (sysDark() ? 'dark' : 'light'); }
  function sync(){ if(!btn) return; var dark = effective() === 'dark';
    btn.innerHTML = dark ? SUN : MOON;
    btn.setAttribute('aria-label', dark ? 'Switch to light theme' : 'Switch to dark theme');
    btn.title = btn.getAttribute('aria-label'); }
  var saved = null;
  try { saved = localStorage.getItem(KEY); } catch(e){}
  if(saved === 'dark' || saved === 'light') root.setAttribute('data-theme', saved);
  sync();
  if(btn) btn.onclick = function(){
    var next = effective() === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    try { localStorage.setItem(KEY, next); } catch(e){}
    sync();
  };
})();
"""

_PR_JS = r"""
(function(){
  var tbody = document.getElementById('pr-tbody');
  if(!tbody) return;
  function data(){ return window.__PRS__ || []; }
  var page = 0;
  var SAFE_URL = /^https?:\/\/[^\s"'<>]+$/i;
  function esc(s){ s = (s==null?'':''+s);
    return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }
  function ms(s){ var t = s ? Date.parse(s) : NaN; return isNaN(t) ? 0 : t; }
  function fmt(s){ if(!s) return ''; var d = new Date(s); if(isNaN(d)) return '';
    return d.toLocaleDateString(undefined,{day:'numeric',month:'short'}); }
  function rel(s){ var t = ms(s); if(!t) return '';
    var days = Math.floor((Date.now()-t)/86400000);
    if(days <= 0) return 'today';
    if(days === 1) return '1d ago';
    if(days < 7) return days+'d ago';
    var w = Math.floor(days/7); return w===1 ? '1w ago' : w+'w ago'; }
  function checked(name){ return Array.prototype.slice
    .call(document.querySelectorAll('input[name="'+name+'"]:checked')).map(function(c){return c.value;}); }
  var mergeOrder = {ready:0, conflicts:1, blocked:2};
  function byUpdated(a,b){ return ms(b.updated)-ms(a.updated); }
  function needOrder(r){
    if(r.mergeable === 'ready') return 0;
    if(r.checks === 'failing') return 1;
    if(r.mergeable === 'conflicts') return 2;
    if(r.type === 'human') return 3;
    return 4; }
  var sorters = {
    'action':       function(a,b){ return (needOrder(a)-needOrder(b)) || byUpdated(a,b); },
    'mergeable':    function(a,b){ return ((mergeOrder[a.mergeable]??9)-(mergeOrder[b.mergeable]??9)) || byUpdated(a,b); },
    'updated-desc': byUpdated,
    'created-desc': function(a,b){ return ms(b.created)-ms(a.created); },
    'created-asc':  function(a,b){ return ms(a.created)-ms(b.created); },
    'approvals':    function(a,b){ return (b.approvals/b.required)-(a.approvals/a.required); }
  };
  var checkTone = {passing:'ok', failing:'bad', pending:'warn', none:'off'};
  var mergeTone = {ready:'ok', conflicts:'warn', blocked:'off'};
  function ageOf(r){ var t = ms(r.created); if(!t) return '';
    var days = (Date.now()-t)/86400000;
    return days < 7 ? 'week' : (days <= 30 ? 'weeks' : 'month'); }
  // Bot PRs nobody can act on yet (blocked, checks not failing) fold under the
  // table while no filter is set: they are the backlog, not today's work.
  var BOTS = ['dependabot','cerebro'], QKEY = 'superhero-pr-quiet';
  function isQuiet(r){ return BOTS.indexOf(r.type) >= 0 && r.mergeable === 'blocked' && r.checks !== 'failing'; }
  function showQuiet(){ try { return localStorage.getItem(QKEY) === 'shown'; } catch(e){ return false; } }
  function rowTone(r){
    if(r.mergeable === 'ready') return 'row-ok';
    if(r.checks === 'failing') return 'row-bad';
    if(r.mergeable === 'conflicts') return 'row-warn';
    return ''; }
  function appr(r){ var ok = r.required && r.approvals >= r.required;
    return '<span class="appr appr-'+(ok?'ok':'warn')+'">'+esc(r.approvals)+'/'+esc(r.required)+'</span>'; }
  function st(word, tone){ return '<span class="st st-'+(tone||'off')+'">'+esc(word)+'</span>'; }
  var ACTIONS_RUN = /\/actions\/runs\/\d+/;
  function checksCell(r){
    var f = r.failing || [];
    if(r.checks !== 'failing' || !f.length) return st(r.checks, checkTone[r.checks]);
    var names = f.map(function(c){ return c.name; }).join(', ');
    var first = f.filter(function(c){ return c.url; })[0];
    var word = (first && SAFE_URL.test(first.url)) ? '<a class="st st-bad" href="'+esc(first.url)+'" title="Failed: '+esc(names)+'">failing</a>'
                     : st('failing', 'bad');
    var runs = f.map(function(c){ return c.url; }).filter(function(u){ return ACTIONS_RUN.test(u||''); });
    var btn = (window.__SERVED__ && runs.length)
      ? '<button class="btn btn-sm rerun-btn" data-urls="'+esc(JSON.stringify(runs))+'" title="Re-run the failed jobs">Re-run</button>' : '';
    return '<span class="merge-cell">'+word+btn+'</span>';
  }
  function isReady(r){ return r.mergeable === 'ready'; }
  var shown = [], bulk = false;
  function mergeBtn(r){
    if(!window.__SERVED__ || r.mergeable !== 'ready') return '';
    return '<button class="btn btn-sm merge-btn" data-url="'+esc(r.url)+'">Merge</button>';
  }
  function dropRow(url){
    window.__PRS__ = data().filter(function(r){ return r.url !== url; });
    apply();
  }
  function mergeOne(url, head){
    return fetch('/merge', {method:'POST', headers:{'Content-Type':'application/json'},
                            body: JSON.stringify({url:url, head:head||''})}).then(function(r){ return r.json(); });
  }
  function headOf(url){
    var r = data().filter(function(x){ return x.url === url; })[0];
    return (r && r.head) || '';
  }
  function afterMerge(){ if(window.__superheroPoll) window.__superheroPoll(); }
  var bulkBtn = document.getElementById('pr-merge-all'), bulkMsg = document.getElementById('pr-bulk-msg');
  if(bulkBtn) bulkBtn.addEventListener('click', function(ev){
    ev.preventDefault(); ev.stopPropagation();
    if(bulk) return;
    var todo = shown.filter(isReady);
    if(!todo.length) return;
    if(!window.confirm('Squash-merge these '+todo.length+' PRs?\n\n'+todo.map(function(r){
      return r.repo+': '+r.title; }).join('\n'))) return;
    bulk = true; bulkBtn.disabled = true;
    var i = 0, ok = 0, failed = [];
    (function next(){
      if(i >= todo.length){
        bulk = false; bulkBtn.disabled = false;
        if(bulkMsg){
          bulkMsg.textContent = 'Merged '+ok+(failed.length ? ' · '+failed.length+' failed' : '');
          bulkMsg.className = failed.length ? 'merge-err' : 'sec-stamp';
          bulkMsg.title = failed.join('\n');
        }
        apply(); afterMerge(); return;
      }
      var r = todo[i++];
      bulkBtn.textContent = 'Merging '+i+' of '+todo.length+'…';
      mergeOne(r.url, r.head).then(function(d){
        if(d && d.ok && !d.queued){ ok++; window.__PRS__ = data().filter(function(x){ return x.url !== r.url; }); }
        else if(d && d.ok){ failed.push(r.repo+': queued, not merged yet'); }
        else failed.push(r.repo+': '+((d && d.error) || 'merge failed'));
      }).catch(function(){ failed.push(r.repo+': no answer from the server'); }).then(next);
    })();
  });
  tbody.addEventListener('click', function(ev){
    var rb = ev.target && ev.target.closest && ev.target.closest('.rerun-btn');
    if(rb && !rb.disabled){
      rb.disabled = true; rb.textContent = 'Re-running…'; rb.classList.remove('failed');
      fetch('/rerun', {method:'POST', headers:{'Content-Type':'application/json'},
                       body: JSON.stringify({urls: JSON.parse(rb.getAttribute('data-urls') || '[]')})})
        .then(function(r){ return r.json(); })
        .then(function(d){
          if(d && d.ok){ rb.textContent = 'Re-run started'; }
          else { rb.disabled = false; rb.textContent = 'Retry re-run'; rb.classList.add('failed');
                 rb.title = (d && d.error) || 're-run failed'; }
        })
        .catch(function(){ rb.disabled = false; rb.textContent = 'Retry re-run'; rb.classList.add('failed'); });
      return;
    }
    var btn = ev.target && ev.target.closest && ev.target.closest('.merge-btn');
    if(!btn || btn.disabled) return;
    var url = btn.getAttribute('data-url');
    var head = headOf(url);
    if(!window.confirm('Squash-merge this PR?\n\n'+url)) return;
    btn.disabled = true; btn.textContent = 'Merging…'; btn.classList.remove('failed');
    var cell = btn.parentNode, old = cell.querySelector('.merge-err'); if(old) old.remove();
    mergeOne(url, head)
      .then(function(d){
        if(d && d.ok && d.unverified){ btn.textContent = 'Sent'; btn.title = 'GitHub accepted the merge but its state could not be read: hit Refresh rather than merging again'; }
        else if(d && d.ok && d.queued){ btn.textContent = 'Queued'; btn.title = 'GitHub queued it (merge queue or auto-merge): it stays listed until it merges'; }
        else if(d && d.ok){ btn.textContent = 'Merged'; setTimeout(function(){ dropRow(url); afterMerge(); }, 900); }
        else {
          btn.disabled = false; btn.textContent = 'Retry merge'; btn.classList.add('failed');
          var e = document.createElement('span'); e.className = 'merge-err';
          e.textContent = (d && d.error) ? d.error : 'merge failed';
          cell.appendChild(e);
        }
      })
      .catch(function(){
        btn.disabled = false; btn.textContent = 'Retry merge'; btn.classList.add('failed');
      });
  });
  function skeleton(){
    var row = '<tr><td colspan="6"><div class="sk"></div></td></tr>';
    tbody.innerHTML = row + row + row + row;
    tbody.setAttribute('aria-busy', 'true');
  }
  function apply(){
    if(!window.__LIVE_LOADED__){ skeleton(); return; }
    tbody.removeAttribute('aria-busy');
    var teams = checked('team'), types = checked('type'), merges = checked('merge'), ages = checked('age'),
        checks = checked('checks');
    var nActive = teams.length + types.length + merges.length + ages.length + checks.length;
    var rows = data().filter(function(r){
      if(checks.length && checks.indexOf(r.checks)<0) return false;
      if(teams.length && !(r.team||'').split(', ').some(function(t){return teams.indexOf(t)>=0;})) return false;
      if(types.length && types.indexOf(r.type)<0) return false;
      if(merges.length && merges.indexOf(r.mergeable)<0) return false;
      if(ages.length && ages.indexOf(ageOf(r))<0) return false;
      return true;
    });
    var all = data();
    var quiet = nActive ? [] : rows.filter(isQuiet);
    var qWrap = document.getElementById('pr-quiet'), qBtn = document.getElementById('pr-quiet-toggle');
    var qOpen = showQuiet();
    if(qWrap){
      qWrap.hidden = !quiet.length;
      if(qBtn){
        qBtn.textContent = (qOpen ? 'Fold away the ' : 'Show the ') + quiet.length + ' blocked bot PR' + (quiet.length === 1 ? '' : 's');
        qBtn.setAttribute('aria-expanded', qOpen ? 'true' : 'false');
      }
    }
    if(quiet.length && !qOpen) rows = rows.filter(function(r){ return !isQuiet(r); });
    var s = sorters[document.getElementById('pr-sort').value];
    if(s) rows.sort(s);
    shown = rows;
    if(bulkBtn && !bulk){
      // ready PRs are never folded, so only a filter makes this "shown"
      var nReady = rows.filter(isReady).length, filtered = nActive > 0;
      bulkBtn.hidden = !window.__SERVED__ || !nReady;
      bulkBtn.textContent = filtered ? 'Merge '+nReady+' ready shown'
                                     : (nReady === 1 ? 'Merge the ready one' : 'Merge all '+nReady+' ready');
    }
    var sumEl = document.getElementById('pr-sum');
    if(sumEl){
      var ready = all.filter(function(r){return r.mergeable==='ready';}).length;
      var failing = all.filter(function(r){return r.checks==='failing';}).length;
      var p = [all.length + ' open'];
      if(ready) p.push(ready+' ready');
      if(failing) p.push(failing+' failing');
      sumEl.textContent = p.join(' · ');
    }
    var navN = document.getElementById('nav-n-prs');
    if(navN){ navN.textContent = all.length; navN.setAttribute('data-state', all.length ? 'done' : 'zero'); }
    var activeEl = document.getElementById('pr-active');
    if(activeEl) activeEl.textContent = nActive ? nActive : '';
    var clearEl = document.getElementById('pr-clear');
    if(clearEl) clearEl.hidden = !nActive;
    var size = parseInt(document.getElementById('pr-page-size').value, 10);
    var pages = Math.max(1, Math.ceil(rows.length/size));
    if(page >= pages) page = pages-1; if(page < 0) page = 0;
    var start = page*size, slice = rows.slice(start, start+size);
    var none = !all.length ? 'No open PRs in the owned repos.'
             : (nActive ? 'No PRs match these filters.' : 'Nothing needs you here. The blocked bot PRs are folded below.');
    tbody.innerHTML = slice.map(function(r){
      var tone = rowTone(r);
      return '<tr'+(tone?' class="'+tone+'"':'')+'>'
        + '<td class="muted nowrap">'+esc(r.repo)+'</td>'
        + '<td class="main"><a href="'+(SAFE_URL.test(r.url||'') ? esc(r.url) : '')+'" title="'+esc(r.team)+'">'+esc(r.title)+'</a>'
        + (r.type === 'human' ? '<span class="tag" title="Opened by a person, not a bot">human</span>' : '')+'</td>'
        + '<td data-label="Checks">'+checksCell(r)+'</td>'
        + '<td class="num" data-label="Approvals">'+appr(r)+'</td>'
        + '<td><span class="merge-cell">'+st(r.mergeable, mergeTone[r.mergeable])+mergeBtn(r)+'</span></td>'
        + '<td class="when" title="opened '+esc(fmt(r.created))+'">'+esc(rel(r.created))+'</td>'
        + '</tr>';
    }).join('') || '<tr><td colspan="6" class="nothing">'+none+'</td></tr>';
    if(window.superheroMarkRecap) window.superheroMarkRecap(tbody);
    document.getElementById('pr-page-info').textContent =
      rows.length ? (start+1)+'–'+Math.min(start+size, rows.length)+' of '+rows.length : '0 of 0';
    document.getElementById('pr-prev').disabled = page<=0;
    document.getElementById('pr-next').disabled = page>=pages-1;
  }
  function bind(){
    Array.prototype.slice.call(document.querySelectorAll('.pr-controls input,.pr-controls select,#pr-page-size'))
      .forEach(function(el){ el.oninput = function(){ page=0; apply(); }; });
    document.getElementById('pr-prev').onclick = function(){ page--; apply(); };
    document.getElementById('pr-next').onclick = function(){ page++; apply(); };
    var toggle = document.getElementById('pr-filter-toggle'), panel = document.getElementById('pr-filters');
    if(toggle && panel) toggle.onclick = function(){
      panel.open = !panel.open; toggle.setAttribute('aria-expanded', panel.open ? 'true' : 'false');
    };
    var qBtn = document.getElementById('pr-quiet-toggle');
    if(qBtn) qBtn.onclick = function(){
      try { localStorage.setItem(QKEY, showQuiet() ? 'folded' : 'shown'); } catch(e){}
      apply();
    };
    var clear = document.getElementById('pr-clear');
    if(clear) clear.onclick = function(){
      Array.prototype.slice.call(document.querySelectorAll('.pr-controls input[type=checkbox]'))
        .forEach(function(c){ c.checked = false; });
      page = 0; apply();
    };
  }
  // Alfred's "7 failing" / "2 ready to merge" links: jump to the PRs with that filter on.
  document.addEventListener('click', function(ev){
    var a = ev.target && ev.target.closest && ev.target.closest('a[data-pr-filter]');
    if(!a) return;
    var f = a.getAttribute('data-pr-filter').split(':');
    Array.prototype.slice.call(document.querySelectorAll('.pr-controls input[type=checkbox]'))
      .forEach(function(c){ c.checked = c.name === f[0] && c.value === f[1]; });
    page = 0; apply();
  });
  window.__superheroPR = { bind: bind, apply: function(){ page = 0; apply(); } };
  bind();
  apply();
})();
"""

# Refresh button logic, included only when the dashboard is served (served=True).
# Also runs once on load when the live sections have not been gathered yet, so
# the page itself opens without waiting for gh / spacectl.
_REFRESH_JS = r"""
(function(){
  var btn = document.getElementById('refresh-btn');
  if(!btn) return;
  var label = btn.innerHTML;
  function setSection(id, html, err){
    var el = document.getElementById(id);
    if(!el) return;
    el.innerHTML = err ? ('<div class="err">' + window.superheroErrBanner(err) + '</div>') : html;
  }
  function setPrError(err){
    var el = document.getElementById('pr-error');
    if(!el) return;
    el.innerHTML = window.superheroErrBanner(err);
    el.hidden = !err;
  }
  function setText(id, text){ var el = document.getElementById(id); if(el) el.textContent = text; }
  function setNav(key, n, err){
    var el = document.getElementById('nav-n-' + key); if(!el) return;
    el.textContent = err ? '!' : n;
    el.setAttribute('data-state', err ? 'error' : (n ? 'done' : 'zero'));
  }
  var NAMES = ['team','type','merge','age','checks'], SELECTS = ['pr-sort','pr-page-size'];
  function snapshotControls(){
    var s = {checks:{}, vals:{}};
    NAMES.forEach(function(n){ s.checks[n] = Array.prototype.slice
      .call(document.querySelectorAll('input[name="'+n+'"]:checked')).map(function(c){return c.value;}); });
    SELECTS.forEach(function(id){ var el=document.getElementById(id); if(el) s.vals[id]=el.value; });
    var panel = document.getElementById('pr-filters'); s.open = !!(panel && panel.open);
    return s;
  }
  function restoreControls(s){
    NAMES.forEach(function(n){ Array.prototype.slice.call(document.querySelectorAll('input[name="'+n+'"]'))
      .forEach(function(c){ c.checked = s.checks[n].indexOf(c.value) >= 0; }); });
    Object.keys(s.vals).forEach(function(id){ var el=document.getElementById(id); if(el) el.value=s.vals[id]; });
    var panel = document.getElementById('pr-filters'), toggle = document.getElementById('pr-filter-toggle');
    if(panel){ panel.open = s.open; if(toggle) toggle.setAttribute('aria-expanded', s.open ? 'true' : 'false'); }
  }
  var DIM = ['pr-tbody','tf-drift-body','await-2nd-body'];
  function dim(on){ DIM.forEach(function(id){ var el=document.getElementById(id);
    if(el) el.classList.toggle('is-refreshing', on); }); }
  function refresh(first){
    btn.disabled = true;
    if(!first){ btn.lastChild.textContent = 'Refreshing…'; dim(true); }
    var snap = snapshotControls();
    fetch(first ? '/refresh?initial=1' : '/refresh').then(function(r){ return r.json(); }).then(function(d){
      setPrError(d.pr_error);
      var wrap = document.getElementById('pr-controls-wrap');
      if(wrap) wrap.innerHTML = d.pr_controls_html;
      restoreControls(snap);  // keep the user's active filter/sort across refresh
      window.__PRS__ = d.pr_rows || [];
      window.__LIVE_LOADED__ = true;
      if(window.__superheroPR){ window.__superheroPR.bind(); window.__superheroPR.apply(); }
      if(d.pr_error) setNav('prs', 0, true);
      setSection('tf-drift-body', d.drifts_html, d.drifts_error);
      setSection('await-2nd-body', d.await_html, null);
      setText('drift-sum', d.drifts_error ? 'error' : (d.drift_chip || ''));
      setText('await-sum', d.await_chip || '');
      setNav('drifts', d.n_drifts || 0, !!d.drifts_error);
      setNav('await', d.n_await || 0, false);
      var nt = document.getElementById('nudge-text'); if(nt) nt.value = d.nudge_text || '';
      var nb = document.getElementById('nudge-btn'); if(nb) nb.hidden = !d.await_has_rows;
      setText('refresh-stamp', 'PRs refreshed ' + d.stamp);
      if(d.overview_html && window.__superheroSwap){
        window.__superheroSwap('alfred', d.overview_html);
        if(window.__superheroAlfred) window.__superheroAlfred();
      }
      if(window.superheroMarkRecap) window.superheroMarkRecap(document);
    }).catch(function(){
      setText('refresh-stamp', 'Refresh failed');
    }).finally(function(){ btn.disabled = false; btn.innerHTML = label; dim(false); });
  }
  btn.onclick = function(){ refresh(false); };

  // Sign in to Spacelift: the server runs spacectl's browser sign-in; when it
  // completes, the Drifts section reloads on its own.
  function applyDrifts(d){
    setSection('tf-drift-body', d.drifts_html, d.drifts_error);
    setText('drift-sum', d.drifts_error ? 'error' : (d.drift_chip || ''));
    setNav('drifts', d.n_drifts || 0, !!d.drifts_error);
  }
  function watchLogin(b){
    fetch('/login/spacelift').then(function(r){ return r.json(); }).then(function(d){
      if(d.status === 'running'){ setTimeout(function(){ watchLogin(b); }, 2000); return; }
      if(d.status === 'ok' && d.drifts){ applyDrifts(d.drifts); return; }
      b.disabled = false; b.textContent = 'Sign in to Spacelift';
      var old = b.parentNode.querySelector('.merge-err'); if(old) old.remove();
      var e = document.createElement('span'); e.className = 'merge-err';
      e.textContent = ' ' + (d.error || 'Sign-in failed. Try again.');
      b.parentNode.appendChild(e);
    }).catch(function(){ setTimeout(function(){ watchLogin(b); }, 4000); });
  }
  document.addEventListener('click', function(ev){
    var b = ev.target && ev.target.closest && ev.target.closest('[data-login="spacelift"]');
    if(!b || b.disabled) return;
    b.disabled = true; b.textContent = 'Waiting for the browser…';
    fetch('/login/spacelift', {method:'POST'}).then(function(){ watchLogin(b); })
      .catch(function(){ b.disabled = false; b.textContent = 'Sign in to Spacelift'; });
  });
  if(!window.__LIVE_LOADED__){ setText('refresh-stamp', 'Loading…'); refresh(true); }
})();
"""

# Claude-backed sections: a button queues the job, the page polls /state and
# swaps the section's markup when the server's rendering of it changes.
_JOBS_JS = r"""
(function(){
  if(!window.__SERVED__) return;
  var last = {}, timer = null;
  function post(path, body){
    return fetch(path, {method:'POST', headers:{'Content-Type':'application/json'},
                        body: JSON.stringify(body || {})}).then(function(r){ return r.json(); });
  }
  function swap(id, html){
    var el = document.getElementById(id);
    if(!el || last[id] === html) return;
    var hadFocus = el.contains(document.activeElement);
    last[id] = html;
    el.outerHTML = html;
    var fresh = document.getElementById(id);
    if(window.__superheroSections) window.__superheroSections.restore(fresh);
    if(hadFocus && fresh){ var f = fresh.querySelector('button:not([disabled]),summary'); if(f) f.focus(); }
  }
  function applyState(d){
    if(!d) return;
    if(d.overview != null){ swap('alfred', d.overview); if(window.__superheroAlfred) window.__superheroAlfred(); }
    Object.keys(d.sections || {}).forEach(function(k){ swap('sec-' + k, d.sections[k]); });
    if('recap_urls' in d){
      var was = JSON.stringify(window.__RECAP__ || null);
      window.__RECAP__ = d.recap_urls;
      if(was !== JSON.stringify(d.recap_urls || null) && window.__superheroPR) window.__superheroPR.apply();
    }
    if(window.superheroMarkRecap) window.superheroMarkRecap(document);
    Object.keys(d.nav || {}).forEach(function(k){
      var el = document.getElementById('nav-n-' + k); if(!el) return;
      el.textContent = d.nav[k].n; el.setAttribute('data-state', d.nav[k].state);
    });
    if(d.metrics_html != null){
      var m = document.getElementById('metrics-body');
      if(m && last.metrics !== d.metrics_html){
        var sel = document.getElementById('metrics-months'), keep = sel ? sel.value : null;
        last.metrics = d.metrics_html; m.innerHTML = d.metrics_html;
        sel = document.getElementById('metrics-months'); if(sel && keep) sel.value = keep;
      }
    }
    clearTimeout(timer);
    if(d.active) timer = setTimeout(poll, 2000);
  }
  function poll(){
    fetch('/state').then(function(r){ return r.json(); }).then(applyState)
      .catch(function(){ clearTimeout(timer); timer = setTimeout(poll, 5000); });
  }
  window.__superheroSwap = swap;
  window.__superheroPoll = poll;
  document.addEventListener('click', function(ev){
    var q = ev.target && ev.target.closest && ev.target.closest('[data-exclude],[data-restore]');
    if(q && !q.disabled){
      ev.preventDefault(); q.disabled = true;
      var ex = q.hasAttribute('data-exclude');
      post('/questions/' + (ex ? 'exclude' : 'restore'),
           {url: q.getAttribute(ex ? 'data-exclude' : 'data-restore')})
        .then(applyState).catch(function(){ q.disabled = false; });
      return;
    }
    var l = ev.target && ev.target.closest && ev.target.closest('[data-done],[data-undone]');
    if(l && !l.disabled){
      ev.preventDefault(); l.disabled = true;
      var dn = l.hasAttribute('data-done');
      post('/leftovers/' + (dn ? 'done' : 'restore'),
           {key: l.getAttribute(dn ? 'data-done' : 'data-undone')})
        .then(applyState).catch(function(){ l.disabled = false; });
      return;
    }
    var s = ev.target && ev.target.closest && ev.target.closest('[data-shift]');
    if(s && !s.disabled){
      ev.preventDefault(); s.disabled = true;
      post('/shift/' + s.getAttribute('data-shift')).then(applyState).catch(function(){ s.disabled = false; });
      return;
    }
    var b = ev.target && ev.target.closest && ev.target.closest('[data-job]');
    if(!b || b.disabled) return;
    ev.preventDefault();
    var body = {job: b.getAttribute('data-job')};
    var months = document.getElementById('metrics-months');
    if(body.job === 'metrics' && months) body.months = parseInt(months.value, 10);
    b.disabled = true;
    post('/jobs/' + (b.getAttribute('data-act') || 'run'), body).then(applyState)
      .catch(function(){ b.disabled = false; });
  });
  poll();
})();
"""

# "Thanks, Alfred": fold the briefing to one line for the rest of the day. It
# unfolds by itself when data-sig changes, i.e. when he has something new to say.
_ALFRED_JS = r"""
(function(){
  var KEY = 'superhero-alfred';
  function today(){ return new Date().toDateString(); }
  function get(){ try { return JSON.parse(localStorage.getItem(KEY) || 'null'); } catch(e){ return null; } }
  function set(v){ try { localStorage.setItem(KEY, JSON.stringify(v)); } catch(e){} }
  function apply(){
    var a = document.getElementById('alfred'); if(!a) return;
    var s = get();
    a.classList.toggle('is-folded', !!(s && s.day === today() && s.sig === a.getAttribute('data-sig')));
  }
  document.addEventListener('click', function(ev){
    var b = ev.target && ev.target.closest && ev.target.closest('[data-alfred]');
    if(!b) return;
    if(ev.target.closest('a.jump')) return;  // a count in the folded line still jumps to its section
    ev.preventDefault();
    var a = document.getElementById('alfred');
    set(b.getAttribute('data-alfred') === 'fold' ? {day: today(), sig: a.getAttribute('data-sig')} : null);
    apply();
  });
  window.__superheroAlfred = apply;
  apply();
})();
"""

_SECTIONS_JS = r"""
(function(){
  var KEY = 'superhero-sec-';
  function reduced(){ return window.matchMedia
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches; }
  function stored(d){ try { return localStorage.getItem(KEY + d.getAttribute('data-key')); } catch(e){ return null; } }
  function store(d){ try { localStorage.setItem(KEY + d.getAttribute('data-key'), d.open ? 'open' : 'closed'); } catch(e){} }
  // Older rows folded behind a divider (alerts from before the last off-call):
  // folded until opened, and remembered per table.
  var AKEY = 'superhero-aged-';
  function agedOpen(k){ try { return localStorage.getItem(AKEY + k) === 'open'; } catch(e){ return false; } }
  function applyAged(root){
    Array.prototype.slice.call((root || document).querySelectorAll('button.age-toggle[data-age]')).forEach(function(b){
      var k = b.getAttribute('data-age'), body = document.getElementById('aged-' + k), open = agedOpen(k);
      if(body) body.hidden = !open;
      b.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
  }
  document.addEventListener('click', function(ev){
    var b = ev.target.closest && ev.target.closest('button.age-toggle[data-age]');
    if(!b) return;
    var k = b.getAttribute('data-age');
    try { localStorage.setItem(AKEY + k, agedOpen(k) ? 'closed' : 'open'); } catch(e){}
    applyAged(document);
  });
  applyAged(document);
  function restore(d){
    if(d && d.querySelector) applyAged(d);
    if(!d || d.tagName !== 'DETAILS' || !d.hasAttribute('data-key')) return;
    var v = stored(d);
    if(v === 'closed') d.open = false; else if(v === 'open') d.open = true;
  }
  Array.prototype.slice.call(document.querySelectorAll('details.section[data-key]')).forEach(restore);

  // Native <details> snaps open with no transition, which reads as a hard jump.
  // Animate the body's height + opacity with the Web Animations API instead. One
  // delegated listener, so sections swapped in later (job results) behave the same.
  var anims = new WeakMap();
  function toggle(d){
    var body = d.querySelector(':scope > .sec-body');
    if(!body || reduced()){ d.open = !d.open; store(d); return; }
    var prev = anims.get(d); if(prev) prev.cancel();
    function clear(){ body.style.height = ''; body.style.overflow = ''; anims.delete(d); }
    body.style.overflow = 'hidden';
    var a;
    if(d.open){
      a = body.animate({height:[body.scrollHeight + 'px', '0px'], opacity:[1, 0]},
                       {duration:180, easing:'cubic-bezier(.2,.8,.2,1)'});
      a.onfinish = function(){ d.open = false; clear(); store(d); };
    } else {
      d.open = true;
      a = body.animate({height:['0px', body.scrollHeight + 'px'], opacity:[0, 1]},
                       {duration:200, easing:'cubic-bezier(.2,.8,.2,1)'});
      a.onfinish = function(){ clear(); store(d); };
    }
    a.oncancel = clear;
    anims.set(d, a);
  }
  document.addEventListener('click', function(ev){
    var summary = ev.target.closest && ev.target.closest('details.section > summary');
    if(!summary) return;
    ev.preventDefault();  // we drive open/closed ourselves
    // a button or link in the header acts on its own; it never folds the section
    if(ev.target.closest('button,a,input,select,textarea,label')) return;
    toggle(summary.parentNode);
  });

  // Views: #metrics shows the metrics view, anything else the shift view. A
  // collapsed section opens when you jump to it from the side nav.
  var links = Array.prototype.slice.call(document.querySelectorAll('.side a'));
  function current(href){ links.forEach(function(a){
    var on = a.getAttribute('href') === href;
    a.classList.toggle('is-current', on);
    if(on) a.setAttribute('aria-current', 'true'); else a.removeAttribute('aria-current'); }); }
  function route(){
    var h = location.hash, metrics = h === '#metrics';
    document.body.setAttribute('data-view', metrics ? 'metrics' : 'shift');
    if(metrics){ current('#metrics'); window.scrollTo(0, 0); return; }
    if(h.length > 1){
      var el; try { el = document.querySelector(h); } catch(e){ el = null; }
      if(el && el.hidden) el = document.getElementById('alfred');  // not checked yet: Alfred asks up top
      if(el && el.tagName === 'DETAILS') el.open = true;
      if(el) el.scrollIntoView();
    }
    spy();
  }
  // scroll-spy: the nav marks the section you are reading
  var ticking = false;
  function spy(){
    if(document.body.getAttribute('data-view') === 'metrics') return;
    var secs = Array.prototype.slice.call(document.querySelectorAll('#shift-view .section[id]'))
      .filter(function(s){ return !s.hidden; });
    var best = secs[0];
    secs.forEach(function(s){ if(s.getBoundingClientRect().top <= 140) best = s; });
    if(window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4 && secs.length)
      best = secs[secs.length - 1];
    if(best) current('#' + best.id);
  }
  window.addEventListener('scroll', function(){
    if(ticking) return; ticking = true;
    requestAnimationFrame(function(){ ticking = false; spy(); });
  }, {passive:true});
  window.addEventListener('hashchange', route);
  links.forEach(function(a){ a.addEventListener('click', function(){
    // re-clicking the current hash fires no hashchange, so route by hand
    if(a.getAttribute('href') === location.hash) setTimeout(route, 0); }); });
  window.__superheroSections = { restore: restore };
  route();
})();
"""


_KEYS_JS = r"""
(function(){
  function typing(el){ return el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA'
    || el.tagName === 'SELECT' || el.isContentEditable); }
  document.addEventListener('keydown', function(ev){
    if(ev.metaKey || ev.ctrlKey || ev.altKey || typing(ev.target)) return;
    if(ev.key === 'r'){ var b = document.getElementById('refresh-btn');
      if(b && !b.disabled){ ev.preventDefault(); b.click(); } }
    else if(ev.key === '/'){ var f = document.querySelector('.pr-controls input,.pr-controls select');
      if(!f) return;
      ev.preventDefault();
      if(location.hash === '#metrics') location.hash = '#sec-prs';
      var h = document.getElementById('sec-prs'); if(h){ h.open = true; h.scrollIntoView(); }
      f.focus(); }
  });
})();
"""


def _fmt_ts(ts) -> str:
    try:
        epoch = float(ts)
    except (TypeError, ValueError):
        return ""
    return datetime.fromtimestamp(epoch, ZoneInfo(config.TZ)).strftime("%a %-d %b %H:%M")


def _fmt_iso(iso: str) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso).astimezone(ZoneInfo(config.TZ)).strftime("%a %-d %b %H:%M")
    except (ValueError, TypeError):
        return iso


def _shift_week(now: datetime | None = None) -> str:
    """"Shift week of Mon 30 Nov": the superhero week the page belongs to."""
    from resume import recap_period
    start = recap_period(now or datetime.now(ZoneInfo(config.TZ)))[0]
    return "Shift week of " + start.strftime("%a %-d %b")


def _fmt_window(w: dict) -> str:
    try:
        start = datetime.fromisoformat(w["start"])
        end = datetime.fromisoformat(w["end"])
        f = "%a %-d %b %H:%M"
        return f"{start.strftime(f)} to {end.strftime(f)}"
    except Exception:  # noqa: BLE001
        return ""


def _window_start(model: dict) -> str:
    try:
        return datetime.fromisoformat(model["window"]["start"]).strftime("%a %-d %b %H:%M")
    except Exception:  # noqa: BLE001
        return "the last weekend"


_CMD_RE = re.compile(r"`([^`]+)`")


def _err_html(error: str) -> str:
    """Inner HTML for an error banner. When the message carries a shell command
    in backticks (an auth banner like "… run `gh auth login`, then Refresh"),
    append a button that copies that command, so the user can paste it in their
    terminal and hit Refresh. Kept in sync with window.superheroErrBanner (JS),
    which rebuilds the same markup after a Refresh."""
    text = escape(error or "")
    m = _CMD_RE.search(error or "")
    if not m:
        return text
    cmd = m.group(1)
    if cmd.startswith("spacectl profile login"):
        # one click instead of a trip to the terminal (served pages only; the copy
        # button stays as the fallback)
        text += (' <button type="button" class="btn btn-sm login-btn" data-login="spacelift">'
                 'Sign in to Spacelift</button>')
    return (f'{text} <button type="button" class="reconnect-btn" '
            f'data-cmd="{escape(cmd, quote=True)}" data-label="Copy login command" '
            f'onclick="superheroCopyCmd(this)">Copy login command</button>')


def _distinct(values):
    seen, out = set(), []
    for v in values:
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def _checkboxes(name, values, counts=None, labels=None):
    """Toggle chips; each shows how many PRs it would match."""
    counts, labels = counts or {}, labels or {}
    return "".join(
        f'<label class="chip"><input type="checkbox" name="{name}" value="{escape(v)}">'
        f'<span>{escape(labels.get(v, v))}'
        + (f'<b>{counts[v]}</b>' if v in counts else "") + '</span></label>'
        for v in values
    )


def _st(word: str, tone: str) -> str:
    """Status as a coloured dot plus the word. The word carries the meaning; the
    dot is only a scanning aid."""
    return f'<span class="st st-{tone or "off"}">{escape(word)}</span>'


def _fresh_epoch(window: dict) -> float | None:
    """Epoch seconds of the fresh/old boundary, or None when the model predates
    the split (then every row is treated as fresh)."""
    fs = window.get("fresh_start")
    if not fs:
        return None
    try:
        return datetime.fromisoformat(fs).timestamp()
    except (ValueError, TypeError):
        return None


def _split_by_age(rows: list[dict], fresh_epoch: float | None):
    """Partition rows into (fresh, old) on their `ts`. With no boundary, or a row
    whose ts can't be parsed, the row counts as fresh."""
    if fresh_epoch is None:
        return list(rows), []
    fresh, old = [], []
    for r in rows:
        try:
            ts = float(r.get("ts", ""))
        except (TypeError, ValueError):
            ts = None
        (old if (ts is not None and ts < fresh_epoch) else fresh).append(r)
    return fresh, old


def _ts_key(r: dict) -> float:
    try:
        return float(r.get("ts", ""))
    except (TypeError, ValueError):
        return float("-inf")  # unparseable timestamps sort to the bottom


def _aged_table(rows: list[dict], fresh_epoch: float | None,
                headers: tuple[str, ...], cell_fn, fold: str = "", group_fn=None) -> str:
    """One aligned table so columns line up across groups: fresh rows first
    (newest first), then — if any predate the last off-call — a full-width
    divider row and the older rows, muted (also newest first).

    `fold` (a key such as "alerts") folds the older rows behind the divider,
    which becomes a toggle (remembered per key, see _SECTIONS_JS). `group_fn`
    turns a sorted list of rows into the items to show (e.g. repeats grouped);
    cell_fn then gets each item."""
    fresh, old = _split_by_age(rows, fresh_epoch)
    fresh.sort(key=_ts_key, reverse=True)
    old.sort(key=_ts_key, reverse=True)
    items = group_fn or (lambda rs: rs)
    ncol = len(headers)
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    note = ""
    if not fresh:
        # everything predates the last off-call: one note, no empty group or divider
        note = (f'<p class="age-note">{"Both" if len(old) == 2 else ("It is" if len(old) == 1 else f"All {len(old)}")}'
                f'{" are" if len(old) != 1 else ""} from before the last off-call.</p>')
        body = "".join(f"<tr>{cell_fn(r)}</tr>" for r in items(old))
        return (f'{note}<div class="table-wrap"><table><thead><tr>{head}</tr></thead>'
                f'<tbody>{body}</tbody></table></div>')
    body = "".join(f"<tr>{cell_fn(r)}</tr>" for r in items(fresh))
    aged = ""
    if old:
        old_rows = "".join(f'<tr class="aged">{cell_fn(r)}</tr>' for r in items(old))
        if fold:
            label = f"{len(old)} from before the last off-call"
            body += (f'<tr class="age-row"><td colspan="{ncol}"><button type="button" class="age-toggle" '
                     f'data-age="{escape(fold)}" aria-expanded="false" aria-controls="aged-{escape(fold)}">'
                     f'{escape(label)}</button></td></tr>')
            aged = f'<tbody id="aged-{escape(fold)}" class="aged-body" hidden>{old_rows}</tbody>'
        else:
            body += (f'<tr class="age-row"><td colspan="{ncol}">'
                     'Before the last off-call</td></tr>') + old_rows
    return (f'{note}<div class="table-wrap"><table><thead><tr>{head}</tr></thead>'
            f'<tbody>{body}</tbody>{aged}</table></div>')


def _earlier_suffix(rows: list[dict], fresh_epoch: float | None) -> str:
    """Chip suffix noting how many rows fall in the older bucket."""
    fresh, old = _split_by_age(rows, fresh_epoch)
    if old and not fresh:
        return " · all earlier"
    return f" · {len(old)} earlier" if old else ""


# What varies between repeats of one alert: counts, percentages and anything in
# brackets ("(110x rows)", "[eu-west-1]"). Stripped, the rest names the alert.
_ALERT_NOISE = re.compile(r"\([^)]*\)|\[[^\]]*\]|\d+(?:[.,:]\d+)*%?")


def _alert_family(r: dict) -> tuple[str, str]:
    t = _ALERT_NOISE.sub(" ", str(r.get("title", "")).lower())
    return " ".join(t.split()), str(r.get("channel", ""))


def group_alerts(rows: list[dict]) -> list[list[dict]]:
    """Repeats of the same alert in the same channel, as one group each, in the
    order of each group's newest row (rows come in newest first)."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault(_alert_family(r), []).append(r)
    return list(groups.values())


def alert_split(model: dict) -> tuple[int, int]:
    """(new, older) alert counts: new since the last off-call began, older from
    before it. Without a boundary every alert counts as new."""
    rows = (model.get("alerts") or {}).get("rows", [])
    fresh, old = _split_by_age(rows, _fresh_epoch(model.get("window", {})))
    return len(fresh), len(old)


def _alert_cells(g) -> str:
    """One alert, or a group of repeats: the newest leads, the rest fold under it."""
    group = g if isinstance(g, list) else [g]
    r = group[0]
    more = ""
    if len(group) > 1:
        links = "".join(
            f'<li><a href="{_href(x.get("permalink"))}" data-item>{escape(_fmt_ts(x.get("ts", "")))}</a></li>'
            for x in group[1:])
        more = (f'<details class="grp"><summary>{len(group)} times, first '
                f'{escape(_fmt_ts(group[-1].get("ts", "")))}</summary><ul>{links}</ul></details>')
    return (
        f'<td class="when">{escape(_fmt_ts(r.get("ts", "")))}</td>'
        f'<td class="main"><a href="{_href(r.get("permalink"))}" data-item>{escape(r.get("title", ""))}</a>{more}</td>'
        f'<td class="chan muted">{escape(r.get("channel", ""))}</td>'
    )


def _not_ours_btn(r: dict) -> str:
    return (f'<button type="button" class="btn btn-sm not-ours" data-exclude="{escape(r.get("permalink", ""))}" '
            'title="Not for this team (e.g. CMS): stop showing it and leave it out of the recap">Not ours</button>')


def _question_cells(r: dict, served: bool = False) -> str:
    v = r.get("verdict", "")
    act = f" {_not_ours_btn(r)}" if served else ""
    return (
        f'<td>{_st(v, _VERDICT_TONE.get(v, "off"))}</td>'
        f'<td class="when">{escape(_fmt_ts(r.get("ts", "")))}</td>'
        f'<td class="main"><a href="{_href(r.get("permalink"))}"{"" if v == "answered" else " data-item"}>'
        f'{escape(r.get("text", ""))}</a></td>'
        f'<td class="chan"><span class="muted">{escape(r.get("channel", ""))}</span>{act}</td>'
    )


def _drifts_body(rows: list[dict]) -> str:
    out = []
    for r in rows:
        since = escape(_fmt_iso(r.get("since", "")))
        out.append(
            f'<div class="q-row"><span class="st st-warn" title="{escape(str(r.get("state", "")).lower())}"></span>'
            f'<a href="{_href(r.get("url"))}" data-item>{escape(r["stack"])}</a>'
            f'{_delta_html(r.get("delta"))}'
            f'<span class="when">since {since}</span>'
            f'<a class="btn btn-sm" href="{_href(r.get("url"))}">Open in Spacelift</a></div>'
        )
    return "".join(out)


def _delta_html(delta) -> str:
    """Terraform-style plan counts for a drift: what confirming it would do."""
    if not isinstance(delta, dict):
        return ""
    a, c, d = (int(delta.get(k) or 0) for k in ("add", "change", "delete"))
    tip = f"Confirming applies: {a} to add, {c} to change, {d} to destroy"
    def n(cls, sign, v):
        return f'<b class="{cls}{" zero" if not v else ""}">{sign}{v}</b>'
    return (f' <span class="delta" title="{tip}">{n("d-add", "+", a)}{n("d-chg", "~", c)}'
            f'{n("d-del", "−", d)}</span> ')


_SAFE_URL = re.compile(r"^https?://[^\s\"'<>]+$", re.I)


def _href(url) -> str:
    """A link destination for an href: http(s) only, escaped. Anything else
    (javascript:, data:, a pasted fragment) gives "" and is shown as text."""
    u = str(url or "").strip()
    return escape(u, quote=True) if _SAFE_URL.match(u) else ""


def leftover_key(r: dict) -> str:
    """A leftover's identity: its link, or its text when it has none (notes)."""
    return norm_url(r.get("url")) or "note:" + " ".join(str(r.get("text", "")).split())


def leftover_keys(r: dict) -> set:
    """Everything a leftover stands for: each member link of a grouped item
    (e.g. "Visa Bifrost: 3 untouched"), else its single key."""
    members = {norm_url(lk.get("url")) for lk in r.get("links") or [] if lk.get("url")}
    return members or {leftover_key(r)}





# Live sections a leftover can turn up in again: (model key, link field, anchor, name).
_ELSEWHERE = (("alerts", "permalink", "sec-alerts", "Alerts"),
              ("questions", "permalink", "sec-questions", "Questions"),
              ("prs", "url", "sec-prs", "Open PRs"),
              ("drifts", "url", "sec-drifts", "Drifts"))


def leftovers_elsewhere(model: dict) -> dict[str, tuple[str, str]]:
    """Leftovers that another section already lists (the same question, drift,
    PR or alert), by leftover key → (anchor, section name). They stay in the
    list, marked, but are not counted twice."""
    live: dict[str, tuple[str, str]] = {}
    for key, field, anchor, name in _ELSEWHERE:
        for r in (model.get(key) or {}).get("rows", []):
            u = norm_url(r.get(field))
            if u:
                live.setdefault(u, (anchor, name))
    out = {}
    for r in (model.get("leftovers") or {}).get("rows", []):
        hit = next((live[k] for k in sorted(leftover_keys(r)) if k in live), None)
        if hit:
            out[leftover_key(r)] = hit
    return out


def _leftovers_body(rows: list[dict], served: bool = False,
                    elsewhere: dict[str, tuple[str, str]] | None = None) -> str:
    """Leftover rows; any another section already lists sink to the bottom,
    muted, with a link to where it is."""
    elsewhere = elsewhere or {}
    own = [r for r in rows if leftover_key(r) not in elsewhere]
    dup = [r for r in rows if leftover_key(r) in elsewhere]
    out = []
    for r in own + dup:
        kind = r.get("kind", "note")
        text = escape(r.get("text", ""))
        label = f'<a href="{_href(r.get("url"))}" data-item>{text}</a>' if _href(r.get("url")) else f"<span>{text}</span>"
        where = elsewhere.get(leftover_key(r))
        also = (f'<a class="also" href="#{where[0]}" target="_self">also in {escape(where[1])}</a>'
                if where else "")
        done = (f'<button type="button" class="btn btn-sm not-ours" data-done="{escape(leftover_key(r))}" '
                'title="Dealt with: stop showing it and leave it out of the recap">Done</button>') if served else ""
        cls = "q-row is-dup" if where else "q-row"
        out.append(f'<div class="{cls}"><span class="kind">{escape(kind)}</span>{label}{also}{done}</div>')
    return "".join(out)


# How long ago a PR was opened, as filter buckets (kept in step with ageOf in _PR_JS).
_AGES = {"week": "under a week", "weeks": "1–4 weeks", "month": "over a month"}


def _age_of(r: dict, now: datetime | None = None) -> str:
    try:
        created = datetime.fromisoformat(str(r.get("created", "")).replace("Z", "+00:00"))
    except ValueError:
        return ""
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    days = ((now or datetime.now(timezone.utc)) - created).total_seconds() / 86400
    return "week" if days < 7 else ("weeks" if days <= 30 else "month")


def pr_controls_html(rows: list[dict]) -> str:
    """The PR filter bar: toggle chips per facet (each with its count), and the sort."""
    def split_teams(r):
        return [t for t in (r.get("team", "") or "").split(", ") if t]
    teams = _distinct(t for r in rows for t in split_teams(r))
    types = _distinct(r.get("type", "") for r in rows)
    merges = _distinct(r.get("mergeable", "") for r in rows)
    checks = [c for c in ("failing", "pending", "passing", "none") if any(r.get("checks") == c for r in rows)]
    ages = [a for a in _AGES if any(_age_of(r) == a for r in rows)]
    counts = {
        "team": {t: sum(1 for r in rows if t in split_teams(r)) for t in teams},
        "type": {t: sum(1 for r in rows if r.get("type") == t) for t in types},
        "merge": {m: sum(1 for r in rows if r.get("mergeable") == m) for m in merges},
        "checks": {c: sum(1 for r in rows if r.get("checks") == c) for c in checks},
        "age": {a: sum(1 for r in rows if _age_of(r) == a) for a in ages},
    }

    def group(gid: str, label: str, name: str, values: list[str], labels=None) -> str:
        if not values:
            return ""
        return (f'<div class="f-group" id="{gid}" role="group" aria-label="{label}">'
                f'<span class="f-label">{label}</span>{_checkboxes(name, values, counts[name], labels)}</div>')

    return (
        '<div class="pr-controls">'
        + group("pr-f-checks", "Checks", "checks", checks)
        + group("pr-f-merge", "Mergeable", "merge", merges)
        + group("pr-f-type", "Type", "type", types)
        + group("pr-f-team", "Team", "team", teams)
        + group("pr-f-age", "Opened", "age", ages, _AGES)
        + '<button type="button" id="pr-clear" class="btn btn-sm btn-quiet" hidden>Clear filters</button>'
        '<label class="pr-sort f-group"><span class="f-label">Sort</span><select id="pr-sort">'
        '<option value="action">Needs you first</option>'
        '<option value="mergeable">Ready to merge first</option>'
        '<option value="updated-desc">Recently updated</option>'
        '<option value="created-desc">Newest opened</option>'
        '<option value="created-asc">Oldest opened</option>'
        '<option value="approvals">Most approved</option>'
        '</select></label>'
        '</div>'
    )


def drifts_body(rows: list[dict], unchecked: list[str] | None = None) -> str:
    """The drift rows, plus a warning naming any stack whose runs couldn't be read
    (so a lookup failure never reads as "no drift")."""
    warn = ""
    if unchecked:
        names = ", ".join(unchecked[:5]) + ("…" if len(unchecked) > 5 else "")
        warn = (f'<div class="err">Couldn\'t check {len(unchecked)} unconfirmed '
                f'stack{"s" if len(unchecked) != 1 else ""}: {escape(names)}. Hit Refresh to try again.</div>')
    if rows:
        return warn + _drifts_body(rows)
    return warn + ("" if unchecked else _alfred("No drift. Everything is as deployed."))


def _prs_body(rows: list[dict] | None, error: str | None = None, served: bool = False) -> str:
    loaded = rows is not None
    rows = rows or []
    err_div = (f'<div id="pr-error" class="err">{_err_html(error)}</div>' if error
               else '<div id="pr-error" class="err" hidden></div>')
    controls = err_div + f'<div id="pr-controls-wrap">{pr_controls_html(rows)}</div>'
    table = (
        '<div class="table-wrap"><table><thead><tr><th>Repo</th><th>Pull request</th>'
        '<th>Checks</th><th>Approvals</th><th>Mergeable</th><th>Opened</th></tr></thead>'
        '<tbody id="pr-tbody"></tbody></table></div>'
        '<div id="pr-quiet" class="pr-quiet" hidden><button type="button" id="pr-quiet-toggle" '
        'class="age-toggle" aria-expanded="false"></button></div>'
        '<div class="pager"><button id="pr-prev" class="btn btn-sm">Previous</button>'
        '<span id="pr-page-info"></span><button id="pr-next" class="btn btn-sm">Next</button>'
        '<label class="per">Per page <select id="pr-page-size">'
        '<option>25</option><option>50</option><option>100</option></select></label></div>'
    )
    payload = json.dumps(rows).replace("<", "\\u003c")
    script = (f'<script>window.__PRS__ = {payload}; window.__SERVED__ = {"true" if served else "false"}; '
              f'window.__LIVE_LOADED__ = {"true" if loaded else "false"};</script>'
              f'<script>{_PR_JS}</script>')
    return controls + table + script


def _head(title: str, hint: str, chip: str = "", chip_id: str = "", extra: str = "") -> str:
    """Inner markup of a section header. Every section uses exactly this: the
    title in a comic caption box (its one-line description is the hover tooltip,
    not text on the page), then the right-hand meta (count chip plus actions)."""
    chip_idattr = f' id="{escape(chip_id)}"' if chip_id else ""
    chip_html = (f'<span class="sec-sum"{chip_idattr}>{escape(chip)}</span>'
                 if (chip or chip_id) else "")
    tip = f' title="{escape(hint, quote=True)}"' if hint else ""
    return (f'<h2 class="se-title comic"{tip}>{escape(title)}</h2>'
            f'<span class="sec-meta">{chip_html}{extra}</span>')


def _details(title: str, hint: str, anchor: str, key: str, chip: str, body_html: str,
             open_: bool = True, chip_id: str = "", extra: str = "", cls: str = "section") -> str:
    """A collapsible section: the summary is the heading (title + hint) plus a
    right-aligned chip and actions; the body stays in the DOM when collapsed, so
    refresh / filters / merge keep working. The open/closed state is remembered
    per `key` in localStorage (see _SECTIONS_JS)."""
    idattr = f' id="{escape(anchor)}"' if anchor else ""
    keyattr = f' data-key="{escape(key)}"' if key else ""
    op = " open" if open_ else ""
    return (f'<details class="{cls}"{idattr}{keyattr}{op}>'
            f'<summary>{_head(title, hint, chip, chip_id, extra)}</summary>'
            f'<div class="sec-body">{body_html}</div></details>')


def _quiet_section(title: str, hint: str, message: str, anchor: str = "", key: str = "",
                   extra: str = "", action: str = "", after: str = "") -> str:
    """A section with nothing to list (empty, or not checked yet): the same
    header as every other section over a single line, so a quiet week is short
    without the headings changing shape."""
    body = f'<div class="quiet">{_alfred(message)}</div>{after}'
    return _details(title, hint, anchor, key, "", body, extra=extra + action, cls="section is-quiet")


def _section(title: str, hint: str, section: dict, body_fn, anchor: str = "",
             key: str = "", chip: str = "", empty: str = "Nothing in this window.") -> str:
    if section.get("error"):
        return _details(title, hint, anchor, key, "error",
                        f'<div class="err">{_err_html(section["error"])}</div>')
    rows = section.get("rows", [])
    if not rows:
        return _quiet_section(title, hint, empty, anchor, key)
    return _details(title, hint, anchor, key, chip, body_fn(rows))


def _tf_section(title: str, hint: str, section: dict | None, body_fn, body_id: str,
                anchor: str = "", key: str = "", chip: str = "", chip_id: str = "") -> str:
    # Terraform sections stay fully rendered (never collapsed to a one-liner) so the
    # body_id div is always present for the Refresh endpoint to repopulate.
    if section is None:
        inner = _SKELETON
    elif section.get("error"):
        inner = f'<div class="err">{_err_html(section["error"])}</div>'
        chip = "error"
    else:
        inner = (body_fn(section.get("rows", []), section.get("unchecked")) if section.get("unchecked")
                 else body_fn(section.get("rows", [])))
    return _details(title, hint, anchor, key, chip, f'<div id="{body_id}">{inner}</div>',
                    chip_id=chip_id)


def second_review_body(rows: list[dict]) -> str:
    if not rows:
        return _alfred("No one is waiting on a second review.")
    out = []
    for r in rows:
        out.append(
            f'<div class="q-row"><span class="muted nowrap">{escape(r["repo"])}</span>'
            f'<a href="{_href(r.get("url"))}">{escape(r["title"])}</a> '
            f'<span class="when">{r.get("approvals", 0)} of {r.get("required", 0)} approvals</span></div>'
        )
    return "".join(out)


_SKELETON = '<div aria-busy="true"><div class="sk"></div><div class="sk"></div><div class="sk"></div></div>'

# Copy-login-command button for auth banners (gh / spacectl). Always included so
# both the initial server-side render and the Refresh-rebuilt banners share one
# implementation. superheroErrBanner mirrors _err_html (Python) exactly.
_COPY_CMD_JS = r"""
(function(){
  function esc(s){ return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }
  window.superheroErrBanner = function(err){
    if(!err) return '';
    var m = String(err).match(/`([^`]+)`/);
    if(!m) return esc(err);
    var attr = m[1].replace(/&/g,'&amp;').replace(/"/g,'&quot;');
    var signIn = m[1].indexOf('spacectl profile login') === 0
      ? ' <button type="button" class="btn btn-sm login-btn" data-login="spacelift">Sign in to Spacelift</button>' : '';
    return esc(err) + signIn + ' <button type="button" class="reconnect-btn" data-cmd="' + attr +
      '" data-label="Copy login command" onclick="superheroCopyCmd(this)">Copy login command</button>';
  };
  // After the recap: tag the open items the recap leaves out.
  window.superheroMarkRecap = function(root){
    var urls = window.__RECAP__;
    Array.prototype.slice.call((root || document).querySelectorAll('a[data-item]')).forEach(function(a){
      var nx = a.nextElementSibling; if(nx && nx.classList.contains('rc')) nx.remove();
      if(!urls) return;
      var u = (a.getAttribute('href') || '').replace(/[?#].*$/, '').replace(/\/+$/, '');
      if(urls.indexOf(u) >= 0) return;  // in the recap: the norm, so no tag (Alfred gives the count)
      var s = document.createElement('span');
      s.className = 'rc rc-out'; s.textContent = 'not in recap';
      s.title = 'Not in the recap: re-draft it, or hand this over yourself';
      a.insertAdjacentElement('afterend', s);
    });
  };
  window.superheroCopy = function(text, done){
    if(navigator.clipboard && navigator.clipboard.writeText){ navigator.clipboard.writeText(text).then(done, done); }
    else {
      var t = document.createElement('textarea'); t.value = text; document.body.appendChild(t); t.select();
      try{ document.execCommand('copy'); }catch(e){} document.body.removeChild(t); done();
    }
  };
  window.superheroCopyCmd = function(btn){
    window.superheroCopy(btn.getAttribute('data-cmd') || '', function(){
      btn.textContent = 'Copied';
      setTimeout(function(){ btn.textContent = btn.getAttribute('data-label') || 'Copy login command'; }, 3000);
    });
  };
})();
"""

# The reviewer nudge is deterministic text, so the button copies it straight to
# the clipboard: no dialog to open, read, and close.
_NUDGE_JS = r"""
(function(){
  var btn = document.getElementById('nudge-btn'), text = document.getElementById('nudge-text');
  if(!btn || !text) return;
  var label = btn.textContent;
  btn.onclick = function(){
    window.superheroCopy(text.value, function(){
      btn.textContent = 'Copied';
      setTimeout(function(){ btn.textContent = label; }, 2500);
    });
  };
})();
"""


def _await_section(await_model: dict | None, served: bool) -> str:
    rows = (await_model or {}).get("rows", [])
    chip = await_chip(rows)
    inner = _SKELETON if await_model is None else second_review_body(rows)
    body = f'<div id="await-2nd-body">{inner}</div>'
    extra = ""
    if served:
        hidden = "" if rows else " hidden"
        extra = (f'<button type="button" id="nudge-btn" class="btn btn-sm"{hidden}>Copy reviewer nudge</button>')
        body += f'<textarea id="nudge-text" hidden readonly>{escape(nudge_text(rows))}</textarea>'
    return _details("Awaiting a second reviewer", "you approved, one more needed",
                    "sec-await", "await", chip, body, chip_id="await-sum", extra=extra)


def _pr_chip(rows: list[dict]) -> str:
    parts = [f"{len(rows)} open"]
    ready = sum(1 for r in rows if r.get("mergeable") == "ready")
    failing = sum(1 for r in rows if r.get("checks") == "failing")
    if ready:
        parts.append(f"{ready} ready")
    if failing:
        parts.append(f"{failing} failing")
    return " · ".join(parts)


def await_chip(rows: list[dict]) -> str:
    return f"{len(rows)} waiting" if rows else ""


def drift_chip(rows: list[dict]) -> str:
    return f"{len(rows)} unconfirmed" if rows else ""


def _pr_section(prs: dict | None, served: bool) -> str:
    hint = f"{config.DISPLAY_NAME} owned repos"
    if served:
        # always emit the scaffolding so Refresh can populate PRs even when the
        # initial render was empty, errored, or not gathered yet. #pr-sum is kept
        # in sync by the PR JS (over the full, unfiltered dataset).
        chip = _pr_chip(prs.get("rows", [])) if prs else ""
        body = _prs_body(prs.get("rows", []) if prs else None, (prs or {}).get("error"), served=True)
        bulk = ('<span id="pr-bulk-msg" class="sec-stamp" role="status"></span>'
                '<button type="button" id="pr-merge-all" class="btn btn-sm btn-primary" hidden>'
                'Merge all ready</button>')
        return _details("Open PRs", hint, "sec-prs", "prs", chip, body, chip_id="pr-sum", extra=bulk)
    prs = prs or {"rows": [], "error": None}
    return _section("Open PRs", hint, prs, _prs_body, "sec-prs", "prs",
                    _pr_chip(prs.get("rows", [])), empty="No open PRs in the owned repos.")


# ---------- Claude-backed sections (alerts, questions, leftovers) ----------

def _channels(names: list[str]) -> str:
    tagged = [f"#{n}" for n in names]
    return tagged[0] if len(tagged) == 1 else ", ".join(tagged[:-1]) + " and " + tagged[-1]


def _job_copy(key: str, model: dict) -> dict:
    since = _window_start(model)
    return {
        "alerts": {
            "title": "Unhandled alerts", "hint": "no human reply or reaction", "run": "Check alerts",
            "ask": "I haven't looked yet.",
            "tip": f"I'll read {_channels(config.ALERT_CHANNELS)} back to {since}",
            "working": "On it",
            "empty": "All quiet. Not one alarm.",
        },
        "questions": {
            "title": "Questions needing attention", "hint": "unanswered or half answered",
            "run": "Check questions",
            "ask": "I haven't looked yet.",
            "tip": f"I'll read {_channels(config.QUESTION_CHANNELS)} and judge each thread",
            "working": "On it",
            "empty": "Everyone has their answer.",
        },
        "leftovers": {
            "title": "Leftovers from last week", "hint": "handed over, still open",
            "run": "Check leftovers",
            "ask": "I haven't looked yet.",
            "tip": f"I'll find the last recap in #{config.RECAP_CHANNEL} and drop what is resolved",
            "working": "On it",
            "empty": "Nothing left over. A tidy handover.",
        },
    }[key]


def _job_rows_body(key: str, rows: list[dict], fresh_epoch: float | None, served: bool = False,
                   elsewhere: dict | None = None) -> str:
    if key == "alerts":
        return _aged_table(rows, fresh_epoch, ("When", "Alert", "Channel"), _alert_cells,
                           fold="alerts", group_fn=group_alerts)
    if key == "questions":
        heads = ("Verdict", "When", "Question", "Channel")
        return _aged_table(rows, fresh_epoch, heads, lambda r: _question_cells(r, served))
    return _leftovers_body(rows, served, elsewhere)


def _job_chip(key: str, rows: list[dict], fresh_epoch: float | None,
              elsewhere: dict | None = None) -> str:
    if key == "leftovers":
        dup = sum(1 for r in rows if leftover_key(r) in (elsewhere or {}))
        return f"{len(rows) - dup} open" + (f" · {dup} listed elsewhere" if dup else "")
    if key == "alerts":
        fresh, old = _split_by_age(rows, fresh_epoch)
        if old:
            return (f"{len(fresh)} new · " if fresh else "") + f"{len(old)} earlier"
        return _plural(len(rows), "alert", "alerts")
    noun = {"alerts": ("alert", "alerts"), "questions": ("question", "questions")}[key]
    chip = f"{len(rows)} {noun[len(rows) != 1]}"
    if key == "questions":
        # unanswered questions are the pressing ones → surface them in the chip
        n = sum(1 for r in rows if r.get("verdict") == "unanswered")
        chip += f" · {n} unanswered" if n else ""
    return chip + _earlier_suffix(rows, fresh_epoch)


def _job_btn(key: str, label: str, act: str = "run", quiet: bool = False, tip: str = "") -> str:
    cls = "btn btn-sm btn-quiet" if quiet else "btn btn-sm"
    tipattr = f' title="{escape(tip, quote=True)}"' if tip else ""
    return (f'<button type="button" class="{cls}" data-job="{escape(key)}" '
            f'data-act="{act}"{tipattr}>{escape(label)}</button>')


_NO_LISTENER = ('<div class="notice">No Claude session is listening. Run '
                '<code>/superhero</code> in Claude Code, or turn on background jobs with '
                '<code>superhero setup</code>.</div>')


def _cost_text(key: str, model: dict) -> str:
    """" · $0.84" for the job's last background run, or "" when there was none."""
    c = (model.get("costs") or {}).get(key) or {}
    usd = c.get("usd")
    return f" · ${usd:.2f}" if isinstance(usd, (int, float)) else ""


def job_section_html(key: str, model: dict) -> str:
    """Full markup of one Claude-backed section in its current state: not checked,
    queued, running, done (rows / empty), or failed. Served pages poll for this."""
    copy = _job_copy(key, model)
    anchor = f"sec-{key}"
    section = model.get(key)
    fresh_epoch = _fresh_epoch(model.get("window", {}))
    served = bool(model.get("served"))
    elsewhere = leftovers_elsewhere(model) if key == "leftovers" else None

    if not served:  # static page: whatever the model holds, no buttons
        if section is None:
            return ""
        return _section(copy["title"], copy["hint"], section,
                        lambda rows: _job_rows_body(key, rows, fresh_epoch, elsewhere=elsewhere), anchor, key,
                        _job_chip(key, section.get("rows", []), fresh_epoch, elsewhere), empty=copy["empty"])

    job = (model.get("jobs") or {}).get(key) or {}
    status = job.get("status", "idle")
    busy = status in ("queued", "running")
    rows = (section or {}).get("rows", [])
    error = job.get("error") if status == "error" else (section or {}).get("error")

    if busy:
        waiting = status == "queued" and not model.get("listening", True)
        if waiting:
            state = '<span class="job-status" role="status">Waiting for a Claude session</span>'
        else:
            words = copy["working"] if status == "running" else "Queued"
            state = f'<span class="job-status" role="status"><span class="spin"></span>{escape(words)}</span>'
        extra = state + _job_btn(key, "Cancel", "cancel", quiet=True)
        body = (_NO_LISTENER if waiting else "") + (
            f'<div class="is-refreshing">{_job_rows_body(key, rows, fresh_epoch, served, elsewhere)}</div>' if rows
            else ("" if waiting else _SKELETON))
        return _details(copy["title"], copy["hint"], anchor, key, "", body, extra=extra)

    if error:
        return _details(copy["title"], copy["hint"], anchor, key, "error",
                        f'<div class="err">{_err_html(error)}</div>',
                        extra=_job_btn(key, "Try again"))
    if section is None:
        # not checked yet: Alfred asks at the top, so the section waits out of sight
        return f'<div id="{anchor}" class="section is-unchecked" hidden></div>'

    cost = _cost_text(key, model) if model.get("background") else ""
    stamp = f'<span class="sec-stamp">checked {escape(job.get("stamp") or "earlier")}{escape(cost)}</span>'
    again = stamp + _job_btn(key, "Re-check", quiet=True,
                             tip=f"Last background run cost{cost[2:]}" if cost else "")
    left_out = (_left_out_html(model.get("questions_excluded") or []) if key == "questions"
                else _done_html(model.get("leftovers_done") or []) if key == "leftovers" else "")
    if not rows:
        zero = {"alerts": "0 alerts", "questions": "0 questions", "leftovers": "0 open"}[key]
        return _quiet_section(copy["title"], copy["hint"], section.get("note") or copy["empty"],
                              anchor, key, extra=f'<span class="sec-sum">{zero}</span>' + again, after=left_out)
    return _details(copy["title"], copy["hint"], anchor, key,
                    _job_chip(key, rows, fresh_epoch, elsewhere),
                    _job_rows_body(key, rows, fresh_epoch, served, elsewhere) + left_out, extra=again)


def _left_out_html(rows: list[dict]) -> str:
    """Questions the superhero marked "not ours", one muted line each with a
    way back. They stay out of the list, the counts and the recap."""
    if not rows:
        return ""
    items = "".join(
        f'<li><a href="{_href(r.get("permalink"))}">{escape(r.get("text", ""))}</a>'
        f'<span class="muted"> · {escape(r.get("channel", ""))}</span>'
        f'<button type="button" class="btn btn-sm btn-quiet" data-restore="{escape(r.get("permalink", ""))}">'
        'Bring back</button></li>' for r in rows)
    return (f'<details class="left-out"><summary>{len(rows)} marked not ours</summary>'
            f'<ul>{items}</ul></details>')


def _done_html(rows: list[dict]) -> str:
    """Leftovers the superhero marked done, folded, each with a way back."""
    if not rows:
        return ""
    def label(r):
        text = escape(r.get("text", ""))
        return f'<a href="{_href(r.get("url"))}">{text}</a>' if _href(r.get("url")) else f"<span>{text}</span>"
    items = "".join(
        f'<li>{label(r)}<button type="button" class="btn btn-sm btn-quiet" '
        f'data-undone="{escape(leftover_key(r))}">Bring back</button></li>' for r in rows)
    return (f'<details class="left-out"><summary>{len(rows)} marked done</summary>'
            f'<ul>{items}</ul></details>')


# ---------- side nav ----------

_NAV = (("alerts", "Alerts"), ("questions", "Questions"), ("leftovers", "Leftovers"),
        ("prs", "Open PRs"), ("await", "Second review"), ("drifts", "Drifts"))
_MODEL_KEY = {"await": "await_second"}


def nav_counts(model: dict) -> dict:
    """Per nav item: the count shown beside it and its state (done / zero /
    busy / error / idle). Unchecked Claude sections show nothing rather than 0."""
    jobs = model.get("jobs") or {}
    out = {}
    for key, _label in _NAV:
        section = model.get(_MODEL_KEY.get(key, key))
        status = (jobs.get(key) or {}).get("status")
        live = key in ("prs", "await", "drifts")
        if status in ("queued", "running"):
            out[key] = {"n": "", "state": "busy"}
        elif status == "error" or (section or {}).get("error"):
            out[key] = {"n": "!", "state": "error"}
        elif section is None:
            out[key] = {"n": "", "state": "busy" if (live and model.get("served")) else "idle"}
        elif key == "alerts":
            # the badge counts new alerts; older ones only when nothing is new
            fresh, old = alert_split(model)
            out[key] = ({"n": str(fresh), "state": "done"} if fresh
                        else {"n": str(old), "state": "old"} if old else {"n": "0", "state": "zero"})
        else:
            n = len(section.get("rows", []))
            if key == "leftovers":
                n -= len(leftovers_elsewhere(model))
            out[key] = {"n": str(n), "state": "done" if n else "zero"}
    return out


def _nav_html(model: dict, keys: list[str], metrics: bool) -> str:
    counts = nav_counts(model)
    items = []
    for key, label in _NAV:
        if key not in keys:
            continue
        c = counts[key]
        items.append(f'<a href="#sec-{key}"><span>{escape(label)}</span>'
                     f'<span class="nav-n" id="nav-n-{key}" data-state="{c["state"]}">{escape(c["n"])}</span></a>')
    if metrics:
        items.append('<hr><a href="#metrics"><span>Metrics</span></a>')
    return f'<nav class="side" aria-label="Sections">{"".join(items)}</nav>'


# ---------- Alfred's briefing (top of the shift view) ----------

_BOT_TYPES = ("dependabot", "cerebro")


def norm_url(url: str) -> str:
    """A link reduced to what identifies the item, so the same Slack message or PR
    matches whether or not it carries a thread or query suffix."""
    return str(url or "").split("#", 1)[0].split("?", 1)[0].rstrip("/")


# Words that mark a Spacelift *drift* notice ("A Spacelift drift detection run
# was auto-discarded", "Spacelift has auto discarded an unconfirmed run"). Other
# Spacelift alerts (an outage, a failed deploy) are real alerts and stay.
_DRIFT_NOTICE = ("drift", "unconfirmed run", "auto discarded", "auto-discarded")


def is_spacelift_drift(alert: dict) -> bool:
    """Spacelift's drift-run notices (auto-discarded runs and the like). The
    Drifts section covers drifts, so these are neither alerts nor leftovers."""
    t = (alert.get("title") or "").lower()
    return "spacelift" in t and any(k in t for k in _DRIFT_NOTICE)


def open_items(model: dict) -> list[dict]:
    """Everything still open that belongs in the recap, as leftovers
    ({"kind", "text", "url"}): alerts nobody touched, questions not fully
    answered, last week's leftovers, open bot PRs, unconfirmed drifts (from the
    Drifts section only: Spacelift's drift alerts are not handed over)."""
    out = []
    for r in (model.get("alerts") or {}).get("rows", []):
        if is_spacelift_drift(r):
            continue
        out.append({"kind": "alert", "text": r.get("title", ""), "url": r.get("permalink", "")})
    for r in (model.get("questions") or {}).get("rows", []):
        if r.get("verdict") != "answered":
            out.append({"kind": "question", "text": r.get("text", ""), "url": r.get("permalink", "")})
    for r in (model.get("leftovers") or {}).get("rows", []):
        item = {"kind": r.get("kind", "note"), "text": r.get("text", ""), "url": r.get("url", "")}
        if r.get("links"):
            item["links"] = r["links"]  # a grouped leftover: every member stays re-checkable
        out.append(item)
    for r in (model.get("prs") or {}).get("rows", []):
        if r.get("type") in _BOT_TYPES:
            out.append({"kind": "pr", "text": f'{r.get("repo", "")}: {r.get("title", "")}', "url": r.get("url", "")})
    for r in (model.get("drifts") or {}).get("rows", []):
        out.append({"kind": "drift", "text": f'Drift on {r.get("stack", "")}', "url": r.get("url", "")})
    return out


def recap_urls(model: dict) -> list[str] | None:
    """Normalised links the drafted recap carries, or None before there is one."""
    recap = model.get("recap")
    if not isinstance(recap, dict):
        return None
    return sorted({norm_url(u) for u in recap.get("items", []) if u})


def _greeting(now: datetime) -> str:
    h = now.hour
    return "Good morning." if h < 12 else ("Good afternoon." if h < 18 else "Good evening.")


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _jump(anchor: str, text: str, pr_filter: str = "") -> str:
    """A count that links to its section; `pr_filter` ("checks:failing") also
    turns that PR filter on (see _PR_JS)."""
    f = f' data-pr-filter="{escape(pr_filter)}"' if pr_filter else ""
    return f'<a class="jump" href="#{anchor}" target="_self"{f}>{escape(text)}</a>'


def _and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _brief_btn(label: str, attrs: str, quiet: bool = False) -> str:
    cls = "btn btn-sm btn-quiet" if quiet else "btn btn-sm"
    return f'<button type="button" class="{cls}" {attrs}>{escape(label)}</button>'


def _say(html: str, actions: str = "") -> str:
    acts = f'<span class="say-acts">{actions}</span>' if actions else ""
    return f'<p class="says">{html}{acts}</p>'


def _brief_github(view: dict, now: datetime) -> str:
    prs = view.get("prs")
    if prs is None:
        return "One moment. I'm still going through GitHub and Spacelift."
    if prs.get("error"):
        line = "I couldn't get into GitHub just now; the PR section says why."
    else:
        rows = prs.get("rows", [])
        ready = sum(1 for r in rows if r.get("mergeable") == "ready")
        failing = sum(1 for r in rows if r.get("checks") == "failing")
        if not rows:
            line = "Not a single open PR. Remarkable."
        else:
            bits = []
            if ready:
                bits.append(_jump("sec-prs", f"{ready} ready to merge", "merge:ready"))
            if failing:
                bits.append(_jump("sec-prs", f"{failing} failing", "checks:failing"))
            line = f"{escape(_plural(len(rows), 'PR is', 'PRs are'))} open"
            line += (": " + _and(bits) + ".") if bits else ", none ready yet."
    extra = []
    waiting = len((view.get("await_second") or {}).get("rows", []))
    if waiting:
        extra.append(_jump("sec-await", _plural(waiting, "PR", "PRs")) + (" waits" if waiting == 1 else " wait")
                     + " on a second reviewer")
    drifts = view.get("drifts") or {}
    if drifts.get("error"):
        extra.append("Spacelift wouldn't let me in")
    elif drifts.get("rows"):
        n = len(drifts["rows"])
        extra.append(_jump("sec-drifts", _plural(n, "drift", "drifts")) + (" wants" if n == 1 else " want")
                     + " confirming")
    tail = (" " + _and(extra) + ".") if extra else ""
    return f"{escape(_greeting(now))} {line}{tail}"


_SLACK_PHRASE = {
    "alerts": ("sec-alerts", "alert nobody has touched", "alerts nobody has touched", "no stray alerts"),
    "questions": ("sec-questions", "question still open", "questions still open", "no open questions"),
    "leftovers": ("sec-leftovers", "leftover from last week", "leftovers from last week", "no leftovers"),
}


def _slack_count(view: dict, k: str) -> int:
    """How many questions or leftovers Alfred reports: open questions only, and
    leftovers not already listed in another section."""
    rows = (view.get(k) or {}).get("rows", [])
    if k == "questions":
        return sum(1 for r in rows if r.get("verdict") != "answered")
    if k == "leftovers":
        return len(rows) - len(leftovers_elsewhere(view))
    return len(rows)


def _alerts_phrase(view: dict) -> str:
    """Alerts as Alfred says them: the new ones lead, older ones in brackets."""
    fresh, old = alert_split(view)
    if not old:
        return (_jump("sec-alerts", _plural(fresh, "alert nobody has touched", "alerts nobody has touched"))
                if fresh else "no stray alerts")
    older = _jump("sec-alerts", f"{old} older")
    if not fresh:
        return f"no new alerts ({older} still open)"
    return (_jump("sec-alerts", _plural(fresh, "new alert nobody has touched", "new alerts nobody has touched"))
            + f" ({older} still open)")


def _slack_state(view: dict) -> str:
    jobs = view.get("jobs") or {}
    status = {k: (jobs.get(k) or {}).get("status", "idle") for k in _SLACK_PHRASE}
    if any(s in ("queued", "running") for s in status.values()):
        if not view.get("listening", True) and all(s != "running" for s in status.values()):
            return "nolisten"
        return "busy"
    checked = [k for k in _SLACK_PHRASE if view.get(k) is not None and status[k] != "error"]
    if not checked:
        return "ask"
    return "done" if len(checked) == len(_SLACK_PHRASE) else "partial"


def _brief_slack(view: dict) -> tuple[str, str]:
    """What Alfred says about Slack, and the buttons that go with it."""
    state = _slack_state(view)
    if state == "nolisten":
        return ("No Claude session is listening, so Slack will have to wait. "
                    "Run <code>/superhero</code> in Claude Code, or turn on background jobs "
                    "with <code>superhero setup</code>.", "")
    if state == "busy":
        return ("I'm reading Slack now. A minute or two, no more.", "")
    if state == "ask":
        copy = {k: _job_copy(k, view) for k in _SLACK_PHRASE}
        just = "".join(
            f'<button type="button" class="btn btn-sm btn-quiet" data-job="{k}" data-act="run" '
            f'title="{escape(copy[k]["tip"], quote=True)}">just {k}</button>' for k in _SLACK_PHRASE)
        return ("Shall I go through Slack for alerts, questions and last week's leftovers?",
                _brief_btn("Yes, please", 'data-job="slack" data-act="run"') + just)
    checked = [k for k in _SLACK_PHRASE if view.get(k) is not None]
    parts = []
    for k in checked:
        anchor, one, many, none = _SLACK_PHRASE[k]
        if k == "alerts":
            parts.append(_alerts_phrase(view))
            continue
        n = _slack_count(view, k)
        parts.append(_jump(anchor, _plural(n, one, many)) if n else escape(none))
    line = "In Slack: " + _and(parts) + "."
    rest = [k for k in _SLACK_PHRASE if k not in checked]
    if rest:
        line += f" I haven't looked at {escape(_and(rest))} yet."
        return (line, _brief_btn("Look now", 'data-job="slack" data-act="run"'))
    return (line, "")


def recap_time(now: datetime) -> bool:
    """When Alfred brings the recap up by himself: from Thursday noon until the
    superhero week ends (Monday 09:00). Earlier, it waits behind a quiet button."""
    wd = now.weekday()
    return wd in (4, 5, 6) or (wd == 3 and now.hour >= 12) or (wd == 0 and now.hour < 9)


def _recap_state(view: dict, now: datetime) -> str:
    job = (view.get("jobs") or {}).get("recap") or {}
    status = job.get("status", "idle")
    recap = view.get("recap")
    if status in ("queued", "running"):
        return "busy"
    if status == "error":
        return "error"
    if not isinstance(recap, dict):
        return "ask" if recap_time(now) else "off"
    if recap.get("cleared") or recap.get("kept"):
        return "done"
    return "clear"


def _brief_recap(view: dict, now: datetime) -> str:
    state = _recap_state(view, now)
    if state == "off":
        return ""
    if state == "busy":
        return _say("Drafting the recap. I'll leave it unsent for you to read.")
    if state == "error":
        job = (view.get("jobs") or {}).get("recap") or {}
        return _say(f"The recap went wrong: {escape(job.get('error') or 'no reason given')}.",
                    _brief_btn("Try again", 'data-job="recap" data-act="run"'))
    if state == "ask":
        return _say("It's nearly the end of the week. Shall I draft the recap?",
                    _brief_btn("Draft the recap", 'data-job="recap" data-act="run"'))
    recap = view["recap"]
    channel = escape(recap.get("channel") or config.RECAP_CHANNEL)
    # bot PRs go in the recap as one backlog count, not as links, so they can't be "in it"
    items = [it for it in open_items(view) if it["kind"] != "pr"]
    urls = set(recap_urls(view) or [])
    inside = sum(1 for it in items if it["url"] and norm_url(it["url"]) in urls)
    if not items:
        cover = ""
    elif inside == len(items):
        cover = f" All {len(items)} open items are in it." if len(items) > 1 else " The one open item is in it."
    else:
        cover = (f" {inside} of {len(items)} open items are in it; "
                 f"the other {len(items) - inside} are marked <b>not in recap</b>.")
    link = str(recap.get("link") or "")
    where = (f'<a href="{escape(link)}">#{channel}</a>' if re.match(r"^https://[\w.-]+\.slack\.com/", link)
             else f"#{channel}")
    line = (f"I've left the recap in your Slack drafts: look under <b>Drafts &amp; Sent</b> in Slack, "
            f"addressed to {where}. It isn't sent.{cover}")
    redo = _brief_btn("Re-draft", 'data-job="recap" data-act="run"', quiet=True)
    if recap.get("cleared"):
        return _say(line + " I've cleared what I kept for this shift.", redo)
    if recap.get("kept"):
        return _say(line, redo)
    return _say(line + " Shall I clear what I kept for this shift?",
                _brief_btn("Clear it", 'data-shift="clear"') + _brief_btn("Keep it", 'data-shift="keep"', quiet=True))


def _brief_compact(view: dict) -> str:
    """The folded briefing: just the counts, one line."""
    bits = []
    prs = view.get("prs")
    if prs is None:
        bits.append("still looking")
    elif not prs.get("error"):
        rows = prs.get("rows", [])
        ready = sum(1 for r in rows if r.get("mergeable") == "ready")
        failing = sum(1 for r in rows if r.get("checks") == "failing")
        bits.append(_jump("sec-prs", _plural(len(rows), "PR", "PRs")))
        if ready:
            bits.append(_jump("sec-prs", f"{ready} ready", "merge:ready"))
        if failing:
            bits.append(_jump("sec-prs", f"{failing} failing", "checks:failing"))
    waiting = len((view.get("await_second") or {}).get("rows", []))
    if waiting:
        bits.append(_jump("sec-await", f"{waiting} second review"))
    drifts = len((view.get("drifts") or {}).get("rows", []))
    if drifts:
        bits.append(_jump("sec-drifts", _plural(drifts, "drift", "drifts")))
    for k in _SLACK_PHRASE:
        if view.get(k) is not None:
            if k == "alerts":
                fresh, old = alert_split(view)
                if fresh:
                    bits.append(_jump("sec-alerts", f"{fresh} new " + ("alert" if fresh == 1 else "alerts")))
                elif old:
                    bits.append(_jump("sec-alerts", f"{old} older " + ("alert" if old == 1 else "alerts")))
                continue
            n = _slack_count(view, k)
            if n:
                bits.append(_jump(_SLACK_PHRASE[k][0], _plural(n, k.rstrip("s"), k)))
    return " · ".join(bits)


def alfred_html(view: dict, now: datetime | None = None) -> str:
    """The butler's briefing: how GitHub and Spacelift look, an offer to read
    Slack (or what Slack said), and, late in the week, the recap. Re-rendered by
    the server and swapped in whole as the numbers arrive.

    Folding: "Thanks, Alfred" shrinks it to one line of counts for the rest of
    the day. data-sig names what he is saying (not the numbers), so he unfolds
    again only when he has something new: Slack results, recap time, the recap."""
    now = now or datetime.now(ZoneInfo(config.TZ))
    gh = "loading" if view.get("prs") is None else "ok"
    sig = f"{gh}|{_slack_state(view)}|{_recap_state(view, now)}"
    slack, slack_acts = _brief_slack(view)
    # your reply to him, as a speech bubble from your side: it folds the briefing
    fold = ('<button type="button" class="reply" data-alfred="fold" '
            'title="Fold the briefing to one line until there is news">Thanks, Alfred</button>')
    unfold = ('<button type="button" class="brief-unfold" data-alfred="unfold" title="Open the briefing">'
              f'{_ALFRED_FACE}<span class="brief-compact">{_brief_compact(view)}</span>'
              '<span class="unfold-cue">Alfred ▾</span></button>')
    return (f'<section id="alfred" class="brief" data-sig="{escape(sig)}" aria-live="polite" aria-label="Briefing">'
            f'{_LOGO_BRIEF}<div class="brief-lines">{_say(_brief_github(view, now) + " " + slack, slack_acts)}'
            f'{_brief_recap(view, now)}{fold}</div>{unfold}</section>')


# ---------- metrics view (on request only) ----------

def _month_label(label: str) -> str:
    try:
        return datetime.strptime(label, "%Y-%m").strftime("%b %Y")
    except ValueError:
        return label


def _day_label(iso: str) -> str:
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%-d %b")
    except ValueError:
        return iso


def _cell(v, cls: str = "r") -> str:
    return f'<td class="{cls}">{"–" if v is None else escape(str(v))}</td>'


def _bar_cell(n: int, top: int) -> str:
    pct = round(100 * n / top) if top else 0
    return (f'<td class="bar-cell"><span class="bar" style="width:{max(pct, 1) * 0.9:.0f}px"></span>'
            f'{n:,}</td>')


# What a metrics column means: shown on hover, not as a paragraph under the table.
_COL_TIPS = {
    "Human reaction": "Any emoji other than the Alert Wingman bot's eyes: a sign someone looked, not a handling rate",
    "Out of hours": "Weekends, plus weekdays outside working hours",
    "Median replies": "Includes bot replies",
    "Posts": "By people; bots excluded",
}


def _m_table(headers: list[str], rows: list[str]) -> str:
    def th(i: int, h: str) -> str:
        tip = f' title="{escape(_COL_TIPS[h], quote=True)}"' if h in _COL_TIPS else ""
        return f'<th class="{"" if i < 2 else "r"}"{tip}>{escape(h)}</th>'
    head = "".join(th(i, h) for i, h in enumerate(headers))
    return (f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(f"<tr>{r}</tr>" for r in rows)}</tbody></table></div>')


def _metrics_alerts(slack: dict) -> str:
    months = list(slack)
    alerts = [slack[m]["alerts"] for m in months]
    total = sum(a["total"] for a in alerts)
    if not total:
        return '<p class="nothing">No alerts found in the pages Claude read.</p>'
    srcs = sorted({s for a in alerts for s in a["by_source"]})
    top = max(a["total"] for a in alerts)
    reacted = sum(round(a["total"] * (a["human_reaction_pct"] or 0) / 100) for a in alerts)
    busiest = max((a["busiest_day"] for a in alerts if a["busiest_day"]),
                  key=lambda b: b["alerts"], default=None)
    lede = (f"{round(total / len(months)):,} alerts a month on average. "
            f"{round(100 * reacted / total)}% got a human reaction ({reacted:,} of {total:,}).")
    if busiest:
        lede += f' Busiest day: {_day_label(busiest["date"])}, with {busiest["alerts"]:,}.'
    rows = []
    for m, a in zip(months, alerts):
        b = a["busiest_day"]
        rows.append(
            f"<td>{escape(_month_label(m))}</td>" + _bar_cell(a["total"], top) + _cell(a["per_day"])
            + "".join(_cell(a["by_source"].get(s, 0)) for s in srcs) + _cell(a["triggered"])
            + _cell(None if a["out_of_hours_pct"] is None else f'{a["out_of_hours_pct"]}%')
            + _cell(None if a["human_reaction_pct"] is None else f'{a["human_reaction_pct"]}%')
            + _cell(f'{_day_label(b["date"])} ({b["alerts"]})' if b else None))
    return (f'<p class="m-lede">{escape(lede)}</p>'
            + _m_table(["Month", "Alerts", "Per day", *srcs, "Triggered", "Out of hours",
                        "Human reaction", "Busiest day"], rows))


def _metrics_questions(slack: dict) -> str:
    months = list(slack)
    qs = [slack[m]["questions"] for m in months]
    total = sum(q["posts"] for q in qs)
    if not total:
        return '<p class="nothing">No question posts found in the pages Claude read.</p>'
    top = max(q["posts"] for q in qs)
    lede = f"{round(total / len(months)):,} posts a month ({total:,} in total)."
    rows = [f"<td>{escape(_month_label(m))}</td>" + _bar_cell(q["posts"], top) + _cell(q["askers"])
            + _cell(q["median_replies"]) + _cell(q["no_replies"]) for m, q in zip(months, qs)]
    return (f'<p class="m-lede">{escape(lede)}</p>'
            + _m_table(["Month", "Posts", "Askers", "Median replies", "No replies"], rows))


def _metrics_prs(prs: dict) -> str:
    months = list(prs)
    if not months:
        return ""
    opened = sum(r[k]["opened"] for r in prs.values() for k in ("dependabot", "cerebro"))
    merged = sum(r[k]["merged"] for r in prs.values() for k in ("dependabot", "cerebro"))
    top = max((r["dependabot"]["opened"] for r in prs.values()), default=0)
    # merged counts PRs merged in the period, some opened before it: no ratio
    lede = f"{opened:,} bot PRs opened and {merged:,} merged in the period."
    rows = []
    for m in months:
        d, c = prs[m]["dependabot"], prs[m]["cerebro"]
        label = _month_label(m) + (" (partial)" if prs[m].get("incomplete") else "")
        rows.append(f"<td>{escape(label)}</td>" + _bar_cell(d["opened"], top)
                    + _cell(d["merged"]) + _cell(d["median_days_to_merge"])
                    + _cell(c["opened"]) + _cell(c["merged"]) + _cell(c["median_days_to_merge"]))
    return (f'<p class="m-lede">{escape(lede)}</p>'
            + _m_table(["Month", "Dependabot opened", "Merged", "Median days to merge",
                        "Cerebro opened", "Merged", "Median days to merge"], rows))


def _metrics_gaps(report: dict) -> str:
    notes = [f"{_month_label(m)}, #{ch}: no messages on day(s) {', '.join(map(str, days))}"
             for m, month in (report.get("slack") or {}).items()
             for ch, days in (month.get("days_without_messages") or {}).items()]
    notes += [f'#{u.get("channel", "")}: one page of history was not followed to its end'
              for u in report.get("unfinished_pages") or []]
    if not notes:
        return ""
    return ('<section class="m-block"><h2 class="se-title comic">Coverage gaps</h2>'
            '<p class="m-lede">History Claude did not read, so the numbers above undercount.</p>'
            + "".join(f'<p class="m-note">{escape(n)}</p>' for n in notes) + "</section>")


def _months_select(selected: int) -> str:
    opts = "".join(f'<option value="{n}"{" selected" if n == selected else ""}>Last {n} months</option>'
                   for n in (3, 6, 12))
    return f'<label>Period <select id="metrics-months">{opts}</select></label>'


def metrics_body(model: dict) -> str:
    """Inner markup of the metrics view. Nothing is fetched until the user asks:
    the first state is an explanation and a button. Bot PRs are counted by the
    server (gh); the Slack half is a Claude job."""
    m = model.get("metrics") or {}
    job = (model.get("jobs") or {}).get("metrics") or {}
    status = job.get("status", "idle")
    prs = m.get("prs") or {}
    report = m.get("slack") or {}
    months = int(m.get("months") or 6)
    pr_running = prs.get("status") == "running"
    slack_busy = status in ("queued", "running")
    asked = bool(prs) or status != "idle"

    head = '<div class="metrics-head"><h1 class="se-title comic">Workload metrics</h1>'
    if not asked:
        return (head + "</div>"
                '<p class="metrics-intro">Nothing is fetched until you ask.</p>'
                f'<div class="metrics-ask">{_months_select(months)}'
                '<button type="button" class="btn btn-primary" data-job="metrics" data-act="run">'
                'Load metrics</button></div>')

    if pr_running or slack_busy:
        head += '<span class="sec-meta">' + _job_btn("metrics", "Cancel", "cancel", quiet=True) + "</span>"
    else:
        stamp = f'<span class="sec-stamp">loaded {escape(job.get("stamp") or "earlier")}</span>' if job.get("stamp") else ""
        head += (f'<span class="sec-meta">{stamp}<span class="metrics-ask">{_months_select(months)}'
                 + _job_btn("metrics", "Reload") + "</span></span>")
    out = [head + "</div>"]

    progress = []
    if pr_running:
        note = f'. {escape(prs["note"])}' if prs.get("note") else ""
        progress.append(f'<li><span class="spin"></span>Bot PRs: '
                        f'{prs.get("done", 0)} of {prs.get("total", months)} months{note}</li>')
    if slack_busy:
        if status == "queued" and not model.get("listening", True):
            out.append(_NO_LISTENER)
        else:
            words = "Slack: Claude is on it" if status == "running" else "Slack: queued"
            progress.append(f'<li><span class="spin"></span>{words}</li>')
    if progress:
        out.append(f'<ul class="metrics-progress" role="status">{"".join(progress)}</ul>')

    if status == "error":
        out.append(f'<div class="err">Slack history: {_err_html(job.get("error") or "failed")}</div>')
    if prs.get("status") == "error":
        out.append(f'<div class="err">Bot PRs: {_err_html(prs.get("error") or "failed")}</div>')

    if report.get("slack"):
        out.append(f'<section class="m-block"><h2 class="se-title comic">Alerts</h2>{_metrics_alerts(report["slack"])}</section>')
        out.append(f'<section class="m-block"><h2 class="se-title comic">Questions</h2>{_metrics_questions(report["slack"])}</section>')
    if prs.get("data"):
        out.append(f'<section class="m-block"><h2 class="se-title comic">Bot PRs</h2>{_metrics_prs(prs["data"])}</section>')
    out.append(_metrics_gaps(report))
    return "".join(out)


# ---------- page ----------

def _token_script(token: str | None) -> str:
    """The served page proves itself on every request with this instance's token
    (a custom header, which another site's page can't send to localhost)."""
    if not token:
        return ""
    return ("<script>(function(){var t=" + json.dumps(str(token)) + ",f=window.fetch;"
            "window.fetch=function(u,o){o=o||{};var h=new Headers(o.headers||{});"
            "h.set('X-Superhero-Token',t);o.headers=h;return f.call(this,u,o);};})();</script>")


def render_dashboard(model: dict) -> str:
    served = bool(model.get("served"))
    prs = model.get("prs")
    keys = []
    parts = []
    for key in ("alerts", "questions", "leftovers"):
        html = job_section_html(key, model)
        if html:
            keys.append(key)
            parts.append(html)
    keys.append("prs")
    parts.append(_pr_section(prs, served))
    if served or "await_second" in model:
        keys.append("await")
        parts.append(_await_section(model.get("await_second"), served))
    if served or "drifts" in model:
        keys.append("drifts")
        drifts = model.get("drifts")
        parts.append(_tf_section("Drifts awaiting deployment", "unconfirmed drift", drifts,
                                 drifts_body, "tf-drift-body", "sec-drifts", "drifts",
                                 drift_chip((drifts or {}).get("rows", [])), chip_id="drift-sum"))
    if served:
        parts.insert(0, alfred_html(model))
    sections = "".join(parts)
    _recap_json = json.dumps(recap_urls(model)).replace("<", "\\u003c") + ";"

    refresh_btn = (f'<button id="refresh-btn" class="btn" title="Re-pull PRs and drifts (r)">'
                   f'{_ICON_REFRESH}<span>Refresh</span></button>') if served else ""
    stamp = ""
    if served:
        text = f'PRs refreshed {model["live_stamp"]}' if model.get("live_stamp") else ""
        stamp = (f'<span id="refresh-stamp" class="stamp" role="status" '
                 f'title="When PRs and drifts were last pulled">{escape(text)}</span>')
    recap_btn = ""
    if served and _recap_state(model, datetime.now(ZoneInfo(config.TZ))) == "off":
        recap_btn = ('<button type="button" class="btn btn-sm btn-quiet" data-job="recap" data-act="run" '
                     'title="Draft the end-of-week recap now">Draft recap</button>')
    theme_btn = ('<button id="theme-btn" class="btn btn-icon" title="Toggle dark / light theme" '
                 'aria-label="Toggle theme"></button>')
    metrics_view = (f'<section id="metrics" aria-label="Workload metrics">'
                    f'<div id="metrics-body">{metrics_body(model)}</div></section>') if served else ""
    theme_js = _THEME_JS.replace("__SUN__", json.dumps(_ICON_SUN)).replace("__MOON__", json.dumps(_ICON_MOON))
    scripts = (
        f"<script>{_COPY_CMD_JS}</script>"
        + (f"<script>{_NUDGE_JS}</script>" if served else "")
        + (f"<script>{_REFRESH_JS}</script>" if served else "")
        + f"<script>{theme_js}</script>" + f"<script>{_SECTIONS_JS}</script>"
        + (f"<script>{_JOBS_JS}</script><script>{_ALFRED_JS}</script>" if served else "")
        + f"<script>{_KEYS_JS}</script>"
    )
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        # Every outbound link (Slack / GitHub) opens in a new tab; in-page nav
        # links opt back out with target="_self" (see the script below).
        "<base target=\"_blank\">"
        # The butler as the tab icon, inline so the page stays self-contained.
        f'<link rel="icon" type="image/svg+xml" href="{_favicon_href()}">'
        + _token_script(model.get("token") if served else None)
        + "<title>Superhero</title><style>" + _FONT_FACE + _CSS + "</style></head><body data-view=\"shift\"" + (" data-served" if served else "") + "><div class=\"wrap\">"
        f'<header class="topbar"><div class="mast">{_LOGO}<div>'
        f'<div class="title"><span class="wordmark comic">Superhero</span>'
        f'<span class="team">{escape(config.DISPLAY_NAME)}</span></div>'
        f'<div class="window" title="Off-call window: {escape(_fmt_window(model["window"]), quote=True)}">'
        f'{escape(_shift_week())}</div></div></div>'
        f'<div class="top-actions">{stamp}{recap_btn}{refresh_btn}{theme_btn}</div></header>'
        f'<div class="shell">{_nav_html(model, keys, served)}'
        f'<main><div id="shift-view">{sections}</div>{metrics_view}</main></div>'
        + (f'<script>window.__RECAP__ = {_recap_json}</script>' if served else "")
        + "<script>Array.prototype.slice.call(document.querySelectorAll('.side a'))"
        ".forEach(function(a){ a.target = '_self'; });</script>"
        + scripts +
        "</div></body></html>"
    )


def write_and_open(model: dict, path: str) -> str:
    html = render_dashboard(model)
    with open(path, "w") as f:
        f.write(html)
    webbrowser.open(f"file://{path}")
    return path


if __name__ == "__main__":
    with open(sys.argv[1]) as fh:
        model = json.load(fh)
    out = sys.argv[2] if len(sys.argv) > 2 else "/tmp/superhero.html"
    print(write_and_open(model, out))
