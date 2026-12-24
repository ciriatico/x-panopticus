import { api, at, h, query, toast } from './dom.js';
import { explain, n, t } from './i18n.js';
import { later, networkTabs, select } from './view_read.js';

const SIZE = 1000, WAYS = ['retweet', 'quote', 'reply', 'mention'];
// The same colours go into the Gephi file (infrastructure/graph.py).
const COLOURS = ['#2f6fd0', '#a88700', '#8a55c4', '#199a6b', '#c155a8', '#6f8416', '#1f9bb0', '#5b63c9'], NO_GROUP = '#838a96';
const METHODS = ['louvain', 'leiden', 'greedy', 'propagation'], DETAILS = [.8, 1, 1.5, 2.5];
const RED = '#9d3640', INK = '#16181d';  // what a saved image uses, since it leaves the page's stylesheet behind
const dot = colour => { const el = h('i', { class: 'dot' }); el.style.background = colour; return el; };

/** Draws once; moving and zooming only change the viewBox. Colours are attributes, so a saved image keeps them. */
function drawing(data, onpick, colour) {
  const top = Math.max(...data.nodes.map(x => x.in), 1), at = new Map();
  for (const x of data.nodes) at.set(x.name, { ...x, px: 40 + x.x * (SIZE - 80), py: 40 + x.y * (SIZE - 80), r: 3.5 + 13 * Math.sqrt(x.in / top) });
  const line = ([a, b]) => { const p = at.get(a), q = at.get(b); return `M${p.px.toFixed(1)} ${p.py.toFixed(1)}L${q.px.toFixed(1)} ${q.py.toFixed(1)}`; };
  const faint = Math.max(.08, Math.min(.4, 60 / Math.sqrt(data.links.length || 1) / 10));
  const all = h('path', { d: data.links.map(line).join(''), stroke: 'currentColor', 'stroke-opacity': faint, 'stroke-width': .8, fill: 'none', 'vector-effect': 'non-scaling-stroke' });
  const chosen = h('path', { class: 'chosen', fill: 'none', stroke: RED, 'stroke-width': 1.8, 'vector-effect': 'non-scaling-stroke' });
  const circles = h('g'), names = h('g', { 'font-family': 'Barlow, system-ui, sans-serif', fill: 'currentColor', stroke: '#ffffff', 'paint-order': 'stroke', 'stroke-linejoin': 'round' });
  const ordered = [...at.values()].sort((a, b) => b.in - a.in || b.out - a.out);
  for (const x of ordered) {
    x.el = h('circle', { cx: x.px, cy: x.py, r: x.r, fill: colour(x), 'stroke-width': x.collected ? 1.8 : 0, stroke: 'currentColor', 'data-name': x.name }, h('title', {}, `@${x.name}`));
    circles.append(x.el);
  }
  const svg = h('svg', { viewBox: `0 0 ${SIZE} ${SIZE}`, xmlns: 'http://www.w3.org/2000/svg', role: 'img', 'aria-label': t('g_count', n(data.nodes.length), n(data.links.length)) }, all, chosen, circles, names);
  let box = { x: 0, y: 0, w: SIZE }, near = null;

  /** Names go from the most linked down, skipping whatever would cover another name. */
  const label = () => {
    const seen = svg.getBoundingClientRect(), unit = box.w / (Math.min(seen.width, seen.height) || SIZE), size = 13 * unit, taken = [], put = [];
    names.setAttribute('stroke-width', 3 * unit);
    const inside = x => x.px > box.x - 50 * unit && x.px < box.x + box.w && x.py > box.y && x.py < box.y + box.w;
    for (const x of near ? [...ordered.filter(v => near.first === v.name), ...ordered.filter(v => near.all.has(v.name) && near.first !== v.name)] : ordered) {
      if (!inside(x) || put.length > 90) continue;
      const w = x.name.length * size * .58, r = { x: x.px + x.r + 2 * unit, y: x.py - size * .6, w, h: size * 1.15 };
      if (taken.some(o => r.x < o.x + o.w && o.x < r.x + r.w && r.y < o.y + o.h && o.y < r.y + r.h)) continue;
      taken.push(r);
      put.push(h('text', { x: r.x, y: x.py + size * .35, 'font-size': size, 'font-weight': near?.first === x.name ? 600 : 400 }, x.name));
    }
    names.replaceChildren(...put);
  };
  const slowly = later(label, 60);
  const move = next => { box = next; svg.setAttribute('viewBox', `${box.x} ${box.y} ${box.w} ${box.w}`); slowly(); };
  const zoom = (factor, x = box.x + box.w / 2, y = box.y + box.w / 2) => {
    const w = Math.max(40, Math.min(SIZE * 1.6, box.w * factor)), k = w / box.w;
    move({ x: x - (x - box.x) * k, y: y - (y - box.y) * k, w });
  };
  /** Screen to drawing. The SVG may be wider than tall, so ask the browser instead of computing. */
  const spot = e => new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse());
  svg.addEventListener('wheel', e => { e.preventDefault(); const p = spot(e); zoom(Math.exp(Math.sign(e.deltaY) * .18), p.x, p.y); }, { passive: false });
  let grip = null;
  svg.addEventListener('pointerdown', e => { grip = { p: spot(e), moved: false, name: e.target.dataset?.name, sx: e.clientX, sy: e.clientY }; svg.setPointerCapture(e.pointerId); });
  svg.addEventListener('pointermove', e => {
    if (!grip) return;
    if (!grip.moved && Math.hypot(e.clientX - grip.sx, e.clientY - grip.sy) < 4) return;
    grip.moved = true;
    svg.classList.add('moving');
    const p = spot(e);
    move({ ...box, x: box.x + grip.p.x - p.x, y: box.y + grip.p.y - p.y });
  });
  svg.addEventListener('pointerup', () => { if (grip && !grip.moved) onpick(grip.name || null); grip = null; svg.classList.remove('moving'); });
  svg.addEventListener('pointercancel', () => { grip = null; svg.classList.remove('moving'); });

  function pick(name) {
    const mine = name ? data.links.filter(([a, b]) => a === name || b === name) : [];
    near = name && { first: name, all: new Set([name, ...mine.flat().filter(x => typeof x === 'string')]) };
    chosen.setAttribute('d', mine.map(line).join(''));
    all.setAttribute('stroke-opacity', near ? faint / 3 : faint);
    for (const x of ordered) { x.el.setAttribute('opacity', !near || near.all.has(x.name) ? 1 : .15); x.el.classList.toggle('picked', near?.first === x.name); }
    label();
  }
  function save(filename) {
    const copy = svg.cloneNode(true);
    copy.setAttribute('color', INK);
    copy.querySelector('.picked')?.setAttribute('fill', RED);
    copy.setAttribute('width', SIZE);
    copy.setAttribute('height', SIZE);
    copy.removeAttribute('class');
    const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(copy)], { type: 'image/svg+xml' }));
    h('a', { href: url, download: filename }).click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  }
  new ResizeObserver(slowly).observe(svg);  // names keep a readable size on any screen
  const paint = () => { for (const x of ordered) x.el.setAttribute('fill', colour(x)); };
  paint();
  return { svg, paint, pick, zoom, save, fit: () => move({ x: 0, y: 0, w: SIZE }) };
}

export async function view(root, { app, params }) {
  const facets = await api('/facets'), given = params.get('kind');
  const f = { kind: ['follows', 'shared', 'interactions'].includes(given) ? given : facets.sources.length ? 'follows' : 'interactions', shared: Math.max(2, Math.round(facets.sources.length / 3)), ties: 3,
    method: 'louvain', detail: 1, ways: new Set(WAYS), author: '', collection: '', since: '', until: '' };
  const tabs = h('div'), controls = h('div'), about = h('div'), groupsBox = h('div'), side = h('aside'), body = h('div', { 'aria-live': 'polite' });
  let turn = 0, saved = await api('/groupings'), chosen = null, brush = null, plain = false, mutual = false;  // chosen: the person's groups in use, or null for the algorithm's

  const asked = () => query({ kind: f.kind, method: f.method, detail: f.detail, least: f.kind === 'shared' ? f.shared : f.kind === 'interactions' ? f.ties : 1,
    ...(f.kind === 'interactions' ? { ways: [...f.ways].join(','), author: f.author, collection: f.collection, since: f.since, until: f.until } : {}) });

  async function load() {
    const mine = ++turn, q = asked();
    about.replaceChildren(h('p', { class: 'soft small' }, t('g_drawing')));
    try {
      const data = await api(`/networks?${q}`);
      if (mine === turn) show(data, q);
    } catch (error) {
      if (mine !== turn) return;
      about.replaceChildren(h('p', { class: 'warn' }, explain(error)));
      for (const x of [body, groupsBox, side]) x.replaceChildren();
    }
  }
  const soon = later(load, 400);

  function show(whole, q) {
    const talk = f.kind === 'interactions', pairs = new Set(whole.links.map(([a, b]) => `${a} ${b}`));
    const data = mutual && f.kind !== 'shared' ? { ...whole, links: whole.links.filter(([a, b]) => pairs.has(`${b} ${a}`)) } : whole;
    about.replaceChildren(h('div', {}, h('p', { class: 'soft small' }, talk ? t('g_interactions_h', n(data.posts), n(data.authors)) : t(`g_${f.kind}_h`, n(data.collected))),
      talk && data.authors > 4 && data.behind <= data.authors / 4 && h('p', { class: 'warn small' }, t('g_stars', n(data.behind), n(data.authors))),
      !chosen && !plain && data.links.length > 0 && data.separation < .3 && h('p', { class: 'soft small' }, t('g_weak')),
      data.left_out > 0 && h('p', { class: 'warn small' }, t('g_left_out', n(data.left_out)))));
    if (!whole.links.length) groupsBox.replaceChildren(), side.replaceChildren();
    if (!whole.links.length) return body.replaceChildren(h('p', { class: 'soft' }, t(!talk && !facets.sources.length ? 'g_no_follows' : 'g_empty')));
    const byName = new Map(data.nodes.map(x => [x.name, x])), groups = h('section', { class: 'groups' }), files = h('div', { class: 'row small' });
    const member = x => chosen?.members[x.name.toLowerCase()], mine = x => chosen?.groups.find(g => g.id === member(x)?.group);
    const colour = x => plain ? 'currentColor' : chosen ? mine(x)?.colour || NO_GROUP : COLOURS[x.group] || NO_GROUP;
    let current = null;
    const choose = name => {
      if (brush && name) return assign(name, brush);
      current = name;
      map.pick(name);
      panel();
    };
    const map = drawing(data, choose, colour);
    const find = h('input', { type: 'search', list: 'graph-names', autocomplete: 'off', oninput: e => { const name = e.target.value.replace(/^@/, '').toLowerCase(), x = data.nodes.find(v => v.name.toLowerCase() === name); if (x) choose(x.name); } });
    const mark = x => plain ? null : dot(colour(x));
    const row = (name, value) => h('li', {}, h('span', {}, mark(byName.get(name)), h('button', { class: 'link', onclick: () => choose(name) }, `@${name}`)), h('span', { class: 'soft' }, n(value)));

    const store = () => app.attempt(() => api(`/groupings/${chosen.id}`, 'PUT', chosen));
    /** A person put this account here, so it is no longer a suggestion. */
    function assign(name, group) {
      if (group) chosen.members[name.toLowerCase()] = { group, sure: true };
      else delete chosen.members[name.toLowerCase()];
      redraw();
      store();
    }
    const redraw = () => { map.paint(); panel(); drawGroups(); };

    function panel() {
      const name = current, search = h('label', {}, t('g_find'), find, h('datalist', { id: 'graph-names' }, data.nodes.map(x => h('option', { value: x.name }))));
      if (!name) return side.replaceChildren(search, h('p', { class: 'soft small' }, t('g_pick')), h('h3', {}, t('g_top')), h('ul', { class: 'plain' }, [...data.nodes].sort((a, b) => b.in - a.in).slice(0, 15).map(x => row(x.name, x.in))));
      const x = byName.get(name), heavy = (a, b) => b[2] - a[2] || a[0].localeCompare(b[0]);
      const into = data.links.filter(v => v[1] === name).sort(heavy), out = data.links.filter(v => v[0] === name).sort(heavy);
      const place = plain ? null : !chosen ? h('p', { class: 'small' }, `${t('g_group')} ${x.group + 1}`) : h('div', {}, select('g_group', mine(x)?.id, [['', t('g_no_group')], ...chosen.groups.map(g => [String(g.id), g.name || '–'])], v => assign(name, Number(v))),
        member(x) && !member(x).sure && h('p', { class: 'warn small' }, t('g_suggested'), ' ', h('button', { class: 'link', onclick: () => assign(name, member(x).group) }, t('g_confirm'))));
      side.replaceChildren(...[search, h('h2', {}, mark(x), `@${name}`), place,
        h('div', { class: 'row small' }, h('a', { href: `https://x.com/${name}`, target: '_blank', rel: 'noreferrer noopener' }, t('open_x')), h('a', { href: `#/read?${query({ author: name })}` }, t('g_read'))),
        h('div', { class: 'facts' }, [[out.length, 'out'], [into.length, 'in']].map(([v, k]) => h('div', {}, h('b', {}, n(v)), t(`g_n_${k}${talk ? '_talk' : ''}`)))),
        out.length ? h('h3', {}, t(talk ? 'g_to' : 'g_follows_here')) : '', out.length ? h('ul', { class: 'plain' }, out.map(v => row(v[1], v[2]))) : '',
        into.length ? h('h3', {}, t(talk ? 'g_from' : 'g_followed_here')) : '', into.length ? h('ul', { class: 'plain' }, into.map(v => row(v[0], v[2]))) : '', x.collected ? '' : h('p', { class: 'soft small' }, t('g_unknown_out')),
        h('button', { onclick: () => choose(null) }, t('g_deselect'))].filter(Boolean));
    }

    /** Starts the person's own groups, from what the algorithm found or from nothing. */
    const begin = suggest => e => app.attempt(async () => {
      const sizes = Map.groupBy(data.nodes, x => x.group), found = suggest ? [...sizes].sort((a, b) => a[0] - b[0]).filter(([, x]) => x.length >= 3).slice(0, 12) : [];
      const fresh = { name: `${t('g_mine')} ${saved.length + 1}`, origin: suggest ? `${f.method}, detail ${f.detail}, ${asked()}` : '',
        groups: (found.length ? found : [[0]]).map((_, i) => ({ id: i + 1, name: `${t('g_group')} ${i + 1}`, colour: COLOURS[i % COLOURS.length] })),
        members: Object.fromEntries(found.flatMap(([, x], i) => x.map(v => [v.name.toLowerCase(), { group: i + 1, sure: false }]))) };
      const { id } = await api('/groupings', 'POST', fresh);
      chosen = { ...fresh, id };
      saved.push(chosen);
      show(whole, q);
    }, e.target);

    function drawGroups() {
      files.replaceChildren(t('export'), h('a', { href: at(`/export/network.gexf?${q}${chosen ? `&grouping=${chosen.id}` : ''}`) }, 'Gephi (GEXF)'), h('a', { href: at(`/export/network-accounts.csv?${q}${chosen ? `&grouping=${chosen.id}` : ''}`) }, t('g_csv_accounts')),
        h('a', { href: at(`/export/network.csv?${q}`) }, t('g_csv_ties')), h('button', { class: 'link', onclick: () => map.save(`${f.kind}.svg`) }, t('g_image')));
      const by = select('g_colour_by', plain ? 'plain' : chosen?.id, [['', t('g_by_algorithm')], ['plain', t('g_plain')], ...saved.map(x => [String(x.id), x.name])], v => { chosen = saved.find(x => String(x.id) === v) || null; plain = v === 'plain'; brush = null; show(whole, q); });
      if (plain) return groups.replaceChildren(h('div', { class: 'filters' }, by), h('p', { class: 'soft small' }, t('g_plain_h')));
      if (!chosen) {
        const sizes = Object.values(Object.groupBy(data.nodes, x => x.group));
        return groups.replaceChildren(h('div', { class: 'filters' }, by, select('g_method', f.method, METHODS.map(x => [x, t('m_' + x)]), v => { f.method = v; load(); }),
          f.method !== 'propagation' ? select('g_detail', String(f.detail), DETAILS.map((x, i) => [String(x), t('g_detail_' + i)]), v => { f.detail = Number(v); load(); }) : ''),
        h('p', { class: 'soft small' }, t(`m_${f.method}_h`)),
        h('div', { class: 'legend' }, sizes.slice(0, COLOURS.length).map((x, i) => h('span', {}, dot(COLOURS[i]), `${t('g_group')} ${i + 1}: ${n(x.length)}`)), sizes.length > COLOURS.length ? h('span', {}, dot(NO_GROUP), t('g_more_groups', n(sizes.length - COLOURS.length))) : ''),
        h('div', { class: 'row' }, h('button', { class: 'main', onclick: begin(true) }, t('g_use')), h('button', { onclick: begin(false) }, t('g_blank'))));
      }
      const here = data.nodes.map(member).filter(Boolean), none = data.nodes.length - here.length;
      groups.replaceChildren(h('div', { class: 'filters' }, by, h('label', {}, t('g_grouping_name'), h('input', { value: chosen.name, maxlength: 200, onchange: e => { if (!e.target.value.trim()) { e.target.value = chosen.name; return; } chosen.name = e.target.value.trim(); drawGroups(); store(); } }))),
        h('p', { class: 'soft small' }, t(brush ? 'g_brush_on' : 'g_mine_h')),
        h('ul', { class: 'plain' }, chosen.groups.map(g => {
          const all = here.filter(x => x.group === g.id), on = brush === g.id;
          return h('li', { class: 'group' }, h('input', { type: 'color', value: g.colour, 'aria-label': t('g_colour'), oninput: e => { g.colour = e.target.value; map.paint(); }, onchange: () => { redraw(); store(); } }),
            h('input', { value: g.name, maxlength: 80, 'aria-label': t('g_group_name'), onchange: e => { g.name = e.target.value.trim(); redraw(); store(); } }),
            h('span', { class: 'soft small' }, t('g_members', n(all.length), n(all.filter(x => x.sure).length))),
            h('button', { 'aria-pressed': String(on), onclick: () => { brush = on ? null : g.id; drawGroups(); } }, t('g_brush')),
            h('button', { class: 'link', onclick: () => { if (all.length && !confirm(t('sure_group', g.name))) return; chosen.groups = chosen.groups.filter(v => v !== g); for (const [k, v] of Object.entries(chosen.members)) if (v.group === g.id) delete chosen.members[k]; if (on) brush = null; redraw(); store(); } }, t('remove')));
        })),
        none > 0 ? h('p', { class: 'soft small' }, dot(NO_GROUP), t('g_without', n(none))) : '',
        h('div', { class: 'row' }, h('button', { onclick: () => { const id = Math.max(0, ...chosen.groups.map(g => g.id)) + 1; chosen.groups.push({ id, name: `${t('g_group')} ${id}`, colour: COLOURS[(id - 1) % COLOURS.length] }); redraw(); store(); } }, t('g_add')),
          h('button', { class: 'link', onclick: e => confirm(t('sure_grouping', chosen.name)) && app.attempt(async () => { await api(`/groupings/${chosen.id}`, 'DELETE'); saved = saved.filter(x => x !== chosen); chosen = brush = null; toast(t('g_deleted')); show(whole, q); }, e.target) }, t('g_delete')), chosen.origin && h('span', { class: 'soft small' }, t('g_origin', chosen.origin.split(',')[0]))));
    }
    panel();
    drawGroups();
    groupsBox.replaceChildren(groups);
    body.replaceChildren(h('div', { class: 'head' }, h('div', {}, h('b', {}, t(mutual && f.kind !== 'shared' ? 'g_count_mutual' : 'g_count', n(data.nodes.length), n(data.links.length))), mutual && f.kind !== 'shared' && h('p', { class: 'soft small' }, t('g_mutual_h')), files),
        f.kind !== 'shared' && h('button', { onclick: () => { mutual = !mutual; show(whole, q); } }, t(mutual ? 'g_all_ties' : 'g_mutual'))),
      h('div', { class: 'canvas' }, map.svg, h('div', { class: 'row' }, h('button', { 'aria-label': t('g_closer'), onclick: () => map.zoom(.7) }, '+'), h('button', { 'aria-label': t('g_farther'), onclick: () => map.zoom(1.4) }, '−'), h('button', { onclick: map.fit }, t('g_fit')))),
      h('details', { class: 'gap' }, h('summary', {}, t('g_how')), h('ul', {}, ['g_how_1', 'g_how_2', 'g_how_3'].map(k => h('li', {}, t(k))), data.separation !== null && h('li', {}, t('g_modularity', data.separation.toLocaleString(undefined, { maximumFractionDigits: 2 }))))));
  }

  const input = (key, label, type, props = {}) => h('label', {}, t(label), h('input', { type, value: f[key], ...props, oninput: e => { f[key] = e.target.value; if (type !== 'number' || e.target.value) soon(); } }));
  function draw() {
    tabs.replaceChildren(networkTabs(f.kind, k => { if (k === 'lists') return app.go('#/network'); f.kind = k; history.replaceState(null, '', `#/graph?kind=${k}`); draw(); load(); }));
    controls.hidden = f.kind === 'follows';
    controls.replaceChildren(f.kind === 'shared' ? h('div', { class: 'filters' }, input('shared', 'g_least_shared', 'number', { min: 1, max: facets.sources.length || 1 })) : f.kind === 'interactions' ? h('div', { class: 'filters' }, input('ties', 'g_least_ties', 'number', { min: 1 }),
      select('author', f.author, [['', t('anyone')], ...facets.authors.map(x => [x.username, `${x.username} (${n(x.n)})`])], v => { f.author = v; load(); }),
      select('collection', f.collection, [['', t('any_folder')], ...facets.collections.map(x => [x.name, `${x.name} (${n(x.n)})`])], v => { f.collection = v; load(); }),
      input('since', 'since', 'date'), input('until', 'until', 'date'),
      h('fieldset', {}, h('legend', {}, t('g_ways')), h('div', { class: 'row' }, WAYS.map(w => h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: f.ways.has(w), onchange: e => { e.target.checked ? f.ways.add(w) : f.ways.delete(w); load(); } }), t('w_' + w)))))) : '');
  }

  draw();
  root.replaceChildren(h('div', { class: 'stack' }, h('div', { class: 'head' }, h('div', {}, h('h1', {}, t('g_title')), h('p', { class: 'soft' }, t('g_intro'))), tabs), h('div', { class: 'graph' }, h('div', { class: 'sheet stack' }, controls, groupsBox), h('div', {}, body, about), side)));
  load();
  return () => { turn++; };
}
