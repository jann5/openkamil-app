import assert from 'node:assert/strict';
import { test } from 'node:test';

import { ekranZTekstu, nazwaEkranu } from '../src/app/ekranZTekstu.ts';
import { en } from '../src/i18n/en/index.ts';
import { pl } from '../src/i18n/pl/index.ts';

test('zdanie z nazwą ekranu prowadzi na ten ekran, po polsku i po angielsku', () => {
  assert.equal(ekranZTekstu('Nie ma skrzynki. Otwórz w aplikacji OpenKamil Ustawienia › Aplikacje i poczta i podłącz skrzynkę.'), 'aplikacje');
  assert.equal(ekranZTekstu('Open Settings › Apps and email in the OpenKamil app and connect a mailbox.'), 'aplikacje');
  assert.equal(ekranZTekstu('Otwórz w aplikacji OpenKamil Wiedza › Źródła wiedzy i połącz Notion.'), 'wiedza');
  assert.equal(ekranZTekstu('Open Knowledge › Knowledge sources in the app.'), 'wiedza');
  assert.equal(ekranZTekstu('Zaloguj się w Ustawieniach → Konta AI.'), 'kontaai');
});

test('każdy ekran z menu ma drogę w obu językach i nazwę na przycisk', () => {
  for (const [t, ust, wiedza] of [[pl, 'Ustawienia', 'Wiedza'], [en, 'Settings', 'Knowledge']] as const) {
    for (const [korzen, strony] of [[ust, t.ustawienia.nav.pozycje], [wiedza, t.wiedzaKamila.sekcja.strony]] as const)
      for (const [id, p] of Object.entries(strony)) {
        assert.equal(ekranZTekstu(`${korzen} › ${p.nazwa}.`), id);
        assert.equal(nazwaEkranu(t, id as never), p.nazwa);
      }
  }
});

test('zwykłe zdanie, obcy ekran i pół nazwy nie dają przycisku', () => {
  for (const t of [null, undefined, '', 'Gotowe, wysłane.', 'Uruchom aplikację OpenKamil na swoim komputerze.', 'Ustawienia › Prywatność Maca', 'Open System Settings › Notifications on your Mac.', 'Ustawienia systemowe › Powiadomienia', 'Ustawienia › Zespółowo', 'Aplikacje i poczta'])
    assert.equal(ekranZTekstu(t), null, String(t));
});
