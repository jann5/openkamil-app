/*
 * Pierwsze uruchomienie na Windowsie: kroki przez ostrzeżenie systemu i uczciwa odpowiedź, gdy system w ogóle nie pozwala.
 * Nie każemy wyłączać ochrony Windowsa.
 */
import { T } from '../i18n';

export function KrokiWindows() {
  const t = T.start.naWindows;
  return (
    <>
      <p>{t.bezPodpisu}</p>
      <ol className="ok-kroki-pobierania ok-start-kroki">
        {t.kroki.map((k) => (
          <li key={k}>{k}</li>
        ))}
      </ol>
      <details className="ok-inst-pomoc">
        <summary>{t.nieMaTytul}</summary>
        {t.nieMa.map((k) => (
          <p key={k}>{k}</p>
        ))}
      </details>
    </>
  );
}
