// Small helpers. Text always enters the page as text nodes, never as HTML.
export function h(tag, props = {}, ...children) {
  const svg = ['svg', 'path', 'g', 'circle', 'title', 'rect', 'text', 'defs', 'marker'].includes(tag);
  const el = svg ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith('on')) el.addEventListener(key.slice(2), value);
    else if (key === 'value' || key === 'checked') el[key] = value;
    else el.setAttribute(key, value === true ? '' : value);
  }
  el.append(...children.flat(Infinity).filter(x => x !== null && x !== undefined && x !== false).map(x => x instanceof Node ? x : String(x)));
  return el;
}

// Which environment this tab is in. It is in the address, so each tab can be in a different one.
export let here = Number(new URLSearchParams(location.search).get('env') || localStorage.getItem('env')) || 0;
let settled = false;
/** Checks the environment against the ones that exist, and writes it down. */
export function settle(ids) {
  if (!ids.includes(here)) {
    if (settled) return location.replace(`/?env=${ids[0]}#/jobs`);  // it was deleted while this tab was open
    here = ids[0];
  }
  if (settled) return;
  settled = true;
  localStorage.setItem('env', here);
  if (new URLSearchParams(location.search).get('env') !== String(here)) history.replaceState(null, '', `/?env=${here}${location.hash}`);
}
const SHARED = /^\/(state|settings|accounts|environments|queue|llm)\b/;
/** The address of something in the API. What is not shared belongs to the environment of this tab. */
export const at = path => '/api' + (SHARED.test(path) ? '' : `/environments/${here}`) + path;

export async function api(path, method = 'GET', body) {
  const raw = body instanceof Blob;
  const response = await fetch(at(path), {
    method, headers: { 'x-panopticus': '1', ...(body && !raw ? { 'content-type': 'application/json' } : {}) },
    body: body && !raw ? JSON.stringify(body) : body,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(data.code || 'unknown'), { code: data.code || 'unknown', detail: data.detail });
  return data;
}

let timer;
export function toast(text, bad = false) {
  const el = document.getElementById('toast');
  el.textContent = text;
  el.className = bad ? 'show bad' : 'show';
  clearTimeout(timer);
  timer = setTimeout(() => { el.className = ''; }, bad ? 9000 : 3500);
}

export const query = values => new URLSearchParams(Object.entries(values).filter(([, v]) => v !== '' && v !== false && v != null)).toString();
