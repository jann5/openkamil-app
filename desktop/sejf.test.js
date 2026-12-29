'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const s = require('./sejf');

// Udawane szyfrowanie: odwraca bajty (w aplikacji robi to safeStorage systemu).
const szyfruj = (t) => Buffer.from(Buffer.from(t, 'utf8').reverse());
const odszyfruj = (b) => Buffer.from(b).reverse().toString('utf8');
const katalog = () => fs.mkdtempSync(path.join(os.tmpdir(), 'sejf-test-'));

test('strona: sam host, bez www, tylko http(s)', () => {
  assert.strictEqual(s.strona('https://www.OLX.pl/konto?x=1'), 'olx.pl');
  assert.strictEqual(s.strona('olx.pl'), 'olx.pl');
  assert.strictEqual(s.strona('http://localhost:8080/'), 'localhost');
  assert.strictEqual(s.strona('127.0.0.1'), '127.0.0.1');
  for (const zle of ['', 'olx', 'javascript:alert(1)', 'ftp://olx.pl', 'ol x.pl', 'file:///etc/passwd']) {
    assert.strictEqual(s.strona(zle), '', zle);
  }
});

test('pasuje: ta sama strona, poddomeny i siostry przez https, nie podróbki ani sąsiedzi', () => {
  assert.ok(s.pasuje('olx.pl', 'olx.pl'));
  assert.ok(s.pasuje('olx.pl', 'www.olx.pl'));
  assert.ok(s.pasuje('olx.pl', 'login.olx.pl'));
  assert.ok(!s.pasuje('olx.pl', 'olx.pl.zlo.com'));
  assert.ok(!s.pasuje('olx.pl', 'fakeolx.pl'));
  assert.ok(s.pasuje('login.olx.pl', 'olx.pl'), 'ta sama domena główna przez https');
  assert.ok(s.pasuje('accounts.google.com', 'mail.google.com'));
  assert.ok(!s.pasuje('login.olx.pl', 'olx.pl', 'http:'), 'przez http tylko dokładnie');
  assert.ok(s.pasuje('localhost', 'localhost', 'http:'));
  assert.ok(!s.pasuje('ania.github.io', 'ola.github.io'));
  assert.ok(!s.pasuje('sklep.com.pl', 'inny.com.pl'));
  assert.ok(!s.pasuje('github.io', 'ania.github.io'), 'sama końcówka nie pasuje do niczego');
  assert.ok(!s.pasuje('10.0.0.1', '10.0.0.2'));
  assert.ok(!s.pasuje('', 'olx.pl'));
});

test('domenaGlowna: końcówki krajowe i usługi z poddomenami', () => {
  assert.strictEqual(s.domenaGlowna('login.otomoto.pl'), 'otomoto.pl');
  assert.strictEqual(s.domenaGlowna('www.sklep.com.pl'), 'sklep.com.pl');
  assert.strictEqual(s.domenaGlowna('a.b.bbc.co.uk'), 'bbc.co.uk');
  assert.strictEqual(s.domenaGlowna('ania.github.io'), 'ania.github.io');
  assert.strictEqual(s.domenaGlowna('x.app.up.railway.app'), 'app.up.railway.app');
  assert.strictEqual(s.domenaGlowna('localhost'), 'localhost');
  assert.strictEqual(s.domenaGlowna('127.0.0.1'), '127.0.0.1');
});

test('kody 2FA: wektor z RFC 6238, otpauth, złe klucze', () => {
  const rfc = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'; // "12345678901234567890"
  assert.strictEqual(s.kod2fa(`otpauth://totp/x?secret=${rfc}&digits=8`, 59000).kod, '94287082');
  assert.strictEqual(s.kod2fa(`otpauth://totp/x?secret=${rfc}&digits=8`, 1111111109000).kod, '07081804');
  assert.strictEqual(s.kod2fa(rfc, 59000).kod, '287082');
  assert.strictEqual(s.kod2fa(rfc.toLowerCase().replace(/(.{4})/g, '$1 '), 59000).kod, '287082');
  assert.strictEqual(s.kod2fa(rfc, 59000).zostalo, 1);
  assert.strictEqual(s.kod2fa(rfc, 60000).zostalo, 30);
  const sha256 = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZA'; // 32 bajty
  assert.strictEqual(s.kod2fa(`otpauth://totp/x?secret=${sha256}&digits=8&algorithm=SHA256`, 59000).kod, '46119246');
  for (const zly of ['', 'abc', '1234567890', 'otpauth://hotp/x?secret=' + rfc, 'otpauth://totp/x?secret=' + rfc + '&digits=4', 'otpauth://totp/x?secret=' + rfc + '&algorithm=MD5']) {
    assert.throws(() => s.ustawienia2fa(zly), Error, zly);
  }
});

test('2FA i notatki w sejfie: zaszyfrowane, kod z wpisu, zmiana i usunięcie klucza', () => {
  const k = katalog();
  const sj = s.utworz({ katalog: k, szyfruj, odszyfruj });
  const w = sj.dodaj({ strona: 'github.com', login: 'ania', haslo: 'haslo-123', klucz2fa: 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ', notatki: 'pin 4455' });
  assert.strictEqual(w.dwuetapowe, true);
  assert.strictEqual(w.notatki, true);
  const plik = fs.readFileSync(path.join(k, 'sejf.json'), 'utf8');
  assert.ok(!plik.includes('GEZDGNBV') && !plik.includes('pin 4455'));
  assert.strictEqual(sj.wpis(w.id).kod(59000).kod, '287082');
  assert.strictEqual(sj.notatki(w.id), 'pin 4455');
  assert.throws(() => sj.dodaj({ strona: 'github.com', login: 'ola', haslo: 'x', klucz2fa: 'zly klucz' }), /klucz 2FA/);
  // zmiana: puste hasło zostawia stare, pusty klucz usuwa 2FA
  const z = sj.zmien(w.id, { strona: 'github.com', login: 'ania', haslo: '', klucz2fa: '' });
  assert.strictEqual(z.dwuetapowe, false);
  assert.strictEqual(sj.wpis(w.id).haslo(), 'haslo-123');
  assert.strictEqual(sj.wpis(w.id).kod(), null);
  assert.strictEqual(sj.notatki(w.id), 'pin 4455', 'notatki bez zmian, gdy ich nie podano');
  assert.ok(sj.wpis(w.id).zmieniono);
  assert.throws(() => sj.zmien('nie-ma', { strona: 'github.com', login: 'a' }), /nie ma takiego/);
  assert.throws(() => sj.dodaj({ strona: 'co.uk', login: 'a', haslo: 'b' }), /końcówka/);
});

test('zapasowy klucz z pliku: działa bez systemu, plik 0600, podróbka nie przejdzie', () => {
  const k = katalog();
  const sj = s.utworz({ katalog: k, szyfruj: null, odszyfruj: null, zapasowy: true });
  assert.ok(sj.dziala());
  assert.strictEqual(sj.rodzaj(), 'plik');
  const w = sj.dodaj({ strona: 'olx.pl', login: 'a', haslo: 'tajne-z-pliku' });
  assert.strictEqual(sj.wpis(w.id).haslo(), 'tajne-z-pliku');
  const surowy = JSON.parse(fs.readFileSync(path.join(k, 'sejf.json'), 'utf8'));
  assert.ok(surowy.wpisy[0].haslo.startsWith('p1:'));
  if (process.platform !== 'win32') assert.strictEqual(fs.statSync(path.join(k, 'sejf.klucz')).mode & 0o777, 0o600);
  // nowy obiekt czyta tym samym kluczem
  assert.strictEqual(s.utworz({ katalog: k, zapasowy: true }).wpis(w.id).haslo(), 'tajne-z-pliku');
  // zmieniony szyfrogram: wpis nieczytelny, reszta działa
  const b = Buffer.from(surowy.wpisy[0].haslo.slice(3), 'base64');
  b[b.length - 1] ^= 1;
  surowy.wpisy[0].haslo = `p1:${b.toString('base64')}`;
  fs.writeFileSync(path.join(k, 'sejf.json'), JSON.stringify(surowy));
  const sj2 = s.utworz({ katalog: k, zapasowy: true });
  assert.throws(() => sj2.wpis(w.id).haslo());
  const st = sj2.stan();
  assert.strictEqual(st.nieczytelne, 1);
  assert.strictEqual(st.wpisy[0].nieczytelny, true);
  assert.strictEqual(sj2.usunNieczytelne(), 1);
  assert.strictEqual(sj2.lista().length, 0);
});

test('import CSV: Chrome, Bitwarden, Proton, 1Password; cudzysłowy, aktualizacje i pomijanie', () => {
  const sj = s.utworz({ katalog: katalog(), szyfruj, odszyfruj });
  const chrome = '\uFEFFname,url,username,password,note\r\n' +
    'olx,https://www.olx.pl/konto,ania@example.com,"ha,""slo""1",\r\n' +
    'zla,android://abc@com.app/,x,y,\r\n' +
    'bez hasla,https://allegro.pl,a,,\r\n' +
    'notatka,https://github.com/login,ania,gh-pass,"linia 1\nlinia 2"\r\n';
  assert.deepStrictEqual(sj.importuj(chrome), { dodane: 2, zmienione: 0, bezZmian: 0, pominiete: 2 });
  const olx = sj.lista().find((w) => w.strona === 'olx.pl');
  assert.strictEqual(sj.wpis(olx.id).haslo(), 'ha,"slo"1');
  assert.strictEqual(sj.notatki(sj.lista().find((w) => w.strona === 'github.com').id), 'linia 1\nlinia 2');
  // drugi raz to samo: bez zmian
  assert.deepStrictEqual(sj.importuj(chrome), { dodane: 0, zmienione: 0, bezZmian: 2, pominiete: 2 });
  const bitwarden = 'folder,favorite,type,name,notes,fields,reprompt,login_uri,login_username,login_password,login_totp\n' +
    ',,login,olx,,,0,https://olx.pl,ania@example.com,nowe-haslo,GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ\n' +
    ',,note,tajna notatka,tresc,,0,,,,\n';
  assert.deepStrictEqual(sj.importuj(bitwarden), { dodane: 0, zmienione: 1, bezZmian: 0, pominiete: 1 });
  assert.strictEqual(sj.wpis(olx.id).haslo(), 'nowe-haslo');
  assert.strictEqual(sj.wpis(olx.id).dwuetapowe, true);
  const proton = 'type,name,url,email,username,password,note,totp,createTime,modifyTime,vault\n' +
    'login,Mail,https://mail.example.com,ola@example.com,,proton-1,,zly-totp,1,1,Osobisty\n';
  assert.deepStrictEqual(sj.importuj(proton), { dodane: 1, zmienione: 0, bezZmian: 0, pominiete: 0 });
  const mail = sj.lista().find((w) => w.strona === 'mail.example.com');
  assert.strictEqual(mail.login, 'ola@example.com');
  assert.strictEqual(mail.dwuetapowe, false, 'zły klucz 2FA pomijamy, wpis zostaje');
  const op = 'Title,Url,Username,Password,OTPAuth,Favorite,Archived,Tags,Notes\nX,https://x.example.org,u,p-1,,false,false,,\n';
  assert.strictEqual(sj.importuj(op).dodane, 1);
  assert.throws(() => sj.importuj('a,b\n1,2\n'), /nie rozpoznaję/);
  assert.throws(() => sj.importuj(''), /nie ma haseł/);
  assert.deepStrictEqual(s.czytajCsv('a,"b\r\nc",d\r\n\r\n1,2,3'), [['a', 'b\r\nc', 'd'], ['1', '2', '3']]);
});

test('tajne i zakryjTajne: hasła i klucze 2FA znikają z odpowiedzi, zrzuty zostają', () => {
  const sj = s.utworz({ katalog: katalog(), szyfruj, odszyfruj });
  const a = sj.dodaj({ strona: 'olx.pl', login: 'ania', haslo: 'Tajne&Haslo"1', klucz2fa: 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ' });
  sj.dodaj({ strona: 'allegro.pl', login: 'b', haslo: 'inne-haslo' });
  sj.dodaj({ strona: 'krotkie.pl', login: 'c', haslo: '1234' });
  const t = sj.tajne({ hosty: ['www.olx.pl', 'krotkie.pl'] });
  assert.ok(t.includes('Tajne&Haslo"1'));
  assert.ok(t.includes('Tajne%26Haslo%221'));
  assert.ok(t.includes('Tajne&Haslo\\"1'));
  assert.ok(t.includes('gezd gnbv gy3t qojq gezd gnbv gy3t qojq'));
  assert.ok(!t.includes('inne-haslo') && !t.includes('1234'));
  assert.ok(sj.tajne({ idy: [a.id] }).includes('Tajne&Haslo"1'));
  const obraz = 'A'.repeat(3000) + 'Tajne';
  const wynik = s.zakryjTajne(
    { wynik: { result: { value: 'pole: Tajne&Haslo"1 i ?p=Tajne%26Haslo%221' } }, lista: ['klucz GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'], n: 5, obraz },
    t,
  );
  assert.strictEqual(wynik.wynik.result.value, `pole: ${s.ZAKRYTE} i ?p=${s.ZAKRYTE}`);
  assert.strictEqual(wynik.lista[0], `klucz ${s.ZAKRYTE}`);
  assert.strictEqual(wynik.n, 5);
  assert.strictEqual(wynik.obraz, obraz);
  assert.ok(!JSON.stringify(s.zakryjTajne({ x: JSON.stringify({ p: 'Tajne&Haslo"1' }) }, t)).includes('Haslo'));
});

test('dodaj, lista bez haseł, wpis odszyfrowuje, zmiana tego samego loginu, usuń', () => {
  const k = katalog();
  const sj = s.utworz({ katalog: k, szyfruj, odszyfruj });
  assert.ok(sj.dziala());
  const w = sj.dodaj({ strona: 'https://www.olx.pl/', login: 'ania@example.com', haslo: 'tajne-1' });
  assert.deepStrictEqual(Object.keys(w).sort(), ['dodano', 'dwuetapowe', 'id', 'login', 'notatki', 'przegladarki', 'strona', 'zmieniono']);
  assert.strictEqual(w.strona, 'olx.pl');
  const plik = fs.readFileSync(path.join(k, 'sejf.json'), 'utf8');
  assert.ok(!plik.includes('tajne-1'), 'hasło w pliku tylko zaszyfrowane');
  if (process.platform !== 'win32') assert.strictEqual(fs.statSync(path.join(k, 'sejf.json')).mode & 0o777, 0o600);
  assert.strictEqual(sj.wpis(w.id).haslo(), 'tajne-1');

  const w2 = sj.dodaj({ strona: 'olx.pl', login: 'ania@example.com', haslo: 'tajne-2' });
  assert.strictEqual(w2.id, w.id);
  assert.strictEqual(sj.lista().length, 1);
  assert.strictEqual(sj.wpis(w.id).haslo(), 'tajne-2');

  sj.dodaj({ strona: 'login.olx.pl', login: 'biuro', haslo: 'x' });
  sj.dodaj({ strona: 'allegro.pl', login: 'a', haslo: 'y' });
  const doStrony = sj.doStrony('login.olx.pl');
  assert.deepStrictEqual(doStrony.map((x) => x.strona), ['login.olx.pl', 'olx.pl']);
  assert.ok(doStrony.every((x) => !('haslo' in x)));
  assert.ok(sj.lista().every((x) => !('haslo' in x)));
  assert.ok(!JSON.stringify(sj.lista()).includes('tajne'));

  assert.ok(sj.usun(w.id));
  assert.ok(!sj.usun(w.id));
  assert.strictEqual(sj.wpis(w.id), null);
  assert.strictEqual(sj.lista().length, 2);
});

test('bez szyfrowania i bez zapasowego klucza: nic nie zapisze', () => {
  const k = katalog();
  const sj = s.utworz({ katalog: k, szyfruj: null, odszyfruj });
  assert.strictEqual(sj.rodzaj(), null);
  assert.throws(() => sj.importuj('url,password\nhttps://olx.pl,x\n'), /szyfrowanie/);
  assert.ok(!sj.dziala());
  assert.throws(() => sj.dodaj({ strona: 'olx.pl', login: 'a', haslo: 'b' }), /szyfrowanie/);
  assert.ok(!fs.existsSync(path.join(k, 'sejf.json')));
});

test('złe dane: czytelne błędy', () => {
  const sj = s.utworz({ katalog: katalog(), szyfruj, odszyfruj });
  assert.throws(() => sj.dodaj({ strona: 'olx', login: 'a', haslo: 'b' }), /adres strony/);
  assert.throws(() => sj.dodaj({ strona: 'olx.pl', login: 'a', haslo: '' }), /hasło/);
  assert.throws(() => sj.dodaj({ strona: 'olx.pl', login: 'a'.repeat(301), haslo: 'b' }), /za długi/);
});

test('uszkodzony albo podrobiony plik: pusty sejf, bez wyjątku', () => {
  const k = katalog();
  fs.writeFileSync(path.join(k, 'sejf.json'), '{to nie json');
  const sj = s.utworz({ katalog: k, szyfruj, odszyfruj });
  assert.deepStrictEqual(sj.lista(), []);
  fs.writeFileSync(path.join(k, 'sejf.json'), JSON.stringify({ wpisy: [{ id: 'x', strona: 'zła strona', login: 'a', haslo: 'b' }, null, 5] }));
  assert.deepStrictEqual(sj.lista(), []);
});

test('hasło przypisane do przeglądarki: ten sam login w dwóch firmach, wpis bez przypisania działa wszędzie', () => {
  const sj = s.utworz({ katalog: katalog(), szyfruj, odszyfruj });
  const [A, B] = ['a'.repeat(32), 'b'.repeat(32)];
  const wspolne = sj.dodaj({ strona: 'panel.pl', login: 'biuro', haslo: 'wspolne-1' });
  const a = sj.dodaj({ strona: 'panel.pl', login: 'admin', haslo: 'haslo-a', przegladarki: [A] });
  const b = sj.dodaj({ strona: 'panel.pl', login: 'admin', haslo: 'haslo-b', przegladarki: [B] });
  assert.notStrictEqual(a.id, b.id);
  assert.strictEqual(sj.wpis(a.id).haslo(), 'haslo-a');

  const wA = sj.doStrony('panel.pl', 'https:', A);
  assert.deepStrictEqual(wA.map((w) => [w.id, w.tutaj]), [[a.id, true], [wspolne.id, true], [b.id, false]]);
  assert.strictEqual(sj.doStrony('panel.pl').length, 3);

  // nowe hasło wpisane w B zmienia tylko wpis B; dla konta „do wszystkich” zostaje ono dla wszystkich
  assert.strictEqual(sj.dodaj({ strona: 'panel.pl', login: 'admin', haslo: 'nowe-b', przegladarki: [B] }).id, b.id);
  assert.strictEqual(sj.wpis(a.id).haslo(), 'haslo-a');
  const w = sj.dodaj({ strona: 'panel.pl', login: 'biuro', haslo: 'wspolne-2', przegladarki: [B] });
  assert.deepStrictEqual([w.id, w.przegladarki], [wspolne.id, []]);

  // edycja bez pola niczego nie zmienia, pusta lista: działa wszędzie
  assert.deepStrictEqual(sj.zmien(a.id, { strona: 'panel.pl', login: 'admin' }).przegladarki, [A]);
  assert.deepStrictEqual(sj.zmien(b.id, { strona: 'panel.pl', login: 'admin', przegladarki: [] }).przegladarki, []);
  assert.strictEqual(sj.lista().length, 3);
  assert.throws(() => sj.zmien(a.id, { strona: 'panel.pl', login: 'admin', przegladarki: ['zla'] }), /nie ma takiej/);
});
