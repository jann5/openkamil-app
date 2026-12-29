'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const { spawn, spawnSync } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const program = (reszta) => `
  require(${JSON.stringify(path.join(__dirname, 'miejsce-testow.js'))});
  const k = require('node:fs').mkdtempSync(require('node:path').join(require('node:os').tmpdir(), 'sejf-test-'));
  require('node:fs').writeFileSync(require('node:path').join(k, 'plik'), 'x');
  ${reszta}`;
const okt = (gdzie) => fs.readdirSync(gdzie).filter((n) => n.startsWith('okt-'));

function miejsce() {
  const gdzie = fs.mkdtempSync(path.join(os.tmpdir(), 'm-'));
  return { gdzie, env: { ...process.env, TMPDIR: gdzie, TEMP: gdzie, TMP: gdzie } };
}

test('po przebiegu nic nie zostaje, także gdy skończył się błędem', () => {
  const { gdzie, env } = miejsce();
  assert.strictEqual(spawnSync(process.execPath, ['-e', program('')], { env }).status, 0);
  assert.notStrictEqual(spawnSync(process.execPath, ['-e', program("throw new Error('x')")], { env }).status, 0);
  assert.deepStrictEqual(fs.readdirSync(gdzie), []);
});

test('po przebiegu ubitym sprząta następny, a działającego i cudzych folderów nie rusza', async () => {
  const { gdzie, env } = miejsce();
  const czeka = program("process.stdout.write('gotowe'); setInterval(() => {}, 1000);");
  const dwa = [1, 2].map(() => spawn(process.execPath, ['-e', czeka], { env }));
  try {
    await Promise.all(dwa.map((p) => once(p.stdout, 'data')));
    const [ubity, dziala] = dwa;
    const koniec = once(ubity, 'exit');
    ubity.kill('SIGKILL');
    await koniec;
    assert.strictEqual(okt(gdzie).length, 2, 'ubity niczego po sobie nie sprzątnął');
    fs.mkdirSync(path.join(gdzie, 'wczesniejsze-abc'));
    fs.mkdirSync(path.join(gdzie, 'okt-notatki'));

    spawnSync(process.execPath, ['-e', program('')], { env });
    const zostalo = fs.readdirSync(gdzie).sort();
    assert.strictEqual(zostalo.length, 3);
    assert.ok(zostalo.some((n) => n.startsWith(`okt-${dziala.pid}-`)));
    assert.ok(zostalo.includes('okt-notatki') && zostalo.includes('wczesniejsze-abc'));
  } finally {
    for (const p of dwa) p.kill('SIGKILL');
  }
});

test('każdy plik testów, który pisze do katalogu tymczasowego, robi to w tym miejscu', () => {
  const bez = fs
    .readdirSync(__dirname)
    .filter((n) => n.endsWith('.test.js'))
    .filter((n) => {
      const t = fs.readFileSync(path.join(__dirname, n), 'utf8');
      return t.includes('tmpdir()') && !t.includes("require('./miejsce-testow')");
    });
  assert.deepStrictEqual(bez, []);
});
