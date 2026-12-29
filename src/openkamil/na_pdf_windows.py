"""Word, Excel i PowerPoint z tego komputera robią PDF, tak jak po „Zapisz jako” (tylko Windows).

Sterujemy nimi z PowerShella, na kopii pliku, otwartej tylko do odczytu i z wyłączonymi makrami. Czego człowiek sam nie
otworzył, tego nie zamykamy: Word i Excel startują jako osobne, niewidoczne programy, a PowerPoint ma zawsze jedno okno
na cały komputer, więc gdy już działa, zamykamy w nim tylko swoją prezentację. Po czasie kończymy wyłącznie ten program,
który sami uruchomiliśmy.
"""

from __future__ import annotations

import json
import logging
import subprocess  # noqa: S404 - tylko PowerShell, stały skrypt
import tempfile
from pathlib import Path

from openkamil import procesy, tekst_skanu_windows

log = logging.getLogger(__name__)

LIMIT_S = 120
NA_PLIK_S = 20
PROGRAMY = {
    "Word": {".doc", ".docx", ".rtf", ".odt"},
    "Excel": {".xlsx", ".xlsm", ".xls", ".ods"},
    "PowerPoint": {".pptx", ".ppt"},
}

# Hasło na niby: plik bez hasła je pomija, a plik z hasłem kończy się błędem zamiast oknem, którego nikt nie zobaczy.
_SKRYPT = r"""
param([string]$Zlecenie)
$ErrorActionPreference = 'Stop'
$z = Get-Content -Raw -Encoding UTF8 -LiteralPath $Zlecenie | ConvertFrom-Json
$exe = @{ Word = 'WINWORD.EXE'; Excel = 'EXCEL.EXE'; PowerPoint = 'POWERPNT.EXE' }[$z.program]
function Dzialajace { @(Get-CimInstance Win32_Process -Filter "Name='$exe'") }
$przed = @(Dzialajace | ForEach-Object { $_.ProcessId })
$app = New-Object -ComObject "$($z.program).Application"
$nasz = @(Dzialajace | Where-Object { $przed -notcontains $_.ProcessId -and $_.CommandLine -match 'automation|embedding' })
$wspolny = ($z.program -eq 'PowerPoint') -and ($przed.Count -gt 0)
if (-not $wspolny -and $nasz.Count -eq 1) { Set-Content -LiteralPath $z.pid -Value $nasz[0].ProcessId }
$makra = $null
$pytania = $null
try {
    try { $makra = $app.AutomationSecurity; $app.AutomationSecurity = 3 } catch {}
    try {
        $pytania = $app.DisplayAlerts
        if ($z.program -eq 'PowerPoint') { $app.DisplayAlerts = 1 } else { $app.DisplayAlerts = 0 }
    } catch {}
    foreach ($p in $z.pliki) {
        $dok = $null
        try {
            if ($z.program -eq 'Word') {
                $dok = $app.Documents.Open($p.z, $false, $true, $false, 'x-bez-hasla')
                $dok.ExportAsFixedFormat($p.na, 17)
            } elseif ($z.program -eq 'Excel') {
                $dok = $app.Workbooks.Open($p.z, 0, $true, [Type]::Missing, 'x-bez-hasla')
                if ($p.z -match '\.(xls|ods)$') {
                    foreach ($k in $dok.Worksheets) {
                        try {
                            if ($k.PageSetup.Zoom -eq 100) {
                                $k.PageSetup.Zoom = $false
                                $k.PageSetup.FitToPagesWide = 1
                                $k.PageSetup.FitToPagesTall = $false
                            }
                        } catch {}
                    }
                }
                $dok.ExportAsFixedFormat(0, $p.na)
            } else {
                $dok = $app.Presentations.Open($p.z, -1, 0, 0)
                $dok.SaveAs($p.na, 32)
            }
            Set-Content -LiteralPath ($p.na + '.ok') -Value 'ok'
        } catch {
            $blad = '{0} [0x{1:X8}]' -f $_.Exception.Message, $_.Exception.HResult
            [Console]::Error.WriteLine("$($z.program) $($app.Version): $blad")
        } finally {
            if ($dok) {
                try { if ($z.program -eq 'PowerPoint') { $dok.Close() } else { $dok.Close($false) } } catch {}
            }
        }
    }
} finally {
    if ($wspolny) {
        try { if ($null -ne $makra) { $app.AutomationSecurity = $makra } } catch {}
        try { if ($null -ne $pytania) { $app.DisplayAlerts = $pytania } } catch {}
    } else {
        try {
            $otwarte = switch ($z.program) {
                'Word' { $app.Documents.Count }
                'Excel' { $app.Workbooks.Count }
                default { $app.Presentations.Count }
            }
            if ($otwarte -eq 0) { $app.Quit() }
        } catch {}
    }
    [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($app)
}
"""


def _zarejestrowany(progid: str) -> bool:
    try:
        import winreg

        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{progid}\CurVer"))  # type: ignore[attr-defined]
    except (ImportError, OSError):
        return False
    return True


def program(roz: str) -> str | None:
    """Który zainstalowany program Office otwiera pliki z taką końcówką."""
    nazwa = next((n for n, konce in PROGRAMY.items() if roz.lower() in konce), None)
    return nazwa if nazwa and _zarejestrowany(f"{nazwa}.Application") else None


def zamien(pary: list[tuple[str, Path, Path]]) -> set[Path]:
    """`pary`: (program, plik, gdzie zapisać PDF). Wynik: te PDF-y, które powstały w całości. Błąd to po prostu brak
    PDF-a: wywołujący ma inne sposoby."""
    for nazwa in dict.fromkeys(p for p, _, _ in pary):
        _uruchom(nazwa, [(z, na) for p, z, na in pary if p == nazwa])
    return {na for _, _, na in pary if Path(f"{na}.ok").is_file() and na.is_file() and na.stat().st_size}


def _uruchom(nazwa: str, pliki: list[tuple[Path, Path]]) -> None:
    with tempfile.TemporaryDirectory(prefix="office-") as katalog:
        skrypt, zlecenie, pid = (Path(katalog) / n for n in ("office.ps1", "zlecenie.json", "pid.txt"))
        skrypt.write_text(_SKRYPT, encoding="utf-8-sig")
        lista = [{"z": str(z), "na": str(na)} for z, na in pliki]
        zlecenie.write_text(json.dumps({"program": nazwa, "pid": str(pid), "pliki": lista}), encoding="utf-8")
        argv = [
            tekst_skanu_windows.powershell(),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
        ]
        try:
            r = procesy.wykonaj([*argv, str(skrypt), str(zlecenie)], LIMIT_S + NA_PLIK_S * len(pliki))
        except subprocess.TimeoutExpired:
            log.info("%s nie skończył w czasie", nazwa)
            _zamknij_nasz(pid)
        except (OSError, subprocess.SubprocessError) as e:
            log.info("%s: %s", nazwa, type(e).__name__)
        else:
            if r.returncode or r.stderr:
                log.info("%s: kod %s %s", nazwa, r.returncode, r.stderr[-1000:])


def _zamknij_nasz(pid: Path) -> None:
    """Office nie jest dzieckiem PowerShella (startuje go Windows), więc po czasie zamykamy go po zapisanym numerze."""
    try:
        numer = int(pid.read_text(encoding="utf-8", errors="ignore").strip().lstrip("\ufeff"))
    except (OSError, ValueError):
        return
    procesy.zakoncz(numer)
