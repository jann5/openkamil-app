import arkusz from '../assets/kamil/macha.webp';

/* Jeden cykl machnięcia: zaczyna i kończy się w spokojnej pozie, więc powtarza się bez przeskoku. */
const KLATKI = 16;
const CYKL_MS = 533;
const RAZY = 3;

let trwa = false;

/** Przesuwa gotowy pasek klatek w ramce i od razu go zwalnia. Przeglądarka robi to sama, bez pętli i bez przeliczania układu. */
export async function pomachaj(ramka: HTMLElement): Promise<void> {
  if (trwa) return;
  trwa = true;
  const pas = new Image();
  pas.alt = '';
  pas.className = 'ka-kamil-pas';
  pas.src = arkusz;
  try {
    await pas.decode();
    if (!ramka.isConnected) return;
    ramka.append(pas);
    ramka.dataset.ruch = 'macha';
    await pas.animate([{ transform: 'translateX(0)' }, { transform: 'translateX(-100%)' }], {
      duration: CYKL_MS,
      iterations: RAZY,
      easing: `steps(${KLATKI})`,
    }).finished;
  } finally {
    delete ramka.dataset.ruch;
    pas.remove();
    pas.removeAttribute('src');
    trwa = false;
  }
}
