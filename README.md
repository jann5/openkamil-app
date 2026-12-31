<p align="center">
  <img src="docs/obrazy/kamil-w-slacku-en.gif" width="850" alt="Janek sends Kamil three files in Slack and asks for a November report for the board. Kamil reads them, replies with the profit and attaches a finished PDF. Real recording with sample data.">
</p>

<h1 align="center">OpenKamil</h1>

<p align="center"><strong>A free AI employee for your team. He takes work in Slack and runs on your own Claude or ChatGPT account.</strong></p>

<p align="center">
  <a href="https://openkamil.com/pobierz/OpenKamil-mac.dmg"><img src="docs/obrazy/pobierz-mac-en.png" width="240" height="52" alt="Download for Mac"></a>&nbsp;&nbsp;
  <a href="https://openkamil.com/pobierz/OpenKamil-windows.exe"><img src="docs/obrazy/pobierz-windows-en.png" width="240" height="52" alt="Download for Windows"></a>
</p>

<p align="center">Mac with Apple Silicon, macOS 13 or later · Windows 10 or later, 64-bit</p>

<p align="center"><strong>The first time you open it, your computer shows a warning.</strong> The app isn’t signed by Apple or Microsoft yet. Here is how to get past it:</p>

<table>
  <tr>
    <th width="60%">Mac: 4 steps</th>
    <th width="40%">Windows: a blue warning</th>
  </tr>
  <tr>
    <td valign="top">
      <ol>
        <li>Open the downloaded file and drag OpenKamil into the <strong>Applications</strong> folder.</li>
        <li>Open OpenKamil from Applications. Your Mac warns that it can’t check the app. Close the warning, but don’t move the app to the Trash.</li>
        <li>Open <strong>System Settings → Privacy &amp; Security</strong>, scroll down and click <strong>Open Anyway</strong> next to OpenKamil.</li>
        <li>Enter this computer’s administrator password.</li>
      </ol>
    </td>
    <td valign="top">
      <p>Open the downloaded file. If a blue window says “Windows protected your PC”, click <strong>More info</strong>, then <strong>Run anyway</strong>.</p>
    </td>
  </tr>
</table>

<p align="center">
  <a href="#get-started">Get started</a> · <a href="docs/setup.md">Setup notes</a> · <a href="CHANGELOG.md">Changelog</a> · <a href="README.pl.md">Polski</a>
</p>

<p align="center"><sub>Real recording and screenshots, made with sample data.</sub></p>

Mention Kamil in a Slack channel the way you would mention a colleague. He reads the conversation, opens the files and tools the job needs, and posts the finished spreadsheet, document or draft under your message. Anything you didn’t ask for outright, such as sending an email or changing data in another app, he shows you first.

- **Free.** There is no OpenKamil subscription. Kamil uses the Claude or ChatGPT plan you already have, and his work counts toward that plan’s limits. No API key.
- **On your computer.** Kamil is a desktop app for Mac and Windows. He keeps working when you close the window, as long as the computer is on.
- **The code is here.** You can read it, change it and use it at work for free. See the [license](#license) for the one thing you can’t do.

## What Kamil does

<table>
  <tr>
    <td width="50%"><img src="docs/obrazy/raport-w-slacku-en.png" alt="Slack: Janek’s request with three files, and in the thread Kamil’s answer with the November profit and a finished PDF report"></td>
    <td width="50%"><img src="docs/obrazy/faktury-en.png" alt="Kamil found three overdue invoices, attached a spreadsheet and asks who should get a reminder"></td>
  </tr>
  <tr>
    <td>Three files go in on Slack, a finished report comes back in the same thread.</td>
    <td>When there is a choice to make, Kamil asks and remembers the answer.</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/obrazy/maile-en.png" alt="Kamil shows a drafted reply to a customer email, with buttons to approve or change it"></td>
    <td width="50%"><img src="docs/obrazy/stale-en.png" alt="Choosing a scheduled task: morning inbox review, industry news, invoices to pay, weekly summary"></td>
  </tr>
  <tr>
    <td>He drafts the reply to a customer. It waits for your approval.</td>
    <td>Pick a task to repeat, or describe your own.</td>
  </tr>
</table>

- **Reports and files.** Excel, Word, PDF and CSV: summarize, merge, compare, build from scratch.
- **Email.** Kamil goes through the inbox and drafts replies for you to approve.
- **Recurring work.** “Every Monday at 9, list the invoices to pay.” If the computer was off at that time, the task runs once it is back on.
- **Web pages.** He has his own browser window and works in web apps that have no integration. You can show him a task once, and he saves it as an instruction.
- **Memory.** He remembers decisions and preferences. You can see what he remembered and delete it.
- **Your tools.** More than 20 apps connect with a normal sign-in through their official MCP servers, including Notion, Linear, Jira, Stripe, Airtable, ClickUp and Canva. You can add any other MCP server by its address.
- **Phone.** Scan a QR code and give him work from your phone. Messages between the phone and the computer are encrypted end to end.

## How it compares

| | OpenKamil | Viktor | Cloud agents (Lindy, Dust) |
| --- | --- | --- | --- |
| **Price** | **$0**, also for companies | From $50 a month for the whole team, after free starting credits | Lindy from $49.99, Dust from €24, per person a month |
| **What a task uses** | The limits of your own Claude or ChatGPT plan. No credits to buy | Credits: 500 to 2,000 for a bigger task; 20,000 a month cost $50, 40,000 cost $100 | Credits: 5,000 (Lindy) or 8,000 (Dust) a month per person in the plans above |
| **A report every Monday** | No charge per run, it counts toward your plan’s limits | Every run uses credits | Every run uses credits |
| **Where your data is kept** | Tasks, memory and connections stay in the app on your computer | On Viktor’s servers, in the US by default | On the provider’s servers. Dust lets you choose the EU or the US |

Kamil works while your computer is on; the cloud services run around the clock. Slack messages reach him through the OpenKamil relay, and the text of a task goes to your AI provider.

<sub>Checked on 31 December 2026, prices before tax: [Viktor pricing](https://viktor.com/pricing) and [security](https://viktor.com/security), [Lindy pricing](https://www.lindy.ai/pricing), [Dust pricing](https://dust.tt/home/pricing) (€24 is the price with yearly billing) and [security](https://dust.tt/home/security). OpenKamil is not affiliated with these companies; the names belong to their owners. [Full comparison with Viktor](https://openkamil.com/compare/viktor/)</sub>

## Get started

You need a Mac with Apple silicon (M1 or later, macOS 13 or later) or a PC with Windows 10 or later (64-bit), and a Claude or ChatGPT account. Codex, the ChatGPT program Kamil uses, is included in every ChatGPT plan, also the free one. How much Kamil can do in a day depends on your plan’s limits.

1. Download the app for [Mac](https://openkamil.com/pobierz/OpenKamil-mac.dmg) or [Windows](https://openkamil.com/pobierz/OpenKamil-windows.exe) and open it. The steps for the first launch are [right under the download buttons](#openkamil).
2. Sign in to your AI account. The app downloads the provider’s official program, Claude Code or Codex, and you sign in on the provider’s own page.
3. Give Kamil a first task in the app: “Summarize this spreadsheet on one page.”
4. Choose **Add to Slack** if you want your team to use him too. In a channel, type `/invite @Kamil`.

> The Windows version is new. If something breaks, please [tell us](https://github.com/jann5/openkamil-app/issues).

You can also reach Kamil on Telegram and by email. Discord is on trial: we are still testing it, so something may not work. The [setup notes](docs/setup.md) explain how to connect each one. GitHub Copilot, Gemini and Grok accounts can be connected in **Settings → AI accounts**. We haven’t tested those three on real accounts yet.

## Good to know

**Who can give Kamil work?** The owner, because Kamil works on the owner’s AI account. Requests from the rest of the team wait for the owner’s approval. Anyone who doesn’t want to wait can install OpenKamil and connect their own AI account. Their Slack requests then go to their own Kamil.

**Where does my data go?** Kamil and his memory are on your computer. What a task needs goes to the AI provider you connected and to the tools the task uses. Slack messages reach your computer through the OpenKamil relay, which keeps them in the EU while the computer is off. The [privacy policy](https://openkamil.com/privacy/) has the details.

**Will he send something without asking?** If you tell him exactly what to send and to whom, he sends it. If he comes up with a step like that himself, he shows it to you and waits. Payments always wait for your OK. A scheduled task you approve once, when you create it.

**Can he work around the clock?** Only while the computer is on. If you know Docker, you can put him on your own server.

<details>
<summary><strong>Run Kamil on your own server (preview)</strong></summary>

<br>

> We have not tested this path from start to finish yet. For everyday work, use the desktop app.

You need Python 3.12, [uv](https://docs.astral.sh/uv/) and Docker. From the repository root:

```bash
uv run openkamil podlacz slack
```

The command opens Slack with the [app manifest](src/openkamil/kanaly/slack_manifest.yml), checks the tokens and writes them to your local `.env`. Set `OPENKAMIL_BAZA_HASLO` there too, as the database password. Other settings are in the [template](.env.example). Then start the server:

```bash
docker compose up -d
```

Send Kamil “cześć” (hi) in Slack so he learns your name, then connect an AI account and choose the owner:

```bash
docker compose exec kamil openkamil podlacz ai
```

The prompts of this command are in Polish. It prints a Claude or ChatGPT sign-in address to open in your browser and ends with a short test task. Slack uses Socket Mode, so the server needs no public address.

</details>

## Contribute

Bug reports, ideas and pull requests are welcome. Start with the [contribution guide](CONTRIBUTING.md) and the issues labeled [good first issue](https://github.com/jann5/openkamil-app/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22). Names and comments in the code are in Polish. You can write issues and pull requests in English.

```bash
uv sync --locked
uv run pytest -q
uv run ruff check . && uv run ruff format --check .
uv run openkamil serwer
```

The last command starts a local server at `http://127.0.0.1:8000`, with a health check at `/zdrowie`.

| Path | What is inside |
| --- | --- |
| [`src/openkamil/`](src/openkamil/) | Python 3.12 and FastAPI: conversations, chat channels, AI providers, the MCP client |
| [`web/aplikacja/`](web/aplikacja/) | The app’s interface: React and TypeScript |
| [`desktop/`](desktop/) | The Mac and Windows app: Electron |
| [`migrations/`](migrations/) · [`tests/`](tests/) | Database migrations and the test suite |

Found a security problem? Please don’t open a public issue. Follow [SECURITY.md](SECURITY.md).

## License

OpenKamil is source-available under the [PolyForm Shield License 1.0.0](LICENSE.md). You can read, use and change the code for free, also at work. You can’t use it to build a product that competes with OpenKamil. This is a summary; the license text decides. Third-party components keep their own licenses, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

[Website](https://openkamil.com/) · [Changelog](CHANGELOG.md) · [Issues](https://github.com/jann5/openkamil-app/issues)
