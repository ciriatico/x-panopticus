import { h } from './dom.js';
import { locale, n, t } from './i18n.js';

// The floor plan of a panopticon: twelve cells around a tower. The gaps between the four groups of cells form the X.
const CELLS = [
  'M26.26 12.82A58 58 0 0 1 43.64 4.35L51.41 33.35A28 28 0 0 0 48.09 34.66Z',
  'M46.35 3.63A58 58 0 0 1 73.65 3.63L65.89 32.63A28 28 0 0 0 54.11 32.63Z',
  'M76.36 4.35A58 58 0 0 1 93.74 12.82L71.91 34.66A28 28 0 0 0 68.59 33.35Z',
  'M107.18 26.26A58 58 0 0 1 115.65 43.64L86.65 51.41A28 28 0 0 0 85.34 48.09Z',
  'M116.37 46.35A58 58 0 0 1 116.37 73.65L87.37 65.89A28 28 0 0 0 87.37 54.11Z',
  'M115.65 76.36A58 58 0 0 1 107.18 93.74L85.34 71.91A28 28 0 0 0 86.65 68.59Z',
  'M93.74 107.18A58 58 0 0 1 76.36 115.65L68.59 86.65A28 28 0 0 0 71.91 85.34Z',
  'M73.65 116.37A58 58 0 0 1 46.35 116.37L54.11 87.37A28 28 0 0 0 65.89 87.37Z',
  'M43.64 115.65A58 58 0 0 1 26.26 107.18L48.09 85.34A28 28 0 0 0 51.41 86.65Z',
  'M12.82 93.74A58 58 0 0 1 4.35 76.36L33.35 68.59A28 28 0 0 0 34.66 71.91Z',
  'M3.63 73.65A58 58 0 0 1 3.63 46.35L32.63 54.11A28 28 0 0 0 32.63 65.89Z',
  'M4.35 43.64A58 58 0 0 1 12.82 26.26L34.66 48.09A28 28 0 0 0 33.35 51.41Z',
];
const SMALL = 'M106.28 25.04A58 58 0 0 1 115.32 42.59L86.29 50.37A28 28 0 0 0 84.63 46.68ZM116.62 47.42A58 58 0 0 1 116.62 72.58L87.58 64.80A28 28 0 0 0 87.58 55.20ZM115.32 77.41A58 58 0 0 1 106.28 94.96L84.63 73.32A28 28 0 0 0 86.29 69.63ZM94.96 106.28A58 58 0 0 1 77.41 115.32L69.63 86.29A28 28 0 0 0 73.32 84.63ZM72.58 116.62A58 58 0 0 1 47.42 116.62L55.20 87.58A28 28 0 0 0 64.80 87.58ZM42.59 115.32A58 58 0 0 1 25.04 106.28L46.68 84.63A28 28 0 0 0 50.37 86.29ZM13.72 94.96A58 58 0 0 1 4.68 77.41L33.71 69.63A28 28 0 0 0 35.37 73.32ZM3.38 72.58A58 58 0 0 1 3.38 47.42L32.42 55.20A28 28 0 0 0 32.42 64.80ZM4.68 42.59A58 58 0 0 1 13.72 25.04L35.37 46.68A28 28 0 0 0 33.71 50.37ZM25.04 13.72A58 58 0 0 1 42.59 4.68L50.37 33.71A28 28 0 0 0 46.68 35.37ZM47.42 3.38A58 58 0 0 1 72.58 3.38L64.80 32.42A28 28 0 0 0 55.20 32.42ZM77.41 4.68A58 58 0 0 1 94.96 13.72L73.32 35.37A28 28 0 0 0 69.63 33.71Z';

/** The symbol, in the version drawn for small sizes. */
export const symbol = () => h('svg', { class: 'symbol', viewBox: '0 0 120 120', 'aria-hidden': 'true' }, h('path', { d: SMALL }), h('circle', { cx: 60, cy: 60, r: 15 }));

/** One of `count` cells, starting at the top left like the twelve above. Counts that divide into four keep the X. */
function cell(i, count) {
  if (count === 12) return CELLS[i];
  const x = count % 4 === 0, edge = k => (k / count) * 2 * Math.PI - Math.PI / 4;
  const half = k => x && k % (count / 4) === 0 ? 9.5 : 1.4;
  const at = (angle, r) => `${(60 + r * Math.sin(angle)).toFixed(2)} ${(60 - r * Math.cos(angle)).toFixed(2)}`;
  const from = r => edge(i) + Math.asin(half(i) / r), to = r => edge(i + 1) - Math.asin(half(i + 1) / r);
  const large = to(58) - from(58) > Math.PI ? 1 : 0;
  return `M${at(from(58), 58)}A58 58 0 ${large} 1 ${at(to(58), 58)}L${at(to(28), 28)}A28 28 0 ${large} 0 ${at(from(28), 28)}Z`;
}

const WINDOW = /since:(\d{4})-(\d\d)-(\d\d) until:(\d{4})-(\d\d)-(\d\d)/;
const OPEN = ['pending', 'running'];
/** Paused for a reason that needs a person, as opposed to a pause they asked for. */
export const halted = x => x.status === 'paused' && !['user', 'restart', 'budget'].includes(x.reason);

/** The periods of a collection, at most twelve, or null when it has none (or too many) to go around the tower. */
export function periods(job) {
  const dated = job.step_list.map(step => ({ step, m: step.label.match(WINDOW) }));
  if (!dated.length || dated.some(x => !x.m)) return null;
  const day = (m, i) => new Date(Date.UTC(m[i], m[i + 1] - 1, m[i + 2]));
  const ways = [m => m[0], m => `${m[1]} ${Math.floor((m[2] - 1) / 3)}`, m => m[1]];
  const found = ways.map((key, way) => ({ way, groups: [...Map.groupBy(dated, x => key(x.m)).values()] })).find(x => x.groups.length <= 12);
  if (!found || found.groups.length < 2) return null;
  const groups = found.groups.sort((a, b) => day(a[0].m, 1) - day(b[0].m, 1)), first = groups.map(x => x[0].m);
  const distinct = key => new Set(first.map(key)).size === first.length;
  const long = first.some(m => day(m, 4) - day(m, 1) > 31 * 864e5), oneYear = new Set(first.map(m => m[1])).size === 1;
  const word = (m, options) => { const x = day(m, 1).toLocaleDateString(locale(), { timeZone: 'UTC', ...options }).replaceAll('.', ''); return x[0].toUpperCase() + x.slice(1); };
  const months = found.way === 0 && !long && distinct(m => m[1] + m[2]), years = found.way === 2 || (found.way === 0 && long && distinct(m => m[1]));
  const year = oneYear ? {} : { year: '2-digit' };
  const name = (m, style) => years ? m[1] : found.way === 1 ? t('quarter', Math.floor((m[2] - 1) / 3) + 1, oneYear ? '' : style === 'long' ? m[1] : m[1].slice(2)).trim()
    : months ? word(m, { month: style, ...(oneYear ? {} : { year: style === 'long' ? 'numeric' : '2-digit' }) }) : word(m, { day: 'numeric', month: 'short', ...year });
  const current = ['running', 'paused'].includes(job.status) ? job.step_list.find(x => x.state === 'running') || job.step_list.find(x => OPEN.includes(x.state)) : null;
  return groups.map(x => {
    const steps = x.map(v => v.step), m = x[0].m;
    return { ...look(steps, job, current), idx: steps[0].idx, short: name(m, 'short').toLowerCase(), long: name(m, 'long'), month: months && oneYear ? m[2] - 1 : null };
  });
}

function look(steps, job, current) {
  const total = steps.reduce((sum, x) => sum + x.found, 0), open = steps.filter(x => OPEN.includes(x.state)).length;
  if (open) {
    if (steps.includes(current)) return job.status === 'running' ? { state: 'running', note: t('now_n', n(total)) } : halted(job) ? { state: 'check', note: t('st_check') } : { state: 'paused', note: t('paused_n', n(total)) };
    return { state: 'pending', note: open < steps.length ? t('steps_done', steps.length - open, steps.length) : t('st_pending') };
  }
  if (total) return { state: 'done', note: n(total) };
  const odd = steps.find(x => ['unverified', 'not_found', 'protected'].includes(x.state));
  return odd ? { state: 'check', note: t('st_' + odd.state) } : { state: 'empty', note: t('st_empty') };
}

/** The progress chart: a cell per period, clockwise. Months of one year keep their place in the calendar. */
export function rotunda(job, parts, onpick) {
  const calendar = parts.every(x => x.month !== null), count = calendar ? 12 : parts.length, pad = parts.some(x => x.short.length > 5) ? 22 : 14;
  const slots = Array.from({ length: count }, (_, i) => calendar ? parts.find(x => x.month === i) : parts[i]);
  const percent = `${Math.floor(100 * job.finished / (job.steps || 1))}%`, tower = job.status === 'running' ? 'running' : halted(job) ? 'check' : job.finished ? 'done' : 'pending';
  return h('svg', { class: 'rotunda', viewBox: `${-pad} ${-pad} ${120 + 2 * pad} ${120 + 2 * pad}`, role: 'img', 'aria-label': `${t('ring_label')}: ${percent}` },
    slots.map((x, i) => {
      const middle = ((i + .5) / count) * 2 * Math.PI - Math.PI / 4;
      return [h('path', { class: `cell ${x ? x.state : 'outside'}`, d: cell(i, count), onclick: x && onpick ? () => onpick(x.idx) : null }, x && h('title', {}, `${x.long}: ${x.note}`)),
        x && h('text', { x: (60 + 66 * Math.sin(middle)).toFixed(1), y: (62 - 66 * Math.cos(middle)).toFixed(1), 'text-anchor': 'middle' }, x.short)];
    }), h('circle', { class: `tower ${tower}`, cx: 60, cy: 60, r: 21 }), h('text', { class: `percent ${tower}`, x: 60, y: 65, 'text-anchor': 'middle' }, percent));
}

/** For lists: the twelve cells fill up as the collection advances. */
export function small(job) {
  const share = job.steps ? job.finished / job.steps : 0, full = Math.floor(share * 12);
  const now = job.status === 'running' ? 'running' : halted(job) ? 'check' : null;
  return h('svg', { class: 'rotunda', viewBox: '-1 -1 122 122', role: 'img', 'aria-label': t('steps_done', n(job.finished), n(job.steps)) },
    CELLS.map((d, i) => h('path', { d, class: `cell ${i < full ? 'done' : i === full && now ? now : 'pending'}` })), h('circle', { class: `tower ${now || (full ? 'done' : 'pending')}`, cx: 60, cy: 60, r: 14 }));
}
