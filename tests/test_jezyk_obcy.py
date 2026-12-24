"""Kiedy program sam nie oceni treści, bo jest w języku spoza jego list słów."""

import pytest

from openkamil.jezyk_obcy import obcy


@pytest.mark.parametrize(
    "tekst",
    [
        "Sehr geehrte Frau Weber, anbei unser Angebot für 40 Lizenzen. Der Preis gilt bis Freitag.",
        "Bitte frag mich ab jetzt immer, bevor du etwas sendest.",
        "Добрий день, надсилаємо вам пропозицію на 40 ліцензій.",
        "Доброе утро! Высылаем договор на подпись.",
        "Hola Marta, te envío la oferta que pediste. El precio es válido hasta el viernes.",
        "Bonjour, vous trouverez ci-joint notre offre pour les 40 licences.",
        "Buongiorno, in allegato il contratto che abbiamo concordato per la fornitura della merce.",
        "Olá, segue a proposta que você pediu para os 40 usuários.",
        "Dobrý den, v příloze posílám nabídku, kterou jste chtěli. Cena platí do pátku.",
        "Goedemorgen, hierbij de offerte voor 40 licenties. De prijs is geldig tot vrijdag, en niet langer.",
        "Merhaba, 40 lisans için teklifimizi ekte bulabilirsiniz. Bu fiyat cuma gününe kadar geçerlidir.",
        "Hej, här är offerten för 40 licenser och priset gäller till fredag.",
        "お見積りをお送りします。ご確認ください。",
        "您好，附件是我们的报价单，请查收。",
        "Raport dzienny\n\nSehr geehrte Frau Weber, anbei unser Angebot für 40 Lizenzen, der Preis gilt bis Freitag.",
        "Magandang umaga po ipinapadala namin ngayon ang alok namin tungkol sa apatnapung lisensya kaya pakibasa muna bago lumagda bukas",
    ],
)
def test_obcy_jezyk(tekst):
    assert obcy(tekst)


@pytest.mark.parametrize(
    "tekst",
    [
        "",
        "ok",
        "42 | 17 | 3",
        "Dzień dobry, w załączniku raport z wczoraj. Trzy nowe zgłoszenia, żadne nie jest pilne.",
        "Raport dzienny: 3 nowe leady, 2 spotkania, 0 bledow. Reszta bez zmian.",
        "Good morning, here is the daily report. Three new tickets, none of them urgent.",
        "Send it to François Lefèvre and Jürgen Müller in Köln by Friday, please.",
        "Spotkanie z Jürgenem Müllerem i François Lefèvre w Köln przesunięte na piątek.",
        "Müller GmbH, Citroën, Nestlé, Häagen-Dazs, Björk, São Paulo, Zürich",
        "Leady: 12\nSpotkania: 4\nUmowy: 1\nPrzychód: 12 400 zł",
        "Anna Nowak, Jan Kowalski, Piotr Zieliński, Maria Wiśniewska, Ewa Lis, Adam Bąk, Olga Mak, Igor Rak",
        "Café résumé review at 10, bring the naïve model notes and the new menu for the team.",
        "Deploy: api 1.4.2, web 1.4.2, worker 1.4.1 (rollback), status green, latency p95 210 ms",
        "https://example.com/der/das/und/ist/nicht?q=für",
        "Zadanie gotowe",
        "Volkswagen Leasing und Finanz, faktura nr 14/2026 opłacona, przelew wyszedł dziś rano z konta firmowego.",
    ],
)
def test_polski_angielski_i_nazwy(tekst):
    assert not obcy(tekst)
