"""Zużycie limitów kont AI. Formaty odpowiedzi są PRAWDZIWE: `rate_limit_event` z Claude Code i wynik
`account/rateLimits/read` z `codex app-server`, odczytane na żywo z kont zespołu (liczby podmienione)."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from helpers import new_store

from openkamil.providers import ClaudeAdapter, uzycie

# Czasy resetu zawsze w przyszłości (stałe daty po upływie dawały 0% i test padał).
RESET_5H = int(time.time()) + 3 * 3600
RESET_TYDZIEN = int(time.time()) + 4 * 86400
ZDARZENIE_CLAUDE = {
    "type": "rate_limit_event",
    "rate_limit_info": {
        "status": "allowed",
        "resetsAt": RESET_TYDZIEN,
        "rateLimitType": "seven_day",
        "overageStatus": "rejected",
        "isUsingOverage": False,
        "unifiedWindows": {
            "five_hour": {"utilization": 0.12, "resetsAt": RESET_5H, "status": "allowed"},
            "seven_day": {"utilization": 0.56, "resetsAt": RESET_TYDZIEN, "status": "allowed"},
        },
    },
}
WYNIK_CODEX = {
    "rateLimits": {
        "primary": {"usedPercent": 3, "windowDurationMins": 300, "resetsAt": 1797089449},
        "secondary": {"usedPercent": 0, "windowDurationMins": 10080, "resetsAt": 1797676249},
        "planType": "team",
    }
}


class Uzycie(unittest.TestCase):
    def test_zdarzenie_claude_daje_okna(self):
        evs = ClaudeAdapter(new_store()).parse_line(json.dumps(ZDARZENIE_CLAUDE))
        self.assertEqual(evs[0].kind, "limit")
        d = evs[0].data
        self.assertEqual(d["resets_at"], RESET_TYDZIEN)
        self.assertEqual(d["rate_limit_type"], "seven_day")
        self.assertEqual(
            d["okna"],
            [
                {"nazwa": "5h", "procent": 12, "reset": RESET_5H},
                {"nazwa": "tydzien", "procent": 56, "reset": RESET_TYDZIEN},
            ],
        )
        self.assertAlmostEqual(d["utilization"], 0.56)

    def test_claude_bez_unified_windows(self):
        okna = uzycie.okna_claude({"rateLimitType": "five_hour", "utilization": 0.9, "resetsAt": 5})
        self.assertEqual(okna, [{"nazwa": "5h", "procent": 90, "reset": 5}])
        self.assertEqual(uzycie.okna_claude({"status": "allowed"}), [])

    def test_wynik_codex(self):
        okna, plan = uzycie.okna_codex(WYNIK_CODEX)
        self.assertEqual(plan, "team")
        self.assertEqual([(o["nazwa"], o["procent"]) for o in okna], [("5h", 3), ("tydzien", 0)])

    def test_stan_odnowione_okno_to_zero(self):
        acct = new_store().account("claude", "a1", "Ola")
        teraz = int(time.time())
        uzycie.zapisz(
            acct,
            [
                {"nazwa": "5h", "procent": 80, "reset": teraz - 5},
                {"nazwa": "tydzien", "procent": 40, "reset": teraz + 99},
            ],
        )
        s = uzycie.stan(acct)
        self.assertEqual([o["procent"] for o in s["okna"]], [0, 40])
        self.assertLess(uzycie.wiek_s(acct), 5)
        self.assertIsNone(uzycie.stan(new_store().account("claude", "a2", "Ola")))

    def test_odczyt_z_app_server_pomija_powiadomienia(self):
        """Atrapa `codex app-server`: najpierw powiadomienia, potem odpowiedź na zapytanie o limity."""
        d = Path(tempfile.mkdtemp(prefix="kamil-codex-"))
        skrypt = d / "codex.py"
        skrypt.write_text(
            "import json, sys\n"
            "assert sys.argv[1] == 'app-server'\n"
            "for linia in sys.stdin:\n"
            "    j = json.loads(linia)\n"
            "    if j.get('id') == 1:\n"
            "        print(json.dumps({'id': 1, 'result': {}}), flush=True)\n"
            "        print(json.dumps({'method': 'account/updated', 'params': {}}), flush=True)\n"
            "    elif j.get('id') == 2:\n"
            f"        print(json.dumps({{'id': 2, 'result': {json.dumps(WYNIK_CODEX)}}}), flush=True)\n"
        )
        okna, plan = uzycie.odczytaj_codex([sys.executable, str(skrypt)], dict(os.environ))
        self.assertEqual(plan, "team")
        self.assertEqual(okna[0], {"nazwa": "5h", "procent": 3, "reset": 1797089449})

    def test_odczyt_codex_milczacy_serwer_konczy_sie_po_czasie(self):
        d = Path(tempfile.mkdtemp(prefix="kamil-codex-"))
        skrypt = d / "codex.py"
        skrypt.write_text("import time\ntime.sleep(30)\n")
        t = time.monotonic()
        self.assertEqual(uzycie.odczytaj_codex([sys.executable, str(skrypt)], dict(os.environ), czas_s=1), ([], None))
        self.assertLess(time.monotonic() - t, 5)

    def test_zadanie_zapisuje_zuzycie(self):
        """Każde zadanie Claude zapisuje okna z `rate_limit_event`, więc aplikacja zna zużycie bez osobnego pytania."""
        d = Path(tempfile.mkdtemp(prefix="kamil-claude-"))
        skrypt = d / "claude.py"
        # Okno 5 h z danych przykładowych mogło już minąć (wtedy stan pokazuje 0%): reset zawsze w przyszłości.
        zdarzenie = json.loads(json.dumps(ZDARZENIE_CLAUDE))
        zdarzenie["rate_limit_info"]["unifiedWindows"]["five_hour"]["resetsAt"] = int(time.time()) + 3600
        zdarzenie["rate_limit_info"]["unifiedWindows"]["seven_day"]["resetsAt"] = int(time.time()) + 86400
        skrypt.write_text(
            "import json\n"
            f"print({json.dumps(zdarzenie)!r})\n"
            "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': 'ok'}))\n"
        )
        store = new_store()
        acct = store.account("claude", "a3", "Ola")
        ad = ClaudeAdapter(store, executable=[sys.executable, str(skrypt)])
        list(ad.run(acct, uzycie_req(str(d))))
        self.assertEqual([o["procent"] for o in uzycie.stan(acct)["okna"]], [12, 56])


def uzycie_req(cwd):
    from openkamil.providers import RunRequest

    return RunRequest(prompt="ok", cwd=cwd, max_seconds=20)


if __name__ == "__main__":
    unittest.main()
