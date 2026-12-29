/* Jedyne wejście do „Własny serwer” poza Ustawieniami: mały link pod ofertą serwera, a gdy serwera nie sprzedajemy, na pierwszym ekranie. */
import { T } from '../i18n';
import { WLASNY_SERWER } from './wlasnyWlaczony';

export function LinkWlasny({ onWlasny }: { onWlasny: () => void }) {
  if (!WLASNY_SERWER) return null;
  return (
    <p className="ok-wl-link">
      <button type="button" className="ok-link" onClick={onWlasny}>
        {T.wlasnySerwer.wejscia.link}
      </button>
    </p>
  );
}
