"""Tekst z obrazu na Windowsie: wbudowane rozpoznawanie (`Windows.Media.Ocr`) przez Windows PowerShell, wynik w tym
samym układzie co z macOS (`tekst_skanu._uruchom`). Nic nie wychodzi z komputera i nic nie trzeba instalować.

Język bierze się z pakietów Windowsa: polski, a gdy go nie ma, angielski (wtedy odczyt mówi, że polskie litery mogą być
złe). Gdy nie ma żadnego, `mozna()` mówi „nie” i strony ogląda model, tak jak na każdym komputerze bez czytnika.
"""

from __future__ import annotations

import json
import logging
import math
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from openkamil import procesy

log = logging.getLogger(__name__)

LIMIT_S = 180
_WAZNE_S, _PONOW_S = 600, 60  # tyle pamiętam, co Windows umie; po błędzie pytam wcześniej
_BOK_DOMYSLNY = 2600  # najmniejsza granica, jaką Windows podawał dla obrazu
_DRUGI_ODCZYT = 0.8  # drugi odczyt w innej wielkości: ten sam czytnik na tym samym obrazie tylko by się powtórzył
_KRESKI = "|¦_[]{}\\~"  # linie tabeli i brzeg kartki odczytane jako znaki
_POD_LINIA = set("gjpqyąęQ,;()/@$§çµ")  # te znaki schodzą pod linię pisma

_SKRYPT = r"""param([Parameter(Mandatory = $true)][string]$Zlecenie)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Czekaj($operacja, [Type]$typ) {
    $zadanie = $asTask.MakeGenericMethod($typ).Invoke($null, @($operacja))
    $null = $zadanie.Wait(-1)
    $zadanie.Result
}

$z = Get-Content -LiteralPath $Zlecenie -Raw -Encoding UTF8 | ConvertFrom-Json
$dostepne = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag })
$silnik = $null
$jezyk = ''
foreach ($tag in (@($dostepne -like 'pl*') + @($dostepne -like 'en*') + $dostepne)) {
    $silnik = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($tag))
    if ($silnik) { $jezyk = $tag; break }
}

$strony = New-Object System.Collections.Generic.List[object]
foreach ($sciezka in $z.obrazy) {
    try {
        $plik = Czekaj ([Windows.Storage.StorageFile]::GetFileFromPathAsync($sciezka)) ([Windows.Storage.StorageFile])
        $strumien = Czekaj ($plik.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $dekoder = Czekaj ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($strumien)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmapa = Czekaj ($dekoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $odczyt = Czekaj ($silnik.RecognizeAsync($bitmapa)) ([Windows.Media.Ocr.OcrResult])
        $linie = New-Object System.Collections.Generic.List[object]
        foreach ($linia in $odczyt.Lines) {
            $slowa = New-Object System.Collections.Generic.List[object]
            foreach ($slowo in $linia.Words) {
                $r = $slowo.BoundingRect
                $slowa.Add([object[]]@($slowo.Text, [double]$r.X, [double]$r.Y, [double]$r.Width, [double]$r.Height))
            }
            $linie.Add($slowa)
        }
        $strony.Add(@{ kat = [double]($odczyt.TextAngle); linie = $linie })
        $strumien.Dispose()
    } catch {
        [Console]::Error.WriteLine("obraz: $($_.Exception.Message)")
        $strony.Add($null)
    }
}
$wynik = @{
    jezyk = $jezyk; jezyki = $dostepne; bok = [int][Windows.Media.Ocr.OcrEngine]::MaxImageDimension; strony = $strony
}
ConvertTo-Json -InputObject $wynik -Depth 8 -Compress
"""

_pamiec: tuple[float, dict] | None = None
_blokada = threading.Lock()


def jest() -> bool:
    return sys.platform == "win32"


def powershell() -> str:
    """Windows PowerShell z systemu (nie ten, który ktoś ma w PATH)."""
    return os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe"
    )


def _wywolaj(obrazy: list[str]) -> dict:
    with tempfile.TemporaryDirectory(prefix="ocr-") as katalog:
        skrypt, zlecenie = Path(katalog) / "ocr.ps1", Path(katalog) / "zlecenie.json"
        skrypt.write_text(_SKRYPT, encoding="utf-8-sig")
        zlecenie.write_text(json.dumps({"obrazy": obrazy}), encoding="utf-8")
        argv = [powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"]
        r = procesy.wykonaj([*argv, str(skrypt), str(zlecenie)], LIMIT_S)
    if r.returncode:
        raise subprocess.CalledProcessError(r.returncode, "powershell", r.stdout, r.stderr)
    if r.stderr:
        log.info("rozpoznawanie tekstu Windows: %s", r.stderr[:300])
    return json.loads(r.stdout.decode("utf-8-sig"))


def stan() -> dict:
    """Co umie czytnik Windowsa: {"jezyk": wybrany albo "", "bok": największy bok obrazu}."""
    global _pamiec
    with _blokada:
        if _pamiec and time.monotonic() < _pamiec[0]:
            return _pamiec[1]
        try:
            d = _wywolaj([])
            wynik, waznosc = {"jezyk": d["jezyk"], "bok": d["bok"]}, _WAZNE_S
        except (OSError, subprocess.SubprocessError, ValueError, KeyError) as e:
            log.warning("rozpoznawanie tekstu Windows niedostępne: %s %s", type(e).__name__, _powod(e))
            wynik, waznosc = {"jezyk": "", "bok": 0}, _PONOW_S
        _pamiec = time.monotonic() + waznosc, wynik
        return wynik


def _powod(e: Exception) -> bytes:
    return (getattr(e, "stderr", b"") or b"")[:600]


def mozna() -> bool:
    return bool(stan()["jezyk"])


def _dopasuj(obraz: Path, cel: Path, bok: int, drugi: bool) -> tuple[str, tuple[int, int]]:
    """Obraz w wielkości, którą Windows przyjmie; drugi odczyt tej samej strony dostaje trochę mniejszy."""
    from PIL import Image

    with Image.open(obraz) as img:
        dluzszy = max(img.size)
        k = min(1.0, bok / dluzszy)
        if drugi and dluzszy * k > 1600:
            k *= _DRUGI_ODCZYT
        if k == 1.0:
            return os.path.realpath(obraz), img.size
        rozmiar = max(1, round(img.width * k)), max(1, round(img.height * k))
        img.resize(rozmiar, Image.Resampling.LANCZOS).save(cel, compress_level=1)
    return os.path.realpath(cel), rozmiar


def linie(surowe: list, kat: float, szer: int, wys: int) -> list:
    """Linie Windowsa [[słowo, x, y, szerokość, wysokość], …] jako [[pewność, [[słowo, x i y lewego dołu, prawego dołu,
    lewej góry], …]], …] w ułamkach obrazu od lewego dolnego rogu. Windows nie podaje pewności; prostokąty leżą na
    wyprostowanym obrazie, więc obracam je o kąt tekstu wokół środka. Duży odstęp w linii to inna kolumna."""
    c, s = math.cos(math.radians(kat)), math.sin(math.radians(kat))

    def punkt(x: float, y: float) -> tuple[float, float]:
        dx, dy = x - szer / 2, y - wys / 2
        return (szer / 2 + dx * c - dy * s) / szer, 1 - (wys / 2 + dx * s + dy * c) / wys

    wynik = []
    for linia in surowe:
        slowa = [(t, x, y, w, h) for slowo, x, y, w, h in linia if (t := str(slowo).strip().strip(_KRESKI))]
        if not slowa:
            continue
        wysokosc = max(h for *_, h in slowa)
        kawalki: list[list] = [[slowa[0]]]
        for poprzednie, biezace in zip(slowa, slowa[1:], strict=False):
            if biezace[1] - (poprzednie[1] + poprzednie[3]) > 1.5 * wysokosc:
                kawalki.append([])
            kawalki[-1].append(biezace)
        for kawalek in kawalki:
            doly = [y + h for t, _, y, _, h in kawalek if not _POD_LINIA & set(t)]
            doly = doly or [y + h - 0.2 * wysokosc for _, _, y, _, h in kawalek]
            linia_pisma = statistics.median(doly)
            # Prostokąt jak z macOS: od góry liter do miejsca na ogonki, ten sam dla całego kawałka.
            pelna = max((linia_pisma - min(y for _, _, y, _, _ in kawalek)) / 0.8, 1.0)
            dol = linia_pisma + 0.2 * pelna
            wynik.append(
                [1.0, [[t, *punkt(x, dol), *punkt(x + w, dol), *punkt(x, dol - pelna)] for t, x, _, w, _ in kawalek]]
            )
    return wynik


def czytaj(obrazy: list[Path], *, wiersze: bool = False) -> tuple[list[list | None], bool]:
    """Linie słów z każdego obrazu (None: ten się nie udał) i czy czytał z polskim. `wiersze` nic tu nie zmienia."""
    umie = stan()
    if not umie["jezyk"]:
        raise OSError("Windows nie ma języka do czytania obrazów")
    with tempfile.TemporaryDirectory(prefix="ocr-") as katalog:
        gotowe = [
            _dopasuj(o, Path(katalog) / f"{i}.png", umie["bok"] or _BOK_DOMYSLNY, i % 2 == 1)
            for i, o in enumerate(obrazy)
        ]
        d = _wywolaj([sciezka for sciezka, _ in gotowe])
    strony = [
        None if s is None else linie(s["linie"], s["kat"], *rozmiar)
        for s, (_, rozmiar) in zip(d["strony"], gotowe, strict=True)
    ]
    return strony, umie["jezyk"].lower().startswith("pl")
