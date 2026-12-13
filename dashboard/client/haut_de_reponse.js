// Une réponse vient d'arriver : la lecture reprend à sa question.
// Streamlit colle la page en bas, sur la saisie ; la phrase qui répond se
// retrouvait au-dessus de l'écran, cachée par son propre graphique.
let vu = null;

export default function ({ data }) {
  if (!data || data.tour === vu) return;
  vu = data.tour;
  const remonter = () => {
    const questions = document.querySelectorAll('.turn-q');
    questions[questions.length - 1]?.scrollIntoView({ block: 'start' });
  };
  // Le graphique se dessine après coup et Streamlit redescend avec lui : on
  // remonte tant que le lecteur n'a touché à rien, une seconde et demie au plus.
  const gestes = ['wheel', 'touchstart', 'keydown', 'pointerdown'];
  const minuteur = setInterval(remonter, 100);
  const arreter = () => {
    clearInterval(minuteur);
    gestes.forEach((g) => window.removeEventListener(g, arreter));
  };
  gestes.forEach((g) => window.addEventListener(g, arreter, { passive: true }));
  setTimeout(arreter, 1500);
  remonter();
}
