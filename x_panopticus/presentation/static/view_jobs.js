import { api, h, here } from './dom.js';
import { has, moment, n, reason, t } from './i18n.js';
import { halted, periods, rotunda, small } from './rotunda.js';
import { duration, useTemplate } from './view_collect.js';
import { called } from './view_environments.js';

// Finished steps are the ordinary case in the table, so only the others get a square.
const LOOK = { running: 'running', unverified: 'halted', not_found: 'halted', protected: 'halted' };
const why = job => job.status === 'paused' ? h('p', { class: job.reason === 'user' || job.reason === 'restart' ? 'soft small' : 'warn small' }, reason(job.reason, job.detail)) : null;

const tickMark = () => h('svg', { class: 'tick', viewBox: '0 0 16 16', 'aria-hidden': 'true' }, h('rect', { width: 16, height: 16 }), h('path', { d: 'M3.5 8.5l3 3 6-7' }));
const finished = job => job.finished_at ? t('done_on', moment(job.finished_at).split(',')[0]) : t('s_done');
export const tag = job => job.status === 'done' ? h('span', { class: 'tag done' }, tickMark(), finished(job)) : h('span', { class: `tag ${halted(job) ? 'halted' : job.status}` }, t('s_' + job.status));
const stuck = (job, state) => job.status === 'queued' && !state.accounts.some(x => x.in_use && x.status !== 'down') ? h('a', { class: 'warn small', href: '#/accounts' }, t('needs_account')) : null;

function countdown(until) {
  const line = h('b', { 'data-until': until || 0 });
  tick(line);
  return line;
}
function tick(line) {
  line.textContent = t('seconds', Math.max(0, Math.ceil(Number(line.dataset.until) - Date.now() / 1000)));
}

function actions(job, app, after) {
  const act = path => e => app.attempt(async () => { await api(`/jobs/${job.id}${path}`, 'POST'); await after(); }, e.target);
  return h('div', { class: 'row' },
    job.status !== 'running' && h('button', { class: 'link', onclick: e => confirm(t('sure_job')) && app.attempt(async () => { await api(`/jobs/${job.id}`, 'DELETE'); location.hash === '#/jobs' ? await after() : app.go('#/jobs'); }, e.target) }, t('remove')),
    job.kind !== 'import' && h('button', { onclick: () => { useTemplate(job); app.go('#/new'); } }, t('again')),
    (job.requests > 0 || job.found > 0) && h('a', { class: `button ${job.status === 'done' ? 'main' : ''}`, href: job.has_posts ? `#/read?job=${job.id}` : '#/network' }, t(job.has_posts ? 'read_posts' : 'nav_network')),
    ['draft', 'paused'].includes(job.status) && h('button', { class: 'main', onclick: act('/start') }, t(job.status === 'draft' ? 'run' : 'resume')),
    ['queued', 'running'].includes(job.status) && h('button', { class: 'main', onclick: act('/pause') }, t('pause')));
}

const fact = (value, label) => h('div', {}, value instanceof Node ? value : h('b', {}, value), label);

/** The rotunda with its numbers and periods. Collections without periods get only the numbers. */
function watch(job, state, plan, onpick) {
  const parts = periods(job), begun = job.requests > 0 || job.finished > 0;
  const facts = h('div', { class: 'facts' }, begun ? [fact(n(job.found), t('num_found')), fact(n(job.new), t('num_new')), !parts && fact(`${n(job.finished)}/${n(job.steps)}`, t('num_steps')), job.requests > 0 && fact(n(job.requests), t('requests')),
    job.status === 'running' && fact(countdown(state.waiting_until), t('num_next'))]
    : [fact(n(job.steps), t(job.steps === 1 ? 'num_step' : 'num_steps')), plan && fact(n(plan.requests), t('requests_least')), plan && fact(duration(plan.minutes), t('at_pace'))]);
  return h('div', { class: parts ? 'watch' : 'watch flat', 'data-pick': '' }, parts && rotunda(job, parts, onpick),
    h('div', {}, facts, parts && h('ul', { class: 'parts' }, parts.map(x => h('li', {}, h('span', { class: `square ${x.state}`, 'aria-hidden': 'true' }), h('span', {}, x.long), h('span', {}, x.note))))));
}

/** The list, in the order in which things need attention. */
const GROUPS = [['g_attention', halted], ['s_running', x => x.status === 'running'], ['s_queued', x => x.status === 'queued'], ['s_paused', x => x.status === 'paused' && !halted(x)], ['drafts', x => x.status === 'draft'], ['g_done', x => x.status === 'done']];
const line = job => job.status === 'draft' || (job.status === 'queued' && !job.requests) ? steps(job) : job.status === 'done' ? t('items_found', n(job.found)) : `${t('steps_done', n(job.finished), n(job.steps))}, ${t('items_found', n(job.found))}`;
const steps = job => job.steps === 1 ? t('plan_step') : t('plan_steps', n(job.steps));

export async function view(root, { app, id }) {
  let last = '', stopped = false, timer;
  const plans = new Map();
  /** What a collection that has not started will cost. */
  async function planned(job) {
    if (job.requests || job.finished) return null;
    if (!plans.has(job.id)) plans.set(job.id, await api('/plan', 'POST', { kind: job.kind, params: job.params }).catch(() => null));
    return plans.get(job.id);
  }

  async function update(force) {
    const [state, jobs] = await Promise.all([app.refresh(), api('/jobs')]);
    const order = GROUPS.map(([title, test]) => [title, jobs.filter(test)]).filter(x => x[1].length), focus = id || order[0]?.[1][0].id;
    const data = focus && await api(`/jobs/${focus}`), key = JSON.stringify([state.waiting_until, state.running, state.accounts.map(x => x.status), jobs, data]);
    if (stopped || (key === last && !force)) return;
    last = key;
    const plan = data && await planned(data);
    if (stopped) return;
    if (!data) return root.replaceChildren(h('div', { class: 'blank' }, h('h1', {}, t('jobs_title')), h('p', { class: 'lead' }, t('jobs_empty')), h('a', { class: 'button main', href: '#/new' }, t('nav_new'))));
    const kept = ['.list', '.steps', '.log'].map(x => [x, root.querySelector(x)?.scrollTop || 0]);
    root.replaceChildren(h('div', { class: `desk ${id ? 'opened' : ''}` }, list(order, data, state), one(data, state, plan)));
    for (const [x, top] of kept) if (top) root.querySelector(x)?.scrollTo(0, top);
  }

  function list(order, now, state) {
    const running = state.running, elsewhere = running && running.environment !== here && called(state.environments.find(x => x.id === running.environment));
    return h('section', { class: 'sheet list' }, h('div', { class: 'head' }, h('h2', {}, t('jobs_title')), h('a', { class: 'button', href: '#/new' }, t('nav_new'))),
      elsewhere && order.some(([title]) => title === 's_queued') && h('p', { class: 'soft small busy' }, t('env_busy', elsewhere)),
      order.map(([title, jobs]) => h('div', {}, h('h3', {}, t(title), h('span', {}, n(jobs.length))),
        h('ul', {}, jobs.map(x => h('li', {}, h('a', { href: `#/jobs/${x.id}`, 'aria-current': x.id === now.id ? 'true' : null }, x.status !== 'draft' && small(x), h('span', {}, h('b', {}, x.name), h('span', { class: 'soft small' }, line(x)), x.status === 'done' && h('span', { class: 'finished small' }, tickMark(), finished(x))))))))));
  }

  function detail(step) {
    if (step.meta.reused) return t('reused', step.meta.reused);
    return step.state === 'skipped' ? t('sk_' + step.meta.skipped) : '';
  }

  function logText(e) {
    const i = e.info;
    if (e.code === 'paused') return `${t('l_paused')}. ${reason(i.reason, i.detail)}`;
    if (e.code === 'following_incomplete') return t('l_following_incomplete', i.step, n(i.found), n(i.expected));
    return has('l_' + e.code) ? t('l_' + e.code, i.step, n(i.found), n(i.new)) : e.code;
  }

  function one(job, state, plan) {
    const pick = idx => { const row = root.querySelector(`[data-step="${idx}"]`); row?.scrollIntoView({ block: 'center' }); row?.focus(); };
    const begun = job.requests > 0 || job.finished > 0, counted = job.step_list.some(s => s.pages), columns = begun ? ['found', 'fresh', counted && 'pages'].filter(Boolean) : [];
    return h('article', { class: 'detail' }, h('p', { class: 'back' }, h('a', { href: '#/jobs' }, t('back'))),
      h('div', { class: 'head' }, h('div', {}, h('h1', {}, job.name),
        h('div', { class: 'row' }, tag(job), h('span', { class: 'soft small' }, [t('k_' + job.kind), begun && t('steps_done', n(job.finished), n(job.steps))].filter(Boolean).join(', ')), h('a', { class: 'small', href: `#/files?folder=${encodeURIComponent(job.collection)}` }, job.collection ? t('in_folder', job.collection) : t('no_folder')), stuck(job, state)), why(job)), actions(job, app, () => update(true))),
      job.notes && h('p', { class: 'lead' }, job.notes),
      watch(job, state, plan, pick),
      h('div', { class: begun && job.events.length ? 'pair' : '' }, h('section', { class: 'sheet' }, h('h2', {}, t(begun ? 'steps' : 'plan')), h('div', { class: 'scroll steps', tabindex: 0 }, h('table', {},
        begun && h('thead', {}, h('tr', {}, h('th', {}, t('step')), h('th', {}, t('state')), columns.map(x => h('th', { class: 'num' }, t(x))))),
        h('tbody', {}, job.step_list.map(s => h('tr', { 'data-step': s.idx, tabindex: -1 }, h('td', {}, s.label), begun && h('td', {}, h('span', { class: `tag ${LOOK[s.state] || ''}`.trim() }, t('st_' + s.state)), h('div', { class: 'soft small' }, detail(s))),
          begun && ['found', 'new', counted && 'pages'].filter(Boolean).map(k => h('td', { class: 'num' }, n(s[k])))))))),
        !begun && h('p', { class: 'soft small after' }, ['search', 'top'].includes(job.kind) && `${t('plan_zero')} `, t('plan_stop'), ' ', t('plan_unsent'))),
      job.events.length ? h('section', { class: 'sheet' }, h('h2', {}, t('log')), h('ul', { class: 'log scroll', tabindex: 0 }, job.events.map(e => h('li', {}, h('time', {}, moment(e.at)), h('span', { class: e.level === 'info' ? null : 'warn' }, logText(e)))))) : null));
  }

  await update();
  const poll = async () => { try { await update(); } catch { /* shown by the next action */ } if (!stopped) timer = setTimeout(poll, 2500); };
  timer = setTimeout(poll, 2500);
  const clock = setInterval(() => root.querySelectorAll('[data-until]').forEach(tick), 1000);
  return () => { stopped = true; clearTimeout(timer); clearInterval(clock); };
}
