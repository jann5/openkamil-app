/*
 * „Gdzie ma pracować Kamil?” zaraz po zalogowaniu. Kto ma już Kamila, najpierw widzi swoje komputery i serwer, bo zwykle
 * chce tego samego Kamila, a nie drugiego, pustego. Na telefonie nie ma „tego komputera”.
 */
import { T } from '../i18n';
import Rama from '../onboarding/Rama';
import DwieDrogi, { cenaNaKarcie } from '../onboarding/DwieDrogi';
import type { Oferta } from '../onboarding/serwery';
import { Route } from '../onboarding/WyborMiejsca';
import { Desktop, HardDrives, Laptop } from '../ui/ikony';
import type { KomputerKonta } from './typy';
import './konto.css';

export default function GdziePracuje({ komputery, telefon, oferta, onKomputer, onTen, onSerwer, onZainstaluj, blad, okno, konto, onWstecz }: { komputery: KomputerKonta[]; telefon?: boolean; /** Oferta serwera, gdy da się go kupić. Inaczej null i o serwerze nie ma mowy. */ oferta: Oferta | null; onKomputer: (id: string) => void; onTen: () => void; onSerwer: () => void; onZainstaluj: () => void; /** Prośba do wybranego komputera nie ruszyła. */ blad?: string | null; /** Aplikacja na komputerze: własny wstęp i opis „Na tym komputerze”. */ okno?: { intro?: string; tutaj?: string }; /** Wejście samym mailem: konto da się stąd otworzyć, a zmianę, która na nim czeka, widać od razu. */ konto?: { mail: string; czeka: string | null; onOtworz: () => void }; onWstecz?: () => void }) {
  const G = T.kontoKamila.gdzie;
  const ma = komputery.length > 0;
  const nowySerwer = oferta && !komputery.some((k) => k.serwer) ? oferta : null;
  const nowe = !ma && nowySerwer ? (
    <DwieDrogi oferta={nowySerwer} telefon={telefon} onSerwer={onSerwer} onKomputer={telefon ? onZainstaluj : onTen} />
  ) : (
    <ul className={`ok-routes${ma ? ' is-male' : ''}`} aria-labelledby={ma ? 'kn-nowe' : undefined} aria-label={ma ? undefined : G.tytul}>
      {nowySerwer && (
        <li>
          <Route icon={<HardDrives size={23} />} title={T.serwer.wybor.serwer} detail={T.serwer.wybor.osobny(cenaNaKarcie(nowySerwer))} onClick={onSerwer} />
        </li>
      )}
      <li>
        {telefon ? (
          <Route icon={<Desktop size={23} />} title={G.zainstaluj} detail={G.zainstalujOpis} onClick={onZainstaluj} />
        ) : (
          <Route icon={<Laptop size={23} />} title={G.tenKomputer} detail={okno?.tutaj ?? (ma ? G.osobny : G.tenKomputerOpis)} onClick={onTen} main={!ma} />
        )}
      </li>
    </ul>
  );
  return (
    <Rama ekran="konto/gdzie" tytul={G.tytul} intro={okno?.intro} wstecz={onWstecz} komputer auto>
      {blad && (
        <p role="alert" className="ok-err">
          {blad}
        </p>
      )}
      {konto?.czeka && (
        <section className="kn-czeka" role="status">
          <h2>{konto.czeka}</h2>
          <button type="button" className="ok-link" onClick={konto.onOtworz}>
            {G.zobaczKonto}
          </button>
        </section>
      )}
      {ma && (
        <>
          <h2 className="kn-naglowek" id="kn-moje">
            {G.moje}
          </h2>
          <ul className="ok-routes is-male" aria-labelledby="kn-moje">
            {komputery.map((k, i) => (
              <li key={k.id}>
                <Route
                  icon={k.serwer ? <HardDrives size={23} /> : <Desktop size={23} />}
                  title={k.nazwa}
                  detail={
                    k.serwer ? (
                      G.serwer
                    ) : k.wlaczony ? (
                      <span className="kn-wlaczony">{G.wlaczony}</span>
                    ) : (
                      G.wylaczony(k.ostatnio)
                    )
                  }
                  onClick={() => onKomputer(k.id)}
                  main={i === 0}
                />
              </li>
            ))}
          </ul>
        </>
      )}
      {/* Telefon jest pilotem: kto ma już Kamila, nie potrzebuje tu zaczynać od nowa. */}
      {ma && !telefon && (
        <h2 className="kn-naglowek" id="kn-nowe">
          {okno?.tutaj ? T.kontoKamila.okno.albo : G.nowe}
        </h2>
      )}
      {(!ma || !telefon) && nowe}
      {konto && (
        <p className="ok-sr-drobne">
          <button type="button" className="ok-link" onClick={konto.onOtworz}>
            {T.kontoKamila.ustawienia.twojeKonto}
          </button>
        </p>
      )}
    </Rama>
  );
}
