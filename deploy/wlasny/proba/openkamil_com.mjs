// openkamil.com na próbę: prawdziwy kod przekaźnika (deploy/przekaznik) i pliki wydania z podanego folderu, bez Cloudflare.
// Uruchom: node openkamil_com.mjs PORT KATALOG_WYDANIA [ADRES]. Dane przekaźnika żyją w pamięci tego procesu.
// Bez ADRESU słucha tylko 127.0.0.1. Na maszynie bez pośrednika kontener dochodzi do niego przez adres tej maszyny.
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { register } from 'node:module';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';

const [port, katalog, adres = '127.0.0.1'] = process.argv.slice(2);
const OTWARTE = 1;
const ZAMKNIETE = 3;

/** Serwerowa strona połączenia: to, czego przekaźnik używa z WebSocketa Workera, na zwykłym gnieździe TCP. */
class Polaczenie {
  readyState = OTWARTE;
  czeka = [];
  buf = Buffer.alloc(0);
  czesci = [];

  accept() {}
  serializeAttachment(a) {
    this.a = structuredClone(a);
  }
  deserializeAttachment() {
    return this.a;
  }
  send(tekst) {
    if (this.readyState !== OTWARTE) throw new Error('połączenie zamknięte');
    this.ramka(1, Buffer.from(tekst));
  }
  close(kod = 1000, powod = '') {
    if (this.readyState !== OTWARTE) return;
    const b = Buffer.alloc(2);
    b.writeUInt16BE(kod);
    this.ramka(8, Buffer.concat([b, Buffer.from(powod)]));
    this.koniec();
  }
  ramka(typ, tresc) {
    const n = tresc.length;
    const glowa = n < 126 ? Buffer.from([0x80 | typ, n]) : n < 65536 ? Buffer.from([0x80 | typ, 126, n >> 8, n & 255]) : Buffer.alloc(10);
    if (n >= 65536) {
      glowa[0] = 0x80 | typ;
      glowa[1] = 127;
      glowa.writeBigUInt64BE(BigInt(n), 2);
    }
    const calosc = Buffer.concat([glowa, tresc]);
    if (this.tcp) this.tcp.write(calosc);
    else this.czeka.push(calosc);
  }
  podlacz(tcp, reszta) {
    this.tcp = tcp;
    for (const r of this.czeka) tcp.write(r);
    if (this.readyState !== OTWARTE) tcp.end();
    tcp.on('data', (d) => this.odbierz(d));
    tcp.on('error', () => this.koniec());
    tcp.on('close', () => this.koniec());
    if (reszta.length) this.odbierz(reszta);
  }
  koniec() {
    if (this.readyState === ZAMKNIETE) return;
    this.readyState = ZAMKNIETE;
    this.tcp?.end();
    this.poKoncu?.();
  }
  odbierz(d) {
    this.buf = Buffer.concat([this.buf, d]);
    while (this.buf.length >= 2) {
      const [a, b] = this.buf;
      let n = b & 127;
      let od = 2;
      if (n === 126) {
        if (this.buf.length < 4) return;
        n = this.buf.readUInt16BE(2);
        od = 4;
      } else if (n === 127) {
        if (this.buf.length < 10) return;
        n = Number(this.buf.readBigUInt64BE(2));
        od = 10;
      }
      if (this.buf.length < od + 4 + n) return;
      const maska = this.buf.subarray(od, od + 4);
      const tresc = Buffer.from(this.buf.subarray(od + 4, od + 4 + n));
      for (let i = 0; i < n; i++) tresc[i] ^= maska[i & 3];
      this.buf = this.buf.subarray(od + 4 + n);
      const typ = a & 15;
      if (typ === 8) this.koniec();
      else if (typ === 9) this.ramka(10, tresc);
      else if (typ < 3) {
        this.czesci.push(tresc);
        if (!(a & 128)) continue;
        const tekst = Buffer.concat(this.czesci).toString();
        this.czesci = [];
        this.poWiadomosci?.(tekst);
      }
    }
  }
}

globalThis.WebSocket = { OPEN: OTWARTE };
globalThis.WebSocketPair = class {
  constructor() {
    this[1] = new Polaczenie();
    this[0] = { druga: this[1] };
  }
};
globalThis.WebSocketRequestResponsePair = class {};
const Zwykla = globalThis.Response;
globalThis.Response = class extends Zwykla {
  constructor(tresc, opcje = {}) {
    super(tresc, opcje.status === 101 ? {} : opcje); // Node nie zna odpowiedzi 101
    this.webSocket = opcje.webSocket;
  }
};
const klasa = 'export class DurableObject { constructor(ctx, env) { this.ctx = ctx; this.env = env; } }';
register(
  `data:text/javascript,${encodeURIComponent(`export async function resolve(s, c, next) {
    if (s === 'cloudflare:workers') return { url: 'data:text/javascript,${encodeURIComponent(klasa)}', shortCircuit: true };
    return next(s, c);
  }`)}`,
);
const { Przekaznik, przekaznik } = await import('../../przekaznik/przekaznik.js');
const { plikSerwera } = await import('../pliki.js');

const obiekty = new Map();
const ns = {
  jurisdiction: () => ns,
  idFromName: (name) => ({ name }),
  get({ name }) {
    if (!obiekty.has(name)) obiekty.set(name, obiekt());
    return obiekty.get(name);
  },
};
const env = { PRZEKAZNIK: ns };

function obiekt() {
  const db = new DatabaseSync(':memory:');
  const gniazda = new Map();
  let budzik;
  let o;
  const ctx = {
    storage: {
      sql: { exec: (q, ...p) => ((w) => ({ toArray: () => w }))(db.prepare(q).all(...p)) },
      setAlarm: async (t) => {
        clearTimeout(budzik);
        budzik = setTimeout(() => o.alarm(), Math.max(0, t - Date.now()));
      },
      deleteAll: async () => {
        for (const { name } of db.prepare("SELECT name FROM sqlite_master WHERE type = 'table'").all()) db.exec(`DROP TABLE ${name}`);
      },
    },
    blockConcurrencyWhile: (f) => f(),
    setWebSocketAutoResponse() {},
    acceptWebSocket(ws, tagi) {
      gniazda.set(ws, { tagi, ping: null });
      ws.poWiadomosci = (t) => {
        if (t !== 'ping') return o.webSocketMessage(ws, t);
        gniazda.get(ws).ping = new Date();
        ws.send('pong');
      };
      ws.poKoncu = async () => {
        await o.webSocketClose(ws);
        gniazda.delete(ws);
      };
    },
    getWebSockets: (tag) => [...gniazda].filter(([, g]) => !tag || g.tagi.includes(tag)).map(([ws]) => ws),
    getTags: (ws) => gniazda.get(ws)?.tagi || [],
    getWebSocketAutoResponseTimestamp: (ws) => gniazda.get(ws)?.ping,
  };
  o = new Przekaznik(ctx, env);
  return o;
}

async function odpowiedz(req, naglowki, tresc) {
  const url = new URL(req.url, `http://127.0.0.1:${port}`);
  const plik = plikSerwera(url.pathname);
  if (plik) {
    const dane = await readFile(join(katalog, plik[0].replace(/^serwer\//, ''))).catch(() => null);
    return dane ? new Response(dane, { headers: { 'content-type': plik[1] } }) : new Response('Nie ma.', { status: 404 });
  }
  return przekaznik(new Request(url, { method: req.method, headers: naglowki, body: tresc }), env);
}

const naglowki = (req) => ({ ...req.headers, 'cf-connecting-ip': '203.0.113.7' });
const serwer = createServer(async (req, res) => {
  const czesci = [];
  for await (const c of req) czesci.push(c);
  const tresc = czesci.length ? Buffer.concat(czesci) : undefined;
  const r = (await odpowiedz(req, naglowki(req), tresc)) || new Response('Nie ma.', { status: 404 });
  console.log(req.method, req.url.replace(/[0-9a-f]{64}/, (x) => `${x.slice(0, 8)}…`).split('?')[0], r.status);
  res.writeHead(r.status, Object.fromEntries(r.headers));
  res.end(Buffer.from(await r.arrayBuffer()));
});
serwer.on('upgrade', async (req, tcp, reszta) => {
  const r = await przekaznik(new Request(new URL(req.url, `http://127.0.0.1:${port}`), { headers: naglowki(req) }), env);
  console.log('WS', new URL(req.url, 'http://x').searchParams.get('rola'), r.webSocket ? 101 : r.status);
  if (!r.webSocket) return tcp.end(`HTTP/1.1 ${r.status} Odmowa\r\ncontent-length: 0\r\nconnection: close\r\n\r\n`);
  const zgoda = createHash('sha1').update(`${req.headers['sec-websocket-key']}258EAFA5-E914-47DA-95CA-C5AB0DC85B11`).digest('base64');
  tcp.write(`HTTP/1.1 101 Switching Protocols\r\nupgrade: websocket\r\nconnection: Upgrade\r\nsec-websocket-accept: ${zgoda}\r\n\r\n`);
  r.webSocket.druga.podlacz(tcp, reszta);
});
serwer.listen(Number(port), adres, () => console.log('gotowe'));
