"""Optional local chat page for demos. Not used by the graded run (run.py is unchanged).

    python app.py              # then open http://127.0.0.1:8000
    python app.py --port 8080

Uses only the Python standard library (no extra packages). It calls the same answer_query() that
run.py uses, so the page shows exactly what the examiner's run would produce. The right-hand
"inspector" shows how each answer was built: IDs found, documents retrieved (BM25 scores), tools the
router offered, tool calls and their results, safety checks, and the final JSON.
Listens on 127.0.0.1 only (not reachable from other machines).
"""
import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run  # loads .env if present and picks the LLM backend lazily
import agent
from tool_registry import TOOL_SPECS

MAX_QUERY_CHARS = 500

PAGE = r"""<!doctype html>
<html lang="en" data-theme="auto"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Atlas SkillTech · Student Support Assistant</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%23534ab7'/%3E%3Ctext x='16' y='22' font-size='17' font-family='Arial' font-weight='700' fill='white' text-anchor='middle'%3EA%3C/text%3E%3C/svg%3E">
<style>
:root{
  --bg:#f7f7f5;--panel:#ffffff;--panel-2:#f3f2ee;--text:#1d1c1a;--muted:#67655f;--faint:#9a988f;
  --border:#e5e3dc;--border-strong:#d2cfc6;--accent:#534ab7;--accent-hover:#463e9f;--accent-soft:#eeedfe;--accent-text:#3c3489;
  --ok:#0f6e56;--ok-soft:#e1f5ee;--warn:#854f0b;--warn-soft:#faeeda;--bad:#a32d2d;--bad-soft:#fcebeb;
  --shadow:0 1px 2px rgba(20,20,10,.04),0 6px 20px rgba(20,20,10,.05);--radius:12px;
  --mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){
  --bg:#141413;--panel:#1d1d1b;--panel-2:#232321;--text:#ecebe6;--muted:#a6a49c;--faint:#77756e;
  --border:#2e2d2a;--border-strong:#3e3d39;--accent:#8f87f0;--accent-hover:#a59ef4;--accent-soft:#29254d;--accent-text:#d4d1f8;
  --ok:#5dcaa5;--ok-soft:#0e2e26;--warn:#f2b860;--warn-soft:#382609;--bad:#f09595;--bad-soft:#3a1616;
  --shadow:0 1px 2px rgba(0,0,0,.3),0 6px 20px rgba(0,0,0,.25);}}
:root[data-theme=dark]{
  --bg:#141413;--panel:#1d1d1b;--panel-2:#232321;--text:#ecebe6;--muted:#a6a49c;--faint:#77756e;
  --border:#2e2d2a;--border-strong:#3e3d39;--accent:#8f87f0;--accent-hover:#a59ef4;--accent-soft:#29254d;--accent-text:#d4d1f8;
  --ok:#5dcaa5;--ok-soft:#0e2e26;--warn:#f2b860;--warn-soft:#382609;--bad:#f09595;--bad-soft:#3a1616;
  --shadow:0 1px 2px rgba(0,0,0,.3),0 6px 20px rgba(0,0,0,.25);}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,sans-serif;
  display:flex;flex-direction:column;-webkit-font-smoothing:antialiased}
button{font:inherit;color:inherit}
svg.i{width:16px;height:16px;flex:none;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:6px}

/* header */
header{height:60px;flex:none;display:flex;align-items:center;gap:14px;padding:0 20px;border-bottom:1px solid var(--border);background:var(--panel)}
.brand{display:flex;align-items:center;gap:11px;min-width:0}
.mark{width:32px;height:32px;border-radius:9px;background:var(--accent);color:#fff;display:grid;place-items:center;font-weight:700;font-size:16px;flex:none}
.brand h1{font-size:15px;font-weight:600;margin:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.brand p{margin:0;font-size:12px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.grow{flex:1}
.pill{display:inline-flex;align-items:center;gap:7px;font-size:12px;color:var(--muted);border:1px solid var(--border);
  border-radius:999px;padding:4px 10px;white-space:nowrap;background:var(--panel)}
.dot{width:7px;height:7px;border-radius:50%;background:var(--faint)}
.dot.on{background:#1d9e75;box-shadow:0 0 0 3px color-mix(in srgb,#1d9e75 22%,transparent)}
.dot.off{background:#e24b4a}
.ibtn{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--border);background:var(--panel);border-radius:9px;
  padding:6px 10px;font-size:13px;cursor:pointer;color:var(--muted);white-space:nowrap}
.ibtn:hover:not(:disabled){color:var(--text);border-color:var(--border-strong)}
.ibtn:disabled{opacity:.45;cursor:not-allowed}
.ibtn.sq{padding:6px 7px}
.only-narrow{display:none}

/* layout */
.layout{flex:1;min-height:0;display:grid;grid-template-columns:minmax(0,1fr) 430px}
.chat{display:flex;flex-direction:column;min-height:0;min-width:0}
.scroll{flex:1;overflow-y:auto;padding:28px 24px 12px;scroll-behavior:smooth}
.thread{max-width:780px;margin:0 auto}

/* welcome */
.welcome{max-width:780px;margin:4vh auto 0;text-align:center}
.welcome .mark{width:48px;height:48px;border-radius:14px;font-size:22px;margin:0 auto 16px}
.welcome h2{font-size:24px;font-weight:600;margin:0 0 8px;letter-spacing:-.01em}
.welcome .lead{color:var(--muted);margin:0 auto 26px;max-width:560px}
.cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;text-align:left}
.ex{border:1px solid var(--border);background:var(--panel);border-radius:var(--radius);padding:14px;cursor:pointer;
  display:flex;flex-direction:column;align-items:flex-start;text-align:left;gap:6px;transition:border-color .15s,transform .15s,box-shadow .15s}
.ex:hover:not(:disabled){border-color:var(--accent);box-shadow:var(--shadow);transform:translateY(-1px)}
.ex:disabled{opacity:.5;cursor:not-allowed}
.ex .k{font-size:11px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;display:flex;align-items:center;gap:6px}
.ex .q{font-size:14px;color:var(--text)}
.ex .d{font-size:12px;color:var(--faint)}
.k i{width:7px;height:7px;border-radius:50%;display:inline-block}
.ids{margin:22px auto 0;font-size:12.5px;color:var(--muted);display:flex;flex-wrap:wrap;gap:8px;justify-content:center;align-items:center}
.code{font-family:var(--mono);font-size:12px;background:var(--panel-2);border:1px solid var(--border);border-radius:6px;padding:1px 6px;color:var(--text)}

/* messages */
.turn{margin:0 0 22px}
.user{display:flex;justify-content:flex-end;margin-bottom:10px}
.user div{background:var(--accent);color:#fff;padding:10px 15px;border-radius:16px 16px 4px 16px;max-width:78%;white-space:pre-wrap;word-wrap:break-word}
.bot{background:var(--panel);border:1px solid var(--border);border-radius:16px 16px 16px 4px;padding:16px 18px;max-width:94%;
  box-shadow:var(--shadow);transition:border-color .15s}
.bot.sel{border-color:var(--accent)}
.bot .top{display:flex;align-items:center;gap:8px;margin-bottom:8px;flex-wrap:wrap}
.who{display:flex;align-items:center;gap:7px;font-size:13px;font-weight:600}
.who .mark{width:20px;height:20px;border-radius:6px;font-size:11px}
.meta{font-size:12px;color:var(--faint)}
.status{font-size:11.5px;font-weight:600;border-radius:999px;padding:2px 9px;display:inline-flex;align-items:center;gap:5px}
.s-answered{background:var(--ok-soft);color:var(--ok)}
.s-clarification_needed{background:var(--warn-soft);color:var(--warn)}
.s-not_available{background:var(--panel-2);color:var(--muted);border:1px solid var(--border)}
.s-error{background:var(--bad-soft);color:var(--bad)}
.ans{font-size:15.5px;line-height:1.6;white-space:pre-wrap;word-wrap:break-word}
.src{display:flex;flex-wrap:wrap;gap:6px;margin-top:12px;align-items:center}
.lbl{font-size:11.5px;color:var(--faint);margin-right:2px}
.chip{font-family:var(--mono);font-size:11.5px;border-radius:6px;padding:2px 8px;display:inline-flex;align-items:center;gap:5px;max-width:100%;overflow:hidden;text-overflow:ellipsis}
.c-doc{background:var(--ok-soft);color:var(--ok)}
.c-tool{background:var(--accent-soft);color:var(--accent-text)}
.c-none{background:var(--panel-2);color:var(--muted);border:1px solid var(--border)}
.actions{display:flex;gap:6px;margin-top:14px;padding-top:12px;border-top:1px solid var(--border);flex-wrap:wrap}
.actions .ibtn{font-size:12px;padding:4px 9px}
.banner{margin-top:10px;font-size:12.5px;background:var(--warn-soft);color:var(--warn);border-radius:8px;padding:7px 10px}
.typing{display:flex;align-items:center;gap:10px;color:var(--muted);font-size:14px}
.dots{display:inline-flex;gap:4px}
.dots span{width:6px;height:6px;border-radius:50%;background:var(--accent);opacity:.35}
@media (prefers-reduced-motion:no-preference){
  .dots span{animation:blink 1.2s infinite}.dots span:nth-child(2){animation-delay:.2s}.dots span:nth-child(3){animation-delay:.4s}
  .turn{animation:rise .25s ease-out}}
@keyframes blink{0%,80%,100%{opacity:.25}40%{opacity:1}}
@keyframes rise{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
.errtxt{color:var(--bad);font-size:14.5px}

/* composer */
.composer{flex:none;padding:12px 24px 16px;border-top:1px solid var(--border);background:var(--bg)}
.box{max-width:780px;margin:0 auto;display:flex;align-items:flex-end;gap:8px;background:var(--panel);border:1px solid var(--border-strong);
  border-radius:14px;padding:8px 8px 8px 14px;box-shadow:var(--shadow)}
.box:focus-within{border-color:var(--accent)}
textarea{flex:1;border:none;outline:none;resize:none;background:transparent;color:var(--text);font:inherit;font-size:15px;
  line-height:1.5;max-height:160px;min-height:24px;padding:6px 0}
textarea::placeholder{color:var(--faint)}
.send{width:38px;height:38px;border-radius:10px;border:none;background:var(--accent);color:#fff;display:grid;place-items:center;cursor:pointer;flex:none}
.send:hover:not(:disabled){background:var(--accent-hover)}
.send:disabled{opacity:.4;cursor:not-allowed}
.send svg.i{width:18px;height:18px}
.under{max-width:780px;margin:7px auto 0;display:flex;justify-content:space-between;font-size:12px;color:var(--faint);gap:10px}
.under.bad .msg{color:var(--bad)}
.count.over{color:var(--bad);font-weight:600}
kbd{font-family:var(--mono);font-size:11px;border:1px solid var(--border-strong);border-bottom-width:2px;border-radius:5px;padding:0 5px;background:var(--panel)}

/* inspector */
.insp{border-left:1px solid var(--border);background:var(--panel-2);overflow-y:auto;min-height:0}
.insp-in{padding:20px 20px 28px}
.insp-h{display:flex;align-items:center;gap:8px;margin-bottom:4px}
.insp-h h2{font-size:14px;font-weight:600;margin:0}
.insp .sub{font-size:12.5px;color:var(--muted);margin:0 0 16px}
.q-quote{font-size:13.5px;background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:10px 12px;margin:0 0 16px}
.steps{position:relative;margin:0;padding:0;list-style:none}
.step{position:relative;padding:0 0 16px 38px}
.step:before{content:"";position:absolute;left:13px;top:28px;bottom:2px;width:1.5px;background:var(--border-strong)}
.step:last-child:before{display:none}
.num{position:absolute;left:0;top:0;width:27px;height:27px;border-radius:50%;background:var(--panel);border:1.5px solid var(--border-strong);
  display:grid;place-items:center;font-size:12px;font-weight:600;color:var(--muted)}
.step.done .num{background:var(--accent);border-color:var(--accent);color:#fff}
.step h3{font-size:13.5px;font-weight:600;margin:3px 0 2px}
.step .why{font-size:12px;color:var(--faint);margin:0 0 8px}
.card{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:10px 12px;font-size:13px}
.row{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.bar-row{display:grid;grid-template-columns:minmax(0,1fr) 90px 38px;gap:8px;align-items:center;margin:5px 0}
.bar-row .f{font-family:var(--mono);font-size:11.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bar{height:6px;border-radius:3px;background:var(--panel-2);overflow:hidden}
.bar span{display:block;height:100%;background:var(--accent);border-radius:3px}
.bar-row .s{font-family:var(--mono);font-size:11px;color:var(--muted);text-align:right}
.cited{font-size:10px;font-weight:600;color:var(--ok);margin-left:6px;font-family:inherit}
.t-off{background:transparent;color:var(--faint);border:1px dashed var(--border-strong);text-decoration:line-through}
.call{border:1px solid var(--border);border-radius:9px;margin-top:8px;overflow:hidden;background:var(--panel)}
.call summary{cursor:pointer;padding:8px 10px;font-family:var(--mono);font-size:12px;color:var(--accent-text);list-style:none;display:flex;gap:6px;align-items:center}
.call summary::-webkit-details-marker{display:none}
.call summary:before{content:"\25B8";color:var(--faint);transition:transform .15s}
.call[open] summary:before{transform:rotate(90deg)}
pre{margin:0;background:var(--panel-2);border-top:1px solid var(--border);padding:10px 12px;font-family:var(--mono);font-size:11.5px;
  line-height:1.5;white-space:pre-wrap;word-break:break-word;max-height:320px;overflow:auto;color:var(--text)}
.json pre{border:1px solid var(--border);border-radius:9px}
.check{display:flex;gap:8px;align-items:flex-start;margin:5px 0;font-size:12.5px}
.check b{font-weight:600}
.ok-ic{color:var(--ok)}.warn-ic{color:var(--warn)}.mute-ic{color:var(--faint)}
.empty-steps .step h3{color:var(--muted)}
.close-insp{display:none}
@media (max-width:1100px){.layout{grid-template-columns:minmax(0,1fr) 380px}.cards{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:900px){
  .layout{grid-template-columns:1fr}
  .insp{position:fixed;top:60px;right:0;bottom:0;width:min(440px,100%);z-index:30;transform:translateX(100%);
    transition:transform .2s ease;box-shadow:var(--shadow)}
  .insp.open{transform:none}
  .only-narrow,.close-insp{display:inline-flex}
  .hide-narrow{display:none}
  .brand p{display:none}
}
@media (max-width:560px){.cards{grid-template-columns:1fr}.scroll{padding:18px 14px 8px}.composer{padding:10px 12px 12px}
  .user div{max-width:90%}.bot{max-width:100%}header{padding:0 12px;gap:8px}}
</style></head>
<body>
<header>
  <div class="brand"><div class="mark" aria-hidden="true">A</div>
    <div style="min-width:0"><h1>Atlas SkillTech · Student Support Assistant</h1>
    <p>Answers from 16 policy documents and live student records, with sources</p></div></div>
  <div class="grow"></div>
  <span class="pill hide-narrow" id="status" title="Language model in use"><span class="dot" id="sdot"></span><span id="stext">Connecting…</span></span>
  <button class="ibtn" id="exportBtn" type="button" title="Download this session as results.json (graded format)"><svg class="i" viewBox="0 0 24 24"><path d="M12 4v11"/><path d="m7 10 5 5 5-5"/><path d="M5 20h14"/></svg><span class="hide-narrow">Export</span></button>
  <button class="ibtn" id="clearBtn" type="button" title="Clear conversation"><svg class="i" viewBox="0 0 24 24"><path d="M4 7h16"/><path d="M10 11v6M14 11v6"/><path d="M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12"/><path d="M9 7V4h6v3"/></svg><span class="hide-narrow">Clear</span></button>
  <button class="ibtn sq" id="themeBtn" type="button" title="Theme: auto" aria-label="Change theme"></button>
  <button class="ibtn sq only-narrow" id="inspBtn" type="button" aria-label="Show how the answer was built" title="How this answer was built"><svg class="i" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M14 4v16"/></svg></button>
</header>

<div class="layout">
  <section class="chat" aria-label="Conversation">
    <div class="scroll" id="scroll">
      <div class="thread" id="thread" aria-live="polite"></div>
    </div>
    <form class="composer" id="form" autocomplete="off">
      <label class="sr" for="q">Your question</label>
      <div class="box">
        <textarea id="q" rows="1" placeholder="Ask about attendance, exams, results, library dues, certificates…"></textarea>
        <button class="send" id="send" type="submit" aria-label="Send question" title="Send (Enter)"><svg class="i" viewBox="0 0 24 24"><path d="M12 19V5"/><path d="m5 12 7-7 7 7"/></svg></button>
      </div>
      <div class="under" id="under"><span class="msg" id="hint"><kbd>Enter</kbd> send · <kbd>Shift</kbd>+<kbd>Enter</kbd> new line · <kbd>/</kbd> focus</span><span class="count" id="count">0/__MAX__</span></div>
    </form>
  </section>

  <aside class="insp" id="insp" aria-label="How this answer was built"><div class="insp-in" id="inspIn"></div></aside>
</div>

<script>
"use strict";
const MAX = __MAX__;
const EXAMPLES = [
  {k:"Policy", c:"#1d9e75", q:"What is the supplementary exam fee?", d:"Looked up in the policy documents"},
  {k:"Live record", c:"#534ab7", q:"What are my library dues? ID S2002.", d:"Fetched with a backend tool"},
  {k:"Record + policy", c:"#d85a30", q:"I'm S2004. Can I still appear for Computer Networks?", d:"Tool result decides which rule applies"},
  {k:"Trick", c:"#888780", q:"Does the hostel Wi-Fi have a speed limit?", d:"Not in the data, so it should refuse"},
  {k:"Ambiguous", c:"#ba7517", q:"Am I eligible for the exam?", d:"No student ID, so it should ask"},
  {k:"Action", c:"#993556", q:"Please request a bonafide certificate for S2001.", d:"Creates a request (only when asked)"}
];
const STEP_INFO = [
  ["Question & IDs", "Regex finds student IDs, request IDs and semester numbers."],
  ["Policy retrieval", "BM25 keyword search ranks the 16 policy files; the top 3 go to the model."],
  ["Tool router", "Only tools that match the question's intent are offered to the model."],
  ["Tool calls", "The model calls the offered tools; results are annotated with policy thresholds."],
  ["Safety checks", "Code verifies every number, builds the source, blocks fake actions."],
  ["Final output", "The exact JSON the graded run.py produces."]
];
const STORE = "atlas_chat_v2", THEME = "atlas_theme";
const $ = id => document.getElementById(id);
const thread = $("thread"), scroller = $("scroll"), q = $("q"), sendBtn = $("send"), hint = $("hint"),
      under = $("under"), countEl = $("count"), insp = $("insp"), inspIn = $("inspIn");
const DEFAULT_HINT = hint.innerHTML;
let info = {tools: []}, msgs = [], selected = null, busy = false, seq = 0;

/* ---------- helpers ---------- */
function h(tag, attrs, ...kids){
  const e = document.createElement(tag);
  if (attrs) for (const [k, v] of Object.entries(attrs)){
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()){ if (kid === null || kid === undefined || kid === false) continue;
    e.appendChild(typeof kid === "string" ? document.createTextNode(kid) : kid); }
  return e;
}
const ICONS = {
  copy:'<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',
  check:'<path d="m5 12 5 5 9-10"/>',
  retry:'<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/>',
  panel:'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M14 4v16"/>',
  sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon:'<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
  auto:'<circle cx="12" cy="12" r="8"/><path d="M12 4v16" /><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor"/>',
  x:'<path d="M6 6l12 12M18 6 6 18"/>',
  warn:'<path d="M12 3 2 20h20z"/><path d="M12 10v4M12 17v.01"/>',
  ok:'<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
  info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8v.01"/>'
};
function icon(name){ const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("class", "i"); s.setAttribute("aria-hidden", "true");
  s.innerHTML = ICONS[name]; return s; }
function setHint(text, bad){ if (text === null){ hint.innerHTML = DEFAULT_HINT; under.classList.remove("bad"); return; }
  hint.textContent = text; under.classList.toggle("bad", !!bad); }
async function copyText(text){
  try { await navigator.clipboard.writeText(text); return true; }
  catch (e) { const t = h("textarea", {style:"position:absolute;left:-9999px"}); t.value = text; document.body.appendChild(t);
    t.select(); let ok = false; try { ok = document.execCommand("copy"); } catch (e2) {} t.remove(); return ok; }
}
function flash(btn, label){ const old = Array.from(btn.childNodes); btn.textContent = ""; btn.append(icon(label === "Copy failed" ? "warn" : "check"), label);
  btn.disabled = true; setTimeout(() => { btn.textContent = ""; btn.append(...old); btn.disabled = false; }, 1400); }
function fmtMs(ms){ return ms < 1000 ? ms + " ms" : (ms / 1000).toFixed(1) + " s"; }
function statusLabel(s){ return {answered:"Answered", clarification_needed:"Needs clarification", not_available:"Not in data", error:"Error"}[s] || s; }
function parseChecks(cor){
  const parts = String(cor || "").split(" | ");
  const out = {reasoning: parts[0] || "", grounding: "", confidence: "", mode: "", notes: []};
  for (const p of parts.slice(1)){
    if (p.startsWith("grounding:")) out.grounding = p.slice(10).trim();
    else if (p.startsWith("confidence:")) out.confidence = p.slice(11).trim();
    else if (p.startsWith("mode=")) out.mode = p.slice(5).trim();
    else if (p.startsWith("status=") || p.startsWith("tools called:") || p.startsWith("retrieved:")) continue;
    else if (p.trim()) out.notes.push(p.trim());
  }
  return out;
}
function sourceChips(src){
  if (!src || src.trim() === "none") return [h("span", {class:"chip c-none", text:"none"})];
  return src.split(" + ").map(p => { p = p.trim(); const doc = p.startsWith("document:");
    return h("span", {class:"chip " + (doc ? "c-doc" : "c-tool"), title: p, text: p.replace(/^(document|tool):\s*/, "")}); });
}
function save(){
  try { sessionStorage.setItem(STORE, JSON.stringify(msgs.filter(m => m.state === "done").slice(-60))); } catch (e) {}
}
function scrollDown(){ requestAnimationFrame(() => { scroller.scrollTop = scroller.scrollHeight; }); }

/* ---------- theme ---------- */
const themeBtn = $("themeBtn");
function applyTheme(t){ document.documentElement.setAttribute("data-theme", t); themeBtn.textContent = "";
  themeBtn.appendChild(icon(t === "light" ? "sun" : t === "dark" ? "moon" : "auto"));
  themeBtn.title = "Theme: " + t + " (click to change)"; try { localStorage.setItem(THEME, t); } catch (e) {} }
themeBtn.addEventListener("click", () => { const cur = document.documentElement.getAttribute("data-theme");
  applyTheme(cur === "auto" ? "light" : cur === "light" ? "dark" : "auto"); });
let savedTheme = "auto"; try { savedTheme = localStorage.getItem(THEME) || "auto"; } catch (e) {}
applyTheme(["auto", "light", "dark"].includes(savedTheme) ? savedTheme : "auto");

/* ---------- welcome ---------- */
function renderWelcome(){
  const cards = EXAMPLES.map(ex => h("button", {class:"ex", type:"button", onclick: () => { if (!busy) ask(ex.q); }},
    h("span", {class:"k", style:"color:" + ex.c}, h("i", {style:"background:" + ex.c}), ex.k),
    h("span", {class:"q", text: ex.q}), h("span", {class:"d", text: ex.d})));
  return h("div", {class:"welcome", id:"welcome"},
    h("div", {class:"mark", "aria-hidden":"true", text:"A"}),
    h("h2", {text:"How can I help with your studies today?"}),
    h("p", {class:"lead", text:"Ask about attendance, exams, results, revaluation, library dues or certificates. Every answer shows where it came from, and the inspector shows step by step how it was built."}),
    h("div", {class:"cards"}, cards),
    h("div", {class:"ids"}, h("span", {text:"Sample IDs:"}),
      ...["S2001", "S2002", "S2003", "S2004", "REV-3001", "REV-3002", "TKT-7001"].map(x => h("span", {class:"code", text:x}))));
}

/* ---------- messages ---------- */
function renderTurn(m){
  const wrap = h("div", {class:"turn", id:"t" + m.id});
  wrap.appendChild(h("div", {class:"user"}, h("div", {text: m.query})));
  const bot = h("div", {class:"bot" + (selected === m.id ? " sel" : "")});
  const who = h("span", {class:"who"}, h("span", {class:"mark", "aria-hidden":"true", text:"A"}), "Assistant");
  if (m.state === "pending"){
    bot.append(h("div", {class:"typing"}, h("span", {class:"dots", "aria-hidden":"true"}, h("span"), h("span"), h("span")),
      h("span", {text:"Searching policies and checking records…"})));
  } else if (m.state === "error"){
    bot.append(h("div", {class:"top"}, who, h("span", {class:"status s-error"}, "Error")),
      h("div", {class:"errtxt", text: m.error}),
      h("div", {class:"actions"}, h("button", {class:"ibtn", type:"button", onclick: () => { if (!busy) retry(m); }}, icon("retry"), "Try again")));
  } else {
    const r = m.data.result, t = m.data.trace || {}, st = t.status || "answered";
    const copyBtn = h("button", {class:"ibtn", type:"button", title:"Copy this answer's JSON (graded format)"}, icon("copy"), "Copy JSON");
    copyBtn.addEventListener("click", async () => { flash(copyBtn, await copyText(JSON.stringify(r, null, 2)) ? "Copied" : "Copy failed"); });
    bot.append(
      h("div", {class:"top"}, who, h("span", {class:"status s-" + st, text: statusLabel(st)}),
        h("span", {class:"grow"}), h("span", {class:"meta", text: fmtMs(m.data.ms || 0)})),
      h("div", {class:"ans", text: r.answer || "(empty answer)"}),
      t.mode === "rules" ? h("div", {class:"banner", text:"The language model was unavailable, so the rule-based fallback answered."}) : "",
      h("div", {class:"src"}, h("span", {class:"lbl", text:"Source"}), sourceChips(r.source)),
      h("div", {class:"actions"},
        h("button", {class:"ibtn", type:"button", onclick: () => select(m.id, true)}, icon("panel"), "How it was built"),
        copyBtn,
        h("button", {class:"ibtn", type:"button", title:"Ask the same question again", onclick: () => { if (!busy) ask(m.query); }}, icon("retry"), "Ask again")));
    bot.addEventListener("click", e => { if (!e.target.closest("button")) select(m.id, false); });
    bot.style.cursor = "pointer";
  }
  wrap.appendChild(bot);
  return wrap;
}
function renderAll(){
  thread.textContent = "";
  if (!msgs.length){ thread.appendChild(renderWelcome()); }
  else for (const m of msgs) thread.appendChild(renderTurn(m));
  setBusyUI();
}
function updateTurn(m){ const old = $("t" + m.id); if (old) old.replaceWith(renderTurn(m)); else renderAll(); }

/* ---------- inspector ---------- */
function stepEl(i, done, body){
  return h("li", {class:"step" + (done ? " done" : "")}, h("span", {class:"num", text:String(i + 1)}),
    h("h3", {text: STEP_INFO[i][0]}), h("p", {class:"why", text: STEP_INFO[i][1]}), body || null);
}
function renderInspector(){
  inspIn.textContent = "";
  const closeBtn = h("button", {class:"ibtn sq close-insp", type:"button", "aria-label":"Close panel", onclick: () => insp.classList.remove("open")}, icon("x"));
  const m = msgs.find(x => x.id === selected && x.state === "done");
  if (!m){
    inspIn.append(h("div", {class:"insp-h"}, h("h2", {text:"How answers are built"}), h("span", {class:"grow"}), closeBtn),
      h("p", {class:"sub", text:"Ask a question and this panel shows each step of the pipeline for that answer."}),
      h("ol", {class:"steps empty-steps"}, STEP_INFO.map((_, i) => stepEl(i, false))));
    return;
  }
  const r = m.data.result, t = m.data.trace || {}, ck = parseChecks(r.confidence_or_reasoning);
  const ent = t.entities || {};
  const entChips = [];
  for (const [k, v] of Object.entries(ent)) for (const x of [].concat(v)) entChips.push(h("span", {class:"chip c-tool", title:k, text: String(x)}));
  const s1 = h("div", {class:"card"}, h("div", {class:"row"}, entChips.length ? entChips : h("span", {class:"meta", text:"No IDs found in the question"})));

  const ret = m.data.retrieved || [], maxS = Math.max(1, ...ret.map(x => x.score));
  const cited = new Set((r.source || "").split(" + ").filter(p => p.startsWith("document:")).map(p => p.slice(9).trim()));
  const s2 = h("div", {class:"card"}, ret.length ? ret.map(x => h("div", {class:"bar-row"},
      h("span", {class:"f", title:x.file}, x.file, cited.has(x.file) ? h("span", {class:"cited", text:"CITED"}) : null),
      h("span", {class:"bar"}, h("span", {style:"width:" + Math.round(100 * x.score / maxS) + "%"})),
      h("span", {class:"s", text: x.score.toFixed(1)}))) : h("span", {class:"meta", text:"No policy document matched"}));

  const offered = new Set(t.tools_offered || []);
  const allTools = (info.tools && info.tools.length) ? info.tools : Array.from(offered);
  const s3 = h("div", {class:"card"}, h("div", {class:"row"}, allTools.map(n => h("span",
      {class:"chip " + (offered.has(n) ? "c-tool" : "t-off"), title: offered.has(n) ? "Offered to the model" : "Hidden from the model", text:n}))),
    h("div", {class:"meta", style:"margin-top:8px", text: offered.size + " of " + allTools.length + " tools offered; the rest were hidden from the model."}));

  const calls = t.tool_calls || [];
  const s4 = calls.length ? h("div", null, calls.map((c, i) => {
      const args = Object.entries(c.args || {}).map(([k, v]) => k + "=" + v).join(", ");
      return h("details", {class:"call", open: i === 0 ? true : null}, h("summary", {text: c.name + "(" + args + ")"}),
        h("pre", {text: JSON.stringify(c.result, null, 2)}));
    })) : h("div", {class:"card"}, h("span", {class:"meta", text:"No tools were called. The answer came from policy documents, or none were needed."}));

  const groundOk = ck.grounding.startsWith("all figures");
  const checks = [
    [groundOk ? "ok" : "warn", "Grounding", ck.grounding || "n/a"],
    [ck.confidence.startsWith("high") ? "ok" : ck.confidence.startsWith("n/a") ? "info" : "warn", "Confidence", ck.confidence || "n/a"],
    [ck.mode.startsWith("llm") ? "ok" : "warn", "Mode", ck.mode.startsWith("llm") ? "LLM agent" + ck.mode.slice(3)
      : ck.mode.startsWith("rules") ? "rule-based fallback" + ck.mode.slice(5) : (ck.mode || "n/a")],
    ["info", "Source", "built by code from executed tools and cited documents"]
  ].concat(ck.notes.map(n => ["info", "Note", n]));
  const s5 = h("div", {class:"card"}, checks.map(([kind, k, v]) => h("div", {class:"check"},
      h("span", {class: kind === "ok" ? "ok-ic" : kind === "warn" ? "warn-ic" : "mute-ic"}, icon(kind === "ok" ? "ok" : kind === "warn" ? "warn" : "info")),
      h("span", null, h("b", {text: k + ": "}), v))),
    ck.reasoning ? h("div", {class:"meta", style:"margin-top:8px", text: "Model's reasoning: " + ck.reasoning}) : null);

  const copyBtn = h("button", {class:"ibtn", type:"button", style:"margin-bottom:8px"}, icon("copy"), "Copy JSON");
  copyBtn.addEventListener("click", async () => { flash(copyBtn, await copyText(JSON.stringify(r, null, 2)) ? "Copied" : "Copy failed"); });
  const s6 = h("div", {class:"json"}, copyBtn, h("pre", {text: JSON.stringify(r, null, 2)}));

  inspIn.append(h("div", {class:"insp-h"}, h("h2", {text:"How this answer was built"}), h("span", {class:"grow"}), closeBtn),
    h("p", {class:"sub", text: statusLabel(t.status || "answered") + " · " + fmtMs(m.data.ms || 0) + " · " + calls.length + " tool call" + (calls.length === 1 ? "" : "s")}),
    h("div", {class:"q-quote", text: m.query}),
    h("ol", {class:"steps"}, [s1, s2, s3, s4, s5, s6].map((b, i) => stepEl(i, true, b))));
}
function select(id, openPanel){
  selected = id;
  document.querySelectorAll(".bot.sel").forEach(e => e.classList.remove("sel"));
  const t = $("t" + id); if (t){ const b = t.querySelector(".bot"); if (b) b.classList.add("sel"); }
  renderInspector();
  if (openPanel) insp.classList.add("open");
  insp.scrollTop = 0;
}

/* ---------- asking ---------- */
function setBusyUI(){
  sendBtn.disabled = busy || !q.value.trim() || q.value.length > MAX;
  document.querySelectorAll(".ex").forEach(b => b.disabled = busy);
  $("clearBtn").disabled = busy || !msgs.length;
  $("exportBtn").disabled = !msgs.some(m => m.state === "done");
}
async function ask(text){
  text = (text === undefined ? q.value : text).trim();
  if (busy) return;
  if (!text){ setHint("Type a question first.", true); q.focus(); return; }
  if (text.length > MAX){ setHint("Please keep the question under " + MAX + " characters.", true); return; }
  const m = {id: ++seq, query: text, state: "pending"};
  if (!msgs.length) thread.textContent = "";
  msgs.push(m); busy = true; q.value = ""; autosize(); updateCount();
  thread.appendChild(renderTurn(m)); setBusyUI(); scrollDown();
  setHint("Thinking… a few seconds; longer if the free-tier rate limit is hit.");
  await send(m);
}
async function send(m){
  const t0 = performance.now();
  try {
    const res = await fetch("/api/ask", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({query: m.query})});
    let data; try { data = await res.json(); } catch (e) { data = {error: "Unexpected response from the server (HTTP " + res.status + ")."}; }
    if (!res.ok || data.error){ m.state = "error"; m.error = data.error || ("HTTP " + res.status); }
    else { m.state = "done"; m.data = data; if (!data.ms) data.ms = Math.round(performance.now() - t0); }
  } catch (e) {
    m.state = "error"; m.error = "Could not reach the server. Is app.py still running?";
  }
  busy = false;
  updateTurn(m);
  if (m.state === "done"){ select(m.id, false); save(); setHint(null); }
  else setHint(m.error, true);
  setBusyUI(); scrollDown(); q.focus();
}
async function retry(m){
  m.state = "pending"; busy = true; updateTurn(m); setBusyUI();
  setHint("Thinking… a few seconds; longer if the free-tier rate limit is hit.");
  await send(m);
}

/* ---------- composer ---------- */
function autosize(){ q.style.height = "auto"; q.style.height = Math.min(q.scrollHeight, 160) + "px"; }
function updateCount(){ const n = q.value.length; countEl.textContent = n + "/" + MAX; countEl.classList.toggle("over", n > MAX); }
q.addEventListener("input", () => { autosize(); updateCount(); setBusyUI();
  if (under.classList.contains("bad")) setHint(null); });
q.addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing){ e.preventDefault(); ask(); }
  else if (e.key === "Escape"){ q.value = ""; autosize(); updateCount(); setBusyUI(); }
});
$("form").addEventListener("submit", e => { e.preventDefault(); ask(); });
document.addEventListener("keydown", e => {
  if (e.key === "/" && document.activeElement !== q && !["INPUT", "TEXTAREA"].includes((document.activeElement || {}).tagName)){
    e.preventDefault(); q.focus(); }
  if (e.key === "Escape" && insp.classList.contains("open") && document.activeElement !== q) insp.classList.remove("open");
});

/* ---------- header actions ---------- */
$("clearBtn").addEventListener("click", () => {
  if (busy || !msgs.length) return;
  if (!confirm("Clear this conversation?")) return;
  msgs = []; selected = null; try { sessionStorage.removeItem(STORE); } catch (e) {}
  renderAll(); renderInspector(); setHint(null); q.focus();
});
$("exportBtn").addEventListener("click", () => {
  const out = msgs.filter(m => m.state === "done").map(m => m.data.result);
  if (!out.length) return;
  const blob = new Blob([JSON.stringify(out, null, 2)], {type: "application/json"});
  const a = h("a", {href: URL.createObjectURL(blob), download: "results.json"});
  document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  setHint("Exported " + out.length + " answer" + (out.length === 1 ? "" : "s") + " as results.json (same format as run.py).");
});
$("inspBtn").addEventListener("click", () => insp.classList.toggle("open"));

/* ---------- start ---------- */
fetch("/api/info").then(r => r.json()).then(d => {
  info = d || {tools: []};
  $("stext").textContent = d.backend || "unknown";
  $("sdot").className = "dot " + (d.llm ? "on" : "off");
  $("status").title = d.llm ? "Language model connected" : "No language model: rule-based fallback";
  renderInspector();
}).catch(() => { $("stext").textContent = "Server unreachable"; $("sdot").className = "dot off"; });

try { const saved = JSON.parse(sessionStorage.getItem(STORE) || "[]");
  if (Array.isArray(saved)) msgs = saved.filter(m => m && m.state === "done" && m.data && m.data.result);
} catch (e) { msgs = []; }
seq = msgs.reduce((a, m) => Math.max(a, m.id || 0), 0);
renderAll();
if (msgs.length){ select(msgs[msgs.length - 1].id, false); scrollDown(); } else renderInspector();
updateCount(); autosize(); q.focus();
</script>
</body></html>
""".replace("__MAX__", str(MAX_QUERY_CHARS))


class Handler(BaseHTTPRequestHandler):
    server_version = "AtlasAssistant/2.0"

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str))

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif path == "/api/info":
            b = run._backend()
            self._json(200, {"backend": f"{b.name}:{b.model}" if b else "rule-based (no LLM configured)",
                             "llm": b is not None,
                             "documents": len(agent.RETRIEVER.docs),
                             "tools": [t["name"] for t in TOOL_SPECS]})
        elif path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
        else:
            self._json(404, {"error": "Not found."})

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/api/ask":
            return self._json(404, {"error": "Not found."})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._json(400, {"error": "Bad Content-Length."})
        if length <= 0 or length > 20000:
            return self._json(400, {"error": "Request body missing or too large."})
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return self._json(400, {"error": "Body must be JSON like {\"query\": \"...\"}."})
        query = payload.get("query") if isinstance(payload, dict) else None
        if not isinstance(query, str) or not query.strip():
            return self._json(400, {"error": "Type a question first."})
        query = query.strip()
        if len(query) > MAX_QUERY_CHARS:
            return self._json(400, {"error": f"Please keep the question under {MAX_QUERY_CHARS} characters."})
        before = len(run.TRACE)
        t0 = time.perf_counter()
        try:
            result = run.answer_query(query)  # same function the graded run.py uses
        except Exception as e:  # never crash the server on one bad question
            return self._json(500, {"error": f"System error while answering: {type(e).__name__}: {e}"})
        ms = int((time.perf_counter() - t0) * 1000)
        trace = run.TRACE[-1] if len(run.TRACE) > before else {}
        try:  # same deterministic BM25 call the agent made, repeated only to show the scores
            retrieved = [{"file": d["file"], "score": d["score"]}
                         for d in agent.RETRIEVER.search(agent.retrieval_query(query), top_k=3)]
        except Exception:
            retrieved = []
        self._json(200, {"result": result, "ms": ms, "retrieved": retrieved, "trace": {
            "status": trace.get("status"), "mode": trace.get("mode"), "entities": trace.get("entities", {}),
            "tools_offered": trace.get("tools_offered", []), "docs_seen": trace.get("docs_seen", []),
            "tool_calls": trace.get("tool_calls", [])}})

    def log_message(self, fmt, *args):  # one short line per request
        sys.stderr.write("[app] %s %s\n" % (self.command, self.path))


def main():
    ap = argparse.ArgumentParser(description="Local chat page for the Atlas student support assistant")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()
    try:
        server = HTTPServer(("127.0.0.1", args.port), Handler)
    except OSError as e:
        sys.exit(f"Could not start on port {args.port} ({e}). Try: python app.py --port 8080")
    print(f"Chat page running at http://127.0.0.1:{args.port}  (Ctrl+C to stop)", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
