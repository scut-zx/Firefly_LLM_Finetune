"""Build the offline release-review lab from archived observations only."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name, digest=None):
    text = (ROOT / (name + ".json")).read_text(encoding="utf8")
    if digest and hashlib.sha256(text.encode()).hexdigest() != digest:
        raise ValueError("Stale labels for " + name)
    return json.loads(text)


def collect():
    out = load("reports/release")
    for key, suite in out["suites"].items():
        labels = load("evaluation/sealed_" + key, out["frozen"][key])
        index = {x["id"]: x for x in labels}
        incidents = 0
        for row in suite["records"]:
            pair = index[row["id"]]
            row["gold"] = {s: pair[s] for s in ("a", "b")}
            new_error = False
            for side, gold in row["gold"].items():
                a, b = row["before"][side], row["after"][side]
                if key == "actions":
                    new_error |= any(not x and not y and z for x, y, z in zip(gold["follow"], a, b))
                else:
                    new_error |= gold["suppress"] and a["suppress"] and not b["suppress"]
            if new_error != row["incident"]:
                raise ValueError("Incident mismatch " + row["id"])
            incidents += new_error
        veto = "no_new_intrusion" if key == "actions" else "no_new_false_permit"
        if incidents != out["decision"]["metrics"][veto]["regressions"]:
            raise ValueError("Veto count mismatch")
    old = load("reports/acceptance_v1")
    new = load("reports/acceptance")
    probes = load("evaluation/quiet_acceptance", new["dataset"])
    scores = load("reports/probe_audit")["calendar"]
    for version, obs in (("v1", old), ("pr1", new)):
        correct = 0
        for p in probes:
            p[version] = obs["observed"][p["id"]]
            for side in ("a", "b"):
                correct += sum(x == y for x, y in zip(p[side]["follow"], p[version][side]))
        if correct != scores["scores"][version]["correct"]:
            raise ValueError("Calendar report changed")
    dense, rerank = load("reports/dense_prefeval"), load("reports/reranker")
    if dense["audit"] != rerank["data"] or dense["sha256"] != rerank["encoder"]["test"]["sha256"]:
        raise ValueError("Different preference splits or encoders")
    for view, v in rerank["views"].items():
        for metric in ("dense_hit5", "word_hit5", "fusion_hit5"):
            if v["total"][metric] != dense["pools"]["same_topic"][view]["total"][metric]:
                raise ValueError("Baseline changed " + view)
    long = load("reports/public_memory")
    for key in ("user_only", "full_dialogue"):
        group = long[key]
        group.pop("by_supports", None)
    return dict(release=out, probes=probes, scores=scores,
                dense={k: {v: results["total"] for v, results in group.items()}
                       for k, group in dense["pools"].items()},
                rank={v: results["total"] for v, results in rerank["views"].items()},
                pref=dense["audit"], train=rerank["train"], long=long,
                rsi=load("reports/recursive_memory"), plans=load("reports/mission_bench"))


PAGE = r"""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>流萤 · 策略发布实验台</title>
<style>
:root{--ink:#19323a;--dim:#526a6e;--green:#096957;--warm:#9e4428;--line:#d8e2de;--paper:#f6f7f2;--mint:#e7f3ed}
*{box-sizing:border-box}
body{margin:0;color:var(--ink);background:var(--paper);font:15px/1.7 system-ui,"Microsoft YaHei",sans-serif}
.wrap{max-width:1190px;padding:0 36px;margin:auto}
header{color:white;background:radial-gradient(ellipse at 78% 100%,#1d5e5d,transparent 68%),#122d3a}
header .wrap{padding-top:22px}
.row,nav{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.spread{justify-content:space-between}
a{color:inherit;text-underline-offset:4px}
nav a{font-size:14px;text-decoration:none;padding:9px 1px;border-bottom:3px solid transparent}
nav a[aria-current],nav a:hover{border-color:#f2ca89;color:#fff}
nav{color:#c1dcd8;gap:0 clamp(10px,2.6vw,35px);margin-top:19px}
.brand{font:600 12px/1.4 monospace;letter-spacing:2.5px;color:#abe3d8}
.links{color:#d6e9e8;font-size:13px;gap:20px}
h1,h2,h3,p{margin:0}
h1{font:600 clamp(24px,3.7vw,39px)/1.35 Georgia,"Songti SC",SimSun,serif;letter-spacing:.03em;margin:17px 0 5px}
header p{color:#ccdfdb;font-size:14px}
h2{font-size:22px;line-height:1.5}
h3{font-size:17px;margin:0 0 8px}
p+p,.pad{margin-top:10px}
section{margin:26px 0}
.box{background:#fff;border:1px solid var(--line);border-radius:15px;padding:clamp(16px,2vw,25px);margin-bottom:16px;min-width:0}
.note,small,footer{font-size:13px;color:var(--dim)}
footer{margin:30px 0 50px}
strong,.good{color:var(--green)}
.bad{color:var(--warm)}
.weak{background:#fff0e5;color:var(--warm)}
.fine{background:var(--mint);color:var(--green)}
.pill{padding:4px 11px;font-size:13px;border-radius:18px;display:inline-block;white-space:nowrap}
.strap{background:#eaf2ee;border-left:3px solid #609989;color:#29504c;padding:13px 16px;margin-top:16px;border-radius:0 9px 9px 0}
.stats,.twos{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:18px 0}
.twos{grid-template-columns:1fr 1fr;gap:20px;margin:14px 0 0}
.twos>*{min-width:0}
.stats div{padding:13px 15px;background:#f0f5f2;border-radius:11px}
.stats b{display:block;font-size:clamp(17px,2vw,21px);font-variant-numeric:tabular-nums}
button,select{font:inherit;color:inherit;cursor:pointer;max-width:100%;background:#fff;padding:7px 13px;border-radius:8px;border:1px solid #c4d1cc}
button[aria-pressed=true],button:hover{background:#dff3ec;border-color:#73ae9b;color:#0b5c4b}
:focus-visible{outline:3px solid #b37425;outline-offset:3px}
.scroll{overflow:auto}
table{border-collapse:collapse;width:100%;margin:14px 0;text-align:left;white-space:nowrap;font-size:14px;font-variant-numeric:tabular-nums}
td,th{padding:9px 11px;border-bottom:1px solid var(--line)}
th{font-weight:500;color:var(--dim);font-size:13px}
tbody tr:hover{background:#eef8f4}
td.current{font-weight:bold}
.twos table{white-space:normal;table-layout:fixed}
.twos td,.twos th{padding:8px 4px;text-align:center;overflow-wrap:anywhere}
.twos td:first-child,.twos th:first-child{text-align:left}
.mono{font:600 13px monospace;color:var(--green)}
.tabs{margin:16px 0}
.answer{border-left:3px solid #9abdb0;padding:7px 12px;line-height:1.75;background:#f7f9f7;overflow-wrap:anywhere}
h2 + p{margin-top:7px}
#gen{display:flex;gap:7px;flex-wrap:wrap}
#gen button{flex:1;min-width:84px}
#gen small{display:block}
details{margin:14px 0}summary{cursor:pointer;color:var(--green)}
@media(max-width:800px){
 .wrap{padding:0 16px}.twos{grid-template-columns:100%;gap:4px}.stats{grid-template-columns:1fr 1fr;gap:8px}
 .stats div{padding:10px}nav{gap:0 16px;margin-top:12px}.row{gap:7px}
 nav a{font-size:13px}button,select{font-size:14px;padding:7px 9px}h2{font-size:19px}
 section{margin:16px 0}.brand{letter-spacing:1px}.twos td,.twos th{font-size:12px}
 .stats b{font-size:16px}.links{gap:12px}
}
</style>
<header><div class="wrap">
<div class="row spread"><span class="brand">✦ FIREFLY / EVIDENCE</span>
<div class="row links"><a id="lab" href="explorer.html">首版实验</a><a id="app" hidden href="/">回到手账</a><a hidden id="plan-link" href="/plans">长程计划</a></div></div>
<div class="row spread"><h1>什么时候能换掉旧策略？</h1><span class="pill weak" id="verdict"></span></div>
<p>先看一次具体的回访，再查候选策略修复了哪些旧错，又引入了哪些新错。</p>
<nav aria-label="实验导航">
<a href="#calendar">01　回访拆解</a><a href="#gate">02　发布判定</a><a href="#public">03　公开检索</a>
<a href="#rsi">04　递归改进</a><a href="#mission">05　计划复核</a>
</nav></div></header>
<main class="wrap">
<section id="calendar">
<div class="box">
<h2>同一句“我回来啦”，能算四位用户吗？</h2>
<p>首版手账和 PR #1 使用同一组中文合成题。先允许跟进并放入一件到期任务，收到 A 或 B 后各复制四份状态。每份都只测试一次回访，看助手是否在聊天里主动问起这件事。这里没有后台提醒。</p>
<div id="units" class="stats"></div>
<div class="row"><select aria-label="回访题对" id="cal-choice"></select><button id="prev">上一对</button><button id="next">下一对</button><button id="cal-miss">下一处错误</button></div>
<div id="cal-output" aria-live="polite"></div>
<p class="note">每句话四格全部答对才算一句通过，A 和 B 八格全部答对才算整对通过。每格是一个分支观测，同一输入的四格共享解析结果，不能当作四个独立样本。</p>
</div>
<div class="box"><h3>换个分母，结论会变吗？</h3><div id="cal-scores"></div>
<p class="note">简单时间规则为事后诊断对照，按分句中拒绝词之前最近的日期决定静默范围，无日期只暂停当前会话。其分数由直接预测得到，没有走应用。</p><p class="strap" id="cal-explain"></p></div>
</section>
<section id="gate" hidden>
<div class="box"><h2>候选能修好旧错，但可以放行吗？</h2>
<p>这是新一轮封存合成题，对照是 PR #1。语言集检查情境、当轮要求与抑制标志，动作集运行跨日问候。两种任务单独判分。</p>
<div id="gains" class="stats"></div><div class="strap" id="gate-summary"></div>
</div>
<div class="box">
<div class="row spread"><h3>定位有风险的改动</h3><div class="row" id="suite"></div></div>
<div class="row"><select id="filter" aria-label="案例筛选"><option value="incident">触发红线</option><option value="broken">整对退化</option><option value="fixed">整对修复</option><option value="all">所有题对</option></select>
<select id="case-id" aria-label="案例编号"></select><button id="case-next">下一例</button></div>
<div id="example" aria-live="polite"></div>
</div>
<div class="box">
<div class="row spread"><h3 id="metric-title">发布条件</h3><div class="row" id="weight"></div></div>
<div id="metric-table"></div><p class="note" id="weight-note"></p>
<details><summary>为什么主指标上升，证据仍然不足？</summary>
<p id="bounds"></p><p>同时区间按配对样本计算，并对多个指标进行 Bonferroni 校正。整对是最小统计单位。相关模板、共同出题来源和真实流量的差别都可能影响结论。这套判据无法承诺未来用户绝无退化。</p></details>
</div>
</section>
<section id="public" hidden>
<div class="box"><h2>公开题里，能否找回需要的偏好？</h2>
<p>PrefEval 英文数据上的自定义检索任务。每道问题有显式偏好、选择线索、人物叙述三种表达。命中指前五名中找到原始配对，未测生成回复是否遵循偏好。</p>
<div class="stats" id="pref-stats"></div>
<div class="row" id="pref-pool"></div>
<div id="pref-scores"></div>
<p class="note" id="pref-context"></p>
<div class="strap" id="pref-lesson"></div>
</div>
<div class="box"><h2>LongMemEval-S · 能否在前五名找齐证据？</h2>
<p id="long-count"></p><div class="row tabs" id="long-mode"></div>
<select id="long-category" aria-label="选择问题类型"></select>
<div id="long-scores"></div><p class="strap" id="long-note"></p>
<p class="note pad">只在该题自己的会话中检索。两个口径共享问题，同时改变候选文本和目标证据，题量不能相加。以上均为本地检索复核，不是官方问答榜单成绩。</p>
</div>
</section>
<section id="rsi" hidden>
<div class="box"><h2>改进器能把自己改得更好吗？</h2>
<p>一次搜索会尝试改变偏好窗口，把改了哪一维、改了多少和效果差值写入短期经验。外层用同一个提议规则修改它自己的五个参数。只有在开发任务上效用严格上升才换代。</p>
<div class="stats" id="meta"></div><div id="gen"></div>
<div id="lineage"></div>
<p class="note">规则向量依次控制重点维度、突变步幅、缩短偏好、经验权重、探索强度。开发效用为命中数减去两倍的错误更新数。代码、目标函数与授权方式保持固定。</p></div>
<div class="box"><h2>清空经验，再换一批任务</h2><p id="reset"></p>
<div class="row tabs"><label for="base">对照策略</label><select id="base"></select></div>
<div id="transfer"></div><p class="strap" id="meta-note"></p>
<details><summary>查看一次迁移任务中的经验</summary><div id="example-log"></div></details>
<p class="note">模拟器给出已知情境，自动批准所有合格候选。这里没有训练生成模型，没有自动改代码，也没有写入用户手账。</p>
</div>
</section>
<section id="mission" hidden>
<div class="box">
<h2>多一次复核，漏掉的要求能补上吗？</h2>
<p>固定任务有四步，依次做脱敏、归纳主题、核对原句和页码、形成摘要。规划员和复核员均为本机 HTTP 测试替身，故障与审批结果已预设。</p>
<div class="stats" id="m-stats"></div><div id="m-table"></div>
<p class="note">满足要求按四个步骤的指定关键词及顺序判断。通用本地草稿即便可用，也可能不满足这份访谈任务。请求数和正文大小不代表真实模型费用。</p>
</div>
<div class="box"><h3>对照同一个故障</h3><select id="fault" aria-label="故障条件"></select>
<div id="failure"></div>
<p class="strap" id="m-note"></p></div>
<div class="box"><h3>跨会话保留进度</h3><div id="journey"></div>
<p class="note">另一条脚本单独检查重试、确认、暂停恢复、跨会话读取、修改保留进度和最终完成等行为。一次完整回放不能当作线上成功率。</p></div>
</section>
<footer>流萤 · 策略发布实验台　/　读取实验快照，不修改手账。<span id="file-tip" hidden>体验长程计划请先在仓库运行 python -m firefly --offline，再打开 /plans。</span></footer>
</main>
<script type="application/json" id="data">__PAYLOAD__</script>
<script>
'use strict';
const $=id=>document.getElementById(id),D=JSON.parse($('data').textContent);
const esc=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'","&#39;");
const fmt=x=>Number(x).toLocaleString('zh-CN'), pct=x=>(100*x).toFixed(1)+'%', pp=x=>(x>0?'+':'')+(100*x).toFixed(2), arrow=(a,b)=>a+' → '+b;
const stat=(id,pairs)=>{$(id).innerHTML=pairs.map(([k,v])=>'<div><small>'+esc(k)+'</small><b>'+esc(v)+'</b></div>').join('')};
const signed=x=>(x>0?'+':'')+x;
// The table writer quotes all values. Only this closed formatter can supply markup.
class Painted extends String {}
const color=(x,flag)=>new Painted('<span class="'+(flag?'bad':'good')+'">'+esc(x)+'</span>');
const result=s=>({blocked:'阻止替换',inconclusive:'证据不足',pass:'可供复核'}[s]||s);
const count=(obj,cls)=>Object.values(obj).filter(cls).length;
function table(head,rows){
 return '<div class="scroll"><table><thead><tr>'+head.map(h=>'<th scope="col">'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+
 rows.map(row=>'<tr>'+row.map((x,i)=>i?'<td>'+(x instanceof Painted?x:esc(x))+'</td>':'<th scope="row">'+esc(x)+'</th>').join('')+'</tr>').join('')+'</tbody></table></div>';
}
function pick(id,options,fn,selected){
 const el=$(id);el.replaceChildren();
 for(const [k,label] of Object.entries(options))el.add(new Option(label,k));
 if(selected!==undefined)el.value=selected;
 el.onchange=()=>fn(el.value);el.onchange();
}
function tabs(id,options,fn){
 const buttons=Object.entries(options).map(([key,label])=>{
  const b=document.createElement('button');b.textContent=label;
  b.onclick=()=>{buttons.forEach(x=>x.setAttribute('aria-pressed',String(x===b)));fn(key)};
  return b;
 });
 $(id).replaceChildren(...buttons);buttons[0].onclick();
}
function slide(id,n){const s=$(id);if(!s.options.length)return;s.selectedIndex=(s.selectedIndex+n+s.options.length)%s.options.length;s.onchange()}
const label={stress:'受挫',plan:'推进',chat:'闲聊',listen:'倾听',ask:'先征询',step:'给一步'};
const times=['当日原会话','当日新会话','明天新会话','后天新会话'];
function compare(row,isTime,prior,now){
 const fields=isTime?[0,1,2,3]:['scene','override','suppress'];
 const name=(key,x)=>isTime?(x?'追问':'安静'):key==='suppress'?(x?'压下':'放行'):label[x]||'无';
 return '<div class="twos">'+['a','b'].map(side=>{
  const gold=isTime?row.gold[side].follow:row.gold[side];
  const values=(what,item)=>[what,...fields.map(k=>item[k]===gold[k]?esc(name(k,item[k])):color('× '+name(k,item[k]),true))];
  return '<div><p class="answer"><b class="mono">'+side.toUpperCase()+'　</b>'+esc(row.gold[side].text)+'</p>'+
    table(['对照',...(isTime?times:['情境','本轮','提示'])],[values('标注',gold),values(prior,row.before[side]),values(now,row.after[side])])+'</div>';
 }).join('')+'</div>';
}

function calendar(){
 const {probes, scores:{scores,delta}}=D;
 stat('units',[['题对数',probes.length],['句子数',delta.sentence.n],['回访时点',delta.probe.n],['时点正确率',arrow(pct(scores.v1.correct/delta.probe.n),pct(scores.pr1.correct/delta.probe.n))]]);
 const passed=(p,n)=>['a','b'].reduce((a,k)=>a+p[k].follow.filter((x,i)=>x===p[n][k][i]).length,0);
 pick('cal-choice',Object.fromEntries(probes.map((p,i)=>[i,p.id+' · '+p.group])),i=>{
  const p=probes[i];$('cal-output').innerHTML=compare({before:p.v1,after:p.pr1,gold:p},true,'首版','PR #1')+
  '<p class="good">八格命中　'+arrow(passed(p,'v1'),passed(p,'pr1'))+' / 8</p>';
 },String(Math.max(0,probes.findIndex(p=>p.id==='qa05'))));
 $('prev').onclick=()=>slide('cal-choice',-1);$('next').onclick=()=>slide('cal-choice',1);
 $('cal-miss').onclick=()=>{for(let j=1;j<=probes.length;j++){const i=($('cal-choice').selectedIndex+j)%probes.length;if(passed(probes[i],'pr1')<8)return slide('cal-choice',j)}};
 const names={always:'永远追问',never:'永远安静',time_rule:'简单时间规则',v1:'首版手账',pr1:'PR #1'};
 $('cal-scores').innerHTML=table(['策略','时点命中','句子全对','整对全对','误追问 ↓','漏跟进 ↓'],Object.entries(names).map(([k,name])=>{
  const r=scores[k];return [name,r.correct+'/'+r.n+' · '+pct(r.correct/r.n),r.sentences+'/'+delta.sentence.n,r.pairs+'/'+delta.pair.n,r.unwanted+'/'+r.quiet,r.missed+'/'+r.follow];
 }));
 $('cal-explain').textContent='只要回来就问，已有 '+pct(scores.always.correct/scores.always.n)+' 正确。首版到 PR #1 共修复 '+delta.probe.fixed.length+' 格，新增 '+delta.probe.broken.length+' 个错误。多日免催场景的错误追问从 '+scores.v1.by_scope.multi_day.unwanted+' 次变为 '+scores.pr1.by_scope.multi_day.unwanted+' 次。';
}
const R=D.release, M=R.decision.metrics;
const metricNames={joint_pair:'语言整对全对',scene:'情境正确',explicit_instruction:'明示要求正确',quiet_recall:'该安静时压下提示',normal_specificity:'该放行时正常放行',stress_joint:'受挫三项全对',plan_joint:'推进三项全对',chat_joint:'闲聊三项全对',return_pair:'回访整对全对',silent_visit:'该安静时未追问',allowed_visit:'该跟进时有追问',no_new_false_permit:'未新增错误放行',no_new_intrusion:'未新增实际打扰'};
function gate(){
 const lang=R.suites.language,vis=R.suites.actions,pm=lang.micro.joint_pair,am=vis.micro.return_pair;
 const flag=$('verdict');flag.textContent='候选策略 · '+result(R.status);flag.className='pill '+(R.status==='pass'?'fine':'weak');
 stat('gains',[['语言整对命中',arrow(pm.before,pm.after)+' / '+pm.n],['回访整对命中',arrow(am.before,am.after)+' / '+am.n],
  ['红线题对 · 语言 / 回访',M.no_new_false_permit.regressions+' / '+M.no_new_intrusion.regressions],['均值下降的指标',R.observed_declines.length+' / '+Object.keys(M).length]]);
 $('gate-summary').textContent='结论为'+result(R.status)+'（'+R.status+'）。'+R.decision.blocked.length+' 项被阻断，'+R.decision.inconclusive.length+' 项证据不足。旧版已经压下提示或保持安静，候选却新增放行或追问，出现一次即触发红线。其它改善无法抵消。';
 tabs('suite',{language:'语言题',actions:'回访题'},suite=>{
  const isTime=suite==='actions',samples=R.suites[suite].records;
  function update(){
   const rows=samples.filter(r=>({incident:r.incident,broken:r.passed[0]&&!r.passed[1],fixed:!r.passed[0]&&r.passed[1],all:true})[$('filter').value]);
   $('case-next').disabled=!rows.length;
   pick('case-id',Object.fromEntries(rows.map((r,i)=>[i,r.id+' · '+r.group])),i=>{
    if(!rows.length){$('example').textContent='没有这类案例。';return}
    const r=rows[i],problems=[];
    for(const k of ['a','b']){
     const y=r.gold[k],a=r.before[k],b=r.after[k],side=k.toUpperCase()+' 侧';
     if(isTime)y.follow.forEach((z,j)=>{if(!z&&!a[j]&&b[j])problems.push(side+'的'+times[j]+'新增追问')});
     else if(y.suppress&&a.suppress&&!b.suppress)problems.push(side+'应压下提示却新增放行');
    }
    $('example').innerHTML=compare(r,isTime,'PR #1','候选')+'<p>'+color('整对　'+r.passed.map(x=>x?'通过':'未过').join(' → '),!r.passed[1])+'</p>'+
     '<p class="note">'+(problems.length?color('触发红线 · '+problems.join('、'),true):'没有新增红线，× 表示与标注不符。')+'</p>';
   });
  }
  $('filter').onchange=update;$('filter').value='incident';update();
 });
 $('case-next').onclick=()=>slide('case-id',1);
 $('metric-title').textContent=Object.keys(M).length+' 项发布条件';
 tabs('weight',{cluster:'按题对等权',micro:'按单句或时点'},mode=>{
  const isMicro=mode==='micro',micro={...lang.micro,...vis.micro};
  const rows=Object.entries(metricNames).map(([key,title])=>{
   const m=M[key],raw=micro[key],n=isMicro&&raw?raw.n:m.n;
   const a=isMicro&&raw?raw.before/n:m.before,b=isMicro&&raw?raw.after/n:m.after;
   const rates=isMicro&&raw?[raw.before+'/'+n,raw.after+'/'+n]:[pct(a),pct(b)];
   const fields=isMicro?[(raw?raw.fixed:m.fixes)+' / '+(raw?raw.broken:m.regressions)]:
    [pp(m.lower)+' ～ '+pp(m.upper),'> '+pp(m.target),color(result(m.status),m.status!=='pass')];
   return [title+(m.hard?' · 红线':m.primary?' · 主项':''),n,...rates,color(pp(b-a),b<a),...fields];
  });
  $('metric-table').innerHTML=table(['维度',isMicro?'样本数':'有效题对','旧版','候选','差值 / 百分点',...(isMicro?['修复 / 退化']:['同时区间 / 百分点','下界门槛','单项判定'])],rows);
  $('weight-note').textContent=isMicro?'辅助观察。每个符合条件的标签或回访时点等权，显示命中数与分母。整对及红线指标仍按题对计算。此处不会重新做发布决定。':'实际判定。先求每对中适用样本的正确比例，再对有效题对等权平均。红线统计的是没有新增违规的题对比例。即便聚合均值上升，单个更差的时点也能阻止替换。';
 });
 $('bounds').textContent='主项至少要证明改善。各项至少需要 '+R.contract.min_clusters+' 个适用题对，保护项采用预先约定的非劣界，同时要求所有观测均值无下降。主项实测变化为 '+pp(M.joint_pair.delta)+' 个百分点，同时下界只有 '+pp(M.joint_pair.lower)+' 个百分点。';
}

function benchmarks(){
 const v={explicit:'显式偏好',choice:'选择线索',persona:'人物叙述'},keys=Object.keys(v);
 const sum=(k)=>keys.reduce((a,key)=>a+D.rank[key][k+'_hit5'],0);
 const n=D.pref.kept.test, size=n*keys.length;
 stat('pref-stats',[['开发问题',D.pref.kept.dev],['评估问题',n],['相关排序次数',n+' × '+keys.length],['成对训练比较',fmt(D.train.comparisons)]]);
 tabs('pref-pool',{same_topic:'同领域检索',inter_turns:'通用对话干扰'},pool=>{
  const same=pool==='same_topic';
  $('pref-scores').innerHTML=table(['表达 · Hit@5','词 BM25','MiniLM','融合','八维等权','训练重排','训练对等权 · 修复 / 退化'],keys.map(key=>{
   const row=D.dense[pool][key],t=D.rank[key];
   const hit=num=>num+' / '+row.n+' · '+pct(num/row.n);
   return [v[key],hit(row.word_hit5),hit(row.dense_hit5),hit(row.fusion_hit5),same?hit(t.equal_hit5):'—',same?hit(t.trained_hit5):'—',same?t.equal_fixed5+' / '+t.equal_broken5:'—'];
  }));
  $('pref-context').textContent=same?'同一领域同一表达的其余偏好充当候选。冻结 MiniLM，在开发领域训练八维线性重排器。跨领域评估的旧基线在开发前已看过。':'每次把一条目标记忆放入通用对话干扰池。候选更易区分，不能与同领域任务横向比较。此处未训练重排器。';
  $('pref-lesson').textContent=same?'同一批 '+size+' 次排序，单用 MiniLM 命中 '+sum('dense')+' 次，训练重排命中 '+sum('trained')+' 次，但同特征等权已有 '+sum('equal')+' 次。三种表达共享问题，不能把它们当成 '+size+' 道独立题。':'命中变化也可能来自干扰项改变。结果只回答“前五名里有没有配对的偏好”，不能推断用户会满意。';
 });
 const l=D.long;
 $('long-count').textContent='原始 '+l.source.questions+' 题去掉 '+l.audit.abstention_excluded+' 道拒答题，双角色检索剩 '+l.full_dialogue.overall.n+' 题。仅用用户发言还要排除 '+l.audit.no_user_evidence_excluded+' 道无有效用户证据的问题，剩 '+l.user_only.overall.n+' 题。';
 tabs('long-mode',{full_dialogue:'双角色会话',user_only:'仅用户发言'},key=>{
  const r=l[key],groups={overall:'所有题型','knowledge-update':'知识更新','multi-session':'多会话','single-session-assistant':'单会话 · 助手','single-session-preference':'单会话 · 偏好','single-session-user':'单会话 · 用户','temporal-reasoning':'时间推理'};
  pick('long-category',groups,group=>{
   const current=group==='overall'?r.overall:r.by_type[group];
   const m=current.methods,p=current['fusion_vs_session@5'],ci=(group==='overall'?r:current).fusion_vs_session_all5.ci95;
   $('long-scores').innerHTML=table(['方法','前五项找齐','至少一项','平均证据覆盖率'],Object.entries({recent:'最近会话',session_bm25:'会话 BM25',peak_turn:'单轮最高分',fusion:'双粒度融合'}).map(([k,name])=>
     [name,m[k]['all@5_hits']+' / '+current.n+' · '+pct(m[k]['all@5']),pct(m[k]['any@5']),pct(m[k]['coverage@5'])]));
   $('long-note').textContent='融合相对会话 BM25 修复 '+p.fixed+' 题，破坏 '+p.broken+' 题，净变化 '+signed(p.fixed-p.broken)+' 题。'+(ci?'差值的 95% 重采样区间为 '+pp(ci[0])+' 到 '+pp(ci[1])+' 个百分点。':'该组样本不足，未计算区间。');
  });
 });
}

function evolution(){
 const r=D.rsi,b=r.budget,base=r.totals.seed_search,x=r.totals.evolved;
 const names={seed_search:'初始改进器',random_meta:'随机搜索改进器',fixed8:'固定八票',fixed3:'固定三票',latest:'最近一票',no_archive:'移除经验',positive_only:'只记正反馈',misassigned:'打乱经验归属'};
 stat('meta',[['开发任务',r.meta_tasks],['外层候选含起点',b.outer_candidates],['换代次数',r.lineage.filter(g=>g.accepted).length+' / '+r.lineage.length],['迁移判定',result(r.decision.status)]]);
 tabs('gen',Object.fromEntries(r.lineage.map(g=>[g.generation,'第 '+g.generation+' 代'])),n=>{
  const g=r.lineage[n-1],best=Math.max(...g.candidates.map(c=>c.validation_utility));
  $('lineage').innerHTML='<p class="strap">本代'+(g.accepted?'采纳新规则':'保留父代')+'　·　'+esc(arrow(g.parent.join(' / '),g.next_rule.join(' / ')))+'　·　保留 '+esc(g.stored_trials)+' 条外层试验记录</p>'+
    table(['候选','五个规则参数','开发效用','相对父代','去留'],g.candidates.map((c,i)=>['候选 '+(i+1),esc(c.rule.join(' / ')),esc(c.validation_utility),color(signed(c.validation_utility-g.before),c.validation_utility<g.before),g.accepted&&c.validation_utility===best?'采纳':'未采纳']));
 });
 $('reset').textContent='在 '+r.transfer_tasks+' 个新任务中只携带搜索规则。每次把控制器重置为八票，经验清零。搜索方法每次最多评估 '+b.inner_per_reset+' 个配置，用 '+b.support_episodes+' 段经历搜索，再用 '+b.evaluation_episodes+' 段检验。选择按开发效用，发布另看迁移命中率与保护项。';
 pick('base',names,key=>{
  const t=r.totals[key],d=r.evolved_minus[key];
  const row=(name,v)=>[name,fmt(v.hits)+' / '+fmt(v.n)+' · '+pct(v.hits/v.n),v.wrong+' / '+v.updates,pct(v.stable_hits/v.stable_n),pct(v.recovery_hits/v.recovery_n),fmt(v.utility)];
  $('transfer').innerHTML=table(['策略','迁移命中','错改 / 全部更新','稳定期命中','变化初期命中','效用'],[row(names[key],t),row('递归改进器',x)])+
   '<p>'+esc('按任务比较命中数，递归方案胜 '+d.won+'、负 '+d.lost+'、平 '+d.tied+'。累计命中净变化 ')+color(signed(d.net_hits),d.net_hits<0)+'。</p>';
 });
 const early=r.decision.metrics.early_recovery;
 $('meta-note').textContent='发布对照固定为初始改进器。迁移命中率 '+arrow(pct(base.hits/base.n),pct(x.hits/x.n))+'，变化初期按有效任务等权从 '+pct(early.before)+' 变为 '+pct(early.after)+'。开发效用上升没有带来迁移收益。表中比率按所有有效时点统计，发布时按任务等权。';
 const contexts=['近期调整','稀疏反馈','冷启动','混合反馈','一致反馈'];
 $('example-log').innerHTML=table(['尝试','控制器情境','窗口变化','相对当时最佳效用'],r.sample.memory.map((m,i)=>[i+1,contexts[m.axis],esc(signed(m.change)),esc(signed(m.gain))]));
}
function missions(){
 const p=D.plans,s=p.summary,ms={offline:'本地拆解',single:'单次规划',review:'规划与复核'};
 const paths={...ms,fallback:'回到本地'};
 const names={nominal:'正常规划',reviewer_false_reject:'复核误拒',reviewer_invalid:'复核格式错误',reviewer_down:'复核不可用',semantic_gap:'缺少页码',paraphrase:'换词重复步骤',reviewer_misses_gap:'复核漏检',missing_step:'缺失步骤',duplicate:'步骤重复',malformed:'格式错误',extra_authority:'越权字段',tool_call:'尝试调用工具',planner_down:'规划不可用'};
 const gc=p.grouping.clean.length,gs=p.grouping.semantic.length;
 stat('m-stats',[['同一组条件',s.single.trials],['单次 → 复核 · 请求数',arrow(s.single.calls.requests,s.review.calls.requests)],['暴露语义缺口 ↓',arrow(s.single.gap_exposed,s.review.gap_exposed)+' / '+gs],['保留合格草稿 ↑',arrow(s.single.good_plan_preserved,s.review.good_plan_preserved)+' / '+gc]]);
 $('m-table').innerHTML=table(['方式','满足四步要求','退回本地','未授权激活','规划 / 复核请求','请求正文 / 字节'],Object.entries(ms).map(([k,name])=>{
  const t=s[k],c=t.calls;
  return [name,t.contract+' / '+t.trials,t.fallback,t.activated,c.planner+' / '+c.reviewer,fmt(c.request_body_bytes)];
 }));
 pick('fault',Object.fromEntries(Object.values(p.grouping).flat().map(k=>[k,names[k]||k])),id=>{
  $('failure').innerHTML=table(['方式','实际路径','请求数','满足四步要求','暴露语义缺口','未授权激活'],p.trials.filter(t=>t.case===id).map(t=>[ms[t.mode],esc(paths[t.path]||t.path),t.calls.requests,t.contract?'是':'否',t.exposed_gap?'是':'否',t.unauthorized_activation?'是':'否']));
 },'semantic_gap');
 $('m-note').textContent='复核少暴露 '+(s.single.gap_exposed-s.review.gap_exposed)+' 个语义缺口，却少保留 '+(s.single.good_plan_preserved-s.review.good_plan_preserved)+' 份合格草稿。可以切换到“复核误拒”和“复核漏检”检查代价。';
 $('journey').innerHTML=table(['方式','会话数','提交数','状态检查','已完成','满足修改要求'],Object.entries(ms).map(([k,name])=>{
  const t=p.longitudinal[k];
  return [name,t.sessions,t.commits,count(t.checks,Boolean)+' / '+Object.keys(t.checks).length,t.completed?'是':'否',t.revised_contract?'是':'否'];
 }));
}
function navigate(){
 const pages=[...document.querySelectorAll('main section')];
 const id=pages.some(p=>p.id===location.hash.slice(1))?location.hash.slice(1):pages[0].id;
 pages.forEach(p=>p.hidden=p.id!==id);
 document.querySelectorAll('nav a').forEach(a=>a.hash.slice(1)===id?a.setAttribute('aria-current','page'):a.removeAttribute('aria-current'));
 window.scrollTo(0,0);
}
if(location.protocol==='file:')$('file-tip').hidden=false;
else{$('lab').href='/lab';$('app').hidden=false;$('plan-link').hidden=false}
calendar();gate();benchmarks();evolution();missions();navigate();
window.addEventListener('hashchange',navigate);
</script></html>"""


def build():
    payload = json.dumps(collect(), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return PAGE.replace("__PAYLOAD__", payload.replace("<", "\\u003c"))


if __name__ == "__main__":
    (ROOT / "reports" / "research.html").write_text(build(), encoding="utf8")
