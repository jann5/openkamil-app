// Czy okno uruchomionej aplikacji naprawdę pokazuje ekran Kamila (nie białą stronę): używa tego sprawdz_paczke_mac.sh.
//   node sprawdz_okno.js <port podglądu> <zrzut.png>   kod 0 = widać ekran, zrzut zapisany
//   node sprawdz_okno.js <port podglądu> --uruchom-ponownie   przycisk okna: aplikacja zamyka się jak z menu ikony i wstaje
'use strict';

const fs = require('node:fs');

const [port, zrzut] = process.argv.slice(2);
const EKRAN = `(() => {
  const r = document.querySelector('#root');
  return Boolean(r && r.childElementCount && document.body.innerText.trim().length > 20);
})()`;

async function main() {
  const strony = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
  const okno = strony.find((s) => s.type === 'page' && s.url.startsWith('http://127.0.0.1:47615/'));
  if (!okno) return false;
  const ws = new WebSocket(okno.webSocketDebuggerUrl);
  await new Promise((ok, nie) => {
    ws.onopen = ok;
    ws.onerror = nie;
  });
  let nr = 0;
  const wyslij = (method, params) =>
    new Promise((ok) => {
      const id = ++nr;
      ws.addEventListener('message', (e) => {
        const m = JSON.parse(e.data);
        if (m.id === id) ok(m.result || {});
      });
      ws.send(JSON.stringify({ id, method, params }));
    });
  if (zrzut === '--uruchom-ponownie') {
    // Odpowiedzi może już nie być: aplikacja od razu się zamyka.
    await Promise.race([
      wyslij('Runtime.evaluate', { expression: 'window.openkamil.uruchomPonownie()' }),
      new Promise((ok) => setTimeout(ok, 3000)),
    ]);
    return true;
  }
  const widac = (await wyslij('Runtime.evaluate', { expression: EKRAN, returnByValue: true })).result?.value === true;
  if (widac) {
    await new Promise((ok) => setTimeout(ok, 1000)); // animacja wejścia ekranu
    const { data } = await wyslij('Page.captureScreenshot', { format: 'png' });
    if (data) fs.writeFileSync(zrzut, Buffer.from(data, 'base64'));
  }
  ws.close();
  return widac;
}

setTimeout(() => process.exit(1), 10000).unref();
main().then(
  (ok) => process.exit(ok ? 0 : 1),
  () => process.exit(1),
);
