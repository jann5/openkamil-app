// Dane przekaźnika w UE: pokoje i rejestry Slacka i Teams to Durable Objects w jurysdykcji 'eu' (Cloudflare trzyma
// je i uruchamia tylko w UE). Obiekt w UE to inny obiekt niż wcześniejszy obiekt o tej samej nazwie bez jurysdykcji,
// więc przy pierwszym uruchomieniu obiekt w UE sam bierze dane ze starego:
// - pokój bierze wszystko (token komputera, kolejkę, rozmowy Teams), a stary pokój czyści się od razu;
// - rejestr kopiuje tabele i zapamiętuje, że już to zrobił. Stara kopia rejestru (same identyfikatory, bez treści)
//   zostaje jako zapas na wypadek cofnięcia wersji Workera, dopóki USUN_STARE_REJESTRY jest false.
export const JURYSDYKCJA = 'eu';
export const USUN_STARE_REJESTRY = false;

/** Obiekt o tej nazwie w UE. */
export function wUe(ns, nazwa) {
  const eu = ns.jurisdiction(JURYSDYKCJA);
  return eu.get(eu.idFromName(nazwa));
}

/** Czy `ctx` to stary obiekt o tej nazwie (bez jurysdykcji). Bez identyfikatora (testy): nie. */
export function stary(ctx, ns, nazwa) {
  return Boolean(ctx.id?.equals && ns?.idFromName && nazwa && ctx.id.equals(ns.idFromName(nazwa)));
}

/** Wiersze tabel tego obiektu (tylko istniejących), albo null, gdy nie ma żadnej. */
export function tabele(sql, nazwy) {
  const sa = new Set(sql.exec("SELECT name FROM sqlite_master WHERE type = 'table'").toArray().map((w) => w.name));
  if (!nazwy.some((t) => sa.has(t))) return null;
  const dane = {};
  for (const t of nazwy) if (sa.has(t)) dane[t] = sql.exec(`SELECT * FROM ${t}`).toArray();
  return dane;
}

/** Wiersze ze starego obiektu; istniejące już w UE (ten sam klucz) zostają. Nazwy tabel to stałe z kodu. */
export function wstaw(sql, tabela, wiersze) {
  for (const w of wiersze || []) {
    const kol = Object.keys(w);
    if (!kol.length) continue;
    sql.exec(`INSERT OR IGNORE INTO ${tabela} (${kol.join(', ')}) VALUES (${kol.map(() => '?').join(', ')})`, ...kol.map((k) => w[k]));
  }
}

/** Rejestr w UE: raz kopiuje tabele ze starego rejestru (konstruktor, przed pierwszym zapytaniem). */
export async function przeniesRejestr(ctx, ns, nazwa, nazwyTabel) {
  if (!ctx.id?.equals || !ns?.jurisdiction || stary(ctx, ns, nazwa)) return;
  const sql = ctx.storage.sql;
  sql.exec('CREATE TABLE IF NOT EXISTS ue (k TEXT PRIMARY KEY)');
  const jest = (k) => sql.exec('SELECT 1 FROM ue WHERE k = ?', k).toArray().length > 0;
  const poprzedni = ns.get(ns.idFromName(nazwa));
  if (!jest('przeniesione')) {
    const dane = await poprzedni.kopiaDoUe();
    for (const t of nazwyTabel) wstaw(sql, t, dane?.[t]);
    sql.exec("INSERT INTO ue (k) VALUES ('przeniesione')");
  }
  if (USUN_STARE_REJESTRY && !jest('stary_usuniety')) {
    await poprzedni.usunPoPrzeniesieniu();
    sql.exec("INSERT INTO ue (k) VALUES ('stary_usuniety')");
  }
}
