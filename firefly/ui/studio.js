'use strict';

const $ = id => document.getElementById(id);
const send = eventSender(window.fetch.bind(window), () => crypto.randomUUID());
const kinds = {original: '本地原创', literary: '文学角色改编', firefly: '流萤同人设定'};
const editable = [
  ['tagline', '一句话介绍', 60], ['greeting', '开场白', 200],
  ['style', '说话方式', 160], ['habit', '小习惯', 100], ['background', '背景', 400]
];
let state;
let selected; // A saved card has an id. The server's single preview does not.
let busy = false;
let deleting = false;
let expanding = false;

function node(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
}
function button(label, action, className) {
  const el = node('button', label, className);
  el.type = 'button';
  el.addEventListener('click', () => { if (!busy) action(); });
  return el;
}
function lock(value, message) {
  busy = value;
  $('studio').setAttribute('aria-busy', String(value));
  for (const el of document.querySelectorAll('button, input, textarea')) {
    el.disabled = value || (!state && el.id !== 'reload');
  }
  $('status').textContent = message || (state
    ? '自建 ' + (state.studio.roster.length - 1) + ' / 8'
    : '未连接手账');
}
function warn(message) {
  if ($('modal').open) {
    $('form-error').textContent = message;
    $('form-error').hidden = false;
    $('form-error').scrollIntoView({block: 'nearest'});
  } else {
    $('warning').textContent = message;
    $('notice').hidden = false;
    $('notice').scrollIntoView({block: 'nearest'});
  }
}
async function load() {
  const response = await fetch('/api/state', {cache: 'no-store'});
  if (!response.ok) throw new Error();
  return response.json();
}
async function request(kind, args = {}) {
  if (busy || (kind && !state)) return;
  lock(true, kind === 'persona_preview' ? '正在生成助手…' : '正在同步手账…');
  $('notice').hidden = $('form-error').hidden = true;
  let completed;
  try {
    let conflict = false;
    if (kind) {
      const {res, data} = await send({kind, revision: state.revision, ...args});
      conflict = res.status === 409;
      if (!res.ok && !conflict) return warn(data.error || '操作未完成，请重新同步。');
      state = conflict ? await load() : data;
    } else {
      state = await load();
    }
    $('modal').close();
    if (!conflict && (kind === 'persona_adopt' || kind === 'persona_switch')) {
      location.assign('/');
      return;
    }
    const {roster, active, preview} = state.studio;
    renderExamples();
    renderRoster();
    if (conflict) {
      show(null);
      warn('手账已在别处更新。请核对最新助手和预览后再操作。');
    } else if (kind === 'persona_edit') {
      show(roster.find(card => card.id === active));
      completed = '设定已保存';
    } else {
      show(preview);
      if (kind === 'persona_delete') completed = '助手与对应手账已删除';
    }
  } catch {
    warn('无法确认手账状态。请检查本机服务，重新同步后再试。');
  } finally {
    lock(false, completed);
  }
}

function preview(name, variant = 0, original = false) {
  $('assistant-name').value = name;
  request('persona_preview', {name, variant, original});
}
function renderExamples() {
  const names = ['晚舟', '北辰', ...state.studio.presets];
  $('examples').replaceChildren(...names.map(name => button(name, () => preview(name))));
}
function chat(id) {
  if (id === state.studio.active) location.assign('/');
  else request('persona_switch', {id});
}
function portrait(card) {
  return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(portraitSVG(card));
}
function renderRoster() {
  const {roster, active} = state.studio;
  $('roster').replaceChildren(...roster.map(card => {
    const current = card.id === active;
    const li = node('li');
    const details = button(undefined, () => show(card), 'details');
    const thumbnail = node('img');
    thumbnail.alt = '';
    thumbnail.src = portrait(card);
    const copy = node('span', undefined, 'copy');
    const sameName = roster.some(other => other !== card && other.name === card.name);
    const version = sameName ? '第 ' + (card.variant + 1) + ' 版 · ' : '';
    copy.append(node('strong', card.name), node('small', version + (current ? '当前 · 管理' : '查看设定')),
      node('span', card.tagline, 'note'));
    details.append(thumbnail, copy);
    details.setAttribute('aria-label', '查看' + card.name + '的设定，第 ' + (card.variant + 1) + ' 版');
    const action = button(current ? '继续聊天' : '切换聊天', () => chat(card.id), 'outline');
    action.setAttribute('aria-label', current ? '继续和' + card.name + '聊天' : '切换至' + card.name + '聊天');
    li.append(details, action);
    return li;
  }));
}
function show(card) {
  selected = card;
  $('notice').hidden = true;
  $('cover').classList.toggle('viewing', Boolean(card));
  $('create').hidden = Boolean(card);
  $('profile').hidden = !card;
  $('resume').hidden = !state.studio.preview;
  const drawing = card || state.studio.card;
  $('art').src = portrait(drawing);
  $('art').alt = drawing.name + '的原创头像';
  $('portrait').hidden = false;
  $('caption').hidden = Boolean(card);
  $('caption').textContent = '当前助手 · ' + drawing.name;
  document.querySelector('.downloads').hidden = !card;
  $('export-note').hidden = !card?.id;
  state.studio.roster.forEach((saved, index) => {
    $('roster').children[index].classList.toggle('selected', saved === card);
  });
  if (!card) return;

  const {active} = state.studio;
  const draft = !card.id;
  const current = card.id === active;
  $('origin').textContent = ['AI 助手', card.model_authored ? '模型扩写 · 原创' : kinds[card.kind], card.customized ? '已编辑' : '',
    draft ? '预览' : current ? '使用中' : '已保存'].filter(Boolean).join(' · ');
  $('title').textContent = card.name;
  for (const [key] of editable) $(key).textContent = card[key];
  $('values').textContent = card.values;
  $('more').open = false;
  $('dialogue').replaceChildren(...card.examples.flatMap(pair => [
    node('p', '你　' + pair.user), node('p', card.name + '　' + pair.assistant)
  ]));
  const sources = $('sources');
  sources.replaceChildren();
  if (card.sources.length) {
    sources.append(card.customized ? '原设定参考　' : '参考资料　');
    for (const {title, url} of card.sources) {
      if (/^https:\/\//i.test(url)) {
        const link = node('a', title + ' ↗');
        Object.assign(link, {href: url, target: '_blank', rel: 'noopener noreferrer'});
        sources.append(link);
      } else sources.append(node('span', title + '　'));
    }
  }
  $('adopt').querySelector('span').textContent = draft ? '采用并聊天' : current ? '继续聊天' : '切换并聊天';
  $('redraw').hidden = !draft;
  $('original').hidden = !draft || card.kind === 'original';
  $('expand').hidden = !draft || card.kind !== 'original' || !state.studio.can_expand || card.model_authored;
  $('edit').hidden = !draft && (!current || card.id === 'default');
  $('remove').hidden = draft || card.id === 'default';
  $('json').hidden = draft;
  if (draft) {
    const duplicate = (card.kind === 'firefly' && card.variant === 0) ||
      state.studio.roster.some(({id, ...saved}) => JSON.stringify(saved) === JSON.stringify(card));
    $('tip').textContent = '第 ' + (card.variant + 1) + ' 版 · ' + (duplicate
      ? '已有相同设定，采用后会打开原来的手账。'
      : '采用后会保存助手，并新开一本独立手账。');
  } else {
    $('tip').textContent = card.id === 'default' ? '内置助手 · 输入「流萤」生成一份预览，就可以改写设定。'
      : current ? '编辑设定会保留手账中的记录。' : '切换到这位助手后，可以在工坊里编辑设定。';
  }
  $('title').focus({preventScroll: true});
  $('cover').scrollIntoView({block: 'start'});
}

function dialog(remove) {
  expanding = false;
  deleting = remove;
  const draft = !selected.id;
  $('dialog-title').textContent = remove ? '删除「' + selected.name + '」？' : '编辑「' + selected.name + '」';
  $('description').textContent = remove
    ? '这位助手的对话、备忘、称呼、约定、目标和偏好都会被删除，无法撤销。导出的角色卡只含设定，无法恢复手账。' +
      (selected.id === state.studio.active ? '删除后会切回流萤。' : '其他助手不受影响。')
    : draft ? '确认后会保存这份设定，并打开助手的手账。' : '保存后，新的回复会使用修改后的设定。';
  $('fields').replaceChildren();
  if (!remove) {
    for (const [key, label, limit] of editable) {
      const field = node('label', label);
      const input = node(key === 'tagline' ? 'input' : 'textarea');
      if (key !== 'tagline') input.rows = key === 'background' ? 3 : 2;
      Object.assign(input, {name: key, maxLength: limit, required: true, value: selected[key]});
      field.append(node('span', '最多 ' + limit + ' 字'), input);
      $('fields').append(field);
    }
  }
  $('form-error').hidden = true;
  $('save').className = remove ? 'danger outline' : 'primary';
  $('save').textContent = remove ? '确认删除' : draft ? '保存并聊天' : '保存修改';
  $('modal').showModal();
  (remove ? $('cancel') : $('fields').querySelector('input')).focus();
}
function submitEditor(event) {
  event.preventDefault();
  if (expanding) return request('persona_expand', {confirm: true});
  if (busy) return;
  if (deleting) return request('persona_delete', {id: selected.id, confirm: true});
  const fields = {};
  for (const [key, value] of new FormData(event.currentTarget)) {
    if (!value.trim()) return warn('每项设定都需要填写内容。');
    if (value.trim() !== selected[key]) fields[key] = value.trim();
  }
  if (selected.id && !Object.keys(fields).length) return $('modal').close();
  request(selected.id ? 'persona_edit' : 'persona_adopt', {fields});
}

function download(blob, suffix) {
  const link = node('a');
  link.download = selected.name.replace(/[\\/:*?"<>|]/g, '_') + '-' + (selected.variant + 1) + suffix;
  link.href = URL.createObjectURL(blob);
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
async function exportCard() {
  if (busy || !selected?.id) return;
  lock(true, '正在导出角色卡…');
  try {
    const result = await fetch('/api/card?id=' + encodeURIComponent(selected.id), {cache: 'no-store'});
    if (!result.ok) throw new Error();
    download(await result.blob(), '.json');
  } catch {
    warn('无法导出角色卡。请重新同步后再试。');
  } finally {
    lock(false);
  }
}

$('create').addEventListener('submit', event => {
  event.preventDefault();
  const name = $('assistant-name').value.trim();
  if (name) preview(name);
  else warn('请先给助手起个名字。');
});
$('new').addEventListener('click', () => {
  show(null);
  $('assistant-name').select();
  $('assistant-name').focus();
});
$('reload').addEventListener('click', () => request());
$('resume').addEventListener('click', () => show(state.studio.preview));
$('redraw').addEventListener('click', () =>
  preview(selected.name, (selected.variant + 1) % 10000, selected.kind === 'original'));
$('original').addEventListener('click', () => preview(selected.name, 0, true));
$('adopt').addEventListener('click', () =>
  selected.id ? chat(selected.id) : request('persona_adopt', {fields: {}}));
$('edit').addEventListener('click', () => dialog(false));
$('expand').addEventListener('click', () => {
  expanding = true;
  deleting = false;
  $('dialog-title').textContent = '用已配置的通用模型重写？';
  $('description').textContent = '仅发送「' + selected.name + '」这个名字、原创简介、习惯和价值取向。不会附加用户称呼、备忘、聊天或任务。成功后替换当前预览，仍需你采用才会生效。';
  $('fields').replaceChildren();
  $('form-error').hidden = true;
  $('save').className = 'primary';
  $('save').textContent = '确认发送并生成';
  $('modal').showModal();
});
$('remove').addEventListener('click', () => dialog(true));
$('close').addEventListener('click', () => $('modal').close());
$('cancel').addEventListener('click', () => $('modal').close());
$('modal').addEventListener('cancel', event => { if (busy) event.preventDefault(); });
$('editor').addEventListener('submit', submitEditor);
$('svg').addEventListener('click', () =>
  download(new Blob([portraitSVG(selected)], {type: 'image/svg+xml;charset=utf-8'}), '.svg'));
$('json').addEventListener('click', exportCard);
window.addEventListener('pageshow', event => { if (event.persisted) request(); });
request();
