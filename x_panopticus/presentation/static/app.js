import { api, h, here, settle, toast } from './dom.js';
import { explain, language, n, reason, t } from './i18n.js';
import { symbol } from './rotunda.js';
import * as collect from './view_collect.js';
import * as jobs from './view_jobs.js';
import * as files from './view_files.js';
import * as read from './view_read.js';
import * as graph from './view_graph.js';
import * as label from './view_label.js';
import * as people from './view_accounts.js';
import * as environments from './view_environments.js';

const VIEWS = { jobs: jobs.view, files: files.view, new: collect.view, read: read.view, label: label.view, graph: graph.view, network: read.network, accounts: people.view, settings: people.settings, help: people.help, environments: environments.view };
const main = document.getElementById('main');
const bar = document.getElementById('bar');
// What each address belongs to in the menu.
const WORK = ['jobs', 'read', 'label', 'graph'], WITHIN = { new: 'jobs', network: 'graph', '': 'jobs' };
const ICONS = {
  files: 'M2.5 6.5a2 2 0 0 1 2-2h4.6l2.4 2.8h8a2 2 0 0 1 2 2v8.7a2 2 0 0 1-2 2h-15a2 2 0 0 1-2-2z',
  settings: 'M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94z',
};
const alertBox = h('div');
let state = null, shown = '', alertShown = '', cleanup = null, visit = 0;

export const app = { get state() { return state; }, refresh, redraw: () => draw(), go: hash => { location.hash = hash; } };

/** Runs something the user asked for, and explains it when it fails. */
app.attempt = async (action, button) => {
  if (button) button.disabled = true;
  try { return await action() ?? true; } catch (error) { toast(explain(error), true); return null; } finally {
    if (button) button.disabled = false;
  }
};

/** Shows the environment of this tab, and opens another in the same place. */
function switcher(section) {
  const all = state.environments, now = all.find(x => x.id === here), to = section && section !== 'environments' ? section : 'jobs';
  return h('details', { class: 'switch' }, h('summary', { title: t('environment') }, h('span', { class: 'unseen' }, `${t('environment')}: `), h('b', {}, environments.called(now)), h('svg', { viewBox: '0 0 12 8', 'aria-hidden': 'true' }, h('path', { d: 'M1 1l5 5 5-5' }))),
    h('div', { class: 'menu' }, h('ul', {}, all.map(x => h('li', {}, h('a', { href: `/?env=${x.id}#/${to}`, 'aria-current': x === now ? 'true' : null }, h('span', {}, environments.called(x)),
      state.running?.environment === x.id && h('span', { class: 'tag running' }, t('s_running')))))),
    h('a', { href: '#/environments' }, t('env_manage'))));
}
const closeSwitcher = () => bar.querySelector('details[open]')?.removeAttribute('open');
document.addEventListener('click', e => { if (!e.target.closest('.switch')) closeSwitcher(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape' && bar.querySelector('details[open]')) { closeSwitcher(); bar.querySelector('summary').focus(); } });

function drawBar() {
  if (bar.querySelector('details[open]')) return;
  const name = location.hash.slice(2).split(/[/?]/)[0], route = WITHIN[name] || name;
  const current = state?.accounts.find(x => x.in_use), down = current?.status === 'down';
  const { daily_cap: cap = 0, daily_warning: warning = 0 } = state?.settings || {};
  const used = current?.requests_today || 0;
  const key = JSON.stringify([route, language, current?.username, current?.status, used, cap, warning, state?.hold, state?.environments, state?.running?.environment]);
  if (key === shown) return;
  shown = key;
  const link = (to, ...text) => h('a', { href: `#/${to}`, 'aria-current': to === route ? 'page' : null }, text);
  const icon = to => h('a', { class: 'icon', href: `#/${to}`, 'aria-label': t('nav_' + to), title: t('nav_' + to), 'aria-current': to === route ? 'page' : null }, h('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, h('path', { d: ICONS[to] })));
  bar.replaceChildren(h('div', { class: 'inner' },
    h('div', { class: 'where' }, h('a', { class: 'brand', href: '#/jobs' }, symbol(), 'X Panopticus'), state && switcher(name)),
    h('div', { class: 'links' }, h('nav', { 'aria-label': t('menu') }, WORK.map(x => link(x, t('nav_' + x)))),
      h('nav', { class: 'extra', 'aria-label': t('menu_extra') },
        state && link('accounts', h('span', { class: `square ${!current || down ? 'check' : 'running'}`, 'aria-hidden': 'true' }), current ? `@${current.username}` : t('acc_add'),
          current && h('span', { class: warning && used >= warning ? null : 'soft', title: cap ? t('today_cap', n(used), n(cap)) : t('today', n(used)) }, down ? t('a_down').toLowerCase() : t('used_today', n(used)))),
        icon('files'), icon('settings'), link('help', t('nav_help'))))));
  const strip = bar.querySelector('.links'), lit = strip.querySelector('[aria-current]');
  if (lit) strip.scrollLeft = lit.offsetLeft - strip.offsetLeft - 60;  // on a phone the menu scrolls sideways
  const place = state?.environments.length > 1 ? `${environments.called(state.environments.find(x => x.id === here))} · ` : '';
  document.title = `${state?.hold ? '(!) ' : ''}${place}X Panopticus`;
}

/** Shown on every screen: a held queue must not go unnoticed. */
function drawAlert() {
  const about = ['session_invalid', 'no_session'].includes(state.hold), section = location.hash.slice(2);
  const key = JSON.stringify([state.hold, language, about && section === 'accounts']);
  if (key === alertShown) return;
  alertShown = key;
  if (!state.hold) return alertBox.replaceChildren();
  alertBox.replaceChildren(h('div', { class: 'alert', role: 'alert' }, h('div', {}, h('b', {}, t('hold_title')),
    h('p', {}, reason(state.hold, state.hold === 'canary_failed' ? state.settings.canary_query : '…'))),
    h('div', { class: 'row' }, about && section !== 'accounts' && h('a', { class: 'button main', href: '#/accounts' }, t('hold_accounts')),
      h('button', { class: about ? null : 'main', onclick: e => app.attempt(async () => { await api('/queue/release', 'POST'); await refresh(); }, e.target) }, t('hold_release')))));
}

async function refresh() {
  state = await api('/state');
  settle(state.environments.map(x => x.id));
  drawBar();
  drawAlert();
  return state;
}

async function draw() {
  const mine = ++visit;
  cleanup?.();
  cleanup = null;
  drawBar();
  document.documentElement.lang = language === 'pt' ? 'pt-BR' : 'en';
  const [path, search = ''] = location.hash.slice(2).split('?');
  const [name, id] = path.split('/');
  const root = h('div');
  try {
    await refresh();
    const stop = await (VIEWS[name] || VIEWS.jobs)(root, { app, id, params: new URLSearchParams(search) });
    if (mine !== visit) return stop?.();
    cleanup = stop;
  } catch (error) {
    root.replaceChildren(h('p', { class: 'bad' }, explain(error)));
  }
  if (mine !== visit) return;
  main.replaceChildren(alertBox, root);
}

window.addEventListener('hashchange', () => { closeSwitcher(); draw(); window.scrollTo(0, 0); main.focus({ preventScroll: true }); });
let held = null;
setInterval(async () => {
  try {
    await refresh();
    if (held !== null && !held && state.hold) toast(t('hold_title'), true);
    held = state.hold;
  } catch { /* the next user action explains it */ }
}, 4000);
draw();
