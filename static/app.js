'use strict';
const $ = (id) => document.getElementById(id), DAY = 864e5;
const int = d3.format(','), day = d3.utcFormat('%-d %b'), full = d3.utcFormat('%-d %b %Y'), parse = d3.utcParse('%Y-%m-%d');
const compact = (v) => Math.abs(v) >= 10000 ? d3.format('.3~s')(v).replace('k', 'K').replace('G', 'B') : d3.format(',.0f')(v).replace('−', '-');
const pct = (v) => v == null ? '—' : d3.format('+.1%')(v).replace('−', '-');
const num = (v) => v == null ? '—' : int(v).replace('−', '-');
const color = (p) => p === 'YouTube' ? 'var(--yt)' : 'var(--fb)';
// The online copy is a web page anyone can fetch, so its numbers are encrypted and opened here with the password.
const ONLINE = document.documentElement.dataset.online === '1';
let S = null;

const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const say = (text, kind) => { $('message').textContent = text; $('message').className = 'note ' + (kind || ''); $('message').hidden = !text; };
async function post(path, body) {
  const r = await fetch(path, {method: 'POST', headers: {'X-Dashboard': '1', 'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || 'That did not work.');
  return j;
}

function compute() {
  const n = +$('days').value, platform = $('platform').value, only = $('account').value;
  const accounts = S.accounts.filter((a) => (!platform || a.platform === platform) && (!only || a.id === only));
  const by = new Map(accounts.map((a) => [a.id, {...a, last: '', rows: []}]));
  for (const r of S.daily) { const a = by.get(r.account_id); if (a) { a.rows.push(r); if (r.date > a.last) a.last = r.date; } }
  // YouTube is a few days behind Facebook. End on the last day that all of them have,
  // leaving out any account that stopped updating more than a week ago.
  const lasts = [...by.values()].map((a) => a.last).filter(Boolean).map(Date.parse), newest = Math.max(...lasts);
  const end = lasts.length ? Math.min(...lasts.filter((t) => newest - t <= 7 * DAY)) : null;
  const age = (d) => (end - Date.parse(d)) / DAY;
  const total = (rows, key, from, to) => { let s = 0, any = false; for (const r of rows) { const g = age(r.date); if (g >= from && g < to && r[key] != null) { s += r[key]; any = true; } } return any ? s : null; };
  const covers = (a) => a.rows.some((r) => age(r.date) >= 2 * n - 1);
  const list = [...by.values()], comparable = list.filter((a) => a.rows.length).every(covers);
  const change = (now, before) => before > 0 && now != null ? now / before - 1 : null;
  const all = list.flatMap((a) => a.rows);
  const kpis = [['Views', 'views'], ['Net new followers', 'new_followers'], ['Engagements', 'engagements'], ['Watch hours, YouTube only', 'watch_hours']]
    .map(([label, k]) => { const value = total(all, k, 0, n); return {label, value, change: comparable ? change(value, total(all, k, n, 2 * n)) : null}; });
  const trend = d3.rollups(list.flatMap((a) => a.rows.filter((r) => age(r.date) >= 0 && age(r.date) < n && r.views != null).map((r) => ({...r, platform: a.platform}))),
    (v) => ({d: parse(v[0].date), YouTube: null, Facebook: null, ...Object.fromEntries(d3.rollup(v, (q) => d3.sum(q, (r) => r.views), (r) => r.platform))}), (r) => r.date)
    .map((x) => x[1]).sort((a, b) => a.d - b.d);
  const table = list.map((a) => { const views = total(a.rows, 'views', 0, n), eng = total(a.rows, 'engagements', 0, n);
    return {...a, views, gained: total(a.rows, 'new_followers', 0, n), change: covers(a) ? change(views, total(a.rows, 'views', n, 2 * n)) : null, rate: views && eng != null ? eng / views : null}; })
    .sort((a, b) => (b.views || 0) - (a.views || 0));
  const posts = S.posts.filter((p) => by.has(p.account_id) && end != null && age(p.published) < n).sort((a, b) => (b.views ?? -1) - (a.views ?? -1)).slice(0, 10).map((p) => ({...p, account: by.get(p.account_id).name}));
  return {end, kpis, trend, table, posts};
}

const tipOf = (box) => d3.select(box).append('div').attr('class', 'tip').style('display', 'none');
const show = (box, tip, lines, x, y) => { tip.style('display', null).selectAll('div').data(lines).join('div').text((t) => t);
  const w = tip.node().offsetWidth, h = tip.node().offsetHeight;
  tip.style('left', Math.max(0, Math.min(box.clientWidth - w, x > box.clientWidth / 2 ? x - w - 12 : x + 12)) + 'px').style('top', Math.max(0, Math.min(box.clientHeight - h, y)) + 'px'); };

function drawTrend(data) {
  const box = $('trend'); box.replaceChildren();
  if (!data.length) return box.append(el('p', 'No daily views yet for this choice.', 'sub'));
  const keys = ['YouTube', 'Facebook'].filter((k) => data.some((r) => r[k] != null)), W = box.clientWidth, H = 260, m = {t: 10, r: 14, b: 26, l: 46};
  const x = d3.scaleUtc(d3.extent(data, (r) => r.d), [m.l, W - m.r]), y = d3.scaleLinear([0, d3.max(data, (r) => d3.max(keys, (k) => r[k])) || 1], [H - m.b, m.t]).nice(5);
  const svg = d3.select(box).append('svg').attr('width', W).attr('height', H).attr('role', 'img').attr('aria-label', 'Line chart of daily views for ' + keys.join(' and '));
  for (const t of y.ticks(5)) { svg.append('line').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y(t)).attr('y2', y(t)).style('stroke', 'var(--grid)'); if (Number.isInteger(t)) svg.append('text').attr('x', m.l - 8).attr('y', y(t)).attr('dy', '.32em').attr('text-anchor', 'end').text(compact(t)); }
  const n = Math.min(data.length, Math.max(2, Math.floor(W / 95)));
  d3.range(n).map((i) => data[Math.round(i * (data.length - 1) / Math.max(1, n - 1))]).forEach((r, i) => svg.append('text').attr('x', x(r.d)).attr('y', H - 6).attr('text-anchor', i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle').text(day(r.d)));
  for (const k of keys) svg.append('path').attr('fill', 'none').attr('stroke-width', 2).attr('stroke-linejoin', 'round').style('stroke', color(k)).attr('d', d3.line().defined((r) => r[k] != null).x((r) => x(r.d)).y((r) => y(r[k]))(data));
  const cross = svg.append('g').style('display', 'none'); cross.append('line').attr('y1', m.t).attr('y2', H - m.b).style('stroke', 'var(--mute)');
  const dots = keys.map((k) => cross.append('circle').attr('r', 4).attr('stroke-width', 2).style('stroke', 'var(--panel)').style('fill', color(k))), tip = tipOf(box);
  svg.append('rect').attr('width', W).attr('height', H).attr('fill', 'transparent');
  svg.on('pointermove', (ev) => { const r = data[d3.bisector((q) => q.d).center(data, x.invert(d3.pointer(ev, svg.node())[0]))], px = x(r.d);
    cross.style('display', null).select('line').attr('x1', px).attr('x2', px);
    dots.forEach((c, i) => c.style('display', r[keys[i]] == null ? 'none' : null).attr('cx', px).attr('cy', y(r[keys[i]] || 0)));
    show(box, tip, [day(r.d), ...keys.map((k) => k + ': ' + num(r[k]))], px, m.t); }).on('pointerleave', () => { cross.style('display', 'none'); tip.style('display', 'none'); });
}
function drawBars(rows) {
  const box = $('bars'); box.replaceChildren(); const data = rows.filter((r) => r.views != null);
  if (!data.length) return box.append(el('p', 'No views yet for this choice.', 'sub'));
  const W = box.clientWidth, step = 44, x = d3.scaleLinear([0, d3.max(data, (r) => r.views) || 1], [0, W - 64]);
  const svg = d3.select(box).append('svg').attr('width', W).attr('height', data.length * step).attr('role', 'img').attr('aria-label', 'Bar chart of views by channel and page'), tip = tipOf(box);
  const g = svg.selectAll('g').data(data).join('g').attr('transform', (r, i) => `translate(0,${i * step})`), w = (r) => Math.max(5, x(r.views));
  g.append('rect').attr('width', W).attr('height', step).attr('fill', 'transparent');
  g.append('text').attr('y', 13).text((r) => r.name.length > 48 ? r.name.slice(0, 47) + '…' : r.name);
  g.append('path').attr('d', (r) => `M0,19H${w(r) - 4}a4,4 0 0 1 4,4V29a4,4 0 0 1 -4,4H0Z`).style('fill', (r) => color(r.platform));
  g.append('text').attr('x', (r) => w(r) + 8).attr('y', 26).attr('dy', '.32em').text((r) => compact(r.views));
  g.on('pointermove', (ev, r) => { const [a, b] = d3.pointer(ev, svg.node()); show(box, tip, [r.name, int(r.views) + ' views', pct(r.change) + ' vs previous period'], a, b); }).on('pointerleave', () => tip.style('display', 'none'));
}
const dir = (v) => v > 0 ? 'up' : v < 0 ? 'down' : '';
function fill(id, rows, empty, cols) { const b = $(id); b.replaceChildren(...rows); if (!rows.length) { const tr = el('tr'), td = el('td', empty, 'l'); td.colSpan = cols; tr.append(td); b.append(tr); } }

function render() {
  if (!S) return;
  $('sample').hidden = !S.sample;
  const sel = $('account'), keep = sel.value, p = $('platform').value;
  sel.replaceChildren(new Option('All channels and pages', ''), ...S.accounts.filter((a) => !p || a.platform === p).map((a) => new Option(a.name, a.id)));
  sel.value = [...sel.options].some((o) => o.value === keep) ? keep : '';
  const c = compute();
  $('fresh').textContent = S.syncing ? 'Updating your numbers…' : (c.end ? 'Numbers up to ' + full(new Date(c.end)) + '. ' : '') + (S.last_sync ? 'Last updated ' + new Date(S.last_sync).toLocaleString() + '.' : '');
  $('sync').disabled = S.syncing || S.sample;
  $('kpis').replaceChildren(...c.kpis.map((k) => { const d = el('div', null, 'card'), s = el('span', null, 'sub'); s.append(el('span', pct(k.change), dir(k.change)), ' vs previous period'); d.append(el('span', k.label, 'sub'), el('span', k.value == null ? '—' : compact(k.value), 'big'), s); return d; }));
  if (!$('numbers').hidden) { drawTrend(c.trend); drawBars(c.table); }
  fill('accountRows', c.table.map((r) => { const tr = el('tr'); tr.append(el('td', r.name, 'l'), el('td', num(r.followers)), el('td', r.gained == null ? '—' : (r.gained > 0 ? '+' : '') + num(r.gained)), el('td', num(r.views)), el('td', pct(r.change), dir(r.change)), el('td', r.rate == null ? '—' : d3.format('.1%')(r.rate))); return tr; }), 'Nothing for this choice.', 6);
  fill('postRows', c.posts.map((r) => { const tr = el('tr'), td = el('td', null, 'l post'); td.title = r.title;
    if (/^https:\/\//.test(r.url)) { const a = el('a', r.title); a.href = r.url; a.target = '_blank'; a.rel = 'noopener'; td.append(a); } else td.textContent = r.title;
    tr.append(td, el('td', r.account, 'l'), el('td', full(parse(r.published)), 'l'), el('td', num(r.views)), el('td', num(r.engagements))); return tr; }), 'Nothing was published in this period.', 5);

  const real = S.sample ? [] : S.accounts;
  $('connected').replaceChildren(...real.map((a) => { const row = el('div', null, 'acc'), left = el('div'), b = el('button', 'Remove');
    left.append(el('h3', a.name), el('p', a.error ? (a.reconnect ? 'Please connect it again. ' : '') + a.error : a.platform + ' · ' + (a.synced ? 'working' : 'loading its numbers'), a.error ? 'sub down' : 'sub'));
    b.onclick = async () => { if (b.dataset.sure) { try { await post('/api/remove', {id: a.id}); await load(); } catch (e) { say(e.message, 'bad'); } } else { b.dataset.sure = 1; b.textContent = 'Remove it and its history?'; } };
    row.append(left); if (!ONLINE) row.append(b); return row; }));
  if (!real.length) $('connected').append(el('p', 'Nothing is connected yet.', 'sub'));
  $('ytLogin').disabled = !S.google_ready; if (!S.google_ready) $('googleSetup').open = true;
  const f = $('facebookForm').elements; f.app_id.placeholder = S.facebook_app_id; f.app_secret.placeholder = S.facebook_app_id ? 'Saved' : '';
}
let timer = null, password = '';
const bytes = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
async function unlock(word) {
  const r = await fetch('data.json', {cache: 'no-store'});
  if (!r.ok) throw new Error('The numbers could not be loaded. Please try again.');
  const box = await r.json(), raw = await crypto.subtle.importKey('raw', new TextEncoder().encode(word), 'PBKDF2', false, ['deriveKey']);
  const key = await crypto.subtle.deriveKey({name: 'PBKDF2', hash: 'SHA-256', salt: bytes(box.salt), iterations: box.iterations}, raw, {name: 'AES-GCM', length: 256}, false, ['decrypt']);
  let text;
  try { text = await crypto.subtle.decrypt({name: 'AES-GCM', iv: bytes(box.iv)}, key, bytes(box.data)); } catch { throw new Error('That password is not right.'); }
  return JSON.parse(new TextDecoder().decode(text));
}
async function load() {
  if (ONLINE) { if (!password) return; S = await unlock(password); } else try { S = await (await fetch('/api/state')).json(); } catch { return say('The dashboard is not running. Open start.bat again.', 'bad'); }
  // A channel and a page can share a name, so say which is which.
  const names = S.accounts.map((x) => x.name);
  S.accounts.forEach((x) => { if (names.filter((n) => n === x.name).length > 1) x.name += ' (' + x.platform + ')'; });
  render(); clearTimeout(timer); if (S.syncing) timer = setTimeout(watch, 2000);
}
async function watch() { try { const s = await (await fetch('/api/status')).json(); if (s.syncing) timer = setTimeout(watch, 2000); else load(); } catch { load(); } }
function tab(name) { for (const t of ['numbers', 'accounts']) { $(t).hidden = t !== name; $('tab-' + t).setAttribute('aria-pressed', t === name); } render(); }

$('tab-numbers').onclick = () => tab('numbers'); $('tab-accounts').onclick = () => tab('accounts');
for (const id of ['days', 'platform', 'account']) $(id).onchange = render;
$('sync').onclick = async () => { try { await post('/api/sync'); S.syncing = true; render(); timer = setTimeout(watch, 1500); } catch (e) { say(e.message, 'bad'); } };
$('ytLogin').onclick = async () => { try { location.href = (await post('/api/youtube/login')).url; } catch (e) { say(e.message, 'bad'); } };
$('googleForm').onsubmit = async (ev) => { ev.preventDefault(); const f = ev.target; try { await post('/api/google', Object.fromEntries(new FormData(f))); f.reset(); say('Saved. Now press Connect a YouTube channel.', 'good'); await load(); } catch (e) { say(e.message, 'bad'); } };
$('facebookForm').onsubmit = async (ev) => { ev.preventDefault(); const f = ev.target, b = f.querySelector('button'); b.disabled = true; try { const r = await post('/api/facebook', Object.fromEntries(new FormData(f))); f.reset(); say('Connected ' + r.pages.join(', ') + '.', 'good'); await load(); } catch (e) { say(e.message, 'bad'); } b.disabled = false; };
let wide = 0; new ResizeObserver(() => { const w = document.body.clientWidth; if (w !== wide) { wide = w; render(); } }).observe(document.body);
const q = new URLSearchParams(location.search); if (q.get('ok')) say(q.get('ok') + '.', 'good'); if (q.get('error')) say(q.get('error'), 'bad');
if (location.hash === '#accounts') tab('accounts'); history.replaceState(null, '', location.pathname);
if (ONLINE) {
  $('page').hidden = true; $('lock').hidden = false;
  $('lock').onsubmit = async (ev) => { ev.preventDefault(); const f = ev.target, b = f.querySelector('button'); b.disabled = true; $('lockNote').textContent = 'Opening…';
    try { password = f.elements.password.value; f.hidden = true; $('page').hidden = false; await load(); f.reset(); $('lockNote').textContent = ''; }
    catch (e) { password = ''; f.hidden = false; $('page').hidden = true; $('lockNote').textContent = e.message; } b.disabled = false; };
}
load(); setInterval(() => { if (S && !S.syncing) load().catch(() => {}); }, 600000);
