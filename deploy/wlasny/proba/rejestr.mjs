// Mały rejestr obrazów na próbę: `docker push` i `docker pull` bez haseł, tylko na 127.0.0.1.
// Uruchom: node rejestr.mjs PORT KATALOG [bajtów_na_sekundę]. Plik `podmien` w katalogu każe oddawać zły manifest.
import { createHash, randomUUID } from 'node:crypto';
import { createReadStream, createWriteStream, existsSync, mkdirSync, renameSync, statSync } from 'node:fs';
import { readFile, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { join } from 'node:path';
import { pipeline } from 'node:stream/promises';
import { setTimeout as czekaj } from 'node:timers/promises';

const [port, katalog, naSekunde = '0'] = process.argv.slice(2);
mkdirSync(katalog, { recursive: true });
const gdzie = (nazwa) => join(katalog, nazwa.replace(/[^A-Za-z0-9.-]/g, '_'));

async function* wolniej(strumien) {
  for await (const c of strumien) {
    yield c;
    if (Number(naSekunde)) await czekaj((c.length * 1000) / Number(naSekunde));
  }
}

createServer(async (req, res) => {
  const url = new URL(req.url, 'http://x');
  const koniec = (status, naglowki = {}, tresc) => {
    console.log(req.method, url.pathname, status);
    res.writeHead(status, naglowki);
    res.end(tresc);
  };
  try {
    if (url.pathname === '/v2/') return koniec(200);
    const m = url.pathname.match(/^\/v2\/(.+)\/(blobs|manifests)\/(.+)$/);
    if (!m) return koniec(404);
    const [, nazwa, co, id] = m;
    if (co === 'blobs' && id.startsWith('uploads/')) {
      const przysylka = id.slice(8);
      const plik = gdzie(`przysylka-${przysylka || randomUUID()}`);
      if (req.method === 'POST') return koniec(202, { location: `/v2/${nazwa}/blobs/uploads/${plik.split('przysylka-').pop()}`, range: '0-0' });
      await pipeline(req, createWriteStream(plik, { flags: 'a' }));
      if (req.method === 'PATCH') return koniec(202, { location: url.pathname, range: `0-${statSync(plik).size - 1}` });
      const skrot = url.searchParams.get('digest');
      renameSync(plik, gdzie(skrot));
      return koniec(201, { location: `/v2/${nazwa}/blobs/${skrot}`, 'docker-content-digest': skrot });
    }
    if (co === 'manifests' && req.method === 'PUT') {
      const czesci = [];
      for await (const c of req) czesci.push(c);
      const tresc = Buffer.concat(czesci);
      const skrot = `sha256:${createHash('sha256').update(tresc).digest('hex')}`;
      for (const n of [skrot, `znacznik-${nazwa}-${id}`]) await writeFile(gdzie(n), tresc);
      return koniec(201, { 'docker-content-digest': skrot });
    }
    const plik = gdzie(co === 'manifests' && !id.startsWith('sha256:') ? `znacznik-${nazwa}-${id}` : id);
    if (!existsSync(plik)) return koniec(404, { 'content-type': 'application/json' }, '{"errors":[{"code":"BLOB_UNKNOWN"}]}');
    if (co === 'manifests') {
      let tresc = await readFile(plik);
      const typ = JSON.parse(tresc).mediaType;
      const skrot = id.startsWith('sha256:') ? id : `sha256:${createHash('sha256').update(tresc).digest('hex')}`;
      if (existsSync(join(katalog, 'podmien'))) tresc = Buffer.from(tresc.toString().replace(/\s*}\s*$/, ',"annotations":{"podmieniony":"tak"}}'));
      return koniec(200, { 'content-type': typ, 'content-length': tresc.length, 'docker-content-digest': skrot }, req.method === 'HEAD' ? undefined : tresc);
    }
    console.log(req.method, url.pathname, 200);
    res.writeHead(200, { 'content-type': 'application/octet-stream', 'content-length': statSync(plik).size, 'docker-content-digest': id });
    if (req.method === 'HEAD') return res.end();
    await pipeline(createReadStream(plik), wolniej, res);
  } catch (e) {
    console.log(req.method, url.pathname, String(e.code || e));
    res.destroy();
  }
}).listen(Number(port), '127.0.0.1', () => console.log('gotowe'));
