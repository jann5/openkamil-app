/*
 * Specjaliści w polu rozmowy: menu „+” › Specjalista i znaczek z nazwą tego, kto prowadzi otwartą rozmowę.
 */
import { useEffect, useState } from 'react';
import { apiAi } from '../onboarding/apiAi';
import { T } from '../i18n';
import { Osoba, Plus, UsersThree, W_dol } from '../ui/ikony';
import { MenuNaglowek, MenuPoz, MenuSep } from './czesci';

const t = T.specjalistaPola;

/** Kto prowadzi tę rozmowę. null: zwykły Kamil (także nowa rozmowa), undefined: nie wiadomo (starszy serwer, telefon). */
export function useProwadzi(rozmowa: string | null, zajety: boolean): string | null | undefined {
  const [stan, setStan] = useState<{ rozmowa: string; nazwa: string | null } | null>(null);
  useEffect(() => {
    if (!rozmowa) return;
    let trwa = true;
    // Prowadzący zmienia się na początku pracy, a czasem w jej trakcie (jeden oddaje sprawę drugiemu).
    void apiAi.ktoProwadzi(rozmowa).then(
      (o) => trwa && setStan({ rozmowa, nazwa: o.nazwa }),
      () => undefined,
    );
    return () => {
      trwa = false;
    };
  }, [rozmowa, zajety]);
  if (!rozmowa) return null;
  return stan?.rozmowa === rozmowa ? stan.nazwa : undefined;
}

export function ZnaczekProwadzi({ nazwa, otwarte, onClick }: { nazwa: string; otwarte: boolean; onClick: () => void }) {
  return (
    <button type="button" className="ka-cchip is-on" title={t.prowadzi(nazwa)} aria-label={t.prowadzi(nazwa)} aria-haspopup="menu" aria-expanded={otwarte} onClick={onClick}>
      <Osoba size={16} />
      <span className="ka-cchip-txt">{nazwa}</span>
      <W_dol size={14} />
    </button>
  );
}

/** `teraz`: do kogo pójdzie następna wiadomość. null: zwykły Kamil, undefined: nie wiadomo. */
export function MenuSpecjalistow({ teraz, onWybierz, onWszyscy }: { teraz: string | null | undefined; onWybierz: (nazwa: string | null) => void; onWszyscy: () => void }) {
  const [lista, setLista] = useState<{ klucz: string; nazwa: string; opis: string }[] | 'blad' | null>(null);
  useEffect(() => {
    let trwa = true;
    void apiAi.gotowiSpecjalisci().then(
      (o) => trwa && setLista(o.specjalisci.filter((x) => x.wlaczony)),
      () => trwa && setLista('blad'),
    );
    return () => {
      trwa = false;
    };
  }, []);
  if (lista === null) return <MenuNaglowek>{t.wczytuje}</MenuNaglowek>;
  if (lista === 'blad') return <MenuPoz ikona={<UsersThree size={18} />} nazwa={t.blad} onClick={onWszyscy} />;
  if (!lista.length)
    return (
      <>
        <MenuNaglowek>{t.brak}</MenuNaglowek>
        <MenuPoz ikona={<Plus size={18} />} nazwa={t.wlacz} onClick={onWszyscy} />
      </>
    );
  return (
    <>
      <MenuNaglowek>{t.tytul}</MenuNaglowek>
      <MenuPoz rola="menuitemradio" nazwa={t.kamil} opis={t.kamilOpis} wybrane={teraz === null} onClick={() => onWybierz(null)} />
      {lista.map((x) => (
        <MenuPoz key={x.klucz} rola="menuitemradio" nazwa={x.nazwa} opis={x.opis} wybrane={x.nazwa === teraz} onClick={() => onWybierz(x.nazwa)} />
      ))}
      <MenuSep />
      <MenuPoz ikona={<Plus size={18} />} nazwa={t.wszyscy} onClick={onWszyscy} />
    </>
  );
}
