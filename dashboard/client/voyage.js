// LA VISITE GUIDEE. Par defaut, l'accueil est une page ordinaire : un ecran de
// globe (la scene `libre`), et la molette descend vers la suite. Le bouton
// « Visite guidee » deplie les etapes (`.etape[data-s]`, ecrites par
// vues/accueil.py) : le globe colle alors a l'ecran, et l'on passe d'une scene a
// l'autre avec « Suivant », les reperes ou la molette. Dans une scene, il bouge a
// son rythme, jusqu'a ce qu'on le prenne. En partir rend au visiteur le globe tel
// qu'il l'avait laisse.
//
// Lu avant globe.js, dans le meme module. `regie` survit aux rejeux de la
// page, comme `memoire` : le globe y lit ou se placer, image par image.
const JOURNEE_S = 16;                              // vingt-quatre heures de trafic
const regie = {
  scene: 'libre',
  visite: false,      // les etapes sont depliees
  actif: false,                                    // la page tient la camera
  vers: { lon: 0, lat: 0, zoom: 1, dx: 0, dy: 0 }, // ou elle la veut
  dx: 0, dy: 0,       // decalage du globe a l'ecran, en part de l'ecran
  depuis: 0,          // secondes passees dans la scene
  temps: null,        // la journee, de 0 a 1 ; null hors de sa scene
  estompe: 1,         // les avions, derriere les liaisons
  classes: false,     // seulement les compagnies classees
  vitrine: -1,        // l'avion presente par la derniere scene
  tenu: false,        // le visiteur a pris le globe : la scene ne le reprend pas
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

// Ou regarder, selon l'etape et les secondes `t` qu'on y a passees.
const CADRES = {
  temps: () => ({ lon: -20 - 70 * (regie.temps || 0), lat: 24, zoom: etroit() ? 0.92 : 1.16, dx: 0, dy: etroit() ? 0.045 : 0.03 }),
  // La liaison la plus suivie, puis la premiere qui en est loin.
  routes: (t, { routes }) => {
    const tete = routes[0];
    const loin = routes.find((ro) => tete && ro.A[0] * tete.A[0] + ro.A[1] * tete.A[1] + ro.A[2] * tete.A[2] < 0.5) || tete;
    if (t < 5) return { ...cadreRoute(tete), dx: 0, dy: 0 };
    const c = cadreRoute(loin);
    return { ...c, zoom: Math.min(c.zoom, etroit() ? 2.1 : 2), dx: 0, dy: 0 };
  },
  carbone: (t, { ici }) => {
    const u = Math.min(1, t / 14);
    return { lon: normer(ici.lon + 12 * u), lat: borner(ici.lat), zoom: 3.5 - 0.9 * u, dx: 0, dy: 0 };
  },
  suivi: () => ({ lon: 0, lat: 0, zoom: etroit() ? 6 : 5, dx: etroit() ? 0 : -0.1, dy: etroit() ? 0.08 : 0.04 }),
};

// Une image du voyage : `dt` secondes de plus. `pret` : la journee est chargee.
function avancerLaRegie(dt, globe, calme, pret) {
  if (!calme) {
    regie.depuis += dt;
    if (regie.temps !== null && pret) regie.temps = Math.min(1, regie.temps + dt / JOURNEE_S);
  }
  regie.vers = CADRES[regie.scene](regie.depuis, globe);
}

// Relie le defilement au globe. `globe` donne les donnees et `jouer(scene)`,
// `libre()`. Rend de quoi se detacher.
function suivreLaPage(racine, globe, calme) {
  // Relues a chaque fois : les textes peuvent arriver apres le globe.
  const lesEtapes = () => [...document.querySelectorAll('.etape[data-s]')];
  const html = document.documentElement;
  const lesPages = () => document.querySelector('[data-testid="stMain"]');
  const deplier = (oui) => { regie.visite = oui; html.toggleAttribute('data-visite', oui); };
  let saut = null;     // un repere clique : les scenes traversees ne se jouent pas
  const lire = () => {
    if (!regie.visite) return ['libre', 0];
    const seuil = window.innerHeight * 0.5;
    let ici = null, u = 0;
    for (const e of lesEtapes()) {
      const r = e.getBoundingClientRect();
      if (ici && r.top >= seuil) break;
      ici = e;
      u = Math.max(0, Math.min(1, (seuil - r.top) / Math.max(1, r.height)));
    }
    return [ici ? ici.dataset.s : 'libre', u];
  };
  const poser = (scene) => {
    racine.dataset.scene = scene;
    document.documentElement.dataset.scene = scene;
  };
  // Les textes et les reperes de la scene ; le trait du repere avance avec la page.
  const marquer = (scene, u) => {
    for (const e of document.querySelectorAll('.dit[data-s], .acces')) e.classList.toggle('ici', (e.dataset.s || 'libre') === scene);
    for (const e of document.querySelectorAll('.reperes a[data-s]')) {
      if (e.dataset.s === scene) { e.setAttribute('aria-current', 'step'); e.style.setProperty('--u', u.toFixed(3)); }
      else e.removeAttribute('aria-current');
    }
  };
  // Le visiteur a depasse la derniere scene : les etapes se replient au-dessus
  // de lui, et ce qu'il lit ne bouge pas.
  const replierDerriere = () => {
    const voyage = document.querySelector('.st-key-voyage'), zone = lesPages();
    if (!regie.visite || saut || !voyage || !zone || voyage.getBoundingClientRect().bottom > 0) return;
    const suite = voyage.getBoundingClientRect().bottom;
    deplier(false);
    zone.scrollTo({ top: zone.scrollTop + voyage.getBoundingClientRect().bottom - suite, behavior: 'instant' });
  };
  const defiler = (reprise) => {
    replierDerriere();
    let [scene, u] = lire();
    if (scene !== 'libre' && !CADRES[scene]) scene = 'libre';
    if (saut) {
      if (saut.scene !== scene && performance.now() < saut.jusqua) return;
      saut = null;
    }
    marquer(scene, u);
    if (scene === regie.scene && reprise !== true) return;
    const change = scene !== regie.scene;
    regie.scene = scene;
    regie.actif = scene !== 'libre';
    if (change) {
      regie.depuis = 0;
      regie.temps = scene === 'temps' ? (calme ? 1 : 0) : null;
    }
    poser(scene);
    if (scene !== 'libre') globe.jouer(scene);
    else if (change) globe.libre();
  };
  let prevu = 0;
  const demander = () => {
    if (!prevu) prevu = requestAnimationFrame(() => { prevu = 0; defiler(); });
  };
  // `libre` quitte la visite ; une scene la lance s'il le faut, et y va d'un
  // trait. Celle de la journee, redemandee, la rejoue.
  const aller = (e) => {
    const cible = String(e.detail || ''), zone = lesPages();
    if (!zone) return;
    if (cible === 'libre') {
      saut = null;
      deplier(false);
      zone.scrollTo({ top: 0, behavior: 'instant' });
      defiler();
      return;
    }
    if (!CADRES[cible]) return;
    if (cible === regie.scene && cible === 'temps') { regie.temps = 0; return; }
    if (!regie.visite) deplier(true);
    const etape = lesEtapes().find((x) => x.dataset.s === cible);
    if (!etape) return;
    saut = { scene: cible, jusqua: performance.now() + 1500 };
    setTimeout(demander, 1520);
    const haut = etape.getBoundingClientRect().top - window.innerHeight * 0.35;
    zone.scrollTo({ top: Math.max(0, zone.scrollTop + haut), behavior: calme ? 'auto' : 'smooth' });
    demander();
  };
  const echapper = (e) => { if (e.key === 'Escape' && regie.actif) aller({ detail: 'libre' }); };
  clearTimeout(regie.oubli);
  html.toggleAttribute('data-visite', regie.visite);
  document.addEventListener('keydown', echapper);
  document.addEventListener('emissair:scene', aller);
  document.addEventListener('scroll', demander, { capture: true, passive: true });
  window.addEventListener('resize', demander, { passive: true });
  defiler(true);
  // Les textes arrivent parfois apres le globe : leur scene se rallume.
  const tard = setInterval(() => { if (document.querySelector('.reperes') && !document.querySelector('.ecran > .ici')) demander(); }, 300);
  return () => {
    clearInterval(tard);
    // Un simple rejeu de la page garde la visite ; une autre page l'oublie.
    regie.oubli = setTimeout(() => deplier(false), 2500);
    document.removeEventListener('keydown', echapper);
    cancelAnimationFrame(prevu);
    document.removeEventListener('emissair:scene', aller);
    document.removeEventListener('scroll', demander, { capture: true });
    window.removeEventListener('resize', demander);
    delete document.documentElement.dataset.scene;
  };
}
