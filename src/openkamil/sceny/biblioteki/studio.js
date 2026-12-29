// Studio 3D do scen filmu: miękkie światło, cienie, głębia ostrości, rozmycie ruchu, litery i bryły na three.js.
//
// Jedna klatka to kilkanaście przebiegów tej samej sceny. W każdym światło, soczewka i chwila są odrobinę gdzie indziej,
// a wynik to ich średnia. Tak samo powstaje zdjęcie: duża lampa daje miękki cień, otwarta przysłona rozmywa tło, a ruch w
// czasie otwartej migawki zostawia smugę. Układ jak w three.js: Y w górę, kolory to '#rrggbb', kąty w stopniach.
import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { toCreasedNormals } from 'three/addons/utils/BufferGeometryUtils.js';
import { SVGLoader } from 'three/addons/loaders/SVGLoader.js';
import opentype from 'three/addons/libs/opentype.module.js';
import * as CANNON from 'cannon-es';

export { THREE, CANNON };
const V = (a) => (a?.isVector3 ? a.clone() : new THREE.Vector3(...(a || [0, 0, 0])));
const RAD = Math.PI / 180;
const kolor = (k, moc = 1) => new THREE.Color(k).multiplyScalar(moc);
const KROJE = new URL('./kroje/', import.meta.url).href;

// ===== czas =====================================================================================================
export const krzywe = {
  rowno: (x) => x,
  plynnie: (x) => x * x * x * (x * (6 * x - 15) + 10),
  wejscie: (x) => 1 - (1 - x) ** 4, // szybko rusza, miękko staje
  wyjscie: (x) => x ** 3, // rusza powoli, odchodzi szybko
  odbicie: (x) => { const y = 1 - x; return 1 - y * y * (2.7 * y - 1.7); }, // przechodzi trochę za cel i wraca
  sprezyna: (x) => (x >= 1 ? 1 : 1 - Math.exp(-6.5 * x) * Math.cos(13 * x)),
};
/** Od a do b (liczby albo tablice) między sekundą `od` i `ile` później; przed i po stoi. */
export function ruch(t, od, ile, a = 0, b = 1, krzywa = krzywe.plynnie) {
  const k = krzywa(Math.min(1, Math.max(0, (t - od) / ile)));
  return Array.isArray(a) ? a.map((x, i) => x + (b[i] - x) * k) : a + (b - a) * k;
}
/** Gładka droga przez punkty [[sekunda, wartość lub tablica], …]: bez zatrzymań i załamań, dobra na kamerę. */
export function droga(t, punkty) {
  const n = punkty.length, w = (i) => [].concat(punkty[i][1]), jedna = !Array.isArray(punkty[0][1]);
  let i = 0;
  while (i < n - 2 && t > punkty[i + 1][0]) i++;
  const [t0, t1] = [punkty[i][0], punkty[Math.min(i + 1, n - 1)][0]], d = t1 - t0 || 1, x = Math.min(1, Math.max(0, (t - t0) / d));
  const a = w(i), b = w(Math.min(i + 1, n - 1));
  // Nachylenie w punkcie bierze się z sąsiadów, a gdy wartość zawraca, wynosi zero: droga nie wypada poza punkty.
  const pochyl = (j, k) => {
    if (j <= 0 || j >= n - 1) return 0;
    const l = (w(j)[k] - w(j - 1)[k]) / (punkty[j][0] - punkty[j - 1][0]), p = (w(j + 1)[k] - w(j)[k]) / (punkty[j + 1][0] - punkty[j][0]);
    return l * p <= 0 ? 0 : (2 * l * p) / (l + p);
  };
  const wynik = a.map((_, k) => {
    const ma = pochyl(i, k) * d, mb = pochyl(i + 1, k) * d, x2 = x * x, x3 = x2 * x;
    return (2 * x3 - 3 * x2 + 1) * a[k] + (x3 - 2 * x2 + x) * ma + (3 * x2 - 2 * x3) * b[k] + (x3 - x2) * mb;
  });
  return jedna ? wynik[0] : wynik;
}
/** Zawsze ta sama liczba 0..1 dla tego samego numeru: rozrzut, który nie skacze między klatkami. */
export const los = (n, m = 0) => { const x = Math.sin(n * 127.1 + m * 311.7 + 17.3) * 43758.5453; return x - Math.floor(x); };

// ===== materiał =================================================================================================
const SZUM = `varying vec3 vMiejsce;
float ziarno(vec3 p){p=fract(p*vec3(.1031,.1030,.0973));p+=dot(p,p.yzx+33.33);return fract((p.x+p.y)*p.z);}
float gladki(vec3 p){vec3 i=floor(p),f=p-i;f=f*f*(3.-2.*f);vec2 e=vec2(0.,1.);
 return mix(mix(mix(ziarno(i),ziarno(i+e.yxx),f.x),mix(ziarno(i+e.xyx),ziarno(i+e.yyx),f.x),f.y),
            mix(mix(ziarno(i+e.xxy),ziarno(i+e.yxy),f.x),mix(ziarno(i+e.xyy),ziarno(i+e.yyy),f.x),f.y),f.z);}
float szum(vec3 p){return gladki(p)*.5+gladki(p*2.1+5.)*.3+gladki(p*4.3+11.)*.2;}`;
/**
 * material('#c8452f', { szorstki: .5, metal: 0, lakier: 0, szklo: 0, swieci: 0, aksamit: 0, relief: 0, skala: 20, glsl: '' })
 * relief: drobna nierówność powierzchni (np. .01) w gęstości `skala`. glsl: własny kod koloru z `vec3 kolor`, miejscem na
 * bryle `vec3 p` i `float szum(vec3)`, np. 'kolor *= mix(.75, 1.1, szum(p * vec3(1., 14., 14.)));'.
 */
export function material(k = '#ffffff', o = {}) {
  const m = new THREE.MeshPhysicalMaterial({
    color: kolor(k), roughness: o.szorstki ?? 0.5, metalness: o.metal ?? 0, clearcoat: o.lakier ?? 0, clearcoatRoughness: 0.12,
    transmission: o.szklo ?? 0, thickness: o.szklo ? (o.grubosc ?? 0.5) : 0, ior: o.ior ?? 1.45, sheen: o.aksamit ?? 0,
    sheenRoughness: 0.5, sheenColor: kolor(o.aksamitKolor || k), side: o.obie ? THREE.DoubleSide : THREE.FrontSide,
    opacity: o.krycie ?? 1, transparent: (o.krycie ?? 1) < 1, map: o.obraz || null,
  });
  m.shadowSide = THREE.DoubleSide;
  if (o.szklo) m.attenuationColor = kolor(k);
  if (o.swieci) { m.emissive = kolor(k); m.emissiveIntensity = o.swieci; }
  if (!o.relief && !o.glsl) return m;
  m.onBeforeCompile = (s) => {
    s.vertexShader = s.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vMiejsce;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvMiejsce=position;');
    let f = s.fragmentShader.replace('#include <common>', `#include <common>\n${SZUM}`);
    if (o.glsl) f = f.replace('#include <color_fragment>', `#include <color_fragment>\n{vec3 p=vMiejsce;vec3 kolor=diffuseColor.rgb;${o.glsl}\ndiffuseColor.rgb=kolor;}`);
    if (o.relief) f = f.replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
{float w=szum(vMiejsce*${(o.skala ?? 20).toFixed(3)})*${o.relief.toFixed(6)};vec3 px=dFdx(vViewPosition),py=dFdy(vViewPosition);
vec3 a=cross(py,normal),b=cross(normal,px);float wyz=dot(px,a);vec3 g=sign(wyz)*(dFdx(w)*a+dFdy(w)*b);normal=normalize(abs(wyz)*normal+g);}`);
    s.fragmentShader = f;
  };
  m.customProgramCacheKey = () => JSON.stringify([o.relief, o.skala, o.glsl]);
  return m;
}

// ===== bryły ====================================================================================================
/** Prostopadłościan o zaokrąglonych krawędziach. */
export const kostka = (szer, wys, gl, r = Math.min(szer, wys, gl) * 0.08, gladko = 6) => new RoundedBoxGeometry(szer, wys, gl, gladko, Math.min(r, szer / 2, wys / 2, gl / 2));
// Podział na trójkąty bywa zależny od punktu, od którego zaczyna (tak zalewało się „Ą”): wynik ma mieć pole kształtu, a jak nie ma, zaczyna od innego.
const dziel = THREE.ShapeUtils.triangulateShape;
THREE.ShapeUtils.triangulateShape = function (obrys, dziury) {
  const pole = (p) => Math.abs(THREE.ShapeUtils.area(p)), chce = pole(obrys) - dziury.reduce((a, d) => a + pole(d), 0), n = obrys.length;
  const punkty = [obrys, ...dziury].flat();
  let naj = null;
  for (const [od, wstecz] of [[0, 0], [0, 1], [0.25, 0], [0.5, 1], [0.75, 0], [0.6, 1]]) {
    const ile = Math.floor(od * n), skad = (k) => (k >= n ? k : ((wstecz ? n - 1 - k : k) + ile) % n);
    const t = dziel.call(this, od || wstecz ? obrys.map((_, k) => obrys[skad(k)]) : obrys, dziury).map((x) => x.map(skad));
    const jest = t.reduce((s, [a, b, c]) => s + pole([punkty[a], punkty[b], punkty[c]]), 0), blad = Math.abs(jest - chce);
    if (!naj || blad < naj.blad) naj = { blad, t };
    if (blad <= 1e-3 * chce) break;
  }
  return naj.t;
};
// Przód to dokładnie narysowany obrys, faza wychodzi na zewnątrz: cofnięty obrys zlewał cienkie kreski.
function wytlocz(ksztalty, grubosc, faza, gladko) {
  const f = Math.min(faza, grubosc / 2 - 1e-5);
  const g = new THREE.ExtrudeGeometry(ksztalty, {
    depth: grubosc - 2 * f, bevelEnabled: f > 0, bevelThickness: f, bevelSize: f, bevelOffset: 0, bevelSegments: 4, curveSegments: gladko,
  });
  g.translate(0, 0, f - grubosc / 2);
  g.deleteAttribute('uv');
  const n = toCreasedNormals(g, 32 * RAD), p = n.attributes.position, k = n.attributes.normal, a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3();
  for (let i = 0; i < p.count; i += 3) { // przód i tył zostają idealnie płaskie, wygładza się tylko brzeg
    c.fromBufferAttribute(p, i);
    a.fromBufferAttribute(p, i + 1).sub(c);
    b.fromBufferAttribute(p, i + 2).sub(c);
    a.cross(b).normalize();
    if (Math.abs(a.z) > 0.999) for (let j = 0; j < 3; j++) k.setXYZ(i + j, 0, 0, Math.sign(a.z));
  }
  return n;
}
/** Płaski kształt z grubością: THREE.Shape, ich tablica albo ścieżka SVG ('M0 0L…', oś Y jak w SVG). Środek w zerze. */
export function plyta(ksztalt, { grubosc = 0.2, faza = 0.02, skala = 1, gladko = 24 } = {}) {
  let k = ksztalt;
  if (typeof k === 'string') {
    const svg = new SVGLoader().parse(`<svg xmlns="http://www.w3.org/2000/svg"><path d="${k}"/></svg>`);
    k = svg.paths.flatMap((p) => SVGLoader.createShapes(p));
    const odwroc = (p) => p.getPoints(gladko).map((q) => new THREE.Vector2(q.x * skala, -q.y * skala));
    k = k.map((s) => { const n = new THREE.Shape(odwroc(s)); n.holes = s.holes.map((h) => new THREE.Path(odwroc(h))); return n; });
  }
  const g = wytlocz(k, grubosc, faza, gladko);
  g.computeBoundingBox();
  const s = g.boundingBox.getCenter(new THREE.Vector3());
  return g.translate(-s.x, -s.y, -s.z);
}
/** Bryła obrotowa z profilu [[promień, wysokość], …] od dołu do góry; `gladko` prowadzi przez punkty krzywą. */
export function toczona(profil, { gladko = false, wokol = 96 } = {}) {
  let p = profil.map(([r, y]) => new THREE.Vector2(Math.max(r, 1e-4), y));
  if (gladko) p = new THREE.SplineCurve(p).getPoints(p.length * 12).map((q) => new THREE.Vector2(Math.max(q.x, 1e-4), q.y));
  return toCreasedNormals(new THREE.LatheGeometry(p, wokol), 32 * RAD);
}
/** Rurka albo sznur przez punkty [[x,y,z], …]. */
export const rura = (punkty, r = 0.05, { zamknieta = false } = {}) =>
  new THREE.TubeGeometry(new THREE.CatmullRomCurve3(punkty.map(V), zamknieta), punkty.length * 24, r, 20, zamknieta);
/** Bryła w scenie: rzecz(geometria, material, { z: [x,y,z], obrot: [x,y,z] w stopniach, skala, do: rodzic }). */
export function rzecz(geometria, mat, { z = [0, 0, 0], obrot = [0, 0, 0], skala = 1, do: rodzic } = {}) {
  const m = new THREE.Mesh(geometria, mat);
  m.castShadow = m.receiveShadow = true;
  ustaw(m, z, obrot, skala);
  rodzic?.add(m);
  return m;
}
export function ustaw(o, z, obrot, skala) {
  if (z) o.position.set(...z);
  if (obrot) o.rotation.set(...obrot.map((x) => x * RAD));
  if (skala !== undefined) o.scale.set(...(Array.isArray(skala) ? skala : [skala, skala, skala]));
  return o;
}

// ===== litery ===================================================================================================
const kroje = new Map(), glify = new Map();
const ZESTAW = {
  BebasNeue: [400], Caveat: [400, 700], Fraunces: [400, 700], GreatVibes: [400], Inter: [400, 600, 800], JetBrainsMono: [400, 700],
  Outfit: [300, 500, 800], SpaceGrotesk: [400, 700], Unbounded: [500, 800],
};
/**
 * Krój do liter 3D: nazwa z zestawu ('Inter-800', 'Fraunces-700', 'Bebas Neue') albo adres własnego pliku TTF, OTF, WOFF.
 * Zestaw: Inter, Space Grotesk, Outfit, Unbounded, Fraunces, Bebas Neue, Caveat, Great Vibes, JetBrains Mono.
 */
export function kroj(nazwa) {
  const [, rodzina, waga] = /^(.*?)(?:-(\d+))?$/.exec(nazwa.replace(/[ "']/g, '')), wagi = ZESTAW[rodzina];
  const blisko = wagi?.reduce((a, b) => (Math.abs(b - (waga || 700)) < Math.abs(a - (waga || 700)) ? b : a));
  if (!wagi && !/[./]/.test(nazwa)) throw new Error(`nie ma kroju ${nazwa}. W zestawie: ${Object.keys(ZESTAW).join(', ')}; inny podaj jako plik`);
  const adres = wagi ? `${KROJE}${rodzina}-${blisko}.ttf` : new URL(nazwa, document.baseURI).href;
  if (!kroje.has(adres)) kroje.set(adres, fetch(adres).then((r) => {
    if (!r.ok) throw new Error(`nie ma kroju ${nazwa}`);
    return r.arrayBuffer();
  }).then((b) => Object.assign(opentype.parse(b), { adres })));
  return kroje.get(adres);
}
// Co jest dziurą, mówi położenie, a nie kierunek rysowania: ten w krojach bywa różny.
function zagniezdz(obrysy) {
  const w = (q, p) => {
    let tak = false;
    for (let i = 0, j = p.length - 1; i < p.length; j = i++) {
      if (p[i].y > q.y !== p[j].y > q.y && q.x < ((p[j].x - p[i].x) * (q.y - p[i].y)) / (p[j].y - p[i].y) + p[i].x) tak = !tak;
    }
    return tak;
  };
  const o = obrysy.map((p) => ({ p, pole: Math.abs(THREE.ShapeUtils.area(p)) })).sort((a, b) => b.pole - a.pole), pelne = [];
  o.forEach((x, i) => {
    const nad = o.slice(0, i).filter((y) => x.p.every((q) => w(q, y.p)));
    if (nad.length % 2 && nad.at(-1).s) nad.at(-1).s.holes.push(new THREE.Path(x.p));
    else pelne.push((x.s = new THREE.Shape(x.p)));
  });
  return pelne;
}
function litera(f, znak, wys, grubosc, faza) {
  const klucz = [f.adres, znak.index, wys, grubosc, faza].join('|');
  if (!glify.has(klucz)) {
    const s = new THREE.ShapePath();
    for (const c of znak.getPath(0, 0, wys).commands) {
      if (c.type === 'M') s.moveTo(c.x, -c.y);
      else if (c.type === 'L') s.lineTo(c.x, -c.y);
      else if (c.type === 'Q') s.quadraticCurveTo(c.x1, -c.y1, c.x, -c.y);
      else if (c.type === 'C') s.bezierCurveTo(c.x1, -c.y1, c.x2, -c.y2, c.x, -c.y);
    }
    const k = zagniezdz(s.subPaths.map((p) => p.getPoints(12)).filter((p) => p.length > 2));
    glify.set(klucz, k.length ? wytlocz(k, grubosc, faza, 12) : null);
  }
  return glify.get(klucz);
}
/**
 * Napis z brył: `await napis('Żółta łódź', { kroj: 'Inter-800', wysokosc: 1, grubosc: .15, material, wyrownaj: 'srodek' })`.
 * Grupa stoi na linii pisma (y = 0), przodem do +Z; `litery` to osobne bryły po kolei, każda z `dom` (miejsce w napisie).
 * „\n” zaczyna nowy wiersz.
 */
export const napis = (tekst, o = {}) => czekamNa(() => zloz(tekst, o));
const czekamNa = globalThis.__zegar?.czekamNa || ((f) => f()); // nagranie rusza dopiero z gotowymi literami
async function zloz(tekst, o) {
  const wys = o.wysokosc ?? 1, f = await kroj(o.kroj || 'Inter-800'), g = new THREE.Group();
  const grubosc = o.grubosc ?? wys * 0.16, faza = o.faza ?? Math.min(wys * 0.012, grubosc * 0.25), mat = o.material || material('#ffffff');
  const em = wys / ((f.tables.os2?.sCapHeight || 0.7 * f.unitsPerEm) / f.unitsPerEm); // `wysokosc` to wysokość wielkiej litery
  const skala = em / f.unitsPerEm;
  g.litery = [];
  String(tekst).split('\n').forEach((wiersz, nr) => {
    const znaki = f.stringToGlyphs(wiersz), w = [];
    let x = 0;
    znaki.forEach((z, i) => {
      w.push([z, x]);
      x += (z.advanceWidth + (i + 1 < znaki.length ? f.getKerningValue(z, znaki[i + 1]) : 0)) * skala + (o.odstep ?? 0) * wys;
    });
    const dx = { lewo: 0, prawo: -x }[o.wyrownaj] ?? -x / 2;
    for (const [z, x0] of w) {
      const geo = litera(f, z, em, grubosc, faza);
      if (!geo) continue;
      const m = rzecz(geo, mat, { z: [x0 + dx, -nr * wys * (o.interlinia ?? 1.6), 0], do: g });
      m.dom = m.position.clone();
      g.litery.push(m);
    }
  });
  g.tekst = String(tekst);
  napisy.push(g);
  return g;
}
const napisy = [];

// ===== fizyka ===================================================================================================
/**
 * Prosta fizyka, policzona raz na początku, więc każda chwila filmu jest od razu i zawsze taka sama:
 *   const f = fizyka({ podloga: 0 });
 *   f.dodaj(bryla, { masa: 1, ksztalt: 'pudelko' | 'kula' | 'walec', od: 0, predkosc: [0,0,0], obroty: [0,0,0] });
 *   f.policz(8);              // sekundy
 *   … w klatce: f.ustaw(t);   // bryły stają tam, gdzie są w tej chwili
 * masa: 0 to przeszkoda, która stoi. od: od tej sekundy bryła zaczyna spadać. f.swiat: cały świat cannon-es.
 */
export function fizyka({ grawitacja = -9.82, podloga = 0, sprezystosc = 0.25, tarcie = 0.45 } = {}) {
  const swiat = new CANNON.World({ gravity: new CANNON.Vec3(0, grawitacja, 0), allowSleep: true });
  swiat.broadphase = new CANNON.SAPBroadphase(swiat);
  swiat.solver.iterations = 14;
  Object.assign(swiat.defaultContactMaterial, { restitution: sprezystosc, friction: tarcie, contactEquationStiffness: 5e7 });
  if (podloga !== null) {
    const b = new CANNON.Body({ mass: 0, shape: new CANNON.Plane() });
    b.quaternion.setFromEuler(-Math.PI / 2, 0, 0);
    b.position.y = podloga;
    swiat.addBody(b);
  }
  const ciala = [], NA_S = 60;
  let zapis = null, ile = 0;
  return {
    swiat,
    dodaj(o, { masa = 1, ksztalt = 'pudelko', od = 0, predkosc = [0, 0, 0], obroty = [0, 0, 0] } = {}) {
      o.updateWorldMatrix(true, true);
      const obrot = o.getWorldQuaternion(new THREE.Quaternion()), miejsce = o.getWorldPosition(new THREE.Vector3());
      // Rozmiar bez obrotu: pudełko ma przylegać do bryły, a nie do jej cienia na osiach.
      const odwrotnie = new THREE.Matrix4().compose(miejsce, obrot, new THREE.Vector3(1, 1, 1)).invert(), pud = new THREE.Box3(), p = new THREE.Vector3();
      o.traverse((x) => {
        const a = x.geometry?.attributes.position;
        for (let i = 0; a && i < a.count; i++) pud.expandByPoint(p.fromBufferAttribute(a, i).applyMatrix4(x.matrixWorld).applyMatrix4(odwrotnie));
      });
      const r = pud.getSize(new THREE.Vector3()).multiplyScalar(0.5), s = pud.getCenter(new THREE.Vector3());
      const k = ksztalt === 'kula' ? new CANNON.Sphere(Math.max(r.x, r.y, r.z)) : ksztalt === 'walec' ? new CANNON.Cylinder(Math.max(r.x, r.z), Math.max(r.x, r.z), 2 * r.y, 20) : new CANNON.Box(new CANNON.Vec3(r.x, r.y, r.z));
      const b = new CANNON.Body({ mass: od > 0 ? 0 : masa, linearDamping: 0.02, angularDamping: 0.06, sleepSpeedLimit: 0.12 });
      b.addShape(k, new CANNON.Vec3(s.x, s.y, s.z));
      b.position.set(...miejsce);
      b.quaternion.set(...obrot);
      const rusz = () => { b.velocity.set(...predkosc); b.angularVelocity.set(...obroty); };
      if (!od) rusz();
      swiat.addBody(b);
      ciala.push({ o, b, od, masa, rusz });
      return b;
    },
    policz(sekundy) {
      ile = Math.ceil(sekundy * NA_S) + 2;
      zapis = new Float32Array(ile * ciala.length * 7);
      for (let n = 0; n < ile; n++) {
        ciala.forEach((c, i) => {
          if (c.od && n >= c.od * NA_S && !c.ruszyl) {
            c.ruszyl = true;
            Object.assign(c.b, { mass: c.masa, type: CANNON.Body.DYNAMIC });
            c.b.updateMassProperties();
            c.rusz();
            c.b.wakeUp();
          }
          const { position: p, quaternion: q } = c.b;
          zapis.set([p.x, p.y, p.z, q.x, q.y, q.z, q.w], (n * ciala.length + i) * 7);
        });
        for (let j = 0; j < 4; j++) swiat.step(1 / (NA_S * 4));
      }
      return this;
    },
    ustaw(t) {
      if (!zapis) throw new Error('fizyka: najpierw policz(sekundy)');
      const x = Math.min(ile - 1.001, Math.max(0, t * NA_S)), n = Math.floor(x), k = x - n, q2 = new THREE.Quaternion(), odw = new THREE.Matrix4(), pop = new THREE.Quaternion();
      ciala.forEach(({ o }, i) => {
        const a = (n * ciala.length + i) * 7, b = a + ciala.length * 7, w = (j) => zapis[a + j] + (zapis[b + j] - zapis[a + j]) * k;
        o.position.set(w(0), w(1), w(2));
        o.quaternion.fromArray(zapis, a + 3).slerp(q2.fromArray(zapis, b + 3), k);
        if (o.parent && !o.parent.isScene) {
          o.parent.updateWorldMatrix(true, false);
          o.position.applyMatrix4(odw.copy(o.parent.matrixWorld).invert());
          o.quaternion.premultiply(o.parent.getWorldQuaternion(pop).invert());
        }
      });
    },
  };
}

// ===== studio ===================================================================================================
const POLE = 'varying vec2 u;void main(){u=uv;gl_Position=vec4(position.xy,0.,1.);}';
const odwrotnosc = (i, b) => { let f = 1, r = 0; while (i > 0) { f /= b; r += f * (i % b); i = Math.floor(i / b); } return r; };
let poprawione = false;
function popraw() {
  // Światło nieba liczymy z cieniem, z wielu stron, więc z otoczenia zostają same odbicia. I odwrotnie: niebo nie
  // zostawia na połysku kropek po poszczególnych kierunkach.
  if (poprawione) return;
  poprawione = true;
  const c = THREE.ShaderChunk;
  c.lights_fragment_maps = c.lights_fragment_maps.replace('iblIrradiance += getIBLIrradiance( geometryNormal );', '');
  c.lights_fragment_begin = c.lights_fragment_begin.replace(/(directionalLight = directionalLights\[ i \];[\s\S]*?)(RE_Direct\([^;]*;)/, `$1
#if UNROLLED_LOOP_INDEX == 0
{ vec3 polysk = reflectedLight.directSpecular;
#ifdef USE_CLEARCOAT
vec3 lakier = clearcoatSpecularDirect;
#endif
$2 reflectedLight.directSpecular = polysk;
#ifdef USE_CLEARCOAT
clearcoatSpecularDirect = lakier;
#endif
}
#else
$2
#endif`);
}
/**
 * const s = studio({
 *   tlo: '#e8e4dd' | ['#góra', '#dół'],  podloga: true | false | '#kolor',
 *   kamera: { z: [0, 2, 9], na: [0, 1, 0], mm: 50, przyslona: .04, ostrosc: [x,y,z] },   // przyslona 0: wszystko ostre
 *   slonce: { skad: [-4, 6, 5], moc: 1, kolor: '#fff1dc', rozmiar: .12 },               // rozmiar: miękkość cienia; null: bez
 *   niebo:  { gora: '#ffffff', dol: '#b9c2d6', moc: .45 },                                 // światło zewsząd
 *   lampy:  [{ z: [3,4,2], na: [0,0,0], moc: 12, kolor: '#ffb070', rozmiar: .6, kat: 40 }],
 *   panele: [{ skad: [-5, 5, 4], szer: 4, wys: 6, moc: 2.5, kolor: '#fff' }],               // to, co odbija metal i lakier
 *   obraz:  { ekspozycja: 1, nasycenie: 1, kontrast: 1, poswiata: .15, winieta: .15, ziarno: .015 },
 *   przebiegi: 24,  migawka: .5,                                                          // jakość i smuga ruchu (0: bez)
 * });
 * s.dodaj(rzecz(kostka(1, 1, 1), material('#d33')));
 * s.film((t) => { … ustaw bryły, s.kamera, światła na sekundę t … });
 * Wszystkie pola wyżej można zmieniać w trakcie: s.kamera.z = […], s.slonce.moc = …, s.obraz.ekspozycja = …
 */
export function studio(o = {}) {
  popraw();
  const s = {
    kamera: { z: [0, 2, 9], na: [0, 1, 0], mm: 50, przyslona: 0.04, obrot: 0, ...o.kamera },
    slonce: o.slonce === null ? null : { skad: [-4, 6, 5], moc: 1, kolor: '#fff1dc', rozmiar: 0.12, ...o.slonce },
    niebo: { gora: '#ffffff', dol: '#b9c2d6', moc: 0.45, ...o.niebo },
    lampy: o.lampy || [],
    panele: o.panele || [{ skad: [-6, 5, 5], szer: 5, wys: 7, moc: 2.5 }, { skad: [8, 2, 2], szer: 1.5, wys: 7, moc: 1.6 }],
    obraz: { ekspozycja: 1, nasycenie: 1, kontrast: 1, poswiata: 0.15, winieta: 0.15, ziarno: 0.015, ...o.obraz },
    tlo: o.tlo || '#e8e4dd', zasieg: o.zasieg || 0, migawka: o.migawka ?? 0.5,
    przebiegi: o.przebiegi || 24, scena: new THREE.Scene(),
  };
  const R = (s.renderer = new THREE.WebGLRenderer({ antialias: false, powerPreference: 'high-performance', canvas: o.canvas }));
  R.setPixelRatio(devicePixelRatio);
  R.setSize(o.szer || innerWidth, o.wys || innerHeight);
  R.shadowMap.enabled = true;
  R.shadowMap.type = THREE.PCFSoftShadowMap;
  R.toneMapping = THREE.NoToneMapping;
  R.outputColorSpace = THREE.LinearSRGBColorSpace;
  if (!o.canvas) { R.domElement.style.cssText += ';position:absolute;inset:0;display:block'; document.body.prepend(R.domElement); }
  const wym = R.getDrawingBufferSize(new THREE.Vector2()), W = wym.x, H = wym.y;
  R.getContext().getExtension('EXT_float_blend');
  const cel = (w, h, typ, reszta = {}) => new THREE.WebGLRenderTarget(w, h, { type: typ, depthBuffer: false, ...reszta });
  const jeden = cel(W, H, THREE.HalfFloatType, { depthBuffer: true }), suma = cel(W, H, THREE.FloatType);
  const mw = Math.max(2, W >> 2), mh = Math.max(2, H >> 2), bl1 = cel(mw, mh, THREE.HalfFloatType), bl2 = cel(mw, mh, THREE.HalfFloatType);

  // --- światła: pierwsze jest niebo (patrz popraw), potem słońce
  const kierunkowe = (mapa) => {
    const l = new THREE.DirectionalLight(0xffffff, 0);
    l.castShadow = true;
    l.shadow.mapSize.set(mapa, mapa);
    s.scena.add(l, l.target);
    return l;
  };
  const niebo = kierunkowe(1024), slonce = kierunkowe(2048), reflektory = [];
  const odbicia = { klucz: '', mapa: null };
  function otoczenie() {
    const klucz = JSON.stringify([s.niebo, s.panele]);
    if (klucz === odbicia.klucz) return;
    odbicia.klucz = klucz;
    const w = new THREE.Scene(), geo = new THREE.SphereGeometry(30, 32, 24), gora = kolor(s.niebo.gora, s.niebo.moc), dol = kolor(s.niebo.dol, s.niebo.moc), k = [];
    for (let i = 0; i < geo.attributes.position.count; i++) k.push(...dol.clone().lerp(gora, geo.attributes.position.getY(i) / 60 + 0.5).toArray());
    geo.setAttribute('color', new THREE.Float32BufferAttribute(k, 3));
    w.add(new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.BackSide })));
    for (const p of s.panele) {
      const q = new THREE.Mesh(new THREE.PlaneGeometry(p.szer ?? 4, p.wys ?? 4), new THREE.MeshBasicMaterial({ color: kolor(p.kolor || '#ffffff', p.moc ?? 3), side: THREE.DoubleSide }));
      q.position.set(...p.skad);
      q.lookAt(0, 0, 0);
      w.add(q);
    }
    const pm = new THREE.PMREMGenerator(R);
    odbicia.mapa?.dispose();
    odbicia.mapa = pm.fromScene(w, 0.01, 0.1, 100);
    s.scena.environment = odbicia.mapa.texture;
    pm.dispose();
  }

  // --- tło i podłoga, która w oddali przechodzi w tło bez linii
  const tloU = { gora: { value: new THREE.Color() }, dol: { value: new THREE.Color() }, wys: { value: H }, od: { value: 0 }, do: { value: 1 } };
  const tlo = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({
    uniforms: tloU, depthTest: false, depthWrite: false, vertexShader: 'void main(){gl_Position=vec4(position.xy,1.,1.);}',
    fragmentShader: 'uniform vec3 gora,dol;uniform float wys;void main(){gl_FragColor=vec4(mix(dol,gora,gl_FragCoord.y/wys),1.);}',
  }));
  tlo.frustumCulled = false;
  tlo.renderOrder = -1e6;
  s.scena.add(tlo);
  if (o.podloga !== false) {
    const wlasny = typeof o.podloga === 'string' ? o.podloga : o.podloga?.isMaterial ? o.podloga : Array.isArray(s.tlo) ? s.tlo[1] : s.tlo;
    const m = wlasny.isMaterial ? wlasny : material(wlasny, { szorstki: 0.85 }), przed = m.onBeforeCompile;
    m.onBeforeCompile = (x, r) => {
      przed?.call(m, x, r);
      Object.assign(x.uniforms, { tloGora: tloU.gora, tloDol: tloU.dol, tloWys: tloU.wys, tloOd: tloU.od, tloDo: tloU.do });
      x.fragmentShader = x.fragmentShader.replace('#include <common>', '#include <common>\nuniform vec3 tloGora,tloDol;uniform float tloWys,tloOd,tloDo;')
        .replace('#include <opaque_fragment>', '#include <opaque_fragment>\ngl_FragColor.rgb=mix(gl_FragColor.rgb,mix(tloDol,tloGora,gl_FragCoord.y/tloWys),smoothstep(tloOd,tloDo,length(vViewPosition)));');
    };
    m.customProgramCacheKey = () => 'podloga';
    s.podloga = new THREE.Mesh(new THREE.CircleGeometry(1, 64), m);
    s.podloga.rotation.x = -Math.PI / 2;
    s.podloga.position.y = o.podlogaY ?? 0;
    s.podloga.receiveShadow = true;
    s.scena.add(s.podloga);
  }

  // --- składanie obrazu
  const pelny = new THREE.Mesh(new THREE.PlaneGeometry(2, 2)), qs = new THREE.Scene(), qc = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  pelny.frustumCulled = false;
  qs.add(pelny);
  const przez = (material_, cel_) => { pelny.material = material_; R.setRenderTarget(cel_); R.render(qs, qc); };
  const szader = (uniforms, fragment, reszta = {}) => new THREE.ShaderMaterial({ uniforms, vertexShader: POLE, fragmentShader: `varying vec2 u;${fragment}`, depthTest: false, depthWrite: false, ...reszta });
  const dodaj = szader({ t: { value: jeden.texture } }, 'uniform sampler2D t;void main(){gl_FragColor=vec4(clamp(texture2D(t,u).rgb,0.,12.),1.);}',
    { blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor });
  const rozmyj = szader({ t: { value: null }, d: { value: new THREE.Vector2() }, ile: { value: 1 }, prog: { value: 0 } },
    `uniform sampler2D t;uniform vec2 d;uniform float ile,prog;void main(){vec3 s=vec3(0.);float w=0.;
    for(int i=-12;i<=12;i++){float x=float(i),k=exp(-x*x/50.);vec3 c=texture2D(t,u+d*x).rgb/ile;if(prog>0.)c=max(c-prog,0.);s+=min(c,vec3(8.))*k;w+=k;}gl_FragColor=vec4(s/w,1.);}`);
  const koniec = szader({ t: { value: suma.texture }, b: { value: bl1.texture }, ile: { value: 1 }, o1: { value: new THREE.Vector4() }, o2: { value: new THREE.Vector4() } },
    `uniform sampler2D t,b;uniform float ile;uniform vec4 o1,o2;
    float z(vec2 p){vec3 q=fract(vec3(p.xyx)*.1031);q+=dot(q,q.yzx+33.33);return fract((q.x+q.y)*q.z);}
    void main(){vec3 c=texture2D(t,u).rgb/ile;c+=texture2D(b,u).rgb*o1.w;c*=o1.x;vec2 v=u-.5;c*=1.-o2.x*smoothstep(.25,.85,length(v)*1.2);
    float l=dot(c,vec3(.2126,.7152,.0722));c=max(mix(vec3(l),c,o1.y),0.);
    c=pow(c/.18,vec3(o1.z))*.18; // kontrast wokół średniej szarości
    float m=max(c.r,max(c.g,c.b)),p=.72;if(m>p){float n=p+(1.-p)*(1.-exp(-(m-p)/(1.-p)));c*=n/m;c=mix(c,vec3(n),1.-1./(1.+.12*(m-n)));} // jasne miejsca gasną łagodnie do bieli
    c=mix(c*12.92,1.055*pow(max(c,1e-6),vec3(1./2.4))-.055,step(.0031308,c));
    float g=z(gl_FragCoord.xy+o2.z)+z(gl_FragCoord.xy+o2.z+71.)-1.;gl_FragColor=vec4(c+g*(o2.y+1./255.),1.);}`);

  const kam = (s.oko = new THREE.PerspectiveCamera(30, W / H, 0.05, 1000));
  const x1 = new THREE.Vector3(), y1 = new THREE.Vector3(), kier = new THREE.Vector3(), srodek = new THREE.Vector3();
  function ustawKamere() {
    const k = s.kamera;
    kam.fov = (2 * Math.atan((18 / k.mm) * (W > H ? H / W : 1)) * 180) / Math.PI; // jak aparat pełnoklatkowy: 36 mm to dłuższy bok
    kam.position.set(...k.z);
    kam.up.set(0, 1, 0);
    kam.lookAt(...k.na);
    kam.rotateZ((k.obrot || 0) * RAD);
    kam.updateProjectionMatrix();
    kam.updateMatrixWorld();
  }
  const rozrzuc = (d, promien, a, b, wynik) => { // kierunek d odchylony w kole o promieniu `promien`
    x1.set(0, 1, 0).cross(d);
    if (x1.lengthSq() < 1e-6) x1.set(1, 0, 0);
    x1.normalize();
    y1.copy(d).cross(x1);
    const r = promien * Math.sqrt(a), f = 2 * Math.PI * b;
    return wynik.copy(d).addScaledVector(x1, r * Math.cos(f)).addScaledVector(y1, r * Math.sin(f)).normalize();
  };
  function cienie(l, zas) {
    const c = l.shadow.camera, piksel = (2 * zas) / l.shadow.mapSize.x;
    c.left = c.bottom = -zas; c.right = c.top = zas; c.near = 0.01; c.far = 12 * zas;
    c.updateProjectionMatrix();
    l.shadow.normalBias = piksel * 1.2;
    l.shadow.bias = -0.0003;
  }

  s.dodaj = (...x) => { s.scena.add(...x.flat()); return x[0]; };
  /** Jedna klatka. `ustaw(t)` ustawia scenę; wołana przy każdym przebiegu, więc ruch zostawia smugę. */
  s.rysuj = (t = 0, klatkaS = 1 / 30, ustaw_ = null) => {
    const N = globalThis.__podglad ? Math.min(10, s.przebiegi) : s.przebiegi, smuga = ustaw_ ? s.migawka * klatkaS : 0;
    otoczenie();
    while (reflektory.length < s.lampy.length) {
      const l = new THREE.SpotLight(0xffffff, 0);
      l.castShadow = true;
      l.shadow.mapSize.set(1024, 1024);
      l.shadow.bias = -0.0015;
      l.shadow.normalBias = 0.02;
      s.scena.add(l, l.target);
      reflektory.push(l);
    }
    R.autoClear = true;
    R.setClearColor(0x000000, 0);
    R.setRenderTarget(suma);
    R.clear();
    for (let i = 0; i < N; i++) {
      const h = (b) => odwrotnosc(i + 1, b);
      if (smuga || !i) ustaw_?.(Math.max(0, t + ((i + 0.5) / N - 0.5) * smuga));
      ustawKamere();
      const k = s.kamera, dal = V(k.na).sub(kam.position).length();
      const [tg, td] = Array.isArray(s.tlo) ? s.tlo : [s.tlo, s.tlo];
      tloU.gora.value.set(tg); tloU.dol.value.set(td);
      tloU.od.value = dal * 0.9; tloU.do.value = dal * 3.5;
      if (s.podloga) { s.podloga.scale.setScalar(dal * 8); s.podloga.position.x = k.na[0]; s.podloga.position.z = k.na[2]; }
      // soczewka: punkt na przysłonie, a płaszczyzna ostrości stoi w miejscu; do tego ułamek piksela na gładkie krawędzie
      const os = k.ostrosc === undefined ? dal : typeof k.ostrosc === 'number' ? k.ostrosc : V(k.ostrosc).sub(kam.position).dot(kam.getWorldDirection(kier));
      const r = (k.przyslona || 0) * Math.sqrt(h(2)), f = 2 * Math.PI * h(3), lx = r * Math.cos(f), ly = r * Math.sin(f);
      kam.position.addScaledVector(x1.setFromMatrixColumn(kam.matrixWorld, 0), lx).addScaledVector(y1.setFromMatrixColumn(kam.matrixWorld, 1), ly);
      const e = kam.projectionMatrix.elements;
      e[8] += (-lx / os) * e[0] + ((h(5) - 0.5) * 2.4) / W;
      e[9] += (-ly / os) * e[5] + ((h(7) - 0.5) * 2.4) / H;
      kam.projectionMatrixInverse.copy(kam.projectionMatrix).invert();
      kam.updateMatrixWorld();
      // niebo: za każdym razem z innej strony, równo z całej półkuli
      const zas = s.zasieg || Math.max(1, dal * Math.tan((kam.fov * RAD) / 2) * Math.max(1, W / H) * 1.7);
      srodek.set(...k.na);
      const wys = (i + 0.5) / N, kat = 2 * Math.PI * ((i * 0.618034) % 1), pr = Math.sqrt(1 - wys * wys);
      kier.set(pr * Math.cos(kat), wys, pr * Math.sin(kat));
      niebo.color.set(s.niebo.dol).lerp(kolor(s.niebo.gora), wys);
      niebo.intensity = s.niebo.moc * 2 * Math.PI;
      niebo.target.position.copy(srodek);
      niebo.position.copy(srodek).addScaledVector(kier, 5 * zas);
      cienie(niebo, zas);
      slonce.visible = Boolean(s.slonce?.moc);
      if (slonce.visible) {
        rozrzuc(V(s.slonce.skad).normalize(), s.slonce.rozmiar ?? 0.12, h(11), h(13), kier);
        slonce.color.set(s.slonce.kolor || '#ffffff');
        slonce.intensity = s.slonce.moc * Math.PI;
        slonce.target.position.copy(srodek);
        slonce.position.copy(srodek).addScaledVector(kier, 5 * zas);
        cienie(slonce, zas);
      }
      reflektory.forEach((l, j) => {
        const p = s.lampy[j];
        l.visible = Boolean(p?.moc);
        if (!l.visible) return;
        const w = p.rozmiar ?? 0.4;
        l.position.set(p.z[0] + (h(17 + 2 * j) - 0.5) * w, p.z[1] + (h(19 + 2 * j) - 0.5) * w, p.z[2] + (h(23 + 2 * j) - 0.5) * w);
        l.target.position.set(...(p.na || [0, 0, 0]));
        l.angle = (p.kat ?? 45) * RAD;
        l.penumbra = 0.7;
        l.color.set(p.kolor || '#ffffff');
        l.intensity = p.moc;
      });
      R.setRenderTarget(jeden);
      R.render(s.scena, kam);
      R.autoClear = false;
      przez(dodaj, suma);
      R.autoClear = true;
    }
    const q = s.obraz;
    if (q.poswiata > 0) {
      Object.assign(rozmyj.uniforms.t, { value: suma.texture });
      rozmyj.uniforms.ile.value = N; rozmyj.uniforms.prog.value = 0.9; rozmyj.uniforms.d.value.set(0.004, 0);
      przez(rozmyj, bl2);
      rozmyj.uniforms.t.value = bl2.texture; rozmyj.uniforms.ile.value = 1; rozmyj.uniforms.prog.value = 0; rozmyj.uniforms.d.value.set(0, (0.004 * W) / H);
      przez(rozmyj, bl1);
    }
    koniec.uniforms.ile.value = N;
    koniec.uniforms.o1.value.set(q.ekspozycja, q.nasycenie, q.kontrast, q.poswiata);
    koniec.uniforms.o2.value.set(q.winieta, q.ziarno, Math.round(t * 30) % 97, 0);
    przez(koniec, null);
    ustawKamere();
  };
  /** Cały film: scena ustawiana z sekundy t, więc każda chwila jest od razu. */
  s.film = (ustaw_) => {
    window.klatka = (t, nr) => s.rysuj(t, nr > 0 ? t / nr : 1 / 30, ustaw_);
  };
  // Gdzie na ekranie stoją napisy 3D: do sprawdzenia, czy widać je w całości i dość długo.
  const pkt = new THREE.Vector3();
  globalThis.__zegar?.opisz?.(() => napisy.flatMap((g) => {
    let widac = true, w = g;
    for (; w.parent; w = w.parent) widac &&= w.visible;
    if (!widac || w !== s.scena) return [];
    const x = [], y = [];
    for (const l of g.litery) {
      if (!l.visible || l.material.opacity < 0.15) continue;
      l.updateWorldMatrix(true, false);
      const b = l.geometry.boundingBox || (l.geometry.computeBoundingBox(), l.geometry.boundingBox);
      for (const bx of [b.min.x, b.max.x]) for (const by of [b.min.y, b.max.y]) {
        pkt.set(bx, by, b.max.z).applyMatrix4(l.matrixWorld).project(kam);
        if (pkt.z > 1) return [];
        x.push(((pkt.x + 1) / 2) * innerWidth); y.push(((1 - pkt.y) / 2) * innerHeight);
      }
    }
    if (!x.length) return [];
    const [l, p, a, d] = [Math.min(...x), Math.max(...x), Math.min(...y), Math.max(...y)];
    return [{ t: g.tekst, x: l, y: a, s: p - l, w: d - a, r: (d - a) / g.tekst.split('\n').length, c: 0 }];
  }));
  return s;
}
