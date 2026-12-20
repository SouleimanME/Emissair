// Une réponse vient d'arriver : la lecture reprend à sa question.
// Streamlit colle la page en bas, sur la saisie ; la phrase qui répond se
// retrouvait au-dessus de l'écran, cachée par son propre graphique.
let vu = null;

export default function ({ data }) {
  if (!data || data.tour === vu) return;
  vu = data.tour;
  let tenue = 0, avant = null;
  const remonter = () => {
    const question = [...document.querySelectorAll('.turn-q')].pop();
    if (!question) return;
    const y = Math.round(question.getBoundingClientRect().top);
    tenue = y === avant ? tenue + 1 : 0;
    if (tenue >= 15) { arreter(); return; }
    question.scrollIntoView({ block: 'start' });
    avant = Math.round(question.getBoundingClientRect().top);
  };
  // Le graphique se dessine après coup et Streamlit redescend avec lui : on
  // remonte tant que le lecteur n'a touché à rien, jusqu'à ce que la place
  // tienne une seconde et demie, et six secondes au plus.
  const gestes = ['wheel', 'touchstart', 'keydown', 'pointerdown'];
  const minuteur = setInterval(remonter, 100);
  const arreter = () => {
    clearInterval(minuteur);
    gestes.forEach((g) => window.removeEventListener(g, arreter));
  };
  gestes.forEach((g) => window.addEventListener(g, arreter, { passive: true }));
  setTimeout(arreter, 6000);
  remonter();
}
