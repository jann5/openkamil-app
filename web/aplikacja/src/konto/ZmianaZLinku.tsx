/* Stary link z parą (#para=…) otwarty na telefonie połączonym z innym komputerem: najpierw pytanie, to samo co przy nowym kodzie QR. */
import { przyjmijParowanie } from '../onboarding/telefon';
import { naStart } from './drogaMaila';
import { EkranZmianyKomputera } from './TelefonZKodu';

export default function ZmianaZLinku() {
  const zmien = () => {
    przyjmijParowanie();
    location.reload(); // teksty i rozmowy nowego komputera wybiera start strony
  };
  return <EkranZmianyKomputera tenSam={false} onZmien={zmien} onZostaw={naStart} />;
}
