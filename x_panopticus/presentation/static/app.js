import { api, h, toast } from './dom.js';
import { explain, language, n, reason, t } from './i18n.js';
import { symbol } from './rotunda.js';
import * as collect from './view_collect.js';
import * as jobs from './view_jobs.js';
import * as files from './view_files.js';
import * as read from './view_read.js';
import * as graph from './view_graph.js';
import * as label from './view_label.js';
import * as people from './view_accounts.js';

const VIEWS = { jobs: jobs.view, files: files.view, new: collect.view, read: read.view, label: label.view, graph: graph.view, network: read.network, accounts: people.view, settings: people.settings, help: people.help };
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

function drawBar() {
  const name = location.hash.slice(2).split(/[/?]/)[0], route = WITHIN[name] || name;
  const current = state?.accounts.find(x => x.in_use), down = current?.status === 'down';
  const { daily_cap: cap = 0, daily_warning: warning = 0 } = state?.settings || {};
  const used = current?.requests_today || 0;
  const key = JSON.stringify([route, language, current?.username, current?.status, used, cap, warning, state?.hold]);
  if (key === shown) return;
  shown = key;
  const link = (to, ...text) => h('a', { href: `#/${to}`, 'aria-current': to === route ? 'page' : null }, text);
  const icon = to => h('a', { class: 'icon', href: `#/${to}`, 'aria-label': t('nav_' + to), title: t('nav_' + to), 'aria-current': to === route ? 'page' : null }, h('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, h('path', { d: ICONS[to] })));
  bar.replaceChildren(h('div', { class: 'inner' },
    h('a', { class: 'brand', href: '#/jobs' }, symbol(), 'X Panopticus'),
    h('div', { class: 'links' }, h('nav', { 'aria-label': t('menu') }, WORK.map(x => link(x, t('nav_' + x)))),
      h('nav', { class: 'extra', 'aria-label': t('menu_extra') },
        state && link('accounts', h('span', { class: `square ${!current || down ? 'check' : 'running'}`, 'aria-hidden': 'true' }), current ? `@${current.username}` : t('acc_add'),
          current && h('span', { class: warning && used >= warning ? null : 'soft', title: cap ? t('today_cap', n(used), n(cap)) : t('today', n(used)) }, down ? t('a_down').toLowerCase() : t('used_today', n(used)))),
        icon('files'), icon('settings'), link('help', t('nav_help'))))));
  const strip = bar.querySelector('.links'), here = strip.querySelector('[aria-current]');
  if (here) strip.scrollLeft = here.offsetLeft - strip.offsetLeft - 60;  // on a phone the menu scrolls sideways
  document.title = `${state?.hold ? '(!) ' : ''}X Panopticus`;
}

/** Shown on every screen: a held queue must not go unnoticed. */
function drawAlert() {
  const about = ['session_invalid', 'no_session'].includes(state.hold), here = location.hash.slice(2);
  const key = JSON.stringify([state.hold, language, about && here === 'accounts']);
  if (key === alertShown) return;
  alertShown = key;
  if (!state.hold) return alertBox.replaceChildren();
  alertBox.replaceChildren(h('div', { class: 'alert', role: 'alert' }, h('div', {}, h('b', {}, t('hold_title')),
    h('p', {}, reason(state.hold, state.hold === 'canary_failed' ? state.settings.canary_query : '…'))),
    h('div', { class: 'row' }, about && here !== 'accounts' && h('a', { class: 'button main', href: '#/accounts' }, t('hold_accounts')),
      h('button', { class: about ? null : 'main', onclick: e => app.attempt(async () => { await api('/queue/release', 'POST'); await refresh(); }, e.target) }, t('hold_release')))));
}

async function refresh() {
  state = await api('/state');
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

window.addEventListener('hashchange', () => { draw(); window.scrollTo(0, 0); main.focus({ preventScroll: true }); });
let held = null;
setInterval(async () => {
  try {
    await refresh();
    if (held !== null && !held && state.hold) toast(t('hold_title'), true);
    held = state.hold;
  } catch { /* the next user action explains it */ }
}, 4000);
draw();
