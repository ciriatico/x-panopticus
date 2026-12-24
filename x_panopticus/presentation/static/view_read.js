import { api, at, h, query, toast } from './dom.js';
import { explain, locale, n, t } from './i18n.js';

const FILTERS = ['text', 'author', 'since', 'until', 'min_likes', 'type', 'collection', 'starred', 'noted', 'job'];
const PAGE = 30;
// Each column with its two orders. The first click uses the first one, the next click the other.
const COLUMNS = [['account_word', 'account', 'account_desc'], ['date', 'newest', 'oldest'], ['likes_word', 'likes', 'likes_asc'], ['reposts_word', 'reposts', 'reposts_asc'], ['replies_word', 'replies', 'replies_asc']];
const UPWARD = ['account', 'oldest', 'likes_asc', 'reposts_asc', 'replies_asc'];

const linked = text => text.split(/(https?:\/\/[^\s]+)/).map((x, i) => i % 2 ? h('a', { href: x, target: '_blank', rel: 'noreferrer noopener' }, x) : x);
export const select = (label, value, options, onchange) => h('label', {}, t(label), h('select', { onchange: e => onchange(e.target.value) }, options.map(([v, name]) => h('option', { value: v, selected: String(value || '') === v }, name))));
export const later = (action, ms = 350) => { let timer; return (...x) => { clearTimeout(timer); timer = setTimeout(() => action(...x), ms); }; };

function months(data, onpick) {
  if (data.length < 2) return null;
  const all = [], [first, end] = [data[0].month, data.at(-1).month], counts = Object.fromEntries(data.map(x => [x.month, x.n]));
  for (let [y, m] = first.split('-').map(Number); all.length < 600;) {
    const key = `${y}-${String(m).padStart(2, '0')}`;
    all.push([key, counts[key] || 0]);
    if (key >= end) break;
    if (++m > 12) { m = 1; y++; }
  }
  const top = Math.max(...all.map(x => x[1])), w = 1000 / all.length, bar = Math.min(w * .76, 22);
  return h('div', {}, h('svg', { class: 'chart', viewBox: '0 0 1000 74', preserveAspectRatio: 'none', role: 'img', 'aria-label': t('posts_per_month') },
    all.map(([key, value], i) => h('g', { onclick: () => onpick(key) }, h('rect', { class: 'hit', x: i * w, y: 0, width: w, height: 74 }), h('rect', { x: i * w + (w - bar) / 2, y: 74 - 70 * value / top, width: bar, height: 70 * value / top }), h('title', {}, `${key}: ${n(value)}`)))),
  h('div', { class: 'axis' }, h('span', {}, first), h('span', {}, t('posts_per_month')), h('span', {}, end)));
}

const day = date => new Date(`${date.slice(0, 10)}T00:00Z`).toLocaleDateString(locale(), { dateStyle: 'medium', timeZone: 'UTC' }).replaceAll(' de ', ' ');
const utc = date => `${date.slice(11, 16)} UTC`;

/** Who, when and what, without any action. In a table, date and likes have their own columns. */
export function postBody(x, table = false) {
  const inner = (label, post) => post && h('div', { class: 'inner' }, h('div', { class: 'row meta' }, label, h('span', {}, day(post.date))), h('div', { class: 'text' }, linked(post.text)));
  return [h('div', { class: 'row meta' }, h('b', {}, `@${x.username}`), !table && h('time', {}, `${day(x.date)}, ${utc(x.date)}`), x.type === 'reply' && x.reply_to ? h('span', {}, t('replying', x.reply_to)) : null),
    x.retweeted ? inner(t('reposted', x.retweeted.username), x.retweeted) : h('div', { class: 'text' }, linked(x.text)),
    inner(x.quoted && t('quoted', x.quoted.username), x.quoted),
    h('div', { class: 'row meta' }, !table && [h('span', {}, t('likes', n(x.likes))), h('span', {}, t('reposts', n(x.retweets))), h('span', {}, t('replies_n', n(x.replies)))], Object.entries(x.media).map(([k, v]) => h('span', {}, t(k, v))))].filter(Boolean);
}

function postCard(x, app) {
  const save = body => api(`/posts/${x.id}`, 'PATCH', body);
  const note = h('textarea', { 'aria-label': t('note'), placeholder: t('note_ph'), hidden: !x.note, value: x.note, onchange: e => app.attempt(async () => { await save({ note: e.target.value }); toast(t('saved')); }) });
  const star = h('button', { class: `link ${x.starred ? 'on' : ''}`, 'aria-pressed': String(x.starred), onclick: () => app.attempt(async () => {
    await save({ starred: !x.starred });
    x.starred = !x.starred;
    star.textContent = t(x.starred ? 'starred' : 'star');
    star.classList.toggle('on', x.starred);
    star.setAttribute('aria-pressed', x.starred);
  }) }, t(x.starred ? 'starred' : 'star'));
  return h('article', { class: 'post entry' }, h('div', {},
    postBody(x, true),
    h('div', { class: 'row small' }, star, h('button', { class: 'link', onclick: () => { note.hidden = false; note.focus(); } }, t('note')),
      h('button', { class: 'link', onclick: async () => { try { await navigator.clipboard.writeText(`[[${x.id}]](${x.url})`); toast(t('cited')); } catch { prompt(t('cite'), `[[${x.id}]](${x.url})`); } } }, t('cite')),
      h('a', { href: x.url, target: '_blank', rel: 'noreferrer noopener' }, t('open_x')),
      h('details', {}, h('summary', {}, t('origin')), x.sources.map(s => h('div', { class: 'mono' }, `${s.collected_at.slice(0, 10)}  ${s.query}${s.collection ? `  (${s.collection})` : ''}`)))),
    note),
  h('div', { class: 'when' }, h('div', {}, day(x.date)), h('div', { class: 'soft small' }, utc(x.date))), [['likes_word', x.likes], ['reposts_word', x.retweets], ['replies_word', x.replies]].map(([k, v]) => h('div', { class: 'num' }, n(v), h('span', { class: 'unseen' }, ` ${t(k).toLowerCase()}`))));
}

function importDialog(app, facets, done) {
  const folder = h('input', { maxlength: 100, list: 'folders' }), log = h('div', { class: 'small', 'aria-live': 'polite' });
  const file = h('input', { type: 'file', multiple: true, accept: '.jsonl,.ndjson,.json', onchange: async () => {
    file.disabled = true;
    for (const x of file.files) {
      const line = h('p', {}, t('importing', x.name));
      log.append(line);
      try {
        const r = await api(`/import?${query({ name: x.name, collection: folder.value })}`, 'POST', x);
        line.textContent = t('imported', x.name, n(r.posts), n(r.new_posts), n(r.follows), n(r.skipped));
      } catch (error) { line.textContent = `${x.name}: ${explain(error)}`; line.className = 'bad'; }
    }
    file.disabled = false;
    file.value = '';
    done();
  } });
  const box = h('dialog', { onclose: () => box.remove() }, h('div', { class: 'stack' }, h('h2', {}, t('import')), h('p', { class: 'soft small' }, t('import_job')), h('label', {}, t('import_folder'), folder), h('datalist', { id: 'folders' }, facets.collections.map(x => h('option', { value: x.name }))), h('label', {}, t('import_choose'), file), log, h('button', { onclick: () => box.close() }, 'OK')));
  document.body.append(box);
  box.showModal();
}

export async function view(root, { app, params }) {
  const f = Object.fromEntries(FILTERS.map(x => [x, params.get(x) || '']));
  let sort = params.get('sort') || 'newest', offset = 0, turn = 0;
  const facets = await api('/facets');
  const summary = h('div'), list = h('div'), more = h('div'), filters = h('aside', { class: 'filters' });
  const count = h('p', { class: 'soft', 'aria-live': 'polite' }), actions = h('div', { class: 'row' });

  const change = values => { Object.assign(f, values); history.replaceState(null, '', `#/read?${query({ ...f, sort })}`); return load(); };
  const typed = later(change);
  const input = (key, label, type = 'text', cls) => h('label', { class: cls }, t(label), h('input', { type, value: f[key], min: type === 'number' ? 0 : null, oninput: e => typed({ [key]: e.target.value }) }), key === 'text' && h('small', {}, t('search_hint')));
  const check = (key, label) => h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: Boolean(f[key]), onchange: e => change({ [key]: e.target.checked ? 'true' : '' }) }), t(label));

  function pickJob() {
    const known = facets.jobs.filter(x => !f.collection || x.collection === f.collection || String(x.id) === f.job), many = f.job.split(',').length;
    const missing = f.job && !known.some(x => String(x.id) === f.job) ? [[f.job, many > 1 ? t('n_jobs', n(many)) : t('from_job', f.job)]] : [];
    return select('job_word', f.job, [['', t('any_job')], ...missing, ...known.map(x => [String(x.id), `${x.name} (${n(x.found)})`])], v => change({ job: v }));
  }

  function drawFilters() {
    filters.replaceChildren(input('text', 'search_text', 'search', 'text'),
      select('author', f.author, [['', t('anyone')], ...(f.author && !facets.authors.some(x => x.username === f.author) ? [[f.author, f.author]] : []), ...facets.authors.map(x => [x.username, `${x.username} (${n(x.n)})`])], v => change({ author: v })),
      select('collection', f.collection, [['', t('any_folder')], ...facets.collections.map(x => [x.name, `${x.name} (${n(x.n)})`])], v => { change({ collection: v, job: '' }); drawFilters(); }),
      pickJob(),
      input('since', 'since', 'date'), input('until', 'until', 'date'), input('min_likes', 'min_likes', 'number'),
      select('type', f.type, [['', t('any_type')], ...['own', 'original', 'reply', 'quote', 'retweet'].map(x => [x, t('t_' + x)])], v => change({ type: v })),
      select('sort', sort, [...COLUMNS.slice(1), COLUMNS[0]].flatMap(x => x.slice(1)).concat('collected').map(x => [x, t('o_' + x)]), v => { sort = v; change({}); }),
      h('div', { class: 'row checks' }, check('starred', 'only_starred'), check('noted', 'only_noted'),
      h('button', { class: 'link', onclick: () => { for (const x of FILTERS) f[x] = ''; change({}); drawFilters(); } }, t('clear'))));
  }

  function heading([word, first, second], i) {
    const active = sort === first || sort === second, next = sort === first ? second : first, up = active && UPWARD.includes(sort);
    return h('div', { class: i > 1 ? 'num' : null }, h('button', { class: `sort ${active ? 'on' : ''}`, 'data-sort': first, title: t('o_' + next), 'aria-label': t('sort_to', active ? `${t(word)}, ${t('o_' + sort).toLowerCase()}` : t(word), t('o_' + next).toLowerCase()),
      onclick: async () => { sort = next; drawFilters(); await change({}); list.querySelector(`[data-sort="${first}"]`)?.focus({ preventScroll: true }); } },
      t(word), h('svg', { viewBox: '0 0 10 14', 'aria-hidden': 'true' }, (!active || up) && h('path', { d: 'M5 0l5 6H0z' }), (!active || !up) && h('path', { d: 'M5 14l5-6H0z' }))));
  }

  async function page(mine) {
    const { items } = await api(`/posts?${query({ ...f, sort, offset, limit: PAGE })}`);
    if (mine !== turn) return;
    offset += items.length;
    list.firstChild.append(...items.map(x => postCard(x, app)));
    more.replaceChildren(items.length === PAGE ? h('p', {}, h('button', { onclick: e => app.attempt(() => page(mine), e.target) }, t('load_more'))) : '');
  }

  async function load() {
    const mine = ++turn, q = query(f);
    offset = 0;
    try {
      const over = await api(`/posts/overview?${q}`);
      if (mine !== turn) return;
      count.textContent = over.total === 1 ? t('post_1') : t('posts_n', n(over.total));
      actions.replaceChildren(importer, ...(over.total ? [h('a', { class: 'button', href: `#/label/new?${q}` }, t('label_these')), h('a', { class: 'button', href: at(`/export/posts.csv?${q}`) }, t('export_csv')), h('a', { class: 'button', href: at(`/export/posts.jsonl?${q}`) }, t('export_jsonl'))] : []));
      summary.replaceChildren(months(over.months, month => { const [y, m] = month.split('-').map(Number); change({ since: `${month}-01`, until: m === 12 ? `${y + 1}-01-01` : `${y}-${String(m + 1).padStart(2, '0')}-01` }); drawFilters(); }) || '');
      list.replaceChildren(over.total ? h('div', { class: 'sheet posts' }, h('div', { class: 'entry top' }, COLUMNS.map(heading))) : h('p', { class: 'soft' }, t('read_empty')));
      more.replaceChildren();
      if (over.total) await page(mine);
    } catch (error) { toast(explain(error), true); }
  }

  const importer = h('button', { onclick: () => importDialog(app, facets, async () => { Object.assign(facets, await api('/facets')); drawFilters(); load(); }) }, t('import'));
  drawFilters();
  root.replaceChildren(h('div', { class: 'stack' }, h('div', { class: 'head' }, h('div', {}, h('h1', {}, t('read_title')), count), actions), h('div', { class: 'aided' }, filters, h('div', { class: 'stack' }, summary, list, more))));
  await load();
  return () => { turn++; };
}

/** The three drawings and the plain lists are the same subject, so they share one menu. */
export const networkTabs = (current, pick) => h('div', { class: 'tabs', role: 'group', 'aria-label': t('nav_graph') }, ['follows', 'shared', 'interactions', 'lists'].map(k => h('button', { 'aria-pressed': String(k === current), onclick: () => pick(k) }, t('g_' + k))));

export async function network(root, { app, params }) {
  const f = { source: params.get('source') || '', text: '' }, { sources } = await api('/facets');
  let offset = 0, turn = 0;
  const count = h('p', { class: 'soft' }), body = h('tbody'), more = h('div'), link = h('a', { class: 'button' }, t('net_export'));
  const typed = later(() => load(true));

  async function load(reset) {
    const mine = ++turn;
    if (reset) offset = 0;
    link.href = at(`/export/follows.csv?${query(f)}`);
    const { items, total } = await api(`/follows?${query({ ...f, offset, limit: 50 })}`);
    if (mine !== turn) return;
    if (reset) body.replaceChildren();
    offset += items.length;
    count.textContent = t('net_n', n(total));
    body.append(...items.map(x => h('tr', {}, h('td', {}, h('a', { href: `https://x.com/${x.username}`, target: '_blank', rel: 'noreferrer noopener' }, `@${x.username}`), h('div', { class: 'soft small' }, x.name)), h('td', {}, x.bio), h('td', { class: 'num' }, n(x.followers)), h('td', { class: 'small' }, x.followed_by.split(' ').map(s => `@${s}`).join(', ')))));
    more.replaceChildren(offset < total ? h('p', {}, h('button', { onclick: e => app.attempt(() => load(false), e.target) }, t('load_more'))) : '');
  }

  const tabs = networkTabs('lists', k => k !== 'lists' && app.go(`#/graph?kind=${k}`));
  if (!sources.length) return void root.replaceChildren(h('div', { class: 'head' }, h('h1', {}, t('nav_graph')), tabs), h('h2', {}, t('net_title')), h('p', { class: 'soft' }, t('net_empty')));
  root.replaceChildren(h('div', { class: 'stack' }, h('div', { class: 'head' }, h('h1', {}, t('nav_graph')), tabs), h('div', { class: 'aided' }, h('aside', { class: 'filters' }, h('div', {}, h('h2', {}, t('net_title')), count),
    select('net_source', f.source, [['', t('anyone')], ...sources.map(x => [x.username, `${x.username} (${n(x.n)})`])], v => { f.source = v; app.attempt(() => load(true)); }),
    h('label', {}, t('net_text'), h('input', { type: 'search', oninput: e => { f.text = e.target.value; typed(); } })), link),
  h('div', { class: 'sheet' }, h('div', { class: 'scroll-x' }, h('table', {}, h('thead', {}, h('tr', {}, h('th', {}, t('profile')), h('th', {}, t('bio')), h('th', { class: 'num' }, t('followers')), h('th', {}, t('followed_by')))), body)), more))));
  await load(true);
}
