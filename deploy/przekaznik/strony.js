// Wspólny wygląd stron, które człowiek widzi w przeglądarce przy dodawaniu Kamila (slack_strony.js, teams_strony.js).
// Każda mówi, co się stało, i ma następny krok. Język z przeglądarki (Accept-Language): polski, gdy jest na jej liście
// albo gdy jej nie podała, inaczej angielski.
export const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

const DO_APLIKACJI = { href: 'openkamil://otworz', pl: 'Otwórz OpenKamil', en: 'Open OpenKamil' };

const STYL = `*{box-sizing:border-box}
body{margin:0;min-height:100vh;min-height:100dvh;display:grid;grid-template-columns:minmax(0,1fr);place-items:center;font-family:system-ui,-apple-system,sans-serif;background:#f4efe6;color:#14172b}
main{width:calc(100% - 32px);max-width:480px;margin:16px;padding:40px;background:#fff;border-radius:24px;box-shadow:0 20px 60px #0001;text-align:center;overflow-wrap:anywhere}
h1{font-size:28px;line-height:1.2;margin:0 0 12px;text-wrap:balance}p{font-size:17px;line-height:1.5;color:#444a60;margin:0;text-wrap:pretty}
.btn{display:block;width:fit-content;max-width:100%;margin:24px auto 0;padding:14px 28px;border-radius:12px;background:#14172b;color:#fff;text-decoration:none;font-weight:600;font-size:17px;line-height:1.3}
ol{margin:24px 0 0;padding-left:24px;text-align:left;font-size:17px;line-height:1.5;color:#444a60}li{text-wrap:pretty}li+li{margin-top:12px}
.cicho{margin-top:24px;font-size:15px}p a,li a{color:#14172b;text-underline-offset:3px}
.kroki .btn{width:auto}.btn+.btn{margin-top:12px}.btn:focus-visible{outline:3px solid #4b53bc;outline-offset:3px}
code{display:inline-block;font-size:18px;letter-spacing:1px;white-space:nowrap;color:#14172b;background:#f4efe6;padding:2px 10px;border-radius:8px}
@media(max-width:480px){main{padding:32px 24px}h1{font-size:25px}.kroki .btn{padding:14px 12px}}`;

export function poAngielsku(req) {
  const jezyki = req.headers.get('accept-language') || '';
  return Boolean(jezyki) && !/(^|[,\s])pl\b/i.test(jezyki);
}

/**
 * `tresc` to gotowy HTML (nazwy od ludzi przez `esc`), reszta to zwykły tekst.
 * `przyciski`: [{href, tekst}]. Kilka przycisków to kolejne kroki na tej stronie, więc otwierają się obok niej.
 * `lista`: gotowy HTML kolejnych punktów pod treścią, `dopisek`: gotowy HTML cichego zdania pod przyciskami.
 * `samaPoS`: po tylu sekundach strona sama otwiera pierwszy przycisk.
 */
export function strona(en, tytul, tresc, przyciski = [], { status = 200, samaPoS = 0, naglowki = {}, lista = [], dopisek = '' } = {}) {
  const dalej = samaPoS ? `<meta http-equiv="refresh" content="${samaPoS};url=${esc(przyciski[0].href)}">` : '';
  const kroki = przyciski.length > 1;
  const obok = kroki ? ' target="_blank" rel="noopener"' : '';
  const btn = przyciski.map((p) => `<a class="btn" href="${esc(p.href)}"${obok}>${esc(p.tekst)}</a>`).join('');
  const punkty = lista.length ? `<ol>${lista.map((p) => `<li>${p}</li>`).join('')}</ol>` : '';
  const cicho = dopisek ? `<p class="cicho">${dopisek}</p>` : '';
  const html = `<!doctype html><html lang="${en ? 'en' : 'pl'}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">${dalej}<title>${esc(tytul)} · OpenKamil</title>
<style>${STYL}</style></head>
<body><main${kroki ? ' class="kroki"' : ''}><h1>${esc(tytul)}</h1><p>${tresc}</p>${punkty}${btn}${cicho}</main></body></html>`;
  return new Response(html, {
    status,
    headers: {
      'content-type': 'text/html; charset=utf-8',
      'cache-control': 'no-store',
      'x-robots-tag': 'noindex',
      vary: 'accept-language',
      ...naglowki,
    },
  });
}

/** Nazwa przycisku w cudzysłowie i liczba z jednostką nie łamią się w pół. */
const razem = (t) => t.replace(/[„“][^”]*”|\d+ (?:s|min)\b/g, (x) => x.replaceAll(' ', '\u00a0'));

/**
 * Strona ze spisu: {status, pl: [tytuł, treść], en: [tytuł, treść], czekaj}. Następny krok to powrót do aplikacji,
 * a przy `czekaj` samo odczekanie (aplikacja nic by wtedy nie pomogła). `{ile}` w treści: na jak długo.
 */
export function zeSpisu(req, s, { ile = '', naglowki } = {}) {
  const en = poAngielsku(req);
  const [tytul, tresc] = en ? s.en : s.pl;
  const przyciski = s.czekaj ? [] : [{ href: DO_APLIKACJI.href, tekst: en ? DO_APLIKACJI.en : DO_APLIKACJI.pl }];
  return strona(en, tytul, esc(razem(tresc.replace('{ile}', ile))), przyciski, { status: s.status, naglowki });
}
