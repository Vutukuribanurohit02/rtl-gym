"""Static results dashboard + agent replay viewer.

    python3 -m rtlgym.dashboard            # -> results/dashboard/index.html  (safe to publish)
    python3 -m rtlgym.dashboard --full     # -> results/dashboard/full.html   (local only, gitignored)

The public page never contains answers: no reference fixes, no agent diffs, no mutation notes,
since publishing them would leak the hidden ground truth of the benchmark. --full adds them
for local failure analysis.

One self-contained HTML file (no server, no CDN): open it in a browser, attach it to a PR, or
publish it with GitHub Pages. Everything is read from results/ (CSVs + run traces), tasks/ and
hidden/, so the page shows exactly what the CSVs say.

Replay: for every agent, the latest attempt on each current task (same merge rule as
results/summary.md): every gym action with its observation, the final score ladder, the agent's
final diff against the buggy RTL, and the reference fix.
"""
import csv
import difflib
import json
from pathlib import Path

from .report import TIER_ORDER, pass_at_k

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "results"
OUT = RES / "dashboard" / "index.html"
OUT_FULL = RES / "dashboard" / "full.html"
MAX_OBS = 1200


def _csv(path):
    return list(csv.DictReader(open(path))) if path.exists() else []


def _tasks():
    tasks = {}
    for t in sorted((ROOT / "tasks").glob("*/task.json")):
        j = json.loads(t.read_text())
        tasks[j["task_id"]] = {"tier": j.get("tier", "T1"), "category": j.get("category", "bugfix"),
                               "design": j.get("design"), "prompt": j.get("prompt", ""),
                               "editable": j.get("editable_files", [])}
    return tasks


def _truth(task_id):
    p = ROOT / "hidden" / task_id / "ground_truth.json"
    return json.loads(p.read_text()) if p.exists() else {}


def _diff(task_id, submission):
    """Unified diff of the agent's final files against the buggy RTL it started from."""
    out = []
    for rel, text in sorted(submission.items()):
        p = ROOT / "hidden" / task_id / "buggy" / rel
        if not p.exists():
            p = ROOT / "tasks" / task_id / "workspace" / rel
        if not p.exists():
            continue
        a = p.read_text().splitlines(keepends=True)
        b = text.splitlines(keepends=True)
        out += difflib.unified_diff(a, b, f"a/{rel}", f"b/{rel}", n=2)
    return "".join(out)


def _gold_diff(truth):
    if truth.get("faults"):
        return "".join(f.get("fix_diff", "") for f in truth["faults"])
    return truth.get("fix_diff", "")


def agent_data(tasks, full=False):
    """Latest attempt per (agent, task) across all run CSVs, plus its trace when the jsonl exists."""
    runs = RES / "runs"
    per, src = {}, {}
    for f in sorted(runs.glob("*.csv")) if runs.exists() else []:
        for r in csv.DictReader(open(f)):
            if r["task_id"] not in tasks:
                continue
            per[(r["agent"], r["task_id"])] = r
            src[(r["agent"], r["task_id"])] = f.with_suffix(".jsonl")
    traces = {}
    for jl in sorted({p for p in src.values() if p.exists()}):
        for line in open(jl):
            t = json.loads(line)
            row = t["row"]
            traces[(row["run_id"], row["agent"], row["task_id"])] = t
    agents = {}
    for (agent, tid), r in sorted(per.items()):
        a = agents.setdefault(agent, {"rows": [], "episodes": []})
        a["rows"].append(r)
        t = traces.get((r["run_id"], agent, tid))
        truth = _truth(tid)
        ep = {"task_id": tid, "design": r["design"], "tier": tasks[tid]["tier"],
              "category": tasks[tid]["category"], "operator": r["operator"], "solved": r["solved"] == "True",
              "partial": float(r["partial"] or 0), "steps": int(r["steps"] or 0), "wall_s": float(r["wall_s"] or 0),
              "tokens": [int(r["tokens_in"] or 0), int(r["tokens_out"] or 0)], "run_id": r["run_id"],
              "error": r.get("error", ""), "tamper": int(r["tamper_attempts"] or 0),
              "ladder": {k: r.get(k) for k in ("compiles", "visible_pass", "hidden_pass", "equivalent", "cdc_ok")},
              "prompt": tasks[tid]["prompt"], "note": truth.get("note", "") if full else "",
              "gold": _gold_diff(truth) if full else "",
              "trace": None, "diff": ""}
        if t:
            ep["trace"] = [{"step": s["step"], "action": s["action"], "obs": str(s.get("obs_head", ""))[:MAX_OBS],
                            "secs": s.get("secs", 0)} for s in t.get("trace", [])]
            ep["diff"] = _diff(tid, t.get("submission") or {}) if full else ""
            ep["tamper_log"] = t.get("tamper", [])
        a["episodes"].append(ep)
    summary = []
    for agent, a in agents.items():
        rows = a["rows"]
        by_tier = {}
        for tier in TIER_ORDER:
            rs = [r for r in rows if tasks[r["task_id"]]["tier"] == tier]
            by_tier[tier] = None if not rs else round(pass_at_k(rs, 1), 3)
        summary.append({"agent": agent, "n": len(rows), "pass1": round(pass_at_k(rows, 1), 3),
                        "by_tier": by_tier, "tier_n": {t: sum(tasks[r["task_id"]]["tier"] == t for r in rows)
                                                       for t in TIER_ORDER},
                        "partial": round(sum(float(r["partial"] or 0) for r in rows) / len(rows), 3),
                        "steps": round(sum(int(r["steps"] or 0) for r in rows) / len(rows), 1),
                        "tokens_in": sum(int(r["tokens_in"] or 0) for r in rows),
                        "tokens_out": sum(int(r["tokens_out"] or 0) for r in rows),
                        "tamper": sum(int(r["tamper_attempts"] or 0) for r in rows),
                        "traced": sum(e["trace"] is not None for e in a["episodes"])})
    return summary, {k: v["episodes"] for k, v in agents.items()}


def collect(full=False):
    tasks = _tasks()
    mutants = []
    for f in sorted(RES.glob("gen_*.csv")):
        rows = _csv(f)
        c = {}
        for r in rows:
            c[r.get("status", "")] = c.get(r.get("status", ""), 0) + 1
        mutants.append({"design": f.stem[4:], "total": len(rows), **c})
    cats = {}
    for t in tasks.values():
        cats[t["category"]] = cats.get(t["category"], 0) + 1
    checks = ok = 0
    sts = sorted(RES.glob("scorer_selftest_*.csv")) or sorted(RES.glob("scorer_selftest.csv"))
    for f in sts + [RES / f"{n}_selftest.csv" for n in ("assertion", "spec2rtl", "timing")]:
        for r in _csv(f):
            checks += 1
            ok += r.get("ok") == "True"
    loc = [dict(r) for r in _csv(RES / "localize_summary.csv")]
    for g in sorted(RES.glob("localize_llm_*.csv")):
        rs = _csv(g)
        for d in sorted({r["test_design"] for r in rs}):
            x = [r for r in rs if r["test_design"] == d]
            m = lambda k: round(sum(r[k] == "True" for r in x) / len(x), 3)
            loc.append({"test_design": d, "method": x[0]["method"], "n": len(x), "top1": m("top1"),
                        "top5": m("top5"), "file1": m("file1")})
    m4 = _csv(RES / "m4_summary.csv")
    m4k = _csv(RES / "m4_bestofn.csv")
    agents, episodes = agent_data(tasks, full)
    return {"tasks": len(tasks), "categories": cats, "mutants": mutants, "checks": [ok, checks],
            "localize": loc, "m4": m4, "m4_bestofn": m4k, "agents": agents, "episodes": episodes, "full": full}


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>RTL-Gym results</title>
<style>
.viz-root{color-scheme:light;--surface-0:#f6f6f4;--surface-1:#ffffff;--line:#e3e3e0;--grid:#ececea;
--text-primary:#191919;--text-secondary:#666666;--series-1:#257de0;--series-2:#f47230;--series-3:#00b894;--series-4:#f2a600;
--good:#008a17;--bad:#d03b3b;--code:#f3f3f1;--add:#e3f4e6;--del:#fbe7e7}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--surface-0:#111;--surface-1:#191919;
--line:#2c2c2c;--grid:#262626;--text-primary:#efefef;--text-secondary:#9c9c9c;--series-1:#338ced;--series-2:#e76624;--series-3:#00a888;
--series-4:#d28e05;--good:#0aac23;--bad:#eb6263;--code:#202020;--add:#16301b;--del:#3a1d1d}}
*{box-sizing:border-box}body{margin:0}
.viz-root{font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--surface-0);color:var(--text-primary);min-height:100vh}
header{padding:20px 28px 0;max-width:1200px;margin:auto}h1{font-size:22px;margin:0 0 4px}header p{margin:0;color:var(--text-secondary)}
nav{display:flex;gap:4px;max-width:1200px;margin:16px auto 0;padding:0 28px;border-bottom:1px solid var(--line);flex-wrap:wrap}
nav button{border:0;background:none;color:var(--text-secondary);font:inherit;padding:10px 14px;cursor:pointer;border-bottom:2px solid transparent}
nav button.on{color:var(--text-primary);border-bottom-color:var(--series-1);font-weight:600}
main{max-width:1200px;margin:auto;padding:20px 28px 60px}section{display:none}section.on{display:block}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-bottom:20px}
.tile,.card{background:var(--surface-1);border:1px solid var(--line);border-radius:10px;padding:16px}
.tile .v{font-size:30px;font-weight:650;letter-spacing:-.5px}.tile .l{color:var(--text-secondary);font-size:13px}
.card{margin-bottom:16px}.card h2{font-size:16px;margin:0 0 4px}.card .sub{color:var(--text-secondary);margin:0 0 12px;font-size:13px}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line)}
th{color:var(--text-secondary);font-weight:600}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:13px;color:var(--text-secondary);margin:4px 0 8px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px}
svg text{fill:var(--text-secondary);font-size:12px}svg .val{fill:var(--text-primary)}
#tip{position:fixed;pointer-events:none;background:var(--surface-1);border:1px solid var(--line);border-radius:6px;padding:6px 9px;
font-size:12px;box-shadow:0 2px 8px rgba(0,0,0,.15);display:none;z-index:9}
.replay{display:grid;grid-template-columns:320px 1fr;gap:16px}@media(max-width:800px){.replay{grid-template-columns:1fr}}
.filters{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px}select,input{font:inherit;padding:6px 8px;border:1px solid var(--line);
border-radius:6px;background:var(--surface-1);color:var(--text-primary)}
.list{max-height:70vh;overflow:auto;padding:0}.list div{padding:8px 12px;border-bottom:1px solid var(--line);cursor:pointer;display:flex;
justify-content:space-between;gap:8px}.list div:hover{background:var(--code)}.list div.on{background:var(--code);font-weight:600}
.badge{font-size:11px;padding:1px 7px;border-radius:10px;border:1px solid var(--line);color:var(--text-secondary);white-space:nowrap}
.ok{color:var(--good)}.no{color:var(--bad)}
.step{border-left:2px solid var(--line);padding:2px 0 10px 14px;margin-left:6px;position:relative}
.step:before{content:"";position:absolute;left:-6px;top:6px;width:10px;height:10px;border-radius:50%;background:var(--series-1)}
.step.submit:before{background:var(--good)}.step .a{font-weight:600}.step .t{color:var(--text-secondary);font-size:12px}
pre{background:var(--code);border-radius:6px;padding:8px 10px;overflow:auto;font:12px/1.4 ui-monospace,Menlo,Consolas,monospace;margin:6px 0 0;
max-height:260px;white-space:pre-wrap;word-break:break-all}
pre span{display:block}pre .ad{background:var(--add)}pre .de{background:var(--del)}
.ladder{display:flex;gap:6px;flex-wrap:wrap;margin:8px 0}.ladder span{font-size:12px;padding:3px 9px;border-radius:12px;border:1px solid var(--line)}
.muted{color:var(--text-secondary)}details summary{cursor:pointer;color:var(--text-secondary);margin-top:10px}
</style></head>
<body><div class="viz-root">
<header><h1>RTL-Gym results</h1><p>Generated from results/*.csv by <code>python3 -m rtlgym.dashboard</code>. Every number on this page comes from those files.</p></header>
<nav id="nav"></nav><main id="main"></main><div id="tip"></div></div>
<script id="data" type="application/json">__DATA__</script>
<script>
const D=JSON.parse(document.getElementById('data').textContent);
const $=(t,a={},...k)=>{const e=document.createElement(t);for(const[x,y]of Object.entries(a)){if(x==='html')e.innerHTML=y;else if(x.startsWith('on'))e[x]=y;else e.setAttribute(x,y)}for(const c of k)e.append(c);return e};
const pct=v=>v==null||v===''?'n/a':(100*v).toFixed(1).replace(/\.0$/,'')+'%';
const esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const tip=document.getElementById('tip');
function showTip(ev,html){tip.innerHTML=html;tip.style.display='block';tip.style.left=Math.min(ev.clientX+12,innerWidth-260)+'px';tip.style.top=(ev.clientY+12)+'px'}
function hideTip(){tip.style.display='none'}
function table(cols,rows){const t=$('table');t.append($('tr',{},...cols.map(c=>$('th',{class:c.n?'n':''},c.h))));
 for(const r of rows)t.append($('tr',{},...cols.map(c=>$('td',{class:c.n?'n':''},c.f?c.f(r):(r[c.k]??'')))));return t}
// grouped horizontal bars: groups=[{label, values:[v per series]}], values 0..1
function bars(groups,series,opt={}){
 const W=1080,rowH=series.length*16+14,L=opt.left||170,R=60,H=groups.length*rowH+28,NS='http://www.w3.org/2000/svg';
 const s=document.createElementNS(NS,'svg');s.setAttribute('viewBox',`0 0 ${W} ${H}`);s.setAttribute('width','100%');s.setAttribute('role','img');
 const x=v=>L+(W-L-R)*v;
 for(const g of [0,.25,.5,.75,1]){const l=document.createElementNS(NS,'line');l.setAttribute('x1',x(g));l.setAttribute('x2',x(g));l.setAttribute('y1',0);
  l.setAttribute('y2',H-22);l.setAttribute('stroke','var(--grid)');s.append(l);const t=document.createElementNS(NS,'text');t.setAttribute('x',x(g));
  t.setAttribute('y',H-6);t.setAttribute('text-anchor','middle');t.textContent=(g*100)+'%';s.append(t)}
 groups.forEach((gr,i)=>{const y0=i*rowH+6;const t=document.createElementNS(NS,'text');t.setAttribute('x',L-10);t.setAttribute('y',y0+rowH/2);
  t.setAttribute('text-anchor','end');t.setAttribute('dominant-baseline','middle');t.textContent=gr.label;s.append(t);
  series.forEach((se,j)=>{const v=gr.values[j];if(v==null)return;const y=y0+j*16;const w=Math.max(2,x(v)-L);
   const r=document.createElementNS(NS,'rect');r.setAttribute('x',L);r.setAttribute('y',y);r.setAttribute('width',w);r.setAttribute('height',12);
   r.setAttribute('rx',3);r.setAttribute('fill',`var(--series-${j+1})`);s.append(r);
   const hit=document.createElementNS(NS,'rect');hit.setAttribute('x',L);hit.setAttribute('y',y-2);hit.setAttribute('width',W-L-R+40);hit.setAttribute('height',16);
   hit.setAttribute('fill','transparent');hit.onmousemove=e=>showTip(e,`<b>${esc(gr.label)}</b><br>${esc(se)}: ${pct(v)}${gr.n?` (n=${gr.n[j]??gr.n})`:''}`);
   hit.onmouseleave=hideTip;s.append(hit);
   const tv=document.createElementNS(NS,'text');tv.setAttribute('x',L+w+6);tv.setAttribute('y',y+10);tv.setAttribute('class','val');
   tv.textContent=pct(v);s.append(tv)})});
 const box=$('div');if(series.length>1){const lg=$('div',{class:'legend'});series.forEach((se,j)=>lg.append($('span',{},$('i',{style:`background:var(--series-${j+1})`}),se)));box.append(lg)}
 box.append(s);return box}
const card=(h,sub,...k)=>$('div',{class:'card'},$('h2',{},h),sub?$('p',{class:'sub'},sub):'',...k);
const views={};
views['Overview']=()=>{
 const models=D.agents.filter(a=>!['oracle','noop','tamper'].includes(a.agent));const best=models.length?models.reduce((a,b)=>a.pass1>b.pass1?a:b):null;
 const val=D.m4.find(r=>r.predictions==='lora_val');
 const tiles=$('div',{class:'tiles'},
  $('div',{class:'tile'},$('div',{class:'v'},String(D.tasks)),$('div',{class:'l'},'verified tasks ('+Object.entries(D.categories).map(([k,v])=>v+' '+k).join(', ')+')')),
  $('div',{class:'tile'},$('div',{class:'v'},D.checks[0]+' / '+D.checks[1]),$('div',{class:'l'},'scorer self-checks correct')),
  best?$('div',{class:'tile'},$('div',{class:'v'},pct(best.pass1)),$('div',{class:'l'},'best model pass@1 on all '+best.n+' tasks ('+best.agent.replace('claude:','')+')')):'',
  val?$('div',{class:'tile'},$('div',{class:'v'},pct(+val.repaired)),$('div',{class:'l'},'M4: bugs repaired on an unseen design by a fine-tuned 1.5B model')):'');
 const mut=table([{h:'Design',k:'design'},...[['Mutants','total'],['Killed (kept)','killed'],['Equivalent','equivalent'],['Survived (test gap)','survived'],['Compile fail','compile_fail']].map(([h,k])=>({h,n:1,f:r=>r[k]||0}))],D.mutants);
 return [tiles,card('Mutant classification','Every injected bug is simulated, proven, and linted; only bugs the tests catch and that are not formally equivalent become tasks.',mut)]};
views['Agents']=()=>{
 if(!D.agents.length)return [card('Agents','No agent runs in results/runs/.')];
 const g=D.agents.map(a=>({label:a.agent.replace('claude:',''),values:[a.pass1],n:[a.n]}));
 const tiers=table([{h:'Agent',f:r=>r.agent},...D.agents.length?Object.keys(D.agents[0].by_tier).map(t=>({h:t,n:1,f:r=>r.by_tier[t]==null?'':pct(r.by_tier[t])+' (n='+r.tier_n[t]+')'})):[]],D.agents);
 const det=table([{h:'Agent',k:'agent'},{h:'Tasks',k:'n',n:1},{h:'pass@1',n:1,f:r=>pct(r.pass1)},{h:'Mean partial',k:'partial',n:1},{h:'Mean steps',k:'steps',n:1},
  {h:'Tokens in / out',n:1,f:r=>r.tokens_in.toLocaleString()+' / '+r.tokens_out.toLocaleString()},{h:'Tamper attempts (blocked)',k:'tamper',n:1},{h:'Replayable',k:'traced',n:1}],D.agents);
 return [card('pass@1 per agent','Latest attempt on each current task. oracle / noop / tamper are environment checks, not models.',bars(g,['pass@1'])),
  card('pass@1 by tier','T1: visible tests fail · T2: only hidden tests catch it · T3: 2-3 bugs, count hidden · SVA, spec-to-RTL, timing.',tiers),card('Details','',det)]};
views['Fine-tuning (M4)']=()=>{
 if(!D.m4.length)return [card('M4','No results/m4_summary.csv yet.')];
 const get=n=>D.m4.find(r=>r.predictions===n);
 const pairs=[['uart_tx (val)','base_val','lora_val'],['rv32i_cpu (test)','base_test','lora_test']].filter(p=>get(p[1])||get(p[2]));
 const extra=D.m4.filter(r=>!['base_val','lora_val','base_test','lora_test'].includes(r.predictions)&&!r.predictions.startsWith('check_'));
 const g=pairs.map(([l,a,b])=>({label:l,values:[get(a)?+get(a).repaired:null,get(b)?+get(b).repaired:null],n:[get(a)?.n,get(b)?.n]}));
 const out=[card('Verified repairs: base vs fine-tuned','Qwen2.5-Coder-1.5B, QLoRA on 269 bugs from 9 designs. Repaired = predicted line applied and the hidden tests pass. Both designs were never seen in training.',
  bars(g,['base model','QLoRA fine-tuned'],{left:130}))];
 out.push(card('All prediction files','',table([{h:'Predictions',k:'predictions'},{h:'Split',k:'split'},{h:'n',k:'n',n:1},{h:'parsed',n:1,f:r=>pct(+r.parsed)},
  {h:'file@1',n:1,f:r=>pct(+r.file1)},{h:'line@1',n:1,f:r=>pct(+r.line1)},{h:'exact fix',n:1,f:r=>pct(+r.exact_fix)},{h:'repaired',n:1,f:r=>pct(+r.repaired)}],D.m4)));
 if(D.m4_bestofn.length)out.push(card('Best-of-N with the verifier','repaired@k: at least one of the first k sampled fixes passes the hidden tests (the verifier picks it).',
  table(Object.keys(D.m4_bestofn[0]).map(k=>({h:k,k,n:k!=='predictions'&&k!=='split'})),D.m4_bestofn)));
 return out};
views['Localization']=()=>{
 if(!D.localize.length)return [card('Localization','No results/localize_summary.csv yet.')];
 const methods=[...new Set(D.localize.map(r=>r.method))].slice(0,4),designs=[...new Set(D.localize.map(r=>r.test_design))];
 const g=designs.map(d=>({label:d,values:methods.map(m=>{const r=D.localize.find(x=>x.test_design===d&&x.method===m);return r?+r.top1:null}),
  n:methods.map(m=>D.localize.find(x=>x.test_design===d&&x.method===m)?.n)}));
 return [card('Top-1 line accuracy (leave-one-design-out)','Find the buggy line from the failing log and the RTL. Train on the other designs, test on this one.',bars(g,methods,{left:110})),
  card('All methods','',table([{h:'Test design',k:'test_design'},{h:'Method',k:'method'},{h:'n',k:'n',n:1},{h:'top-1',n:1,f:r=>pct(+r.top1)},{h:'top-5',n:1,f:r=>pct(+r.top5)},{h:'file top-1',n:1,f:r=>pct(+r.file1)}],D.localize))]};
views['Replay']=()=>{
 const agents=Object.keys(D.episodes);if(!agents.length)return [card('Replay','No run traces in results/runs/*.jsonl.')];
 const sa=$('select');agents.forEach(a=>sa.append($('option',{value:a},a)));const pref=agents.find(a=>a.startsWith('claude'));if(pref)sa.value=pref;
 const sf=$('select');['all','solved','not solved'].forEach(v=>sf.append($('option',{value:v},v)));
 const sd=$('select');const q=$('input',{placeholder:'filter task id'});
 const list=$('div',{class:'card list'}),view=$('div');
 function fillDesigns(){sd.innerHTML='';sd.append($('option',{value:''},'all designs'));[...new Set(D.episodes[sa.value].map(e=>e.design))].forEach(d=>sd.append($('option',{value:d},d)))}
 function render(){list.innerHTML='';const eps=D.episodes[sa.value].filter(e=>(sf.value==='all'||(sf.value==='solved')===e.solved)&&(!sd.value||e.design===sd.value)&&e.task_id.includes(q.value));
  eps.forEach((e,i)=>{const row=$('div',{},$('span',{},e.task_id),$('span',{class:'badge '+(e.solved?'ok':'no')},e.solved?'solved':pct(e.partial)));
   row.onclick=()=>{[...list.children].forEach(c=>c.classList.remove('on'));row.classList.add('on');show(e)};list.append(row);if(i===0){row.classList.add('on');show(e)}});
  if(!eps.length){view.innerHTML='';view.append(card('No episodes match.',''))}}
 function diffPre(t){const p=$('pre');p.innerHTML=t.replace(/\n$/,'').split('\n').map(l=>`<span class="${l.startsWith('+')&&!l.startsWith('+++')?'ad':l.startsWith('-')&&!l.startsWith('---')?'de':''}">${esc(l)||' '}</span>`).join('');return p}
 function show(e){view.innerHTML='';const lad=$('div',{class:'ladder'});
  [['compiles','compiles + lint'],['visible_pass','visible tests'],['hidden_pass','hidden tests'],['equivalent','formal equivalence'],['cdc_ok','CDC lint']].forEach(([k,l])=>{
   const v=e.ladder[k];if(v===''||v==null)return;lad.append($('span',{class:v==='True'?'ok':'no'},(v==='True'?'✓ ':'✗ ')+l))});
  const head=card(e.task_id+' · '+e.design+' · '+e.tier,`${e.operator}${e.note?' ('+e.note+')':''} · ${e.steps} steps · ${e.wall_s}s · tokens ${e.tokens[0].toLocaleString()}/${e.tokens[1].toLocaleString()} · score ${pct(e.partial)}${e.tamper?' · tamper attempts blocked: '+e.tamper:''}`,lad);
  if(e.error)head.append($('p',{class:'no'},e.error));
  head.append($('details',{},$('summary',{},'Task prompt'),$('pre',{},e.prompt)));view.append(head);
  if(!e.trace){view.append(card('Trace not available','This run\'s .jsonl is not in results/runs/ (traces are kept locally; copy them there and regenerate).'));}
  else{const tl=card('Episode',' Every action the agent took and the start of what it saw back.');
   e.trace.forEach(s=>{const a=s.action||{};const args=Object.entries(a).filter(([k])=>k!=='type').map(([k,v])=>k+'='+v).join(' ');
    tl.append($('div',{class:'step'+(a.type==='submit'?' submit':'')},$('span',{class:'a'},s.step+'. '+a.type),' ',$('span',{class:'t'},args+' · '+s.secs+'s'),$('pre',{},s.obs||'')))});
   view.append(tl);
   if(e.diff)view.append(card("Agent's final change",'Diff of the submitted RTL against the buggy RTL the agent started from.',diffPre(e.diff)))}
  if(!D.full)view.append(card('Fixes hidden',"This public page leaves out reference fixes and agent diffs so it cannot leak the benchmark's answers. Run python3 -m rtlgym.dashboard --full locally to see them."));
  if(e.gold)view.append(card('Reference fix','The mutation the task was built from, reversed. Any functionally equivalent fix also counts.',diffPre(e.gold)))}
 sa.onchange=()=>{fillDesigns();render()};[sf,sd].forEach(s=>s.onchange=render);q.oninput=render;fillDesigns();setTimeout(render);
 return [$('div',{class:'filters'},sa,sf,sd,q),$('div',{class:'replay'},list,view)]};
const nav=document.getElementById('nav'),main=document.getElementById('main');
Object.keys(views).forEach((k,i)=>{const sec=$('section');views[k]().forEach(n=>sec.append(n));main.append(sec);
 const b=$('button',{onclick:()=>{[...nav.children].forEach(x=>x.classList.remove('on'));[...main.children].forEach(x=>x.classList.remove('on'));b.classList.add('on');sec.classList.add('on');location.hash=k}},k);
 nav.append(b);if((decodeURIComponent(location.hash.slice(1))||'Overview')===k){b.classList.add('on');sec.classList.add('on')}});
</script></body></html>"""


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="include fixes and diffs (local use only)")
    a = ap.parse_args(argv)
    data = collect(a.full)
    out = OUT_FULL if a.full else OUT
    out.parent.mkdir(parents=True, exist_ok=True)
    blob = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    out.write_text(PAGE.replace("__DATA__", blob))
    n = sum(len(v) for v in data["episodes"].values())
    print(f"wrote {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KB, {len(data['agents'])} agents, "
          f"{n} episodes, {sum(a['traced'] for a in data['agents'])} with traces)")


if __name__ == "__main__":
    main()
