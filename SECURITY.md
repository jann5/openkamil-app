# Security policy

[Polski](#zasady-bezpieczeństwa)

## Reporting a vulnerability

Please do not report security problems in public issues, pull requests or discussions.

Open the **Security** tab of this repository and choose **Report a vulnerability**. Only the maintainers see such a report.

Include:

- what is affected (desktop app, team server, website or relay) and which version or commit,
- steps to reproduce, or a proof of concept,
- the impact you expect, for example data exposure or running code on someone else's computer.

We aim to confirm a report within 3 working days and to share a plan for a fix within 14 days. Please give us a reasonable time to release a fix before you disclose the problem publicly. We will credit you in the changelog if you want.

## Supported versions

Only the latest public release of the desktop app and the current `main` branch receive security fixes. On a Mac, the app installs updates through its **Update** button and only when they carry a valid OpenKamil signature.

## Scope

In scope: code in this repository and the services it deploys (openkamil.com, downloads under `/pobierz/`, the relay). Out of scope: the AI providers' own programs (Claude Code, Codex), Slack and Microsoft Teams, and attacks that need physical access to an unlocked computer.

---

# Zasady bezpieczeństwa

## Jak zgłosić lukę

Nie zgłaszaj problemów z bezpieczeństwem w publicznych zgłoszeniach, pull requestach ani dyskusjach.

Otwórz zakładkę **Security** w tym repozytorium i wybierz **Report a vulnerability**. Takie zgłoszenie widzą tylko opiekunowie projektu.

Opisz:

- czego dotyczy problem (aplikacja na komputer, serwer zespołu, strona albo przekaźnik) i w której wersji lub commicie,
- jak go powtórzyć,
- jakie mogą być skutki, na przykład wyciek danych albo uruchomienie kodu na cudzym komputerze.

Staramy się potwierdzić zgłoszenie w ciągu 3 dni roboczych i podać plan naprawy w ciągu 14 dni. Zanim opiszesz problem publicznie, daj nam rozsądny czas na wydanie poprawki. Jeśli chcesz, wymienimy Cię w historii zmian.

## Wspierane wersje

Poprawki bezpieczeństwa dostaje najnowsze publiczne wydanie aplikacji i bieżąca gałąź `main`. Na Macu aplikacja instaluje aktualizacje przyciskiem **Aktualizuj** i tylko wtedy, gdy mają ważny podpis OpenKamil.

## Zakres

Obejmuje: kod w tym repozytorium i usługi, które z niego działają (openkamil.com, pliki pod `/pobierz/`, przekaźnik). Nie obejmuje: programów dostawców AI (Claude Code, Codex), Slacka i Microsoft Teams ani ataków, które wymagają fizycznego dostępu do odblokowanego komputera.
