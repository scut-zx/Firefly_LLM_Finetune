'use strict';

// The card seed is the visual identity. Keep free text out of the SVG, including
// its IDs, so the same drawing can be used inline and as a standalone download.
function portraitSVG(card) {
  const seed = Number.isInteger(card?.seed) ? card.seed >>> 0 : 0;
  const palettes = [
    // Name, night sky, shadows, jacket, highlights, reflected light.
    ['jade', '#0b2335', '#15444e', '#318d88', '#8cedcb', '#dcffee'],
    ['amber', '#251d35', '#643a40', '#c1653f', '#ffc471', '#fff3be'],
    ['rose', '#251d3e', '#6f3657', '#c95c82', '#ffadad', '#ffe6dc'],
    ['indigo', '#101738', '#29366e', '#5264b8', '#93b8ff', '#e5efff'],
    ['ice', '#0f2543', '#25507b', '#539bc7', '#96e5fb', '#eaffff'],
    ['lilac', '#241b40', '#503766', '#9867ba', '#dfb2ff', '#fbe3ff']
  ];
  const palette = Math.max(0, palettes.findIndex(([name]) => name === card?.palette));
  const [, sky, dark, mid, light, pale] = palettes[palette];
  const roles = ['artist', 'scholar', 'ranger', 'engineer', 'gardener', 'storyteller'];
  const role = Math.max(0, roles.indexOf(card?.archetype));
  // Match the canonical identity only. A same-name original (and every alias
  // of a preset) must keep the appearance chosen by the card generator.
  const preset = [
    {name: '福尔摩斯', style: 'holmes', cut: 4, fringe: 0, hair: 2, skin: 0, collar: 0},
    {name: '华生', style: 'watson', cut: 4, fringe: 2, hair: 1, skin: 2, collar: 2},
    {name: '诸葛亮', style: 'liang', cut: 5, fringe: 2, hair: 2, skin: 1, collar: 0},
    {name: '孙悟空', style: 'wukong', cut: 2, fringe: 3, hair: 3, skin: 2, collar: 1},
    {name: '伊丽莎白·班纳特', style: 'lizzy', cut: 3, fringe: 2, hair: 1, skin: 1, collar: 2},
    {name: '爱丽丝', style: 'alice', cut: 5, fringe: 1, hair: 3, skin: 0, collar: 0},
    {name: '流萤', style: 'firefly', cut: 3, fringe: 0, hair: 4, skin: 0, collar: 1}
  ].find(item => item.name === card?.canonical_name);
  const style = preset?.style;
  const prefix = `ff${seed.toString(36)}-${palette}${role}-${style || 'original'}-`;
  const paint = name => `url(#${prefix}${name})`;
  const path = (d, fill, stroke = 'none', width = 1) =>
    `<path d="${d}" fill="${fill}" stroke="${stroke}" stroke-width="${width}"/>`;
  const line = (d, color, width = 1) => path(d, 'none', color, width);
  const dot = (cx, cy, r, fill) => `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${fill}"/>`;
  const group = (transform, markup, opacity = 1) =>
    `<g transform="${transform}" opacity="${opacity}">${markup}</g>`;
  const reflect = markup => group('translate(512 0) scale(-1 1)', markup);
  const pair = markup => markup + reflect(markup);
  const repeat = (n, draw) => Array.from({length: n}, (_, i) => draw(i)).join('');
  const star = (x, y, size, color) => group(`translate(${x} ${y}) scale(${size})`,
    path('M0-1Q.1-.1.74 0Q.1.1 0 1Q-.1.1-.74 0Q-.1-.1 0-1Z', color));

  // Derive each trait from a separate numeric slot. Extra background details
  // can be added without reshuffling everyone's faces.
  function pick(slot, count) {
    let n = (seed + Math.imul(slot + 1, 0x9e3779b9)) | 0;
    n = Math.imul(n ^ n >>> 16, 0x21f0aaad);
    n = Math.imul(n ^ n >>> 15, 0x735a2d97);
    return ((n ^ n >>> 15) >>> 0) % count;
  }
  const cut = preset?.cut ?? seed % 6;
  const fringe = preset?.fringe ?? pick(1, 4);
  const short = cut === 2 || cut === 4;
  const angular = short || style === 'liang';
  const [hairLight, hair, hairDark] = [
    ['#6c708f', '#363954', '#1c203b'], ['#bf8477', '#78404c', '#41263d'],
    ['#7d969e', '#344957', '#142735'], ['#f8e0ae', '#d69968', '#8c5053'],
    ['#e5f4ff', '#a3b6d1', '#535881'], [light, mid, dark]
  ][preset?.hair ?? pick(2, 6)];
  const [skin, shade, contour] = [
    ['#ffead9', '#f6b19f', '#a25c5b'], ['#ffe1c6', '#e79e81', '#974f4a'],
    ['#f7caa6', '#db856d', '#87413f'], ['#cd8967', '#a4564a', '#63343d']
  ][preset?.skin ?? pick(3, 4)];
  const gold = '#ffd58e';
  const ivory = '#fff5dd';
  const ink = '#281f34';
  const hairPaint = paint('hair');
  const fabric = paint('fabric');
  const coat = paint('coat');

  function gradients() {
    const linear = (name, first, center, last) => `<linearGradient id="${prefix}${name}" x2="0" y2="1">
      <stop stop-color="${first}"/><stop offset=".47" stop-color="${center}"/>
      <stop offset="1" stop-color="${last}"/></linearGradient>`;
    const radial = (name, first, last, opacity) => `<radialGradient id="${prefix}${name}">
      <stop stop-color="${first}"/><stop offset="1" stop-color="${last}" stop-opacity="${opacity}"/></radialGradient>`;
    return '<defs>' + linear('sky', sky, dark, mid) + linear('hair', hairLight, hair, hairDark)
      + linear('iris', ink, dark, light) + linear('gold', ivory, gold, '#c17e49')
      + linear('face', shade, skin, skin) + linear('fabric', light, mid, dark)
      + linear('coat', mid, dark, sky) + radial('halo', pale, light, 0)
      + radial('firefly', '#fff7a9', gold, 0) + radial('cheek', '#ed676a', '#ff7864', 0) + '</defs>';
  }

  function meadow() {
    const orbit = `<g fill="none" stroke="${pale}" stroke-width="1" opacity=".54">
      <circle cx="256" cy="256" r="204"/><circle cx="256" cy="256" r="211" stroke-dasharray="1 9"/>
      <ellipse cx="256" cy="256" rx="312" ry="101" transform="rotate(-30 256 256)"/>
      <ellipse cx="256" cy="256" rx="328" ry="111" transform="rotate(-30 256 256)" stroke-dasharray="1 6"/></g>`;
    const leaves = path('M30 475Q57 388 4 273Q15 375 30 389Q44 357 82 346Q72 384 31 397L37 427Q49 399 75 405Q56 431 37 434Z', dark)
      + line('M49 512Q151 379 62 233M65 458Q34 414 31 363', light, 2)
      + path('M76 262Q44 249 49 201Q82 231 76 262M89 295Q46 276 40 252Q85 262 89 295M100 342Q66 335 48 300Q93 311 100 342M94 307Q91 256 119 234Q125 279 94 307M67 472Q6 479-22 416Q43 425 67 472', mid)
      + line('M23 512Q-9 450 3 377M55 453Q81 413 71 370M66 439Q92 399 132 394', pale, 1.4);
    const stars = repeat(55, i => {
      const slot = 50 + i * 3;
      const x = pick(slot, 512), y = pick(slot + 1, 448);
      if (i % 7 === 0) return star(x, y, pick(slot + 2, 8) + 5, gold);
      return dot(x, y, (pick(slot + 2, 16) + 5) / 10, pale);
    });
    return `<rect width="512" height="512" fill="${paint('sky')}"/>`
      + dot(256, 279, 294, paint('halo')) + orbit + stars
      + group('translate(0 10)', leaves, .68) + reflect(group('translate(-13 46)', leaves, .77));
  }

  // Enamel insignia: star, quill, compass, cog, blossom or crescent.
  function insignia() {
    switch (roles[role]) {
      case 'scholar':
        return path('M-9 11Q-13-9 13-17L12-6L5-1L11-2Q5 10-9 11', gold)
          + line('M-15 16L7-9', ivory, 2.8);
      case 'ranger':
        return '<circle r="13" fill="none" stroke="#ffd58e" stroke-width="2"/>'
          + path('M8-17L5 2L-8 17L-5-2Z', ivory) + path('M8-17L-5-2L5 2Z', gold);
      case 'engineer':
        return repeat(8, i => group(`rotate(${45 * i})`, path('M-3-9V-17H3V-9Z', gold)))
          + dot(0, 0, 13, gold) + dot(0, 0, 7, dark) + dot(0, 0, 3, ivory);
      case 'gardener':
        return repeat(5, i => group(`rotate(${72 * i})`, dot(0, -10, 6.6, ivory)))
          + dot(0, 0, 6.1, gold) + dot(-1, -2, 2, ivory);
      case 'storyteller':
        return path('M4-15A16 16 0 1 0 15 7A14 14 0 0 1 4-15Z', gold) + star(9, -6, 8, ivory);
      default:
        return star(0, 0, 19, ivory) + group('rotate(45)', star(0, 0, 13, gold));
    }
  }

  function backHair() {
    const shapes = [
      'M119 211C106 286 163 338 85 380Q119 378 138 355Q121 391 77 403Q94 421 124 414Q111 442 85 450Q154 470 256 416L256 155Z',
      'M122 171C112 283 140 327 79 405Q102 397 120 376Q70 460 27 462Q62 483 115 449Q84 495 55 494Q130 550 256 452V142Z',
      'M125 172Q122 280 104 304L135 286Q135 315 116 327Q153 331 167 309L162 342L178 330L182 357L256 344V150Z',
      'M124 165Q133 263 97 327L125 313Q123 328 106 338Q158 367 183 347L168 362Q214 364 256 340L256 131Z',
      'M127 165Q94 183 97 253L115 227Q106 259 102 275Q127 270 138 246Q141 298 125 305Q140 309 162 285L153 317L196 337L256 311V151Z',
      'M127 165Q131 293 85 452L103 441L97 469Q178 509 256 415L256 170Z'
    ];
    const bun = path('M183 107C164-3 64 49 87 124Q80 154 131 166Z', hairPaint, hairDark, 3)
      + line('M97 143Q85 91 145 62M113 150Q106 98 154 78', hairLight, 2.4)
      + line('M103 153Q123 95 171 91', gold, 5);
    const tails = path('M127 146Q44 141 78 288Q94 340 52 380Q70 383 87 371Q75 395 56 403Q155 413 151 277Z', hairPaint, hairDark, 2.5)
      + line('M91 163Q64 204 95 284Q104 344 87 369', hairLight, 2);
    const back = path(shapes[cut], hairDark)
      + (short ? '' : line('M143 274Q143 322 124 341M149 292Q145 332 136 342', hair, 2.3))
      + (cut === 5 ? line('M137 279Q136 330 109 395M133 330L117 391', hair, 2.5) : '');
    return (cut === 0 ? pair(bun) : cut === 1 ? pair(tails) : '')
      + pair(back) + dot(256, 196, 139, hairDark);
  }

  function clothes() {
    const cloak = path('M220 342C196 389 77 355 61 523H451C435 355 316 389 292 342Z', coat, sky, 3)
      + path('M213 362L161 382L221 519H291L351 382L299 362Z', ivory)
      + path('M223 308L216 364Q230 391 256 406Q282 391 296 364L289 308Z', shade, contour, 2)
      + path('M222 321Q230 371 291 375L289 330Z', contour)
      + pair(line('M101 512Q126 462 101 419M105 428L145 459M108 420L152 438', light, 1.5));
    const collarType = preset?.collar ?? pick(4, 3);
    let collar;
    if (style === 'liang') {
      return cloak + path('M176 363Q201 414 331 487L323 391L292 360L256 401L214 352Z', pale)
        + path('M304 352Q281 433 171 512H350L365 386Z', fabric, sky, 2)
        + path('M298 350Q282 415 145 512H199Q311 413 322 367Z', pale, sky, 2)
        + line('M314 364Q293 429 185 512M326 368Q325 406 268 469', gold, 3);
    } else if (style === 'lizzy' || style === 'alice') {
      const lace = repeat(17, i => group(`rotate(${i * 8 - 64} 256 330)`, dot(256, 430, 9, ivory)));
      return cloak + path('M160 374L211 352Q256 408 301 352L352 374L389 512H123Z', fabric)
        + lace + path('M163 366Q256 502 349 366L302 343Q256 412 210 343Z', ivory)
        + pair(line('M159 372Q188 458 256 456M156 374Q175 468 256 465', gold, 2))
        + dot(256, 453, 28, paint('gold')) + dot(256, 453, 23, ivory)
        + (style === 'alice' ? line('M256 434V453L268 461M256 472V469M238 453H241M272 453H275', dark, 3)
          : dot(256, 453, 17, dark) + group('translate(256 453) scale(.85)', insignia()));
    } else if (collarType === 0) {
      collar = pair(path('M217 351L172 376L195 441L256 407Q222 386 217 351Z', pale, dark, 2)
        + path('M184 367L122 394L143 411L125 422L220 512H241Q191 431 184 367Z', fabric, dark, 2)
        + line('M178 374L137 394L155 413L137 423L226 510', gold, 2.5))
        + path('M238 403H274L269 446L282 512H230L243 446Z', coat);
    } else if (collarType === 1) {
      collar = path('M170 363L158 327Q154 314 195 321L318 321Q358 314 354 327L342 363L397 399L268 463H244L115 399Z', coat, sky, 2)
        + pair(path('M160 332Q212 363 256 369V452Q150 408 160 332Z', fabric)
          + line('M161 334Q181 414 252 430M164 350Q199 375 256 379', gold, 2)
          + path('M136 386Q156 455 240 469Q153 457 107 407Z', mid))
        + path('M241 441L220 512L259 494L292 512L271 441Z', coat);
    } else {
      collar = pair(path('M218 346Q176 342 116 391Q194 405 256 461L256 402Q217 391 218 346Z', fabric, dark, 2)
        + path('M217 349Q209 390 256 403V421Q197 390 204 348Z', pale)
        + line('M193 353Q159 366 133 388Q205 401 251 447M95 438Q178 497 251 443', gold, 2)
        + dot(157, 464, 4, gold) + dot(173, 464, 2.5, ivory))
        + path('M253 428Q202 386 195 415Q173 469 253 437Q216 470 219 498L256 474L293 498Q296 470 259 437Q339 469 317 415Q310 386 259 428Z', coat);
    }
    const badge = dot(256, 434, 27, sky) + dot(256, 434, 24, paint('gold')) + dot(256, 434, 20, dark)
      + group('translate(256 434)', insignia()) + star(256, 462, 10, gold);
    return cloak + collar + badge;
  }

  function eyes() {
    const height = angular ? .76 : [1, .86, 1.1, .94][pick(5, 4)];
    const tilt = angular ? 6 : pick(6, 11) - 5;
    const brow = angular ? path('M163 201Q182 181 226 203L222 211Q182 193 163 201Z', hairDark)
      : path('M167 202Q188 182 223 198Q187 190 167 202Z', hairDark);
    const whites = path('M164 234Q182 202 214 219Q226 226 229 243Q193 262 168 243Z', '#fffdf6');
    const iris = dot(196, 232, 19.5, ink) + dot(196, 232, 17.6, paint('iris'))
      + path('M180 236Q194 246 212 235Q206 252 192 249Q182 246 180 236Z', light)
      + dot(196, 231, 9, ink) + dot(188, 223, 5.6, '#fff') + dot(205, 238, 2.4, '#fff')
      + star(202, 242, 4, ivory) + dot(187, 240, 1.5, gold);
    const lash = path(angular ? 'M230 243C221 209 181 207 166 239L160 220L167 223Q183 197 217 216Q229 226 230 243Z'
      : 'M230 243C221 209 181 207 167 239L155 222L166 226Q185 196 216 216Q229 226 230 243Z', ink)
      + line('M169 243L175 247M214 249L220 246', ink, 2)
      + (angular ? '' : path('M174 224L160 212Q163 224 170 229Z', ink))
      + line('M173 211Q193 201 215 210', contour, 1.35);
    const pupil = angular ? group('translate(39 46) scale(.8)', iris) : iris;
    const eye = group(`rotate(${tilt} 196 233) translate(0 233) scale(1 ${height}) translate(0 -233)`, whites + pupil + lash);
    return pair(brow + eye);
  }

  function face() {
    const jaw = angular ? 'L324 326Q277 369 256 366Q235 369 188 326L162 286'
      : 'Q357 314 275 352Q256 361 237 352Q155 314 162 286';
    const ear = path('M155 231Q119 207 132 252Q138 277 159 275Z', shade, contour, 2)
      + line('M139 242Q142 234 149 245L146 255', contour, 2);
    const head = path(`M162 286C92 52 420 52 350 286${jaw}Z`, paint('face'), contour, 2.2);
    const cheeks = group('translate(184 267) scale(1 .56)', dot(0, 0, 40, paint('cheek')), .54)
      + (pick(7, 3) === 0 ? dot(181, 262, 1.5, contour) + dot(192, 266, 1.4, contour) + dot(199, 261, 1, contour)
        : line('M174 264L172 269M180 263L178 268M186 262L184 267', shade, 2));
    const nose = path(angular ? 'M255 248L245 274Q250 281 263 278L251 274Z' : 'M255 266L250 275Q255 281 259 278L255 277Z', contour)
      + dot(256, 269, 2, ivory);
    const smiles = [
      line('M236 297Q254 312 276 297', '#813b48', 3),
      path('M235 298Q255 306 277 298Q256 328 235 298Z', '#b35760', '#813b48', 2)
        + path('M240 300Q256 305 272 300Q255 311 240 300Z', ivory),
      line('M237 299Q254 308 274 295', '#813b48', 3)
    ];
    const glasses = pair(`<circle cx="196" cy="239" r="43" fill="none" stroke="${dark}" stroke-width="3"/>`
      + line('M154 232L139 226M156 253Q164 277 188 280', gold, 3)) + line('M239 236Q256 226 273 236', dark, 3);
    const specs = style === 'watson' || (!preset && (role === 1 || pick(9, 9) === 0));
    const mouth = style === 'holmes' ? line('M236 300Q254 302 276 296', contour, 3) : smiles[angular ? 2 : pick(8, 3)];
    return pair(ear) + head + (angular ? '' : pair(cheeks)) + eyes() + nose
      + mouth + line('M251 314L261 314', ivory, 2) + (specs ? glasses : '');
  }

  function frontHair() {
    const fringes = [
      'M355 232Q343 166 279 127Q279 174 204 200Q235 177 237 156Q206 199 149 219',
      'M355 232Q335 212 327 167L319 199Q292 197 266 184L257 145L256 189Q205 199 185 187L184 166Q174 201 149 221',
      'M355 232L350 195Q309 182 309 152Q294 181 314 194Q260 173 261 123Q252 179 186 195Q207 177 209 156Q190 197 149 218',
      'M355 232Q335 190 294 154Q302 188 286 203Q287 186 273 163Q258 194 219 214Q244 187 241 167Q212 203 149 217'
    ];
    const cap = `${fringes[fringe]}Q154 254 163 272Q127 248 127 209L110 237C89 142 147 51 232 56C303 22 427 99 393 236L383 215Q382 248 349 274Q355 247 355 232Z`;
    const marks = [
      'M276 113Q242 170 177 188M264 107Q256 139 221 156M288 112Q323 127 348 177',
      'M194 108Q177 137 179 163M235 91Q212 124 219 171M279 107Q283 162 302 177M322 130L330 158',
      'M255 113Q237 159 211 173M270 103Q276 140 291 157M307 119Q330 172 354 175',
      'M271 124Q268 165 246 183M247 111Q212 167 186 180M306 119Q333 146 349 183'
    ];
    const lock = short ? 'M132 171Q149 219 162 238L150 218L154 249Q121 221 132 171'
      : 'M136 158C124 257 175 269 143 316Q161 304 165 280Q170 315 186 324C169 264 143 238 165 171Z';
    const gloss = path('M128 153Q148 78 231 72Q185 77 157 131L155 119ZM351 103Q387 139 384 187Q371 137 351 129L369 141Z', pale)
      + path('M160 148L175 124L196 117L188 129L214 113L230 110L208 127L180 134L182 129ZM283 106L309 110L330 129L310 119L312 125Z', ivory);
    const wisps = line('M119 220Q82 163 138 107M212 74Q256 9 322 66M227 64Q170 34 151 96M379 160Q402 228 374 252', hairLight, 2.4)
      + (short ? '' : line('M142 184C109 246 195 315 124 337M368 164Q403 210 361 286Q348 324 382 340', hairLight, 2));
    const rim = line('M117 206Q113 124 171 84M307 60Q378 85 392 188', pale, 2.4)
      + line('M130 157Q142 112 168 100M357 105Q378 125 381 154', pale, 1.3);
    return group('translate(0 6)', path(cap, shade), .53)
      + path(cap, hairPaint, hairDark, 2.7) + pair(path(lock, hair))
      + group('translate(0 0)', line(marks[fringe], hairLight, 2.2) + gloss + rim, .43)
      + wisps;
  }

  function deerstalker() {
    const panel = path('M114 145Q120 42 241 39Q367 30 397 142L370 177Q256 95 133 178Z', coat, sky, 3);
    const checks = pair(line('M219 42Q158 73 144 145M232 42Q191 75 172 141M246 42Q210 79 200 123'
      + 'M132 94L256 65M123 118L256 87M165 66L256 49M118 134L256 108', light, 2));
    const visor = path('M110 161Q251 49 402 161Q399 182 362 171Q255 143 150 171Q110 186 110 161Z', fabric, sky, 3)
      + line('M119 159Q255 63 390 160M116 168Q237 113 396 167', gold, 2);
    const flap = path('M117 153Q102 120 146 82L230 40Q209 94 117 153Z', coat, sky, 3)
      + line('M118 145Q115 115 157 84L223 46', light, 2);
    return panel + group('translate(0 0)', checks, .46) + pair(flap) + visor
      + pair(path('M256 43Q214 34 223 15Q239 12 256 38Z', dark, sky, 3))
      + dot(256, 38, 9, paint('gold'));
  }

  function scholarCap() {
    const silk = path('M122 162L163 26Q208 9 256 36Q304 9 349 26L390 162Q263 76 122 162Z', coat, sky, 3);
    const hem = path('M121 153Q256 58 391 153L389 180Q245 113 123 180Z', dark, sky, 2.5)
      + line('M128 174Q248 110 384 174M135 147Q256 66 377 147', gold, 3);
    return silk + pair(line('M169 33L146 130M182 31L161 125M196 36L256 101M212 52L256 67', light, 3))
      + hem + path('M256 102L278 126L256 152L234 126Z', fabric, gold, 4)
      + star(256, 127, 14, ivory);
  }

  function monkeyKing() {
    const fur = path('M127 225L92 177L124 180L88 121L144 143L143 77L182 99L211 40L240 69L284 29L298 71L350 43L357 106L405 92L379 151L419 141L386 225Q406 314 325 339L257 385L188 342Q108 297 127 225Z', hairPaint, hairDark, 3);
    const ear = dot(129, 247, 44, hair) + dot(132, 248, 34, shade)
      + line('M114 249Q114 225 137 236L125 258', contour, 4);
    const mask = path('M256 194C203 125 119 188 157 263Q126 290 177 318Q254 409 335 318Q386 290 355 263C393 188 309 125 256 194Z', paint('face'), hairDark, 3)
      + pair(path('M256 207Q190 140 155 231Q151 171 205 163Q235 164 256 194Z', '#ce5943'));
    const tufts = pair(path('M132 203L98 169Q94 208 127 226L114 207L136 217Z', hair)
      + path('M168 111L156 89L173 97ZM219 94L215 60L238 84Z', ivory));
    const muzzle = path('M184 297Q256 222 328 297Q316 350 256 355Q196 350 184 297Z', '#ffe4ba')
      + path('M236 272Q256 264 276 272Q271 284 256 284Q241 284 236 272Z', contour)
      + pair(dot(246, 275, 3, ink))
      + path('M207 297Q254 313 309 292Q255 368 207 297Z', '#a74635', '#763732', 3)
      + path('M211 299Q253 316 305 295Q256 333 211 299Z', ivory);
    const crown = line('M116 179Q156 103 256 133Q356 103 396 179', hairDark, 24)
      + line('M116 179Q156 103 256 133Q356 103 396 179', paint('gold'), 18)
      + pair(line('M262 138C269 97 206 102 210 140C214 166 250 152 232 134', gold, 12))
      + star(230, 119, 18, ivory);
    return fur + group('translate(0 0)', tufts, .55) + pair(ear) + mask + eyes() + muzzle + crown;
  }

  function ornaments() {
    if (style === 'holmes') return deerstalker();
    if (style === 'watson') return pair(path('M256 293Q230 271 217 294Q210 304 201 293Q211 323 256 296Z', hairDark)
      + line('M219 299Q233 295 239 291', hairLight, 1.5));
    if (style === 'liang') return scholarCap()
      + pair(path('M256 293Q228 268 201 320Q229 298 256 296Z', hairDark))
      + path('M199 331Q236 340 256 323Q283 343 314 328Q285 358 279 390L271 373Q270 418 249 427Q252 396 233 372L230 386Z', hairDark)
      + line('M229 345Q255 369 255 402M278 348L270 368', hair, 3);
    if (style === 'alice') return line('M133 161Q256-28 379 161', dark, 11)
      + path('M322 95Q275 87 283 44Q322 32 331 89Q361 56 384 91Q370 126 330 100Z', fabric, dark, 3)
      + dot(326, 96, 13, paint('gold')) + star(322, 91, 9, ivory);
    if (style === 'lizzy') return pair(path('M136 178C94 205 109 258 128 270C167 296 83 311 125 342Q107 320 138 302Q170 285 139 261Q98 223 136 178Z', hairPaint)
      + dot(142, 275, 8, ivory) + dot(142, 290, 5, pale))
      + repeat(15, i => group(`rotate(${i * 8 - 56} 256 219)`, dot(256, 80, 6, ivory)));
    if (short) return line('M129 166L168 143M124 155L163 132', gold, 4);
    const clip = line('M131 159L171 140M139 170L178 150', gold, 3)
      + path('M143 147Q110 136 111 110Q145 121 143 147M146 146Q130 111 151 96Q162 123 146 146', light, pale, 1.5)
      + dot(144, 148, 20, dark) + group('translate(144 148)', insignia());
    const stud = dot(366, 267, 6.5, paint('gold')) + dot(366, 267, 3, pale);
    const gem = line('M366 271L366 302', gold, 2)
      + path('M366 289L375 305L366 321L357 305Z', fabric, gold, 2.5)
      + star(365, 302, 6, ivory);
    return clip + stud + gem;
  }

  function prop() {
    if (style === 'holmes') return group('rotate(34 384 384)',
      path('M375 420H393V559H375Z', dark, gold, 3)
      + group('translate(0 0)', dot(384, 384, 43, pale), .48)
      + '<circle cx="384" cy="384" r="46" fill="none" stroke="#ffd58e" stroke-width="9"/>'
      + line('M350 381Q351 359 377 352M366 384L384 363', ivory, 4));
    if (style === 'watson') return line('M210 355C139 350 105 516 180 485Q194 481 194 457M286 355Q399 345 353 480', sky, 9)
      + line('M176 373Q115 477 166 488M348 383Q368 412 353 459', gold, 4)
      + dot(350, 474, 24, paint('gold')) + dot(350, 474, 17, sky) + dot(350, 474, 12, pale);
    if (style === 'liang') return repeat(5, i => group(`rotate(${i * 13 - 10} 344 526)`,
      path('M344 527Q291 405 341 338Q395 383 371 422L362 430L370 427Q366 475 344 527Z', ivory, mid, 2)
      + line('M344 524Q364 419 343 351', mid, 1.6)));
    if (style === 'wukong') return group('rotate(13 427 385)',
      path('M412 193Q427 175 442 193V564H412Z', '#b2352c', sky, 3)
      + path('M410 184Q427 171 444 184V257H410Z', paint('gold'), '#ab6236', 3)
      + line('M416 212L438 199L416 226L438 214L416 240M413 271H441', gold, 5));
    return '';
  }

  const tilt = pick(10, 9) - 4;
  const pose = `rotate(${tilt} 256 330)`;
  const figure = style === 'wukong'
    ? clothes() + group(pose, monkeyKing()) + prop()
    : group(pose, backHair()) + clothes() + group(pose, face() + frontHair() + ornaments()) + prop();
  const lights = [[59, 114, 9], [429, 189, 16], [401, 359, 11], [68, 383, 14], [453, 462, 6], [129, 288, 5]]
    .map(([x, y, r]) => dot(x, y, r * 2, paint('firefly')) + star(x, y, r, ivory)).join('');
  return '<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512" stroke-linecap="round" stroke-linejoin="round">'
    + gradients() + meadow() + (pick(11, 2) ? reflect(figure) : figure) + lights + '</svg>';
}

if (typeof module !== 'undefined') module.exports = {portraitSVG};
