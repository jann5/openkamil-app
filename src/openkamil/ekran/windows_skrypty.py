"""Skrypty PowerShella dla `windows_apki.py`: stały wstęp, który uruchamia polecenie Kamila, i gotowe odczyty.

Wiersz poleceń PowerShella jest zawsze ten sam (`START`), a polecenie i dane idą w pliku JSON, więc żaden cudzysłów ani
polski znak niczego nie psuje. Wstęp (`WSTEP`) robi trzy rzeczy: pisze wynik w UTF-8, na końcu dopisuje jeden wiersz
JSON-a z tym, jak się skończyło (kod błędu zamiast samego zdania w języku systemu), i daje kilka poleceń do Office'a,
które bez nich trzeba by za każdym razem pisać od nowa:

- `Polacz-Program Excel` bierze program otwarty u człowieka, niczego nie uruchamia (poza Outlookiem, który ma jedno okno);
- `Otworz-DoOdczytu plik` daje dokument z kopii już otwartej albo otwiera go po cichu, tylko do odczytu i bez makr;
- `Otworz-DoZmiany plik` to samo do zapisu, a gdy plik trzyma ktoś inny, mówi kto;
- `Uruchom-Program Excel` daje osobny, ukryty program;
- `Pokaz-Tabele zakres` wypisuje komórki wierszami, z datami zamiast liczb.

Ukryte programy, które uruchomił skrypt, zamyka `Sprzatnij`. Rozpoznaje je po `-Embedding` w wierszu poleceń (tak Windows
startuje program na życzenie skryptu, nigdy człowieka) i po braku okna, więc Excela człowieka nie dotknie.

Programy otwarte człowiekowi przez `Start-Process` ruszają z Eksploratora, jak przy dwukliku, a nie jako dzieci skryptu:
inaczej zamknięcie albo aktualizacja OpenKamil w trakcie skryptu zabrałaby je razem z niezapisaną pracą.
"""

from __future__ import annotations

# Tylko pojedyncze cudzysłowy: podwójne w argumencie programu każdy Windows czyta trochę inaczej.
START = (
    "$ErrorActionPreference='Stop';"
    "if($ExecutionContext.SessionState.LanguageMode -ne 'FullLanguage'){'OK_POLITYKA';exit 86};"
    "$OkPlik=$env:OK_SKRYPT;Remove-Item Env:\\OK_SKRYPT;"
    "$OkDane=[IO.File]::ReadAllText($OkPlik,[Text.Encoding]::UTF8)|ConvertFrom-Json;"
    "Remove-Item -LiteralPath $OkPlik;"
    ". ([scriptblock]::Create($OkDane.wstep))"
)

# Wspólne ze sprzątaniem po przerwaniu, które idzie osobnym PowerShellem.
SPRZATANIE = r"""
function Ukryte-Programy($Od, $Przed) {
  $nowe = @(Get-Process excel, winword, powerpnt, visio, msaccess, winproj -ErrorAction SilentlyContinue | Where-Object { $Przed -notcontains $_.Id })
  if (-not $nowe.Count) { return }
  Get-CimInstance Win32_Process -Filter "Name='EXCEL.EXE' OR Name='WINWORD.EXE' OR Name='POWERPNT.EXE' OR Name='VISIO.EXE' OR Name='MSACCESS.EXE' OR Name='WINPROJ.EXE'" |
    Where-Object { $_.CommandLine -match '-Embedding' -and $_.CreationDate -ge $Od -and $Przed -notcontains $_.ProcessId } |
    ForEach-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue } |
    Where-Object { $_ -and $_.MainWindowHandle -eq 0 }
}
function Sprzatnij($Od, $Przed) {
  [GC]::Collect(); [GC]::WaitForPendingFinalizers(); [GC]::Collect(); [GC]::WaitForPendingFinalizers()
  $zostaly = @(Ukryte-Programy $Od $Przed)
  for ($i = 0; $i -lt 10 -and $zostaly.Count; $i++) { Start-Sleep -Milliseconds 300; $zostaly = @(Ukryte-Programy $Od $Przed) }
  foreach ($p in $zostaly) { try { Stop-Process -Id $p.Id -Force } catch { } }
  $zostaly.Count
}
"""

# Po przerwaniu: PowerShell już nie żyje, zostały programy, które zdążył uruchomić. Te z oknem zostają u człowieka.
PO_PRZERWANIU = r"""
$od = [datetime]::FromFileTimeUtc([int64]$Dane.od).ToLocalTime()
$wszystkie = @(Get-CimInstance Win32_Process)
$rodzina = @{ [int]$Dane.pid = $true }
do {
  $nowe = @($wszystkie | Where-Object { $rodzina[[int]$_.ParentProcessId] -and -not $rodzina[[int]$_.ProcessId] -and $_.CreationDate -ge $od })
  foreach ($p in $nowe) { $rodzina[[int]$p.ProcessId] = $true }
} while ($nowe.Count)
$ile = 0
foreach ($n in $rodzina.Keys) {
  $p = Get-Process -Id $n -ErrorAction SilentlyContinue
  if ($p -and $n -ne $PID -and $p.MainWindowHandle -eq 0) { try { Stop-Process -Id $n -Force; $ile++ } catch { } }
}
"$($ile + (Sprzatnij $od @($Dane.przed)))"
"""

WSTEP = (
    r"""
$ProgressPreference = 'SilentlyContinue'
$Dane = $OkDane.dane
$OkCzytanie = [bool]$OkDane.czytanie
$OkUwagi = New-Object System.Collections.ArrayList
$OkMoje = New-Object System.Collections.ArrayList
$OkMiejsce = @{}
$OkOd = (Get-Date).AddSeconds(-1)
$OkWindows = $PSVersionTable.PSEdition -ne 'Core' -or $IsWindows
if ($OkWindows -and $OkCzytanie) { $env:PSModulePath = "$PSHOME\Modules" }
$OkWy = New-Object System.IO.StreamWriter ([Console]::OpenStandardOutput()), (New-Object System.Text.UTF8Encoding $false)
$OkWy.AutoFlush = $true
$OkBrak = [Type]::Missing
$OkProgramy = @{
  excel = 'Excel.Application'; word = 'Word.Application'; powerpoint = 'PowerPoint.Application'
  outlook = 'Outlook.Application'; access = 'Access.Application'; visio = 'Visio.Application'
  project = 'MSProject.Application'; publisher = 'Publisher.Application'; onenote = 'OneNote.Application'
}
$OkProcesy = @{ excel = 'EXCEL'; word = 'WINWORD'; powerpoint = 'POWERPNT'; outlook = 'OUTLOOK' }
"""
    + SPRZATANIE
    + r"""
function OkHr($e) {
  $x = $e; while ($x.InnerException) { $x = $x.InnerException }
  if ($x -is [Runtime.InteropServices.COMException]) { return '0x{0:X8}' -f $x.HResult }
  if ($x.Message -match '0x([0-9A-Fa-f]{8})|\b(8[0-9A-Fa-f]{7})\b') { return '0x' + ($Matches[1] + $Matches[2]).ToUpper() }
  '0x{0:X8}' -f $x.HResult
}
function OkNazwa([string]$Program) {
  $n = $Program.Trim().ToLowerInvariant() -replace '^microsoft ', ''
  if ($OkProgramy[$n]) { return $OkProgramy[$n] }
  if ($Program -match '^[A-Za-z][\w.-]*\.[\w.-]+$') { return $Program }
  throw "OK_NIEZNANY|$Program"
}
function OkOtwarty([string]$Id) {
  try { [Runtime.InteropServices.Marshal]::GetActiveObject($Id) } catch { $null }
}
function OkNowy([string]$Id) {
  try { New-Object -ComObject $Id } catch { throw "OK_BRAK|$Id|$(OkHr $_.Exception)" }
}
function Polacz-Program([string]$Program) {
  $id = OkNazwa $Program
  $a = OkOtwarty $id
  if ($null -ne $a) { return $a }
  if ($id -eq 'Outlook.Application') { return (OkNowy $id) }
  $proces = $OkProcesy[($Program.Trim().ToLowerInvariant() -replace '^microsoft ', '')]
  if ($proces -and (Get-Process $proces -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 })) {
    throw "OK_NIEGOTOWY|$Program"
  }
  if (-not [Type]::GetTypeFromProgID($id)) { throw "OK_BRAK|$id|0x80040154" }
  throw "OK_ZAMKNIETY|$Program"
}
function Uruchom-Program([string]$Program) {
  $id = OkNazwa $Program
  if ($id -in 'PowerPoint.Application', 'Outlook.Application') {
    $a = OkOtwarty $id
    if ($null -ne $a) { return $a }
  }
  $a = OkNowy $id
  if ($id -eq 'Excel.Application') { $a.DisplayAlerts = $false; $a.AskToUpdateLinks = $false; $a.EnableEvents = $false; $a.AutomationSecurity = 3 }
  if ($id -eq 'Word.Application') { $a.DisplayAlerts = 0; $a.AutomationSecurity = 3 }
  if ($id -ne 'Outlook.Application') { [void]$OkMoje.Add($a) }
  $a
}
function OkSciezka([string]$Sciezka) {
  if (-not $Sciezka) { throw 'OK_BRAK_PLIKU|(pusta nazwa)' }
  if ($Sciezka -match '^\\\\[.?]') { throw "OK_POZA|$Sciezka" }
  if (-not (Test-Path -LiteralPath $Sciezka -PathType Leaf)) { throw "OK_BRAK_PLIKU|$Sciezka" }
  $p = Get-Item -LiteralPath $Sciezka -Force
  $pelna = $p.FullName
  foreach ($z in @($OkDane.zakaz)) {
    if ($z -and "$pelna\".StartsWith("$($z.TrimEnd('\'))\", 'OrdinalIgnoreCase')) { throw "OK_TAJNE|$pelna" }
  }
  if ($OkCzytanie) {
    $korzen = @($OkDane.foldery) | Where-Object { $_ -and $pelna.StartsWith("$($_.TrimEnd('\'))\", 'OrdinalIgnoreCase') } | Select-Object -First 1
    if (-not $korzen) { throw "OK_POZA|$pelna" }
    $reszta = $pelna.Substring($korzen.TrimEnd('\').Length + 1)
    if ($reszta -match '(^|\\)(\.|AppData(\\|$)|Application Data(\\|$)|NTUSER)|~\d' -or $reszta.Contains(':')) { throw "OK_TAJNE|$pelna" }
    # Skrót (junction, dowiązanie) w udostępnionym folderze mógłby prowadzić poza niego.
    for ($k = $p; $k -and $k.FullName.Length -gt $korzen.TrimEnd('\').Length; $k = if ($k.Directory) { $k.Directory } else { $k.Parent }) {
      if ($k.LinkType -in 'Junction', 'SymbolicLink') { throw "OK_POZA|$pelna" }
    }
  }
  $pelna
}
function OkRodzaj([string]$Plik) {
  switch -Regex ([IO.Path]::GetExtension($Plik)) {
    '^\.(xlsx?|xlsm|xlsb|xltx?|csv|ods)$' { return 'excel' }
    '^\.(docx?|docm|dotx?|rtf|odt)$' { return 'word' }
    '^\.(pptx?|pptm|ppsx?|potx?|odp)$' { return 'powerpoint' }
    '^\.msg$' { return 'outlook' }
  }
  throw "OK_RODZAJ|$Plik"
}
function OkDokumenty($a, $rodzaj) {
  switch ($rodzaj) { 'excel' { , $a.Workbooks } 'word' { , $a.Documents } default { , $a.Presentations } }
}
function OkUCzlowieka([string]$Plik, $rodzaj) {
  $a = OkOtwarty $OkProgramy[$rodzaj]
  if ($null -eq $a) { return }
  foreach ($d in (OkDokumenty $a $rodzaj)) {
    $n = [string]$d.FullName
    # Plik z OneDrive'a program zna pod adresem https, więc porównujemy samą nazwę.
    if ($n -eq $Plik -or ($n -match '^https?:' -and $d.Name -eq [IO.Path]::GetFileName($Plik))) { return $d }
  }
}
function OkOtworz([string]$Plik, $rodzaj, [bool]$Odczyt) {
  $B = $OkBrak
  if ($rodzaj -eq 'outlook') { return (Polacz-Program Outlook).GetNamespace('MAPI').OpenSharedItem($Plik) }
  $a = Uruchom-Program $rodzaj
  # Hasło „-” nic nie zmienia w zwykłym pliku, a zamiast okienka z pytaniem daje od razu błąd.
  if ($rodzaj -eq 'excel') { return $a.Workbooks.Open($Plik, 0, $Odczyt, $B, '-', '-', $true, $B, $B, $false, $false, $B, $false, $true) }
  if ($rodzaj -eq 'word') { return $a.Documents.Open($Plik, $false, $Odczyt, $false, '-', '-', $false, '-', '-', 0, $B, $false, $B, $B, $true) }
  $makra = $a.AutomationSecurity
  try { $a.AutomationSecurity = 3; $a.Presentations.Open($Plik, $(if ($Odczyt) { -1 } else { 0 }), 0, 0) } finally { $a.AutomationSecurity = $makra }
}
function Otworz-DoOdczytu([string]$Sciezka) {
  $plik = OkSciezka $Sciezka
  $rodzaj = OkRodzaj $plik
  $d = if ($rodzaj -ne 'outlook') { OkUCzlowieka $plik $rodzaj }
  if ($null -ne $d) {
    if (-not $d.Saved) { [void]$OkUwagi.Add("niezapisane|$($d.Name)") }
    return $d
  }
  OkOtworz $plik $rodzaj $true
}
function OkKtoTrzyma([string]$Plik) {
  $folder = [IO.Path]::GetDirectoryName($Plik); $n = [IO.Path]::GetFileName($Plik)
  foreach ($k in ('~$' + $n), $(if ($n.Length -gt 2) { '~$' + $n.Substring(2) })) {
    if (-not $k) { continue }
    $s = Join-Path $folder $k
    if (-not (Test-Path -LiteralPath $s)) { continue }
    try {
      $f = [IO.File]::Open($s, 'Open', 'Read', 'ReadWrite, Delete')
      try { $b = New-Object byte[] 165; $ile = $f.Read($b, 0, 165) } finally { $f.Dispose() }
      if ($ile -gt 57 -and $b[55] -gt 0 -and 57 + 2 * $b[55] -le $ile) { return [Text.Encoding]::Unicode.GetString($b, 57, 2 * $b[55]).Trim() }
      if ($ile -gt 1 -and $b[0] -gt 0 -and $b[0] -lt $ile) { return [Text.Encoding]::Default.GetString($b, 1, $b[0]).Trim() }
    } catch { }
  }
}
function Otworz-DoZmiany([string]$Sciezka) {
  $plik = OkSciezka $Sciezka
  $rodzaj = OkRodzaj $plik
  $d = if ($rodzaj -ne 'outlook') { OkUCzlowieka $plik $rodzaj }
  if ($null -eq $d) { $d = OkOtworz $plik $rodzaj $false }
  if ($rodzaj -ne 'outlook' -and $d.ReadOnly) {
    if (OkUCzlowieka $plik $rodzaj) { throw "OK_ZAJETY|$plik|" }
    try { if ($rodzaj -eq 'powerpoint') { $d.Close() } else { $d.Close($false) } } catch { }
    throw "OK_ZAJETY|$plik|$(OkKtoTrzyma $plik)"
  }
  $d
}
function OkKomorka($v) {
  if ($null -eq $v) { return '' }
  if ($v -is [datetime]) { return $v.ToString($(if ($v.TimeOfDay.Ticks) { 'yyyy-MM-dd HH:mm' } else { 'yyyy-MM-dd' })) }
  # Błędy arkusza przychodzą jako liczby.
  if ($v -is [int]) {
    $b = @{ -2146826281 = '#DIV/0!'; -2146826246 = '#N/A'; -2146826259 = '#NAME?'; -2146826288 = '#NULL!'; -2146826252 = '#NUM!'; -2146826265 = '#REF!'; -2146826273 = '#VALUE!' }[$v]
    if ($b) { return $b }
  }
  "$v" -replace '[\t\r\n\a\v]+', ' '
}
function Pokaz-Tabele {
  param([Parameter(Position = 0)]$Zakres, [Parameter(Position = 1)][int]$Wiersze = 200)
  process {
    if ($null -eq $Zakres) { return 'pusto' }
    if ($null -ne $Zakres.Uniform) {
      $wiersz = 0; $tekst = ''
      foreach ($k in $Zakres.Range.Cells) {
        if ($k.RowIndex -ne $wiersz) { if ($wiersz) { $tekst }; $wiersz = $k.RowIndex; $tekst = [string]$wiersz }
        if ($wiersz -gt $Wiersze) { "(dalej jeszcze wiersze, razem $($Zakres.Rows.Count))"; return }
        $tekst += "`t" + (OkKomorka $k.Range.Text.TrimEnd("`r", "`a"))
      }
      $tekst
      return
    }
    $z = $Zakres.Application.Intersect($Zakres, $Zakres.Worksheet.UsedRange)
    if ($null -eq $z) { "$($Zakres.Worksheet.Name)!$($Zakres.Address($false, $false)): pusto"; return }
    foreach ($o in $z.Areas) {
      $ile = $o.Rows.Count; $kol = $o.Columns.Count; $ma = [Math]::Min($ile, $Wiersze)
      "$($o.Worksheet.Name)!$($o.Address($false, $false)), wierszy $ile, kolumn $kol" + $(if ($ma -lt $ile) { " (pierwsze $ma)" })
      $w = $o.Resize($ma, $kol).Value(10)
      if ($w -isnot [array]) { "$($o.Row)`t$(OkKomorka $w)"; continue }
      for ($r = 1; $r -le $ma; $r++) {
        "$($o.Row + $r - 1)`t" + ((1..$kol | ForEach-Object { OkKomorka $w[$r, $_] }) -join "`t")
      }
    }
  }
}
function OkZamknijMoje {
  foreach ($a in $OkMoje) {
    try {
      $dok = if ($null -ne $a.Workbooks) { $a.Workbooks } elseif ($null -ne $a.Documents) { $a.Documents } else { $a.Presentations }
      if (-not $OkCzytanie -and $a.Visible -ne $true) { foreach ($d in $dok) { if (-not $d.Saved -and -not $d.ReadOnly) { [void]$OkUwagi.Add("porzucone|$($d.Name)") } } }
      if ($a.Visible -eq $true -and $null -eq $a.Presentations) {
        # Skrypt pokazał go człowiekowi: od teraz to zwykły program, więc wraca do zwykłych ustawień.
        $a.AutomationSecurity = 2; $a.UserControl = $true
        if ($null -ne $a.Workbooks) { $a.DisplayAlerts = $true; $a.EnableEvents = $true; $a.AskToUpdateLinks = $true } else { $a.DisplayAlerts = -1 }
        continue
      }
      if ($null -ne $a.Presentations) { if ($a.Windows.Count -eq 0 -and -not $a.Visible) { $a.Quit() } }
      elseif ($null -ne $a.Documents) { $a.Quit(0) } else { $a.Quit() }
    } catch { }
  }
  $OkMoje.Clear()
}
function OkParametr($x) { $x -is [string] -and $x -match '^-[A-Za-z]\w*:?$' }
function OkOkienkowy([string]$Plik) {
  # Nagłówek pliku .exe: 2 to program z oknami, 3 z konsoli.
  try {
    $f = [IO.File]::Open($Plik, 'Open', 'Read', 'ReadWrite, Delete')
    try { $b = New-Object byte[] 4096; $ile = $f.Read($b, 0, 4096) } finally { $f.Dispose() }
    $o = [BitConverter]::ToInt32($b, 60)
    $o -gt 0 -and $o + 94 -le $ile -and [BitConverter]::ToUInt32($b, $o) -eq 0x4550 -and [BitConverter]::ToUInt16($b, $o + 92) -eq 2
  } catch { $false }
}
function OkCoOtworzyc([string]$Co) {
  # Ta sama kolejność co w Start-Process: program z PATH, plik, program zapisany w systemie pod samą nazwą.
  if ($Co -match '^(https?|mailto|ms-settings):') { return $Co }
  $p = $null
  if ($Co -notmatch '[\\/:*?\[\]]') {
    $p = Get-Command -Name $Co -CommandType Application, ExternalScript -ErrorAction SilentlyContinue | Select-Object -First 1 | ForEach-Object { $_.Path }
  }
  if (-not $p) {
    $x = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Co)
    if (Test-Path -LiteralPath $x) { $p = $x }
  }
  if (-not $p -and $Co -match '^[\w .+-]+$') {
    foreach ($k in 'HKCU:', 'HKLM:') {
      $x = Get-ItemProperty -LiteralPath "$k\Software\Microsoft\Windows\CurrentVersion\App Paths\$($Co -replace '\.exe$', '').exe" -ErrorAction SilentlyContinue
      if ($x.'(default)') { $p = [Environment]::ExpandEnvironmentVariables($x.'(default)').Trim('"'); break }
    }
  }
  if (-not $p -or $p -notmatch '^([A-Za-z]:|\\)\\') { return }
  if (Test-Path -LiteralPath $p -PathType Container) { return $p }
  $typ = [IO.Path]::GetExtension($p)
  if ($typ -eq '.exe') { if (OkOkienkowy $p) { return $p }; return }
  # Skrypty i programy konsoli zostają przy skrypcie: po jego przerwaniu ma nie zostać nic, czego nie widać.
  if (-not $typ -or $typ -match '^\.(com|bat|cmd|ps1|psm1|vbs|vbe|js|jse|wsf|wsh|py|pyw|pyz|sh|pl|rb|jar|scr|pif|cpl)$') { return }
  if (Test-Path -LiteralPath "Registry::HKEY_CLASSES_ROOT\$typ") { $p }
}
function OkDlaCzlowieka($a) {
  # Prawda, gdy otworzył to Eksplorator. Wszystko nietypowe (-Wait, -PassThru, -Verb, ukryte okno) robi zwykłe Start-Process.
  try {
    if ($OkDane.skrypt -match '\$env:[\w()]+\s*\+?=|SetEnvironmentVariable|\benv:\\') { return $false }
    $gdzie = @{ filepath = 0; path = 0; pspath = 0; argumentlist = 1; args = 1; workingdirectory = 2 }
    $w = @($null, $null, $null)
    for ($i = 0; $i -lt $a.Count; $i++) {
      if (OkParametr $a[$i]) {
        $n = $gdzie[($a[$i] -replace '^-|:$', '')]
        $i++
        if ($null -eq $n -or $i -ge $a.Count -or (OkParametr $a[$i])) { return $false }
      } else { $n = if ($null -eq $w[0]) { 0 } else { 1 } }
      if ($null -ne $w[$n] -or -not $a[$i]) { return $false }
      $w[$n] = $a[$i]
    }
    if (-not $w[0] -or @($w[0]).Count -ne 1) { return $false }
    foreach ($x in @($w[1])) { if ($null -ne $w[1] -and -not $x) { return $false } }
    $folder = (Get-Location -PSProvider FileSystem).ProviderPath
    if ($w[2]) { $folder = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath([string]$w[2]) }
    if (-not (Test-Path -LiteralPath $folder -PathType Container)) { return $false }
    $co = OkCoOtworzyc ([string]$w[0])
    if (-not $co) { return $false }
    # Okno numer 8 to pulpit. Tylko on należy do Eksploratora, który już działa u człowieka.
    $pulpit = (New-Object -ComObject Shell.Application).Windows().Item([uint32]8).Document.Application
    [void]$pulpit.ShellExecute([string]$co, [string](@($w[1]) -join ' '), [string]$folder, $OkBrak, 1)
    $true
  } catch { $false }
}
if ($OkWindows -and -not $OkCzytanie) {
  function Start-Process {
    $OkMiejsce.start = $MyInvocation
    if ($MyInvocation.ExpectingInput) { $input | Microsoft.PowerShell.Management\Start-Process @args; return }
    if (OkDlaCzlowieka $args) { return }
    Microsoft.PowerShell.Management\Start-Process @args
  }
}
# Okna otwarte u człowieka przed skryptem: tych programów nie ruszamy nigdy.
$OkPrzed = @(if ($OkWindows) { Get-Process excel, winword, powerpnt, visio, msaccess, winproj -ErrorAction SilentlyContinue | ForEach-Object { $_.Id } })
$OkWy.WriteLine($OkDane.znak + (ConvertTo-Json -Compress @{ przed = $OkPrzed; od = $OkOd.ToFileTimeUtc() }))
# Funkcje wyżej widzą zmienne skryptu, więc skrypt nie może podmienić tego, na czym polegają.
foreach ($n in 'OkDane', 'OkCzytanie', 'OkProgramy', 'OkProcesy', 'OkMoje', 'OkUwagi', 'OkBrak', 'OkMiejsce', 'OkWy') {
  $v = (Get-Variable $n).Value; Remove-Variable $n; New-Variable $n $v -Option Constant, AllScope
}
$OkStan = @{ ok = $true }
$OkBufor = New-Object System.Collections.ArrayList
function OkOproznij {
  if (-not $OkBufor.Count) { return }
  $t = ($OkBufor.ToArray() | Out-String -Width 200) -replace '[ \t]+(?=\r?\n)', '' -replace '^(\r?\n)+|(\r?\n)+$', ''
  $OkBufor.Clear()
  if ($t) { $OkWy.WriteLine($t) }
}
function OkPokaz($o) {
  if ($o -is [datetime]) { $o = $o.ToString('yyyy-MM-dd HH:mm:ss') }
  if ($o -is [string] -or $o -is [ValueType]) { OkOproznij; $OkWy.WriteLine("$o"); return }
  if ($o -is [System.Management.Automation.InformationRecord]) { OkOproznij; $OkWy.WriteLine("$($o.MessageData)"); return }
  if ($o -is [System.Management.Automation.WarningRecord]) { OkOproznij; $OkWy.WriteLine("Ostrzezenie: $o"); return }
  if ($null -ne $o -and [Runtime.InteropServices.Marshal]::IsComObject($o.psobject.BaseObject)) {
    # Pełny wydruk obiektu programu czyta setki właściwości i trwa minuty.
    OkOproznij
    $n = foreach ($w in 'FullName', 'Name', 'Subject', 'Text', 'Caption') { try { $x = $o.$w; if ($x -is [string] -and $x) { $x; break } } catch { } }
    $OkWy.WriteLine("[obiekt programu] $n")
    return
  }
  [void]$OkBufor.Add($o)
}
try {
  $OkBlok = [scriptblock]::Create($OkDane.skrypt)
  & $OkBlok 3>&1 4>&1 6>&1 | ForEach-Object { OkPokaz $_ }
  OkOproznij
} catch {
  $OkBlad = $_
  try { OkOproznij } catch { }
  $x = $OkBlad.Exception
  while ($x.InnerException -and $x -isnot [System.Management.Automation.ParseException]) { $x = $x.InnerException }
  $OkStan = @{
    ok = $false; hr = (OkHr $OkBlad.Exception); id = [string]$OkBlad.FullyQualifiedErrorId; tekst = [string]$x.Message
    linia = $OkBlad.InvocationInfo.ScriptLineNumber; wiersz = [string]$OkBlad.InvocationInfo.Line
  }
  if ($x -is [System.Management.Automation.ParseException]) {
    $OkStan.id = 'ParseException'
    $OkStan.linia = $x.Errors[0].Extent.StartLineNumber; $OkStan.wiersz = $x.Errors[0].Extent.StartScriptPosition.Line
  }
  if ($OkStan.id -like '*.StartProcessCommand') {
    # Błąd padł w naszej funkcji wyżej, a Kamil ma zobaczyć swój wiersz.
    if ($OkMiejsce.start) { $OkStan.linia = $OkMiejsce.start.ScriptLineNumber; $OkStan.wiersz = [string]$OkMiejsce.start.Line }
    # Ten sam numer i rodzaj mają „nie ma takiego programu” i „otwarte, ale bez procesu”. Różni je tylko zdanie,
    # a ono jest w języku Windowsa, więc porównujemy ze zdaniem z jego zasobów.
    try {
      $a = [Microsoft.PowerShell.Commands.StartProcessCommand].Assembly
      $n = @($a.GetManifestResourceNames() -like '*ProcessResources.resources')[0] -replace '\.resources$', ''
      $z = (New-Object System.Resources.ResourceManager $n, $a).GetString('CannotStarttheProcess')
      if ($z -and $x.Message -ceq $z) { $OkStan.id = 'BezProcesu' }
    } catch { }
  }
} finally {
  try { OkZamknijMoje } catch { }
  if ($OkWindows) { try { $OkBlok = $null; [void](Sprzatnij $OkOd $OkPrzed) } catch { } }
  if ($null -ne $LASTEXITCODE) { $OkStan.kod = $LASTEXITCODE }
  $OkStan.uwagi = @($OkUwagi.ToArray())
  $OkWy.WriteLine(); $OkWy.WriteLine($OkDane.znak + (ConvertTo-Json -Compress $OkStan))
  $OkWy.Flush()
}
exit 0
"""
)

SCHOWEK_CZYTAJ = r"""
Add-Type -AssemblyName System.Windows.Forms
$d = $null
for ($i = 0; $i -lt 10; $i++) { try { $d = [Windows.Forms.Clipboard]::GetDataObject(); break } catch { if ($i -eq 9) { throw }; Start-Sleep -Milliseconds 100 } }
# Menedżery haseł oznaczają tak skopiowane hasło.
$tajne = $d -and ($d.GetDataPresent('ExcludeClipboardContentFromMonitorProcessing') -or $d.GetDataPresent('Clipboard Viewer Ignore'))
$w = @{ tekst = ''; pliki = @(); obraz = $false; tajne = [bool]$tajne }
if ($d -and -not $tajne) {
  if ($d.GetDataPresent([Windows.Forms.DataFormats]::UnicodeText)) { $w.tekst = [string]$d.GetData([Windows.Forms.DataFormats]::UnicodeText) }
  if ($d.GetDataPresent([Windows.Forms.DataFormats]::FileDrop)) { $w.pliki = @($d.GetData([Windows.Forms.DataFormats]::FileDrop)) }
  $w.obraz = [bool]$d.GetDataPresent([Windows.Forms.DataFormats]::Bitmap)
}
ConvertTo-Json -Compress $w
"""

SCHOWEK_ZAPISZ = r"""
Add-Type -AssemblyName System.Windows.Forms
[Windows.Forms.Clipboard]::SetDataObject([string]$Dane.tekst, $true, 10, 100)
'{"ok": true}'
"""

POWIADOM = r"""
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml('<toast><visual><binding template="ToastGeneric"><text>' + [Security.SecurityElement]::Escape($Dane.tytul) + '</text><text>' + [Security.SecurityElement]::Escape($Dane.tekst) + '</text></binding></visual></toast>')
$n = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe')
$stan = [int]$n.Setting
if ($stan -eq 0) { $n.Show((New-Object Windows.UI.Notifications.ToastNotification $x)) }
ConvertTo-Json -Compress @{ stan = $stan }
"""

# Terminy cykliczne rozwija Outlook, dlatego kolejność Sort, IncludeRecurrences, Restrict i GetNext zamiast Count.
KALENDARZ = r"""
$app = OkOtwarty 'Outlook.Application'
if ($null -eq $app -and $Dane.bez_otwierania) {
  # Działający Outlook nie zawsze jest na liście otwartych programów; wtedy Polacz-Program podłącza się do niego.
  $sesja = (Get-Process -Id $PID).SessionId
  if (-not (Get-Process OUTLOOK -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $sesja })) {
    if (-not [Type]::GetTypeFromProgID('Outlook.Application')) { throw 'OK_BRAK|Outlook.Application|0x80040154' }
    throw 'OK_ZAMKNIETY|Outlook'
  }
}
if ($null -eq $app) { $app = Polacz-Program Outlook }
$ns = $app.GetNamespace('MAPI')
$ja = New-Object System.Collections.ArrayList
if (-not $Dane.krotko) {
  try { [void]$ja.Add([string]$ns.CurrentUser.Address) } catch { }
  try { foreach ($k in $ns.Accounts) { [void]$ja.Add([string]$k.SmtpAddress) } } catch { }
}
$od = [DateTimeOffset]::FromUnixTimeSeconds([int64]$Dane.od).LocalDateTime
$do = [DateTimeOffset]::FromUnixTimeSeconds([int64]$Dane.do).LocalDateTime
$foldery = New-Object System.Collections.ArrayList
foreach ($s in $ns.Stores) {
  try { $f = $s.GetDefaultFolder(9) } catch { continue }
  [void]$foldery.Add(@($f, [string]$s.DisplayName))
  try { foreach ($g in $f.Folders) { if ($g.DefaultItemType -eq 1) { [void]$foldery.Add(@($g, [string]$s.DisplayName)) } } } catch { }
}
$kal = New-Object System.Collections.ArrayList
$wyd = New-Object System.Collections.ArrayList
function Chwila($t) { ([DateTimeOffset][datetime]::SpecifyKind($t, 'Local')).ToUnixTimeSeconds() }
foreach ($para in $foldery) {
  $f = $para[0]; $nazwa = [string]$f.Name
  if (@($foldery | Where-Object { $_[0].Name -eq $nazwa }).Count -gt 1) { $nazwa = "$nazwa ($($para[1]))" }
  [void]$kal.Add(@{ nazwa = $nazwa; konto = $para[1]; zapis = $true })
  if ($Dane.kalendarz -and $Dane.kalendarz -ne $nazwa) { continue }
  $i = $f.Items; $i.Sort('[Start]'); $i.IncludeRecurrences = $true
  $r = $i.Restrict("[Start] < '$($do.ToString('g'))' AND [End] > '$($od.ToString('g'))'")
  for ($e = $r.GetFirst(); $null -ne $e -and $wyd.Count -lt 2000; $e = $r.GetNext()) {
    $osoby = New-Object System.Collections.ArrayList
    $opis = ''
    if (-not $Dane.krotko) {
      try {
        foreach ($o in $e.Recipients) {
          if ($osoby.Count -ge 30) { break }
          $wpis = [string]$o.Address; $adres = $wpis
          if ($adres -notmatch '@') {
            # Konto firmowe ma tu wpis katalogu; zwykły adres trzyma ta właściwość odbiorcy.
            try { $adres = [string]$o.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x39FE001E') } catch { $adres = '' }
          }
          if ($adres -notmatch '@') { $adres = '' }
          $moje = [bool](($wpis -and $ja -contains $wpis) -or ($adres -and $ja -contains $adres))
          [void]$osoby.Add(@{ nazwa = [string]$o.Name; adres = $adres; odpowiedz = [int]$o.MeetingResponseStatus; rola = [int]$o.Type; ja = $moje })
        }
      } catch { }
      $opis = [string]$e.Body
    }
    $odpowiedz = 0; try { $odpowiedz = [int]$e.ResponseStatus } catch { }
    $zajetosc = 2; try { $zajetosc = [int]$e.BusyStatus } catch { }
    [void]$wyd.Add(@{
      id = [string]$e.EntryID; tytul = [string]$e.Subject; od = (Chwila $e.Start); do = (Chwila $e.End)
      caly_dzien = [bool]$e.AllDayEvent; miejsce = [string]$e.Location; notatki = $opis.Substring(0, [Math]::Min(400, $opis.Length))
      kalendarz = $nazwa; osoby = $osoby.ToArray(); powtarza = [bool]$e.IsRecurring; stan = $(if ($e.MeetingStatus -in 5, 7) { 3 } else { 1 })
      odpowiedz = $odpowiedz; zajetosc = $zajetosc
    })
  }
}
ConvertTo-Json -Compress -Depth 6 @{ kalendarze = $kal.ToArray(); wydarzenia = $wyd.ToArray() }
"""

KONTAKTY = r"""
$pola = 'FullName', 'CompanyName', 'JobTitle', 'Email1Address', 'Email2Address', 'Email3Address', 'MobileTelephoneNumber', 'BusinessTelephoneNumber', 'HomeTelephoneNumber'
$ns = (Polacz-Program Outlook).GetNamespace('MAPI')
$w = New-Object System.Collections.ArrayList
foreach ($s in $ns.Stores) {
  try { $f = $s.GetDefaultFolder(10) } catch { continue }
  try {
    $t = $f.GetTable()
    $t.Columns.RemoveAll()
    foreach ($p in $pola) { [void]$t.Columns.Add($p) }
    while (-not $t.EndOfTable -and $w.Count -lt 5000) { $r = $t.GetNextRow(); [void]$w.Add(@($pola | ForEach-Object { [string]$r.Item($_) })) }
  } catch {
    foreach ($k in $f.Items) { if ($w.Count -ge 1000) { break }; if ($k.Class -eq 40) { [void]$w.Add(@($pola | ForEach-Object { [string]$k.$_ })) } }
  }
}
ConvertTo-Json -Compress -Depth 4 @{ osoby = $w.ToArray() }
"""
