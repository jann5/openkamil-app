/*
 * Pasek strony nad konfiguracją (/start/): logo wraca na stronę główną, po prawej „Pobierz” i kod na GitHubie.
 * Tylko w przeglądarce. W aplikacji OpenKamil na komputerze paska nie ma (tam nie ma strony głównej).
 * Z `jezyk` (prosty ekran /start/) prowadzi na stronę w tym języku: / po angielsku, /pl/ po polsku.
 */
import { DownloadSimple, GithubLogo } from '@phosphor-icons/react';
import { T, type Jezyk } from '../i18n';
import Logo from '../ui/Logo';

export const GITHUB = 'https://github.com/jann5/openkamil-app';

const STRONA: Record<Jezyk, string> = { pl: '/pl/', en: '/' };

export default function PasekStrony({ jezyk }: { jezyk?: Jezyk }) {
  const n = { ...T.pasekStrony, strona: jezyk ? STRONA[jezyk] : '../' };
  return (
    <nav className="ok-site" aria-label={n.aria}>
      <a className="ok-site-logo" href={n.strona} aria-label={n.logo}>
        <Logo size={22} />
      </a>
      <a className="ok-site-link" href={`${n.strona}#pobierz`}>
        <DownloadSimple size={17} aria-hidden="true" />
        {n.pobierz}
      </a>
      <a className="ok-site-icon" href={GITHUB} target="_blank" rel="noopener noreferrer" aria-label={n.github}>
        <GithubLogo size={20} aria-hidden="true" />
      </a>
    </nav>
  );
}
