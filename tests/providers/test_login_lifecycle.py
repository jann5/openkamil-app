"""Logowanie, status, wygaśnięcie, wylogowanie, usunięcie konta, dla każdego z czterech dostawców (CLI udawane)."""

import stat
import unittest

from helpers import fake_adapter, login_fake, new_store


class LoginLifecycle(unittest.TestCase):
    def each(self):
        for p in ("claude", "codex", "gemini"):
            store = new_store()
            acct = store.account(p, "ania", owner="U_ANIA")
            yield p, store, acct, fake_adapter(p, store)

    def test_login_status_logout_wipe(self):
        for p, store, acct, ad in self.each():
            with self.subTest(provider=p):
                self.assertFalse(ad.status(acct).logged_in)
                lg, url, rc = login_fake(ad, acct)
                self.assertTrue(url.startswith("https://auth.example.test/"))
                self.assertEqual(rc, 0)
                self.assertTrue(ad.status(acct).logged_in)
                # poświadczenia tworzy CLI; musi mieć tryb 0600 dzięki umask 077 ustawionemu przez nas
                creds = [
                    q
                    for q in acct.root.rglob("*")
                    if q.is_file() and q.name in ("auth.json", ".credentials.json", "keyring.json")
                ]
                self.assertEqual(len(creds), 1)
                self.assertEqual(stat.S_IMODE(creds[0].stat().st_mode), 0o600)
                self.assertFalse(ad.logout(acct).logged_in)
                store.wipe(acct)
                self.assertFalse(acct.root.exists())

    def test_wrong_code_fails_and_code_is_not_logged(self):
        for p, _store, acct, ad in self.each():
            with self.subTest(provider=p):
                lg, url, rc = login_fake(ad, acct, code="ZLY-KOD-1234567890123456789012345")
                self.assertNotEqual(rc, 0)
                tail = lg.safe_tail(2000)
                self.assertNotIn("ZLY-KOD", tail)
                self.assertNotIn("auth.example.test", tail)  # adres zamaskowany w logach panelu
                self.assertFalse(ad.status(acct).logged_in)

    def test_claude_status_parses_expiry(self):
        store = new_store()
        acct = store.account("claude", "ania", owner="U_ANIA")
        ad = fake_adapter("claude", store)
        login_fake(ad, acct)
        st = ad.status(acct)
        self.assertEqual(st.method, "claude.ai")
        self.assertEqual(st.expires_at, "2026-12-31")  # panel pokaże „zaloguj ponownie przed ...”


if __name__ == "__main__":
    unittest.main()
