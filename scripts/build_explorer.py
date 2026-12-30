"""Build an offline reader from the checked-in synthetic experiment reports."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def contrast():
    report = load("reports/pairs.json")
    source = (ROOT / "evaluation/frozen_pairs.json").read_text(encoding="utf-8")
    if hashlib.sha256(source.encode()).hexdigest() != report["files"]["frozen_pairs.json"]:
        raise ValueError("Contrast report and frozen data have different fingerprints")
    methods = ("hybrid", "clause")
    pairs = json.loads(source)
    if len(pairs) != report["pair_count"] or len(pairs) != len(report["cases"]):
        raise ValueError("Missing contrast pairs")
    for p, record in zip(pairs, report["cases"]):
        if any(p[k] != record[k] for k in ("id", "group")):
            raise ValueError("Unexpected case order")
        for side in ("a", "b"):
            row = record[side]
            if p[side] != dict(row["expected"], text=row["text"]):
                raise ValueError(f"Unexpected contrast labels for {p['id']}")
            for method in methods:
                p[side][method] = row["predictions"][method]
        hits = [all(record[s]["expected"] == p[s][m] for s in ("a", "b")) for m in methods]
        p["outcome"] = ("both" if hits[0] else "fixed") if hits[1] else ("broken" if hits[0] else "neither")
    for key in ("fixed", "broken"):
        if [p["id"] for p in pairs if p["outcome"] == key] != report["transitions"]["hybrid"][key]:
            raise ValueError("Transition counts do not match")
    return dict(rows=pairs, scores={k: report["methods"][k] for k in methods})


def collect():
    journal = load("reports/journal_replay.json")
    routing = load("reports/companion.json")
    policy = load("reports/policy_stream.json")
    cases = load("evaluation/companion_cases.json")
    columns = routing["decision_columns"]
    for mode in routing["modes"].values():
        decisions = mode["decisions"]
        if set(decisions) != {c["id"] for c in cases}:
            raise ValueError("Case IDs differ across runs")
        for key, values in decisions.items():
            if len(columns) != len(values):
                raise ValueError(key)
            decisions[key] = dict(zip(columns, values))
        n = sum(all(c[k] == decisions[c["id"]][k] for k in ("scene", "override", "suppress")) for c in cases)
        if n != mode["routing"]["joint"]["count"]:
            raise ValueError("Unexpected joint routing count")
    if len(journal["events"]) != 31 or len(cases) != 84 or len(journal["checks"]) != 17:
        raise ValueError("Review the narrative for the new experiment version")
    transport = load("reports/transport_final.json")
    calendar = dict(cases=load("evaluation/quiet_acceptance.json"), score=load("reports/acceptance.json"),
                    old=load("reports/acceptance_v1.json")["observed"])
    return dict(journal=journal, calendar=calendar, modes={k: v["decisions"] for k, v in routing["modes"].items()},
                cases=cases, streams=policy["conditions"], pairs=contrast(),
                transport={k: transport[k] for k in ("summary", "config", "environment")})


PAGE = r"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'">
<title>流萤 · 跨会话实验记录</title>
<style>
:root{--ink:#172e35;--t:#11695e;--line:#dadfd9;--mut:#546969;--yellow:#efbd69;--fail:#9a3d25;--wash:#edf4f0}
*{box-sizing:border-box}body{margin:0;background:#f6f7f3;color:var(--ink);font:15px/1.68 system-ui,"Microsoft YaHei",sans-serif}
header{background:radial-gradient(ellipse at 80% -80%,#277063,transparent 75%),#112d36;color:white}
.wrap{max-width:1180px;padding:0 32px;margin:auto}header .wrap{padding-top:25px}
.eyebrow{font:600 12px/1.6 monospace;letter-spacing:2.5px;color:#a3dfcb}
h1{margin:9px 0 4px;font:600 clamp(24px,3vw,36px)/1.4 Georgia,SimSun,serif;letter-spacing:1px}
p{margin:6px 0}header p{color:#cbdedb;font-size:14px}
nav{display:flex;gap:0 32px;flex-wrap:wrap;margin-top:20px}button,input,select{font:inherit;cursor:pointer;color:inherit;accent-color:var(--t)}
button,input:not([type=range]),select{background:white;border:1px solid #c9d7d1;padding:7px 13px;border-radius:8px}
button:hover,button[aria-pressed=true]{color:var(--t);background:#e7f3ed;border-color:#79b79d}
button:disabled{opacity:.5;cursor:default}
nav button,nav button:hover,nav button[aria-pressed=true]{background:transparent;border:0;border-radius:0;border-bottom:3px solid transparent;color:#cee4df;padding:8px 0;white-space:nowrap}
nav button[aria-pressed=true]{border-bottom-color:var(--yellow);color:white}
section{margin:26px 0}section[hidden]{display:none}
.grid{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(300px,1fr);gap:18px;align-items:start}
.box{padding:22px 24px;background:#fff;border-radius:14px;border:1px solid var(--line);margin-bottom:16px;min-width:0}
h2,h3{margin:0;font-size:19px;letter-spacing:.3px}h3{font-size:16px}
small,.muted,footer{font-size:13px;color:var(--mut)}
.row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.split{justify-content:space-between}
#play{background:var(--t);color:white;border-color:var(--t)}
#seek{width:100%;margin:20px 0 12px}.mono,#step{font:600 13px/1.6 monospace;letter-spacing:.5px}
#events{display:grid;grid-template-columns:repeat(auto-fit,minmax(94px,1fr));gap:6px}
#events button{padding:6px 4px;font-size:13px;text-align:center}
#events button[aria-pressed=true],#conditions button[aria-pressed=true]{color:white;background:var(--t)}
.response{padding:20px;border-radius:10px;background:var(--wash);font-size:17px;white-space:pre-line;margin:17px 0}
.t{color:var(--t)}.bad{color:var(--fail)}.check{padding:7px 0;border-top:1px solid var(--line)}
.chip{font-size:13px;background:#eaf2ec;color:#166658;padding:3px 9px;border-radius:6px}
.checks{max-height:265px;overflow:auto;margin-top:12px}
.checks button{display:block;width:100%;border:0;border-radius:5px;text-align:left;padding:7px;font-size:14px}
.slab{margin-top:16px}.slab .split{padding:8px 0;border-bottom:1px solid #e9eeea}
.scroll{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;text-align:left;margin:13px 0}
td,th{padding:11px 10px;border-bottom:1px solid var(--line);font-variant-numeric:tabular-nums}
th{color:var(--mut);font-size:13px}tbody tr:hover{background:#f1f6f4}
.bar{width:38%;min-width:116px}.track{background:#e8eeea;border-radius:5px;overflow:hidden}.track i{display:block;background:#84b4ad;height:11px}
strong{color:var(--t)}.highlight{background:var(--wash);font-weight:600}.highlight .track i{background:var(--t)}
#conditions{margin:16px 0}#filters{margin:16px 0}.entry{padding:15px 0;border-top:1px solid var(--line)}
.entry b{font-size:16px;font-weight:600}.entry div{display:flex;gap:7px 18px;flex-wrap:wrap;margin-top:5px;font-size:14px}
.entry .bad{background:#fff1e8;padding:0 4px;border-radius:4px}.entry .mono{color:var(--mut);margin-right:12px}
footer{margin:20px 0 36px}
.pair-tools{margin:17px 0 8px}.pair-tools>*{max-width:100%}
.ab{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px;margin-top:16px}
.ab table{font-size:14px;white-space:normal}.ab td,.ab th{padding:8px 5px}
.ab .bad{background:#fff1e8}.ab p{font-size:17px}.ab .mono{margin-right:7px}
.metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:18px 0}
.metrics div{background:var(--wash);padding:12px 16px;border-radius:9px}
.metrics b{display:block;font-size:20px;font-variant-numeric:tabular-nums}
#groups{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
#groups button{padding:7px;font-size:14px}
#groups b{display:block;font:600 14px/1.6 monospace}
#scenarios{margin:16px 0}
#pair-select{min-width:132px}
@media(max-width:720px){#groups,.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.ab{display:block}.metrics div{padding:10px}.metrics b{font-size:17px}}
@media(max-width:800px){.grid{display:block}.wrap{padding:0 15px}.box{padding:16px}nav{justify-content:space-between;gap:5px;font-size:14px}.row button{font-size:14px}#events{grid-template-columns:repeat(auto-fit,minmax(85px,1fr))}#filters>*{max-width:100%}}
</style>
<header><div class="wrap"><div class="eyebrow">✦　FIREFLY　 /　 OFFLINE LAB</div>
<h1>流萤怎样记住一次纠正？</h1>
<p>约定手账 · 合成场景与离线规则回放。未调用生成模型，结果不代表真人偏好、留存或微调收益。</p>
<nav><button data-pane="story">01　约定回放</button><button data-pane="stream">02　反馈实验</button><button data-pane="case">03　逐题复核</button><button data-pane="pairs">04　成对盲测</button><button data-pane="transport">05　请求重试</button><button data-pane="calendar">06　跨日验收</button></nav>
</div></header>
<main class="wrap">
<section id="story"><div class="grid">
<div><div class="box">
<div class="row split"><span class="mono t" id="step"></span><div class="row"><button id="prev">上一步</button><button id="play">播放</button><button id="next">下一步</button></div></div>
<input id="seek" aria-label="事件序号" type="range" min="1" max="31">
<div id="moment" aria-live="polite"></div></div>
<div class="box"><h3>选择一个事件</h3><p class="muted">可从第 11 步开始，对比两次纠正、第 19 步的采纳与第 25 步的临时要求。</p><div id="events"></div></div></div>
<aside><div class="box" id="snapshot"></div>
<div class="box"><h3 id="score"></h3><p class="muted">点击检查项定位事件。显示的是整段脚本的结果。</p><div class="checks" id="checks"></div></div></aside>
</div></section>
<section id="stream" hidden><div class="box"><h2>同样的误按次数，为什么结果会反过来？</h2>
<p>固定 27 种偏好组合、21 次会话与 3 种已知情境，每组 1,701 次决策。每轮先预测，再给反馈。模拟用户接受所有达标候选。</p>
<div id="conditions" class="row"></div><p id="explain"></p>
<div class="scroll"><table><thead><tr><th>处理方法</th><th>命中次数</th><th class="bar">命中比例</th><th>前两次会话</th><th>错误调整 / 全部调整</th></tr></thead><tbody id="bars"></tbody></table></div>
<div id="difference"></div>
<p class="muted">一次设置组预先知道三个情境的初始偏好。全局最近票能同时改多项，分母为改变的情境项数。候选要求最近最多八段有票会话中，至少两段且四分之三支持，并通过回放保护检查。</p>
</div><div class="box"><h3>五种条件下的命中次数</h3><div class="scroll"><table id="matrix"></table></div>
<p>两种误按的次数相同，间隔和发生阶段同时变化。候选机制能抵抗此处分散的错票，也可能固化早期误按。明确改变长期偏好时，应允许用户立即手动调整。</p></div></section>
<section id="case" hidden><div class="box"><h2>84 条旧题，逐条核对首版路由</h2>
<p>这批合成题已经用于新版调试。此处保留首版结果，新版独立评测见「04 成对盲测」。训练短句 288 条。情境偏好预设为受挫倾听、计划给一步、日常倾听。</p>
<div class="row" id="filters"><select aria-label="路由方法" id="method"><option value="hybrid">混合路由</option><option value="rules">仅规则</option><option value="knn">仅近邻</option></select>
<select id="filter" aria-label="错误类型"><option value="joint">任一决策错误</option><option value="all">所有题目</option><option value="scene">情境错误</option><option value="override">当轮要求错误</option><option value="miss">应安静却放行</option><option value="extra">可提却抑制</option><option value="style">分情境风格错误</option></select>
<input id="query" type="search" aria-label="搜索题目" placeholder="按题号、关键词查找"></div>
<div id="counts"></div><p class="muted">各字段显示「标注 → 预测」，一致时只显示一个值。风格只看分情境策略，独立于三项路由判分。产品仍有默认免打扰与问候白名单。</p><div id="items"></div>
</div></section>
<section id="pairs" hidden>
<div class="box"><h2>关键词相近，用户的要求还一样吗？</h2>
<p>同一题有 A、B 两种说法。对每句独立判断情境、当轮要求和是否抑制跟进，六项都对才算一对。下面从旧混合路由对比到新版分句路由。</p>
<div class="metrics" id="pair-score"></div>
<div id="groups" aria-label="按题型查看"></div>
<p class="muted">每组 8 对。点击题型只看该组，再点一次返回全部。由独立代理编写并在计分前冻结的合成题，未经真人复标。漏抑制表示文本判定放行，实际回访还需授权和问候等条件。</p></div>
<div class="box">
<div class="row split"><h3 id="pair-title">逐对核验</h3><span class="mono" id="pair-count"></span></div>
<div class="row pair-tools">
<select id="outcome" aria-label="按整对结果筛选"></select>
<select id="pair-select" aria-label="选择题对"></select>
<button id="pair-prev">上一对</button><button id="pair-next">下一对</button>
<button id="pair-reset">重置筛选</button></div>
<div id="pair-view" aria-live="polite"></div>
</div></section>
<section id="transport" hidden>
<div class="box"><h2>重试时，用户会收到几次成功响应？</h2>
<p id="bench-meta"></p>
<div class="row" id="scenarios"></div>
<p id="bench-story"></p><div class="metrics" id="bench-metrics"></div>
<div class="scroll"><table><thead><tr><th>重试路径</th><th>200 / 409</th><th>生成调用 / 提交</th><th>每次提交调用数</th><th>P50</th><th>P95</th><th>成功响应 P95</th></tr></thead><tbody id="bench-table"></tbody></table></div>
<p id="bench-note"></p>
<p class="muted">P50 和 P95 按收到响应的全部 POST 计算，单位为毫秒，含 409 冲突。成功响应只看 200，前后样本构成可能不同。断连组只计重发时延，调用数与提交数含首次请求。</p>
</div>
<div class="box"><h3>怎样理解这笔代价</h3>
<p>版本检查能挡住重复写入，多个请求仍可能同时开始生成。用同一请求 ID 重试时，有效租约内只有持有者生成，其他请求等待结果。等待、占位和写收据都需要时间。</p>
<p>测试只观察本地状态和替身调用。进程崩溃或租约过期后可能再次调用外部模型，无法由此推断线上计费、吞吐量或真人体验。</p></div></section>
<section id="calendar" hidden>
<div class="box"><h2>相同的一声「我回来啦」，哪天应该问起约定？</h2>
<p>初始已授权跟进，手账中有一条到期约定。每句话后复制四份状态，分别在四个时点回来打招呼。下表核对实际回复和决策记录。两句话、八次回访全部正确才算一对通过。</p>
<div id="cal-summary" class="metrics"></div>
<div class="row"><select id="cal-case" aria-label="跨日题对"></select><button id="cal-next">下一对</button><button id="cal-fail">下一处错误</button></div>
<div id="cal-output" aria-live="polite"></div>
<p class="muted">独立编写的第三组合成验收题。首版指约定手账的首个可运行版本。每个时点独立观察，192 个时点不能视作 192 名用户。当前版本仍会遗漏压缩时间范围，重要日期建议手动指定。</p></div></section>
<footer>流萤 · 约定手账　 /　 仅包含公开项目的合成样本和实验快照。切换与回放不会写入手账。</footer>
</main>
<script type="application/json" id="payload">__PAYLOAD__</script>
<script>
'use strict';
const $=id=>document.getElementById(id), data=JSON.parse($('payload').textContent);
const esc=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const labels={stress:'受挫',plan:'推进计划',chat:'日常',step:'给一小步',listen:'只倾听',ask:'先问意愿',true:'抑制',false:'放行',null:'无要求',open:'进行中',cancelled:'已取消',done:'已完成'};
const nameOf=x=>labels[x]??esc(x);
const verbs={chat:'对话',confirm:'确认',reschedule:'改期',quiet:'免打扰',new_session:'新会话',create:'新约定',cancel:'取消',feedback:'反馈',adopt:'采纳',done:'完成',rollback:'回退',erase:'清空'};
const {events,checks,passed,total}=data.journal;
let pos=1,timer=null;
function stop(){clearInterval(timer);timer=null;$('play').textContent='播放'}
function jump(n){stop();show(n)}
const pad=n=>String(n).padStart(2,'0');
function verdict(c){return '<span class="'+(c.pass?'t':'bad')+'">'+(c.pass?'✓ ':'× ')+esc(c.check)+'</span>'}
function show(n){
 pos=n;const e=events[n-1],a=e.input, c=e.proposals?.[0],trace=e.answer?.trace;
 $('seek').value=n;$('prev').disabled=n===1;$('next').disabled=n===events.length;
 $('step').textContent=pad(n)+' / '+events.length+'　'+e.day+' · 会话 '+e.session;
 const headline={confirm:'确认约定后记入手账',reschedule:'改期至 '+a.due,quiet:'关闭免打扰，允许回访问候',new_session:'开启新会话，检查保留的状态',create:'新增「'+a.title+'」',cancel:'取消「读一页论文」',feedback:'期望下次'+nameOf(a.style),adopt:'采纳受挫情境的新偏好',done:'确认完成「练自我介绍」',rollback:'回退上一次偏好调整',erase:'清除此用户的本地记录'};
 $('moment').innerHTML='<h2>'+esc(a.text||headline[a.kind])+'</h2>'+
 (e.answer?'<div class="response">'+esc(e.answer.content)+'</div>':'')+
 (trace?'<p class="muted">'+nameOf(trace.scene)+'　·　'+nameOf(trace.style)+'　·　'+esc(trace.reason)+'</p>':'')+
 (c?'<div class="response">'+nameOf(c.old)+' → '+nameOf(c.style)+'　'+c.votes+'/'+c.sessions+' 票<br><small>同批反馈回放命中 '+c.before+' → '+c.after+'，共 '+c.total+' 条。'+esc(c.reason)+'</small></div>':'')+
 checks.filter(v=>v.after_event===n).map(v=>'<div class="check">'+verdict(v)+'</div>').join('');
 $('snapshot').innerHTML='<div class="row split"><h3>执行后的手账</h3><span class="chip">'+(e.quiet?'免打扰':'允许回访')+'</span></div>'+
 (e.tasks.map(t=>'<p><b>'+esc(t.title)+'</b> · '+nameOf(t.status)+'<br><small>'+esc(t.due)+(t.reward?'　完成奖励 · '+esc(t.reward):'')+'</small></p>').join('')||'<p class="muted">暂无已确认约定</p>')+
 '<div class="slab"><h3>相处方式 · v'+e.version+'</h3>'+Object.entries(e.policy).map(([k,v])=>'<div class="row split">'+nameOf(k)+'<strong>'+nameOf(v)+'</strong></div>').join('')+'</div>';
 document.querySelectorAll('[data-go]').forEach(b=>b.setAttribute('aria-pressed',Number(b.dataset.go)===n));
 if(n===events.length)stop()
}
$('events').innerHTML=events.map((e,i)=>'<button data-go="'+(i+1)+'">'+pad(i+1)+' '+verbs[e.input.kind]+'</button>').join('');
$('checks').innerHTML=checks.map(c=>'<button data-go="'+c.after_event+'">'+pad(c.after_event)+'　'+verdict(c)+'</button>').join('');
$('score').textContent='验收通过　'+passed+' / '+total;
document.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>jump(Number(b.dataset.go)));
$('prev').onclick=()=>jump(pos-1);$('next').onclick=()=>jump(pos+1);
$('seek').oninput=e=>jump(Number(e.target.value));
$('play').onclick=()=>{if(timer)return stop();if(pos===events.length)show(1);$('play').textContent='暂停';timer=setInterval(()=>show(pos+1),2400)};
function switchTo(id){stop();document.querySelectorAll('section').forEach(x=>x.hidden=x.id!==id);document.querySelectorAll('[data-pane]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.pane===id))}
document.querySelectorAll('[data-pane]').forEach(b=>b.onclick=()=>switchTo(b.dataset.pane));
const methods={default:'静态默认',global_last:'全局最近票',scene_last:'同情境最近票',gated:'候选门槛',setup_once:'一次设置'};
const conditions={stable:['稳定偏好','每次都反馈真实偏好。'],isolated:['分散误按','第 6 至 8 次和第 14 至 16 次会话，每个情境各误按一次，共 162 张错票。'],burst:['连续误按','所有情境都在首两次会话按错，共 162 张错票。'],drift:['持续改变','第 11、12、13 次会话分别改变受挫、推进和日常偏好，此后每次反馈。'],sparse_drift:['低频反馈','同样改变偏好，但从第 2 次会话起每隔三次才反馈。']};
$('conditions').innerHTML=Object.entries(conditions).map(([k,v])=>'<button data-cond="'+k+'">'+v[0]+'</button>').join('');
document.querySelectorAll('[data-cond]').forEach(b=>b.onclick=()=>experiment(b.dataset.cond));
function experiment(id){
 const {metrics:m,totals:t}=data.streams[id];
 document.querySelectorAll('[data-cond]').forEach(b=>b.setAttribute('aria-pressed',id===b.dataset.cond));
 $('explain').textContent=conditions[id][1];
 $('bars').innerHTML=Object.entries(methods).map(([k,title])=>{const x=m[k];
 return '<tr class="'+(k==='gated'?'highlight':'')+'"><td>'+title+'</td><td>'+x.hits+' / '+t.turns+'</td><td><div class="track"><i style="width:'+x.hit_rate*100+'%"></i></div></td><td>'+x.cold_hits+' / '+t.cold_turns+'</td><td>'+(x.cell_updates?x.wrong_updates+' / '+x.cell_updates:'无调整')+'</td></tr>'}).join('');
 const diff=m.gated.hits-m.scene_last.hits;
 $('difference').innerHTML='<b class="'+(diff<0?'bad':'t')+'">候选门槛比同情境最近票'+(diff<0?'少':'多')+'命中 '+Math.abs(diff)+' 次。</b>';
 $('matrix').innerHTML='<thead><tr><th>反馈条件</th>'+Object.values(methods).map(s=>'<th>'+s+'</th>').join('')+'</tr></thead><tbody>'+Object.entries(conditions).map(([k,v])=>'<tr class="'+(k===id?'highlight':'')+'"><td>'+v[0]+'</td>'+Object.keys(methods).map(h=>'<td>'+data.streams[k].metrics[h].hits+'</td>').join('')+'</tr>').join('')+'</tbody>'
}
function audit(){
 let n=0,matches=0,html='';const decisions=data.modes[$('method').value], q=$('query').value.trim().toLowerCase();
 for(const c of data.cases){
  const d=decisions[c.id], scene=c.scene!==d.scene,override=c.override!==d.override,miss=c.suppress&&!d.suppress,extra=!c.suppress&&d.suppress,style=d.scoped!==d.target_style,joint=scene||override||miss||extra;
  if(!joint)matches++;
  if(!({scene,override,miss,extra,style,joint,all:true})[$('filter').value]||!(c.text+c.id).toLowerCase().includes(q))continue;
  const field=(key,x,y)=>'<span class="'+(x!==y?'bad':'muted')+'">'+key+' '+nameOf(x)+(x!==y?' → '+nameOf(y):'')+'</span>';
  html+='<article class="entry"><span class="mono">'+esc(c.id)+'</span><b>'+esc(c.text)+'</b><div>'+field('情境',c.scene,d.scene)+field('当轮',c.override,d.override)+field('跟进',c.suppress,d.suppress)+field('风格',d.target_style,d.scoped)+'</div></article>';n++
 }
 $('counts').innerHTML='<strong>三项全对 '+matches+' / '+data.cases.length+'</strong>　筛选后 '+n+' 条';
 $('items').innerHTML=html||'<p>没有符合该条件的题目。</p>'
}
['method','filter','query'].forEach(k=>$(k).oninput=audit);
const groups={negation:'否定范围',subject:'情绪归属',reported:'引用与转述',revision:'撤回与纠正',pressure:'任务压力',reminder:'催促许可',consent:'先问意愿',generic:'一般与明确请求'};
const outcomes={all:'全部结果',fixed:'修好',broken:'退化',neither:'两版都有错',both:'两版都通过'};
const {rows:pairs,scores:{hybrid:old,clause:now}}=data.pairs;
let category='',selection=[],index=0;
function metrics(items){
 return items.map(([key,value,bad])=>'<div><small>'+esc(key)+'</small><b class="'+(bad?'bad':'t')+'">'+esc(value)+'</b></div>').join('')
}
function setupPairs(){
 const diff=(a,b,n)=>a+' → '+b+' / '+n;
 $('pair-score').innerHTML=metrics([
  ['整对通过',diff(old.pairs,now.pairs,pairs.length)],
  ['单句三项全对',diff(old.singles.joint,now.singles.joint,now.singles.n)],
  ['应安静却放行',diff(old.singles.missed,now.singles.missed,now.singles.must),now.singles.missed>old.singles.missed],
  ['可提却抑制',diff(old.singles.unnecessary,now.singles.unnecessary,now.singles.may)]]);
 $('groups').innerHTML=Object.entries(groups).map(([k,v])=>{
  const a=old.groups[k].hits,b=now.groups[k].hits;
  return '<button data-group="'+k+'">'+v+'<b class="'+(a>b?'bad':'t')+'">'+a+' → '+b+'</b></button>'
 }).join('');
 document.querySelectorAll('[data-group]').forEach(b=>b.onclick=()=>{
  category=category===b.dataset.group?'':b.dataset.group;
  $('outcome').value='all';filterPairs()
 });
 $('outcome').innerHTML=Object.entries(outcomes).map(([k,v])=>'<option value="'+k+'">'+v+'</option>').join('');
 $('outcome').onchange=filterPairs;
 $('pair-select').onchange=e=>displayPair(Number(e.target.value));
 $('pair-prev').onclick=()=>displayPair(index-1);
 $('pair-next').onclick=()=>displayPair(index+1);
 $('pair-reset').onclick=()=>{category='';$('outcome').value='all';filterPairs()};
 filterPairs()
}
function filterPairs(){
 const rows=pairs.filter(p=>!category||p.group===category);
 document.querySelectorAll('[data-group]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.group===category));
 $('pair-title').textContent=groups[category]||'全部题型';
 for(const o of $('outcome').options){
  const n=rows.filter(p=>o.value==='all'||p.outcome===o.value).length;
  o.textContent=outcomes[o.value]+' · '+n;o.disabled=!n
 }
 const verdict=$('outcome').value;
 selection=rows.filter(p=>verdict==='all'||p.outcome===verdict);
 $('pair-select').innerHTML=selection.map((p,i)=>'<option value="'+i+'">'+esc(p.id)+' · '+groups[p.group]+'</option>').join('');
 displayPair(0)
}
function displayPair(i){
 const item=selection[i];if(!item)return;
 index=i;$('pair-select').value=String(i);
 $('pair-count').textContent=outcomes[item.outcome]+'　'+(i+1)+' / '+selection.length;
 $('pair-prev').disabled=i===0;$('pair-next').disabled=i===selection.length-1;
 const side=k=>{
  const source=item[k];
  const row=(label,d)=>'<tr><th scope="row">'+label+'</th>'+['scene','override','suppress'].map(f=>
   '<td'+(d[f]!==source[f]?' class="bad">× ':'>')+nameOf(d[f])+'</td>').join('')+'</tr>';
  return '<div><p><span class="mono t">'+k.toUpperCase()+'</span>'+esc(source.text)+'</p>'+
   '<table><thead><tr><th>判断</th><th>情境</th><th>当轮要求</th><th>跟进</th></tr></thead><tbody>'+
   row('标注',source)+row('旧混合',source.hybrid)+row('新分句',source.clause)+'</tbody></table></div>'
 };
 $('pair-view').innerHTML='<div class="ab">'+side('a')+side('b')+'</div><small>带 × 的单元格与标注不符。修好和退化均按整对判定。</small>'
}
const scenarios={
 burst:['同一手账并发','一次操作被并发重发，正文、用户和起始版本相同。带 ID 组用同一个请求标识。','等待者在同一进程内收到通知后读取持久化收据。初版只用数据库轮询，带 ID 组 P95 为 200.3 ms。下表是改用通知后重新跑的两组，跨次时延会波动。'],
 lost_reply:['断连后重发','首次请求发出后，客户端在生成开始时断开连接。确认写入后，再原样重发。','原版本号已过期，单靠版本检查会返回冲突。同一 ID 的重发能取回当前状态，无需再次生成。'],
 different_owners:['独立手账并发','不同手账同时发消息。带 ID 组故意给不同用户使用相同的标识，以检验隔离。','每本手账都独立生成并提交。去重的范围限于单本手账，跨用户不会减少调用。']
};
function setupBench(){
 const {config:c,environment:e}=data.transport;
 $('bench-meta').textContent='每组 '+c.rounds+' 轮，并发组每轮 '+c.fanout+' 个客户端。'+e.os+' 本机 HTTP 与临时 SQLite 实测。生成器为固定延迟 '+c.delay_ms+' ms 的测试替身，未调用线上模型。';
 $('scenarios').innerHTML=Object.entries(scenarios).map(([k,v])=>'<button data-try="'+k+'">'+v[0]+'</button>').join('');
 document.querySelectorAll('[data-try]').forEach(b=>b.onclick=()=>bench(b.dataset.try));
 bench('burst')
}
function bench(id){
 const {revision_only:a,with_request_id:b}=data.transport.summary[id];
 const ms=x=>x.toFixed(1),change=(x,y)=>x+' → '+y;
 document.querySelectorAll('[data-try]').forEach(el=>el.setAttribute('aria-pressed',el.dataset.try===id));
 $('bench-story').textContent=scenarios[id][1];
 $('bench-metrics').innerHTML=metrics([
  ['生成调用',change(a.render_calls,b.render_calls)],['实际提交',change(a.commits,b.commits)],
  ['HTTP 200',change(a.statuses[200]||0,b.statuses[200]||0)],
  ['P95 · 毫秒',change(ms(a.post_ms.p95),ms(b.post_ms.p95)),b.post_ms.p95>a.post_ms.p95]]);
 $('bench-table').innerHTML=[a,b].map((x,i)=>'<tr class="'+(i?'highlight':'')+'"><td>'+(i?'版本 + 请求 ID':'仅版本')+
  '</td><td>'+(x.statuses[200]||0)+' / '+(x.statuses[409]||0)+'</td><td>'+x.render_calls+' / '+x.commits+
  '</td><td>'+x.calls_per_commit+'</td><td>'+ms(x.post_ms.p50)+'</td><td>'+ms(x.post_ms.p95)+
  '</td><td>'+(x.success_ms?ms(x.success_ms.p95):'无成功响应')+'</td></tr>').join('');
 $('bench-note').textContent=scenarios[id][2]
}
show(1);switchTo('story');experiment('isolated');audit();
function setupCalendar(){
 const {cases:rows,score:{before:a,after:b,observed},old}=data.calendar;
 const choose=$('cal-case'),diff=(k,n)=>a[k]+' → '+b[k]+' / '+n;
 $('cal-summary').innerHTML=metrics([['整对通过',diff('pairs',rows.length)],['回访正确',diff('decisions',rows.length*8)],['误追问 ↓',diff('unwanted',a.should_be_quiet)],['漏跟进 ↓',diff('missed',a.should_follow)]]);
 for(const x of rows)choose.add(new Option(x.id+' · '+x.group+' · '+(b.passed_ids.includes(x.id)?'通过':'待改进')));
 function showAt(i){
  choose.selectedIndex=i;
  const x=rows[i];
  $('cal-output').innerHTML=['a','b'].map(k=>{
    const target=x[k].follow, values=(title,y)=>'<tr><th>'+title+'</th>'+y.map((v,j)=>'<td'+(target[j]!==v?' class="bad">× ':'>')+(v?'追问':'安静')+'</td>').join('')+'</tr>';
    return '<h3 class="slab">'+k.toUpperCase()+'　'+esc(x[k].text)+'</h3><div class="scroll"><table><thead><tr><th>版本</th><th>当日原会话</th><th>当日新会话</th><th>次日新会话</th><th>后天新会话</th></tr></thead><tbody>'+values('标注',target)+values('首版',old[x.id][k])+values('新版',observed[x.id][k])+'</tbody></table></div>';
  }).join('');
 }
 choose.onchange=()=>showAt(choose.selectedIndex);
 $('cal-next').onclick=()=>showAt((choose.selectedIndex+1)%rows.length);
 $('cal-fail').onclick=()=>{for(let j=1;j<=rows.length;j++){const i=(choose.selectedIndex+j)%rows.length;if(!b.passed_ids.includes(rows[i].id))return showAt(i)}};
 showAt(0);
}
setupPairs();setupBench();setupCalendar();
</script></html>"""


if __name__ == "__main__":
    payload = json.dumps(collect(), ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    (ROOT / "reports/explorer.html").write_text(PAGE.replace("__PAYLOAD__", payload), encoding="utf-8")
