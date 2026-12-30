"""Build reports/field.html from paired local field runs, with no network or model."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
sys.path.insert(0, str(ROOT))

from evaluation.field import BASE, BLIND, FIRST, USERS, digest, probe, read, unique


def paired_users(before, after, issues, round1=None, actors=USERS, *, blind=None):
    """Bind each run to the exact journey, branch order and checks that were scored."""
    if blind is not None and round1 is None:
        raise ValueError("Missing first-round transfer results")
    docs = [read(actor) for actor in actors]
    if blind is not None:
        docs = [probe(doc) for doc in docs]
    expected = {doc["user"] for doc in docs}
    runs = []
    for results in (before, after, round1, blind):
        if results is None:
            continue
        indexed = unique([(item["actor"], item) for item in results])
        if set(indexed) != expected:
            raise ValueError("Unexpected actors in field results")
        runs.append(indexed)
    people = []
    known = set()
    for doc in docs:
        actor = doc["user"]
        fingerprint = digest(doc)
        pair = [run[actor] for run in runs]
        for result in pair:
            if (result.get("fingerprint") != fingerprint or
                    result.get("journey_stages") != len(doc["journey"]) or
                    len(result.get("cases", [])) != len(doc["cases"])):
                raise ValueError(f"{actor} results do not match the scenario file")
        cases = []
        for i, (stage, area, priority, title, steps, checks) in enumerate(doc["cases"]):
            key = f"{actor}-{i + 1:02}"
            known.add(key)
            meta = dict(id=key, stage=stage, area=area, priority=priority,
                        exploratory="探索" in title[:5])
            outcomes = []
            for result in pair:
                record = result["cases"][i]
                if (any(record.get(k) != v for k, v in meta.items()) or
                        not isinstance(record.get("outcome"), dict)):
                    raise ValueError(f"{key} inconsistent field result")
                outcomes.append(record["outcome"])
            cases.append(dict(**meta, title=title, steps=steps, checks=checks,
                              before=outcomes[0], after=outcomes[1], issue=issues.get(key),
                              first=outcomes[2] if round1 is not None else None))
            if blind is not None:
                cases[-1]["blind"] = outcomes[3]
        group = "transfer" if blind is not None else ("dev" if int(actor[1:]) <= 16 else "held")
        people.append(dict(doc, cases=cases, group=group))
    if issues.keys() - known:
        raise ValueError("Unrecognized case in field_issues.json")
    return people


def render(people, transfer):
    # Keep arbitrary utterances inert even when they contain HTML closing tags.
    data = json.dumps(dict(people=people, transfer=transfer), ensure_ascii=False,
                      separators=(",", ":")).replace("<", r"\u003c")
    return (HTML.replace("__BASE__", BASE[:7]).replace("__FIRST__", FIRST[:7])
            .replace("__BLIND__", BLIND[:7]).replace("__DATA__", data))


def main():
    def load(name, prefix="field"):
        return json.loads((REPORTS / f"{prefix}_{name}.json").read_text(encoding="utf-8-sig"),
                          object_pairs_hook=unique)

    first = load("round1") if (REPORTS / "field_round1.json").is_file() else None
    people = paired_users(load("before"), load("after"), load("issues"), first)
    transfer = paired_users(issues={}, **{name: load(name, "transfer_field")
                                         for name in ("before", "round1", "blind", "after")})
    if sum(len(p["cases"]) for p in transfer) != 120:
        raise ValueError("Expected 120 transfer scenarios")
    with (REPORTS / "field.html").open("w", encoding="utf-8", newline="\n") as page:
        page.write(render(people, transfer))


HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>流萤 · 模拟用户复盘台</title>
<style>
:root{--ink:#19323a;--dim:#526a6e;--green:#096957;--warm:#9e4428;--line:#d8e2de;--paper:#f6f7f2;--mint:#e7f3ed}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;color:var(--ink);background:var(--paper);font:15px/1.7 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
.wrap{max-width:1190px;padding:0 36px;margin:auto}
header{color:#fff;background:radial-gradient(ellipse at 78% 100%,#1d5e5d,transparent 68%),#122d3a}
header .wrap{padding-top:22px}
.row,nav{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.spread{justify-content:space-between}
.brand{font:600 12px/1.4 monospace;letter-spacing:2.5px;color:#abe3d8}
a{color:var(--green);text-underline-offset:4px}
header a{color:#d6e9e8;font-size:13px}
nav{gap:0 clamp(12px,2.6vw,35px);margin-top:19px}
nav a{font-size:14px;text-decoration:none;padding:9px 1px;border-bottom:3px solid transparent}
nav a[aria-current],nav a:hover{border-color:#f2ca89;color:#fff}
h1,h2,h3,h4,p{margin:0}
h1{font:600 clamp(24px,3.7vw,39px)/1.35 Georgia,"Songti SC",SimSun,serif;letter-spacing:.03em;margin:17px 0 5px}
header p{color:#ccdfdb;font-size:14px}
h2{font-size:22px;line-height:1.5}
h3{font-size:17px}
h4{font-size:15px}
p+p,h2+p,h3+p,.gap{margin-top:8px}
section{margin:26px 0}
article,aside,.box{background:white;border:1px solid var(--line);border-radius:15px;padding:clamp(16px,2vw,25px);margin-bottom:16px;min-width:0;overflow-wrap:anywhere}
.note,small,footer{color:var(--dim);font-size:13px}
footer{margin:28px 0 42px}
strong,.good{color:var(--green)}
.bad{color:var(--warm)}
.tag, .chip{display:inline-block;font-size:13px;padding:3px 10px;border-radius:18px;background:#edf2f1;color:#425e62}
.fixed{background:#ddf3e8;color:#05604b}
.same{background:#fff0de;color:#884216}
.lost{background:#fce6e6;color:#982f40}
.mono,code{font:600 13px/1.5 ui-monospace,Consolas,monospace;color:var(--green)}
button,select,input{font:inherit;color:inherit;cursor:pointer;max-width:100%;background:#fff;padding:7px 12px;border-radius:8px;border:1px solid #bdcec7}
button:hover:not(:disabled),button[aria-pressed=true]{background:var(--mint);border-color:#73ae9b;color:#0b5c4b}
button:disabled{cursor:default;color:#778686;background:#f2f4f4}
.action{background:var(--green);color:white;border-color:var(--green)}
:focus-visible{outline:3px solid #b37425;outline-offset:3px}
.stats,.twos,.profile-list,.workspace,.filters{display:grid;gap:14px;align-items:start}
.stats{grid-template-columns:repeat(4,1fr);margin:16px 0}
.stats button{text-align:left;background:#f0f5f2;border:1px solid transparent;padding:13px 16px;border-radius:11px}
.stats b{display:block;font-size:clamp(20px,2vw,25px)}
#transfer-stats>div{background:#f0f5f2;padding:12px;border-radius:10px}
#transfer-stats .blind{background:#fff0de}
#transfer-pick{flex:1 1 320px;min-width:0}
#transfer-query{flex:1 1 260px}
.twos,.profile-list{grid-template-columns:repeat(2,minmax(0,1fr))}
.score{font-size:clamp(17px,2.2vw,24px);font-weight:600}
.score span{white-space:nowrap}
.strap{background:#eaf2ee;border-left:3px solid #609989;color:#29504c;padding:12px 15px;margin:12px 0;border-radius:0 9px 9px 0}
.strap.warn{background:#fff5ea;border-color:#bb7548;color:#733c21}
.scroll{overflow:auto}
table{width:100%;border-collapse:collapse;text-align:left;font-size:14px}
td,th{padding:8px 6px;border-bottom:1px solid var(--line)}
th{font-weight:500;font-size:13px;color:var(--dim)}
td:not(:first-child),th:not(:first-child){text-align:right}
td button{border:none;background:transparent;padding:4px;color:var(--green);text-decoration:underline;text-underline-offset:4px}
tbody tr:hover{background:#f6fbf9}
.profile-list article{margin:0;height:100%;display:flex;flex-direction:column}
.profile-list p{flex-grow:1}
.track{display:flex;gap:3px;margin:14px 0}
.track i{flex:auto;height:11px;background:#dbe6e3;border-radius:2px}
.track .fixed{background:#199074}
.track .same{background:#ce8039}
.track .lost{background:#ad3848}
.filters{grid-template-columns:repeat(4,minmax(0,1fr));gap:10px 12px;margin-top:12px}
label{min-width:0;font-size:13px;color:var(--dim)}
label>*{display:block;width:100%;font-size:14px;color:var(--ink);height:41px}
.query{grid-column:span 2}
@media(min-width:901px){.filters{grid-template-columns:repeat(5,minmax(0,1fr))}.query{grid-column:span 3}}
input{cursor:text}
.workspace{grid-template-columns:minmax(265px,31%) minmax(0,1fr)}
aside{padding:12px}
#list button{width:100%;text-align:left;margin-block:4px;padding:10px;font-size:14px;line-height:1.6}
#list button[aria-pressed=true]{box-shadow:inset 3px 0 var(--green)}
#list small{display:block;margin-top:3px}
#detail{scroll-margin-top:12px}
.block{border-top:1px solid var(--line);padding-top:14px;margin-top:14px}
.result{border-radius:10px;background:#f1f6f4;padding:12px 14px}
.result:last-child:nth-child(odd){grid-column:1/-1}
.result.failed{background:#fff5eb}
.result p{font-size:14px;white-space:pre-wrap}
.result strong{display:block;margin-top:9px}
details{margin-top:12px}
summary{cursor:pointer;color:var(--green)}
ol{padding-left:1.7em;margin:8px 0}
li{padding:3px 0;white-space:pre-wrap}
li::marker{color:var(--dim);font-size:13px}
ul{padding-left:1.4em;margin:6px 0}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f5f7f6;padding:12px;border-radius:8px;font-size:13px}
.empty{padding:24px 10px;text-align:center;color:var(--dim)}
@media(max-width:900px){
 .wrap{padding:0 16px}.row{gap:7px}.filters{grid-template-columns:repeat(2,minmax(0,1fr))}
 .workspace,.profile-list,.twos{grid-template-columns:100%;gap:12px}
 #list{max-height:275px;overflow:auto;padding:3px}
 aside{margin-bottom:0}
}
@media(max-width:620px){
 .stats{grid-template-columns:1fr 1fr;gap:8px}.stats button{padding:10px 12px}
 button,select{font-size:14px;padding:7px 9px}h2{font-size:19px}
 section{margin:16px 0}nav{margin-top:12px}nav a{font-size:13px}
 .brand{letter-spacing:1px}table,th{font-size:13px}td,th{padding:8px 3px}
 input,select{font-size:16px}
}
@media(max-width:450px){nav{display:grid;grid-template-columns:1fr 1fr}nav a{text-align:center}}
</style>
</head>
<body>
<header><div class="wrap">
<div class="row spread"><span class="brand">✦ FIREFLY / FIELD</span>
<div class="row" id="links" hidden><a href="/research">策略实验</a><a href="/studio">角色工坊</a><a href="/">回到手账</a></div></div>
<h1>换一本手账，修复还管用吗？</h1>
<p>20 位虚构用户，每人 25 个主评测场景。另用 120 条新题检查迁移效果，两套结果分开统计。</p>
<nav aria-label="复盘导航">
<a href="#overview">01　前后对照</a><a href="#people">02　模拟用户</a><a href="#cases">03　逐例复盘</a>
<a href="#transfer">04　迁移复测</a>
</nav></div></header>
<main class="wrap">
<noscript>请启用 JavaScript 以查看本页内置的本地结果。</noscript>
<section id="overview">
<div class="box">
<div class="row spread"><h2>同一批场景，前后通过了多少？</h2><span class="score" id="score"></span></div>
<div id="totals" class="stats"></div>
<div class="row spread"><p id="residual"></p><button class="action" data-state="after">查看未解决问题 →</button></div>
<p class="note gap">每个分支只计一次。500 个场景共享 20 条主旅程，不能视为 500 个独立样本，也不能推算真人通过率。附加压测不计入本页。</p>
<div class="strap" id="rounds"></div>
</div>
<div class="twos">
<div class="box"><h3>封存组表现如何？</h3>
<p class="note">诊断组 400 例供首轮排查。封存组 100 例留到首次修复冻结后再揭盲。各列均为场景数。</p>
<div id="groups" class="scroll"></div></div>
<div class="box"><h3>哪些预期属于探索？</h3>
<p class="note">探索题检验日常表达等额外需求。非探索题按原始标记统计，部分断言仍存在争议。</p>
<div id="kinds" class="scroll"></div></div>
</div>
<div class="box"><h3>失败集中在哪里？</h3>
<p class="note">按场景归类。点分类名查看全部相关场景，点末列查看修复后失败。多个场景可能来自同一个缺陷。</p>
<div id="issues" class="scroll"></div></div>
<div class="box"><h3>如何读这份复盘</h3>
<p>每位用户从自己的临时手账开始。先走完主旅程，再从指定阶段的快照分别执行分支。某一分支的操作不会传给下一分支。各轮核对相同的分支和预期，基线为 <code>__BASE__</code>。两条无法建立初始状态的旅程修订了前置步骤，分支与判定保持原样。</p>
<p>最后一步如果按预期拒绝了操作，且没有改变状态，也可以通过。一个场景有多项检查时，任一项未满足即计失败。问题归因只帮助理解结果，争议断言照原样计分。</p>
<p class="note">P0 涉及隔离、误操作或越权等风险，P1 涉及主要功能，P2 涉及体验。优先级来自题目，单次 P0 断言失败不足以认定发生了安全事故。</p>
</div>
</section>
<section id="people" hidden>
<div class="box"><div class="row spread"><h2>每本手账的 25 个分支</h2>
<div class="row" id="cohorts"></div></div>
<p class="note" id="profile-note"></p>
<div class="row gap" id="legend"></div></div>
<div class="profile-list" id="profiles"></div>
</section>
<section id="cases" hidden>
<div class="box">
<div class="row spread"><h2>查找场景</h2><span id="count" role="status"></span><button id="clear">清空筛选</button></div>
<div class="filters">
<label class="query">关键词<input id="query" type="search" placeholder="输入原话、场景、原因或编号，空格分词"></label>
<label>模拟用户<select id="person"></select></label>
<label>前后结果<select id="state"></select></label>
<label>模块<select id="area"></select></label>
<label>优先级<select id="priority"></select></label>
<label>用户分组<select id="group"></select></label>
<label>预期类型<select id="kind"></select></label>
<label>问题归类<select id="category"></select></label>
</div>
</div>
<div class="workspace">
<aside aria-label="场景列表"><div class="row spread"><button id="prevPage">上一页</button><small id="page"></small><button id="nextPage">下一页</button></div>
<div id="list"></div></aside>
<article id="detail" tabindex="-1" aria-live="polite"></article>
</div>
</section>
<section id="transfer" hidden>
<div class="box">
<h2>换成新题，首测还有哪些退化？</h2>
<p>沿用 20 个虚构身份，每人 6 道新题。每题从空白手账开始，不沿用主旅程的快照，也不计入原来的 500 例。</p>
<div id="transfer-stats" class="stats"></div>
<div class="strap warn" id="transfer-change"></div>
<p class="note">首测是冻结版本 <code>__BLIND__</code> 在这套新题上的盲测。基线和首轮版本在同一套题上补测。最终版已见过这些题，只作回归检查。</p>
</div>
<div class="box">
<div class="row">
<input type="search" id="transfer-query" aria-label="查找迁移场景" placeholder="输入编号、原话或标题">
<select id="transfer-filter" aria-label="迁移结果筛选"></select>
<button id="transfer-reset">清空筛选</button>
</div>
<div class="row gap">
<select id="transfer-pick" aria-label="选择迁移场景"></select>
<small role="status" id="transfer-count"></small>
<button id="transfer-prev">上一例</button><button id="transfer-next">下一例</button>
</div>
</div>
<article id="transfer-detail" aria-live="polite"></article>
</section>
<footer>流萤 · 离线模拟评测　｜　本页只展示本地保存的结果。无真人数据，无生成模型调用。</footer>
</main>
<script type="application/json" id="data">__DATA__</script>
<script>
'use strict';
const $ = id => document.getElementById(id);
const esc = text => String(text).replaceAll('&','&amp;').replaceAll('<','&lt;')
    .replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'",'&#39;');
const {people,transfer} = JSON.parse($('data').textContent);
const hasFirst = people[0].cases[0].first !== null;
const stages = hasFirst ? {before:'基线',first:'首轮',after:'最终回归'} : {before:'基线',after:'首轮'};
const groups = {dev:'诊断组',held:'封存组'};
const kinds = {core:'非探索',extra:'探索'};
const areas = {persona:'角色卡',privacy:'隐私隔离',memo:'本地备忘',task:'约定管理',reward:'奖励回查',
    quiet:'静默与回访',dialogue:'对话理解',feedback:'反馈与偏好',mission:'长程计划',retry:'重试与冲突',
    input:'输入校验',identity:'身份与称呼'};
const states = {before:'修复前失败',after:'修复后失败',fixed:'已修复',lost:'退化',same:'仍失败',
    pass:'修复后已通过',ok:'前后均通过'};
if (hasFirst) Object.assign(states,{first:'首轮失败',revised:'首轮失败后通过',newloss:'首轮通过后退化'});
const errorNames = {invalid:'校验拒绝',conflict:'版本或请求冲突',not_found:'未找到',oversize:'输入过长',
    bad_request:'请求格式错误',forbidden:'禁止访问',unavailable:'服务不可用',unexpected_http:'异常响应',
    missing_prerequisite:'缺少前置条件',rejected_but_mutated:'拒绝后状态仍发生变化',check_invalid:'检查条件无法执行',uncaught:'异常中断'};
const actions = {nickname:'更改称呼',new_session:'开始新会话',create:'新建约定',confirm:'确认草稿',discard:'放弃草稿',
    reschedule:'更改约定日期',done:'完成约定',cancel:'取消约定',quiet:'设置静默',mute_date:'当天静默',
    unmute_date:'取消当天静默',persona_preview:'预览角色',persona_adopt:'采纳角色',persona_edit:'编辑角色',
    persona_delete:'删除角色',persona_switch:'切换角色',erase:'清空手账',feedback:'反馈回复偏好',
    adopt:'采纳偏好',set_style:'设置回复方式',rollback:'撤回偏好',memory_mode:'设置记忆模式',
    plan_draft:'起草计划',plan_accept:'采纳计划',plan_discard:'放弃计划草稿',plan_step:'提交步骤证据',
    plan_revise:'修改计划',plan_pause:'暂停计划',plan_resume:'继续计划',plan_cancel:'取消计划',chat:'发送消息'};
const fields = {id:'对象',enabled:'启用',evidence:'证据',fields:'设定',instruction:'要求',confirm:'确认',
    mode:'模式',name:'名称',original:'原创',request_id:'请求编号',variant:'变体',index:'序号',day:'日期',
    background:'背景',habit:'习惯',tagline:'简介',greeting:'问候',reply:'最后回复',revision:'手账版本',
    nickname:'称呼',tasks:'约定',pending:'待确认草稿',title:'标题',due:'到期日',reward:'奖励',status:'状态',
    messages:'消息',quiet:'全局静默',quiet_dates:'静默日期',today:'当前日期',session:'会话',policy:'偏好',
    version:'版本',scene:'情境',style:'风格',follow:'主动跟进',trace:'回复记录',learnable:'允许学习',
    candidates:'候选偏好',sessions:'会话数',votes:'票数',eligible:'可采纳',can_rollback:'可撤回',
    memory_mode:'记忆模式',studio:'角色工坊',active:'当前角色',card:'角色卡',kind:'类型',roster:'角色列表',
    preview:'预览',has_memo:'有备忘',mission:'计划',steps:'步骤',draft:'草稿',text:'内容',texts:'分步内容',
    calls:'调用数',error:'操作错误',stress:'压力',plan:'规划',chat:'闲聊',spec:'格式',data:'数据',
    first_mes:'问候',post_history_instructions:'历史后指令',system_prompt:'系统提示词'};
const refs = {$today:'当天',$tomorrow:'明天',$after:'后天',$reply:'最近一条助手消息',$active:'当前角色',$stale:'上一版本'};
const words = {listen:'倾听',step:'给出一步建议',ask:'询问意愿',stress:'压力',plan:'规划',chat:'闲聊',
    stable:'稳定',short:'短期',adaptive:'自适应',offline:'离线',...errorNames};
const owns = (o,k) => Object.prototype.hasOwnProperty.call(o,k);
const label = (dict,k) => owns(dict,k) ? dict[k] : k;
function pretty(value) {
    if (value === null) return '空值（null）';
    if (typeof value === 'boolean') return value ? '是（true）' : '否（false）';
    if (typeof value !== 'string') return JSON.stringify(value);
    if (owns(refs,value)) return refs[value];
    const ref = value.match(/^\$(card|task)(\d+)$/);
    if (ref) return `第 ${Number(ref[2])+1} ${ref[1] === 'task' ? '条约定' : '张角色卡'}`;
    if (owns(words,value)) return `${words[value]}（${value}）`;
    return `“${value}”`;
}
function stepText(step) {
    if (typeof step === 'string') return `发送「${step}」`;
    if ('days' in step) return `经过 ${step.days} 天`;
    if ('owner' in step) return step.owner === 'self' ? '切回原用户' : '切到另一位用户';
    if ('export' in step) return `导出角色卡 · ${pretty(step.export)}`;
    if (step.restart) return '重启并打开原手账';
    if (step.retry) return '按原请求编号和版本重试上次写入';
    if (step.read) return '查看当前手账';
    const args = Object.entries(step).filter(([key]) => key !== 'kind')
        .flatMap(([k,v])=>k==='fields' && v && typeof v==='object' ? Object.entries(v) : [[k,v]])
        .map(([k,v]) => `${label(fields,k)} ${pretty(v)}`);
    return [label(actions,step.kind), ...args].join(' · ');
}
function pathName(path) {
    return path.split('.').map(k=>/^\d+$/.test(k) ? `第 ${Number(k)+1} 项` : label(fields,k)).join(' › ');
}
function condition(spec) {
    if (!spec || typeof spec !== 'object' || Array.isArray(spec)) return pretty(spec);
    const ops = {has:'必须包含',lacks:'不得包含',any:'至少包含一项',len:'长度为',min:'数值或长度至少为',
        max:'数值或长度至多为',ne:'不等于',regex:'匹配正则'};
    return Object.entries(spec).map(([op,v]) => label(ops,op)+' '+(Array.isArray(v)
        ? v.map(pretty).join('、') : pretty(v))).join('，');
}
const normalize = s => s.normalize('NFKC').toLowerCase().replace(/[\s，。！？、,.!?“”「」]/g,'');
const failed = o => Object.keys(o).length > 0;
const scenarios = people.flatMap(p => p.cases.map(c => {
    const a = failed(c.before), b = failed(c.after);
    const status = a ? (b ? 'same':'fixed') : (b ? 'lost':'ok');
    const kind = c.exploratory ? 'extra':'core';
    const category = c.issue?.category || (a || b || hasFirst && failed(c.first) ? '未归类' : '');
    const journey = p.journey.slice(0,c.stage);
    const terms = normalize([p.user,p.alias,p.role,p.goal,groups[p.group],kinds[kind],areas[c.area],
        states[status],category,JSON.stringify(c), ...journey.flat().map(stepText),...c.steps.map(stepText),
        ...Object.keys(c.checks).map(pathName)].join('\n'));
    return {...c,p,status,kind,category,terms};
}));
function hasState(c,s) {
    if (!s) return true;
    if (s === 'first') return failed(c.first);
    if (s === 'revised') return failed(c.first) && !failed(c.after);
    if (s === 'newloss') return !failed(c.first) && failed(c.after);
    if (s === 'before') return failed(c.before);
    if (s === 'after') return failed(c.after);
    if (s === 'pass') return !failed(c.after);
    return c.status === s;
}
const tally = (rows,s) => rows.filter(c=>hasState(c,s)).length;
const tag = s => `<span class="tag ${s}">${states[s]}</span>`;
const categories = [...new Set(scenarios.map(c=>c.category).filter(Boolean))].sort((a,b)=>
    tally(scenarios.filter(c=>c.category===b),'after')-tally(scenarios.filter(c=>c.category===a),'after'));
function summaryTable(field,choices) {
    const head = ['分组','场景',...Object.values(stages).map(k=>k.replace('最终回归','回归')+'通过'),'末轮失败'].map(v=>`<th scope="col">${v}</th>`).join('');
    const body = Object.entries(choices).map(([k,v]) => {
        const rows = scenarios.filter(c=>c[field]===k || (field==='group' && c.p.group===k));
        const n = rows.length, residual = tally(rows,'after');
        const link = `data-${field}="${esc(k)}"`;
        return `<tr><td><button ${link}>${esc(v)}</button></td><td>${n}</td>
            ${Object.keys(stages).map(s=>`<td>${n-tally(rows,s)}</td>`).join('')}
            <td>${residual ? `<button ${link} data-state="after" class="bad" aria-label="${esc(v)}修复后失败 ${residual} 例">${residual}</button>` : 0}</td></tr>`;
    }).join('');
    return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}
function overview() {
    const n = scenarios.length, before = tally(scenarios,'before'), after = tally(scenarios,'after');
    $('score').innerHTML = `<span>${n-before} / ${n}　→　<strong>${n-after} / ${n}</strong></span>`;
    const held = scenarios.filter(c=>c.p.group==='held');
    const first = hasFirst ? 'first' : 'after';
    const fixed = held.filter(c=>failed(c.before) && !failed(c[first])).length;
    const lost = held.filter(c=>!failed(c.before) && failed(c[first])).length;
    $('rounds').innerHTML = `<b>首次揭盲</b>　封存组共 ${held.length} 例，基线通过 ${held.length-tally(held,'before')} 例，
        首轮通过 ${held.length-tally(held,first)} 例。修复 ${fixed} 例，退化 ${lost} 例。` +
        (hasFirst ? `揭盲后的修复只作回归检查。上方比较基线与最终回归。
        <div class="row gap"><button data-state="first">首轮失败 ${tally(scenarios,'first')} 例</button>
        <button data-state="revised">后续修复 ${tally(scenarios,'revised')} 例</button>
        <button data-state="newloss">后续退化 ${tally(scenarios,'newloss')} 例</button></div>` : '');
    $('profile-note').textContent = '数字依次为'+Object.values(stages).join('、')+'的通过数。每格对应一个场景，按编号排列，颜色对比基线与末轮。选择用户可查看前置旅程、操作和判定。';
    $('totals').innerHTML = ['before','fixed','lost','same'].map(s => `<button data-state="${s}">${states[s]}
        <b class="${s==='fixed'?'good':s==='before'?'':'bad'}">${tally(scenarios,s)} 例</b></button>`).join('');
    const users = new Set(scenarios.filter(c=>failed(c.after)).map(c=>c.p.user)).size;
    $('residual').innerHTML = `修复后还有 <b class="bad">${after} 例</b> 未通过，涉及 ${users} 位模拟用户。`;
    $('groups').innerHTML = summaryTable('group',groups);
    $('kinds').innerHTML = summaryTable('kind',kinds);
    $('issues').innerHTML = summaryTable('category',Object.fromEntries(categories.map(v=>[v,v])));
}
function profiles(group='') {
    $('cohorts').innerHTML = Object.entries({'':'全部用户',...groups}).map(([k,v])=>
        `<button data-cohort="${k}" aria-pressed="${group===k}">${v}</button>`).join('');
    $('legend').innerHTML = ['ok','fixed','same','lost'].map(tag).join('');
    $('profiles').innerHTML = people.filter(p=>!group||p.group===group).map(p=>{
        const rows = scenarios.filter(c=>c.p===p);
        const n=rows.length, after=tally(rows,'after');
        const track=rows.map(c=>`<i class="${c.status}" title="${esc(c.id+' '+c.title+' · '+states[c.status])}"></i>`).join('');
        return `<article><div class="row spread"><h3><span class="mono">${esc(p.user)}</span>　${esc(p.alias)}</h3>
            <span class="chip">${groups[p.group]}</span></div>
            <small>${esc(p.role)}</small><p class="gap">${esc(p.goal)}</p>
            <details><summary>查看完整主旅程 · ${p.journey.length} 个阶段</summary>
            <small>起始日期　${esc(p.start)}</small>${timeline(p).chapters}</details>
            <div class="track" aria-hidden="true">${track}</div>
            <div class="row spread"><b>${Object.keys(stages).map(s=>n-tally(rows,s)).join(' → ')} / ${n}</b><div class="row">
            ${after ? `<button class="bad" data-person="${esc(p.user)}" data-state="after">未解决 ${after} 例</button>` : '<small>本轮全部通过</small>'}
            <button data-person="${esc(p.user)}">查看全部 →</button></div></div></article>`;
    }).join('');
}
const filters = ['person','state','area','priority','group','kind','category'];
function options(id,items) {
    $(id).innerHTML = Object.entries({'':'全部',...items}).map(([k,v])=>
        `<option value="${esc(k)}">${esc(v)}</option>`).join('');
}
function initFilters() {
    options('person',Object.fromEntries(people.map(p=>[p.user,p.user+' · '+p.alias])));
    options('state',states);
    options('area',areas);
    options('priority',{P0:'P0 · 风险',P1:'P1 · 功能',P2:'P2 · 体验'});
    options('group',groups);
    options('kind',kinds);
    options('category',Object.fromEntries(categories.map(v=>[v,v])));
    for (const id of filters) $(id).onchange = ()=>search();
    $('query').oninput = ()=>search();
    $('clear').onclick = ()=>reset();
}
const pageSize = 8;
let results = [], index = 0;
function reset(params={},key='') {
    $('query').value = '';
    for (const id of filters) $(id).value = params[id] || '';
    search(key);
}
function search(key='') {
    const f = Object.fromEntries(filters.map(id=>[id,$(id).value]));
    const terms = $('query').value.split(/\s+/).map(normalize).filter(Boolean);
    results = scenarios.filter(c=>
        (!f.person || c.p.user===f.person) && (!f.priority || c.priority===f.priority) &&
        (!f.area || c.area===f.area) && (!f.kind || c.kind===f.kind) &&
        (!f.group || c.p.group===f.group) && (!f.category || c.category===f.category) &&
        hasState(c,f.state) && terms.every(term=>c.terms.includes(term)));
    $('count').textContent = `匹配 ${results.length} 例 · 末轮失败 ${tally(results,'after')} 例`;
    selectCase(Math.max(0,results.findIndex(c=>c.id===key)));
}
function timeline(person,stage=person.journey.length,steps=[]) {
    const day = new Date(person.start+'T00:00:00Z');
    const date = ()=>day.toISOString().slice(0,10);
    function stepsHtml(steps) {
        return '<ol>'+steps.map(step=>{
            let when = '';
            if (typeof step==='object' && 'days' in step) {
                day.setUTCDate(day.getUTCDate()+step.days);
                when = '，来到 '+date();
            }
            return `<li>${esc(stepText(step)+when)}</li>`;
        }).join('')+'</ol>';
    }
    const journey = person.journey.slice(0,stage);
    const chapters = journey.map((steps,i)=>`<h4 class="gap">第 ${i+1} 阶段</h4>${stepsHtml(steps)}`).join('');
    return {journey,chapters,start:date(),branch:stepsHtml(steps)};
}
function pathHtml(path) {
    return `${esc(pathName(path))} <code>${esc(path)}</code>`;
}
function outcomeHtml(name,outcome,last) {
    const ok = !failed(outcome);
    const heading = `<h4 class="${ok?'good':'bad'}">${name} · ${ok?'通过':'失败'}</h4>`;
    let body;
    if (ok) body = '<p>操作和终点检查均符合预期。</p>';
    else if (outcome.mismatch) {
        body = Object.entries(outcome.mismatch).map(([path,o])=>`<strong>${pathHtml(path)}</strong>
            <p>预期　${esc(condition(o.expected))}</p>
            <p class="bad">实测　${esc(pretty(o.actual))}</p>`).join('');
    } else {
        const pos = outcome.step ? `第 ${esc(outcome.step)} 步` : '终点检查';
        const expected = owns(outcome,'expected') ?
            `<p>预期　${outcome.step!==last || outcome.expected===null?'操作成功':esc(pretty(outcome.expected))}</p>` : '';
        body = `<strong>${pos}中断 ${esc(outcome.field||'')}</strong>${expected}
            <p class="bad">实测　${esc(pretty(outcome.error))} ${esc(outcome.exception||'')}</p>`;
    }
    return `<div class="result${ok?'':' failed'}">${heading}${body}</div>`;
}
function explain(c) {
    const issue = c.issue;
    if (issue) return `<div class="strap${failed(c.after)?' warn':''}">
        <b>${esc(issue.category)}</b>　${esc(issue.status||'')}<p>${esc(issue.reason||'')}</p></div>`;
    const outcome = [c.after,c.first,c.before].find(o=>o && failed(o));
    if (outcome) {
        const problem = outcome.mismatch ? `检查未满足，涉及${Object.keys(outcome.mismatch).map(pathName).join('、')}` :
            `操作或检查中断，返回${label(errorNames,outcome.error)}`;
        return `<div class="strap warn">${esc(problem)}。下方列出各轮记录，原因尚未归类。</div>`;
    }
    return `<div class="strap">${c.exploratory?'本例满足探索性预期。':'本例各轮均符合判定。'}${c.checks.error?
        '末步应拒绝操作并保持手账状态不变。':'所有操作应成功，随后核对分支终点。'}</div>`;
}
function detailHtml(c) {
    const {journey,chapters,start,branch} = timeline(c.p,c.stage,c.steps);
    const checks = Object.entries(c.checks).map(([k,v])=>`<li>${pathHtml(k)}　${esc(condition(v))}</li>`).join('');
    const raw = {start:c.p.start,journey,steps:c.steps,expect:c.checks};
    for (const s of Object.keys(stages)) raw[s]=c[s];
    return `<div class="row spread"><div class="row"><a class="mono" href="#${c.id}" title="本场景的固定链接">${c.id}</a>
        ${tag(c.status)} <small>${index+1} / ${results.length}</small></div>
        <div class="row"><button id="prev" ${index===0?'disabled':''}>上一例</button>
        <button id="next" ${index+1===results.length?'disabled':''}>下一例</button></div></div>
        <h2 class="gap">${esc(c.title)}</h2>
        <small>${groups[c.p.group]}　·　${kinds[c.kind]}　·　${areas[c.area]}　·　${c.priority}</small>
        ${explain(c)}
        <h3>${esc(c.p.alias)}　<small>${esc(c.p.role)}</small></h3><p>${esc(c.p.goal)}</p>
        ${c.stage?`<details><summary>前置主旅程 · 从 ${esc(c.p.start)} 起完成 ${c.stage} 个阶段</summary>${chapters}</details>`:
        `<p class="note">从 ${esc(c.p.start)} 的空白手账开始，没有前置步骤。</p>`}
        <div class="block"><h3>本次操作　<small>从 ${start} 开始</small></h3>${branch}</div>
        <div class="block"><h3>预期</h3>
        <p class="note">${c.checks.error?'最后一步应被拒绝且无副作用，其余操作应成功。':'每步操作均应成功。'}以下条件须在分支结束时同时满足。</p>
        <ul>${checks}</ul></div>
        <div class="block"><h3>各轮实测</h3><p class="note">通过时仅保存判定。失败时列出不一致的字段或中断步骤，过长实测值按原记录截取。</p>
        <div class="twos gap">${Object.entries(stages).map(([s,name])=>outcomeHtml(name,c[s],c.steps.length)).join('')}</div></div>
        <details><summary>展开原始步骤、断言和结果</summary><pre>${esc(JSON.stringify(raw,null,2))}</pre></details>
        <div class="row spread block"><button id="back">返回列表</button><a href="#${c.id}">场景固定链接</a></div>`;
}
function selectCase(i,focus=false) {
    index = i;
    const page = Math.floor(i/pageSize), start = page*pageSize, count = Math.ceil(results.length/pageSize);
    $('prevPage').disabled = page===0;
    $('nextPage').disabled = page+1>=count;
    $('page').textContent = `${count?page+1:0} / ${count} 页`;
    $('list').innerHTML = results.slice(start,start+pageSize).map((c,j)=>`
        <button data-index="${start+j}" aria-pressed="${i===start+j}">
        <span class="row spread"><b class="mono">${c.id} · ${esc(c.p.alias)}</b>${tag(c.status)}</span>
        ${esc(c.title)}<small>${c.priority} · ${areas[c.area]} · ${kinds[c.kind]}</small></button>`).join('');
    if (!results.length) {
        $('detail').innerHTML = '<p class="empty">没有匹配的场景。请减少关键词或清空筛选。</p>';
        return;
    }
    $('detail').innerHTML = detailHtml(results[i]);
    $('prev').onclick = ()=>selectCase(i-1,true);
    $('next').onclick = ()=>selectCase(i+1,true);
    $('back').onclick = ()=>$('list').querySelector('[aria-pressed=true]').focus();
    const chosen = $('list').querySelector('[aria-pressed=true]');
    $('list').scrollTop = chosen.offsetTop-chosen.parentElement.offsetTop-4;
    if (focus) {
        $('detail').focus({preventScroll:true});
        $('detail').scrollIntoView({block:'start'});
    }
}
const transferStages = {before:'基线',first:'首轮',blind:'迁移首测',after:'最终回归'};
const probes = transfer.flatMap(p=>p.cases.map(c=>({...c,p,
    terms:normalize([c.id,p.alias,c.title,c.area,areas[c.area],...c.steps.map(stepText)].join(' '))})));
const probeTests = {
    blind:c=>failed(c.blind),
    after:c=>failed(c.after),
    lost:c=>!failed(c.first) && failed(c.blind),
    gain:c=>failed(c.first) && !failed(c.blind)
};
let matches = [];
function showProbe(i) {
    const c = matches[i];
    $('transfer-pick').value = c?.id || '';
    $('transfer-count').textContent = `${c?i+1:0} / ${matches.length} 例`;
    $('transfer-prev').disabled = !c || i===0;
    $('transfer-next').disabled = !c || i+1===matches.length;
    $('transfer-prev').onclick = ()=>showProbe(i-1);
    $('transfer-next').onclick = ()=>showProbe(i+1);
    if (!c) {
        $('transfer-detail').innerHTML = '<p class="empty">没有匹配的新题，请清空筛选后重试。</p>';
        return;
    }
    const changed = probeTests.lost(c) ? '首测退化' : probeTests.gain(c) ? '首测修复' :
        failed(c.blind) ? '首测未过' : '首测通过';
    const checks = Object.entries(c.checks).map(([k,v])=>`<li>${pathHtml(k)}　${esc(condition(v))}</li>`).join('');
    $('transfer-detail').innerHTML = `<div class="row"><a class="mono" href="#${esc(c.id)}">${esc(c.id)}</a>
        <span class="tag ${failed(c.blind)?'lost':'fixed'}">${changed}</span>
        <small>${esc(c.p.alias)} · ${esc(areas[c.area])} · ${esc(c.priority)} · ${c.exploratory?'探索':'非探索'}</small></div>
        <h2 class="gap">${esc(c.title)}</h2>
        <div class="twos block"><div><h3>本次操作　<small>从 ${esc(c.p.start)} 开始</small></h3>
        ${timeline(c.p,0,c.steps).branch}</div><div><h3>终点预期</h3><ul>${checks}</ul></div></div>
        <h3 class="block">各轮实测</h3>
        <div class="twos gap">${Object.entries(transferStages).map(([k,v])=>outcomeHtml(v,c[k],c.steps.length)).join('')}</div>`;
}
function findProbes(key='') {
    const filter = probeTests[$('transfer-filter').value];
    const terms = $('transfer-query').value.split(/\s+/).map(normalize).filter(Boolean);
    matches = probes.filter(c=>(!filter || filter(c)) && terms.every(t=>c.terms.includes(t)));
    $('transfer-pick').innerHTML = matches.map(c=>`<option value="${esc(c.id)}">${esc(c.id+' · '+c.title)}</option>`).join('');
    $('transfer-pick').disabled = !matches.length;
    showProbe(Math.max(0,matches.findIndex(c=>c.id===key)));
}
function resetProbes(key='') {
    $('transfer-filter').value = '';
    $('transfer-query').value = '';
    findProbes(key);
}
function initTransfer() {
    const notes = {before:'__BASE__',first:'__FIRST__',blind:'__BLIND__',after:'揭盲后'};
    const passed = k=>probes.filter(c=>!failed(c[k])).length;
    const count = k=>probes.filter(probeTests[k]).length;
    $('transfer-stats').innerHTML = Object.entries(transferStages).map(([k,v])=>
        `<div class="${k}">${v}<b>${passed(k)} / ${probes.length}</b><small>${notes[k]}</small></div>`).join('');
    $('transfer-change').innerHTML = `首轮通过 ${passed('first')} 例，迁移首测通过 ${passed('blind')} 例。
        两版逐题对照，修复 ${count('gain')} 例，<b>退化 ${count('lost')} 例</b>。
        <button id="transfer-loss">查看首测退化 →</button>`;
    options('transfer-filter',{blind:`首测未过 ${count('blind')}`,after:`最终未过 ${count('after')}`,
        lost:`首测退化 ${count('lost')}`,gain:`首测修复 ${count('gain')}`});
    $('transfer-loss').onclick = ()=>{
        $('transfer-filter').value = 'lost';
        $('transfer-query').value = '';
        findProbes();
        $('transfer-detail').scrollIntoView({block:'start'});
    };
    $('transfer-pick').onchange = e=>showProbe(e.target.selectedIndex);
    $('transfer-filter').onchange = ()=>findProbes();
    $('transfer-query').oninput = ()=>findProbes();
    $('transfer-reset').onclick = ()=>resetProbes();
    resetProbes();
}
function route() {
    const key = location.hash.slice(1);
    const direct = scenarios.some(c=>c.id===key);
    const probeLink = probes.some(c=>c.id===key);
    const view = probeLink || key==='transfer' ? 'transfer' :
        direct || key==='cases' ? 'cases' : key==='people' ? 'people' : 'overview';
    for (const a of document.querySelectorAll('nav a')) {
        const id = a.hash.slice(1);
        $(id).hidden = view!==id;
        if (view===id) a.setAttribute('aria-current','page');
        else a.removeAttribute('aria-current');
    }
    if (probeLink) {
        resetProbes(key);
        $('transfer-detail').scrollIntoView({block:'start'});
    } else if (direct) {
        reset({},key);
        $('detail').scrollIntoView({block:'start'});
    } else window.scrollTo(0,0);
}
$('links').hidden = !['http:','https:'].includes(location.protocol);
$('prevPage').onclick = ()=>selectCase((Math.floor(index/pageSize)-1)*pageSize);
$('nextPage').onclick = ()=>selectCase((Math.floor(index/pageSize)+1)*pageSize);
document.addEventListener('click',event=>{
    const b = event.target.closest('button');
    if (!b) return;
    if ('cohort' in b.dataset) profiles(b.dataset.cohort);
    else if ('index' in b.dataset) selectCase(Number(b.dataset.index),true);
    else if (filters.some(k=>k in b.dataset)) {
        reset(b.dataset);
        location.hash='cases';
    }
});
overview();
profiles();
initFilters();
initTransfer();
reset();
window.addEventListener('hashchange',route);
route();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
