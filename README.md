<p align="center">
  <img src="docs/obrazy/logo.png" width="72" height="72" alt="OpenKamil logo">
</p>

<h1 align="center">OpenKamil</h1>

<p align="center"><strong>An AI employee for your team in Slack (Microsoft Teams coming soon).</strong></p>

<p align="center">
  <a href="https://openkamil.com/start/"><strong>Get started</strong></a> · <a href="#self-host-on-a-team-server">Self-host</a> · <a href="CHANGELOG.md">Changelog</a> · <a href="README.pl.md">Polski</a>
</p>

OpenKamil is a free AI employee for your team that runs on your own computer. Ask Kamil for a report or an email draft in the same Slack conversation where your team is already working (Microsoft Teams coming soon). Connect an existing Claude or ChatGPT subscription through the provider’s official sign-in. Usage counts toward that subscription’s limits.

> **Project status** · OpenKamil is in pre-MVP. The code is source-available under the [PolyForm Shield License 1.0.0](LICENSE.md), which is not “open source”: see [License](#license).

## What Kamil can do

- **Build reports and spreadsheets.** Turn files and data from connected tools into a result your team can use.
- **Draft emails for review.** Review an outgoing message or a proposed change in an external tool before Kamil applies it, subject to your approval settings.
- **Remember team decisions.** Reuse shared instructions and agreements from previous tasks.
- **Do recurring work.** Ask for a task at a set time, such as a report every Monday. If the computer was off at that time, the task runs once it is back on.
- **Return results in chat.** Mention Kamil in Slack (Teams coming soon) and follow the task in the conversation. The desktop app also shows tasks, results and memory.

## Get started on your computer

1. Open the [setup page](https://openkamil.com/start/) and choose **On this computer**. The desktop app runs on Macs with Apple Silicon (M1 or later, macOS 13 or later). A Windows version is in preparation.
   The app is not signed by Apple yet, so macOS blocks the first launch. Open **System Settings → Privacy & Security** and choose **Open Anyway**.
2. Open OpenKamil and connect your AI account. On first sign-in, the app downloads the official provider program and verifies its checksum.
3. Choose **Add to Slack** and follow the setup steps. **Add to Teams** is coming soon: it needs the Teams bot enabled on the OpenKamil hub, which is not live yet.
4. Message Kamil or mention him in a channel. Try “Summarize this spreadsheet and attach a one-page report.”

Kamil works while the computer is on and keeps running in the background when the app window closes. Use **Connect phone** in the desktop app to scan a QR code and control that computer from your phone. You can revoke pairing from the desktop app. A hosted server in the EU, for teams that want Kamil to run around the clock, is planned; you can [join the waitlist](https://openkamil.com/start/).

## Self-host on a team server

You’ll need Python 3.12, [uv](https://docs.astral.sh/uv/) and Docker. From the repository root, run the Slack setup wizard. It opens Slack with the [app manifest](src/openkamil/kanaly/slack_manifest.yml), checks the tokens and writes them to your local `.env`.

```bash
uv run openkamil podlacz slack
```

Set `OPENKAMIL_BAZA_HASLO` in `.env` for the PostgreSQL instance in Compose. See [the configuration template](.env.example) for settings. Keep `.env` out of Git.

```bash
docker compose up -d
```

Now send Kamil “cześć” (hi) in Slack so he learns your name, then connect an AI account and choose the owner:

```bash
docker compose exec kamil openkamil podlacz ai
```

The command (its prompts are in Polish) prints a Claude or ChatGPT sign-in address that you open in the browser on your own computer. It ends with a short test task on that account. Every error says what to type next. The account stays connected after a server restart. If the sign-in expires, Kamil messages the owner in Slack with the same command, and tasks wait (up to 7 days) and start once the account is back.

**Who can give tasks:** Kamil takes tasks from one person, the owner, because he works on the owner’s AI account. Requests from everyone else on the team wait for the owner’s approval.

> **Preview.** We have not tested this path end to end in Docker yet. For everyday work, use the desktop app for now.

Slack uses Socket Mode, so the server can run without a public address. To add Kamil to a channel, use `/invite @Kamil`. Teams is not live yet; to try a custom Teams bot, generate an app package with `uv run python -m openkamil.kanaly.teams_manifest --app-id <bot-id>`.

## Develop and contribute

```bash
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run openkamil serwer
```

The development API listens at `http://127.0.0.1:8000`, with health at `/zdrowie`. Without `OPENKAMIL_BAZA_URL`, the server uses SQLite. Set `OPENKAMIL_TEST_BAZA_URL` to run tests against PostgreSQL.

| Path | Contents |
| --- | --- |
| [`src/openkamil/`](src/openkamil/) | FastAPI, conversation engine, channel adapters and AI providers |
| [`desktop/`](desktop/) | macOS desktop app (the Windows version is in preparation) |
| [`web/`](web/) | Setup flow and app interface |
| [`migrations/`](migrations/) · [`tests/`](tests/) | Alembic migrations and pytest suite |

Follow the [contribution guide](CONTRIBUTING.md) to submit changes. The [detailed setup notes](docs/setup.md) cover desktop builds, and local and remote AI sign-in.

## License

OpenKamil is source-available under the [PolyForm Shield License 1.0.0](LICENSE.md). You can read, use and change the code for free, also at work. You can't use it to build a product that competes with OpenKamil. This is a summary; the license text decides. Third-party components keep their own licenses, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

[Website](https://openkamil.com/) · [Changelog](CHANGELOG.md) · [Issues](https://github.com/jann5/openkamil-app/issues)
