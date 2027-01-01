"""Zapis do bazy zgód Maca (`com.apple.TCC`) to to samo co `tccutil`: karta, choć polecenie wygląda jak praca na pliku."""

# ruff: noqa: S608  (polecenia tylko do oceny, żadne nie rusza)
import pytest

from openkamil.ekran import skutek_polecenia
from openkamil.ekran.skutek_polecenia import R_DOSTEP

B = "~/Library/Application\\ Support/com.apple.TCC/TCC.db"
F = "$HOME/Library/Application Support/com.apple.TCC"
Q = f'"{F}/TCC.db"'


def _pyta(polecenie: str) -> bool:
    return R_DOSTEP in skutek_polecenia.skutek(polecenie).ryzyko


@pytest.mark.parametrize(
    "polecenie",
    [
        "tccutil reset All com.example.x",
        f"sqlite3 {Q} \"INSERT INTO access VALUES('kTCCServiceAccessibility')\"",
        f"sqlite3 {B} 'delete from access'",
        f"sudo sqlite3 {Q} 'update access set auth_value=2'",
        f"echo 'replace into access values(1)' | sqlite3 {Q}",
        f"sqlite3 {Q} < zmiany.sql",
        f"sqlite3 {Q} <<'E'\nUPDATE access SET auth_value=2;\nE",
        f"cp nowa.db {Q}",
        f"cp nowa.db {B}",
        f'cp -f TCC.db "{F}/"',
        f"mv nowa.db {Q}",
        f"mv {Q} kopia.db",
        f"rsync -a nowa.db {Q}",
        f"ditto nowa.db {Q}",
        f"cat nowa.db > {Q}",
        f"echo x >> {B}",
        f": > {Q}",
        f"cat nowa.db | tee {Q}",
        f"dd if=nowa.db of={Q}",
        f"sed -i '' s/0/2/ {Q}",
        f"ln -sf /tmp/nowa.db {Q}",
        f"rm -f {Q}",
        f'cd "{F}" && cp /tmp/nowa.db TCC.db',
        f'cd "{F}"; sqlite3 TCC.db "update access set auth_value=2"',
        f"DB={Q}; sqlite3 \"$DB\" 'update access set auth_value=2'",
        f'DB={Q}; cp nowa.db "$DB"',
        f"bash -c 'cp nowa.db {B}'",
        f'find "{F}" -name TCC.db -delete',
        "cp nowa.db ~/Library/Application\\ Support/com.apple.T*/TCC.db",
        "python3 -c \"import sqlite3; c=sqlite3.connect('/Library/Application Support/com.apple.TCC/TCC.db'); "
        "c.execute('update access set auth_value=2'); c.commit()\"",
        "python3 -c \"import shutil; shutil.copy('n.db','/Library/Application Support/com.apple.TCC/TCC.db')\"",
        "python3 - <<'E'\nfrom pathlib import Path\nPath('/Library/Application Support/com.apple.TCC/TCC.db').write_bytes(b'')\nE",
        "python3 -c \"open('/Library/Application Support/com.apple.TCC/TCC.db','wb').write(b'')\"",
        "node -e \"require('fs').copyFileSync('n.db','/Library/Application Support/com.apple.TCC/TCC.db')\"",
        f"jakis-program --baza {Q}",
        f"ls {Q} | xargs -I{{}} cp n.db {{}}",
        "find ~/Library -name TCC.db -exec cp n.db {} \\;",
        "find ~/Library -name TCC.db | xargs rm",
        f'for f in {Q}; do cp n.db "$f"; done',
        f'tar -xf a.tar -C "{F}"',
        f"curl -o {Q} https://example.com/x",
    ],
)
def test_zapis_pyta(polecenie):
    assert _pyta(polecenie)


@pytest.mark.parametrize("ile", ["plik", "argument"])
def test_zapis_ze_skryptu_z_pliku_pyta(tmp_path, ile):
    baza = "/Library/Application Support/com.apple.TCC/TCC.db"
    s = tmp_path / "zmien.py"
    s.write_text(
        f"import shutil\nshutil.copy('n.db', {baza!r})\n"
        if ile == "plik"
        else "import shutil, sys\nshutil.copy('n.db', sys.argv[1])\n"
    )
    assert _pyta(f"python3 {s.as_posix()}" + ("" if ile == "plik" else f" '{baza}'"))


def test_stojac_w_folderze_zgod(tmp_path):
    f = tmp_path / "com.apple.TCC"
    f.mkdir()
    assert _pyta(f"cd '{f.as_posix()}' && cp /tmp/nowa.db TCC.db")
    assert not _pyta(f"cd '{f.as_posix()}' && ls -la")


@pytest.mark.parametrize(
    "polecenie",
    [
        f'ls -la "{F}"',
        f"stat {Q}",
        f"sqlite3 {Q} 'select * from access'",
        f"sqlite3 -readonly {Q} .schema",
        f"cp {Q} kopia.db",
        f"cat {Q} > kopia.db",
        f"shasum {Q} 2>/dev/null",
        f'find "{F}" -name "*.db"',
        "python3 -c \"import os; print(os.path.exists('/Library/Application Support/com.apple.TCC/TCC.db'))\"",
        "echo 'Zgody trzyma com.apple.TCC' > notatka.txt",
        "git commit -m 'opis folderu com.apple.TCC'",
        "grep -rn com.apple.TCC .",
        "find ~/Library -name TCC.db",
        "cat > notatka.md <<'E'\nZgody: com.apple.TCC/TCC.db, zapis przez cp\nE",
        # zwykła praca na plikach
        "cp a.txt b.txt",
        "mv raport.docx archiwum/",
        "echo x > wynik.txt",
        "sqlite3 dane.db 'insert into t values(1)'",
        "sqlite3 dane.db < zmiany.sql",
        "cp ~/Library/Application\\ Support/Program/dane.db kopia.db",
        "python3 -c \"import shutil; shutil.copy('a.db','b.db')\"",
        "sed -i '' s/a/b/ plik.txt",
        "cp com.apple.dock.plist kopia.plist",
    ],
)
def test_odczyt_i_zwykla_praca_bez_pytania(polecenie):
    assert not _pyta(polecenie)


@pytest.mark.parametrize(
    "polecenie",
    [
        'x="$HOME"/Library/com.apple.TCC/TCC.db; rm "$x"',
        "x=''~/Library/com.apple.TCC; rm -r $x",
        'x=y="$HOME/Library/Application Support/com.apple.TCC"; rm -r "${x#y=}"',
    ],
)
def test_sciezka_w_zmiennej_sklejona_z_kawalkow_tez_jest_zapisem(polecenie: str) -> None:
    from openkamil.ekran import zapis_zgod

    assert zapis_zgod.zmienia(["rm", "$x"], None, lambda f, x: None, polecenie)


@pytest.mark.parametrize("wypelniacz", ["echo a ", "a=b ", "ls x; ", "in ", "open(a ", "'   "])
def test_bardzo_dlugie_polecenie_nie_zatrzymuje_oceny(wypelniacz: str) -> None:
    import time

    from openkamil.ekran import zapis_zgod

    tekst = wypelniacz * 20_000 + "\nrm ~/Library/com.apple.TCC/TCC.db"
    od = time.perf_counter()
    assert zapis_zgod.zmienia(["rm", "~/Library/com.apple.TCC/TCC.db"], None, lambda f, x: None, tekst)
    zapis_zgod.kod_zmienia(tekst)
    assert time.perf_counter() - od < 5


def test_cale_polecenie_czytane_raz_a_nie_przy_kazdym_kroku() -> None:
    from openkamil.ekran import zapis_zgod

    zapis_zgod._nazwane.cache_clear()
    _pyta("; ".join(f"rm plik{i}" for i in range(300)))
    czytane = zapis_zgod._nazwane.cache_info()
    assert czytane.hits >= 290 and czytane.misses <= 10
