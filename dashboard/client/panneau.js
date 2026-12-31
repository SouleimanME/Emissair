export default function () {
  // Le panneau des arrivees (vues/arrivees.py). Le serveur a deja ecrit les
  // bonnes lettres ; ici, on les rejoue en basculant depuis les precedentes,
  // et seulement quand le visiteur vient de changer d'aeroport.
  if (window.__emissairPanneau) return;
  window.__emissairPanneau = true;
  const doc = document;
  const ROULEAU = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789';
  const PAS_MS = 55, RETARD_MS = 11;
  const calme = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  let aeroport = null, avant = [], tour = 0;

  const lire = (p) => [...p.querySelectorAll('tbody tr')].map((r) => [...r.querySelectorAll('i')]);

  const basculer = (volets) => {
    const moi = ++tour, debut = performance.now(), enCours = [];
    volets.forEach((rang, y) => rang.forEach((i, x) => {
      const cible = i.textContent, ancienne = (avant[y] || [])[x] || '';
      if (cible === ancienne) return;
      // Trois a sept lettres defilent avant la bonne, de gauche a droite.
      enCours.push({
        i, cible, depart: (x + 2 * y) * RETARD_MS, pas: 3 + ((x * 7 + y * 3) % 5), vu: -1,
        cran: Math.floor(Math.random() * ROULEAU.length),
      });
      i.textContent = ancienne;
    }));
    const image = (t) => {
      let reste = false;
      for (const v of enCours) {
        // Un autre choix est arrive : chaque volet va droit a sa lettre.
        const n = moi === tour ? Math.floor((t - debut - v.depart) / PAS_MS) : v.pas;
        if (n < v.pas) reste = true;
        if (n < 0 || n === v.vu || v.vu >= v.pas) continue;
        v.vu = Math.min(n, v.pas);
        v.i.textContent = n >= v.pas ? v.cible : ROULEAU[(v.cran + n) % ROULEAU.length];
        v.i.classList.toggle('tourne', n < v.pas && n % 2 === 0);
      }
      if (reste && moi === tour) requestAnimationFrame(image);
    };
    requestAnimationFrame(image);
  };

  const regarder = () => {
    const p = doc.querySelector('.panneau');
    // La page a change : au retour, le panneau s'affiche sans bouger.
    if (!p) { aeroport = null; return; }
    if (p.dataset.aeroport === aeroport) return;
    const volets = lire(p), lettres = volets.map((rang) => rang.map((i) => i.textContent));
    if (aeroport !== null && !calme()) basculer(volets);
    aeroport = p.dataset.aeroport;
    avant = lettres;
  };
  regarder();
  // Avant la prochaine image : les nouvelles lettres ne clignotent pas.
  new MutationObserver(regarder).observe(doc.body, { childList: true, subtree: true });
}
