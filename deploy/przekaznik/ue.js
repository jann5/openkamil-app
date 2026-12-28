// Dane przekaźnika w UE: pokoje i rejestry Slacka i Teams to Durable Objects w jurysdykcji 'eu' (Cloudflare trzyma
// je i uruchamia tylko w UE). Obiekt w UE to inny obiekt niż wcześniejszy obiekt o tej samej nazwie bez jurysdykcji,
// więc przy pierwszym uruchomieniu obiekt w UE sam bierze dane ze starego:
// - pokój bierze wszystko (token komputera, kolejkę, rozmowy Teams), a stary pokój czyści się od razu;
// - rejestr kopiuje tabele i zapamiętuje, że już to zrobił. Dopiero po udanej kopii kasuje stary rejestr (też raz,
//   przy pierwszym użyciu rejestru po wdrożeniu). Wersja Workera sprzed przeniesienia do UE nie ma już po tym danych,
//   więc cofnięcie do niej zaczyna z pustym rejestrem. Stary rejestr zostaje, gdy ma wiersze nowsze niż przeniesienie
//   (po cofnięciu ktoś do niego pisał). Nieudane albo zawieszone kasowanie nie zatrzymuje rejestru, próbuje je następny start.
export const JURYSDYKCJA = 'eu';
export const USUN_STARE_REJESTRY = true;
// Przed tą chwilą nowego kodu nie było na Cloudflare: początek wgrywania wersji 2fdad8e2 (#150) według dziennika
// wranglera z 19.12.2026 (01:50:16 UTC; „Current Version ID” o 01:50:22). `czas` w rejestrach to Date.now().
export const OD_PRZENIESIENIA = Date.parse('2026-12-19T01:50:16Z');

// Cloudflare resetuje obiekt, którego start trwa ponad 30 s, więc na kasowanie czekamy krócej.
export const LIMIT_KASOWANIA_MS = 10_000;

async function wLimicie(obietnica, ms) {
  let stoper;
  const za_dlugo = new Promise((_, odrzuc) => (stoper = setTimeout(() => odrzuc(new Error('za długo')), ms)));
  try {
    return await Promise.race([obietnica, za_dlugo]);
  } finally {
    clearTimeout(stoper);
  }
}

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
    const kasuj = async () => {
      // Nowsze wiersze mogła dopisać tylko cofnięta wersja. Nie dokopiowujemy ich: mogłyby przywrócić odłączonych w UE.
      // `kody` Teams nie mają `czas` i nie liczą się: kod paruje przez 30 minut, potem nic nie znaczy.
      const dane = await poprzedni.kopiaDoUe();
      const nowsze = Object.values(dane || {}).flat().filter((w) => w.czas > OD_PRZENIESIENIA).length;
      if (nowsze) return console.warn(`Stary rejestr ${nazwa} zostaje, wierszy nowszych niż przeniesienie: ${nowsze}`);
      await poprzedni.usunPoPrzeniesieniu();
      sql.exec("INSERT OR IGNORE INTO ue (k) VALUES ('stary_usuniety')");
    };
    try {
      await wLimicie(kasuj(), LIMIT_KASOWANIA_MS);
    } catch (e) {
      // Komunikat z odczytu albo kasowania całej bazy: bez wartości z wierszy.
      console.error(`Stary rejestr ${nazwa}: kasowanie nieudane, spróbuje następny start.`, String(e?.message || e).slice(0, 200));
    }
  }
}
