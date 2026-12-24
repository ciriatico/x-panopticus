import { api, h, toast } from './dom.js';
import { help as helpText, language, moment, n, setLanguage, t } from './i18n.js';

const LOOK = { in_use: 'running', ready: 'empty', limited: 'pending', down: 'check' };

export async function view(root, { app }) {
  let last = '';
  const list = h('div', { class: 'sheet lines' }), title = h('h2', {}, t('acc_add'));
  const input = (key, props = {}) => h('input', { name: key, required: true, autocomplete: 'off', spellcheck: 'false', ...props });
  const user = input('username', { maxlength: 60 }), token = input('auth_token', { type: 'password', class: 'mono' }), ct0 = input('ct0', { type: 'password', class: 'mono' });

  function draw(force) {
    const accounts = app.state.accounts, key = JSON.stringify(accounts);
    if (!force && (key === last || list.contains(document.activeElement))) return;
    last = key;
    const after = async () => { await app.refresh(); draw(true); };
    list.replaceChildren(...accounts.map(x => {
      const act = action => e => app.attempt(async () => { try { await action(); } finally { await after(); } }, e.target);
      const path = `/accounts/${encodeURIComponent(x.username)}`;
      return h('article', { class: `account ${x.status}` }, h('span', { class: `square ${LOOK[x.status]}`, 'aria-hidden': 'true' }),
        h('div', {}, h('h2', {}, `@${x.username}`),
          x.status === 'down' && h('p', { class: 'small' }, x.down_at ? t('down_since', moment(x.down_at), x.down_reason || t('down_generic')) : t('r_no_session')),
          x.status === 'limited' && h('p', { class: 'small' }, t('limited_until', moment(x.limited_until))),
          h('p', { class: 'soft small' }, `${t('acc_total', n(x.requests_today), n(x.requests_total))}. ${t('acc_added', moment(x.added_at))}, ${x.last_used_at ? t('acc_last', moment(x.last_used_at)) : t('acc_never')}.`)),
        h('div', { class: 'row' }, h('span', { class: `tag ${x.status}` }, x.in_use && x.status !== 'in_use' ? `${t('a_in_use')}, ${t('a_' + x.status).toLowerCase()}` : t('a_' + x.status)), !x.in_use && x.status !== 'down' && h('button', { onclick: act(() => api(`${path}/use`, 'POST')) }, t('use')),
          h('button', { onclick: act(async () => { const r = await api(`${path}/test`, 'POST'); toast(t(r.ok ? 'test_ok' : 'test_bad', x.username), !r.ok); }) }, t('test')),
          h('button', { onclick: () => { user.value = x.username; title.textContent = t('acc_renew', x.username); token.focus(); } }, t('renew')),
          h('button', { onclick: e => confirm(t('sure_acc', x.username)) && act(() => api(path, 'DELETE'))(e) }, t('remove'))),
        h('input', { class: 'note', value: x.note, 'aria-label': t('acc_note'), placeholder: t('acc_note'), maxlength: 1000, onchange: e => app.attempt(async () => { await api(path, 'PATCH', { note: e.target.value }); toast(t('saved')); }) }));
    }), ...(accounts.length ? [] : [h('p', { class: 'soft empty' }, t('acc_empty'))]));
  }

  const form = h('form', { class: 'sheet stack', autocomplete: 'off', onsubmit: e => {
    e.preventDefault();
    app.attempt(async () => {
      await api('/accounts', 'POST', { username: user.value, auth_token: token.value, ct0: ct0.value });
      form.reset();
      title.textContent = t('acc_add');
      toast(t('saved'));
      await app.refresh();
      draw(true);
    }, form.querySelector('button'));
  } }, title, h('p', { class: 'small' }, t('acc_warn')), h('div', { class: 'fields' }, h('label', { class: 'wide' }, t('acc_user'), user), h('label', {}, 'auth_token', token), h('label', {}, 'ct0', ct0)),
  h('div', { class: 'row' }, h('button', { class: 'main', type: 'submit' }, t('acc_save')), h('a', { href: '#/help' }, t('how'))));

  root.replaceChildren(h('div', { class: 'stack' }, h('div', { class: 'head' }, h('div', {}, h('h1', {}, t('acc_title')), h('p', { class: 'soft' }, t('acc_intro')))), h('div', { class: 'halves' }, list, form)));
  draw(true);
  const timer = setInterval(() => draw(false), 2000);
  return () => clearInterval(timer);
}

export async function settings(root, { app }) {
  const values = { ...app.state.settings };
  const field = key => {
    const check = typeof values[key] === 'boolean', text = key === 'canary_query';
    const input = h('input', { type: check ? 'checkbox' : text ? 'text' : 'number', min: 0, required: !check, ...(check ? { checked: values[key] } : { value: values[key] }), oninput: e => { values[key] = check ? e.target.checked : e.target.value; } });
    return h('label', {}, check ? h('span', { class: 'row' }, input, t('p_' + key)) : [t('p_' + key), input], h('small', {}, t(`p_${key}_h`)));
  };
  const theme = document.documentElement.dataset.theme || '';
  const pickTheme = value => {
    if (value) { document.documentElement.dataset.theme = value; localStorage.setItem('theme', value); } else { delete document.documentElement.dataset.theme; localStorage.removeItem('theme'); }
    settings(root, { app });
  };
  const looks = h('section', { class: 'sheet stack' }, h('h2', {}, t('set_looks')),
    h('fieldset', {}, h('legend', {}, t('theme')), h('div', { class: 'tabs' }, ['', 'light', 'dark'].map(x => h('button', { 'aria-pressed': String(x === theme), onclick: () => pickTheme(x) }, t('theme_' + (x || 'system')))))),
    h('label', {}, t('language'), h('select', { 'aria-label': t('language'), onchange: e => { setLanguage(e.target.value); app.redraw(); } }, [['en', 'English'], ['pt', 'Português (BR)']].map(([v, name]) => h('option', { value: v, selected: v === language }, name)))));
  root.replaceChildren(h('div', { class: 'head' }, h('h1', {}, t('set_title'))), h('div', { class: 'halves' }, h('form', { class: 'sheet stack', onsubmit: e => {
    e.preventDefault();
    app.attempt(async () => { await api('/settings', 'PUT', values); toast(t('saved')); app.refresh(); await settings(root, { app: { ...app, redraw: app.redraw, state: { settings: await api('/state').then(x => x.settings) } } }); });
  } }, h('div', {}, h('h2', {}, t('set_pace')), h('p', { class: 'soft small' }, t('set_intro'))), h('div', { class: 'fields' }, ['page_pause', 'query_pause', 'daily_warning', 'daily_cap', 'rate_limit_wait', 'canary_query', 'skip_done'].map(field)), h('div', {}, h('button', { class: 'main', type: 'submit' }, t('save')))), looks));
}

export async function help(root) {
  root.replaceChildren(h('div', { class: 'help' }, h('div', { class: 'head' }, h('h1', {}, t('help_title'))), helpText().map(([title, items, ordered]) => h('section', {}, h('h2', {}, title), h(ordered ? 'ol' : 'ul', {}, items.map(x => h('li', {}, x)))))));
}
