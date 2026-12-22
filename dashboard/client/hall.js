export default function () {
  // Installe UNE fois pour toute la page, et jamais desinstalle. Au
  // demarrage a froid, les rejeux successifs pouvaient demonter le
  // composant sans le remonter : le bandeau ne se montrait plus. Les
  // ecouteurs ne touchent que les elements `data-hall`, absents des autres
  // pages : les laisser en place ne coute rien.
  if (window.__emissairHall) return;
  window.__emissairHall = true;
  const doc = document;
  const calme = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const doux = () => (calme() ? 'auto' : 'smooth');
  // Les liens de Streamlit, poses invisibles par Python : cliquer dessus change
  // de page sans recharger le site.
  const passerelle = (nom) =>
    [...doc.querySelectorAll('.st-key-passerelle a')].find((l) => l.textContent.trim() === nom);
  const ZONES = '[data-testid="stMain"], [data-testid="stAppScrollToBottomContainer"]';

  // -- Le passage d'une page a l'autre --------------------------------------
  // La porte cliquee s'agrandit jusqu'a remplir l'ecran, puis s'efface sur la
  // nouvelle page. Un lien de la barre descend comme un rideau.
  let rideau = null, enRoute = null;
  const lever = () => {
    const r = rideau;
    rideau = null;
    enRoute = null;
    if (!r) return;
    r.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 320, easing: 'ease-out', fill: 'forwards' })
      .finished.then(() => r.remove(), () => r.remove());
  };
  const tirer = (depuis, cible) => {
    if (rideau) rideau.remove();
    rideau = null;
    if (calme() || !Element.prototype.animate) return;
    const porte = depuis && depuis.closest('.porte, .suivante');
    const barre = doc.querySelector('.enseigne');
    rideau = doc.createElement('div');
    rideau.className = 'rideau';
    rideau.setAttribute('aria-hidden', 'true');
    let depart = 'inset(0 0 100% 0)';
    if (porte) {
      const b = porte.getBoundingClientRect();
      depart = 'inset(' + Math.max(0, b.top) + 'px ' + Math.max(0, window.innerWidth - b.right) + 'px ' +
        Math.max(0, window.innerHeight - b.bottom) + 'px ' + Math.max(0, b.left) + 'px)';
      rideau.style.background = getComputedStyle(porte).background;
    } else rideau.dataset.vers = cible;
    doc.body.append(rideau);
    rideau.animate([{ clipPath: depart }, { clipPath: 'inset(0 0 0 0)' }],
      { duration: porte ? 480 : 360, easing: 'cubic-bezier(.3,.7,.1,1)', fill: 'forwards' });
    if (barre) barre.classList.add('passe');
    enRoute = { cible, debut: performance.now() };
  };
  // La nouvelle page est la quand sa barre et son champ le sont.
  const arrivee = () => {
    if (!enRoute) return;
    const age = performance.now() - enRoute.debut;
    const barre = doc.querySelector('.enseigne');
    const la = barre && barre.dataset.page === enRoute.cible &&
      (doc.querySelector('[data-champ="' + CSS.escape(enRoute.cible) + '"]') ||
        (enRoute.cible === 'Radar' && doc.querySelector('.st-key-ciel')));
    if ((la && age > 420) || age > 2500) lever();
  };
  setInterval(arrivee, 60);

  // -- Aller a une page, au globe, a un lien --------------------------------
  const aller = (genre, cible, chemin, depuis) => {
    if (genre === 'scene') {
      // Une scene de l'accueil : le voyage sait ou elle est (voyage.js).
      doc.dispatchEvent(new CustomEvent('emissair:scene', { detail: cible }));
      return;
    }
    if (genre === 'partie') {
      const zone = doc.querySelector('[data-testid="stMain"]'), partie = doc.querySelector('.st-key-partie_' + CSS.escape(cible));
      if (!zone || !partie) return;
      const haut = cible === '0' ? 0 : zone.scrollTop + partie.getBoundingClientRect().top - sousLaBarre() - 12;
      zone.scrollTo({ top: haut, behavior: doux() });
      return;
    }
    if (genre === 'haut') {
      const zone = doc.querySelector('[data-testid="stMain"]');
      if (doc.querySelector('.st-key-ciel') && zone) zone.scrollTo({ top: 0, behavior: doux() });
      else aller('page', 'Radar', './');
      return;
    }
    if (genre === 'avions') {
      // Le globe ecoute ; s'il n'est pas a l'ecran (autre page), il trouvera
      // la demande en arrivant. Le texte reste dans le navigateur.
      window.emissairRecherche = String(chemin).slice(0, 60);
      doc.dispatchEvent(new CustomEvent('emissair:recherche'));
      aller('haut');
      return;
    }
    if (genre === 'lien') {
      window.open(chemin, '_blank', 'noopener,noreferrer');
      return;
    }
    const barre = doc.querySelector('.enseigne');
    if (barre && barre.dataset.page === cible) {
      const zone = doc.querySelector(ZONES);
      if (zone) zone.scrollTo({ top: 0, behavior: doux() });
      return;
    }
    const lien = passerelle(cible);
    if (!lien) { window.location.assign(chemin); return; }
    tirer(depuis, cible);
    lien.click();
  };

  // -- Palette --------------------------------------------------------------
  const RUBRIQUES = __RUBRIQUES__;
  const MOTS = __MOTS__;
  const ACTIONS = [
    { nom: 'Copier le lien de cette vue', genre: 'copier',
      voir: 'L\'avion suivi, la recherche et les filtres en cours' },
    { nom: 'Code source', genre: 'lien', chemin: '__CODE__',
      voir: 'Le dépôt GitHub du projet, dans un nouvel onglet' },
  ];
  const GENRES = { page: 'Page', copier: 'Action', lien: 'Lien externe', avions: 'Globe' };
  // NFKD : les accents tombent, et le 2 en indice de CO₂ redevient un 2.
  const plat = (s) => String(s || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const rang = (e, q) => {
    if (!q) return 0;
    const nom = plat(e.nom), voir = plat(e.voir + ' ' + (MOTS[e.nom] || ''));
    if (nom.startsWith(q)) return 1;
    if (nom.includes(q)) return 2;
    if (voir.includes(q)) return 3;
    let j = 0;
    for (const c of nom) if (c === q[j]) j += 1;
    return j === q.length ? 4 : -1;
  };
  const entrees = () => [...RUBRIQUES, ...ACTIONS];

  let palette = null, champ = null, liste = null, avant = null;
  let toutes = [], visibles = [], choix = 0;
  const surligner = () => {
    choix = Math.max(0, Math.min(choix, visibles.length - 1));
    liste.querySelectorAll('li[role="option"]').forEach((li, i) => {
      li.setAttribute('aria-selected', i === choix ? 'true' : 'false');
    });
    const li = liste.querySelector('#palette-' + choix);
    if (li) {
      champ.setAttribute('aria-activedescendant', li.id);
      li.scrollIntoView({ block: 'nearest' });
    } else champ.removeAttribute('aria-activedescendant');
  };
  const filtrer = () => {
    const texte = champ.value.trim(), q = plat(texte);
    const classees = toutes.map((e, i) => [rang(e, q), i, e]).filter(([r]) => r >= 0);
    // « Dassault », « Air France », « AFR470 » : apres les rubriques dont le
    // nom ou le sujet repond, avant celles qui n'ont que les lettres.
    if (q.length >= 2) {
      classees.push([3.5, 0, { nom: 'Chercher «\u00a0' + texte + '\u00a0»', genre: 'avions', chemin: texte,
        voir: 'Compagnie, constructeur ou numéro de vol, parmi les avions du globe' }]);
    }
    visibles = classees.sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(([, , e]) => e);
    liste.replaceChildren();
    if (!visibles.length) {
      const li = doc.createElement('li');
      li.className = 'p-vide';
      li.textContent = 'Aucune page ne correspond à « ' + champ.value.trim() + ' ».';
      liste.append(li);
      surligner();
      return;
    }
    visibles.forEach((e, i) => {
      const li = doc.createElement('li');
      li.id = 'palette-' + i;
      li.dataset.i = String(i);
      li.setAttribute('role', 'option');
      const morceaux = [['p-nom', e.nom], ['p-voir', e.voir || ''], ['p-genre', GENRES[e.genre] || '']];
      for (const [classe, texte] of morceaux) {
        const span = doc.createElement('span');
        span.className = classe;
        span.textContent = texte;
        li.append(span);
      }
      liste.append(li);
    });
    surligner();
  };
  const fermer = (rendreFocus = true) => {
    if (!palette || palette.hidden) return;
    palette.hidden = true;
    if (rendreFocus && avant && avant.isConnected && avant.focus) avant.focus({ preventScroll: true });
  };
  const activer = (i) => {
    const e = visibles[i];
    if (!e) return;
    if (e.genre === 'copier') {
      const dire = (texte) => {
        const voir = liste.querySelector('#palette-' + i + ' .p-voir');
        if (voir) voir.textContent = texte;
      };
      navigator.clipboard.writeText(window.location.href).then(
        () => { dire('Lien copié.'); setTimeout(fermer, 900); },
        () => dire('Copie refusée par le navigateur : l\'adresse est dans la barre d\'adresse.'));
      return;
    }
    fermer(false);
    aller(e.genre, e.nom, e.chemin);
  };
  const touches = (e) => {
    const n = Math.max(visibles.length, 1);
    if (e.key === 'ArrowDown') { e.preventDefault(); choix = (choix + 1) % n; surligner(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); choix = (choix - 1 + n) % n; surligner(); }
    else if (e.key === 'Enter') { e.preventDefault(); activer(choix); }
    else if (e.key === 'Escape') { e.preventDefault(); fermer(); }
    else if (e.key === 'Tab') { e.preventDefault(); }
  };
  const construire = () => {
    palette = doc.createElement('div');
    palette.className = 'palette';
    palette.hidden = true;
    palette.setAttribute('role', 'dialog');
    palette.setAttribute('aria-modal', 'true');
    palette.setAttribute('aria-label', 'Aller à une page');
    const boite = doc.createElement('div');
    boite.className = 'palette-boite';
    champ = doc.createElement('input');
    champ.type = 'text';
    champ.autocomplete = 'off';
    champ.spellcheck = false;
    champ.maxLength = 60;
    champ.placeholder = 'Une page, Air France, Dassault, AFR470';
    champ.setAttribute('role', 'combobox');
    champ.setAttribute('aria-expanded', 'true');
    champ.setAttribute('aria-controls', 'palette-liste');
    champ.setAttribute('aria-autocomplete', 'list');
    champ.setAttribute('aria-label', 'Rechercher une page ou une compagnie');
    liste = doc.createElement('ul');
    liste.id = 'palette-liste';
    liste.setAttribute('role', 'listbox');
    liste.setAttribute('aria-label', 'Pages');
    const pied = doc.createElement('p');
    pied.className = 'palette-pied';
    pied.textContent = 'Flèches pour choisir, Entrée pour ouvrir, Échap pour fermer.';
    boite.append(champ, liste, pied);
    palette.append(boite);
    doc.body.append(palette);
    champ.addEventListener('input', () => { choix = 0; filtrer(); });
    champ.addEventListener('keydown', touches);
    palette.addEventListener('mousedown', (e) => { if (e.target === palette) fermer(); });
    liste.addEventListener('click', (e) => {
      const li = e.target.closest('li[data-i]');
      if (li) activer(Number(li.dataset.i));
    });
    liste.addEventListener('mousemove', (e) => {
      const li = e.target.closest('li[data-i]');
      if (li && Number(li.dataset.i) !== choix) { choix = Number(li.dataset.i); surligner(); }
    });
  };
  const ouvrir = () => {
    if (!palette || !palette.isConnected) construire();
    if (!palette.hidden) return;
    avant = doc.activeElement;
    toutes = entrees();
    champ.value = '';
    choix = 0;
    filtrer();
    palette.hidden = false;
    champ.focus();
  };
  doc.addEventListener('keydown', (e) => {
    // Dans le globe (un Shadow DOM), `target` est le composant entier : la
    // vraie cible est en tete du chemin, sans quoi « / » tape dans son champ
    // ouvrait la palette.
    const vraie = e.composedPath ? e.composedPath()[0] : e.target;
    const cible = vraie && vraie.closest ? vraie : null;
    const ecrit = cible && cible.closest('input, textarea, select, [contenteditable=""], [contenteditable="true"]');
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.key || '').toLowerCase() === 'k') {
      e.preventDefault();
      if (palette && !palette.hidden) fermer(); else ouvrir();
      return;
    }
    if (e.key === '/' && !ecrit && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      ouvrir();
    }
  }, true);

  const clic = (e) => {
    const a = e.target.closest && e.target.closest('a[data-hall]');
    if (!a) return;
    e.preventDefault();
    e.stopPropagation();
    if (a.dataset.hall === 'palette') { ouvrir(); return; }
    aller(a.dataset.hall, a.dataset.cible, a.getAttribute('href'), a);
  };
  doc.addEventListener('click', clic, true);

  // Sur l'accueil, la barre est transparente tant qu'elle survole le globe.
  const surLeCiel = () => {
    const voyage = doc.querySelector('.st-key-voyage');
    doc.documentElement.toggleAttribute('data-sous-ciel', !!voyage && voyage.getBoundingClientRect().bottom > 80);
  };
  // Telephone : le menu s'efface quand on descend, revient quand on remonte.
  // Un seuil de dix pixels : le doigt qui tremble ne le fait pas clignoter.
  // Avec une conversation en cours, Streamlit change de zone de defilement.
  let hauteur = 0;
  const suivreLeSens = (zone) => {
    const y = zone.scrollTop;
    if (Math.abs(y - hauteur) < 10) return;
    doc.documentElement.toggleAttribute('data-descend', y > hauteur && y > 120);
    hauteur = y;
  };
  let attente = false;
  doc.addEventListener('scroll', (e) => {
    if (attente) return;
    attente = true;
    const zone = e.target;
    requestAnimationFrame(() => {
      attente = false;
      if (zone.matches && zone.matches(ZONES)) suivreLeSens(zone);
      surLeCiel();
      suivreLaLecture();
    });
  }, { capture: true, passive: true });

  // Le sommaire allume la partie qu'on lit, et tait celles qui n'ont rien rendu.
  const sousLaBarre = () => {
    const s = doc.querySelector('.sommaire');
    return s ? s.getBoundingClientRect().bottom : 64;
  };
  const suivreLaLecture = () => {
    const nav = doc.querySelector('.sommaire');
    if (!nav) return;
    const seuil = sousLaBarre() + window.innerHeight * 0.3;
    let ici = null;
    for (const a of nav.querySelectorAll('a')) {
      const partie = doc.querySelector('.st-key-partie_' + CSS.escape(a.dataset.cible));
      const r = partie && partie.getBoundingClientRect();
      a.hidden = !r || r.height < 8;
      if (a.hidden) continue;
      if (!ici || r.top < seuil) ici = a;
    }
    const zone = doc.querySelector('[data-testid="stMain"]');
    const visibles = [...nav.querySelectorAll('a:not([hidden])')];
    if (zone && zone.scrollTop > 200 && zone.scrollHeight - zone.scrollTop - zone.clientHeight < 40) ici = visibles.at(-1);
    if (!ici || ici.getAttribute('aria-current')) return;
    nav.querySelectorAll('a[aria-current]').forEach((a) => a.removeAttribute('aria-current'));
    ici.setAttribute('aria-current', 'location');
    nav.scrollTo({ left: ici.offsetLeft - nav.clientWidth / 2 + ici.offsetWidth / 2, behavior: doux() });
  };

  // La question du copilote s'ecrit quand sa porte arrive a l'ecran, une fois.
  const ecrire = (mots) => {
    const entier = mots.dataset.t || '';
    mots.style.minHeight = mots.offsetHeight + 'px';
    let i = 0;
    const lettre = () => {
      if (!mots.isConnected) return;
      mots.textContent = entier.slice(0, ++i);
      if (i < entier.length) setTimeout(lettre, 38);
    };
    lettre();
  };
  const aEcrire = new IntersectionObserver((vues) => {
    vues.forEach((v) => { if (v.isIntersecting) { aEcrire.unobserve(v.target); ecrire(v.target); } });
  }, { threshold: 0.6 });

  // Sur Mac, le raccourci affiche s'ecrit avec la touche Commande.
  const mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || '');
  let ouverte = null;
  const accrocher = () => {
    const barre = doc.querySelector('.enseigne');
    if (barre && barre.dataset.page !== ouverte) {
      // Une nouvelle page commence en haut, son lien visible dans la barre.
      if (ouverte !== null) doc.querySelectorAll(ZONES).forEach((z) => { z.scrollTop = 0; });
      ouverte = barre.dataset.page;
      doc.documentElement.removeAttribute('data-descend');
      const ici = barre.querySelector('.menu a[aria-current]');
      if (ici) ici.parentElement.scrollLeft = ici.offsetLeft - 16;
    }
    if (mac) {
      doc.querySelectorAll('kbd[data-touche]').forEach((k) => {
        if (k.textContent !== '⌘ K') k.textContent = '⌘ K';
      });
    }
    if (!calme()) {
      doc.querySelectorAll('.frappe:not([data-vue])').forEach((m) => { m.dataset.vue = '1'; aEcrire.observe(m); });
    }
    surLeCiel();
    suivreLaLecture();
  };
  accrocher();
  setInterval(accrocher, 300);
}
