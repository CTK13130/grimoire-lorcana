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
        if (!sent[it.id] && !(w.sent && w.sent[it.id])) { // déjà signalée par l'appli ouverte : pas de doublon
          sent[it.id] = 1;
          // toucher la notification ouvre la carte sur Cardmarket (adresse passée dans actionTypeId, lue par le correctif natif de l'APK)
          out.push({ id: 1000 + out.length + Math.floor(Math.random() * 100000), title: it.n + ' en ' + (it.f ? 'brillante' : 'normale') + ' est au prix souhaité', body: eur(p) + ' sur Cardmarket (ton prix : ' + eur(it.t) + ') · touche pour voir l\'offre', scheduleAt: new Date(Date.now() + 2000), autoCancel: true, actionTypeId: it.u || undefined });
        }
      } else delete sent[it.id];
    }
    CapacitorKV.set('sent', JSON.stringify(sent));
    if (out.length) CapacitorNotifications.schedule(out);
    resolve();
  } catch (e) { reject(e); }
});
