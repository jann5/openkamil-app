# Setup notes

Desktop builds, signing, and local and remote AI sign-in. [Polski](konfiguracja.md)

## Desktop app (macOS and Windows)

"On this computer" is a regular OpenKamil app: download it, drag it to Applications, open it. No Terminal, Python or GitHub needed. Kamil works while the computer is on, can start with it (the app asks), and waits in the menu bar (closing the window doesn't stop him). The app downloads the official program of the chosen AI provider (Claude Code or Codex) on first sign-in, from the provider's own source, and verifies its checksum.

    OPENKAMIL_UI_DIST=<built setup screen> desktop/buduj.sh   # desktop/dist/OpenKamil-mac.dmg (Apple Silicon)

The setup page in the browser starts the app with one button via `openkamil://uruchom` (Kamil in the background, no window) or `openkamil://otworz` (app window), then connects to Kamil at `127.0.0.1:47615`. After you sign in to your AI account in the browser, the app window comes back to the front.

For now the app is signed ad hoc. A build that opens without a macOS warning needs an Apple Developer ID certificate and notarization.

Windows: the `OpenKamil-windows.exe` installer (per user, no administrator rights) is in preparation and not ready for everyday use. `desktop/sprawdz_aplikacje.py` checks a build on a clean machine: Kamil starts, talks to the setup page, downloads the provider programs, signs in locally without a code, and opens via `openkamil://`. Without code signing, Windows shows a SmartScreen warning on first launch ("More info" → "Run anyway").

### Use your phone as a remote

Choose **Connect phone** in the desktop app and scan the QR code. The phone then sends Kamil tasks and gets results in its browser, with nothing to install.

- The computer and the phone both make outgoing connections to a relay in the EU (`deploy/przekaznik/przekaznik.js`, Cloudflare Durable Objects). You don't need to open any ports at home.
- Each phone has its own 256-bit key from the QR code (after the `#`, so it never reaches the server). Messages are encrypted with AES-GCM; the relay sees only ciphertext. AI accounts and their credentials stay on the computer.
- When the computer is asleep, a task waits in the relay (up to 3 days) and the phone shows that the computer is offline. The result arrives once the computer is back, even if the phone closed the page in the meantime.
- Disconnecting a phone in the app deletes its key: its messages are rejected from then on.
- Model and effort: the phone shows the same model catalog as the app window. By default, a task from the phone uses the account, model and effort last chosen in the app window; a choice made on the phone applies only to tasks from the phone.

### Dictate a message

The microphone in the message field (or ⌘⇧D): you speak and Kamil turns the recording into text. ✓ puts the text in the field,
the arrow sends the task right away, ✕ or Esc cancels. Speech recognition is the open Whisper model (`large-v3-turbo`, via
faster-whisper) running on this computer: the recording never leaves it and costs nothing. On the first recording the model
downloads once (about 1.6 GB) into Kamil's data folder; after 10 minutes without dictation it frees the memory. On a Mac the
system asks once for microphone access. Dictation works in the desktop app, not on the team server or the phone remote.
Another model: `OPENKAMIL_MOWA_MODEL` (e.g. `small`, smaller and weaker in Polish).

### E-mail as a way to reach Kamil

You write to Kamil by e-mail like in Slack: a new mail is a new task, a reply in the same thread adds to the conversation.
Kamil replies in the thread, with files when he prepared any. Same memory, approvals and scheduled tasks as in Slack and Teams.

To enable it (Settings → "Kamil by email"): create a **dedicated mailbox for Kamil** (not your own, he marks every mail in it
as read), connect it with its address and password, enter **your address** and optionally more addresses or the whole company
(`@yourcompany.com`), and choose what happens with strangers (silence by default, or one short note per day).
Only mail from your address starts tasks on your AI account. Other people on the list get a reply explaining how to connect
their own AI. The mailbox password stays on this computer, encrypted.

Security: Kamil acts only when the mail server confirms the sender in `Authentication-Results` (DMARC, DKIM or SPF aligned
with the sender's domain), because the From address is easy to forge. "I trust the mail server" switches that check off for closed
mailboxes and local test servers; an explicit failure is always rejected. Automated mail is ignored, tasks are limited to 30
per hour per sender, and Kamil writes only to addresses on the list. Mail content is data, not commands. You approve by
replying in the thread with one word: `APPROVE` or `REJECT` (`ZATWIERDZAM` or `ODRZUCAM` in Polish), with the draft number when
several are waiting. To ask for changes, reply `CHANGE: what to change` (`POPRAW: …` in Polish). The
approval email suggests these words in the language you write in.

Kamil checks the mailbox every 30 s (less often after errors, up to 5 min). When the computer is off, mail waits on the mail server.

## Layout

    src/openkamil/
      app.py          API (FastAPI); TypeScript types for the app are generated from its OpenAPI
      bot/            Slack (Bolt for Python), bot startup
      rozmowa/        conversation core shared by Slack and Teams: rules, thread log, tasks
      kanaly/         messenger adapters and the Slack app manifest
      podlaczenie.py  the `openkamil podlacz slack` wizard
      podlaczenie_ai.py  the `openkamil podlacz ai` command: AI account and owner on a team server
      konto_czeka.py  tasks that wait for the AI account to be connected
      db/             SQLAlchemy 2.0; migrations in migrations/ (Alembic)
      providers/      AI provider layer: the provider's CLI as a subprocess, on the account of the person who asked
      config.py       settings from ENV (prefix OPENKAMIL_)
    migrations/       database schema (PostgreSQL on the team server, SQLite locally and in fast tests)
    desktop/          macOS and Windows app
    tests/            pytest
    Dockerfile, compose.yml, .github/workflows/

## Connect Telegram

Each company gets its own Telegram bot. It runs on the computer where Kamil works (long polling, no public address, no relay).

1. In the app open **Telegram** in the sidebar and click **Open @BotFather**. In Telegram send `/newbot`, pick a name (e.g. Kamil) and a username ending in `bot`.
2. BotFather replies with a token (digits, a colon, letters). Paste it into the app and click **Connect**. The server checks it with Telegram (`getMe`) and stores it encrypted (`telegram.json`, mode `0600`). The token never goes back to the app.
3. The app opens the chat with the bot. Click **Start**. The person who does this becomes the owner. Before that the bot answers nobody.
4. Click **Add to group** and choose the team group. Only the owner can add the bot; a group added by someone else is left right away.

Who can give Kamil work: the owner and people who write in the owner's groups. Anyone else gets one short "I can't help" reply. In a group Kamil reacts only to `@bot` mentions and replies to his own messages. Approvals are inline buttons (Approve, Fix, Reject); "Fix" asks for the change as a reply. Files work both ways (up to 20 MB in, 50 MB out, as Telegram allows).

API (local only, 404 on a cloud gateway): `GET /ai/telegram`, `POST /ai/telegram` (`token`), `DELETE /ai/telegram`.

## Connect Discord

Each company gets its own private Discord bot. It runs on the computer where Kamil works (Gateway WebSocket, no public address, no relay).

1. In the app open **Discord** in the sidebar and click **Open the Developer Portal**. Click **New Application** and name it (e.g. Kamil).
2. Under **Installation** set **Install Link** to **None** and save. Under **Bot** turn off **Public Bot** and turn on **Message Content Intent**, then save. A public bot is refused: anyone could add it to their server.
3. On the **Bot** tab click **Reset Token**, copy the token, paste it into the app and click **Connect**. The server checks it with Discord (`/users/@me`, `/applications/@me`) and stores it encrypted (`discord.json`, mode `0600`). The token never goes back to the app.
4. The app opens Discord with a server picker. Choose the team server and click **Authorize**. Kamil says hello in the server's system channel and sends the owner a private message.

The owner is the owner of the application in the Developer Portal (for a team-owned app, the team owner). Who can give Kamil work: the owner and people on servers Kamil was added to; anyone else gets one short "I can't help" reply. On a channel Kamil reacts only to `@Kamil` mentions (or his role), starts a thread named after the request and replies there; in his thread you write without mentioning him. In a private channel he can't start a thread, so he replies on the channel. Approvals are buttons (Approve, Fix, Reject); **Fix** opens a short form for the change. Files work both ways (up to 50 MB in, 25 MB out per file, as Discord allows). Without **Message Content Intent** Kamil still works, but only reads messages that mention him.

When the computer was off, Kamil catches up after it starts: he reads what people wrote in his channels, threads and private messages in the meantime (up to 3 days back), answers and says why the answer is late.

Kamil can also post on Discord himself (`discord_napisz`, e.g. a weekly summary to `Office › general`) after your approval in the app. Private messages work only for people who share a server with the bot.

API (local only, 404 on a cloud gateway): `GET /ai/discord`, `POST /ai/discord` (`token`), `DELETE /ai/discord`.

## Connect an AI account (subscription, no API key)

> Preview: connecting an AI account on the Docker team server (`compose.yml`) works through `openkamil podlacz ai`, but we have not tested the whole path in Docker yet.

Kamil works on a person's own subscription (Claude or ChatGPT), and his work counts toward that plan's limits. The desktop app also connects GitHub Copilot, Gemini and Grok (listed in `OPENKAMIL_DODATKOWE_AI`); we haven't tested them on real accounts yet. Cursor is ready in the code but turned off, and none of the four run on a server. Sign-in is done by the provider's official program (`claude`, `codex`, `agy`), started by Kamil. Kamil never sees the password or token and doesn't read credential files.

On a team server without the desktop app, run `openkamil podlacz ai` next to the running server (in Docker: `docker compose exec kamil openkamil podlacz ai`). It uses the same data directory, connects the account with a code (`przegladarka=zdalna`; ChatGPT with `metoda=kod`), sets the owner and runs one short test task. The sign-in endpoints stay limited to localhost. The running server notices the new account by itself, checks for it every 15 seconds while tasks are waiting, and starts them.

The sign-in flow depends on **where the person's browser is**, not on the request address or the server mode. The app sends `?przegladarka=lokalna|zdalna` (local: opened via `localhost`; through a tunnel or the team server address: remote). Without the parameter, the server assumes `lokalna` in `client_runtime` and `zdalna` in `kamil_hosted`. `lokalna` on a team server is treated as `zdalna`.

- **Local browser** (the person's computer, `client_runtime`): sign-in **with no code at all**. The provider's program opens the browser, the person signs in and approves, and after the redirect to the local address the program finishes on its own. Claude only has a fallback code.
- **Remote browser**: three steps (sign in in a new tab, copy, paste; pasting connects the account right away).
  Claude and Gemini: the code from the sign-in page. ChatGPT, by default (`metoda=adres`): a plain `codex login`, and the person pastes the address the browser returned to (the "can't connect" page). Kamil passes only the query (code and `state`) to the local callback of the same program on `127.0.0.1` (the port comes from its sign-in address, never from the pasted text). This is a manual version of the official port `1455` tunnel from the Codex docs and **needs no account settings**. One such sign-in per computer at a time (one port).
  Alternative for ChatGPT (`metoda=kod`): a one-time code from `codex login --device-auth`, which the person enters on the OpenAI page; the Codex docs describe it as beta, and it must be enabled in ChatGPT security settings (personal account) or in workspace permissions (administrator).
- **Account from this computer** (`client_runtime` only, Claude and ChatGPT): if the person is already signed in to `claude`/`codex` in the default configuration, `GET /ai/komputer` shows it (by asking the CLI for its status), and `POST /ai/{dostawca}/komputer` points Kamil's account at it (the real `HOME`, without `CLAUDE_CONFIG_DIR`/`CODEX_HOME`). Nothing is copied or read. Disconnecting only removes Kamil's account and doesn't sign the person out of their program. Requests with proxy headers (tunnel, gateway) are rejected. Not available for Gemini (`agy`), whose MCP configuration lives in `~/.gemini`.

API: `GET /ai` (default account for each provider), `GET /ai/konta` (all of a person's accounts), `GET /ai/{dostawca}/status`, `POST /ai/{dostawca}/logowanie` (`przegladarka`, `metoda`), `POST /ai/{dostawca}/kod` (a code or a pasted address), `GET /ai/komputer`, `POST /ai/{dostawca}/komputer`, `DELETE /ai/{dostawca}/logowanie` (cancel), `DELETE /ai/{dostawca}` (sign out via the provider's program; with `usun=true` the account is removed from the list). `dostawca` (provider): `claude`, `chatgpt`, `gemini`.

Model and reasoning effort: `GET /ai/{dostawca}/modele` returns the account's models from the provider program's catalog, in its order (the first is the default), with effort levels and the model's default level. ChatGPT: `codex debug models` in the account's environment, only models with `visibility == "list"`, sorted by `priority`. Claude: full model IDs (Claude Code has no catalog, so the known models are listed in `providers/claude.py`), plus new names from the `--model` description and levels from `--effort` in `claude --help`. Older saved aliases (`plan`, `opus`, `sonnet`, `haiku`, `fable`) keep working and are marked `zapisany: true`. Gemini: `agy models` on the person's account. The result is cached for 5 minutes per account; `?odswiez=true` asks again. `POST /ai/zlecenie` accepts `dostawca`, `konto`, `model` and `wysilek`. Passed to the program: Codex `-m <slug>` and `-c model_reasoning_effort="<level>"`, Claude `--model <model>` and `--effort <level>`. Kamil never swaps the chosen model: if the account rejects it, the person gets a message naming the model. A level the model doesn't support falls back to the default.

Multiple accounts: a person can have several accounts, including several with the same provider (e.g. a work and a personal Claude). Every endpoint accepts an optional `?konto=<id>` (lowercase letters, digits, `-`, `_`, up to 40 characters; without it, the person's default account is used); sign-in also accepts `etykieta` (display name). Each account has its own state directory for the provider's program (`<person>__<account>`), so two people's "work" accounts are two different accounts. 409 only for the same account; several sign-ins for different accounts at once are allowed. At most 10 accounts per person. An account created by a failed or cancelled sign-in is cleaned up.
Available only from localhost (checked: client address, `Host`, `Origin`, the `X-OpenKamil` header). The sign-in code goes straight to the provider's program and is never stored, logged or sent back. One sign-in at a time, a 10-minute limit, account directory `0700`.

For the rest of the server (task runner): `from openkamil.ai import status, StanKonta`; `status(dostawca, osoba) -> StanKonta` (`dostepny`, `zalogowany`, `powod`, `tozsamosc`, `konto`, ...); optional `konto` (defaults to the person's default account): `status(dostawca, osoba, konto)`. It only reads the status from the provider's program and doesn't create an account directory. The existing signature works unchanged.

Settings (`OPENKAMIL_…`): `TRYB_DOSTAWCOW` (`client_runtime` by default, or `kamil_hosted`), `KONTENER_DEDYKOWANY`, `KATALOG_CLI` (a directory with `bin/claude`, `bin/codex`, `bin/agy` when the programs aren't on PATH), `INSTALUJ_PROGRAMY` (download the official provider program into `KATALOG_CLI` on first sign-in), `POLECENIE_AI` (team server: the command Kamil gives in Slack when the AI account is missing or its sign-in expired; empty in the desktop app). `compose.yml` sets the last three. `DODATKOWE_AI`: extra provider IDs separated by commas (`copilot`, `gemini`, `cursor`, `grok`), empty by default; the desktop app sets `copilot,gemini,grok`. `PLIK_KLUCZA_DANYCH` is the path to a password key file (exactly 32 bytes) kept outside the data directory on a managed server. When it is set, the file is required: if it's missing or doesn't match the data, Kamil exits with code 77 and never creates a new key. It stays empty on a computer.

Running locally: the server with `uv run openkamil serwer` (port 8000) and the app from the `web/aplikacja/` directory (`npm run dev`, port 4330, proxy `/ai` → server). For a local test you sign in with your own provider account.
