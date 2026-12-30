// Reads the laws from uaelegislation.gov.ae in a normal browser, one page at a time with pauses, and saves one file: uae_laws.json.gz
// Use:  open https://uaelegislation.gov.ae/ar/legislations/1541, press F12, open Console, paste all of this, press Enter, and leave the tab open.
//       Then:  python get/from_browser.py uae_laws.json.gz
// For each law it keeps every article, the earlier texts of amended articles, the amending decrees and the related laws.
// It stops by itself if the site refuses a page. Finished laws are kept in the browser, so pasting it again carries on where it stopped.
(async () => {
const IDS = [1541,1547,1559,1658,4011,1602,1609,1454,1529,1526,1540,2127,2131,1618,1176,2580,3912,1542,1532,1455,1071,3314,3284,1161,1160,3995,4000,3942,1972,4670];
const HEADING = /^(الكتاب|الباب|الفصل|الفرع|القسم|المبحث|المطلب)/;       // some laws list these in the index too
const PAUSE = 6000, sleep = ms => new Promise(r => setTimeout(r, ms));
const S = window.__law = {log: [], now: '', stopped: null, finished: false};
const open = () => new Promise((a, b) => { const q = indexedDB.open('uae_laws', 1); q.onupgradeneeded = () => q.result.createObjectStore('law'); q.onsuccess = () => a(q.result); q.onerror = () => b(q.error); });
const put = async (k, v) => { const d = await open(); await new Promise((a, b) => { const t = d.transaction('law', 'readwrite'); t.objectStore('law').put(v, k); t.oncomplete = a; t.onerror = () => b(t.error); }); d.close(); };
const all = async () => { const d = await open(); const v = await new Promise((a, b) => { const q = d.transaction('law').objectStore('law').getAll(); q.onsuccess = () => a(q.result); q.onerror = () => b(q.error); }); d.close(); return v; };
const clean = s => (s || '').replace(/[\u200c\u200e\u200f\u00ad]/g, '').replace(/[ \t\u00a0]+/g, ' ').trim(), key = s => clean(s).replace(/\s+/g, ' ');
const refused = r => { if (r.status === 403 || r.status === 429) throw new Error('STOP the site answered ' + r.status); return r; };
const parse = async url => new DOMParser().parseFromString(await refused(await fetch(url)).text(), 'text/html');
async function page(path) {                                   // the page runs in a frame, exactly as if you had opened it
  document.getElementById('lawf')?.remove(); const f = document.createElement('iframe'); f.id = 'lawf'; f.src = path;
  f.style.cssText = 'width:1200px;height:900px;position:absolute;left:0;top:0;opacity:0.01;pointer-events:none';
  await new Promise(r => { f.onload = r; document.body.append(f); setTimeout(r, 60000); }); await sleep(2500);
  const d = f.contentDocument; if (!d?.querySelector('main') || /blocked|just a moment|access denied/i.test(d.title)) throw new Error('STOP page not served: ' + path);
  return d;
}
function extract(d) {
  const main = d.querySelector('main'), labels = new Map(), items = [];
  for (const a of d.querySelectorAll('a[href*="#item"]')) { const m = a.getAttribute('href').match(/#item(\d+)/); if (m && !labels.has(m[1])) labels.set(m[1], key(a.textContent)); }
  const index = labels.size, first = [...labels.keys()].map(i => d.getElementById('item' + i)).find(Boolean);
  for (const el of main.querySelectorAll('h3,h4,[id^="item"]')) {
    const m = (el.id || '').match(/^item(\d+)$/);
    if (m && labels.has(m[1])) { const t = el.querySelector('.text_area');
      items.push({item: +m[1], label: labels.get(m[1]), body: t ? clean(t.innerText) : '', prev: el.querySelector('[data-src*="/previous"]')?.dataset.src || null, kind: 'article'}); labels.delete(m[1]);
    } else if (!el.closest('[id^="item"]')) { const h = key(el.innerText); if (HEADING.test(h)) items.push({item: null, label: h, body: '', prev: null, kind: 'part'}); }
  }
  for (const [i, l] of labels) items.push({item: +i, label: l, body: '', prev: null, kind: 'article'});
  let intro = '';                                             // an issuing decree's own articles sit here, not in the index
  if (first) { const r = d.createRange(); r.setStart(main, 0); r.setEndBefore(first); const x = d.createElement('div'); x.append(r.cloneContents());
    x.querySelectorAll('br').forEach(b => b.replaceWith('\n')); x.querySelectorAll('p,h1,h2,h3,h4,h5,div').forEach(p => p.append('\n')); intro = clean(x.textContent); }
  return {items, intro, index};
}
async function law(id) {
  const base = '/ar/legislations/' + id; let d = await page(base), last = -1, still = 0;
  const want = new Set([...d.querySelectorAll('a[href*="#item"]')].map(a => a.getAttribute('href').split('#item')[1])).size;
  while (still < 11) { const n = d.querySelectorAll('[id^="item"]').length; if (n >= want) break; still = n === last ? still + 1 : 0; last = n;
    d.querySelector('#loadMoreMaterialsBtn')?.click(); d.scrollingElement.scrollTop = 1e7; await sleep(1500); }
  await sleep(500);
  const o = {law_id: id, url: location.origin + base, title: clean(d.querySelector('main h2').innerText), at: new Date().toISOString(),
             facts: [...d.querySelectorAll('main h4')].slice(0, 6).map(h => key(h.parentElement.innerText)), ...extract(d), previous: {}, mods: []};
  for (const it of o.items.filter(x => x.prev)) { await sleep(2500); const x = await parse(it.prev); x.querySelectorAll('br').forEach(b => b.replaceWith('\n'));
    o.previous[it.item] = [...x.querySelectorAll('.item_')].map(e => ({head: key(e.querySelector('.head_')?.textContent), body: clean([...e.querySelectorAll('.body_ p')].map(p => p.textContent).join('\n') || e.querySelector('.body_')?.textContent)})); }
  await sleep(PAUSE); d = await page(base + '/modifications'); await sleep(1500);
  for (const r of d.querySelectorAll('input[name="year"][value]')) { (r.closest('.filter_item') || r).click(); r.checked = true; r.dispatchEvent(new Event('change', {bubbles: true})); await sleep(2500);
    o.mods.push({year: r.value, html: (d.querySelector('#legislationModificationList')?.innerHTML || '').replace(/<svg[\s\S]*?<\/svg>/g, '')}); }
  await sleep(PAUSE); d = await parse(base + '/related-legislations');
  o.related = [...d.querySelectorAll('main a[href]')].map(a => [((a.getAttribute('href') || '').match(/\/legislations\/(\d+)$/) || [])[1], key(a.textContent)]).filter(x => x[0] && +x[0] !== id && x[1]);
  return o;
}
const have = new Map((await all()).map(x => [x.law_id, x]));
for (const id of IDS) {
  const h = have.get(id), full = x => x.items.filter(i => i.kind === 'article' && (i.body || HEADING.test(i.label))).length; if (h && full(h) === h.index) { S.log.push(id + ' already saved'); continue; }
  S.now = id;
  try { const o = await law(id); await put(id, o); S.log.push(`${id} ${full(o)}/${o.index}, ${Object.keys(o.previous).length} amended`); console.log(S.log.at(-1)); }
  catch (e) { S.log.push(`${id} ERROR ${e.message}`); console.warn(S.log.at(-1)); if (/STOP/.test(e.message)) { S.stopped = e.message; break; } }
  await sleep(PAUSE);
}
document.getElementById('lawf')?.remove();
const rows = (await all()).map(({html, ...x}) => x), z = await new Response(new Blob([JSON.stringify(rows)]).stream().pipeThrough(new CompressionStream('gzip'))).blob();
const a = document.createElement('a'); a.href = URL.createObjectURL(z); a.download = 'uae_laws.json.gz'; document.body.append(a); a.click();
S.finished = true; console.log('Saved', rows.length, 'laws in uae_laws.json.gz', S.stopped || '');
})();
