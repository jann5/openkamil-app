// Sztuczne otoczenie: D1 na node:sqlite i poczta w pamięci. Nic nie wychodzi do sieci.

import { DatabaseSync } from 'node:sqlite';
import { readFileSync, readdirSync } from 'node:fs';
import { generateKeyPairSync, randomBytes, sign, verify } from 'node:crypto';
import { coGodzine, obsluz } from '../worker.js';

export const MIN = 60_000;
export const DOBA = 24 * 60 * MIN;

function baza() {
  const db = new DatabaseSync(':memory:');
  db.exec('PRAGMA foreign_keys = ON');
  const migracje = new URL('../migrations/', import.meta.url);
  for (const m of readdirSync(migracje).sort()) db.exec(readFileSync(new URL(m, migracje), 'utf8'));
  const zapytanie = (sql, p = []) => ({
    bind: (...x) => zapytanie(sql, x),
    first: async () => db.prepare(sql).get(...p) ?? null,
    all: async () => ({ results: db.prepare(sql).all(...p) }),
    run: async () => {
      if (/RETURNING/.test(sql)) return { results: db.prepare(sql).all(...p), meta: {} };
      return { results: [], meta: { changes: Number(db.prepare(sql).run(...p).changes) } };
    },
  });
  return {
    db,
    prepare: sql => zapytanie(sql),
    async batch(l) {
      db.exec('BEGIN');
      try {
        const w = [];
        for (const z of l) w.push(await z.run());
        db.exec('COMMIT');
        return w;
      } catch (e) {
        db.exec('ROLLBACK');
        throw e;
      }
    },
  };
}

export class Swiat {
  constructor(env = {}) {
    this.teraz = Date.UTC(2026, 11, 26, 10);
    this.maile = [];
    this.poczta = 0; // ile kolejnych wysyłek ma się nie udać
    this.env = {
      KONTO: 'wlaczone', SEKRET: 's'.repeat(40), STRONA_URL: 'https://openkamil.com', POCZTA_OD: 'konto@openkamil.com', BAZA: baza(),
      POCZTA: { send: async m => { if (this.poczta > 0) { this.poczta -= 1; throw Object.assign(new Error('x'), { code: 'E_ATRAPA' }); } this.maile.push(m); } },
      ...env,
    };
  }

  async zapytaj(metoda, sciezka, dane, { sesja, ip = '203.0.113.5', naglowki = {} } = {}) {
    const r = await obsluz(new Request(`https://openkamil.com/konto/${sciezka}`, {
      method: metoda,
      headers: { 'x-openkamil': '1', 'cf-connecting-ip': ip, ...(sesja ? { authorization: `Bearer ${sesja}` } : {}), ...naglowki },
      ...(dane ? { body: JSON.stringify(dane) } : {}),
    }), this.env, this.teraz);
    return { status: r.status, ...(await r.json()) };
  }

  kod(email, opcje) { return this.zapytaj('POST', 'kod', { email, jezyk: 'pl', ...opcje?.dane }, opcje); }
  zMaila(nr = -1) { return /[2-9A-Z]{4}-[2-9A-Z]{4}/.exec(this.maile.at(nr).text)[0]; }
  wejdz(proba, kod, u, opcje) { return this.zapytaj('POST', 'wejscie', { proba, kod, urzadzenie: u }, opcje); }

  async zaloguj(email, u, opcje) {
    const { proba } = await this.kod(email, opcje);
    const w = await this.wejdz(proba, this.zMaila(), u, opcje);
    this.teraz += 11 * MIN;
    return w;
  }

  ile(tabela, warunek = '1') { return this.env.BAZA.db.prepare(`SELECT COUNT(*) AS n FROM ${tabela} WHERE ${warunek}`).get().n; }
  porzadki() { return coGodzine(this.env, this.teraz); }
}

/** Telefon z kluczem, którego konto nie zna. Podpis: numer jednorazowy i co podpisano. */
export class Telefon {
  constructor() { Object.assign(this, generateKeyPairSync('ed25519')); }

  odlacza(kogo, komputer, nr = randomBytes(8).toString('hex')) {
    return `${nr}.${sign(null, Buffer.from(`odlacz.${komputer}.${kogo}.${nr}`), this.privateKey).toString('base64url')}`;
  }
}

/** Reguła komputera z gałęzi 5 w najkrótszej postaci: konto może kłamać, więc usuwa tylko ważny podpis z własnej listy zaufanych. */
export class Komputer {
  constructor(swiat, wejscie) { Object.assign(this, { swiat, ...wejscie, zaufane: new Map(), zuzyte: new Set() }); }

  ufa(id, telefon) { this.zaufane.set(id, { klucz: telefon.publicKey, wstrzymany: false }); }

  podpisane(kogo, podpis) {
    const [nr, reszta = ''] = (podpis || '').split('.');
    if (this.zuzyte.has(nr)) return false;
    const tresc = Buffer.from(`odlacz.${this.urzadzenie}.${kogo}.${nr}`);
    const ok = [...this.zaufane.values()].some(t => !t.wstrzymany && verify(null, tresc, t.klucz, Buffer.from(reszta, 'base64url')));
    if (ok) this.zuzyte.add(nr);
    return ok;
  }

  async pyta() {
    const w = await this.swiat.zapytaj('GET', 'stan', null, { sesja: this.sesja });
    // Najpierw podpisane, żeby wstrzymanie podpisującego nie unieważniło jego podpisu.
    for (const o of w.odlaczone) if (this.zaufane.has(o.id) && this.podpisane(o.id, o.podpis)) this.zaufane.delete(o.id);
    for (const o of w.odlaczone) if (this.zaufane.has(o.id)) this.zaufane.get(o.id).wstrzymany = true;
    return w;
  }

  wpuszcza(id) { return this.zaufane.has(id) && !this.zaufane.get(id).wstrzymany; }
  pozwalaZatrzymac(id) { return this.zaufane.has(id); }
}

export const urzadzenie = (nazwa, rodzaj = 'telefon', kamil = false) => ({ znak: randomBytes(32).toString('hex'), nazwa, rodzaj, kamil });

/** Komputer z kluczem do potwierdzeń, tak jak podpisuje nim aplikacja: r i s obok siebie, bez DER. */
export class Mac {
  constructor(nazwa) {
    const { publicKey, privateKey } = generateKeyPairSync('ec', { namedCurve: 'P-256' });
    const { x, y } = publicKey.export({ format: 'jwk' });
    this.klucz = privateKey;
    this.opis = { ...urzadzenie(nazwa, 'komputer', true), klucz: Buffer.concat([Buffer.from([4]), Buffer.from(x, 'base64url'), Buffer.from(y, 'base64url')]).toString('base64url') };
  }

  podpisz(co, urzadzenieId, numer, mail) {
    return sign('sha256', Buffer.from(`openkamil-konto|1|${co}|${urzadzenieId}|${numer}|${mail}`), { key: this.klucz, dsaEncoding: 'ieee-p1363' }).toString('base64url');
  }

  /** Dowód, że komputer działa, czasem z decyzją o prośbie. Bez sesji, więc działa też po odłączeniu i wylogowaniu. */
  async zyje(s, decyzja = '', p = {}, jak = {}) {
    const klucz = this.opis.klucz;
    const numer = jak.numer ?? (await s.zapytaj('POST', 'zyje/numer', { klucz })).numer;
    const tresc = `openkamil-zyje|1|${numer}|${decyzja}|${p.konto ?? ''}|${p.od ?? ''}`;
    const podpis = sign('sha256', Buffer.from(tresc), { key: this.klucz, dsaEncoding: 'ieee-p1363' }).toString('base64url');
    return s.zapytaj('POST', 'zyje', { klucz, numer, podpis, jezyk: 'pl', ...(decyzja ? { decyzja, konto: p.konto, od: p.od } : {}), ...jak.zamiast });
  }

  async zaloguj(s, email) { Object.assign(this, await s.zaloguj(email, this.opis)); return this; }

  /** Świeża zgoda na jedną rzecz. */
  async zgoda(s, co, mail) {
    const { numer, urzadzenie: id } = await s.zapytaj('POST', 'zgoda', { co }, { sesja: this.sesja });
    return { numer, podpis: this.podpisz(co, id, numer, mail) };
  }
}
