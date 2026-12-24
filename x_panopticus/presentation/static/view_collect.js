import { api, h, toast } from './dom.js';
import { explain, n, t } from './i18n.js';

const KINDS = ['search', 'top', 'timeline', 'following', 'tweets', 'replies'];
// Survives moving between screens, so a half-filled form is not lost.
let form = fresh();
function fresh() { return { kind: 'search', name: '', collection: '', notes: '', params: { mode: 'build', split: 'none', per_account: true } }; }

export function useTemplate(job) {
  form = { kind: job.kind, name: job.name, collection: job.collection, notes: job.notes, params: { mode: 'build', split: 'none', per_account: true, ...job.params } };
}

export function duration(minutes) { return minutes < 90 ? t('minutes', n(Math.max(1, minutes))) : t('hours', n(Math.round(minutes / 6) / 10)); }

export async function view(root, { app }) {
  let timer, turn = 0;
  const facets = await api('/facets');
  const plan = h('div', { class: 'sheet plan' });
  const p = form.params;

  const field = (key, { hint, area, wide, type = 'text', at = p, ...rest } = {}) => h('label', { class: wide ? 'wide' : null }, t(rest.label || key),
    h(area ? 'textarea' : 'input', { type: area ? null : type, value: at[key] ?? '', min: type === 'number' ? 0 : null, ...rest, label: null,
      oninput: e => { at[key] = e.target.value; preview(); } }), hint && h('small', {}, t(hint)));
  const splitField = values => h('label', {}, t('split'), h('select', { onchange: e => { p.split = e.target.value; preview(); } },
    values.map(x => h('option', { value: x, selected: p.split === x }, t('split_' + x)))), h('small', {}, t('split_hint')));
  const dates = () => [field('since', { type: 'date' }), field('until', { type: 'date' })];

  function fields() {
    const accounts = field('accounts', { area: true, wide: true, hint: 'accounts_hint', label: form.kind === 'search' ? 'accounts_from' : 'accounts' });
    const limit = field('limit', { type: 'number', wide: true });
    if (form.kind === 'search') {
      const mode = h('div', { class: 'tabs wide' }, ['build', 'raw'].map(x => h('button', { type: 'button', 'aria-pressed': String(p.mode === x), onclick: () => { p.mode = x; draw(); } }, t(x))));
      if (p.mode === 'raw') return [mode, field('queries', { area: true, wide: true, hint: 'queries_hint', rows: 8, class: 'mono' }), limit];
      return [mode, accounts, field('any_words', { area: true, wide: true, hint: 'any_hint' }), dates(), splitField(['none', 'year', 'month', 'week', 'day']),
        h('details', { class: 'wide', open: ['all_words', 'exclude', 'to_accounts', 'min_likes', 'max_likes', 'lang', 'limit'].some(x => p[x]) }, h('summary', {}, t('more')), h('div', { class: 'fields' },
          field('all_words'), field('exclude'), field('to_accounts'), field('lang', { maxlength: 3 }), field('min_likes', { type: 'number' }), field('max_likes', { type: 'number' }), limit,
          h('label', { class: 'check wide' }, h('input', { type: 'checkbox', checked: p.per_account, onchange: e => { p.per_account = e.target.checked; preview(); } }), t('per_account'))))];
    }
    if (form.kind === 'top') {
      if (p.split === 'none') p.split = 'month';
      p.goal ??= 5;
      return [accounts, dates(), splitField(['month', 'week', 'year']), field('goal', { type: 'number', hint: 'goal_hint' })];
    }
    if (form.kind === 'tweets') return field('tweets', { area: true, wide: true, rows: 6, label: 'tweets_field' });
    if (form.kind === 'replies') return [field('tweets', { area: true, wide: true, rows: 6, label: 'tweets_field' }), limit];
    return [accounts, limit];
  }

  async function save(queue, button) {
    const name = form.name.trim() || `${t('k_' + form.kind)}: ${(p.accounts || p.any_words || p.queries || p.tweets || '').split('\n')[0].slice(0, 60)}`;
    const made = await app.attempt(() => api('/jobs', 'POST', { ...form, name, queue }), button);
    if (!made) return;
    toast(t(queue ? 'queued_toast' : 'draft_toast'));
    form = fresh();
    app.go(`#/jobs/${made.id}`);
  }

  function preview() {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const mine = ++turn;
      const title = h('h2', {}, t('plan'));
      const touched = ['accounts', 'any_words', 'all_words', 'to_accounts', 'queries', 'tweets'].some(x => p[x]?.trim());
      let body = h('p', { class: 'soft' }, t('plan_empty')), ok = false;
      if (touched) {
        try {
          const x = await api('/plan', 'POST', { kind: form.kind, params: p });
          ok = true;
          body = [h('p', {}, h('b', {}, x.count === 1 ? t('plan_step') : t('plan_steps', n(x.count)))),
            h('ol', { tabindex: 0 }, x.steps.map(s => h('li', {}, s.label)), x.count > x.steps.length && h('li', {}, t('plan_more', n(x.count - x.steps.length)))),
            h('ul', {}, ['search', 'top'].includes(form.kind) && h('li', {}, t('plan_zero')), h('li', {}, t('plan_stop'))),
            h('p', {}, h('b', {}, t('plan_cost', n(x.requests), duration(x.minutes)))), h('p', { class: 'soft small' }, t('plan_unsent'))];
        } catch (error) { body = h('p', { class: 'warn' }, explain(error)); }
      }
      if (mine !== turn) return;
      plan.replaceChildren(title, ...[body].flat(), h('div', { class: 'row' },
        h('button', { class: 'main', disabled: !ok, onclick: e => save(true, e.target) }, t('start')), h('button', { disabled: !ok, onclick: e => save(false, e.target) }, t('draft'))));
    }, 250);
  }

  function draw() {
    root.replaceChildren(h('div', { class: 'head' }, h('h1', {}, t('new_title'))),
      h('div', { class: 'split' },
      h('div', { class: 'stack' }, h('div', { class: 'kinds', role: 'group', 'aria-label': t('kind') }, KINDS.map(x => h('button', { 'aria-pressed': String(form.kind === x), onclick: () => { form.kind = x; draw(); } }, t('k_' + x)))),
      h('p', { class: 'soft' }, t('about_' + form.kind)), h('div', { class: 'fields' }, fields()),
          h('div', { class: 'fields' }, field('name', { at: form, maxlength: 200 }), field('collection', { at: form, hint: 'collection_hint', list: 'folders', maxlength: 100 }),
            h('datalist', { id: 'folders' }, facets.collections.map(x => h('option', { value: x.name }))), field('notes', { at: form, area: true, wide: true }))),
        plan));
    preview();
  }
  draw();
  return () => { clearTimeout(timer); turn++; };
}
