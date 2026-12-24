"""Testy modułów do hostingu: kontener bez uprawnień (sandbox) i proxy wyjścia z listą domen."""

import os
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from openkamil.providers import EgressProxy, SandboxSpec, audit_argv, docker_argv


def tmp() -> Path:
    return Path(tempfile.mkdtemp(prefix="kamil-mod-"))


# ---------------------------------------------------------------------------------------------------------------
def _local_image():
    try:
        if subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
            return None
        for img in ("alpine", "postgres:17-alpine"):
            if subprocess.run(["docker", "image", "inspect", img], capture_output=True).returncode == 0:
                return img
    except FileNotFoundError:
        pass
    return None


class Sandbox(unittest.TestCase):
    def spec(self, **kw):
        base = tmp()
        acct, ws = base / "konto", base / "praca"
        acct.mkdir()
        ws.mkdir()
        return SandboxSpec(
            image="img", inner_argv=["claude", "-p", "x"], account_dir=acct, workspace=ws, base_allowed=base, **kw
        )

    def test_generated_command_passes_audit(self):
        argv = docker_argv(self.spec(env_names=["KAMIL_MCP_TOKEN"], runtime="runsc"))
        self.assertEqual(audit_argv(argv), [])
        self.assertIn("--runtime", argv)
        self.assertIn("KAMIL_MCP_TOKEN", argv)
        self.assertNotIn("KAMIL_MCP_TOKEN=", " ".join(argv))  # sama nazwa, bez wartości w `ps`

    def test_audit_catches_dangerous_commands(self):
        good = docker_argv(self.spec())
        cases = {
            "--privileged": good[:2] + ["--privileged"] + good[2:],
            "host network": good[:2] + ["--network=host"] + good[2:],
            "docker.sock": good[:2] + ["-v", "/var/run/docker.sock:/var/run/docker.sock"] + good[2:],
            "root": [("0:0" if x == "10001:10001" else x) for x in good],
            "secret w argv": good[:2] + ["-e", "OPENAI_API_KEY=sk-abc"] + good[2:],
            "cap-add": good[:2] + ["--cap-add", "SYS_ADMIN"] + good[2:],
        }
        for name, argv in cases.items():
            self.assertTrue(audit_argv(argv), name)

    def test_mount_outside_base_is_refused(self):
        from openkamil.providers.sandbox import SandboxViolation

        s = self.spec()
        s.account_dir = Path("/etc")
        with self.assertRaises(SandboxViolation):
            docker_argv(s)

    def test_proxy_without_network_is_refused(self):
        from openkamil.providers.sandbox import SandboxViolation

        with self.assertRaises(SandboxViolation):
            docker_argv(self.spec(proxy_url="http://x:3128"))

    @unittest.skipUnless(_local_image(), "brak docker lub obrazu z powłoką")
    def test_real_container_has_no_network_no_root_no_caps_readonly(self):
        from helpers import home_tmp

        base = home_tmp()
        acct, ws = base / "konto", base / "praca"
        acct.mkdir(), ws.mkdir()
        (acct / "znacznik.txt").write_text("KONTO-WIDOCZNE")
        # Docker na macOS (Colima) pokazuje zamontowane katalogi jako własność roota; na Linuksie wystarczy chown na uid
        # kontenera. Tylko w teście (katalog tymczasowy) luzujemy uprawnienia, żeby sprawdzić zapis do /konto.
        os.chmod(acct, 0o777), os.chmod(ws, 0o777)
        script = (
            "cat /konto/znacznik.txt; echo; echo uid=$(id -u); (touch /x 2>/dev/null && echo ROOTFS_WRITABLE); "
            "touch /konto/ok && echo KONTO_RW; (wget -q -T 3 -O- http://1.1.1.1 >/dev/null 2>&1 && echo NET_OPEN); "
            "grep CapEff /proc/self/status; (test -r /etc/shadow && echo SHADOW_READABLE; true)"
        )
        spec = SandboxSpec(
            image=_local_image(),
            inner_argv=["-c", script],
            account_dir=acct,
            workspace=ws,
            base_allowed=base,
            user=f"{os.getuid()}:{os.getgid()}",
            entrypoint="sh",
        )
        argv = docker_argv(spec)
        self.assertEqual(audit_argv(argv), [])
        r = subprocess.run(argv, capture_output=True, text=True, timeout=120)
        out = r.stdout
        self.assertIn(
            "KONTO-WIDOCZNE", out, "montaż nie zadziałał, test byłby pusty: " + r.stderr
        )  # kontrola pozytywna
        self.assertNotIn("uid=0", out)
        self.assertNotIn("ROOTFS_WRITABLE", out)
        self.assertNotIn("NET_OPEN", out)
        self.assertNotIn("SHADOW_READABLE", out)
        self.assertIn("KONTO_RW", out)
        self.assertRegex(out, r"CapEff:\s+0000000000000000")


def _connect(proxy_port: int, target: str) -> str:
    s = socket.create_connection(("127.0.0.1", proxy_port), timeout=5)
    s.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
    first = s.recv(200).decode("latin1").split("\r\n")[0]
    s.close()
    return first


class Egress(unittest.TestCase):
    def test_allow_and_deny(self):
        echo = socket.socket()
        echo.bind(("127.0.0.1", 0))
        echo.listen(1)
        port = echo.getsockname()[1]

        def serve():
            c, _ = echo.accept()
            c.sendall(c.recv(100).upper())
            c.close()

        threading.Thread(target=serve, daemon=True).start()

        px = EgressProxy(["localhost", "api.anthropic.com", "169.254.169.254"], allow_private=["localhost"]).start()
        try:
            s = socket.create_connection(("127.0.0.1", px.port), timeout=5)
            s.sendall(f"CONNECT localhost:{port} HTTP/1.1\r\n\r\n".encode())
            self.assertIn(b"200", s.recv(200))
            s.sendall(b"abc")
            self.assertEqual(s.recv(100), b"ABC")  # ruch przechodzi dla dozwolonego celu
            s.close()
            self.assertIn("403", _connect(px.port, "example.com:443"))  # domena spoza listy
            self.assertIn("403", _connect(px.port, "evil.api.anthropic.com.attacker.net:443"))  # podszycie sufiksem
            self.assertIn("403", _connect(px.port, "169.254.169.254:80"))  # metadane chmury, mimo wpisu na liście
        finally:
            px.stop()
            echo.close()
        denies = [d for _, d in px.log]
        self.assertIn("deny-domain", denies)
        self.assertIn("deny-private-ip", denies)

    def test_non_connect_refused(self):
        px = EgressProxy(["example.com"]).start()
        try:
            s = socket.create_connection(("127.0.0.1", px.port), timeout=5)
            s.sendall(b"GET http://example.com/ HTTP/1.1\r\n\r\n")
            self.assertIn(b"405", s.recv(200))
            s.close()
        finally:
            px.stop()


if __name__ == "__main__":
    unittest.main()
