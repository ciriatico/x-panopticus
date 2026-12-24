import { api, at, h, query, toast } from './dom.js';
import { has, moment, n, reason, t } from './i18n.js';
import { halted } from './rotunda.js';
import { later, postBody, select } from './view_read.js';

const PAGE = 20;
const FILTERS = ['text', 'author', 'collection', 'since', 'until', 'min_likes', 'type', 'starred', 'noted', 'job'];
const REVEALING = ['disagree', 'doubtful', 'context', 'failed'];  // being in one of these lists already tells what the model said
const money = value => value === null || value === undefined ? '' : value < .01 ? t('cost_tiny') : t('cost', value.toLocaleString(undefined, { maximumFractionDigits: 2 }));
const share = value => value === null || value === undefined ? '–' : value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const named = x => t('p_' + x + '_name');

export function view(root, context) {
  if (context.id === 'new') return create(root, context);
  if (context.id === 'rubric') return rubric(root, context);
  return context.id ? run(root, context) : home(root, context);
}

const back = () => h('p', {}, h('a', { href: '#/label' }, t('lb_back')));
const bar = c => h('div', { class: 'bar', role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': c.total, 'aria-valuenow': c.done + c.failed },
  ['done', 'failed'].map(k => h('i', { class: k, 'data-share': c.total ? 100 * c[k] / c.total : 0 })));
/** Widths are set from code because the page forbids inline styles. */
const sized = el => { el.querySelectorAll('[data-share]').forEach(x => { x.style.width = `${x.dataset.share}%`; }); return el; };
const why = x => x.status === 'paused' && h('p', { class: ['user', 'restart'].includes(x.reason) ? 'soft small' : 'warn small' }, has('e_' + x.reason) ? t('e_' + x.reason, x.detail) : reason(x.reason, x.detail), x.detail && has('e_' + x.reason) && !t('e_' + x.reason, '\u0000').includes('\u0000') ? h('span', { class: 'mono' }, ` ${x.detail}`) : null);

// first screen: runs, rubrics and models

async function home(root, { app }) {
  const again = () => home(root, { app });
  const [runs, rubrics, providers] = await Promise.all([api('/labels'), api('/rubrics'), api('/llm')]);
  root.replaceChildren(sized(h('div', { class: 'stack' },
    h('div', { class: 'head' }, h('div', {}, h('h1', {}, t('lb_title')), h('p', { class: 'soft' }, t('lb_intro'))), rubrics.length ? h('a', { class: 'button main', href: '#/label/new' }, t('lb_new')) : null),
    h('div', { class: 'halves' }, h('div', { class: 'stack' }, runs.length ? h('section', { class: 'sheet lines' }, runs.map(x => h('article', { class: 'post' },
      h('div', { class: 'row' }, h('h3', {}, h('a', { href: `#/label/${x.id}` }, x.name)), h('span', { class: `tag ${halted(x) ? 'halted' : x.status}` }, t('s_' + x.status))),
      h('p', { class: 'soft small' }, `${x.rubric.name}, ${x.model}, ${moment(x.created_at)}`), bar(x.counts),
      h('p', { class: 'soft small' }, t('lb_counts', n(x.counts.done), n(x.counts.total), n(x.counts.reviewed))), why(x)))) : null,
    h('section', { class: 'sheet' }, h('div', { class: 'head' }, h('h2', {}, t('rubrics')), h('a', { class: 'button', href: '#/label/rubric' }, t('rubric_new'))),
      rubrics.length ? h('ul', { class: 'plain' }, rubrics.map(x => h('li', {}, h('a', { href: `#/label/rubric?id=${x.id}` }, x.name), h('div', { class: 'soft small' }, x.categories.map(c => c.name).join(', '))))) : h('p', { class: 'soft' }, t('rubrics_empty')))),
    h('section', { class: 'sheet' }, h('h2', {}, t('models')), h('p', { class: 'soft small' }, t('models_intro')), h('div', { class: 'providers' }, providers.map(x => provider(x, app, again))))))));
}

function provider(x, app, again) {
  const path = `/llm/${x.id}`, result = h('p', { class: 'small', 'aria-live': 'polite' });
  const input = h('input', { type: x.local ? 'url' : 'password', value: x.url || '', autocomplete: 'off', spellcheck: 'false', required: true, placeholder: x.local ? 'http://localhost:11434' : x.ready ? '••••••••' : '' });
  const test = async () => {
    const models = await api(`${path}/models`);
    result.textContent = t('model_ok', n(models.length));
  };
  return h('form', { class: 'provider', autocomplete: 'off', onsubmit: e => {
    e.preventDefault();
    app.attempt(async () => { await api(path, 'PUT', x.local ? { url: input.value } : { key: input.value }); if (!x.local) { input.value = ''; input.placeholder = '••••••••'; } toast(t('saved')); await test(); }, e.submitter);
  } }, h('div', {}, h('b', {}, named(x.id)), h('p', { class: 'soft small' }, t(`p_${x.id}_about`))),
  h('div', {}, h('label', {}, t(x.local ? 'address' : 'api_key'), input),
    h('div', { class: 'row' }, h('button', { type: 'submit' }, t('save')), (x.local || x.ready) && h('button', { type: 'button', onclick: e => app.attempt(test, e.target) }, t('test')),
      !x.local && x.ready && h('button', { type: 'button', onclick: e => confirm(t('sure_key')) && app.attempt(async () => { await api(path, 'DELETE'); await again(); }, e.target) }, t('remove'))), result));
}

// the rubric

async function rubric(root, { app, params }) {
  const id = params.get('id'), known = id && (await api('/rubrics')).find(x => String(x.id) === id);
  const value = known || { name: '', instructions: '', multiple: false, categories: [{ name: '', definition: '' }, { name: '', definition: '' }] };
  const rows = h('div', { class: 'stack' });
  const add = (x = { name: '', definition: '' }) => {
    const row = h('fieldset', { class: 'category' }, h('label', {}, t('cat_name'), h('input', { name: 'cat', value: x.name, maxlength: 80 })),
      h('label', {}, t('cat_definition'), h('textarea', { name: 'def', value: x.definition, maxlength: 3000, placeholder: t('cat_ph') })),
      h('button', { type: 'button', class: 'link', onclick: () => row.remove() }, t('remove')));
    rows.append(row);
    return row;
  };
  value.categories.forEach(add);
  const name = h('input', { value: value.name, maxlength: 200, required: true }), instructions = h('textarea', { value: value.instructions, maxlength: 20000, rows: 5, placeholder: t('rubric_ph') });
  const multiple = h('input', { type: 'checkbox', checked: value.multiple });
  root.replaceChildren(back(), h('h1', {}, known ? value.name : t('rubric_new')), h('p', { class: 'soft' }, t('rubric_intro')), h('form', { class: 'sheet stack', onsubmit: e => {
    e.preventDefault();
    app.attempt(async () => {
      const categories = [...rows.children].map(x => ({ name: x.querySelector('[name=cat]').value, definition: x.querySelector('[name=def]').value }));
      await api(known ? `/rubrics/${id}` : '/rubrics', known ? 'PUT' : 'POST', { name: name.value, instructions: instructions.value, multiple: multiple.checked, categories });
      toast(t('saved'));
      app.go('#/label');
    }, e.submitter);
  } }, h('label', {}, t('rubric_name'), name), h('label', {}, t('rubric_instructions'), instructions), h('h2', {}, t('categories')), rows,
  h('div', {}, h('button', { type: 'button', onclick: () => add().querySelector('input').focus() }, t('cat_add'))),
  h('label', { class: 'check' }, multiple, t('rubric_multiple')),
  h('div', { class: 'row' }, h('button', { class: 'main', type: 'submit' }, t('save')), known && h('button', { type: 'button', onclick: e => confirm(t('sure_rubric')) && app.attempt(async () => { await api(`/rubrics/${id}`, 'DELETE'); app.go('#/label'); }, e.target) }, t('remove')))));
}

// a new run

/** Which collections the sample comes from. A folder's box stands for everything in it. */
function sources(jobs, f, changed) {
  const chosen = new Set(f.job.split(',').filter(Boolean).map(Number)), names = [...new Set(jobs.map(x => x.collection))].sort((a, b) => !a - !b || a.localeCompare(b)), redraw = [];
  const summary = h('p', { class: 'small', 'aria-live': 'polite' });
  const update = () => { f.job = [...chosen].sort((a, b) => a - b).join(','); redraw.forEach(x => x()); };
  const box = (state, set) => { const el = h('input', { type: 'checkbox', onchange: e => { set(e.target.checked); update(); changed(); } }); redraw.push(() => { [el.checked, el.indeterminate] = state(); }); return el; };
  redraw.push(() => { summary.textContent = chosen.size ? t(chosen.size === 1 ? 'picked_1' : 'picked_n', n(chosen.size)) : f.collection ? t('in_folder', f.collection) : t('from_all'); });
  const put = (x, on) => on ? chosen.add(x.id) : chosen.delete(x.id);
  const el = h('fieldset', { class: 'sources' }, h('legend', {}, t('from_where')), summary, jobs.length > 0 && h('div', { class: 'pick', tabindex: 0 }, names.map(name => {
    const inside = jobs.filter(x => x.collection === name), some = () => inside.filter(x => chosen.has(x.id)).length;
    return h('div', {}, h('label', { class: 'check folder' }, box(() => [some() === inside.length, some() > 0 && some() < inside.length], on => inside.forEach(x => put(x, on))), h('b', {}, name || t('no_folder'))),
      inside.map(x => h('label', { class: 'check' }, box(() => [chosen.has(x.id), false], on => put(x, on)), h('span', {}, x.name), h('span', { class: 'soft small' }, n(x.found)))));
  })));
  update();
  return el;
}

async function create(root, { app, params }) {
  const [rubrics, providers, facets, runs, { folders }] = await Promise.all([api('/rubrics'), api('/llm'), api('/facets'), api('/labels'), api('/folders')]);
  if (!rubrics.length) return void root.replaceChildren(back(), h('h1', {}, t('lb_new')), h('p', { class: 'soft' }, t('rubrics_empty')), h('a', { class: 'button', href: '#/label/rubric' }, t('rubric_new')));
  const origin = runs.find(x => String(x.id) === params.get('same_as'));
  const f = Object.fromEntries(FILTERS.map(x => [x, params.get(x) || '']));
  if (!origin && !f.type) f.type = 'own';
  const finished = facets.jobs.filter(x => x.status === 'done' || f.job.split(',').includes(String(x.id)));
  if (f.collection && !f.job) {  // a whole folder is the same as all its collections, unless it has posts from none
    const inside = finished.filter(x => x.collection === f.collection);
    if (inside.length && !folders.find(x => x.name === f.collection)?.loose) { f.job = inside.map(x => x.id).join(','); f.collection = ''; }
  }
  const first = origin && rubrics.find(x => x.name === origin.rubric.name);
  const state = { name: '', rubric: (first || rubrics[0]).id, provider: (providers.find(x => x.ready && !x.local) || providers.find(x => x.ready) || providers[0]).id, model: '' };
  const sample = { size: 100, split: '', seed: '', show_author: origin?.params.show_author || false, effort: 'low' };
  const plan = h('section', { class: 'sheet plan', 'aria-live': 'polite' }), models = h('datalist', { id: 'models' }), notice = h('p', { class: 'small' });
  const model = h('input', { list: 'models', required: true, autocomplete: 'off', oninput: e => { state.model = e.target.value; preview(); } });
  let turn = 0;

  const body = () => ({ ...state, rubric: Number(state.rubric), params: { ...sample, seed: sample.seed === '' ? null : Number(sample.seed), size: Number(sample.size) || 0, same_as: origin?.id ?? null,
    filters: Object.fromEntries(Object.entries(f).filter(([, v]) => v !== '')) } });

  const preview = later(async () => {
    const mine = ++turn;
    try {
      const x = await api('/labels/preview', 'POST', body());
      if (mine !== turn) return;
      if (!origin && sample.seed === '') { sample.seed = x.seed; seed.value = x.seed; }
      plan.replaceChildren(h('div', {}, h('h2', {}, t('sample_n', n(x.size))), !origin && h('p', { class: 'soft small' }, t('sample_from', n(x.matching))),
        !origin && f.text && h('p', { class: 'warn small' }, t('words_bias')),
        Object.keys(x.groups).length ? h('details', {}, h('summary', {}, t('sample_groups', n(Object.keys(x.groups).length))), h('ol', {}, Object.entries(x.groups).sort().map(([k, v]) => h('li', {}, `${k}: ${n(v)}`)))) : '',
        h('p', { class: 'small' }, t('tokens_guess', n(x.tokens_in), n(x.tokens_out)), x.cost !== null ? ` ${t('cost_guess', money(x.cost))}` : ''),
        h('details', {}, h('summary', {}, t('see_prompt')), h('pre', {}, x.system), h('pre', {}, x.example)), go));
    } catch (error) {
      if (mine === turn) plan.replaceChildren(h('p', { class: 'warn' }, has('e_' + error.code) ? t('e_' + error.code, error.detail) : t('e_unknown')));
    }
  });

  async function useProvider(id) {
    state.provider = id;
    const p = providers.find(x => x.id === id);
    model.value = state.model = p.suggested;
    models.replaceChildren();
    notice.className = p.local ? 'soft small' : 'warn small';
    notice.textContent = p.ready ? t(p.local ? 'stays_here' : 'leaves_here', named(id)) : t('e_llm_no_key');
    preview();
    if (!p.ready) return;
    await app.attempt(async () => {
      const found = await api(`/llm/${id}/models`);
      if (state.provider !== id) return;
      models.replaceChildren(...found.map(x => h('option', { value: x.id }, x.price ? t('price', x.price[0], x.price[1]) : '')));
      if (!model.value && found.length) { model.value = state.model = found[0].id; preview(); }
    });
  }

  const input = (key, label, type = 'text', to = f, props = {}) => h('label', {}, t(label), h('input', { type, value: to[key], ...props, oninput: e => { to[key] = e.target.value; preview(); } }));
  const pick = (key, label, options, to = f) => select(label, to[key], options, v => { to[key] = v; preview(); });
  const seed = h('input', { type: 'number', min: 0, value: '', oninput: e => { sample.seed = e.target.value; preview(); } });
  const go = h('button', { class: 'main', type: 'submit' }, t('lb_start'));
  const form = h('form', { class: 'split', onsubmit: e => { e.preventDefault(); app.attempt(async () => { const { id } = await api('/labels', 'POST', body()); app.go(`#/label/${id}`); }, go); } },
    h('div', { class: 'stack' },
      h('section', { class: 'sheet stack' }, h('h2', {}, t('rubric')), select('rubric', state.rubric, rubrics.map(x => [String(x.id), x.name]), v => { state.rubric = v; preview(); })),
      h('section', { class: 'sheet stack' }, h('h2', {}, t('sample')), origin ? h('p', {}, t('same_sample', origin.name)) : [
        sources(finished, f, () => preview()),
        h('div', { class: 'fields' }, pick('author', 'author', [['', t('anyone')], ...(f.author && !facets.authors.some(x => x.username === f.author) ? [[f.author, f.author]] : []), ...facets.authors.map(x => [x.username, `${x.username} (${n(x.n)})`])]),
          input('since', 'since', 'date'), input('until', 'until', 'date'), input('text', 'search_text', 'search'), input('min_likes', 'min_likes', 'number', f, { min: 0 }),
          pick('type', 'type', [['', t('any_type')], ...['own', 'original', 'reply', 'quote', 'retweet'].map(x => [x, t('t_' + x)])])),
        ['starred', 'noted'].filter(x => f[x]).map(x => h('span', { class: 'tag' }, t('only_' + x))),
        h('div', { class: 'fields' }, input('size', 'sample_size', 'number', sample, { min: 1, max: 5000, required: true }), pick('split', 'sample_split', ['', 'author', 'year', 'month'].map(x => [x, t('per_' + (x || 'none'))]), sample),
          h('label', {}, t('seed'), seed, h('small', {}, t('seed_h'))))]),
      h('section', { class: 'sheet stack' }, h('h2', {}, t('model')), h('div', { class: 'fields' }, select('provider', state.provider, providers.map(x => [x.id, named(x.id)]), useProvider), h('label', {}, t('model'), model, models),
        pick('effort', 'effort', ['low', 'medium', 'high'].map(x => [x, t('effort_' + x)]), sample)), notice,
      h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: sample.show_author, onchange: e => { sample.show_author = e.target.checked; preview(); } }), t('show_author')), h('p', { class: 'soft small' }, t('show_author_h'))),
      h('section', { class: 'sheet' }, h('label', {}, t('name'), h('input', { maxlength: 200, placeholder: t('lb_name_ph'), oninput: e => { state.name = e.target.value; } })))),
    plan);
  root.replaceChildren(back(), h('h1', {}, t('lb_new')), form);
  useProvider(state.provider);
  return () => { turn++; };
}

// one run: progress, numbers and review

async function run(root, { app, id }) {
  const f = { show: 'unreviewed', label: '' };
  const { jobs } = await api('/facets');
  let blind = localStorage.getItem('blind') !== 'no', last = '', stopped = false, timer, turn = 0, offset = 0, data;
  const top = h('div', { class: 'stack' }), list = h('div'), more = h('div'), count = h('p', { class: 'soft small', 'aria-live': 'polite' }), warning = h('p', { class: 'warn small' }), controls = h('div', { class: 'filters' });

  function table() {
    const { tally, agreement: a } = data, rows = a ? a.categories : [];
    return h('section', { class: 'sheet' }, h('h2', {}, t('numbers')), h('div', { class: 'scroll-x' }, h('table', {},
      h('thead', {}, h('tr', {}, h('th', {}, t('category')), h('th', { class: 'num' }, t('by_model')), a && ['cmp_model', 'cmp_person', 'cmp_both', 'kappa'].map(x => h('th', { class: 'num' }, t(x))))),
      h('tbody', {}, [...data.run.rubric.categories.map(x => x.name), ''].map(name => { const r = rows.find(x => x.name === name); return h('tr', {}, h('td', {}, name || t('none')), h('td', { class: 'num' }, n(tally[name])), a && (r ? [n(r.model), n(r.person), n(r.both), share(r.kappa)] : ['', '', '', '']).map(x => h('td', { class: 'num' }, x))); })))),
    a ? h('p', { class: 'small' }, t('agree', n(a.n), Math.round(a.exact * 100)), a.kappa !== null ? ` ${t('agree_kappa', share(a.kappa))}` : '') : h('p', { class: 'soft small' }, t('agree_none')),
    data.not_blind ? h('p', { class: 'soft small' }, t('agree_not_blind', n(data.not_blind))) : null, h('p', { class: 'soft small' }, t('not_final')));
  }

  function drawTop() {
    const x = data.run, c = x.counts, act = (method, path = '') => e => app.attempt(async () => { await api(`/labels/${id}${path}`, method); method === 'DELETE' ? app.go('#/label') : await update(); }, e.target);
    const open = Boolean(top.querySelector('details[open]'));
    top.replaceChildren(...[back(), h('div', { class: 'head' }, h('div', {}, h('h1', {}, x.name), h('div', { class: 'row' }, h('span', { class: `tag ${halted(x) ? 'halted' : x.status}` }, t('s_' + x.status)), h('span', { class: 'soft small' }, `${x.rubric.name}, ${named(x.provider)}, ${x.model}`)), why(x)),
      h('div', { class: 'row' }, (x.status === 'paused' || x.status === 'draft' || (x.status === 'done' && c.failed > 0)) && h('button', { class: 'main', onclick: act('POST', '/start') }, t(x.status === 'done' ? 'retry_failed' : 'resume')), x.status === 'running' && h('button', { onclick: act('POST', '/pause') }, t('pause')),
        h('a', { class: 'button', href: at(`/export/labels-${id}.csv`) }, t('export_csv')), h('a', { class: 'button', href: `#/label/new?same_as=${id}` }, t('other_model')),
        x.status !== 'running' && h('button', { onclick: e => confirm(t('sure_run')) && act('DELETE')(e) }, t('remove')))),
    sized(h('div', {}, bar(c), h('div', { class: 'facts' }, [[`${n(c.done)}/${n(c.total)}`, 'answered'], [n(c.failed), 'failed'], [n(c.reviewed), 'reviewed'], [n(x.tokens_in + x.tokens_out), 'tokens']].map(([v, k]) => h('div', {}, h('b', {}, v), t(k))), data.cost !== null && h('div', {}, h('b', {}, money(data.cost)), t('spent'))))),
    table(), h('details', { open }, h('summary', {}, t('method')), h('p', { class: 'small' }, method(x)), h('pre', {}, data.system))]);
  }

  const method = x => {
    const called = v => String(v).split(',').map(i => jobs.find(y => String(y.id) === i)?.name || `#${i}`).join('; ');
    const p = x.params, used = Object.entries(p.filters || {}).filter(([, v]) => v).map(([k, v]) => k === 'job' ? `${t('job_word').toLowerCase()}=${called(v)}` : `${k}=${v}`).join(', ');
    return p.same_as ? t('method_same', p.same_as) : t('method_text', n(x.counts.total), n(p.matching), used || '–', t('per_' + (p.split || 'none')), p.seed);
  };

  function card(x) {
    const names = data.run.rubric.categories.map(c => c.name), multiple = data.run.rubric.multiple, el = h('article', { class: `post review ${names.length > 6 ? 'many' : ''}` });
    let chosen = x.person ? [...x.person] : null, hidden = blind && !x.person && !REVEALING.includes(f.show) && !f.label;
    const note = h('input', { class: 'note', value: x.person_note, 'aria-label': t('note'), placeholder: t('review_note'), onchange: () => x.person && save(x.person) });
    const save = labels => app.attempt(async () => {
      await api(`/labels/${id}/items/${x.post.id}`, 'PUT', { labels, note: note.value, blind: x.person ? x.blind && same(labels, x.person) : hidden });
      x.blind = x.person ? x.blind && same(labels, x.person) : hidden;
      x.person = labels;
      chosen = labels && [...labels];
      hidden = false;
      draw();
      update();
    });
    const same = (a, b) => a && b && a.length === b.length && a.every(v => b.includes(v));
    const press = name => {
      if (!multiple) return save(name ? [name] : []);
      if (!name) return save([]);
      chosen = chosen?.includes(name) ? chosen.filter(v => v !== name) : [...(chosen || []), name];
      draw();
    };
    const model = () => x.state === 'failed' ? h('p', { class: 'warn small' }, `${t('e_' + x.error, x.detail)} ${x.detail || ''}`) : x.state !== 'done' ? h('p', { class: 'soft small' }, t('st_pending'))
      : hidden ? h('p', { class: 'soft small' }, t('hidden')) : h('div', { class: 'answer' }, h('div', { class: 'row' }, h('span', {}, t('model_says')), (x.labels.length ? x.labels : [t('none')]).map(v => h('b', {}, v)), x.certainty === 'doubtful' && h('span', { class: 'warn' }, t('doubtful')), x.needs_context && h('span', { class: 'warn' }, t('needs_context'))), h('p', { class: 'small' }, x.rationale));
    function draw() {
      const pending = multiple && chosen && !same(chosen, x.person);
      el.replaceChildren(h('div', {}, postBody(x.post)), h('div', {}, model(), h('div', { class: 'row labels', role: 'group', 'aria-label': t('your_label') },
        names.map(v => h('button', { 'aria-pressed': String(Boolean(chosen?.includes(v))), onclick: () => press(v) }, v)), h('button', { 'aria-pressed': String(Boolean(chosen && !chosen.length)), onclick: () => press('') }, t('none')),
        pending && h('button', { onclick: () => save(chosen) }, t('save')),
        !hidden && !x.person && !pending && x.state === 'done' && h('button', { onclick: () => save(x.labels) }, t('accept')),
        h('a', { href: x.post.url, target: '_blank', rel: 'noreferrer noopener' }, t('open_x'))),
      x.person && h('div', { class: 'row small soft' }, t('reviewed_you'), h('button', { class: 'link', onclick: () => save(null) }, t('undo'))), note));
    }
    draw();
    return el;
  }

  async function load(reset) {
    const mine = reset ? ++turn : turn;
    if (reset) offset = 0;
    const { total, items } = await api(`/labels/${id}/items?${query({ ...f, offset, limit: PAGE })}`);
    if (mine !== turn || stopped) return;
    if (reset) list.replaceChildren(...(total ? [h('div', { class: 'sheet posts' })] : []));
    offset += items.length;
    count.textContent = t('posts_n', n(total));
    list.firstChild?.append(...items.map(card));
    // Decided posts leave the "to review" list, so the next page starts from its beginning again.
    more.replaceChildren(offset < total ? h('p', {}, h('button', { onclick: e => app.attempt(() => load(f.show === 'unreviewed'), e.target) }, t('load_more'))) : '');
  }

  function drawControls() {
    controls.replaceChildren(select('show', f.show, ['unreviewed', 'all', 'reviewed', ...REVEALING].map(x => [x, t('show_' + x)]), v => { f.show = v; drawControls(); app.attempt(() => load(true)); }),
      select('model_label', f.label, [['', t('any_label')], ...data.run.rubric.categories.map(x => [x.name, x.name])], v => { f.label = v; drawControls(); app.attempt(() => load(true)); }),
      h('div', {}, h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: blind, onchange: e => { blind = e.target.checked; localStorage.setItem('blind', blind ? 'yes' : 'no'); drawControls(); app.attempt(() => load(true)); } }), t('blind'))));
    warning.textContent = blind && (f.label || REVEALING.includes(f.show)) ? t('blind_off') : '';
  }

  async function update() {
    const fresh = await api(`/labels/${id}`), key = JSON.stringify(fresh);
    if (stopped || key === last) return;
    const waiting = data && !list.childElementCount && fresh.run.counts.done > data.run.counts.done;
    last = key;
    data = fresh;
    drawTop();
    if (waiting) await load(true);
  }

  await update();
  drawControls();
  root.replaceChildren(top, h('h2', { class: 'gap' }, t('review')), h('p', { class: 'soft small' }, t('review_intro')), controls, warning, count, list, more);
  await load(true);
  const poll = async () => { try { if (data.run.status === 'running') await update(); } catch { /* shown by the next action */ } if (!stopped) timer = setTimeout(poll, 2000); };
  timer = setTimeout(poll, 2000);
  return () => { stopped = true; clearTimeout(timer); };
}
