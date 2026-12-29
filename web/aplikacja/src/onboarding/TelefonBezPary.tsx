/*
 * Ikona Kamila na ekranie początkowym, która nie zna pary z komputerem (np. dodana na iPhonie przed parowaniem albo
 * po wyczyszczeniu danych), albo telefon, który komputer odłączył. Zamiast ekranu „Pobierz aplikację” mówi, jak
 * połączyć telefon od nowa.
 */
import '../app/app.css';
import { naIos } from './telefonEkran';
import { odlaczonaOdSerwera, odlaczonaOdWlasnego } from './serweryApi';
import { odlaczonyNaKomputerze, zamknijOdlaczenie } from './telefon';
import { urzadzenie } from './telefonPwa';
import { ADRES_WEJSCIA_MAILEM, WEJSCIE_MAILEM } from '../konto/drogaMaila';
import { T } from '../i18n';

const B = T.telefon.bezPary;

export default function TelefonBezPary() {
  const u = urzadzenie();
  const ios = naIos(u);
  const odlaczony = odlaczonyNaKomputerze();
  if (odlaczonaOdWlasnego())
    return (
      <main className="kt-bez-pary">
        <h1>{T.wlasnySerwer.odlaczone.tytul}</h1>
        <p>{T.wlasnySerwer.odlaczone.opis}</p>
        <p>
          <code>{T.wlasnySerwer.naSerwerze.polacz}</code>
        </p>
      </main>
    );
  if (odlaczonaOdSerwera())
    return (
      <main className="kt-bez-pary">
        <h1>{T.serwer.odlaczone.tytul}</h1>
        <p>{T.serwer.odlaczone.opis}</p>
        <a href="?sciezka=serwer&widok=moj">
          {T.serwer.wejscia.twoj}
        </a>
      </main>
    );
  return (
    <main className="kt-bez-pary">
      <h1>{odlaczony ? B.odlaczony : B.tytul}</h1>
      <ol>
        {ios && <li>{B.usunIkone}</li>}
        <li>{B.otworzAplikacje}</li>
        <li>{B.zeskanuj}</li>
        {ios && <li>{B.doEkranu}</li>}
      </ol>
      {WEJSCIE_MAILEM && <a href={ADRES_WEJSCIA_MAILEM}>{T.kontoKamila.telefon.mailem}</a>}
      {odlaczony && !u.zEkranu && (
        <button
          type="button"
          onClick={() => {
            zamknijOdlaczenie();
            location.reload();
          }}
        >
          {B.zamknij}
        </button>
      )}
    </main>
  );
}
