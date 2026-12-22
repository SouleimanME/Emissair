const CLES = __CLES__;

export default function (component) {
  const data = component.data || {};
  const vue = (window.emissairLien = window.emissairLien || {});

  const ecrire = () => {
    // Un avion pose ne compte que tant que le globe n'en suit pas un autre.
    if (vue.avion) vue.depasse = true;
    // L'avion et la recherche vivent sur l'accueil, avec le globe ; les autres
    // pages n'ecrivent que leurs filtres.
    const globe = data.globe && !!document.querySelector('.st-key-ciel');
    if (data.globe && !globe) return;
    const voulu = {
      ...(data.filtres || {}),
      ...(globe ? { avion: vue.avion || (vue.depasse ? '' : data.avion), cherche: vue.cherche } : {}),
    };
    const p = new URLSearchParams(window.location.search);
    for (const cle of CLES) {
      p.delete(cle);
      if (voulu[cle]) p.set(cle, voulu[cle]);
    }
    const suite = p.toString();
    const adresse = window.location.pathname + (suite ? '?' + suite : '') + window.location.hash;
    if (adresse !== window.location.pathname + window.location.search + window.location.hash) {
      window.history.replaceState(window.history.state, '', adresse);
    }
  };
  document.addEventListener('emissair:lien', ecrire);
  ecrire();
  return () => {
    document.removeEventListener('emissair:lien', ecrire);
  };
}
