"""Bot w Slacku (Bolt for Python: Socket Mode albo zdarzenia z centrali). Reguły rozmowy są we wspólnym rdzeniu `openkamil.rozmowa`."""

from slack_bolt import App
from slack_sdk import WebClient

from openkamil.config import Ustawienia
from openkamil.kanaly import slack_uprawnienia
from openkamil.kanaly.slack import SlackKanal, zarejestruj
from openkamil.rozmowa import Rozmowa
from openkamil.rozmowa.obsluga import Uruchom, Wykonawca, wykonawca_tymczasowy


def utworz_bota(
    u: Ustawienia,
    wykonawca: Wykonawca = wykonawca_tymczasowy,
    uruchom: Uruchom | None = None,
    client: WebClient | None = None,
    **opcje_bolt,
) -> App | None:
    """Zwraca aplikację Bolt albo None, gdy brak tokenów (serwer działa wtedy bez Slacka).

    Z gotowym `client` (Slack dodany przyciskiem przez centralę) tokeny w ustawieniach nie są potrzebne."""
    if client is None and not u.slack_wlaczony:
        return None
    client = client or WebClient(token=u.slack_bot_token.get_secret_value())
    slack_uprawnienia.pilnuj(client)
    app = App(client=client, token_verification_enabled=False, **opcje_bolt)
    rozmowa = Rozmowa(SlackKanal(app.client), wykonawca, uruchom)
    zarejestruj(app, rozmowa)
    if uruchom is None:
        from openkamil.kolejka import kolejka

        kolejka().zarejestruj(rozmowa)  # podejmie zlecenia z bazy po restarcie
    return app
