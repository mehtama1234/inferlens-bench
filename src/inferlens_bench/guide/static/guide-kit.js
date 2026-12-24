/* drawing kit — SVG primitives as plain JS.
   Guide.svg(part, props) -> SVG markup string. Guide.floor(opts) -> composed factory floor.
   Iso projection 30°: x = (X - Y)·cos30, y = (X + Y)·sin30 - Z. Text >= 12px at 1:1. */
(function (root) {
  'use strict';
  var T = { paper: '#fbf8f2', sand: '#ece4d5', line: '#dccfba', ink: '#211a16', muted: '#54493f', ctl: '#8f7d69', esp: '#3a2e26', peach: '#e3b98f', rust: '#9b4019', plate: '#e8e0d5', hi: '#fffdf8', tint: 'rgba(155,64,25,.12)', contact: 'rgba(58,46,38,.10)', pshadow: 'rgba(58,46,38,.08)' };
  var MONO = "'JetBrains Mono', ui-monospace, monospace", SANS = "'Inter Tight', system-ui, sans-serif", SERIF = "'Fraunces', Georgia, serif";
  var CO = 0.8660254, uid = 0;
  function f1(v) { return Math.round(v * 10) / 10; }
  function P(p) { return f1(p[0]) + ' ' + f1(p[1]); }
  function poly(ps) { return 'M' + ps.map(P).join('L') + 'Z'; }
  function pl(ps) { return 'M' + ps.map(P).join('L'); }
  function ell(cx, cy, rx, ry) { return 'M' + f1(cx - rx) + ' ' + f1(cy) + 'a' + f1(rx) + ' ' + f1(ry) + ' 0 1 0 ' + f1(2 * rx) + ' 0a' + f1(rx) + ' ' + f1(ry) + ' 0 1 0 ' + f1(-2 * rx) + ' 0Z'; }
  function esc(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }

  /* A drawing context: collects paths and texts, then serialises. */
  function Ctx() { this.out = []; this.defs = []; this.p = function (X, Y, Z) { return [(X - Y) * CO, (X + Y) * 0.5 - (Z || 0)]; }; }
  Ctx.prototype.origin = function (ox, oy) { this.p = function (X, Y, Z) { return [ox + (X - Y) * CO, oy + (X + Y) * 0.5 - (Z || 0)]; }; return this; };
  Ctx.prototype.sh = function (d, o) {
    o = o || {};
    this.out.push('<path d="' + d + '" fill="' + (o.fill || 'none') + '" stroke="' + (o.stroke || 'none') + '" stroke-width="' + (o.sw || 0) + '"' +
      (o.dash ? ' stroke-dasharray="' + o.dash + '"' : '') + (o.clip ? ' clip-path="url(#' + o.clip + ')"' : '') + (o.op != null ? ' opacity="' + o.op + '"' : '') +
      ' stroke-linejoin="round" stroke-linecap="round"/>');
  };
  Ctx.prototype.tx = function (x, y, t, o) {
    o = o || {};
    this.out.push('<text x="' + f1(x) + '" y="' + f1(y) + '" font-family="' + (o.ff || MONO).replace(/"/g, "'") + '" font-size="' + (o.fs || 13) + '" font-weight="' + (o.fw || 400) + '"' +
      (o.st ? ' font-style="' + o.st + '"' : '') + ' fill="' + (o.fill || T.ink) + '" text-anchor="' + (o.anchor || 'start') + '"' + (o.ls ? ' letter-spacing="' + o.ls + '"' : '') +
      (o.cls ? ' class="' + o.cls + '"' : '') + ' style="font-variant-numeric:tabular-nums lining-nums">' + esc(t) + '</text>');
  };
  Ctx.prototype.clip = function (d) { var id = 'guide' + (++uid); this.defs.push('<clipPath id="' + id + '"><path d="' + d + '"/></clipPath>'); return id; };
  Ctx.prototype.raw = function (s) { this.out.push(s); };
  Ctx.prototype.svg = function (w, h, label, cls) {
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + f1(w) + ' ' + f1(h) + '" width="' + f1(w) + '" height="' + f1(h) + '" role="img" aria-label="' + esc(label) + '"' + (cls ? ' class="' + cls + '"' : '') + ' style="overflow:visible;max-width:100%;height:auto">' +
      (this.defs.length ? '<defs>' + this.defs.join('') + '</defs>' : '') + this.out.join('') + '</svg>';
  };

  function box(c, x, y, z, a, b, h, o) {
    o = o || {}; var p = c.p, dark = o.tone === 'esp';
    var tone = dark ? ['#4a3b31', '#3a2e26', '#2e241e'] : [T.paper, T.sand, T.line];
    var top = [p(x, y, z + h), p(x + a, y, z + h), p(x + a, y + b, z + h), p(x, y + b, z + h)];
    var L = [p(x, y + b, z + h), p(x + a, y + b, z + h), p(x + a, y + b, z), p(x, y + b, z)];
    var R = [p(x + a, y, z + h), p(x + a, y + b, z + h), p(x + a, y + b, z), p(x + a, y, z)];
    var st = o.ghost ? T.ctl : (o.focus ? T.rust : T.ink), sw = o.focus ? 2 : 1.5;
    if (o.ghost) { c.sh(poly(L) + poly(R) + poly(top), { fill: 'rgba(251,248,242,.55)', stroke: st, sw: 1.5, dash: '4 3' }); return; }
    c.sh(poly(L), { fill: tone[1], stroke: st, sw: sw }); c.sh(poly(R), { fill: tone[2], stroke: st, sw: sw }); c.sh(poly(top), { fill: tone[0], stroke: st, sw: sw });
    var sd = '', i, k;
    if (o.sx) for (i = 1; i < o.sx; i++) { var Xs = x + a * i / o.sx; sd += pl([p(Xs, y + b, z + 0.5), p(Xs, y + b, z + h - 0.5)]); }
    if (o.sy) for (i = 1; i < o.sy; i++) { var Ys = y + b * i / o.sy; sd += pl([p(x + a, Ys, z + 0.5), p(x + a, Ys, z + h - 0.5)]); }
    if (o.sz) for (k = 1; k < o.sz; k++) { var Zs = z + h * k / o.sz; sd += pl([p(x, y + b, Zs), p(x + a, y + b, Zs), p(x + a, y, Zs)]); }
    if (o.tx) for (i = 1; i < o.tx; i++) { var Xt = x + a * i / o.tx; sd += pl([p(Xt, y, z + h), p(Xt, y + b, z + h)]); }
    if (o.ty) for (i = 1; i < o.ty; i++) { var Yt = y + b * i / o.ty; sd += pl([p(x, Yt, z + h), p(x + a, Yt, z + h)]); }
    if (sd) c.sh(sd, { stroke: o.focus && !dark ? T.rust : (dark ? '#6b5a4c' : T.ctl), sw: 1, op: o.focus && !dark ? 0.55 : 1 });
    if (!dark) c.sh(pl([p(x, y + b, z + h), p(x + a, y + b, z + h), p(x + a, y, z + h)].map(function (q) { return [q[0], q[1] - 1.3]; })), { stroke: T.hi, sw: 1 });
    if (o.focus) c.sh(poly(L) + poly(R) + poly(top), { fill: T.tint });
  }
  function cyl(c, cx, cy, z, r, h, o) {
    o = o || {}; var p = c.p, dark = o.tone === 'esp';
    var c0 = p(cx, cy, z), c1 = p(cx, cy, z + h), rx = r * 1.2247, ry = r * 0.7071;
    var st = o.focus ? T.rust : T.ink, sw = o.focus ? 2 : 1.5;
    var body = 'M' + f1(c1[0] - rx) + ' ' + f1(c1[1]) + 'L' + f1(c0[0] - rx) + ' ' + f1(c0[1]) + 'A' + f1(rx) + ' ' + f1(ry) + ' 0 0 0 ' + f1(c0[0] + rx) + ' ' + f1(c0[1]) + 'L' + f1(c1[0] + rx) + ' ' + f1(c1[1]) + 'A' + f1(rx) + ' ' + f1(ry) + ' 0 0 1 ' + f1(c1[0] - rx) + ' ' + f1(c1[1]) + 'Z';
    var half = 'M' + f1(c1[0]) + ' ' + f1(c1[1] + ry) + 'L' + f1(c0[0]) + ' ' + f1(c0[1] + ry) + 'A' + f1(rx) + ' ' + f1(ry) + ' 0 0 0 ' + f1(c0[0] + rx) + ' ' + f1(c0[1]) + 'L' + f1(c1[0] + rx) + ' ' + f1(c1[1]) + 'A' + f1(rx) + ' ' + f1(ry) + ' 0 0 1 ' + f1(c1[0]) + ' ' + f1(c1[1] + ry) + 'Z';
    c.sh(body, { fill: dark ? '#3a2e26' : T.sand }); c.sh(half, { fill: dark ? '#2e241e' : T.line }); c.sh(body, { stroke: st, sw: sw });
    if (o.rings) { var rd = ''; for (var k = 1; k < o.rings; k++) { var cc = p(cx, cy, z + h * k / o.rings); rd += 'M' + f1(cc[0] - rx) + ' ' + f1(cc[1]) + 'A' + f1(rx) + ' ' + f1(ry) + ' 0 0 0 ' + f1(cc[0] + rx) + ' ' + f1(cc[1]); } c.sh(rd, { stroke: T.ctl, sw: 1 }); }
    c.sh(ell(c1[0], c1[1], rx, ry), { fill: o.open ? T.esp : (dark ? '#4a3b31' : T.paper), stroke: st, sw: sw });
    if (o.focus) c.sh(body + ell(c1[0], c1[1], rx, ry), { fill: T.tint });
  }
  function seg(c, pts, o) { o = o || {}; c.sh(pl(pts), { stroke: o.stroke || (o.focus ? T.rust : T.ink), sw: o.sw || 1.5, dash: o.dash }); }

  /* Station silhouettes on a 72 × 72 footprint; origin = back ground corner. */
  var VARIANTS = ['building', 'pylon', 'cap', 'chip', 'container', 'pack', 'press', 'pipes', 'sheets', 'gate', 'dish', 'flask', 'tower', 'ghost'];
  function station(c, v, fc) {
    var p = c.p, cs = p(36, 36, 0);
    c.sh(ell(cs[0], cs[1] + 4, v === 'pylon' ? 40 : 70, v === 'pylon' ? 14 : 24), { fill: T.contact });
    if (v === 'building') {
      box(c, 0, 0, 0, 72, 72, 56, { focus: fc, sx: 6, sz: 4, sy: 6 });
      var pane = ''; for (var i = 0; i < 6; i++) for (var k = 0; k < 4; k++) { var x0 = 12 * i + 2.5, x1 = 12 * (i + 1) - 2.5, z0 = 14 * k + 3, z1 = 14 * (k + 1) - 3; pane += poly([p(x0, 72, z1), p(x1, 72, z1), p(x1, 72, z0), p(x0, 72, z0)]); }
      c.sh(pane, { fill: fc ? 'rgba(155,64,25,.10)' : T.line, stroke: fc ? T.rust : T.ctl, sw: 1, op: 0.9 });
      box(c, 10, 14, 56, 26, 20, 12, { tone: 'esp', focus: fc, tx: 2 });
      [[16.5, 24], [29.5, 24]].forEach(function (f) { var q = p(f[0], f[1], 68); c.sh(ell(q[0], q[1], 6.4, 3.7), { fill: '#211a16', stroke: T.ctl, sw: 1 }); c.sh('M' + f1(q[0] - 5) + ' ' + f1(q[1]) + 'h10M' + f1(q[0]) + ' ' + f1(q[1] - 3) + 'v6', { stroke: T.ctl, sw: 1 }); });
      box(c, 36, 20, 56, 16, 5, 4, { focus: fc });
      cyl(c, 56, 20, 56, 5, 24, { focus: fc, open: true, rings: 3 });
      box(c, 72, 48, 4, 4, 12, 14, { focus: fc, tone: 'esp' });
      var m = p(74, 54, 12); c.sh(ell(m[0], m[1], 2.4, 2.4), { fill: T.peach });
    } else if (v === 'pylon') {
      box(c, 18, 18, 0, 36, 36, 4, {});
      var bs = [[22, 22], [50, 22], [50, 50], [22, 50]], ts = [[33, 33], [39, 33], [39, 39], [33, 39]];
      var leg = function (i, z) { var t = z / 112; return [bs[i][0] + (ts[i][0] - bs[i][0]) * t, bs[i][1] + (ts[i][1] - bs[i][1]) * t, z]; };
      var br = '';
      [[3, 2], [2, 1]].forEach(function (pr) { for (var z = 4; z < 104; z += 16) { var a1 = leg(pr[0], z), b1 = leg(pr[1], z + 16), b2 = leg(pr[1], z), a2 = leg(pr[0], z + 16); br += pl([p.apply(null, a1), p.apply(null, b1)]) + pl([p.apply(null, b2), p.apply(null, a2)]); } });
      c.sh(br, { stroke: T.muted, sw: 1 });
      [0, 1, 2, 3].forEach(function (i) { seg(c, [p.apply(null, leg(i, 4)), p.apply(null, leg(i, 112))], { sw: i === 0 ? 1 : 1.5, focus: fc }); });
      [[96, 30], [80, 22]].forEach(function (arm) { seg(c, [p(36 - arm[1], 36, arm[0]), p(36 + arm[1], 36, arm[0])], { focus: fc }); [-arm[1], arm[1]].forEach(function (d) { seg(c, [p(36 + d, 36, arm[0]), p(36 + d, 36, arm[0] - 9)], { sw: 1 }); var q = p(36 + d, 36, arm[0] - 10); c.sh(ell(q[0], q[1], 2, 2), { fill: T.esp }); }); });
    } else if (v === 'cap') {
      box(c, 10, 10, 0, 52, 52, 14, { sx: 4, sy: 4, focus: fc });
      var cc = p(36, 36, 14), rx = 24 * 1.2247, ry = 24 * 0.7071, hz = 34;
      var dome = 'M' + f1(cc[0] - rx) + ' ' + f1(cc[1]) + 'A' + f1(rx) + ' ' + hz + ' 0 0 1 ' + f1(cc[0] + rx) + ' ' + f1(cc[1]) + 'A' + f1(rx) + ' ' + f1(ry) + ' 0 0 1 ' + f1(cc[0] - rx) + ' ' + f1(cc[1]) + 'Z';
      c.sh(dome, { fill: T.paper, stroke: fc ? T.rust : T.ink, sw: 1.5 });
      c.sh('M' + f1(cc[0] - rx * 0.86) + ' ' + f1(cc[1] - 14) + 'A' + f1(rx * 0.86) + ' ' + f1(ry * 0.86) + ' 0 0 0 ' + f1(cc[0] + rx * 0.86) + ' ' + f1(cc[1] - 14), { stroke: T.ctl, sw: 1 });
      var el = ''; [[-14, -6], [-4, -24], [10, -18], [20, -4], [-20, -20], [2, -8], [-10, 4], [14, 6]].forEach(function (d) { el += ell(cc[0] + d[0], cc[1] + d[1], 2.6, 2.6); });
      c.sh(el, { fill: T.esp, stroke: T.ink, sw: 0.75 });
    } else if (v === 'chip') {
      box(c, 6, 6, 0, 60, 60, 7, { tone: 'esp', focus: fc });
      var pins = '', x, y; for (x = 10; x <= 62; x += 6.5) pins += pl([p(x, 66, 3.5), p(x, 71, 3.5), p(x, 71, 0)]); for (y = 10; y <= 62; y += 6.5) pins += pl([p(66, y, 3.5), p(71, y, 3.5), p(71, y, 0)]);
      c.sh(pins, { stroke: T.ink, sw: 1.5 });
      box(c, 20, 20, 7, 32, 32, 4, { tx: 4, ty: 4, focus: fc });
    } else if (v === 'container') {
      box(c, 2, 16, 0, 68, 36, 26, { sx: 17, sy: 6, focus: fc }); box(c, 2, 16, 26, 68, 36, 26, { sx: 17, sy: 6, focus: fc });
    } else if (v === 'pack') {
      box(c, 4, 8, 0, 64, 56, 14, { sx: 8, sy: 7, tx: 4, ty: 4, focus: fc });
      cyl(c, 60, 16, 14, 2.6, 6, { tone: 'esp' }); cyl(c, 60, 28, 14, 2.6, 6, { tone: 'esp' });
    } else if (v === 'press') {
      box(c, 4, 8, 0, 64, 56, 8, { sx: 4 }); box(c, 6, 10, 8, 8, 8, 58, {}); box(c, 54, 10, 8, 8, 8, 58, {}); box(c, 4, 8, 66, 62, 12, 8, { tone: 'esp' });
      box(c, 24, 30, 12, 24, 18, 6, { sx: 3, focus: fc }); box(c, 27, 33, 26, 18, 12, 6, { focus: fc }); box(c, 30, 35, 40, 12, 8, 5, { focus: fc });
      c.sh(pl([p(36, 39, 8), p(36, 39, 64)]), { stroke: T.ctl, sw: 1, dash: '4 3' });
    } else if (v === 'pipes') {
      box(c, 2, 2, 0, 68, 68, 4, {}); cyl(c, 20, 22, 4, 14, 44, { rings: 3, focus: fc });
      box(c, 34, 18, 30, 32, 6, 6, { focus: fc }); box(c, 60, 18, 4, 6, 6, 26, { focus: fc }); box(c, 44, 16, 27, 7, 10, 12, { tone: 'esp' });
    } else if (v === 'sheets') {
      for (var s = 0; s < 6; s++) box(c, 8 + s * 1.2, 14 - s * 0.6, s * 3, 56, 42, 2.4, { focus: fc && s === 5 });
      c.sh(poly([p(46, 38, 18.4), p(63, 38, 18.4), p(63, 46, 18.4), p(46, 46, 18.4)]), { stroke: T.ink, sw: 1 });
    } else if (v === 'gate') {
      box(c, 4, 26, 0, 22, 20, 46, { sx: 3, sz: 5, focus: fc }); box(c, 46, 26, 0, 22, 20, 46, { sx: 3, sz: 5, focus: fc });
      box(c, 4, 26, 46, 64, 20, 10, { tone: 'esp' });
      var bars = ''; for (var bx = 30; bx <= 42; bx += 4) bars += pl([p(bx, 46, 2), p(bx, 46, 44)]); c.sh(bars, { stroke: fc ? T.rust : T.ink, sw: 1.5 });
    } else if (v === 'dish') {
      box(c, 18, 18, 0, 36, 36, 10, { focus: fc }); cyl(c, 36, 36, 10, 4, 34, { focus: fc });
      var dc = p(36, 36, 64); c.sh(ell(dc[0], dc[1], 34, 16), { fill: T.paper, stroke: fc ? T.rust : T.ink, sw: 1.5 });
      c.sh(ell(dc[0], dc[1] + 2, 22, 10), { stroke: T.ctl, sw: 1 }); c.sh(ell(dc[0], dc[1] + 3, 10, 4.5), { stroke: T.ctl, sw: 1 });
      seg(c, [[dc[0], dc[1] + 4], [dc[0], dc[1] - 22]], { sw: 1.5 }); c.sh(ell(dc[0], dc[1] - 23, 2.5, 2.5), { fill: T.esp });
    } else if (v === 'flask') {
      box(c, 4, 4, 0, 64, 64, 6, { sx: 4, sy: 4 });
      [[22, 24, 12], [48, 46, 10]].forEach(function (f, i) {
        var b0 = p(f[0], f[1], 6), r = f[2], rx2 = r * 1.2247, ry2 = r * 0.7071, nh = 26 + i * 6;
        var body = 'M' + f1(b0[0] - rx2) + ' ' + f1(b0[1]) + 'A' + f1(rx2) + ' ' + f1(ry2) + ' 0 0 0 ' + f1(b0[0] + rx2) + ' ' + f1(b0[1]) + 'L' + f1(b0[0] + 3) + ' ' + f1(b0[1] - nh) + 'L' + f1(b0[0] + 3) + ' ' + f1(b0[1] - nh - 14) + 'L' + f1(b0[0] - 3) + ' ' + f1(b0[1] - nh - 14) + 'L' + f1(b0[0] - 3) + ' ' + f1(b0[1] - nh) + 'Z';
        c.sh(body, { fill: i === 0 && fc ? 'rgba(155,64,25,.12)' : T.paper, stroke: i === 0 && fc ? T.rust : T.ink, sw: i === 0 && fc ? 2 : 1.5 });
        c.sh('M' + f1(b0[0] - rx2 * 0.7) + ' ' + f1(b0[1] - 8) + 'L' + f1(b0[0] + rx2 * 0.7) + ' ' + f1(b0[1] - 8), { stroke: T.ctl, sw: 1 });
      });
    } else if (v === 'tower') {
      box(c, 16, 16, 0, 40, 40, 6, {}); cyl(c, 36, 36, 6, 9, 70, { rings: 5, focus: fc });
      box(c, 22, 22, 76, 28, 28, 14, { tone: 'esp', focus: fc, tx: 3 }); box(c, 20, 20, 90, 32, 32, 3, {});
    } else {
      var a = 60, bb = 60, h = 44, hex = [p(6, 6, h), p(6 + a, 6, h), p(6 + a, 6, 0), p(6 + a, 6 + bb, 0), p(6, 6 + bb, 0), p(6, 6 + bb, h)];
      var id = c.clip(poly(hex)), hd = ''; var o = p(0, 0, 0);
      for (var kk = -260; kk < 260; kk += 11.3) hd += 'M' + f1(o[0] + kk - 130) + ' ' + f1(o[1] + 140) + 'L' + f1(o[0] + kk + 130) + ' ' + f1(o[1] - 120);
      box(c, 6, 6, 0, a, bb, h, { ghost: true }); c.sh(hd, { stroke: T.ctl, sw: 1, clip: id, op: 0.55 });
    }
  }

  var parts = {
    block: function (o) {
      var a = +o.a || 96, b = +o.b || 64, h = +o.h || 48, pad = 14, c = new Ctx().origin(pad + b * CO, pad + h);
      var m = c.p(a / 2, b / 2, 0); if (o.shadow !== false) c.sh(ell(m[0], m[1] + 3, (a + b) * CO * 0.56, (a + b) * 0.21), { fill: T.contact });
      box(c, 0, 0, 0, a, b, h, { tone: o.tone, focus: o.focus, sx: o.sx || 4, sy: o.sy || 3, sz: o.sz || 2 });
      return c.svg((a + b) * CO + pad * 2, (a + b) / 2 + h + pad * 2 + 8, o.alt || 'Iso block');
    },
    station: function (o) {
      var c = new Ctx().origin(100, 150); station(c, o.variant || 'building', !!o.focus);
      if (o.tag) { var tp = c.p(72, 72, 0), w = String(o.tag).length * 7.8 + 12; c.sh('M' + f1(tp[0] - w / 2) + ' ' + f1(tp[1] + 8) + 'h' + f1(w) + 'v20h' + f1(-w) + 'Z', { fill: T.paper, stroke: o.focus ? T.rust : T.ink, sw: o.focus ? 1.5 : 1 }); c.tx(tp[0], tp[1] + 22, o.tag, { anchor: 'middle', fs: 12, fw: 500, fill: o.focus ? T.rust : T.ink }); }
      return c.svg(200, 250, o.alt || ((o.variant || 'building') + ' station'), o.cls);
    },
    plate: function (o) {
      var a = +o.a || 360, b = +o.b || 240, G = +o.grid || 0, pad = 8, t = 6, m = 10, c = new Ctx().origin(pad + b * CO, pad);
      plate(c, 0, 0, a, b, G); return c.svg((a + b) * CO + pad * 2 + 6, (a + b) / 2 + pad * 2 + t + 6, 'Ground plate');
    },
    shadow: function (o) { var rx = +o.rx || 60, ry = +o.ry || 18, c = new Ctx(); c.sh(ell(rx + 2, ry + 2, rx, ry), { fill: T.contact }); return c.svg(rx * 2 + 4, ry * 2 + 4, 'Contact shadow'); },
    ghost: function (o) {
      var a = +o.a || 72, b = +o.b || 56, h = +o.h || 40, pad = 14, iso = (a + b) * CO, W = Math.max(iso + pad * 2, 220), H0 = (a + b) / 2 + h + pad * 2;
      var c = new Ctx().origin((W - iso) / 2 + b * CO, pad + h), p = c.p;
      var hex = [p(0, 0, h), p(a, 0, h), p(a, 0, 0), p(a, b, 0), p(0, b, 0), p(0, b, h)], id = c.clip(poly(hex)), hd = '';
      for (var k = -H0; k < W + H0; k += 11.3) hd += 'M' + f1(k) + ' ' + f1(H0) + 'L' + f1(k + H0) + ' 0';
      box(c, 0, 0, 0, a, b, h, { ghost: true }); c.sh(hd, { stroke: T.ctl, sw: 1, clip: id, op: 0.55 });
      var by = H0 + 8; c.tx(W / 2, by, o.label || 'Not built', { anchor: 'middle', fs: 13, fw: 500 });
      c.tx(W / 2, by + 17, '· 0 measured yet', { anchor: 'middle', fs: 12, fill: T.muted });
      if (o.source) c.tx(W / 2, by + 33, o.source, { anchor: 'middle', fs: 12, fill: T.muted });
      return c.svg(W, by + (o.source ? 40 : 24), 'Ghost part: ' + (o.label || '') + ', 0 measured yet');
    },
    dial: function (o) {
      var min = +o.min || 0, max = o.max != null ? +o.max : 12, flip = +o.flip, has = o.value !== '' && o.value != null && !isNaN(+o.value), value = has ? +o.value : null;
      var unit = o.unit || '', label = o.label || 'Dial', dec = o.decimals != null ? +o.decimals : 1, c = new Ctx(), cx = 140, cy = 128, R = 104, RF = 90, a0 = -225, a1 = 45;
      function ang(v) { return (a0 + (Math.max(min, Math.min(max, v)) - min) / (max - min) * (a1 - a0)) * Math.PI / 180; }
      function at(v, r) { return [cx + r * Math.cos(ang(v)), cy + r * Math.sin(ang(v))]; }
      c.sh(ell(cx, cy + 7, R, R), { fill: T.line, stroke: T.ink, sw: 1.5 }); c.sh(ell(cx, cy, R, R), { fill: T.sand, stroke: T.ink, sw: 1.5 });
      c.sh('M' + (cx - R + 6) + ' ' + (cy - 8) + 'A' + (R - 6) + ' ' + (R - 6) + ' 0 0 1 ' + (cx + 8) + ' ' + (cy - R + 6), { stroke: T.hi, sw: 1 });
      c.sh(ell(cx, cy, RF, RF), { fill: T.paper, stroke: T.line, sw: 1 });
      var A = at(flip, RF - 2), B = at(max, RF - 2), C2 = at(max, RF - 16), D = at(flip, RF - 16), lg = Math.abs(ang(max) - ang(flip)) > Math.PI ? 1 : 0;
      var zone = 'M' + P(A) + 'A' + (RF - 2) + ' ' + (RF - 2) + ' 0 ' + lg + ' 1 ' + P(B) + 'L' + P(C2) + 'A' + (RF - 16) + ' ' + (RF - 16) + ' 0 ' + lg + ' 0 ' + P(D) + 'Z';
      var id = c.clip(zone), hd = ''; for (var k = -300; k < 300; k += 8) hd += 'M' + k + ' 300L' + (k + 300) + ' 0';
      c.sh(zone, { fill: T.sand }); c.sh(hd, { stroke: T.ctl, sw: 1, clip: id, op: 0.6 });
      var maj = '', mi = '', mc = '', steps = 48;
      for (var i = 0; i <= steps; i++) { var v = min + i * (max - min) / steps, isMaj = i % 8 === 0, isMin = !isMaj && i % 4 === 0, s = pl([at(v, RF - 2), at(v, isMaj ? RF - 16 : isMin ? RF - 11 : RF - 6)]); if (isMaj) maj += s; else if (isMin) mi += s; else mc += s; }
      c.sh(mc, { stroke: T.ctl, sw: 0.75 }); c.sh(mi, { stroke: T.muted, sw: 1 }); c.sh(maj, { stroke: T.ink, sw: 1.5 });
      var span = max - min, stp = [1, 2, 5, 10, 20, 25, 50, 100, 200, 500].filter(function (x) { return span / x <= 7; })[0] || span / 6; for (var vv = min; vv <= max + 1e-9; vv += stp) { var q = at(vv, RF - 28); c.tx(q[0], q[1] + 4, Math.round(vv * 10) / 10, { anchor: 'middle', fs: 12, fill: T.muted }); }
      c.sh(pl([at(flip, RF + 2), at(flip, RF - 20)]), { stroke: T.ink, sw: 1.5, dash: '3 2' });
      var fl = at(flip, R + 14); c.tx(fl[0], fl[1] + 4, (o.flipLabel || 'flip') + ' ' + Math.round(flip * 10) / 10, { anchor: fl[0] < cx - 4 ? 'end' : fl[0] > cx + 4 ? 'start' : 'middle', fs: 12, fw: 500 });
      var holds = has ? value < flip : null;
      if (has) {
        var tip = at(value, RF - 8), bl = at(value + (max - min) * 0.5, 14), n = ang(value) + Math.PI / 2, w = 3.2;
        var needle = [tip, [cx + w * Math.cos(n), cy + w * Math.sin(n)], bl, [cx - w * Math.cos(n), cy - w * Math.sin(n)]];
        c.sh(poly(needle.map(function (q) { return [q[0] + 2, q[1] + 2]; })), { fill: 'rgba(58,46,38,.28)' }); c.sh(poly(needle), { fill: o.focus ? T.rust : T.ink });
      }
      c.sh(ell(cx + 2, cy + 2, 8, 8), { fill: 'rgba(58,46,38,.28)' }); c.sh(ell(cx, cy, 8, 8), { fill: T.esp, stroke: T.ink, sw: 1.5 }); c.sh(ell(cx, cy, 3, 3), { fill: T.paper });
      var rv = has ? value.toFixed(dec) : '—';
      c.tx(cx - 34, 292, rv, { anchor: 'end', ff: SERIF, fs: 36 }); c.tx(cx - 30, 292, unit, { fs: 12, fill: T.muted });
      var stamp = holds == null ? 'NO READING' : (holds ? (o.holds || 'HOLDS') : (o.flips || 'FLIPS')), sw2 = stamp.length * 9 + 22, sx0 = cx + 14, col = holds === false && o.focus ? T.rust : T.ink;
      c.sh('M' + sx0 + ' 268h' + sw2 + 'v28h' + (-sw2) + 'Z', { fill: T.paper, stroke: col, sw: 1.5, dash: holds == null ? '4 3' : null });
      c.sh('M' + (sx0 + 3) + ' 271h' + (sw2 - 6) + 'v22h' + (-(sw2 - 6)) + 'Z', { stroke: col, sw: 0.75 });
      c.tx(sx0 + sw2 / 2, 287, stamp, { anchor: 'middle', fs: 14, fw: 500, ls: 2, fill: col });
      c.tx(cx, 324, label.toUpperCase(), { anchor: 'middle', fs: 12, fill: T.muted, ls: 0.6 });
      return c.svg(280, 330, label + ': ' + rv + ' ' + unit + ', flip point ' + flip + ', ' + stamp);
    },
    titleblock: function (o) {
      var w = +o.w || 440, c = new Ctx(), cells = [['DWG', o.dwg || 'Guide-000'], ['REV', o.rev || 'A'], ['SCALE', o.scale || 'NTS'], ['STATUS', o.status || 'DRAFT']], cw = [0.34, 0.14, 0.2, 0.32], xx = 0, dv = '';
      c.sh('M0.75 0.75h' + (w - 1.5) + 'v44.5h' + -(w - 1.5) + 'Z', { fill: T.paper, stroke: T.ink, sw: 1.5 });
      cells.forEach(function (cl, i) { if (i) dv += 'M' + f1(xx) + ' 0.75V45.25'; c.tx(xx + 8, 16, cl[0], { fs: 12, fill: T.muted, ls: 0.8 }); c.tx(xx + 8, 36, cl[1], { fs: 13, fw: 500 }); xx += cw[i] * w; });
      c.sh(dv, { stroke: T.ink, sw: 1 });
      return c.svg(w, 46, 'Title block ' + cells.map(function (x) { return x[0] + ' ' + x[1]; }).join(', '));
    },
    leader: function (o) {
      /* origin = the dot. Returns a <g> to place inside a composed SVG. */
      var dx = +o.dx, dy = +o.dy, len = +o.len || 16, dir = dx >= 0 ? 1 : -1, col = o.focus ? T.rust : T.muted, c = new Ctx();
      var E = [o.x + dx, o.y + dy], F = [E[0] + len * dir, E[1]];
      c.sh(pl([[o.x, o.y], E, F]), { stroke: col, sw: o.focus ? 1.5 : 1 }); c.sh(ell(o.x, o.y, 2.5, 2.5), { fill: col });
      c.tx(F[0] + 8 * dir, F[1] + 4.5, o.n + '  ' + o.label, { anchor: dir > 0 ? 'start' : 'end', fs: o.fs || 14, fw: 500, fill: o.focus ? T.rust : T.ink, cls: 'guide-lbl' });
      if (o.value) c.tx(F[0] + 8 * dir, F[1] + 24, o.value, { anchor: dir > 0 ? 'start' : 'end', fs: 15, ff: SANS, fill: T.muted, cls: 'guide-lbl' });
      return c.out.join('');
    },
    detail: function (o) {
      var c = new Ctx(), cx = 110, cy = 104, r = 92, id = c.clip(ell(cx, cy, r - 3, r - 3)), st = o.focus ? T.rust : T.ink, sw = o.focus ? 2 : 1.5;
      c.sh(ell(cx + 4, cy + 4, r, r), { fill: T.pshadow }); c.sh(ell(cx, cy, r, r), { fill: T.paper, stroke: T.ink, sw: 1.5 });
      c.origin(cx - 6, cy - 70); var p = c.p;
      var top = [p(0, 0, 0), p(120, 0, 0), p(120, 90, 0), p(0, 90, 0)], L = [p(0, 90, 0), p(120, 90, 0), p(120, 90, -48), p(0, 90, -48)], R = [p(120, 0, 0), p(120, 90, 0), p(120, 90, -48), p(120, 0, -48)];
      c.sh(poly(L), { fill: '#3a2e26', stroke: st, sw: sw, clip: id }); c.sh(poly(R), { fill: '#2e241e', stroke: st, sw: sw, clip: id }); c.sh(poly(top), { fill: '#4a3b31', stroke: st, sw: sw, clip: id });
      var lv = ''; for (var i = 1; i < 8; i++) lv += pl([p(8, 90, -6 * i), p(112, 90, -6 * i)]); c.sh(lv, { stroke: T.ctl, sw: 1, clip: id });
      [[32, 45], [86, 45]].forEach(function (f) { var q = p(f[0], f[1], 0), rx = 26.9, ry = 15.6, bl = ''; c.sh(ell(q[0], q[1], rx, ry), { fill: '#211a16', stroke: T.ctl, sw: 1, clip: id }); for (var k = 0; k < 5; k++) { var t = k * Math.PI * 2 / 5; bl += 'M' + f1(q[0]) + ' ' + f1(q[1]) + 'L' + f1(q[0] + rx * 0.9 * Math.cos(t)) + ' ' + f1(q[1] + ry * 0.9 * Math.sin(t)); } c.sh(bl, { stroke: T.ctl, sw: 1.5, clip: id }); c.sh(ell(q[0], q[1], 3, 2), { fill: T.peach, clip: id }); });
      if (o.focus) c.sh(poly(L) + poly(R) + poly(top), { fill: T.tint, clip: id });
      c.origin(0, 0); c.sh(ell(cx, cy, r - 5, r - 5), { stroke: T.line, sw: 1 }); c.sh(ell(cx, cy, r, r), { stroke: T.ink, sw: 1.5 });
      c.tx(cx, 2 * r + 34, o.label || 'DETAIL A · 4:1', { anchor: 'middle', fs: 12, fw: 500, ls: 0.6 });
      return c.svg(220, 236, (o.label || 'Detail') + ': magnified part');
    },
    bar: function (o) {
      var w = +o.w || 300, max = +o.max || 20, c = new Ctx(), lw = 150, y = 18, bh = 14, has = o.value !== '' && o.value != null && !isNaN(+o.value), v = has ? +o.value : null, ev = o.evidence || 'sourced';
      c.tx(0, y + 11, o.label || '', { fs: 13, fw: 500 });
      var ticks = ''; for (var i = 0; i <= 10; i++) ticks += 'M' + (lw + w * i / 10) + ' ' + (y + bh + 4) + 'v' + (i % 5 === 0 ? 6 : 3);
      c.sh('M' + lw + ' ' + (y + bh + 4) + 'h' + w + ticks, { stroke: T.line, sw: 1 });
      var col = o.focus ? T.rust : T.ink, bw = has ? Math.max(2, w * Math.min(v, max) / max) : w, rect = 'M' + (lw + 0.75) + ' ' + (y + 0.75) + 'h' + f1(bw - 1.5) + 'v' + (bh - 1.5) + 'h' + f1(-(bw - 1.5)) + 'Z';
      if (!has || ev === 'unknown') { var id = c.clip(rect), hd = ''; for (var k = lw - 20; k < lw + bw + 20; k += 8) hd += 'M' + k + ' ' + (y + bh) + 'L' + (k + bh) + ' ' + y; c.sh(rect, { fill: 'rgba(251,248,242,.6)', stroke: T.ctl, sw: 1.5, dash: '4 3' }); c.sh(hd, { stroke: T.ctl, sw: 1, clip: id }); }
      else if (ev === 'sourced') c.sh(rect, { fill: col, stroke: col, sw: 1.5 });
      else if (ev === 'worked out') c.sh(rect, { fill: o.focus ? T.tint : T.sand, stroke: col, sw: 1.5, dash: '6 4' });
      else if (ev === 'typed in') c.sh(rect, { fill: o.focus ? T.tint : T.sand, stroke: col, sw: 1.5, dash: '1.5 3.5' });
      else c.sh('M' + lw + ' ' + (y + 3) + 'h' + f1(bw) + 'M' + lw + ' ' + (y + bh - 3) + 'h' + f1(bw), { stroke: col, sw: 2 });
      var rv = has ? String(o.display || v) : '—';
      c.tx(lw + w + 18, y + 16, rv, { ff: SERIF, fs: 30, fill: has ? T.ink : T.muted }); if (has && o.unit) c.tx(lw + w + 26 + rv.length * 15, y + 16, o.unit, { fs: 12, fill: T.muted });
      c.tx(0, y + 29, o.note || ((has ? ev : '· 0 measured yet') + (o.source ? ' · ' + o.source : '')), { fs: 12, fill: T.muted });
      return c.svg(lw + w + 130, 50, (o.label || '') + ': ' + rv + ' (' + ev + ')');
    },
    evidence: function (o) {
      var k = o.kind || 'sourced', c = new Ctx(), y = 12;
      if (k === 'sourced') c.sh('M0 ' + y + 'h64', { stroke: T.ink, sw: 1.5 });
      if (k === 'worked out') c.sh('M0 ' + y + 'h64', { stroke: T.ink, sw: 1.5, dash: '6 4' });
      if (k === 'typed in') c.sh('M0 ' + y + 'h64', { stroke: T.ink, sw: 1.5, dash: '1.5 3.5' });
      if (k === 'unknown') { var d = 'M0 5h64v14h-64Z', id = c.clip(d), hd = ''; c.sh(d, { stroke: T.ctl, sw: 1, dash: '4 3' }); for (var i = -14; i < 70; i += 8) hd += 'M' + i + ' 19L' + (i + 14) + ' 5'; c.sh(hd, { stroke: T.ctl, sw: 1, clip: id }); }
      if (k === 'conflict') c.sh('M0 ' + (y - 2) + 'h64M0 ' + (y + 2) + 'h64', { stroke: T.ink, sw: 1 });
      if (o.label !== false) c.tx(76, y + 4.5, k, { fs: 13 });
      return c.svg(o.label === false ? 64 : 180, 24, 'Evidence: ' + k);
    }
  };

  function plate(c, x0, y0, a, b, G) {
    var p = c.p, m = 10, t = 6, cs = [p(x0, y0, 0), p(x0 + a, y0, 0), p(x0 + a, y0 + b, 0), p(x0, y0 + b, 0)], dn = function (q) { return [q[0], q[1] + t]; };
    c.sh(poly([cs[0], cs[1], dn(cs[1]), dn(cs[2]), dn(cs[3]), cs[3]].map(function (q) { return [q[0] + 6, q[1] + 6]; })), { fill: T.pshadow });
    c.sh(poly([cs[3], cs[2], dn(cs[2]), dn(cs[3])]), { fill: T.sand, stroke: T.line, sw: 1 }); c.sh(poly([cs[2], cs[1], dn(cs[1]), dn(cs[2])]), { fill: T.line, stroke: T.line, sw: 1 });
    c.sh(poly(cs), { fill: T.plate, stroke: T.line, sw: 1 });
    c.sh(poly([p(x0 + m, y0 + m, 0), p(x0 + a - m, y0 + m, 0), p(x0 + a - m, y0 + b - m, 0), p(x0 + m, y0 + b - m, 0)]), { fill: T.paper });
    if (G) { var gd = '', x, y; for (x = G; x < a - 1; x += G) gd += pl([p(x0 + x, y0 + m, 0), p(x0 + x, y0 + b - m, 0)]); for (y = G; y < b - 1; y += G) gd += pl([p(x0 + m, y0 + y, 0), p(x0 + a - m, y0 + y, 0)]); c.sh(gd, { stroke: T.sand, sw: 1 }); }
    c.sh(pl([cs[3], cs[2], cs[1]].map(function (q) { return [q[0], q[1] - 1]; })), { stroke: T.hi, sw: 1 });
  }

  /* Composed factory floor: stations on one plate, one spine, leaders to the focus.
     opts: { cols, rows:[ [ {variant,tag,focus,ghost,href,name} ] ], G, leaders:[{n,label,value,x,y,z,dx,dy,len}], animate } */
  function floor(o) {
    var G = o.G || 110, cols = o.cols, rows = o.rows, nrows = rows.length, a = cols * G, b = (nrows * 2 - 1) * G;
    var W = (a + b) * CO + (o.padL || 20) + (o.padR || 20), padTop = o.padTop || 130, P0 = [(o.padL || 20) + b * CO, padTop];
    var c = new Ctx().origin(P0[0], P0[1]), out = [], k = 0, focusAt = null;
    plate(c, 0, 0, a, b, G); out.push('<g class="guide-fade">' + c.out.join('') + '</g>'); c.out = [];
    for (var r = 0; r < nrows - 1; r++) { box(c, 12, (2 * r + 1) * G + G / 2 - 16, 0, a - 24, 32, 6, { tone: 'esp', sx: cols * 3 }); }
    out.push('<g class="guide-drop" style="animation-delay:60ms">' + c.out.join('') + '</g>'); c.out = [];
    var sc = o.scale || 0.86, off = (G - 72 * sc) / 2;
    rows.forEach(function (row, j) {
      row.forEach(function (s, i) {
        var X = i * G + off, Y = 2 * j * G + off, anc = c.p(X, Y, 0), sub = new Ctx().origin(0, 0);
        station(sub, s.ghost ? 'ghost' : s.variant, !!s.focus);
        var g = '<g transform="translate(' + f1(anc[0]) + ' ' + f1(anc[1]) + ') scale(' + sc + ')">' + sub.out.join('') + '</g>';
        if (sub.defs.length) c.defs = c.defs.concat(sub.defs);
        var tagp = c.p(X + 72 * sc, Y + 72 * sc, 0), tw = String(s.tag).length * 8.6 + 12;
        var tag = '<g class="guide-tag"><path d="M' + f1(tagp[0] - tw / 2) + ' ' + f1(tagp[1] + 6) + 'h' + f1(tw) + 'v20h' + f1(-tw) + 'Z" fill="' + T.paper + '" stroke="' + (s.focus ? T.rust : T.ink) + '" stroke-width="' + (s.focus ? 1.5 : 1) + '"/><text x="' + f1(tagp[0]) + '" y="' + f1(tagp[1] + 20) + '" font-family="' + MONO.replace(/"/g, "'") + '" font-size="14" font-weight="500" text-anchor="middle" fill="' + (s.focus ? T.rust : T.ink) + '">' + esc(s.tag) + '</text></g>';
        var delay = s.focus ? 140 + 24 * 45 : 140 + (k++) * 45;
        var inner = g + tag, title = '<title>' + esc(s.tag + ' ' + (s.name || '')) + '</title>';
        out.push('<g class="guide-drop' + (s.ghost ? ' guide-ghost' : '') + '" style="animation-delay:' + delay + 'ms">' + (s.href ? '<a href="' + esc(s.href) + '" class="guide-st" aria-label="' + esc(s.tag + ' ' + (s.name || '')) + '">' + title + inner + '</a>' : inner) + '</g>');
        if (s.focus) focusAt = { X: X, Y: Y, sc: sc };
      });
    });
    if (focusAt && o.leaders) {
      var lg = '';
      o.leaders.forEach(function (l) { var q = c.p(focusAt.X + l.x * focusAt.sc, focusAt.Y + l.y * focusAt.sc, l.z * focusAt.sc); lg += parts.leader({ x: q[0], y: q[1], dx: l.dx, dy: l.dy, len: l.len, n: l.n, label: l.label, value: l.value, focus: true }); });
      out.push('<g class="guide-fade guide-leaders" style="animation-delay:' + (140 + 25 * 45) + 'ms">' + lg + '</g>');
    }
    var H = P0[1] + (a + b) / 2 + 30, vb = '0 0 ' + f1(W + (o.extraR || 0)) + ' ' + f1(H);
    if (focusAt) {
      var fa = c.p(focusAt.X, focusAt.Y, 0), cr = o.crop || o.detailBox;
      if (cr) {
        var bx = [fa[0] - cr.l, fa[1] - cr.t, cr.w, cr.h];
        if (o.crop) vb = bx.map(f1).join(' ');
        if (o.detailBox) out.push('<g class="guide-fade"><path d="M' + f1(bx[0]) + ' ' + f1(bx[1]) + 'h' + f1(bx[2]) + 'v' + f1(bx[3]) + 'h' + f1(-bx[2]) + 'Z" fill="none" stroke="' + T.rust + '" stroke-width="3" stroke-dasharray="10 6"/><text x="' + f1(bx[0] + 8) + '" y="' + f1(bx[1] - 12) + '" font-family="' + MONO.replace(/"/g, "'") + '" font-size="64" font-weight="500" fill="' + T.rust + '">DETAIL A</text></g>');
      }
      if (o.detailAt) out.push('<g class="guide-fade" style="animation-delay:' + (140 + 26 * 45) + 'ms" transform="translate(' + o.detailAt[0] + ' ' + o.detailAt[1] + ')">' + parts.detail({ label: 'DETAIL A · 4:1', focus: true }).replace(/^<svg[^>]*>/, '').replace(/<\/svg>$/, '') + '</g>');
    }
    return '<svg xmlns="http://www.w3.org/2000/svg" class="guide-floor' + (o.cls ? ' ' + o.cls : '') + '" viewBox="' + vb + '" role="img" aria-label="' + esc(o.alt || 'Factory floor scale model') + '">' + (c.defs.length ? '<defs>' + c.defs.join('') + '</defs>' : '') + out.join('') + '</svg>';
  }

  root.Guide = { T: T, svg: function (part, o) { return parts[part](o || {}); }, floor: floor, variants: VARIANTS, iso: CO };
})(window);
