/* Konto w Ustawieniach: mail, komputery z Kamilem, telefony i przeglądarki, „Odłącz” i „Wyloguj wszędzie”. Profil jest pod spodem. */
import { useState, type ReactNode } from 'react';
import { UstGrupa, UstWiersz } from '../app/czesci';
import { T } from '../i18n';
import type { KontoKomputera, KontoZalozone } from '../onboarding/apiAi';
import type { ProsbaNaKomputerze } from '../onboarding/kontoUrzadzenia';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { pilotAktywny } from '../onboarding/telefon';
import { Desktop, EnvelopeSimple, Globus, HardDrives, Laptop, Odlacz, Tarcza, Telefon, Trash, Wyloguj } from '../ui/ikony';
import { opisZmiany, type Pozycja } from './dane';
import { gdzieZmiana, minuty, type KomputerKonta } from './typy';
import ZmianaMaila from './ZmianaMaila';
import './konto.css';

/** Jedno pytanie przed odcięciem dostępu. Escape i klik obok znaczą „nic nie rób”. */
export function OknoPytania({ tytul, opis, tak, nie, grozne, onTak, onNie, onClose = onNie }: { tytul: string; opis: string; tak: string; nie: string; grozne?: boolean; onTak: () => void; onNie: () => void; onClose?: () => void }) {
  const okno = useOkno(onClose);
  return (
    <div className="ka-modal" {...tloZamyka(onClose)}>
      <div ref={okno} tabIndex={-1} className="ka-dlg ks-dlg" role="alertdialog" aria-modal="true" aria-labelledby="kn-p" aria-describedby="kn-po">
        <header className="ka-dlg-head">
          <h2 id="kn-p">{tytul}</h2>
        </header>
        <div className="ks-dlg-body">
          <p id="kn-po" className="kn-skutek">
            {opis}
          </p>
          <div className="kn-przyciski">
            <button type="button" className="ka-pill is-ghost" onClick={onNie}>
              {nie}
            </button>
            <button type="button" className={`ka-pill${grozne ? ' is-danger' : ''}`} onClick={onTak}>
              {tak}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

type Pytanie = { rodzaj: 'komputer'; id: string; nazwa: string } | { rodzaj: 'urzadzenie'; u: Pozycja } | { rodzaj: 'wyloguj' | 'wszedzie' | 'usun' };

/** `komputery` null: konto nie odpowiada albo jeszcze pytamy, a urządzenia z tego komputera widać i tak. */
export default function KontoUstawienia({ mail, zalozone, poZmianieMaila, konto, komputery, urzadzenia, okno, samoKonto, zaufane, bezPolaczenia, prosby, pracuje, onProsba, onZaloguj, onWyloguj, onWszedzie, onOdlaczKomputer, onOdlacz, onWstrzymaj, onWznow, onZaufaj, onDodajTelefon, onNowyMail, onKodMaila, onUsun, onOdwolaj }: { /** null: Kamil działa bez konta (ktoś używał go wcześniej). */ mail: string | null; zalozone: KontoZalozone | null; poZmianieMaila: boolean; /** Gdzie potwierdza się zmiany konta i czy jakaś już czeka. */ konto: Pick<KontoKomputera, 'potwierdza' | 'zmiana'> | null; komputery: KomputerKonta[] | null; urzadzenia: Pozycja[]; /** Okno na komputerze z Kamilem, nie telefon. */ okno: boolean; /** Komputer z Kamilem nie odpowiada albo go nie ma: wiadomo tylko to, co mówi konto. */ samoKonto?: boolean; zaufane: boolean; bezPolaczenia: boolean; prosby: ProsbaNaKomputerze[]; pracuje: boolean; onProsba: (nr: string) => void; onZaloguj?: () => void; onWyloguj: () => void; onWszedzie: () => void; onOdlaczKomputer: (id: string, nazwa: string) => void; onOdlacz: (u: Pozycja) => void; onWstrzymaj: (u: Pozycja) => void; onWznow: (u: Pozycja) => void; onZaufaj: (u: Pozycja) => void; onDodajTelefon?: () => void; onNowyMail: (nowy: string) => Promise<unknown>; onKodMaila: (kod: string) => Promise<unknown>; onUsun: () => void; onOdwolaj: () => void }) {
  const U = T.kontoKamila.ustawienia;
  const [pytanie, setPytanie] = useState<Pytanie | null>(null);
  const [zmieniaMail, setZmieniaMail] = useState(false);
  const zmiana = zalozone ? 'tu' : bezPolaczenia ? 'nic' : gdzieZmiana(konto);
  const moze = zmiana === 'tu' || zmiana === 'czeka';
  const nazwa = (n: string, ten?: boolean): ReactNode => (
    <>
      {n}
      {ten && <span className="ks-badge">{U.toUrzadzenie}</span>}
    </>
  );
  const kiedy = (o: string) => (o ? U.ostatnio(o) : U.jeszczeNie);
  // Tego urządzenia nie odłącza się od samego siebie: do tego jest „Wyloguj”.
  const odlacz = (p: Pytanie, n: string) => (
    <button type="button" className="ka-pill is-ghost is-sm" disabled={pracuje} aria-label={`${T.wspolne.odlacz}: ${n}`} onClick={() => setPytanie(p)}>
      <Odlacz size={14} /> {T.wspolne.odlacz}
    </button>
  );
  const przycisk = (napis: string, u: Pozycja, f: (u: Pozycja) => void, glowny?: boolean) => (
    <button type="button" className={`ka-pill${glowny ? '' : ' is-ghost'} is-sm`} disabled={pracuje} aria-label={`${napis}: ${u.nazwa}`} onClick={() => f(u)}>
      {napis}
    </button>
  );
  const opis = (u: Pozycja) => {
    if (u.wstrzymane) return u.prosi ? U.prosi : U.wstrzymane;
    if (!u.id && okno) return U.tylkoKonto;
    if (u.klucz) return U.kluczCzeka;
    return [u.ten ? U.teraz : kiedy(u.ostatnio), u.wejscie && U.wejscie[u.wejscie]].filter(Boolean).join(', ');
  };
  const zmienMail = (
    <button type="button" className="ka-pill is-ghost is-sm" disabled={pracuje} onClick={() => setZmieniaMail(true)}>
      {T.kontoKamila.kod.innyMail}
    </button>
  );
  const usunKonto = (
    <UstWiersz ikona={<Trash size={18} />} nazwa={U.usun} opis={zmiana === 'gdzieindziej' ? U.usunStad(konto!.potwierdza!.nazwa) : U.usunOpis}>
      <button type="button" className="ka-pill is-danger is-sm" disabled={pracuje} onClick={() => setPytanie({ rodzaj: 'usun' })}>
        {U.usun}
      </button>
    </UstWiersz>
  );
  const zamknij = () => setPytanie(null);
  const zgoda = (f: () => void) => () => (zamknij(), f());
  const pytanieO = (p: Pytanie) => {
    if (p.rodzaj === 'komputer') return { grozne: true, tytul: U.odlaczPytanie(p.nazwa), opis: U.odlaczKomputer, tak: T.wspolne.odlacz, onTak: zgoda(() => onOdlaczKomputer(p.id, p.nazwa)) };
    if (p.rodzaj === 'urzadzenie') return { grozne: true, tytul: U.odlaczPytanie(p.u.nazwa), opis: !p.u.id ? U.odlaczZKonta : p.u.konto ? `${U.odlaczUrzadzenie} ${U.odlaczWszystko}` : U.odlaczUrzadzenie, tak: T.wspolne.odlacz, onTak: zgoda(() => onOdlacz(p.u)) };
    if (p.rodzaj === 'wszedzie') return { grozne: true, tytul: U.wszedziePytanie, opis: U.wszedzieSkutek, tak: U.wszedzie, onTak: zgoda(onWszedzie) };
    if (p.rodzaj === 'usun') return { grozne: true, tytul: U.usunPytanie, opis: zmiana === 'czeka' ? U.usunCzeka : zmiana === 'gdzieindziej' ? U.usunBezTamtego(konto!.potwierdza!.nazwa) : U.usunSkutek, tak: zmiana === 'tu' ? U.usun : U.poprosUsun, onTak: zgoda(onUsun) };
    return { tytul: U.wylogujPytanie, opis: okno ? U.wylogujOkno : samoKonto && !pilotAktywny() ? U.wylogujSamo : U.wylogujTelefon, tak: U.wyloguj, onTak: zgoda(onWyloguj) };
  };
  return (
    <>
      {bezPolaczenia && (
        <p className="ka-dlg-note kn-uwaga" role="status">
          {U.bezPolaczenia}
        </p>
      )}
      {mail && !bezPolaczenia && konto?.zmiana && (
        <section className="kn-zacheta" role="status">
          <h2>{opisZmiany(konto.zmiana).tytul}</h2>
          <p>{opisZmiany(konto.zmiana).opis}</p>
          <button type="button" className="ka-pill" disabled={pracuje} onClick={onOdwolaj}>
            {U.odwolaj}
          </button>
        </section>
      )}
      {mail && poZmianieMaila && (
        <section className="kn-zacheta" role="status">
          <p>{U.poZmianieMaila}</p>
          <button type="button" className="ka-pill" disabled={pracuje || bezPolaczenia} onClick={() => setPytanie({ rodzaj: 'wszedzie' })}>
            {U.wszedzie}
          </button>
        </section>
      )}
      {prosby.length > 0 && (
        <UstGrupa tytul={U.czeka}>
          {prosby.map((p) => (
            <UstWiersz key={p.nr} ikona={<Tarcza size={18} />} nazwa={p.nazwa || T.kontoKamila.nazwy.nowe} opis={p.stan === 'przerwana' ? T.kontoKamila.nowe.przerwanaTytul : U.prosba(minuty(p.zostalo_s))}>
              <button type="button" className="ka-pill is-sm" onClick={() => onProsba(p.nr)}>
                {U.sprawdz}
              </button>
            </UstWiersz>
          ))}
        </UstGrupa>
      )}
      {mail ? (
        <UstGrupa>
          <UstWiersz ikona={<EnvelopeSimple size={18} />} nazwa={mail} opis={U.zalogowany}>
            <div className="kn-akcje">
              {moze && zmienMail}
              <button type="button" className="ka-pill is-ghost is-sm" disabled={pracuje || bezPolaczenia} onClick={() => setPytanie({ rodzaj: 'wyloguj' })}>
                <Wyloguj size={14} /> {U.wyloguj}
              </button>
            </div>
          </UstWiersz>
        </UstGrupa>
      ) : (
        onZaloguj && (
          <section className="kn-zacheta">
            <h2>{okno ? U.bezKonta : U.bezKontaTelefon}</h2>
            <p>{okno ? U.bezKontaOpis : U.bezKontaTelefonOpis}</p>
            <button type="button" className="ka-pill" onClick={onZaloguj}>
              <EnvelopeSimple size={16} /> {U.zaloguj}
            </button>
          </section>
        )
      )}
      {zalozone && (
        <UstGrupa>
          <UstWiersz ikona={<EnvelopeSimple size={18} />} nazwa={zalozone.mail}>
            {zalozone.zmieni_mail && zmienMail}
          </UstWiersz>
          {usunKonto}
        </UstGrupa>
      )}
      {!zaufane && !samoKonto && (
        <section className="kn-zacheta">
          <h2>{U.niezaufanyTytul}</h2>
          <p>{U.niezaufany}</p>
        </section>
      )}
      {mail && komputery && komputery.length > 0 && (
        <UstGrupa tytul={U.komputery} opis={U.komputeryOpis}>
          {komputery.map((k) => (
            <UstWiersz key={k.id} ikona={k.serwer ? <HardDrives size={18} /> : <Desktop size={18} />} nazwa={nazwa(k.nazwa, k.ten)} opis={k.wlaczony ? U.teraz : kiedy(k.ostatnio)}>
              {zaufane && !k.ten && odlacz({ rodzaj: 'komputer', id: k.id, nazwa: k.nazwa }, k.nazwa)}
            </UstWiersz>
          ))}
        </UstGrupa>
      )}
      {(zaufane || urzadzenia.length > 0) && (
        <UstGrupa
          tytul={U.urzadzenia}
          opis={U.urzadzeniaOpis}
          akcja={
            onDodajTelefon && (
              <button type="button" className="ka-pill is-sm" onClick={onDodajTelefon}>
                <Telefon size={14} /> {T.kontoKamila.telefon.tytul}
              </button>
            )
          }
        >
          {urzadzenia.length === 0 && <p className="kn-pusto">{U.brakUrzadzen}</p>}
          {urzadzenia.map((u) => (
            <UstWiersz key={u.id ?? u.konto} ikona={u.rodzaj === 'telefon' ? <Telefon size={18} /> : u.rodzaj === 'komputer' ? <Laptop size={18} /> : <Globus size={18} />} nazwa={nazwa(u.nazwa, u.ten)} opis={opis(u)}>
              {zaufane && !u.ten && (
                <div className="kn-akcje">
                  {u.wstrzymane ? przycisk(U.wznow, u, onWznow, true) : u.klucz ? przycisk(U.zaufaj, u, onZaufaj, true) : u.id && przycisk(U.wstrzymaj, u, onWstrzymaj)}
                  {odlacz({ rodzaj: 'urzadzenie', u }, u.nazwa)}
                </div>
              )}
            </UstWiersz>
          ))}
        </UstGrupa>
      )}
      {mail && (
        <UstGrupa>
          <UstWiersz ikona={<Tarcza size={18} />} nazwa={U.wszedzie} opis={U.wszedzieOpis}>
            <button type="button" className="ka-pill is-danger is-sm" disabled={pracuje || bezPolaczenia} onClick={() => setPytanie({ rodzaj: 'wszedzie' })}>
              {U.wszedzie}
            </button>
          </UstWiersz>
          {zmiana === 'gdzieindziej' && <UstWiersz ikona={<EnvelopeSimple size={18} />} nazwa={U.gdzieIndziej} opis={U.gdzieIndziejOpis(konto!.potwierdza!.nazwa)} />}
          {(moze || zmiana === 'gdzieindziej') && usunKonto}
        </UstGrupa>
      )}
      {pytanie && <OknoPytania {...pytanieO(pytanie)} nie={T.wspolne.anuluj} onNie={zamknij} />}
      {zmieniaMail && <ZmianaMaila czeka={zmiana === 'czeka'} onWyslij={onNowyMail} onKod={(k) => onKodMaila(k).then(() => setZmieniaMail(false))} onClose={() => setZmieniaMail(false)} />}
    </>
  );
}
