import test from 'node:test';
import assert from 'node:assert/strict';
import { crc32, inflateSync } from 'node:zlib';
import { DOBA, Mac, Swiat } from './atrapy.mjs';

const JA = 'ja@example.com';

/** Czyta PNG kawałek po kawałku, z sumami kontrolnymi, i rozpakowuje obraz. Każdy błąd w bajtach kończy się wyjątkiem. */
function wymiaryPng(bajty) {
  assert.equal(bajty.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  const dane = [];
  let naglowek;
  let typ;
  let i = 8;
  while (i < bajty.length) {
    const ile = bajty.readUInt32BE(i);
    typ = bajty.toString('latin1', i + 4, i + 8);
    const tresc = bajty.subarray(i + 8, i + 8 + ile);
    assert.equal(bajty.readUInt32BE(i + 8 + ile), crc32(bajty.subarray(i + 4, i + 8 + ile)), typ);
    if (typ === 'IHDR') naglowek = tresc;
    if (typ === 'IDAT') dane.push(tresc);
    i += 12 + ile;
  }
  assert.equal(typ, 'IEND');
  const [szer, wys] = [naglowek.readUInt32BE(0), naglowek.readUInt32BE(4)];
  const kanaly = { 0: 1, 2: 3, 3: 1, 4: 2, 6: 4 }[naglowek[9]];
  assert.equal(inflateSync(Buffer.concat(dane)).length, wys * (1 + Math.ceil(szer * kanaly * naglowek[8] / 8)));
  return [szer, wys];
}

test('znak w mailu to prawdziwy PNG, a nie tekst base64: kod, usunięcie konta i przypomnienie', async () => {
  const s = new Swiat({ PRZYPOMNIENIE: 'wylaczone' });
  await s.zapytaj('POST', 'przypomnij', { mail: 'me@example.com', jezyk: 'en' });
  const mac = await new Mac('Mac Studio').zaloguj(s, JA);
  await s.zapytaj('POST', 'usun-konto', { jezyk: 'pl', ...await mac.zgoda(s, 'usun', JA) }, { sesja: mac.sesja });
  s.env.PRZYPOMNIENIE = 'wlaczone';
  s.teraz += DOBA;
  await s.porzadki();
  const tematy = s.maile.map(m => m.subject);
  assert.equal(tematy.length, 3, tematy.join(', '));
  assert.deepEqual(tematy.slice(0, 2), ['Twój kod do OpenKamila', 'Twoje konto OpenKamil zostało usunięte']);
  assert.equal(s.maile[2].to, 'me@example.com');
  for (const m of s.maile) {
    assert.equal(m.attachments.length, 1);
    const [z] = m.attachments;
    assert.ok(z.content instanceof ArrayBuffer, `${m.subject}: ${typeof z.content}`);
    assert.deepEqual(wymiaryPng(Buffer.from(z.content)), [96, 96]);
    assert.deepEqual([z.type, z.disposition], ['image/png', 'inline']);
    assert.ok(m.html.includes(`src="cid:${z.contentId}"`));
  }
});
