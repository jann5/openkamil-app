"""Dokąd polecenie PowerShella oddaje treść (`dokad_powershell`)."""

import pytest

from openkamil.dokad_powershell import z_powershella
from openkamil.dokad_wychodzi import NIEZNANY, z_polecenia


@pytest.mark.parametrize(
    ("polecenie", "dokad"),
    [
        ("Invoke-RestMethod -Uri https://api.example.com/v1 -Method Post -Body $b", ["api.example.com"]),
        ("irm https://api.example.com/v1 -InFile raport.pdf -Method Put", ["api.example.com"]),
        ("$u = 'https://up.example.com/x'\niwr $u -Method POST -Body (Get-Content a.txt -Raw)", ["up.example.com"]),
        ("$p = @{\n Uri = 'https://up.example.com'\n Method = 'Post'\n Body = $b\n}\nirm @p", ["up.example.com"]),
        ("irm `\n  https://up.example.com `\n  -Method Post -Body $b", ["up.example.com"]),
        ("(New-Object Net.WebClient).UploadFile('https://up.example.com/a', 'a.pdf')", ["up.example.com"]),
        ("$c = [Net.Http.HttpClient]::new(); $c.PostAsync($adres, $tresc).Result", [NIEZNANY]),
        ("iwr $adres -Method Post -Body $b", [NIEZNANY]),
        ("Send-MailMessage -To a@example.com -Body x -SmtpServer smtp.example.com", [NIEZNANY]),
        # kasowanie zdalne nie wysyła treści, ale zmienia cudzy zasób
        ("irm https://api.example.com/v1/7 -Method Delete", ["api.example.com"]),
        ("iwr https://api.example.com/v1/7 -CustomMethod DELETE", ["api.example.com"]),
        ("$p = @{Uri='https://api.example.com/7'; Method='Delete'}; irm @p", ["api.example.com"]),
        ("[Net.Http.HttpClient]::new().DeleteAsync('https://api.example.com/7')", ["api.example.com"]),
        ("bitsadmin /transfer j /upload /priority high https://up.example.com/x C:\\a.pdf", ["up.example.com"]),
        ("irm https://api.example.com/v1 -Method Get", []),
        ("irm https://api.example.com/v1 -Method Head", []),
        ("irm http://localhost:3000/a -Method Delete", []),
        # samo czytanie, zapytanie i własny komputer
        ("iwr https://example.com/plik.csv -OutFile plik.csv", []),
        ("Invoke-RestMethod https://api.example.com/v1/kursy | ConvertTo-Json", []),
        ('irm https://api.example.com/search -Method Post -Body \'{"q": "ceny"}\'', []),
        ("irm http://localhost:8080/zapisz -Method Post -Body $b", []),
        ("Write-Output 'body = https://example.com'", []),
    ],
)
def test_dokad(polecenie, dokad):
    assert z_powershella(polecenie) == dokad


@pytest.mark.parametrize(
    "polecenie",
    [
        "curl.exe -d @raport.pdf https://up.example.com/a",
        "& 'C:\\Windows\\System32\\curl.exe' --upload-file raport.pdf https://up.example.com/a",
    ],
)
def test_zwykly_program_z_koncowka_exe(polecenie):
    assert z_polecenia(polecenie) == ["up.example.com"]
