/* „Ten Mac pracuje całą dobę” w Ustawieniach, Dane i prywatność. Widać je tylko w aplikacji na Macu, która to umie. */
import { T } from '../i18n';
import { jestCalaDoba, otworzUstawieniaMaca, useCalaDoba, wiersze } from '../onboarding/calaDoba';
import { Check } from '../ui/ikony';
import { Przelacznik, UstGrupa, UstWiersz } from './czesci';

export function CalaDoba() {
  return jestCalaDoba() ? <Grupa /> : null;
}

function Grupa() {
  const C = T.wlasnySerwer.calaDoba;
  const { stan, blad, ustaw } = useCalaDoba();
  return (
    <UstGrupa tytul={C.tytul} opis={C.opis} cel="cala-doba">
      <UstWiersz nazwa={C.przelacznik} opis={C.przelacznikOpis}>
        {stan ? <Przelacznik wl={stan.wlaczone} onZmien={ustaw} etykieta={C.przelacznik} /> : <span className="ks-val">{C.sprawdzam}</span>}
      </UstWiersz>
      {blad && (
        <p className="ks-uwaga" role="alert">
          {C.nieZapisano}
        </p>
      )}
      {stan?.wlaczone &&
        wiersze(stan, C).map((w) => (
          <UstWiersz key={w.id} wciecie nazwa={C[w.id].nazwa} opis={w.tekst}>
            {w.stan === 'dobrze' ? (
              <span className="ka-ok">
                <Check size={14} weight="bold" /> {C.dobrze}
              </span>
            ) : w.ustawienia ? (
              <button type="button" className="ka-pill is-ghost is-sm" onClick={() => otworzUstawieniaMaca(w.ustawienia!)}>
                {C.otworzUstawienia}
              </button>
            ) : (
              <span className="ks-val">{w.stan === 'nieznane' ? C.nieWiem : C.uwaga}</span>
            )}
          </UstWiersz>
        ))}
    </UstGrupa>
  );
}
