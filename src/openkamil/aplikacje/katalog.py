"""Gotowa lista popularnych usług z oficjalnymi zdalnymi serwerami MCP.

Każda pozycja sprawdzona na żywo (21.12.2026), bez logowania na konta: serwer odpowiada na MCP, publiczne podają listę
narzędzi, a usługi z logowaniem jednym przyciskiem przyjmują rejestrację OpenKamil i otwierają swoją stronę logowania.
- „oauth”: logowanie jednym przyciskiem (serwer pozwala aplikacji zarejestrować się sama, bez konta dewelopera).
- „oauth_klient”: logowanie przez OAuth, ale usługa wymaga własnej aplikacji OAuth (identyfikator klienta wpisuje
  człowiek w aplikacji OpenKamil, sekret trafia do sejfu).
- „klucz”: token albo klucz API w nagłówku (trafia do sejfu, nigdy do modelu).
- „brak”: serwer publiczny, bez logowania (dokumentacja, wiedza publiczna).

Czego tu nie ma i dlaczego:
- Dropbox: serwer działa, ale rejestrację dostają tylko wybrani partnerzy, więc logowanie nie przejdzie.
- Zoom: nie ma publicznego serwera MCP pod znanym adresem.
- Calendly i Pipedrive: serwery odpowiadają, ale logowanie nie jest sprawdzone. Można je dodać własnym adresem.

Jira i Confluence: adres v1 działa do marca 2027, potem tylko https://mcp.atlassian.com/v2/mcp (inny serwer logowania).
"""

from __future__ import annotations

from dataclasses import dataclass

OAUTH, OAUTH_KLIENT, KLUCZ, BRAK = "oauth", "oauth_klient", "klucz", "brak"
LOGOWANIA = (OAUTH, OAUTH_KLIENT, KLUCZ, BRAK)


@dataclass(frozen=True)
class Pozycja:
    id: str
    nazwa: str
    adres: str
    logowanie: str
    opis: str
    wskazowka: str = ""  # gdzie wziąć klucz albo identyfikator klienta


KATALOG: tuple[Pozycja, ...] = (
    # Logowanie jednym przyciskiem
    Pozycja("notion", "Notion", "https://mcp.notion.com/mcp", OAUTH, "strony, bazy i komentarze"),
    Pozycja("linear", "Linear", "https://mcp.linear.app/mcp", OAUTH, "zadania, projekty i cykle"),
    Pozycja("atlassian", "Jira i Confluence", "https://mcp.atlassian.com/v1/mcp", OAUTH, "zgłoszenia Jira, strony"),
    Pozycja("stripe", "Stripe", "https://mcp.stripe.com", OAUTH, "płatności, klienci i faktury (odczyt, zmiany kartą)"),
    Pozycja("sentry", "Sentry", "https://mcp.sentry.dev/mcp", OAUTH, "błędy aplikacji i wydania"),
    Pozycja("intercom", "Intercom", "https://mcp.intercom.com/mcp", OAUTH, "rozmowy z klientami i kontakty"),
    Pozycja("monday", "monday.com", "https://mcp.monday.com/mcp", OAUTH, "tablice i zadania"),
    Pozycja("canva", "Canva", "https://mcp.canva.com/mcp", OAUTH, "projekty graficzne"),
    Pozycja("paypal", "PayPal", "https://mcp.paypal.com/mcp", OAUTH, "transakcje i faktury"),
    Pozycja("square", "Square", "https://mcp.squareup.com/mcp", OAUTH, "sprzedaż, katalog i klienci"),
    Pozycja("webflow", "Webflow", "https://mcp.webflow.com/mcp", OAUTH, "strony i treści CMS"),
    Pozycja("wix", "Wix", "https://mcp.wix.com/mcp", OAUTH, "strony i sklep"),
    Pozycja("vercel", "Vercel", "https://mcp.vercel.com", OAUTH, "projekty i wdrożenia"),
    Pozycja("airtable", "Airtable", "https://mcp.airtable.com/mcp", OAUTH, "bazy i tabele"),
    Pozycja("clickup", "ClickUp", "https://mcp.clickup.com/mcp", OAUTH, "zadania i dokumenty"),
    Pozycja("todoist", "Todoist", "https://ai.todoist.net/mcp", OAUTH, "zadania i projekty"),
    Pozycja("supabase", "Supabase", "https://mcp.supabase.com/mcp", OAUTH, "bazy i projekty"),
    Pozycja("neon", "Neon", "https://mcp.neon.tech/mcp", OAUTH, "bazy PostgreSQL w chmurze"),
    Pozycja("netlify", "Netlify", "https://netlify-mcp.netlify.app/mcp", OAUTH, "strony i wdrożenia"),
    Pozycja("zapier", "Zapier", "https://mcp.zapier.com/api/mcp/mcp", OAUTH, "akcje w tysiącach aplikacji"),
    Pozycja("close", "Close", "https://mcp.close.com/mcp", OAUTH, "CRM: leady i szanse sprzedaży"),
    Pozycja("attio", "Attio", "https://mcp.attio.com/mcp", OAUTH, "CRM: firmy, osoby i notatki"),
    Pozycja("miro", "Miro", "https://mcp.miro.com/", OAUTH, "tablice"),
    Pozycja("gitlab", "GitLab", "https://gitlab.com/api/v4/mcp", OAUTH, "projekty, zgłoszenia i scalenia"),
    # Wymagają własnej aplikacji OAuth albo tokenu
    Pozycja(
        "github",
        "GitHub",
        "https://api.githubcopilot.com/mcp/",
        KLUCZ,
        "repozytoria, zgłoszenia i pull requesty",
        "Klucz osobisty z GitHub → Settings → Developer settings → Personal access tokens.",
    ),
    Pozycja(
        "asana",
        "Asana",
        "https://mcp.asana.com/v2/mcp",
        OAUTH_KLIENT,
        "zadania i projekty",
        "Identyfikator i sekret aplikacji z Asana → Developer Console (adres powrotu pokaże OpenKamil).",
    ),
    Pozycja(
        "hubspot",
        "HubSpot",
        "https://mcp.hubspot.com/",
        OAUTH_KLIENT,
        "CRM: kontakty, firmy i transakcje",
        "Identyfikator i sekret aplikacji z ustawień deweloperskich HubSpot (adres powrotu pokaże OpenKamil).",
    ),
    Pozycja(
        "box",
        "Box",
        "https://mcp.box.com/",
        OAUTH_KLIENT,
        "pliki i foldery",
        "Identyfikator i sekret aplikacji z Box → Developer Console (adres powrotu pokaże OpenKamil).",
    ),
    # Publiczne, bez logowania
    Pozycja(
        "microsoft_learn", "Microsoft Learn", "https://learn.microsoft.com/api/mcp", BRAK, "dokumentacja Microsoft"
    ),
    Pozycja("deepwiki", "DeepWiki", "https://mcp.deepwiki.com/mcp", BRAK, "opisy publicznych repozytoriów GitHub"),
    Pozycja(
        "cloudflare_docs", "Cloudflare Docs", "https://docs.mcp.cloudflare.com/mcp", BRAK, "dokumentacja Cloudflare"
    ),
    Pozycja("aws_knowledge", "AWS Knowledge", "https://knowledge-mcp.global.api.aws", BRAK, "dokumentacja AWS"),
    Pozycja("context7", "Context7", "https://mcp.context7.com/mcp", BRAK, "aktualna dokumentacja bibliotek"),
    Pozycja("huggingface", "Hugging Face", "https://huggingface.co/mcp", BRAK, "modele, zbiory danych i artykuły"),
)


def pozycja(id_: str) -> Pozycja | None:
    return next((k for k in KATALOG if k.id == id_), None)
