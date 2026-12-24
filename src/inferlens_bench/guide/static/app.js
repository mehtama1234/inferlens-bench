/* InferLens Guide pages. Every number comes from the gateway's own endpoints. */
(function () {
  'use strict';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var NW = '— · not wired';
  function esc(s) { return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
  function fmt(v, d) { return (v == null || isNaN(+v)) ? NW : (+v).toLocaleString('en-US', { maximumFractionDigits: d == null ? 2 : d, minimumFractionDigits: d == null ? 0 : d }); }

  /* One state machine for every data view: loading -> error(+retry) | empty | populated. */
  function load(el, req, render, emptyMsg) {
    el.setAttribute('aria-busy', 'true'); el.dataset.state = 'loading';
    el.innerHTML = '<div class="skel" role="status"><span class="sr">Loading</span></div>';
    return req().then(function (data) {
      var html = render(data);
      el.removeAttribute('aria-busy');
      if (html == null) { el.dataset.state = 'empty'; el.innerHTML = '<div class="notice ghostbox"><p>' + esc(emptyMsg) + '</p></div>'; return data; }
      el.dataset.state = 'populated'; el.innerHTML = html; return data;
    }, function (err) {
      el.removeAttribute('aria-busy'); el.dataset.state = 'error';
      el.innerHTML = '<div class="notice err-box" role="alert"><p><strong>Could not load.</strong> ' + esc(err.message) + '</p><button type="button" class="cta ghost" data-retry>Retry</button></div>';
      $('[data-retry]', el).addEventListener('click', function () { load(el, req, render, emptyMsg); });
      return null;
    });
  }
  function getJSON(url, opt) {
    return fetch(url, opt).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (b) {
        if (!r.ok) throw new Error('HTTP ' + r.status + (b && b.detail ? ' · ' + (typeof b.detail === 'string' ? b.detail : JSON.stringify(b.detail)) : ''));
        return b;
      });
    });
  }

  function chrome() {
    var b = $('.menu-btn'), n = $('#nav');
    if (b && n) b.addEventListener('click', function () { var o = n.classList.toggle('open'); b.setAttribute('aria-expanded', String(o)); });
  }

  /* ---------- overview ---------- */
  function floorSVG(backends, metrics, wide) {
    var be = backends || [], n = Math.max(be.length, 1);
    var row0 = [
      { variant: 'gate', tag: 'C1', name: 'Client · OpenAI-compatible request' },
      { variant: 'building', tag: 'G2', name: 'Gateway · gateway.py', href: '/' },
      { variant: 'tower', tag: 'R3', name: 'Router · router.py', focus: true, href: '#backends' },
      { variant: 'sheets', tag: 'K4', name: 'KV planner · kv_model.py', href: '/guide/kv' }
    ];
    var row1 = be.length ? be.map(function (b, i) { return { variant: 'container', tag: 'B' + (i + 1), name: b.name, href: '#backends' }; })
      : [{ ghost: true, tag: 'B?', name: 'No backend configured' }];
    row1.push({ ghost: true, tag: 'P' + (n + 1), name: 'Profiler · CLI only, not wired to the gateway', href: '/guide/evidence' });
    var cols = Math.max(4, row1.length);
    var best = be.length ? Math.min.apply(null, be.map(function (b) { return b.ewma_latency_ms; })) : null;
    var m = metrics || {};
    var leaders = wide ? [
      { n: 1, label: 'Best EWMA', value: best == null ? NW : fmt(best) + ' ms', x: 30, y: 30, z: 98, dx: 70, dy: -100, len: 24 },
      { n: 2, label: 'Failovers', value: m.total_failovers == null ? NW : fmt(m.total_failovers, 0), x: 72, y: 20, z: 110, dx: 120, dy: -50, len: 24 },
      { n: 3, label: 'Queued', value: m.admission_queued == null ? NW : fmt(m.admission_queued, 0), x: 72, y: 50, z: 60, dx: 170, dy: -20, len: 24 }
    ] : null;
    return Guide.floor({ cols: cols, G: 96, rows: [row0, row1], leaders: leaders, padL: 16, padR: 16, padTop: 150, extraR: wide ? 230 : 0,
      alt: 'Scale model of the InferLens gateway: client, gateway, router in rust, KV planner, ' + be.length + ' live backend(s) and a ghost profiler.' });
  }
  function legendHTML(backends, metrics) {
    var be = backends || [], m = metrics || {};
    var best = be.length ? Math.min.apply(null, be.map(function (b) { return b.ewma_latency_ms; })) : null;
    var li = [
      ['C1', 'Client request'], ['G2', 'Gateway · FastAPI'], ['R3', 'Router · focus', 1], ['K4', 'KV planner']
    ].map(function (x) { return '<li' + (x[2] ? ' class="focus"' : '') + '><span class="tg">' + x[0] + '</span><span>' + esc(x[1]) + '</span></li>'; });
    be.forEach(function (b, i) { li.push('<li><span class="tg">B' + (i + 1) + '</span><span>' + esc(b.name) + ' · ' + esc(b.circuit.state) + '</span></li>'); });
    li.push('<li><span class="tg">P' + (Math.max(be.length, 1) + 1) + '</span><span>Profiler · ' + NW + '</span></li>');
    li.push('<li class="focus"><span class="tg">①</span><span>Best EWMA ' + (best == null ? NW : fmt(best) + ' ms') + '</span></li>');
    li.push('<li class="focus"><span class="tg">②</span><span>Failovers ' + fmt(m.total_failovers, 0) + '</span></li>');
    li.push('<li class="focus"><span class="tg">③</span><span>Queued ' + fmt(m.admission_queued, 0) + '</span></li>');
    return li.join('');
  }
  function backendsTable(list) {
    if (!list || !list.length) return null;
    var rows = list.map(function (b) {
      var seeded = !b.total_requests;
      return '<tr><td>' + esc(b.name) + '</td><td>' + esc(b.tier) + '</td><td><span class="pill ' + esc(b.circuit.state) + '">' + esc(b.circuit.state) + '</span></td>' +
        '<td class="n">' + fmt(b.ewma_latency_ms) + '<span class="cap"> ms' + (seeded ? ' · seeded, not measured' : '') + '</span></td>' +
        '<td class="n">$' + fmt(b.blended_cost_per_1m, 3) + '</td><td class="n">' + fmt(b.total_successes, 0) + ' / ' + fmt(b.total_failures, 0) + '</td>' +
        '<td class="n">' + fmt(b.in_flight, 0) + '</td><td class="wrap">' + (b.last_error ? esc(b.last_error) : '<span class="cap">none</span>') + '</td></tr>';
    }).join('');
    return '<div class="tbl-wrap"><table><caption class="sr">Live backends from /v1/backends</caption><thead><tr><th scope="col">Backend</th><th scope="col">Tier</th><th scope="col">Circuit</th><th scope="col">EWMA latency</th><th scope="col">Blended / 1M tok</th><th scope="col">OK / failed</th><th scope="col">In flight</th><th scope="col">Last error</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
  }
  function metricTiles(m) {
    if (!m) return null;
    var t = [['Routed requests', m.total_routed_requests, 'since start'], ['Failovers', m.total_failovers, '429 / 5xx / timeout'], ['Admission active', m.admission_active, 'in the gate'], ['Admission queued', m.admission_queued, 'waiting']];
    return '<div class="tiles">' + t.map(function (x) { return '<div class="tile"><p class="eyebrow">' + esc(x[0]) + '</p><div class="v">' + fmt(x[1], 0) + '</div><div class="u">' + esc(x[2]) + '</div></div>'; }).join('') + '</div>';
  }
  function overviewPage() {
    var fig = $('#floor'), leg = $('#legend'), tb = $('#tb'), state = { be: null, m: null };
    function wide() { return window.matchMedia('(min-width:1200px)').matches; }
    function draw() { fig.innerHTML = floorSVG(state.be, state.m, wide()); leg.innerHTML = legendHTML(state.be, state.m); }
    function title(h, ver) {
      tb.innerHTML = Guide.svg('titleblock', { w: 440, dwg: 'IL-01 GATEWAY', rev: ver ? 'v' + ver : NW, scale: '1 : MODULE', status: h ? String(h.status).toUpperCase() + ' · ' + h.backends_count + ' BE' : 'OFFLINE' });
    }
    function refresh() {
      var hp = getJSON('/health').catch(function () { return null; });
      var vp = getJSON('/openapi.json').then(function (o) { return o.info && o.info.version; }).catch(function () { return null; });
      Promise.all([hp, vp]).then(function (r) { title(r[0], r[1]); });
      load($('#backends-body'), function () { return getJSON('/v1/backends'); }, function (d) { state.be = d.backends || []; draw(); return backendsTable(state.be); },
        'No backends configured. Set INFERLENS_BACKENDS_JSON and restart the gateway.').then(function (d) { if (!d) { state.be = null; draw(); } });
      load($('#metrics-body'), function () { return getJSON('/v1/metrics'); }, function (d) { state.m = d; draw(); return metricTiles(d); }, 'No metrics yet.');
    }
    draw(); title(null, null); refresh();
    $('#refresh').addEventListener('click', refresh);
    var mq = window.matchMedia('(min-width:1200px)'); if (mq.addEventListener) mq.addEventListener('change', draw);
  }

  /* ---------- KV planner ---------- */
  function kvFigure(p) {
    var parts = [['Weights', p.model_weights_gb], ['Activations', p.activation_overhead_gb], ['KV for batch', p.total_kv_batch_gb, 1]];
    var spare = Math.max(0, p.usable_vram_gb - p.model_weights_gb - p.activation_overhead_gb - p.total_kv_batch_gb);
    var max = Math.max(p.usable_vram_gb, 1);
    var out = parts.map(function (x) {
      var h = Math.max(6, Math.round(140 * x[1] / max));
      return '<figure' + (x[2] ? ' class="focus"' : '') + '>' + Guide.svg('block', { a: 64, b: 48, h: h, focus: !!x[2], sx: 3, sy: 2, sz: 1, alt: x[0] + ' ' + fmt(x[1]) + ' GiB' }) + '<figcaption>' + esc(x[0]) + '<br>' + fmt(x[1]) + ' GiB</figcaption></figure>';
    }).join('');
    out += '<figure>' + Guide.svg('block', { a: 64, b: 48, h: Math.max(6, Math.round(140 * spare / max)), sx: 3, sy: 2, sz: 1, alt: 'Unallocated headroom ' + fmt(spare) + ' GiB' }) + '<figcaption>Headroom<br>' + fmt(spare) + ' GiB</figcaption></figure>';
    return '<div class="kvfig">' + out + '</div>';
  }
  function kvResult(d) {
    if (!d || !d.kv_plan) return null;
    var p = d.kv_plan, r = d.roofline;
    var cells = [
      ['KV bytes / token', fmt(p.kv_bytes_per_token, 0) + ' B'], ['Allocated / sequence', fmt(p.allocated_kv_per_seq_mb) + ' MiB'],
      ['Paging waste', fmt(p.fragmentation_pct) + ' %'], ['KV budget', fmt(p.kv_budget_gb) + ' GiB'],
      ['Max concurrent seqs', fmt(p.max_concurrent_seqs, 0)], ['Fits in memory', p.fits_in_vram ? 'yes' : 'no'],
      ['Prefill', esc(r.prefill_regime.replace('_', ' ')) + ' · ' + fmt(r.theoretical_ttft_ms) + ' ms floor'],
      ['Decode', esc(r.decode_regime.replace('_', ' ')) + ' · ' + fmt(r.theoretical_itl_ms) + ' ms / tok'],
      ['Decode ceiling', fmt(r.theoretical_decode_tok_s, 1) + ' tok/s'], ['Ridge point', fmt(r.ridge_point_flops_per_byte, 1) + ' FLOP/B']
    ];
    return '<div class="sheet">' + kvFigure(p) + '<div class="figfoot"><p class="cap">FIG. 2 — Memory budget for this plan, drawn to one vertical scale (' + fmt(p.usable_vram_gb) + ' GiB usable). Rust: KV cache for the whole batch.</p></div></div>' +
      '<dl class="kvd" style="margin-top:24px">' + cells.map(function (c) { return '<div><dt>' + c[0] + '</dt><dd>' + c[1] + '</dd></div>'; }).join('') + '</dl>';
  }
  function kvPage() {
    var f = $('#kvform'), out = $('#kv-body'), status = $('#kv-status');
    function body() {
      var o = {}; Array.prototype.forEach.call(f.elements, function (el) { if (!el.name) return; o[el.name] = el.type === 'number' ? +el.value : el.value; }); return o;
    }
    f.addEventListener('submit', function (e) {
      e.preventDefault();
      var bad = Array.prototype.filter.call(f.elements, function (el) { return el.willValidate && !el.checkValidity(); });
      Array.prototype.forEach.call(f.elements, function (el) { if (el.willValidate) el.setAttribute('aria-invalid', String(!el.checkValidity())); });
      if (bad.length) { status.textContent = 'Fix the highlighted field · nothing sent.'; bad[0].focus(); return; }
      status.textContent = 'Sent to POST /v1/kv-plan.';
      load(out, function () { return getJSON('/v1/kv-plan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body()) }); }, kvResult, 'The planner returned no plan.');
    });
  }

  /* ---------- evidence ---------- */
  function cite(x) { return '<li><span class="cite">' + esc(x.file) + ':' + x.line + '</span><br><code>' + esc(x.text) + '</code></li>'; }
  function evidenceHTML(d) {
    if (!d || !d.catches || !d.catches.length) return null;
    return '<div class="ev">' + d.catches.map(function (c, i) {
      return '<article class="card" id="' + esc(c.id) + '"><p class="eyebrow">Catch ' + (i + 1) + '</p><h3>' + esc(c.title) + '</h3>' +
        '<p class="eyebrow">README says</p><ul>' + c.claim.map(cite).join('') + '</ul>' +
        '<p class="eyebrow">Code does</p><ul>' + c.code.map(cite).join('') + '</ul>' +
        '<blockquote>' + esc(c.fact) + '</blockquote></article>';
    }).join('') + '</div>';
  }
  function evidencePage() {
    var el = $('#ev-body');
    load(el, function () { return getJSON('/guide/api/evidence'); }, evidenceHTML, 'No catches found: README and code agree on every checked claim.')
      .then(function (d) { if (!d && /404/.test(el.textContent)) el.innerHTML = '<div class="hatch"><span class="ghostline">' + NW + '</span><p>The source tree is not next to this install, so README and code cannot be compared here. Run the gateway from a checkout.</p></div>'; });
  }

  document.addEventListener('DOMContentLoaded', function () {
    chrome();
    var pg = document.body.dataset.page;
    ({ overview: overviewPage, kv: kvPage, evidence: evidencePage }[pg] || function () {})();
    document.documentElement.setAttribute('data-ready', pg);
  });
})();
