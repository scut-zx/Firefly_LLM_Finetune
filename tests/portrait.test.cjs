const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {portraitSVG} = require('../firefly/ui/portrait.js');

const card = Object.freeze({name: '星禾', palette: 'jade', archetype: 'gardener', seed: 1});

test('portrait survives profile edits and renders identically in a plain browser script', () => {
  const browser = {};
  vm.runInNewContext(fs.readFileSync(require.resolve('../firefly/ui/portrait.js'), 'utf8'), browser);
  const svg = portraitSVG(card);
  assert.match(svg, /^<svg [^>]*viewBox="0 0 512 512"/);
  assert.equal(browser.portraitSVG({...card, name: '新名字', habit: '写日记'}), svg);
  assert.equal(portraitSVG(card), svg);
});

test('palette, occupation and seed all affect the drawing independently of SVG IDs', () => {
  const drawing = changes => portraitSVG({...card, ...changes})
    .replace(/id="[^"]+"|url\(#[^)]+\)/g, '');
  for (const [key, values] of [
    ['palette', ['jade', 'amber', 'rose', 'indigo', 'ice', 'lilac']],
    ['archetype', ['artist', 'scholar', 'ranger', 'engineer', 'gardener', 'storyteller']],
    ['seed', [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 4294967295]]
  ]) {
    assert.equal(new Set(values.map(value => drawing({[key]: value}))).size, values.length, key);
  }
});

test('canonical presets have distinct silhouettes and ignore aliases, originals use only traits', () => {
  const names = ['福尔摩斯', '华生', '诸葛亮', '孙悟空', '伊丽莎白·班纳特', '爱丽丝', '流萤'];
  const shapes = data => [...portraitSVG(data).matchAll(/<path d="([^"]+)"/g)].map(m => m[1]).join(' ');
  const drawings = new Set([shapes(card)]);
  for (const canonical_name of names) {
    const preset = {...card, canonical_name};
    const alias = {...preset, name: 'alias'};
    assert.equal(portraitSVG(preset), portraitSVG(alias));
    assert.equal(shapes({...card, name: canonical_name}), shapes(card));
    drawings.add(shapes(preset));
  }
  assert.equal(drawings.size, names.length + 1);
});

test('all paint references are internal and resolve within each standalone export', () => {
  const seen = new Set();
  for (let seed = 0; seed < 24; seed++) {
    const svg = portraitSVG({...card, seed});
    const ids = [...svg.matchAll(/ id="([^"]+)"/g)].map(match => match[1]);
    for (const id of ids) {
      assert.equal(seen.has(id), false, id);
      seen.add(id);
    }
    for (const [, id] of svg.matchAll(/url\(([^)]+)\)/g)) {
      assert.ok(id.startsWith('#') && ids.includes(id.slice(1)), id);
    }
    assert.doesNotMatch(svg, /NaN|undefined|Infinity/);
  }
});

test('export never echoes names or untrusted SVG attributes, even in malformed cards', () => {
  const attack = 'untrusted"/><script>alert(1)</script><image href="https://example.org" onload="';
  for (const value of [attack, '__proto__', 'constructor', {}, null, Infinity]) {
    const svg = portraitSVG({name: attack, canonical_name: value, palette: value, archetype: value, seed: value});
    assert.doesNotMatch(svg, /untrusted|<script|<image|foreignObject|\shref=|\son\w+=|NaN|undefined|Infinity/i);
    assert.match(svg, /<\/svg>$/);
  }
});
