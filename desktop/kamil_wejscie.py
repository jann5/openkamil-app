"""Wejście spakowanego serwera Kamila w aplikacji na komputer (PyInstaller): to samo co polecenie `openkamil`."""

import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    if len(sys.argv) == 3 and sys.argv[1] == "skrypt":
        # Komputer Kamila: kod w piaskownicy, bez ładowania serwera.
        from openkamil.komputer import wykonaj_plik

        wykonaj_plik(sys.argv[2])
    elif len(sys.argv) >= 2 and sys.argv[1] == "python":
        # Polecenie python (i pip) w powłoce Kamila: ten sam wbudowany Python, już w piaskownicy.
        from openkamil.komputer import python_cli

        python_cli(sys.argv[2:])
    elif len(sys.argv) >= 2 and sys.argv[1] == "copilot-most":
        # Rozmowa z programem GitHub Copilot w osobnym procesie, bez ładowania serwera.
        from openkamil.providers.copilot_most import glowna

        raise SystemExit(glowna(sys.argv[2:]))
    elif len(sys.argv) >= 2 and sys.argv[1] == "otworz":
        # Windows: program dla człowieka otwarty poza drzewem procesów Kamila, bez ładowania serwera.
        from openkamil.ekran.windows_system import posrednik

        raise SystemExit(posrednik(sys.argv[2:]))
    elif len(sys.argv) == 3 and sys.argv[1] == "zamknij":
        # Windows: serwer nie skończył sam, więc aplikacja kończy go z zewnątrz, ale bez okien człowieka.
        from openkamil.procesy import zakoncz_bez_okien

        zakoncz_bez_okien(int(sys.argv[2]))
    else:
        from openkamil.__main__ import main

        main()
