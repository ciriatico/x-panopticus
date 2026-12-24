import { api, at, h, query, toast } from './dom.js';
import { locale, moment, n, t } from './i18n.js';
import { tag } from './view_jobs.js';

export const size = bytes => { const mb = bytes / 1e6; return mb < 1000 ? `${Math.max(.1, mb).toLocaleString(locale(), { maximumFractionDigits: mb < 10 ? 1 : 0 })} MB` : `${(mb / 1000).toLocaleString(locale(), { maximumFractionDigits: 1 })} GB`; };
export const address = folder => `#/files?folder=${encodeURIComponent(folder)}`;

/** Folders on the left, the collections of one of them on the right, and where it all is on the disk. */
export async function view(root, { app, params }) {
  const open = params.get('folder');  // null shows everything, "" shows what is in no folder
  const chosen = new Set();
  let data, jobs;

  const act = (action, button) => app.attempt(async () => { await action(); await load(); }, button);
  const send = (path, body, method = 'POST') => api(`/folders${path}`, method, body);
  const title = name => name || t('no_folder');

  async function load() {
    [data, jobs] = await Promise.all([api('/folders'), api('/jobs')]);
    for (const id of chosen) if (!jobs.some(x => x.id === id)) chosen.delete(id);
    draw();
  }

  const holds = (count, posts) => [t(count === 1 ? 'n_job' : 'n_jobs', n(count)), posts > 0 && t('posts_n', n(posts))].filter(Boolean).join(', ');
  const entry = (href, name, posts, count, current) => h('li', {}, h('a', { href, 'aria-current': current ? 'true' : null },
    h('span', {}, h('b', {}, name), h('span', { class: 'soft small' }, holds(count, posts)))));

  function list() {
    const loose = data.folders.find(x => !x.name);
    return h('section', { class: 'sheet list' }, h('div', { class: 'head' }, h('h2', {}, t('folders')), h('button', { onclick: e => {
      const name = prompt(t('folder_ask'));
      if (name?.trim()) app.attempt(async () => { const made = await send('', { name }); app.go(address(made.name)); }, e.target);
    } }, t('folder_new'))),
    h('ul', {}, entry('#/files', t('files_all'), data.stored.posts, jobs.length, open === null),
      data.folders.filter(x => x.name).map(x => entry(address(x.name), x.name, x.posts, x.jobs, open === x.name)),
      (loose.jobs > 0 || loose.posts > 0) && entry(address(''), t('no_folder'), loose.posts, loose.jobs, open === '')));
  }

  /** Moving, reading and labelling what is ticked. */
  function choices(shown) {
    const picked = shown.filter(x => chosen.has(x.id));
    if (!picked.length) return h('p', { class: 'soft small picked' }, t('files_pick'));
    const readable = picked.filter(x => x.has_posts && x.found).map(x => x.id).join(',');
    const move = h('select', { 'aria-label': t('move_to'), onchange: e => {
      const to = e.target.value === '+' ? prompt(t('folder_ask'))?.trim() : e.target.value.slice(1);
      if (to === undefined || (e.target.value === '+' && !to)) { e.target.value = ''; return; }
      act(async () => { await send('/move', { jobs: picked.map(x => x.id), to }); chosen.clear(); toast(t('moved', title(to))); });
    } }, h('option', { value: '' }, t('move_to')), data.folders.filter(x => x.name && x.name !== open).map(x => h('option', { value: `/${x.name}` }, x.name)),
    open !== '' && h('option', { value: '/' }, t('no_folder')), h('option', { value: '+' }, `${t('folder_new')}…`));
    return h('div', { class: 'row picked' }, h('b', {}, t(picked.length === 1 ? 'picked_1' : 'picked_n', n(picked.length))), move,
      readable && h('a', { class: 'button', href: `#/read?job=${readable}` }, t('read_posts')), readable && h('a', { class: 'button', href: `#/label/new?job=${readable}` }, t('label_these')),
      picked.length === 1 && h('button', { onclick: e => { const name = prompt(t('job_ask'), picked[0].name); if (name?.trim()) act(() => api(`/jobs/${picked[0].id}`, 'PATCH', { name }), e.target); } }, t('rename')));
  }

  function table(shown) {
    const bar = h('div', {}, choices(shown)), refresh = () => { bar.replaceChildren(choices(shown)); all.checked = shown.every(x => chosen.has(x.id)); boxes.forEach((box, i) => { box.checked = chosen.has(shown[i].id); }); };
    const toggle = (x, on) => { if (on) chosen.add(x.id); else chosen.delete(x.id); };
    const all = h('input', { type: 'checkbox', 'aria-label': t('pick_all'), onchange: e => { shown.forEach(x => toggle(x, e.target.checked)); refresh(); } });
    const boxes = shown.map(x => h('input', { type: 'checkbox', 'aria-label': x.name, onchange: e => { toggle(x, e.target.checked); refresh(); } }));
    const out = h('section', { class: 'sheet' }, bar, h('div', { class: 'scroll-x' }, h('table', { class: 'files' },
      h('thead', {}, h('tr', {}, h('th', {}, all), h('th', {}, t('job_word')), open === null && h('th', {}, t('collection')), h('th', {}, t('state')), h('th', { class: 'num' }, t('found')))),
      h('tbody', {}, shown.map((x, i) => h('tr', {}, h('td', {}, boxes[i]), h('td', {}, h('a', { href: `#/jobs/${x.id}` }, x.name), h('div', { class: 'soft small' }, t('k_' + x.kind))),
        open === null && h('td', {}, x.collection ? h('a', { href: address(x.collection) }, x.collection) : h('span', { class: 'soft' }, t('no_folder'))), h('td', {}, tag(x)), h('td', { class: 'num' }, x.found ? n(x.found) : '–')))))));
    refresh();
    return out;
  }

  function folder() {
    const shown = jobs.filter(x => open === null || x.collection === open), here = data.folders.find(x => x.name === open), posts = open === null ? data.stored.posts : here?.posts || 0;
    const q = open ? query({ collection: open }) : '', buttons = open !== '' && posts > 0;
    return h('div', { class: 'detail stack' }, h('div', { class: 'head' },
      h('div', {}, h('h1', {}, open === null ? t('files_all') : title(open)), h('p', { class: 'soft' }, open === null ? t('files_intro') : holds(shown.length, posts))),
      h('div', { class: 'row' },
        open && h('button', { class: 'link', onclick: e => confirm(t('sure_folder', open)) && app.attempt(async () => { await send('/dissolve', { name: open }); app.go('#/files'); }, e.target) }, t('dissolve')),
        open && h('button', { onclick: e => {
          const to = prompt(t('folder_ask'), open)?.trim();
          if (!to || to === open || (data.folders.some(x => x.name === to) && !confirm(t('sure_join', to)))) return;
          app.attempt(async () => { const done = await send('', { name: open, to }, 'PATCH'); app.go(address(done.name)); }, e.target);
        } }, t('rename')),
        buttons && [h('a', { class: 'button', href: at(`/export/posts.csv?${q}`) }, t('export_csv')), h('a', { class: 'button', href: at(`/export/posts.jsonl?${q}`) }, t('export_jsonl')), h('a', { class: 'button main', href: `#/read?${q}` }, t('read_posts'))])),
    shown.length ? table(shown) : h('p', { class: 'soft' }, t('folder_empty')),
    here?.loose > 0 && h('p', { class: 'soft small' }, t('files_loose', n(here.loose))));
  }

  function place() {
    const x = data.stored, inside = !/^(\/|[A-Za-z]:)/.test(x.file);
    return h('section', { class: 'sheet stored' }, h('h2', {}, t('stored')), h('p', {}, t('stored_file'), ' ', h('code', {}, x.file), inside ? ` ${t('stored_inside')}` : '.'),
      h('div', { class: 'facts' }, [[size(x.bytes), t('stored_size')], [n(x.posts), t('stored_posts')], [n(x.lists), t('stored_lists')]].map(([v, k]) => h('div', {}, h('b', {}, v), k))),
      h('ul', {}, ['stored_folders', 'stored_backup', 'stored_apart'].map(k => h('li', {}, t(k)))));
  }

  function draw() {
    if (open && !data.folders.some(x => x.name === open)) return app.go('#/files');
    root.replaceChildren(h('div', { class: 'desk filing' }, h('div', { class: 'stack' }, list(), place()), folder()));
  }
  await load();
}
