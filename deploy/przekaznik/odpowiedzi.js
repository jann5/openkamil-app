// W jakim języku przekaźnik odpisuje sam (komputer wyłączony, wiadomość za duża, brak komputera).
// Najpierw słowa osoby, potem język jej Teams albo Slacka. Zasady te same co w aplikacji (src/openkamil/jezyk.py
// i kanaly/teams_jezyk.py): polski znak albo więcej polskich słów to polski, więcej angielskich to angielski, a krótkie „ok”
// nic nie mówi. Angielski program u osoby w Polsce też nic nie mówi o jej języku: wtedy odpowiedź jest w obu.
// Z treści zostaje sam język: przekaźnik jej nie zapisuje ani nie loguje.

// Kamil na serwerze nie odpowiada: co dalej, gdy to nie minie samo (przekaznik.js i slack.js).
export const DLUZEJ = 'Trwa to dłużej niż kilka minut? Daj znać osobie, która dodała Kamila.';
export const DLUZEJ_EN = 'Taking longer than a few minutes? Let the person who added Kamil know.';

const ANGIELSKIE = new Set(
  (
    'the and of for with from this that is are was be been have has had will would can could should please my your ' +
    "our we you it its in on at an by not what when where which who how all any send make me them their there connect"
  ).split(' '),
);
const POLSKIE = new Set(
  (
    'i w z na nie sie jest dla od po ze za ten ta te tego tej jak co czy oraz przez przy moje moj mi mnie jutro ' +
    'prosze zrob wyslij sprawdz napisz dzis juz tylko lub albo ma byc polacz'
  ).split(' '),
);
const Z_POLSKIM_ZNAKIEM = /[\p{L}\p{N}_]*[ąćęłńóśźż][\p{L}\p{N}_]*/giu;
const STREFY_POLSKI = ['Europe/Warsaw', 'Poland'];

/** Polskie słowo, a nie nazwa własna w środku zdania („send it to Łukasz”) ani „zł” przy kwocie. */
function polskieSlowo(tekst, m) {
  if (m[0].toLowerCase() === 'zł') return false;
  if (m[0][0] === m[0][0].toLowerCase()) return true;
  return /(?:^|[.!?])[^\p{L}\p{N}_]*$/u.test(tekst.slice(Math.max(0, m.index - 20), m.index));
}

/** 'pl', 'en' albo null: te słowa nie zdradzają języka. */
export function jezykTekstu(surowy) {
  const tekst = String(surowy || '')
    .slice(0, 4000)
    .replace(/<at[^>]*>.*?<\/at>/gis, ' ')
    .replace(/<[^>]*>/g, ' ') // znaczniki HTML z Teams, wzmianki i linki Slacka
    .replace(/https?:\/\/\S+/g, ' ')
    .trim();
  if ([...tekst.matchAll(Z_POLSKIM_ZNAKIEM)].some((m) => polskieSlowo(tekst, m))) return 'pl';
  const slowa = tekst.toLowerCase().match(/[a-z']+/g) || [];
  const en = slowa.filter((s) => ANGIELSKIE.has(s)).length;
  const pl = slowa.filter((s) => POLSKIE.has(s)).length;
  return en === pl ? null : en > pl ? 'en' : 'pl';
}

/** Język programu (`locale`) i strefa osoby: 'pl', 'en' albo null, gdy nie rozstrzygają. */
export function jezykProgramu(locale, strefa) {
  const l = String(locale || '').toLowerCase();
  if (l.startsWith('pl')) return 'pl';
  return l && !STREFY_POLSKI.includes(String(strefa || '')) ? 'en' : null;
}

/** Język osoby z aktywności Teams. Aktywność, która nic o nim nie mówi, zostaje przy polskim. */
export function jezykTeams(a) {
  const zeSlow = jezykTekstu(a?.text);
  if (zeSlow) return zeSlow;
  const info = (Array.isArray(a?.entities) ? a.entities : []).find((e) => e?.type === 'clientInfo') || {};
  const locale = a?.locale || info.locale;
  return locale ? jezykProgramu(locale, a?.localTimezone || info.timezone) : 'pl';
}

/** Tekst w języku osoby, a gdy go nie znamy, w obu: po polsku i pod spodem po angielsku. */
export function wJezyku(jezyk, pl, en) {
  if (jezyk === 'en') return en;
  return jezyk === 'pl' ? pl : `${pl}\n\n${en}`;
}
