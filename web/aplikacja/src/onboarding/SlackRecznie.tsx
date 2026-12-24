/* Dla osoby od IT (Ustawienia › Komunikatory › Slack): Kamil przez aplikację utworzoną we własnym Slacku i dwa wklejone tokeny. */
import { useEffect, useState, type FormEvent } from 'react';
import { apiAi, type StanSlacka } from './apiAi';
import { trescBledu } from './bledyApi';
import { T } from '../i18n';

export function SlackRecznie({ onOk, onBack }: { onOk: (st: StanSlacka) => void; onBack: () => void }) {
  const [stan, setStan] = useState<StanSlacka | null>(null);
  const [bot, setBot] = useState('');
  const [app, setApp] = useState('');
  const [busy, setBusy] = useState(false);
  const [blad, setBlad] = useState<string | null>(null);
  useEffect(() => {
    apiAi
      .slack()
      .then((st) => (st.polaczony ? onOk(st) : setStan(st)))
      .catch((e: unknown) => setBlad(trescBledu(e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const polacz = (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setBlad(null);
    apiAi
      .polaczSlack(bot.trim(), app.trim())
      .then((st) => {
        setBot('');
        setApp('');
        onOk(st);
      })
      .catch((er: unknown) => setBlad(trescBledu(er)))
      .finally(() => setBusy(false));
  };
  return (
    <form className="ok-slack-kroki" onSubmit={polacz}>
      <ol>
        <li>
          <b>{T.kreator.slack.krok1}</b> {T.kreator.slack.krok1Opis}
          <div>
            <a className="ok-small is-dark" href={stan?.link_nowej_aplikacji} target="_blank" rel="noopener noreferrer">
              {T.kreator.slack.otworzSlacka}
            </a>
          </div>
        </li>
        <li>
          <b>{T.kreator.slack.krok2}</b> {T.kreator.slack.krok2Opis}
          <div className="ok-field">
            <input type="password" autoComplete="off" spellCheck={false} placeholder="xoxb-…" value={bot} onChange={(e) => setBot(e.target.value)} aria-label={T.kreator.slack.tokenBota} />
          </div>
        </li>
        <li>
          <b>{T.kreator.slack.krok3}</b> {T.kreator.slack.krok3Opis}
          <div className="ok-field">
            <input type="password" autoComplete="off" spellCheck={false} placeholder="xapp-…" value={app} onChange={(e) => setApp(e.target.value)} aria-label={T.kreator.slack.tokenAplikacji} />
          </div>
        </li>
      </ol>
      <p>
        <small>{T.kreator.slack.tokenyZostaja}</small>
      </p>
      {blad && (
        <p role="alert" className="ok-err">
          {blad}
        </p>
      )}
      <div className="ok-actions">
        <button type="button" className="ok-later" onClick={onBack}>
          {T.wspolne.wroc}
        </button>
        <button type="submit" className="ok-save" disabled={busy || !bot.trim() || !app.trim()}>
          {busy ? T.kreator.slack.sprawdzam : T.kreator.slack.polacz}
        </button>
      </div>
    </form>
  );
}
