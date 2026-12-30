'use strict';

const $ = id => document.getElementById(id);
const send = eventSender(window.fetch.bind(window), () => crypto.randomUUID(), 45000);
const modes = {offline: '本地拆解', single: '模型规划', review: '规划与复核', fallback: '已回退'};
const stages = {draft: '待确认', active: '进行中', paused: '已暂停', done: '已完成', cancelled: '已取消'};
const examples = [
  '准备一场五分钟的项目答辩',
  '设计一次可复现的论文实验',
  '复习易错题，做一次独立练习'
];
let state;
let busy = false;
let pendingAction;

function element(tag, text, cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function button(label, onClick, cls) {
  const b = element('button', label, cls);
  b.type = 'button';
  b.addEventListener('click', () => { if (!busy) onClick(); });
  return b;
}
function ongoing(plan) {
  return plan && (plan.status === 'active' || plan.status === 'paused');
}
function setBusy(value, text) {
  busy = value;
  $('plan').setAttribute('aria-busy', String(busy));
  for (const el of document.querySelectorAll('button,textarea,input')) {
    const unavailableMode = el.name === 'mode' && el.value !== 'offline' && !state?.model;
    el.disabled = busy || unavailableMode;
  }
  $('status').textContent = text;
}

function error(message) {
  const box = $('ask').open ? $('dialog-warning') : $('notice');
  box.hidden = false;
  box.textContent = message;
}
async function load() {
  const result = await fetch('/api/state', {cache: 'no-store'});
  if (!result.ok) throw new Error();
  return result.json();
}
async function request(kind, args = {}) {
  if (busy || (kind && !state)) return;
  const model = args.mode && args.mode !== 'offline';
  setBusy(true, model ? '正在等待模型返回草稿…' : '正在同步手账…');
  $('notice').hidden = $('dialog-warning').hidden = true;
  let status = '同步未完成';
  try {
    if (!kind) {
      state = await load();
    } else {
      const {res, data} = await send({kind, revision: state.revision, ...args});
      if (res.status === 409) {
        state = await load();
        $('ask').close();
        render();
        error('手账已更新。请核对当前计划，再决定是否重新操作。');
        status = '已同步最新内容';
        return;
      }
      if (!res.ok) {
        error(data.error || '操作未完成，请重新同步。');
        return;
      }
      state = data;
    }
    $('ask').close();
    render();
    if (kind) $('headline').focus();
    status = state.model ? '已连接手账 · 模型规划可选' : '已连接手账 · 本地规划';
  } catch {
    error('无法确认手账状态。请检查本地服务并重新同步，确认进度后再试。');
  } finally {
    setBusy(false, status);
  }
}

function ask(kind, title, detail, label, args = {}, danger = false) {
  if (busy) return;
  pendingAction = {kind, args};
  const record = kind === 'plan_step';
  $('question').textContent = title;
  $('detail').textContent = detail;
  $('confirm').textContent = label;
  $('confirm').className = danger ? 'danger outline' : 'primary';
  $('dialog-warning').hidden = true;
  $('entry').hidden = !record;
  $('evidence').required = record;
  $('evidence').value = '';
  $('ask').showModal();
  (record ? $('evidence') : $('close')).focus();
}

function renderHeader(m, finished, steps) {
  const controls = $('controls');
  controls.replaceChildren();
  let title = '这次，想一起完成什么？';
  let kicker = '从一个目标开始';
  let description = '把目标拆成几步。每次回来，我们就从上次停下的地方继续。';
  if (m) {
    const draft = m.draft;
    const reached = finished.length + ' / ' + steps.length + ' 步';
    kicker = stages[m.status] + '　·　已完成 ' + reached;
    title = m.title;
    if (draft) {
      const revised = m.steps.length > 0;
      kicker = (revised ? '计划调整' : '新计划') + '　·　待确认';
      description = revised
        ? '已完成的 ' + finished.length + ' 步和记录会保留。确认后更新剩下的 ' + draft.texts.length + ' 步。'
        : '先看看下面的 ' + draft.texts.length + ' 步是否合适。确认后就可以开始。';
      controls.append(
        button('确认草稿', () => ask('plan_accept', revised ? '更新剩余步骤？' : '确认这份计划？',
          m.title + '\n\n' + draft.texts.map((s, i) => (finished.length + i + 1) + '. ' + s).join('\n') +
          (m.status === 'paused' ? '\n\n确认后仍保持暂停。' : ''), '确认采用'), 'primary'),
        button('放弃草稿', () => ask('plan_discard', '放弃这份草稿？',
          revised ? '原计划和完成记录保持不变。' : '放弃后需要重新生成计划。', '确认放弃', {}, true), 'outline')
      );
    } else if (ongoing(m)) {
      const current = steps[finished.length];
      const paused = m.status === 'paused';
      title = current.text;
      description = '目标 · ' + m.title;
      kicker = (paused ? '暂停在第 ' : '下一步 · 第 ') + (finished.length + 1) + ' 步　/　共 ' + steps.length + ' 步';
      if (paused) {
        controls.append(button('继续计划', () => request('plan_resume'), 'primary'));
      } else {
        controls.append(
          button('记录完成', () => ask('plan_step', '完成这一步', current.text, '确认完成'), 'primary'),
          button('暂停计划', () => request('plan_pause'), 'outline')
        );
      }
      controls.append(button('调整计划', () => $('goal').focus(), 'link'));
    } else {
      description = m.status === 'done' ? '这次约好的每一步都走完了。完成记录还在这里。'
        : '计划已经结束。下方保留着走过的步骤和完成记录。';
      controls.append(button('开始新计划', () => $('goal').focus(), 'outline'));
    }
  }
  $('kicker').textContent = kicker;
  $('headline').textContent = title;
  $('summary').textContent = description;
}

function renderTimeline(m, finished, steps) {
  $('schedule').hidden = !m;
  if (!m) {
    $('steps').replaceChildren();
    $('previous-list').replaceChildren();
    $('manage').replaceChildren();
    return;
  }
  $('steps-title').textContent = m.draft ? '核对步骤' : '计划步骤';
  $('version').textContent = m.version ? '版本 ' + m.version + ' · 已完成 ' + finished.length + ' 步' : '等待首次确认';
  $('steps').replaceChildren(...steps.map((step, i) => {
    const done = Boolean(step.evidence);
    const next = !m.draft && ongoing(m) && i === finished.length;
    const li = element('li', undefined, done ? 'done' : next ? 'next' : '');
    const tag = done ? '已完成' : m.draft ? '草稿' : next ? (m.status === 'paused' ? '已暂停' : '下一步') :
      m.status === 'cancelled' ? '已取消' : '待完成';
    if (next) li.setAttribute('aria-current', 'step');
    li.append(element('span', String(i + 1).padStart(2, '0'), 'index'), element('span', tag, 'tag'),
              element('p', step.text));
    if (done) {
      const details = element('details');
      details.append(element('summary', '查看完成记录'), element('p', step.evidence));
      li.append(details);
    }
    return li;
  }));
  $('previous').hidden = !m.draft || !m.steps.length;
  $('previous').open = false;
  $('previous-list').start = finished.length + 1;
  $('previous-list').replaceChildren(...m.steps.slice(finished.length).map(s => element('li', s.text)));
  $('manage').replaceChildren();
  if (!m.draft && ongoing(m)) {
    $('manage').append(button('取消计划', () => ask('plan_cancel', '确认取消计划？',
      '取消后不能恢复。已完成的记录会保留到下一份计划建立前。', '确认取消', {}, true), 'danger'));
  }
}

function showPrivacy() {
  const mode = $('compose-plan').elements.mode.value;
  $('privacy').classList.toggle('sending', mode !== 'offline');
  $('privacy').textContent = mode === 'offline'
    ? '本地拆解不会请求模型。' + (state.model ? '' : '配置模型服务后可选择其他方式。')
    : '提交时将向配置的模型发送目标' + (ongoing(state.mission) ? '、修改要求、未完成步骤及已完成步数' : '') +
      '，不会附带完成记录或其他聊天。' +
      (mode === 'review' ? '候选步骤还会交给模型在新上下文中复核，最多尝试两次请求。' : '最多尝试一次请求。');
}
function render() {
  const m = state.mission;
  $('owner-name').textContent = state.studio.card.name;
  document.title = state.studio.card.name + ' · 长程计划';
  const finished = m ? m.steps.filter(s => s.evidence) : [];
  const steps = !m ? [] : m.draft ? [...finished, ...m.draft.texts.map(text => ({text}))] : m.steps;
  renderHeader(m, finished, steps);
  renderTimeline(m, finished, steps);
  const editing = Boolean(ongoing(m));
  $('layout').classList.toggle('editing', Boolean(m));
  $('compose-plan').hidden = Boolean(m?.draft);
  $('editor-title').textContent = editing ? '调整剩余步骤' : '新计划';
  $('prompt').textContent = editing ? '希望怎样调整？已完成的步骤和记录会保留。' : '想实现什么目标？';
  $('goal').maxLength = editing ? 300 : 80;
  $('goal').placeholder = editing ? '例如，把剩下的练习分得更细，每次只练一个问题。' : '例如，下周前准备好一场五分钟的项目答辩。';
  $('propose').textContent = editing ? '生成调整草稿' : '生成草稿';
  $('compose-plan').reset();
  showPrivacy();
  $('examples').hidden = Boolean(m);
  $('source').hidden = !m?.draft;
  $('source-stats').replaceChildren();
  $('review').replaceChildren();
  if (m?.draft) {
    const d = m.draft;
    $('source-stats').replaceChildren(element('dt', '实际方式'), element('dd', modes[d.mode] || d.mode),
      element('dt', '模型调用尝试'), element('dd', d.calls + ' 次'));
    if (d.review) $('review').append(element('p', '复核意见 · ' + d.review));
    for (const message of d.warnings) $('review').append(element('p', message, 'warning'));
  }
  $('log').hidden = !m;
  $('history').replaceChildren(...[...(m?.history || [])].reverse().map(s => element('li', s)));
  $('history').scrollTop = 0;
  $('plan').hidden = false;
}

$('reload').addEventListener('click', () => request());
$('compose-plan').addEventListener('change', showPrivacy);
$('compose-plan').addEventListener('submit', event => {
  event.preventDefault();
  const form = event.currentTarget;
  if (!state || busy || state.mission?.draft) return;
  const text = $('goal').value.trim();
  if (!text) return error('请先写下你的想法。');
  const mode = form.elements.mode.value;
  const editing = ongoing(state.mission);
  const kind = editing ? 'plan_revise' : 'plan_draft';
  const args = editing ? {instruction: text, mode} : {title: text, mode};
  if ((state.mission && !editing) || mode !== 'offline') {
    const warning = state.mission && !editing ? '新草稿将替换上一份计划及其完成记录。\n\n' : '';
    ask(kind, editing ? '确认调整要求' : '确认新目标', warning + text + '\n\n' + $('privacy').textContent, '生成草稿', args);
  } else request(kind, args);
});
$('approval').addEventListener('submit', event => {
  event.preventDefault();
  if (busy || !pendingAction) return;
  const {kind, args} = pendingAction;
  if (kind === 'plan_step') {
    args.evidence = $('evidence').value.trim();
    if (!args.evidence) return error('请先写一条完成记录。');
  }
  request(kind, args);
});
$('ask').addEventListener('cancel', event => { if (busy) event.preventDefault(); });
$('close').addEventListener('click', () => $('ask').close());
$('ask').addEventListener('close', () => {
  pendingAction = null;
  $('evidence').value = '';
});
$('suggestions').append(...examples.map(example => button(example, () => {
  $('goal').value = example;
  $('goal').focus();
})));
request();
