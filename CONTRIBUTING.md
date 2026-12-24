# Contributing

Thanks for helping with OpenKamil. Bug reports and pull requests are welcome. For security problems, follow [SECURITY.md](SECURITY.md) instead of opening a public issue.

## Before you start

- For a bigger change, open an issue first and describe the problem, so we can agree on the approach before you write code.
- The project is written in Polish: user-facing text, code names and comments are in Polish. Pull request descriptions can be in English or Polish.
- Keep secrets, tokens and personal data (names, emails, real conversations) out of code, tests and screenshots. Use made-up example data.

## Set up and test

```sh
uv sync --locked
uv run ruff check . && uv run ruff format --check .
uv run pytest -q
node --test desktop/*.test.js
cd web/aplikacja && npm ci && npm test && npm run build
```

Without `OPENKAMIL_TEST_BAZA_URL`, tests use SQLite. Set it to a PostgreSQL address to run them against PostgreSQL. Setup notes for the desktop app and AI sign-in are in [docs/setup.md](docs/setup.md).

A change that touches the database needs an Alembic migration in `migrations/`. CI checks that migrations match the models (`alembic check`).

## Pull requests

- Describe the user-visible change, how you tested it and any migration or service dependencies.
- Add or update tests for the behaviour you change.
- Keep a pull request to one topic. Small pull requests are reviewed faster.
- Open the pull request into `main`. For pull requests from forks, a maintainer starts the checks after a first look at the change.

## Branches and reviews

- `main` holds reviewed changes. Publishing an app or deploying a service is a separate step.
- Start short-lived branches from `main`. Use lowercase English names with a short description, for example `feature/team-sharing`, `fix/slack-attachments`, `chore/update-dependencies` or `release/macos-signing`.
- Delete a short-lived branch after its changes have landed and no other open pull request depends on it.

## Mail tests

The mail tests (`tests/test_poczta.py`, `tests/test_poczta_wysylka.py`, `tests/test_rutyny_poczta.py`, and the e-mail channel: `tests/test_email_greenmail.py`) talk to a real IMAP/SMTP server: a local [GreenMail](https://greenmail-mail-test.github.io/greenmail/) container with test mailboxes on `@test.local`. Nothing leaves your computer. Never point these tests at a real mailbox.

```sh
docker run -d --rm --name greenmail -p 127.0.0.1:3143:3143 -p 127.0.0.1:3025:3025 \
  -e GREENMAIL_OPTS='-Dgreenmail.setup.test.smtp -Dgreenmail.setup.test.imap -Dgreenmail.hostname=0.0.0.0 -Dgreenmail.users=biuro:tajne@test.local,klient:tajne@test.local,kamil:tajne@test.local,szef:tajne@test.local' \
  greenmail/standalone:2.1.2
OPENKAMIL_TEST_GREENMAIL=1 uv run pytest -q tests/test_poczta.py tests/test_poczta_wysylka.py tests/test_rutyny_poczta.py tests/test_email_greenmail.py
docker rm -f greenmail
```

The tests use ports 3143 (IMAP) and 3025 (SMTP). If those are taken, publish other ports and set `OPENKAMIL_TEST_GREENMAIL_IMAP` and `OPENKAMIL_TEST_GREENMAIL_SMTP`. Without `OPENKAMIL_TEST_GREENMAIL=1`, or when the server does not answer, the server tests are skipped.

## License

OpenKamil is source-available under the [PolyForm Shield License 1.0.0](LICENSE.md). It is not open source.

By opening a pull request you confirm that:

- you wrote the change yourself, or you have the right to submit it, and you name any third-party code and its license in the description,
- you keep the copyright to your change, and you give the OpenKamil project and its owners a perpetual, worldwide, non-exclusive, royalty-free and irrevocable right to use, change, publish, sublicense and distribute it as part of OpenKamil, including commercially and under a different license in the future,
- everyone else receives your change under the license of this repository.

If you can't agree to this, please open an issue and describe the idea instead of sending code.
