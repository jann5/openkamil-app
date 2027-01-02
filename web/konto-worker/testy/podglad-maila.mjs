// Podgląd maili: node testy/podglad-maila.mjs PLIK.html [zmiany|przypomnienie]. Nic nie wysyła.
import { writeFileSync } from 'node:fs';
import { LOGO } from '../logo.js';
import { naHtml } from '../wyglad-maila.js';
import { mailCzeka, mailCzekaNaCisze, mailPrzypomnienie, mailUsuniete, mailZKodem, mailZKodemZmiany, mailZmieniony } from '../teksty.js';

const kafel = (m, jezyk, ciemny) => {
  const h = naHtml(m, jezyk, `data:image/png;base64,${LOGO}`).replace('@media(prefers-color-scheme:dark)', ciemny ? '@media all' : '@media not all');
  return `<iframe style="width:49%;height:${process.argv[3] === 'przypomnienie' ? 520 : 460}px;border:0" srcdoc="${h.replace(/&/g, '&amp;').replace(/"/g, '&quot;')}"></iframe>`;
};
const za7 = Date.now() + 7 * 24 * 3600_000;
const zmiany = j => [mailZKodemZmiany[j]('K7PX-M4QD'), mailZmieniony[j](), mailUsuniete[j](), mailCzeka[j].usun(za7, 'https://openkamil.com/'), mailCzeka[j].mail(za7, 'https://openkamil.com/'), mailCzekaNaCisze[j](za7 + 14 * 24 * 3600_000, 'https://openkamil.com/', 'Mac Studio')];
const proste = process.argv[3] === 'przypomnienie'
  ? j => mailPrzypomnienie[j](`https://openkamil.com/${j === 'pl' ? 'pl/' : ''}#pobierz`, 'https://openkamil.com/')
  : j => mailZKodem[j]('K7PX-M4QD');
const kafle = process.argv[3] === 'zmiany'
  ? zmiany('pl').flatMap((m, i) => [kafel(m, 'pl'), kafel(zmiany('en')[i], 'en')])
  : [kafel(proste('pl'), 'pl'), kafel(proste('en'), 'en'), kafel(proste('pl'), 'pl', true), kafel(proste('en'), 'en', true)];
writeFileSync(process.argv[2], `<!doctype html><meta charset="utf-8"><body style="margin:0">${kafle.join('')}`);
