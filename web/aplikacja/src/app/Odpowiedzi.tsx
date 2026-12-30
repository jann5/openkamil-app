import { useCallback, useEffect, useState } from 'react';
import { apiAi, MODEL_PLANU, type KontoAi, type ModelAi, type WyborKanalu, type WyborPracy, type ZgodaStala } from '../onboarding/apiAi';
import { BladWczytania } from './BladWczytania';
import { ZdanieZEkranem } from './OtworzEkran';
import { UstGrupa, UstWiersz, Wybor } from './czesci';
import { nazwaWysilku } from './kontaAi';
import type { KomId } from './Komunikatory';
import { trescBledu } from '../onboarding/bledyApi';
import { T } from '../i18n';
import { kolejkaZapisu, type StanZapisu } from './kolejkaZapisu';

const O = T.odpowiedzi;

const klucz = (k: KontoAi | WyborPracy) => k.dostawca + '/' + k.konto;
const konto = (k: KontoAi): WyborPracy => ({ dostawca: k.dostawca, konto: k.konto, model: null, wysilek: null });

const FIRMY: Record<string, string> = { 'ai:chatgpt': 'ChatGPT', 'ai:claude': 'Claude', 'ai:copilot': 'GitHub Copilot', 'ai:gemini': 'Gemini', 'ai:cursor': 'Cursor', 'ai:grok': 'Grok' };

/** Zapisane „Tak, zawsze” dla drugiego dostawcy AI (src/openkamil/zgoda_dostawcy.py). Cofnięcie działa od razu. */
function ZgodyNaDrugaFirme() {
  const [zgody, setZgody] = useState<ZgodaStala[] | null>(null);
  const [trwa, setTrwa] = useState<number | null>(null);
  const [blad, setBlad] = useState('');
  const wczytaj = useCallback(async () => {
    try {
      const s = await apiAi.zgody();
      setZgody(s.zgody.filter(z => z.rodzaj === 'dostawca_ai'));
      setBlad('');
    } catch (e) {
      setBlad(trescBledu(e, T.zgody.nieWczytano));
    }
  }, []);
  useEffect(() => {
    void wczytaj();
  }, [wczytaj]);
  const cofnij = async (id: number) => {
    setTrwa(id);
    setBlad('');
    try {
      await apiAi.cofnijZgode(id);
      setZgody(l => l && l.filter(z => z.id !== id));
    } catch (e) {
      setBlad(trescBledu(e, T.zgody.nieCofnieto));
    } finally {
      setTrwa(null);
    }
  };
  return <>
    {zgody?.map(z => <UstWiersz key={z.id} nazwa={O.drugaFirma(z.odbiorcy.map(o => FIRMY[o] ?? o).join(', '))}
      opis={O.drugaFirmaOpis(z.osoba === 'Ty' ? null : z.osoba)}>
      <button type="button" className="ka-pill is-ghost is-sm" disabled={trwa === z.id} onClick={() => void cofnij(z.id)}>{T.zgody.cofnij}</button>
    </UstWiersz>)}
    {blad && (zgody ? <p role="alert" className="kk-blad">{blad}</p> : <BladWczytania blad={blad} onPonow={wczytaj} />)}
  </>;
}

export function Odpowiedzi({ id }: { id: KomId }) {
  const [konta, setKonta] = useState<KontoAi[]>([]);
  const [dane, setDane] = useState<WyborKanalu | null>(null);
  const [modele, setModele] = useState<ModelAi[] | null>(null);
  const [blad, setBlad] = useState('');
  const [stan, setStan] = useState<'start' | 'gotowe'>('start');
  const [zapis, setZapis] = useState<StanZapisu>({ co: 'nic' });
  const [kolejka] = useState(() => kolejkaZapisu(setZapis));
  const [proba, ponow] = useState(0);
  const w = dane?.wybor;
  const aktywne = konta.find(k => w && klucz(k) === klucz(w));

  useEffect(() => {
    let zyje = true;
    setStan('start');
    setBlad('');
    setDane(null);
    kolejka.wyczysc();
    Promise.all([apiAi.konta(), apiAi.ustawieniaKanalu(id)]).then(([lista, { ustawienia }]) => {
      if (!zyje) return;
      const k = lista.filter(x => x.dostepny && (x.zalogowany || x.wskazowka)); // wyłączony program z modelem wróci, gdy człowiek go włączy
      setKonta(k);
      setDane(ustawienia ?? (k.length ? { wybor: konto(k.find(x => x.zalogowany) ?? k[0]), limit: 'pytaj', zapasowe: null } : null));
      setStan('gotowe');
    }).catch(() => { if (zyje) setBlad(O.nieUstawienia); });
    return () => { zyje = false; };
  }, [id, proba, kolejka]);

  useEffect(() => {
    let zyje = true;
    setModele(null);
    if (!aktywne) return;
    setBlad('');
    apiAi.modele(aktywne.dostawca, aktywne.konto).then(m => {
      if (zyje) setModele(m.modele);
    }).catch(() => { if (zyje) setBlad(O.nieModele); });
    return () => { zyje = false; };
  }, [aktywne]);

  /** Bez zapasowego, które może pracować, komputer odrzuci całość: czekamy, aż człowiek je wybierze. */
  const bezZapasowego = (d: WyborKanalu) => d.limit === 'zapasowe'
    && !konta.some(k => d.zapasowe && klucz(k) === klucz(d.zapasowe) && klucz(k) !== klucz(d.wybor));
  const zapisz = (d: WyborKanalu) => kolejka.zapisz(() => apiAi.zapiszKanal(id, d));
  // Każda zmiana obowiązuje od razu, bez osobnego przycisku.
  const zmien = (patch: Partial<WyborKanalu>) => {
    if (!dane) return;
    const nowe = { ...dane, ...patch };
    setDane(nowe);
    if (bezZapasowego(nowe)) kolejka.wyczysc();
    else void zapisz(nowe);
  };
  const opcje = konta.map((k, i) => ({
    id: klucz(k), nazwa: k.nazwa + ' · ' + (k.etykieta || T.konta.glowne) + (k.dostawca === 'lokalny' ? '' : k.tozsamosc ? ' · ' + k.tozsamosc : konta.filter(x => x.dostawca === k.dostawca).length > 1 ? ' (' + (i + 1) + ')' : ''),
  }));
  const inne = konta.filter(k => !w || klucz(k) !== klucz(w));
  const zapas = inne.find(k => dane?.zapasowe && klucz(k) === klucz(dane.zapasowe));
  const model = modele?.find(m => m.slug === w?.model);
  const poziomy = model?.wysilki ?? [];
  const limity = [
    { id: 'pytaj', nazwa: O.zapytaj },
    { id: 'stop', nazwa: O.zatrzymaj, opis: O.zatrzymajOpis },
    ...(inne.length ? [{ id: 'zapasowe', nazwa: O.zapasowe }] : []),
  ];
  const brakZapasowego = !!dane && bezZapasowego(dane);
  const niedostepny = !!w?.model && !!modele && !model;
  const brakPoziomu = !!w?.wysilek && !!modele && !poziomy.some(p => p.id === w.wysilek);
  return <UstGrupa tytul={{ slack: O.tytulSlack, teams: O.tytulTeams, telegram: O.tytulTelegram, discord: O.tytulDiscord }[id]}
    opis={{ slack: O.opisSlack, teams: O.opisTeams, telegram: O.opisTelegram, discord: O.opisDiscord }[id]}
    akcja={<small role="status">{zapis.co === 'trwa' ? T.wspolne.zapisuje : zapis.co === 'zapisano' ? O.zapisano : ''}</small>}>
    {blad && (stan === 'start' || (aktywne && !modele) ? <BladWczytania blad={blad} onPonow={() => ponow(x => x + 1)} /> : <p role="alert" className="kk-blad">{blad}</p>)}
    {zapis.co === 'blad' && dane && <p role="alert" className="kk-blad">{trescBledu(zapis.blad, O.nieZapisano)}{' '}
      <button type="button" className="ka-link" onClick={() => void zapisz(dane)}>{T.wspolne.sprobujPonownie}</button></p>}
    {stan === 'start' && !blad && <p role="status">{O.pobieramUstawienia}</p>}
    {stan !== 'start' && !konta.length && <ZdanieZEkranem tekst={O.polaczKonto} />}
    {!!konta.length && dane && w && <>
      <UstWiersz nazwa={O.kontoAi}>
        <Wybor etykieta={O.kontoAi} wartosc={klucz(w)} opcje={aktywne ? opcje : [{ id: klucz(w), nazwa: O.kontoNiedostepne }, ...opcje]}
          onZmien={v => {
            const k = konta.find(x => klucz(x) === v);
            if (k && k !== aktywne) zmien({ wybor: konto(k), ...(dane.zapasowe && klucz(dane.zapasowe) === v ? { limit: 'pytaj', zapasowe: null } : {}) });
          }} />
      </UstWiersz>
      {aktywne && !modele && !blad && <p role="status">{O.pobieramModele}</p>}
      {aktywne && modele && <>
        <UstWiersz nazwa={O.model}>
          <Wybor etykieta={O.model} wartosc={w.model ?? ''} opcje={[
            ...(niedostepny ? [{ id: w.model!, nazwa: O.modelNiedostepny(w.model!) }] : []),
            { id: '', nazwa: O.zalecany(modele.find(m => m.zalecany)?.nazwa ?? null) },
            ...modele.filter(m => m.slug && (!m.zapisany || m.slug === w.model)).map(m => ({ id: m.slug!, nazwa: m.slug === MODEL_PLANU && m.nazwa === MODEL_PLANU ? T.pole.modelZPlanu : m.nazwa })),
          ]} onZmien={v => { if (v !== (w.model ?? '')) zmien({ wybor: { ...w, model: v || null, wysilek: null } }); }} />
        </UstWiersz>
        <UstWiersz nazwa={O.dokladnosc}>
          {poziomy.length ? <Wybor etykieta={O.dokladnosc} wartosc={w.wysilek ?? ''} opcje={[
            ...(brakPoziomu ? [{ id: w.wysilek!, nazwa: O.dokladnoscNiedostepna }] : []),
            { id: '', nazwa: T.pole.jakZwykle }, ...poziomy.map(p => ({ id: p.id, nazwa: nazwaWysilku(p.id) })),
          ]} onZmien={v => { if (v !== (w.wysilek ?? '')) zmien({ wybor: { ...w, wysilek: v || null } }); }} /> : <span>{T.pole.jakZwykle}</span>}
        </UstWiersz>
      </>}
      <UstWiersz nazwa={O.poLimicie}>
        <Wybor etykieta={O.poLimicie} wartosc={dane.limit} opcje={limity}
          onZmien={v => { if (v !== dane.limit) zmien({ limit: v as WyborKanalu['limit'], zapasowe: v === 'zapasowe' ? konto(inne[0]) : null }); }} />
      </UstWiersz>
      {dane.limit === 'zapasowe' && <UstWiersz nazwa={O.kontoZapasowe} opis={O.kontoZapasoweOpis}>
        {inne.length > 0 && <Wybor etykieta={O.kontoZapasowe} wartosc={dane.zapasowe ? klucz(dane.zapasowe) : ''} opcje={opcje.filter(o => o.id !== klucz(w))}
          onZmien={v => zmien({ zapasowe: konto(inne.find(k => klucz(k) === v)!) })} />}
      </UstWiersz>}
      {dane.limit === 'zapasowe' && zapas?.wskazowka && <p role="status">{zapas.wskazowka}</p>}
      <ZgodyNaDrugaFirme />
      {brakZapasowego && <p role="alert">{O.wybierzZapasowe}</p>}
    </>}
  </UstGrupa>;
}
