// LE VOYAGE. Sur l'accueil, le globe tient l'ecran et la page defile devant
// lui : chaque etape du texte (`.etape[data-s]`, ecrites par vues/accueil.py)
// place la camera et choisit ce que le globe montre. Tout en haut, la scene
// `libre` rend les commandes au visiteur, telles qu'il les avait laissees.
//
// Lu avant globe.js, dans le meme module. `regie` survit aux rejeux de la
// page, comme `memoire` : le globe y lit ou se placer, image par image.
const regie = {
  scene: 'libre',
  actif: false,                                    // la page tient la camera
  vers: { lon: 0, lat: 0, zoom: 1, dx: 0, dy: 0 }, // ou elle la veut
  dx: 0, dy: 0,       // decalage du globe a l'ecran, en part de l'ecran
  temps: null,        // la journee, de 0 a 1 ; null hors de sa scene
  estompe: 1,         // les avions, derriere les liaisons
  classes: false,     // seulement les compagnies classees
  vitrine: -1,        // l'avion presente par la derniere scene
  avant: null,        // ce que le visiteur regardait avant de defiler
};

const etroit = () => window.innerWidth < 760;

// Le cadre d'une liaison : entre ses deux bouts, d'assez pres pour voir les deux.
function cadreRoute(ro) {
  if (!ro) return { lon: 10, lat: 40, zoom: 1.6 };
  const m = [ro.A[0] + ro.B[0], ro.A[1] + ro.B[1], ro.A[2] + ro.B[2]];
  return {
    lon: Math.atan2(m[1], m[0]) / RAD,
    lat: borner(Math.atan2(m[2], Math.hypot(m[0], m[1])) / RAD),
    zoom: Math.max(1.5, Math.min(etroit() ? 3.2 : 3.6, 0.42 / Math.sin(Math.max(ro.om / 2, 0.02)))),
  };
}

// Ou regarder, selon l'etape et son avancement u (0 a 1).
const CADRES = {
  temps: (u) => ({ lon: -20 - 70 * u, lat: 24, zoom: etroit() ? 0.92 : 1.16, dx: 0, dy: etroit() ? 0.045 : 0.03 }),
  // La liaison la plus suivie, puis la premiere qui en est loin.
  routes: (u, { routes }) => {
    const tete = routes[0];
    const loin = routes.find((ro) => tete && ro.A[0] * tete.A[0] + ro.A[1] * tete.A[1] + ro.A[2] * tete.A[2] < 0.5) || tete;
    if (u < 0.62) return { ...cadreRoute(tete), dx: 0, dy: 0 };
    const c = cadreRoute(loin);
    return { ...c, zoom: Math.min(c.zoom, etroit() ? 2.1 : 2), dx: 0, dy: 0 };
  },
  carbone: (u, { ici }) => ({ lon: normer(ici.lon + 12 * u), lat: borner(ici.lat), zoom: 3.5 - 0.9 * u, dx: 0, dy: 0 }),
  suivi: () => ({ lon: 0, lat: 0, zoom: etroit() ? 6 : 5, dx: etroit() ? 0 : -0.1, dy: etroit() ? 0.08 : 0.04 }),
};

// Relie le defilement au globe. `globe` donne les donnees et `jouer(scene)`,
// `libre()`, `bouger()`. Rend de quoi se detacher.
function suivreLaPage(racine, globe) {
  // Relues a chaque fois : les textes peuvent arriver apres le globe.
  const lesEtapes = () => [...document.querySelectorAll('.etape[data-s]')];
  const poser = (scene, element) => {
    racine.dataset.scene = scene;
    document.documentElement.dataset.scene = scene;
    lesEtapes().forEach((e) => e.classList.toggle('ici', e === element));
  };
  const lire = () => {
    const H = window.innerHeight, seuil = H * (etroit() ? 0.34 : 0.55);
    let ici = null, u = 0;
    for (const e of lesEtapes()) {
      const r = e.getBoundingClientRect();
      if (ici && r.top >= seuil) break;
      ici = e;
      u = Math.max(0, Math.min(1, (seuil - r.top) / Math.max(1, r.height - H * 0.25)));
    }
    return [ici, u];
  };
  const defiler = (reprise) => {
    const [element, u] = lire();
    const scene = element && CADRES[element.dataset.s] ? element.dataset.s : 'libre';
    if (scene !== 'libre') regie.vers = CADRES[scene](u, globe);
    if (scene === 'temps') regie.temps = Math.max(0, Math.min(1, (u - 0.12) / 0.8));
    if (scene === regie.scene && reprise !== true) { if (scene !== 'libre') globe.bouger(); return; }
    const change = scene !== regie.scene;
    regie.scene = scene;
    regie.actif = scene !== 'libre';
    if (scene !== 'temps') regie.temps = null;
    poser(scene, element);
    if (scene !== 'libre') globe.jouer(scene);
    else if (change) globe.libre();
  };
  let prevu = 0;
  const demander = () => {
    if (!prevu) prevu = requestAnimationFrame(() => { prevu = 0; defiler(); });
  };
  document.addEventListener('scroll', demander, { capture: true, passive: true });
  window.addEventListener('resize', demander, { passive: true });
  defiler(true);
  return () => {
    cancelAnimationFrame(prevu);
    document.removeEventListener('scroll', demander, { capture: true });
    window.removeEventListener('resize', demander);
    delete document.documentElement.dataset.scene;
  };
}
