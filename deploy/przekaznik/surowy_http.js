// Zapytanie HTTPS pod adres dokładnie taki, jaki przyszedł.
//
// `fetch` w Workerze zamienia w adresie ' na %27 (sprawdzone na workerd 2026-12-08), a Microsoft odrzuca wtedy prośbę
// o plik z Teams (bots-filesv4: „Use each URL exactly as received”). Takie adresy idą więc przez zwykłe połączenie TLS.
// Reszta idzie przez `fetch`.

const MAX_NAGLOWKI = 64 * 1024;
const enc = new TextEncoder();
const latin = new TextDecoder('latin1');

const gniazdoTls = async (host) => {
  const { connect } = await import('cloudflare:sockets');
  return connect({ hostname: host, port: 443 }, { secureTransport: 'on', allowHalfOpen: true });
};

/** Czy `fetch` zmieniłby ten adres, choć da się go wysłać bez zmian. */
export const trzebaSurowo = (adres) => /^[\x21-\x7e]+$/.test(adres) && !adres.includes('#') && new URL(adres).href !== adres;

/** GET bez przekierowań, a z `tresc` (strumień) PUT. Zwraca Response ze strumieniem, jak `fetch` z redirect: 'manual'. */
export async function pobierzSurowo(adres, naglowki, polacz = gniazdoTls, tresc = null) {
  const [, host, sciezka] = /^https:\/\/([^/?#]+)(\/[\x21-\x7e]*)$/i.exec(adres) || [];
  if (!host || host.toLowerCase() !== new URL(adres).hostname) throw new Error('zły adres');
  const g = await polacz(host);
  const czytnik = g.readable.getReader();
  let bufor = new Uint8Array(0);
  const zamknij = async () => {
    await Promise.allSettled([czytnik.cancel(), g.close()]);
  };
  const doczytaj = async () => {
    const { value, done } = await czytnik.read();
    if (done) return false;
    const razem = new Uint8Array(bufor.length + value.length);
    razem.set(bufor);
    razem.set(value, bufor.length);
    bufor = razem;
    return true;
  };
  const wez = (n) => {
    const x = bufor.slice(0, n);
    bufor = bufor.subarray(n);
    return x;
  };
  /** Tekst do `koniec`, bez niego. */
  const doZnaku = async (koniec) => {
    for (;;) {
      const i = latin.decode(bufor).indexOf(koniec);
      if (i >= 0) return latin.decode(wez(i + koniec.length)).slice(0, i);
      if (bufor.length > MAX_NAGLOWKI || !(await doczytaj())) throw new Error('urwana odpowiedź');
    }
  };

  try {
    const linie = Object.entries({ ...naglowki, host, accept: '*/*', connection: 'close' }).map(([k, v]) => `${k}: ${v}\r\n`);
    const pisarz = g.writable.getWriter();
    await pisarz.write(enc.encode(`${tresc ? 'PUT' : 'GET'} ${sciezka} HTTP/1.1\r\n${linie.join('')}\r\n`));
    pisarz.releaseLock();
    if (tresc) await tresc.pipeTo(g.writable, { preventClose: true });

    let status, headers;
    do {
      const [pierwsza, ...reszta] = (await doZnaku('\r\n\r\n')).split('\r\n');
      status = Number(/^HTTP\/1\.[01] (\d{3})/.exec(pierwsza)?.[1]);
      if (!status) throw new Error('zła odpowiedź');
      headers = new Headers(reszta.map((l) => [l.slice(0, l.indexOf(':')).trim(), l.slice(l.indexOf(':') + 1).trim()]));
    } while (status < 200);
    if (status === 204 || status === 304 || (status >= 300 && status < 400)) {
      await zamknij();
      return new Response(null, { status, headers });
    }

    const wKawalkach = /chunked/i.test(headers.get('transfer-encoding') || '');
    const dlugosc = headers.get('content-length');
    let zostalo = wKawalkach ? 0 : dlugosc === null ? Infinity : Number(dlugosc);
    const body = new ReadableStream({
      async pull(s) {
        try {
          if (wKawalkach && !zostalo) {
            zostalo = parseInt(await doZnaku('\r\n'), 16);
            if (Number.isNaN(zostalo)) throw new Error('zła odpowiedź');
          }
          if (!zostalo) {
            await zamknij();
            return s.close();
          }
          if (!bufor.length && !(await doczytaj())) {
            if (zostalo !== Infinity) throw new Error('urwana odpowiedź'); // pół pliku to nie plik
            await zamknij();
            return s.close();
          }
          const porcja = wez(Math.min(zostalo, bufor.length));
          zostalo -= porcja.length;
          if (wKawalkach && !zostalo) await doZnaku('\r\n');
          s.enqueue(porcja);
        } catch (e) {
          await zamknij();
          s.error(e);
        }
      },
      cancel: zamknij,
    });
    return new Response(body, { status, headers });
  } catch (e) {
    await zamknij();
    throw e;
  }
}
