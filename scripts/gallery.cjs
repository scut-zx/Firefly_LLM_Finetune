// Run from the repository root. Never reads the browser's handbooks.
const {execFileSync} = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const {portraitSVG} = require('../firefly/ui/portrait.js');

const names = ['晚舟', '福尔摩斯', '伊丽莎白·班纳特', '爱丽丝', '诸葛亮', '孙悟空'];
const python = [
  'import sys,json',
  'from firefly import persona',
  'cards = [persona.generate(n) for n in sys.argv[1:]]',
  'print(json.dumps([[c, persona.export_v2(c)] for c in cards]))'
].join('\n');
const data = JSON.parse(execFileSync(process.env.PYTHON || 'python',
  ['-S','-X','utf8','-c',python,...names], {encoding:'utf8'}));
const cards = data.map(([card, exported], i)=>{
  const svg = portraitSVG(card);
  if (process.argv[2]) {
    const target = path.resolve(process.argv[2]);
    fs.mkdirSync(target,{recursive:true});
    fs.writeFileSync(path.join(target,card.name+'.svg'),svg,{flag:'wx'});
    fs.writeFileSync(path.join(target,card.name+'.json'),JSON.stringify(exported,null,2)+'\n',{flag:'wx'});
  }
  return '<g transform="translate('+(i*204+7)+',8) scale(0.381)">'+svg+'</g>';
});
const preview='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1228 211" width="1228" height="211">\n'+
  '<rect width="1228" height="211" rx="10" fill="#0b1925"/>\n'+cards.join('\n')+'\n</svg>\n';
fs.writeFileSync('docs/portrait-gallery.svg',preview);
