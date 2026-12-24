import { api, h, here, toast } from './dom.js';
import { n, t } from './i18n.js';
import { size } from './view_files.js';

export const called = environment => environment?.name || t('env_first');
const open = id => location.assign(`/?env=${id}#/jobs`);

/** Every environment, and how much is in each. */
export async function view(root, { app }) {
  const all = await api('/environments');
  const again = async () => { await app.refresh(); await view(root, { app }); };

  /** Name and description, for a new environment or for one that exists. */
  const form = x => {
    const name = h('input', { value: x ? called(x) : '', required: true, maxlength: 100 }), description = h('textarea', { value: x?.description || '', rows: 5, maxlength: 2000, placeholder: t('env_about_ph') });
    const box = h('dialog', { 'aria-label': t(x ? 'env_edit' : 'env_new'), onclose: () => box.remove() }, h('form', { class: 'stack', onsubmit: e => {
      e.preventDefault();
      const values = { name: name.value, description: description.value };
      app.attempt(async () => {
        if (!x) return open((await api('/environments', 'POST', values)).id);
        await api(`/environments/${x.id}`, 'PATCH', values);
        box.close();
        await again();
      }, box.querySelector('.main'));
    } }, h('h2', {}, t(x ? 'env_edit' : 'env_new')), h('label', {}, t('env_ask'), name), h('label', {}, t('env_about'), description),
    h('div', { class: 'row' }, h('button', { class: 'main', type: 'submit' }, t(x ? 'save' : 'env_create')), h('button', { type: 'button', onclick: () => box.close() }, t('cancel')))));
    root.append(box);
    box.showModal();
  };
  const remove = (x, button) => {
    const typed = prompt(t('sure_env', called(x), n(x.jobs), n(x.posts)));
    if (typed === null) return;
    if (typed.trim() !== called(x)) return toast(t('env_not_typed'), true);
    app.attempt(async () => { await api(`/environments/${x.id}`, 'DELETE'); await again(); toast(t('env_deleted', called(x))); }, button);
  };

  root.replaceChildren(h('div', { class: 'stack' }, h('div', { class: 'head' },
    h('div', {}, h('h1', {}, t('env_title')), h('p', { class: 'soft' }, t('env_intro'))), h('button', { class: 'main', onclick: () => form() }, t('env_new'))),
  h('section', { class: 'sheet' }, h('div', { class: 'scroll-x' }, h('table', { class: 'environments' },
    h('thead', {}, h('tr', {}, h('th', {}, t('environment')), h('th', { class: 'num' }, t('env_jobs')), h('th', { class: 'num' }, t('env_posts')), h('th', { class: 'file' }, t('env_file')), h('th', {}, h('span', { class: 'unseen' }, t('env_actions'))))),
    h('tbody', {}, all.map(x => h('tr', {}, h('td', {}, h('a', { href: `/?env=${x.id}#/jobs` }, called(x)), x.description && h('p', { class: 'about' }, x.description), x.id === here && h('div', { class: 'soft small' }, t('env_here'))),
      h('td', { class: 'num' }, n(x.jobs)), h('td', { class: 'num' }, n(x.posts)), h('td', { class: 'file' }, h('code', {}, x.file), h('div', { class: 'soft small' }, size(x.bytes))),
      h('td', {}, h('div', { class: 'row small' }, h('button', { class: 'link', onclick: () => form(x) }, t('edit')), all.length > 1 && h('button', { class: 'link', onclick: e => remove(x, e.target) }, t('remove')))))))))),
  h('p', { class: 'soft small' }, t('env_shared'))));
}
