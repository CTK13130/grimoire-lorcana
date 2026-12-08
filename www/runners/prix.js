// Tâche de fond : vérifie toutes les 4 h si une carte de la liste de souhaits a atteint le prix voulu.
const kv = k => { try { const r = CapacitorKV.get(k); return r && typeof r === 'object' ? r.value : r; } catch (e) { return null; } };
const eur = v => (Math.round(v * 100) / 100).toFixed(2).replace('.', ',') + ' €';

addEventListener('syncWish', (resolve, reject, args) => {
  try { CapacitorKV.set('wish', JSON.stringify(args || {})); resolve(); } catch (e) { reject(e); }
});

addEventListener('verifierPrix', async (resolve, reject) => {
  try {
    const w = JSON.parse(kv('wish') || '{}');
    if (!w.on || !Array.isArray(w.items) || !w.items.length) return resolve();
    const r = await fetch('https://raw.githubusercontent.com/CTK13130/grimoire-lorcana/data/prices.json');
    const j = await r.json();
    const sent = JSON.parse(kv('sent') || '{}');
    const out = [];
    for (const it of w.items) {
      const v = j && j.p && j.p[it.cmid];
      if (!v || !(it.t > 0)) continue;
      const p = it.f ? (v[5] ?? v[1] ?? v[3]) : (v[4] ?? v[0] ?? v[2]);
      if (p == null) continue;
      if (p <= it.t) {
        if (!sent[it.id]) {
          sent[it.id] = 1;
          out.push({ id: 1000 + out.length + Math.floor(Math.random() * 100000), title: 'Prix atteint : ' + it.n, body: (it.f ? 'Brillante' : 'Normale') + ' à ' + eur(p) + ' (ton prix : ' + eur(it.t) + ')', scheduleAt: new Date(Date.now() + 2000) });
        }
      } else delete sent[it.id];
    }
    CapacitorKV.set('sent', JSON.stringify(sent));
    if (out.length) CapacitorNotifications.schedule(out);
    resolve();
  } catch (e) { reject(e); }
});
