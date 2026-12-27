'use strict';

const $ = id => document.getElementById(id);
const scenes = {stress: '受挫时', plan: '推进计划时', chat: '日常聊天时'};
const styles = {listen: '只倾听', ask: '先问意愿', step: '给一小步'};
const modes = {model: '模型生成', offline: '离线回复', fallback: '已改用离线回复'};
const firstTry = '今天面试没过，有点难过';
const secondTry = '又失败了，真沮丧';
const appointment = '约好明天练自我介绍，完成后吃蛋糕卷';
let state = null;
let renderedId = null;
const currentName = () => state?.studio?.card?.name || '流萤';
let busy = false;
let guide = null;
let formAction = null;
const postEvent = eventSender(window.fetch.bind(window), () => crypto.randomUUID());

// Keep user and model text as text, including data shown in dialogs and traces.
function node(tag, text, cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function button(text, action, cls) {
  const b = node('button', text, cls);
  b.type = 'button';
  b.addEventListener('click', () => { if (!busy) action(); });
  return b;
}
function note(text) { return node('p', text, 'note'); }
function updateSend() {
  $('send').disabled = busy || !state || !$('draft').value.trim();
}
function setBusy(value, kind) {
  busy = value;
  $('app').setAttribute('aria-busy', String(busy));
  $('draft').readOnly = busy;
  document.querySelectorAll('button').forEach(b => {
    b.disabled = busy || (!state && !['refresh', 'hide-error'].includes(b.dataset.do));
  });
  $('mode').textContent = busy ? (kind === 'chat' ? currentName() + '正在回应…' : '正在同步…') :
    !state ? '暂时无法连接' : state.model ? '已配置模型接口 · 对话将发送至模型' : '离线体验 · 本地规则回复';
  updateSend();
}
function alertUser(message) {
  if ($('modal').open) {
    $('form-error').hidden = false;
    $('form-error').textContent = message;
  } else {
    $('error').hidden = false;
    $('error-text').textContent = message;
  }
}
async function request(kind, args = {}) {
  if (busy || (kind && !state)) return false;
  setBusy(true, kind);
  $('error').hidden = $('form-error').hidden = true;
  try {
    const {res, data} = kind
      ? await postEvent({kind, revision: state.revision, ...args})
      : {res: await fetch('/api/state', {cache: 'no-store'})};
    if (res.status === 409) {
      $('modal').close();
      const fresh = await fetch('/api/state', {cache: 'no-store'});
      if (!fresh.ok) throw Error();
      state = await fresh.json();
      guide = null;
      render();
      alertUser('手账已变更。已同步最新内容，请确认后再操作。');
      return false;
    }
    const body = kind ? data : await res.json();
    if (!res.ok) {
      alertUser(body.error || '操作未完成，请重新同步。');
      return false;
    }
    state = body;
    if (kind === 'erase' || kind === 'chat') $('draft').value = '';
    if (kind === 'erase' || !kind || (guide?.type === 'task' &&
        ['confirm', 'discard', 'new_session'].includes(kind))) guide = null;
    if (['new_session', 'chat', 'erase', 'done'].includes(kind)) selectView('chat');
    $('modal').close();
    render(kind);
    if (kind === 'chat') $('draft').focus({preventScroll: true});
    return true;
  } catch {
    alertUser('无法确认手账状态，请检查本地服务并重新同步后再试。');
    return false;
  } finally {
    setBusy(false);
  }
}

function renderMessage(msg) {
  const item = node('article', undefined, msg.role);
  if (msg.role === 'assistant') {
    const name = node('h3', currentName());
    const image = $('avatar').cloneNode(true);
    image.removeAttribute('id');
    name.prepend(image);
    item.append(name);
  }
  item.append(node('p', msg.content));
  if (msg.edit_scene === 'plan') item.append(button('查看计划偏好', () => editPreference('plan')));
  const t = msg.trace;
  if (!t) return item;
  const meta = node('div', undefined, 'trace');
  meta.append(node('span', [scenes[t.scene], styles[t.style], modes[t.mode]].filter(Boolean).join(' · ')));
  const detail = node('details');
  detail.append(node('summary', '为什么这样答？'), node('p', t.reason));
  if (Number.isInteger(t.version)) detail.append(node('p', '回复 #' + msg.id + ' · 当时的偏好 v' + t.version));
  if (t.sources?.length) detail.append(node('p', '引用资料　' + t.sources.join('、')));
  for (const warning of t.warnings || []) detail.append(node('p', warning, 'warning'));
  meta.append(detail);
  item.append(meta);
  if (t.learnable) {
    const feedback = node('div', undefined, 'feedback');
    feedback.append(node('span', t.feedback ? '已反馈' : '下次希望我'));
    for (const [style, label] of Object.entries(styles)) {
      const choice = button(label, () => request('feedback', {id: msg.id, style}));
      choice.setAttribute('aria-pressed', String(t.feedback === style));
      feedback.append(choice);
    }
    item.append(feedback);
  }
  return item;
}
function describeTask(task) {
  const duplicate = task.id && state.tasks.some(t => t.id !== task.id && t.title === task.title);
  return (duplicate ? '#' + task.id + ' · ' : '') + task.title +
    (task.reward ? ' · 完成后' + task.reward : '');
}
function renderTask(task) {
  const open = task.status === 'open';
  const item = node('article', undefined, 'task');
  if (!open) item.classList.add('closed');
  if (open && task.due <= state.today) item.classList.add('due');
  const when = task.due === state.today ? '今天' : task.due < state.today ? '已到期' : '';
  const tag = open ? when : task.status === 'done' ? '已完成' : '已取消';
  const time = node('time', task.due + (tag ? ' · ' + tag : ''));
  time.dateTime = task.due;
  item.append(time, node('p', describeTask(task)));
  if (open) {
    const actions = node('div');
    actions.append(
      button('完成', () => confirmTask('done', task)),
      button('改期', () => editTask(task)),
      button('取消约定', () => confirmTask('cancel', task))
    );
    item.append(actions);
  }
  return item;
}
function renderTasks() {
  const sorted = [...state.tasks].sort((a, b) => a.due.localeCompare(b.due));
  const open = sorted.filter(t => t.status === 'open');
  const past = sorted.filter(t => t.status !== 'open').reverse();
  $('tasks').replaceChildren(...open.map(renderTask));
  if (!open.length) {
    const empty = node('div', undefined, 'empty');
    empty.append(node('p', '这一页，还留着空白。'), note('试着对我说「约好明天练自我介绍」。'));
    $('tasks').append(empty);
  }
  if (past.length) {
    const history = node('details');
    history.append(node('summary', '往日记录 · ' + past.length), ...past.map(renderTask));
    $('tasks').append(history);
  }
  $('pending').replaceChildren();
  $('pending').hidden = !state.pending;
  if (state.pending) {
    const review = state.pending.needs_review;
    $('pending').append(
      node('span', (review ? '需核对原稿' : '待确认') + ' · ' + state.pending.due + '　' + describeTask(state.pending)),
      button('编辑草稿', editDraft, review ? 'primary' : ''),
      button('放弃', () => request('discard'))
    );
    if (!review) $('pending').append(button('记下约定', () => request('confirm'), 'primary'));
  }
  $('quiet').setAttribute('aria-checked', String(state.quiet_default));
  const reasons = [];
  if (state.quiet_default) reasons.push('长期开关');
  if (state.quiet_session) reasons.push('本段对话');
  if (state.quiet_dates.includes(state.today)) reasons.push('今日设置');
  $('quiet-hint').textContent = state.quiet
    ? reasons.join('、') + '生效，当前不会主动跟进。切换长期开关会保留临时设置。'
    : '只在你回来打招呼时问起到期约定，每天、每段对话各至多一次。';
  $('exceptions').replaceChildren(...state.quiet_dates.map(day => {
    const row = node('div', undefined, 'row preference');
    row.append(note(day + ' · 单日免打扰'), button('移除', () =>
      dialog('移除单日免打扰？', [note(day + ' 将恢复一般设置。其他日期不变。')],
        '确认移除', () => request('unmute_date', {day})), 'link'));
    return row;
  }));
  if (state.quiet_session) {
    const row = node('div', undefined, 'row preference');
    row.append(note('本段对话暂不跟进'), button('解除', () =>
      dialog('解除本段对话的免打扰？', [note('其他日期和长期设置不变。')],
        '确认解除', () => request('unmute_session')), 'link'));
    $('exceptions').prepend(row);
  }
}
function changeText(c) {
  return scenes[c.scene] + '　' + styles[c.old] + ' → ' + styles[c.style];
}
function renderCandidate(c) {
  const el = node('div', undefined, 'proposal');
  el.append(node('p', changeText(c)), note(c.sessions + ' 段对话中，' + c.votes + ' 段支持这项调整'));
  if (!c.eligible) el.append(note(c.reason));
  el.append(button(c.eligible ? '预览并确认' : '查看依据', () => preview(c), c.eligible ? 'primary' : 'outline'));
  return el;
}
function renderIdentity() {
  const {card,active,has_memo} = state.studio;
  if (renderedId && renderedId !== active) {
    $('draft').value = '';
    guide = null;
  }
  renderedId = active;
  document.title = card.name + ' · 约定手账';
  $('assistant-name').textContent = $('display-name').textContent = card.name;
  $('tagline').textContent = (card.customized ? '自定义 · ' :
      card.kind === 'original' ? '同名原创 · ' : '角色扮演 · ') + card.tagline;
  $('chat').setAttribute('aria-label', '与' + card.name + '对话');
  $('draft').placeholder = '想和' + card.name + '说些什么？';
  $('role-question').textContent = active === 'default' ? '流萤，你的家乡在哪里？' : '介绍一下你自己';
  $('greeting-title').textContent = active === 'default' ? '今天，过得好吗？' : card.name;
  $('greeting-body').textContent = active === 'default' ? '坐一会儿吧。\n我想听听你的故事。' : card.greeting;
  $('memo-control').textContent = has_memo ? '查看或修改备忘' : '留一条备忘';
  const image = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(portraitSVG(card));
  for (const id of ['avatar', 'companion-image']) {
    if ($(id).getAttribute('src') !== image) $(id).src = image;
    $(id).hidden = false;
  }
  $('identity-card').hidden = false;
}
function render(kind) {
  renderIdentity();
  const scroll = $('scroll');
  const bottom = scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop;
  $('date').textContent = new Intl.DateTimeFormat('zh-CN', {
    month: 'long', day: 'numeric', weekday: 'long'
  }).format(new Date(state.today + 'T12:00:00'));
  $('welcome').hidden = !!state.messages.length;
  $('messages').replaceChildren(...state.messages.map(renderMessage));
  renderTasks();
  $('name').textContent = state.nickname || '设置称呼';
  $('version').textContent = '偏好 v' + state.version + ' · 说明';
  $('policy').replaceChildren(...Object.entries(scenes).map(([key, label]) => {
    const pair = node('div', undefined, 'row preference');
    const current = styles[state.policy[key]];
    const edit = button(current, () => editPreference(key), 'link');
    edit.setAttribute('aria-label', '修改' + label + '的陪伴方式，当前为' + current);
    edit.append(document.querySelector('.nickname .icon').cloneNode(true));
    pair.append(node('span', label), edit);
    return pair;
  }));
  $('candidates').replaceChildren(...state.candidates.map(renderCandidate));
  $('learning-hint').hidden = !!state.candidates.length;
  $('rollback').hidden = !state.can_rollback;
  $('badge').textContent = state.candidates.some(c => c.eligible) ? ' •' : '';
  renderGuide();
  if (kind === 'feedback' && state.candidates.length) {
    $('candidates').scrollIntoView({block: 'nearest'});
  }
  if (kind !== 'feedback' || bottom < 60) {
    scroll.scrollTop = state.messages.length ? scroll.scrollHeight : 0;
  }
}

function dialog(title, fields, label, submit, danger = false) {
  $('modal-title').textContent = title;
  $('fields').replaceChildren(...fields);
  $('form-error').hidden = true;
  $('actions').replaceChildren();
  formAction = submit || null;
  if (submit) {
    const save = node('button', label, danger ? 'outline danger' : 'primary');
    save.type = 'submit';
    $('actions').append(button('返回', () => $('modal').close()), save);
  }
  if (!$('modal').open) $('modal').showModal();
  $('fields').querySelector('input,button')?.focus();
}
function field(label, name, value, max, required, type = 'text') {
  const el = node('label', label);
  const input = node('input');
  input.name = name;
  input.type = type;
  input.required = required;
  if (type === 'date') input.min = state.today;
  else input.maxLength = max;
  input.value = value;
  el.append(input);
  return el;
}
function editDraft() {
  const draft = state.pending;
  if (!draft) return;
  dialog('编辑草稿', [
    field('想完成什么？', 'title', draft.title, 80, true),
    field('约定日期', 'due', draft.due, null, true, 'date'),
    field('完成后的奖励（可选）', 'reward', draft.reward, 60, false),
    note('只更新这份草稿。核对后点「记下约定」才会加入手账。')
  ], '更新草稿', values => request('edit_draft', values));
}
function editTask(task) {
  const fields = task ? [node('p', describeTask(task))] : [field('想完成什么？', 'title', '', 80, true)];
  const due = task && task.due >= state.today ? task.due : state.today;
  fields.push(field('约定日期', 'due', due, null, true, 'date'));
  if (!task) fields.push(field('完成后的奖励（可选）', 'reward', '', 60, false));
  fields.push(note('默认不主动跟进。允许后，回来打招呼时每天、每段对话各至多问一次，当天重开也不重复。不会在后台推送。'));
  dialog(task ? '改个日期' : '记一笔约定', fields, task ? '确认改期' : '记下约定', values => {
    if (task) return request('reschedule', {id: task.id, due: values.due});
    if (state.tasks.some(t => t.status === 'open' && t.title === values.title)) {
      dialog('已有同名约定，仍要另记一笔？',
        [node('p', values.due + ' · ' + describeTask(values)), note('新约定有独立编号，不会覆盖原来的进度。')],
        '另记一笔', () => request('create', values));
      return;
    }
    return request('create', values);
  });
}
function confirmTask(kind, task) {
  const verb = kind === 'done' ? '完成' : '取消';
  dialog('确认' + verb + '这条约定？', [node('p', task.due + ' · ' + describeTask(task)), note('完成或取消后，记录会移入「往日记录」。')],
    '确认' + verb, () => request(kind, {id: task.id}), kind === 'cancel');
}
function preview(c) {
  const fields = [
    node('p', changeText(c)),
    node('p', '按已有反馈回放，符合预期的次数从 ' + c.before + '/' + c.total + ' 变为 ' + c.after + '/' + c.total + '。'),
    note('边界检查 ' + c.guards + ' 项。回放只检查回复方式，无法预测你对新回答的满意度。'),
    note(c.reason)
  ];
  if (c.evidence_ids?.length) fields.push(note('回放依据 · 回复 #' + c.evidence_ids.join('、#')));
  if (c.available > c.total) fields.push(note('最近 ' + c.available + ' 段有反馈的对话中，本次只参考最后 ' + c.total + ' 段。'));
  if (c.eligible) {
    fields.push(note('只调整这类情景的默认方式。你当次的明确要求仍优先，可以回退。'));
    dialog('调整前先看一看', fields, '确认采用', () => request('adopt', {scene: c.scene}));
  } else dialog('还需要哪些反馈？', fields);
}
function editPreference(scene) {
  const current = state.policy[scene];
  const descriptions = {listen: '先听我说完', ask: '问我是否想听建议', step: '提一个容易开始的动作'};
  const fields = [node('p', '现在是「' + styles[current] + '」。想换成哪种方式？')];
  for (const [style, label] of Object.entries(styles)) {
    if (style === current) continue;
    const option = node('label', undefined, 'style-option');
    const input = node('input');
    input.type = 'radio';
    input.name = 'style';
    input.value = style;
    input.required = true;
    option.append(input, node('span', label + ' · ' + descriptions[style]));
    fields.push(option);
  }
  fields.push(note('确认后立即生效，并清空这一情景积累的偏好反馈。可以回退陪伴方式，已清空的反馈不会恢复。'));
  dialog(scenes[scene] + '的陪伴方式', fields, '确认修改',
    values => request('set_style', {scene, style: values.style}));
}
function explain() {
  const options = [
    ['stable', '稳健 · 最近 8 票（默认）'],
    ['short', '快速 · 最近 3 票，偏好改变时跟得更快'],
    ['adaptive', '实验 · 检测到变化时缩短窗口，连续误按可能导致误判']
  ].map(([value, text]) => {
    const label = node('label', undefined, 'style-option');
    const input = node('input');
    Object.assign(input, {name: 'mode', type: 'radio', value, checked: state.memory_mode === value});
    label.append(input, node('span', text));
    return label;
  });
  dialog('相处方式如何变化？', [
    node('p', '点每种情景右边的铅笔，手动修改默认方式。想临时改变，可以说「这次只听我说」。'),
    node('p', '想让我下次也记住？在回复下选你期待的方式。同一段对话里，每种情景只记最后一次选择。'),
    node('p', '同一情景最多看最近 8 段给过反馈的对话。至少两段、且不少于四分之三支持同一调整，通过回放和边界检查后，才请你确认。'),
    ...options,
    note('切换窗口只会重新计算建议，不会自动修改偏好或训练模型。回退只恢复上一次默认方式。')
  ], '保存反馈范围', values => state.memory_mode === values.mode ? $('modal').close() :
    request('memory_mode', {mode: values.mode}));
}
function privacy() {
  const transfer = state.model
    ? '你启用了模型接口。消息、相关上下文和称呼可能发往配置的服务。清除本地记录不会删除服务商处的数据。'
    : '当前为离线体验，使用本地规则生成回复。';
  dialog('数据与隐私', [
    node('p', transfer),
    node('p', '记录保存在运行服务的机器上。浏览器 Cookie 用来识别这本手账。只展示当前对话最近 100 条消息，开启新对话会清空消息，保留称呼、约定和偏好。'),
    note('清除浏览器 Cookie 会失去当前手账的入口，无法代替清除数据。'),
    button('清除这本手账', () => dialog('确定清除全部记录？',
      [node('p', currentName() + ' 的所有对话、称呼、约定、备忘、目标计划、反馈和偏好将被清除。保留角色卡和其他角色的手账。')],
      '确认清除', () => request('erase', {confirm: true}), true), 'danger outline')
  ]);
}
function selectView(view) {
  $('app').dataset.view = view;
  document.querySelectorAll('.switcher button').forEach(b => b.setAttribute('aria-pressed', String(view === b.dataset.do)));
}
function fill(text) {
  selectView('chat');
  $('draft').value = text;
  $('draft').focus();
  updateSend();
}
function startGuide(type) {
  $('modal').close();
  guide = {type};
  fill(type === 'task' ? appointment : firstTry);
  renderGuide();
}
function memo() {
  const rows = [note('仅保存在当前助手的手账里。新备忘会替换上一条，不会成为训练数据。')];
  if (state.studio.has_memo) {
    rows.push(button('在聊天中查看', () => request('chat', {text:'我让你记住了什么？'}), 'choice'),
      button('忘记这条备忘', () => dialog('移除本地备忘？', [note('同时清除专用备忘的查询记录，不影响其它对话。')],
        '确认移除', () => request('chat', {text:'忘记这条记忆'}), true), 'danger'));
  }
  rows.push(field('新备忘', 'memo', '', 200, true));
  dialog('留给' + currentName() + '的备忘', rows, '记住', v => request('chat',{text:'记住：' + v.memo}));
}
function help() {
  dialog('选一件事，和' + currentName() + '试试', [
    button('从一句话记下约定　→', () => startGuide('task'), 'choice'),
    note('发送示例，再确认日期和奖励。之后可以改期、完成或取消。'),
    button('让' + currentName() + '学会先倾听　→', () => startGuide('stress'), 'choice'),
    note('跨两段对话选择「只倾听」，查看候选依据，确认后再试一次。'),
    note('示例只填入草稿。发送后会在本手账留下真实记录，已有反馈也会参与判断。')
  ]);
}
function renderGuide() {
  const box = $('guide');
  box.hidden = !guide;
  if (!guide) return;
  const line = node('span');
  box.replaceChildren(line);
  if (guide.type === 'task') {
    line.textContent = state.pending ? '核对日期和奖励，再点「记下约定」。' : '发送草稿，看看我能不能听懂你的约定。';
  } else {
    const active = state.policy.stress === 'listen';
    const proposal = state.candidates.find(c => c.scene === 'stress');
    const last = [...state.messages].reverse().find(m => m.trace?.scene === 'stress' && m.trace.learnable);
    if (active) {
      line.textContent = '受挫时已默认倾听。试试新说法，再看「为什么这样答」。';
      box.append(button('填入例句', () => fill('这次又被拒了，好失落。'), 'link'));
    } else if (proposal?.eligible && proposal.style === 'listen') {
      line.textContent = '可以先看看回放，再决定是否采用。';
      box.append(button('预览', () => preview(proposal), 'link'));
    } else if (last?.trace.feedback === 'listen') {
      line.textContent = '开一段新对话，再试一次。已有反馈也会参与判断。';
      box.append(button('新对话', newSession, 'link'));
    } else {
      line.textContent = '发送受挫的经历，然后在回复下选「只倾听」。';
    }
  }
  box.append(button('退出', () => { guide = null; renderGuide(); }));
}
function newSession() {
  async function start() {
    if (await request('new_session') && guide?.type === 'stress') fill(secondTry);
  }
  if (state.messages.length || state.pending) {
    const fields = [node('p', '将清空当前对话消息，保留称呼、已记下的约定和偏好反馈。')];
    if (state.pending) fields.push(node('p', '尚未确认的约定也会被丢弃。', 'warning'));
    dialog('打开新对话？', fields, '开启新对话', start);
  } else start();
}

const actions = {
  help, explain, privacy, memo, new: newSession, refresh: () => request(),
  'hide-error': () => { $('error').hidden = true; },
  dismiss: () => $('modal').close(),
  fill: b => fill(b.textContent.trim()),
  chat: () => selectView('chat'), journal: () => selectView('journal'),
  create: () => editTask(),
  quiet: () => request('quiet', {enabled: !state.quiet_default}),
  muteDay: () => dialog('指定免打扰日期',
    [field('当天在所有对话里暂停主动跟进', 'day', state.today, null, true, 'date'),
      note('如果一句话里提到了多个日期，请核对手账。可以在这里逐一添加或在列表里移除。')],
    '确认添加', values => request('mute_date', {day: values.day})),
  name: () => dialog('希望我怎么称呼你？', [field('称呼（留空可取消）', 'name', state.nickname, 20, false)],
    '保存', values => request('nickname', values)),
  rollback: () => dialog('回退上一次调整？', [node('p', '会恢复之前的陪伴方式，清空对应情景新积累的反馈。已清空的反馈不会恢复，约定不受影响。')],
    '确认回退', () => request('rollback'))
};
document.querySelectorAll('button[data-do]').forEach(b => b.addEventListener('click', () => actions[b.dataset.do](b)));
$('editor').addEventListener('submit', e => {
  e.preventDefault();
  if (busy || !formAction) return;
  const fields = Object.fromEntries(new FormData(e.target));
  for (const k of Object.keys(fields)) fields[k] = fields[k].trim();
  formAction(fields);
});
$('modal').addEventListener('cancel', e => { if (busy) e.preventDefault(); });
$('draft').addEventListener('input', updateSend);
$('draft').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
    e.preventDefault();
    if (!$('send').disabled) $('compose').requestSubmit();
  }
});
$('compose').addEventListener('submit', e => {
  e.preventDefault();
  const text = $('draft').value.trim();
  if (text) request('chat', {text});
});
window.addEventListener('pageshow', e => { if (e.persisted) request(); });
request();
