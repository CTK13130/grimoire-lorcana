// Tâche de fond : toutes les 4 h, vérifie
//  - les souhaits : une carte est-elle au prix voulu ?
//  - la collection : une carte (≥ 2 €) dépasse-t-elle de 20 % sa moyenne des 30 derniers jours ?
// Toucher la notification ouvre la carte sur Cardmarket (adresse passée dans actionTypeId, lue par le correctif natif de l'APK).
const kv = k => { try { const r = CapacitorKV.get(k); return r && typeof r === 'object' ? r.value : r; } catch (e) { return null; } };
const eur = v => (Math.round(v * 100) / 100).toFixed(2).replace('.', ',') + ' €';
const nid = () => 1000 + Math.floor(Math.random() * 2e9);
const UPMIN = 2, UPRISE = 1.2;

addEventListener('syncWish', (resolve, reject, args) => {
  try { CapacitorKV.set('wish', JSON.stringify(args || {})); resolve(); } catch (e) { reject(e); }
});

// l'appli demande quelles alertes sont déjà parties (pour ne pas les répéter)
addEventListener('getSent', (resolve) => {
  try { resolve({ sent: JSON.parse(kv('sent') || '{}'), upsent: JSON.parse(kv('upsent') || '{}') }); } catch (e) { resolve({}); }
});

addEventListener('verifierPrix', async (resolve, reject) => {
  try {
    const w = JSON.parse(kv('wish') || '{}');
    const up = w.up || {};
    const wishOn = w.on && Array.isArray(w.items) && w.items.length;
    const upOn = up.on && Array.isArray(up.items) && up.items.length;
    if (!wishOn && !upOn) return resolve();
    const r = await fetch('https://raw.githubusercontent.com/CTK13130/grimoire-lorcana/data/prices.json');
    const j = await r.json();
    const out = [];
    if (wishOn) {
      const sent = JSON.parse(kv('sent') || '{}');
      for (const it of w.items) {
        const v = j && j.p && j.p[it.cmid];
        if (!v || !(it.t > 0)) continue;
        const p = it.f ? (v[5] ?? v[1] ?? v[3]) : (v[4] ?? v[0] ?? v[2]);
        if (p == null) continue;
        if (p <= it.t) {
          if (!sent[it.id] && !(w.sent && w.sent[it.id])) { // déjà signalée par l'appli ouverte : pas de doublon
            sent[it.id] = 1;
            out.push({ id: nid(), title: it.n + ' en ' + (it.f ? 'foil' : 'normale') + ' est au prix souhaité', body: eur(p) + ' sur Cardmarket (ton prix : ' + eur(it.t) + ') · touche pour voir l\'offre', scheduleAt: new Date(Date.now() + 2000), autoCancel: true, actionTypeId: it.u || undefined });
          }
        } else delete sent[it.id];
      }
      CapacitorKV.set('sent', JSON.stringify(sent));
    }
    if (upOn) {
      const us = JSON.parse(kv('upsent') || '{}');
      const hits = [];
      for (const it of up.items) {
        const v = j && j.p && j.p[it.cmid];
        if (!v) continue;
        const tr = it.f ? v[3] : v[2], a = it.f ? v[1] : v[0];
        if (tr != null && a > 0 && tr >= UPMIN && tr >= a * UPRISE) {
          if (!us[it.k] && !(up.sent && up.sent[it.k])) { us[it.k] = 1; hits.push({ it, tr, a }); }
        } else if (tr == null || a == null || tr < a * 1.1) delete us[it.k];
      }
      hits.sort((x, y) => y.tr / y.a - x.tr / x.a);
      for (const h of (hits.length > 3 ? hits.slice(0, 2) : hits)) {
        out.push({ id: nid(), title: h.it.n + ' en ' + (h.it.f ? 'foil' : 'normale') + ' prend de la valeur', body: '+' + Math.round((h.tr / h.a - 1) * 100) + ' % : ' + eur(h.tr) + ' (moyenne 30 j : ' + eur(h.a) + ') · touche pour voir le marché', scheduleAt: new Date(Date.now() + 2000), autoCancel: true, actionTypeId: h.it.u || undefined });
      }
      if (hits.length > 3) out.push({ id: nid(), title: (hits.length - 2) + ' autres cartes de ta collection prennent de la valeur', body: 'Ouvre Grimoire pour les voir', scheduleAt: new Date(Date.now() + 2500), autoCancel: true });
      CapacitorKV.set('upsent', JSON.stringify(us));
    }
    if (out.length) CapacitorNotifications.schedule(out);
    resolve();
  } catch (e) { reject(e); }
});
