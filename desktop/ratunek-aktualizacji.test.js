// Prawdziwy skrypt ratunkowy na udawanych aplikacjach: „open” z PATH uruchamia program z podanego pakietu.
require('./miejsce-testow');
const { describe, test } = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const ratunek = require('./ratunek-aktualizacji');

const OPCJE = { skip: process.platform === 'win32', timeout: 60000 };
const zyje = (pid) => {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
};

/** Komputer po podmianie: obecna aplikacja to `nowa`, poprzednia czeka obok w ukrytym pakiecie. */
function komputer(nowa) {
  const k = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'ok ratunek ')));
  const dane = path.join(k, 'dane aplikacji');
  const baza = path.join(dane, 'dane', 'openkamil.db');
  const pakiet = path.join(k, 'OpenKamil.app');
  const stara = path.join(k, '.OpenKamil-poprzednia.app');
  const aplikacja = (gdzie, kod) => {
    const bin = path.join(gdzie, 'Contents', 'MacOS');
    fs.mkdirSync(bin, { recursive: true });
    fs.symlinkSync(process.execPath, path.join(bin, 'OpenKamil')); // ps pokazuje ścieżkę z pakietu, jak w prawdziwej aplikacji
    fs.writeFileSync(
      path.join(bin, 'kod.js'),
      `const fs = require('node:fs');
       const stan = (s) => fs.writeFileSync(${JSON.stringify(path.join(dane, 'aktualizacja', 'stan'))}, s);
       const baza = ${JSON.stringify(baza)};
       fs.appendFileSync(${JSON.stringify(path.join(k, 'starty'))}, process.pid + '\\n');
       const ktory = fs.readFileSync(${JSON.stringify(path.join(k, 'starty'))}, 'utf8').trim().split('\\n').length;
       setTimeout(() => process.exit(), 30000);
       ${kod}`,
    );
  };
  fs.mkdirSync(path.dirname(baza), { recursive: true });
  fs.writeFileSync(baza, 'stary układ');
  fs.writeFileSync(`${baza}-wal`, 'stary dziennik');
  aplikacja(pakiet, nowa);
  aplikacja(stara, 'fs.writeFileSync(baza + "-poprzednia-wstala", "")');
  const bin = path.join(k, 'bin');
  fs.mkdirSync(bin);
  fs.writeFileSync(path.join(bin, 'open'), '#!/bin/sh\necho "$*" >> "$(dirname "$0")/../otwarcia"\n"$1/Contents/MacOS/OpenKamil" "$1/Contents/MacOS/kod.js" >/dev/null 2>&1 &\n', { mode: 0o755 });
  return {
    k, dane, baza, pakiet, stara,
    starty: () => fs.readFileSync(path.join(k, 'starty'), 'utf8').trim().split('\n').map(Number),
    otwarcia: () => fs.readFileSync(path.join(k, 'otwarcia'), 'utf8').trim().split('\n'),
    otworz: () => spawn(path.join(bin, 'open'), [pakiet], { stdio: 'ignore' }),
    async uruchom(limity = {}) {
      const kopia = spawn(process.execPath, ['-e', 'setTimeout(() => {}, 500)']); // stara kopia, która właśnie się zamyka
      const skrypt = ratunek.pilnuj({
        pid: kopia.pid, stara, pakiet, dane, wydanie: 123, limitLaduje: 15, limitDziala: 20, ...limity,
        env: { ...process.env, PATH: `${bin}:${process.env.PATH}` },
      });
      return new Promise((ok) => skrypt.once('exit', ok));
    },
    async posprzataj() {
      for (const p of this.starty()) if (zyje(p)) process.kill(p, 'SIGKILL');
      await new Promise((ok) => setTimeout(ok, 200));
      fs.rmSync(k, { recursive: true, force: true });
    },
  };
}
const czekaj = async (warunek) => {
  for (let i = 0; i < 200 && !warunek(); i++) // na zajętym Macu sam start programu trwa kilka sekund
    await new Promise((ok) => setTimeout(ok, 100));
  return warunek();
};

describe('Ratunek przy aktualizacji', { concurrency: true }, () => {
test('Nowa wersja wstała: poprzednia znika, baza zostaje po nowej', OPCJE, async () => {
  const m = komputer('fs.writeFileSync(baza, "nowy układ"); stan("laduje"); setTimeout(() => stan("dziala"), 300);');
  try {
    assert.equal(await m.uruchom(), 0);
    assert.ok(!fs.existsSync(m.stara));
    assert.ok(!fs.existsSync(path.join(m.dane, 'aktualizacja')));
    assert.equal(fs.readFileSync(m.baza, 'utf8'), 'nowy układ');
    assert.equal(m.starty().length, 1);
    assert.deepEqual(m.otwarcia(), [m.pakiet], 'zwykła aplikacja startuje bez argumentów');
    assert.ok(zyje(m.starty()[0]), 'nowa działa dalej');
    assert.equal(ratunek.odczytajCofniete(m.dane), null);
  } finally {
    await m.posprzataj();
  }
});

test('Próba aplikacji zostaje próbą po aktualizacji i po powrocie do poprzedniej wersji', OPCJE, async () => {
  const m = komputer('stan("laduje"); process.exit(1);');
  const opcje = ['--user-data-dir=/tmp/profil z odstępem', '--sejf-plik'];
  try {
    await m.uruchom({ aplikacji: opcje, limitZamkniec: 1 });
    assert.equal(await czekaj(() => m.otwarcia().length >= 2), true);
    assert.deepEqual([...new Set(m.otwarcia())], [`${m.pakiet} --args ${opcje.join(' ')}`]);
  } finally {
    await m.posprzataj();
  }
});

for (const [opis, nowa, limity, zBaza] of [
  ['kończy się od razu (brakujący plik)', 'process.exit(1)', { limitLaduje: 4 }, false],
  ['wisi na oknie z błędem, zanim się wczyta', '', { limitLaduje: 2 }, false],
  ['zmienia bazę i nie pokazuje ekranu', 'stan("laduje"); fs.writeFileSync(baza, "nowy układ"); fs.writeFileSync(baza + "-shm", "x");', { limitDziala: 3 }, true],
]) {
  test(`Nowa wersja ${opis}: wraca poprzednia i mówi o tym`, OPCJE, async () => {
    const m = komputer(nowa);
    try {
      assert.equal(await m.uruchom(limity), 0);
      assert.ok(await czekaj(() => fs.existsSync(`${m.baza}-poprzednia-wstala`)), 'poprzednia wersja uruchomiona');
      assert.ok(!fs.existsSync(m.stara));
      assert.ok(!fs.existsSync(path.join(m.k, '.OpenKamil-niedzialajaca.app')));
      assert.ok(!zyje(m.starty()[0]), 'zepsuta wersja zamknięta');
      assert.equal(fs.readFileSync(m.baza, 'utf8'), 'stary układ');
      // Baza z kopii nie wie, co nowa wersja zdążyła wysłać: Kamil dostaje znak, żeby tego nie powtórzyć.
      const znacznik = path.join(m.dane, 'dane', 'kopie-danych', 'przywrocono.json');
      assert.equal(fs.existsSync(znacznik), zBaza);
      if (zBaza) {
        const z = JSON.parse(fs.readFileSync(znacznik, 'utf8'));
        assert.equal(z.powod, 'aktualizacja');
        assert.ok(Math.abs(Date.now() - new Date(z.kopia)) < 60000);
      }
      assert.deepEqual(fs.readdirSync(path.join(m.dane, 'aktualizacja')), zBaza ? ['po-nieudanej'] : []);
      assert.equal(fs.readFileSync(`${m.baza}-wal`, 'utf8'), 'stary dziennik');
      assert.ok(!fs.existsSync(`${m.baza}-shm`), 'pliki bazy po nowej wersji nie mieszają się z kopią');
      assert.equal(ratunek.odczytajCofniete(m.dane), 123);
      assert.equal(ratunek.odczytajCofniete(m.dane), null, 'komunikat tylko raz');
    } finally {
      await m.posprzataj();
    }
  });
}

test('Nowa wersja nie przeniosła danych: poprzednia wraca od razu, a baza zostaje nietknięta i bez znacznika', OPCJE, async () => {
  const m = komputer(`stan('laduje'); fs.appendFileSync(baza, ', praca człowieka'); setTimeout(() => stan('nie-wstala'), 1500);`);
  try {
    const od = Date.now();
    assert.equal(await m.uruchom({ limitLaduje: 40, limitDziala: 50 }), 0);
    assert.ok(Date.now() - od < 25000, 'bez czekania na limit');
    assert.ok(await czekaj(() => fs.existsSync(`${m.baza}-poprzednia-wstala`)), 'poprzednia wersja uruchomiona');
    assert.ok(!zyje(m.starty()[0]) && !fs.existsSync(m.stara));
    assert.equal(fs.readFileSync(m.baza, 'utf8'), 'stary układ, praca człowieka');
    // Znacznik zamknąłby czekające zlecenia, choć nic nie mogło wyjść drugi raz.
    assert.ok(!fs.existsSync(path.join(m.dane, 'dane', 'kopie-danych')));
    assert.deepEqual(fs.readdirSync(path.join(m.dane, 'aktualizacja')), []);
    assert.equal(ratunek.odczytajCofniete(m.dane), 123);
  } finally {
    await m.posprzataj();
  }
});

test('„Wróć do poprzedniej wersji” z okienka: poprzednia wraca, a baza zostaje nietknięta', OPCJE, async () => {
  const m = komputer('');
  try {
    fs.mkdirSync(path.join(m.dane, 'aktualizacja'));
    fs.writeFileSync(path.join(m.dane, 'aktualizacja', 'stan'), 'nie-wstala');
    assert.equal(ratunek.poprzednia(m.dane, m.pakiet), m.stara);
    assert.equal(await m.uruchom({ odRazu: true }), 0);
    assert.ok(await czekaj(() => fs.existsSync(`${m.baza}-poprzednia-wstala`)));
    assert.equal(m.starty().length, 1, 'zepsuta wersja już się nie otworzyła');
    assert.equal(fs.readFileSync(m.baza, 'utf8'), 'stary układ');
    assert.equal(ratunek.odczytajCofniete(m.dane), 123);
    assert.equal(ratunek.poprzednia(m.dane, m.pakiet), null);
  } finally {
    await m.posprzataj();
  }
});

// Człowiek, a nie awaria: poprzednia wersja nie może wrócić.
for (const [opis, nowa] of [
  ['czeka na odpowiedź w okienku macOS dłużej niż limit', 'stan("pytanie"); setTimeout(() => stan("laduje"), 6000); setTimeout(() => stan("dziala"), 7500);'],
  ['pracuje w tle bez okna dłużej niż limit', 'stan("laduje"); setTimeout(() => stan("w-tle"), 500); setTimeout(() => stan("dziala"), 7000);'],
]) {
  test(`Nowa wersja ${opis}: zostaje`, OPCJE, async () => {
    const m = komputer(nowa);
    try {
      assert.equal(await m.uruchom({ limitLaduje: 3, limitDziala: 4 }), 0);
      assert.ok(zyje(m.starty()[0]), 'nowa działa dalej');
      assert.equal(m.starty().length, 1);
      assert.equal(ratunek.odczytajCofniete(m.dane), null);
    } finally {
      await m.posprzataj();
    }
  });
}

test('Człowiek zamyka nową wersję przed ekranem: nie wraca poprzednia, a po otwarciu nowa działa dalej', OPCJE, async () => {
  const m = komputer(`if (ktory > 1) { stan('laduje'); setTimeout(() => stan('dziala'), 1500); }
    else { stan('laduje'); setTimeout(() => { stan('zamknieta'); process.exit(); }, 2000); }`);
  try {
    const koniec = m.uruchom({ limitLaduje: 4, limitDziala: 6 });
    assert.ok(await czekaj(() => fs.existsSync(path.join(m.k, 'starty')) && !zyje(m.starty()[0])), 'zamknięta');
    await new Promise((ok) => setTimeout(ok, 7000)); // dłużej niż oba limity
    assert.ok(fs.existsSync(m.stara), 'poprzednia czeka w zapasie');
    assert.equal(m.starty().length, 1, 'nic się samo nie otworzyło');
    m.otworz();
    assert.equal(await koniec, 0);
    assert.ok(zyje(m.starty()[1]));
    assert.ok(!fs.existsSync(m.stara));
    assert.equal(ratunek.odczytajCofniete(m.dane), null);
  } finally {
    await m.posprzataj();
  }
});

test('Po zamknięciu nowa wersja przestaje się otwierać: wraca poprzednia razem z bazą', OPCJE, async () => {
  const m = komputer(`if (ktory > 1) setTimeout(() => process.exit(1), 1500);
    else { stan('laduje'); fs.writeFileSync(baza, 'nowy układ'); setTimeout(() => { stan('zamknieta'); process.exit(); }, 2000); }`);
  try {
    const koniec = m.uruchom({ limitLaduje: 10, limitDziala: 15 });
    assert.ok(await czekaj(() => fs.existsSync(path.join(m.k, 'starty')) && !zyje(m.starty()[0])), 'zamknięta');
    await new Promise((ok) => setTimeout(ok, 4500));
    m.otworz();
    assert.equal(await koniec, 0);
    assert.ok(await czekaj(() => fs.existsSync(`${m.baza}-poprzednia-wstala`)));
    assert.equal(fs.readFileSync(m.baza, 'utf8'), 'stary układ');
    assert.equal(ratunek.odczytajCofniete(m.dane), 123);
  } finally {
    await m.posprzataj();
  }
});
});

test('Po „działa” zamknięcie aplikacji nie wznawia pilnowania', () => {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'ok-stan-'));
  try {
    fs.mkdirSync(path.join(k, 'aktualizacja'));
    const plik = path.join(k, 'aktualizacja', 'stan');
    fs.writeFileSync(plik, 'start\n');
    ratunek.potwierdz(k, 'pytanie');
    assert.equal(fs.readFileSync(plik, 'utf8'), 'pytanie');
    ratunek.potwierdz(k, 'dziala');
    ratunek.potwierdz(k, 'zamknieta');
    assert.equal(fs.readFileSync(plik, 'utf8'), 'dziala');
  } finally {
    fs.rmSync(k, { recursive: true, force: true });
  }
});

test('Oddanie steru: czekamy na powrót tylko wtedy, gdy ma go kto zrobić', () => {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'ok-stan-'));
  try {
    assert.equal(ratunek.oddaj(k), 0); // ręczna podmiana z DMG
    assert.equal(ratunek.poprzednia(k, path.join(k, 'OpenKamil.app')), null);
    assert.deepEqual(fs.readdirSync(k), []);
    const kat = path.join(k, 'aktualizacja');
    fs.mkdirSync(kat);
    fs.writeFileSync(path.join(kat, 'stan'), 'laduje');
    assert.equal(ratunek.oddaj(k), 105000); // skrypt z poprzedniej wersji, bez numeru procesu
    assert.equal(fs.readFileSync(path.join(kat, 'stan'), 'utf8'), 'nie-wstala');
    fs.writeFileSync(path.join(kat, 'pid'), `${process.pid}\n`);
    assert.equal(ratunek.oddaj(k), 15000);
    fs.writeFileSync(path.join(kat, 'pid'), '99999999\n'); // komputer uruchomiony ponownie, skryptu już nie ma
    assert.equal(ratunek.oddaj(k), 0);
  } finally {
    fs.rmSync(k, { recursive: true, force: true });
  }
});

test('Zwykły start (bez aktualizacji) nie zapisuje stanu', () => {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'ok-stan-'));
  try {
    ratunek.potwierdz(k, 'dziala');
    assert.deepEqual(fs.readdirSync(k), []);
  } finally {
    fs.rmSync(k, { recursive: true, force: true });
  }
});
