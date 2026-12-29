// Jednorazowo po wgraniu przekaźnika z budzikiem: budzi wszystkie pokoje z danymi, żeby każdy skasował to, co po
// terminie, i nastawił sobie budzik (sprzatanie.js). Lista obiektów z API Cloudflare to same numery, a wynik to same
// liczby: skrypt nie widzi treści i nic nikomu nie wysyła. Można go uruchomić ponownie, wtedy jest sprawdzeniem.
//
//   node deploy/przekaznik/obudz_pokoje.mjs --policz                  ile jest obiektów (nikogo nie budzi)
//   node deploy/przekaznik/obudz_pokoje.mjs --klucz-z-pliku PLIK      budzi; w pliku ta sama treść co w SPRZATANIE_KLUCZ
//
// Konto: zalogowany wrangler albo CLOUDFLARE_API_TOKEN z prawem „Workers Scripts Read”. Kilka kont: CLOUDFLARE_ACCOUNT_ID.
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const API = 'https://api.cloudflare.com/client/v4';
const PACZKA = 100; // sprzatanie.js MAX_OBIEKTOW

async function api(sciezka, token) {
  const r = await fetch(`${API}${sciezka}`, { headers: { authorization: `Bearer ${token}` } });
  const o = await r.json().catch(() => null);
  if (!r.ok || !o?.success) throw new Error(`Cloudflare odmówił (${r.status}) przy ${sciezka.split('?')[0].replace(/[0-9a-f]{32}/g, '…')}: ${o?.errors?.[0]?.message || 'brak opisu'}`);
  return o;
}

/** Numery obiektów klasy Przekaznik, które mają jakieś dane. */
export async function obiektyZDanymi(token, { konto = '', worker = 'openkamil-podglad', klasa = 'Przekaznik' } = {}) {
  if (!konto) {
    const konta = (await api('/accounts', token)).result;
    if (konta.length !== 1) throw new Error(`Widzę ${konta.length} kont. Podaj właściwe w CLOUDFLARE_ACCOUNT_ID.`);
    konto = konta[0].id;
  }
  const dane = `/accounts/${konto}/workers/durable_objects/namespaces`;
  const pasuje = (await api(`${dane}?per_page=1000`, token)).result.filter((n) => n.script === worker && n.class === klasa);
  if (pasuje.length !== 1) throw new Error(`Obiektów ${klasa} w ${worker} nie znalazłem jednoznacznie (${pasuje.length}).`);
  const numery = [];
  let wszystkie = 0;
  let cursor = '';
  do {
    const o = await api(`${dane}/${pasuje[0].id}/objects?limit=1000${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`, token);
    wszystkie += o.result.length;
    numery.push(...o.result.filter((x) => x.hasStoredData !== false).map((x) => x.id));
    cursor = o.result.length ? o.result_info?.cursor || '' : '';
  } while (cursor);
  return { wszystkie, numery };
}

/** Budzi pokoje paczkami. Zwraca sumę liczb z każdej paczki. */
export async function obudz(numery, klucz, adres) {
  const razem = { obiekty: 0, pokoje: 0, skasowane: 0, czeka: 0, bez_budzika: 0, bledy: 0 };
  for (let i = 0; i < numery.length; i += PACZKA) {
    const r = await fetch(`${adres}/przekaznik/sprzatanie`, {
      method: 'POST',
      headers: { authorization: `Bearer ${klucz}`, 'content-type': 'application/json' },
      body: JSON.stringify({ obiekty: numery.slice(i, i + PACZKA) }),
    });
    if (r.status === 404) throw new Error('Przekaźnik nie zna tego klucza: ustaw sekret SPRZATANIE_KLUCZ (co najmniej 32 znaki) i sprawdź, czy wgrana jest nowa wersja.');
    if (!r.ok) throw new Error(`Przekaźnik odpowiedział ${r.status}. Zrobione do tej pory: ${JSON.stringify(razem)}. Uruchom jeszcze raz.`);
    const o = await r.json();
    for (const k of Object.keys(razem)) razem[k] += o[k];
  }
  return razem;
}

async function main(argumenty) {
  const po = (nazwa) => (argumenty.includes(nazwa) ? argumenty[argumenty.indexOf(nazwa) + 1] : '');
  const tylkoPolicz = argumenty.includes('--policz');
  const plik = po('--klucz-z-pliku');
  if (!tylkoPolicz && !plik) throw new Error('Podaj --policz albo --klucz-z-pliku PLIK.');
  const token = process.env.CLOUDFLARE_API_TOKEN || JSON.parse(execFileSync('npx', ['-y', 'wrangler', 'auth', 'token', '--json'], { stdio: ['ignore', 'pipe', 'ignore'] })).token;
  const { wszystkie, numery } = await obiektyZDanymi(token, { konto: process.env.CLOUDFLARE_ACCOUNT_ID });
  console.log(`Obiekty na liście: ${wszystkie}, z danymi: ${numery.length}.`);
  if (tylkoPolicz) return;
  const w = await obudz(numery, readFileSync(plik, 'utf8').trim(), po('--adres') || 'https://openkamil.com');
  console.log(`Pokoje: ${w.pokoje}. Skasowane po terminie: ${w.skasowane}. Czeka w terminie: ${w.czeka}. Pokoje z kolejką bez budzika: ${w.bez_budzika}. Błędy: ${w.bledy}.`);
  if (w.bledy || w.bez_budzika) process.exitCode = 1;
}

if (import.meta.url === pathToFileURL(process.argv[1] || '').href) {
  main(process.argv.slice(2)).catch((e) => {
    console.error(e.message);
    process.exitCode = 1;
  });
}
