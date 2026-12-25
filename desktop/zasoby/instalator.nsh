; Dodatki do instalatora Windows (electron-builder, package.json → nsis.include). Wszystko w HKCU: bez administratora.
; Plik musi zaczynać się znakiem BOM: bez niego kompilator instalatora odrzuca polskie litery z dołączonych plików.

; Kasuje folder z zawartością, ale przez skrót (junction, symlink) do innego folderu nie wchodzi: znika sam skrót, a to,
; na co wskazuje, zostaje. „RMDir /r” wchodzi i skasowałby człowiekowi folder, który tylko podpiął w danych Kamila.
!macro usunFolder FOLDER
  Push $R6
  Push $R7
  Delete "${FOLDER}\*.*"
  FindFirst $R6 $R7 "${FOLDER}\*.*"
  ${DoWhile} $R7 != ""
    ${If} $R7 != "."
    ${AndIf} $R7 != ".."
      nsExec::Exec `"$SYSDIR\cmd.exe" /D /C rd /S /Q "${FOLDER}\$R7"`
      Pop $R7 ; kod wyjścia: zajęty plik zostaje, tak jak przy RMDir
    ${EndIf}
    FindNext $R6 $R7
  ${Loop}
  FindClose $R6
  RMDir "${FOLDER}"
  Pop $R7
  Pop $R6
!macroend

!macro customInstall
  ; „Otwórz w Kamilu” pod prawym przyciskiem na pliku i folderze (w Windows 11 pod „Pokaż więcej opcji”).
  StrCpy $R8 "Open in Kamil"
  ${If} $LANGUAGE == 1045
    StrCpy $R8 "Otwórz w Kamilu"
  ${EndIf}
  WriteRegStr HKCU "Software\Classes\*\shell\OpenKamil" "" "$R8"
  WriteRegStr HKCU "Software\Classes\*\shell\OpenKamil" "Icon" "$INSTDIR\${APP_EXECUTABLE_FILENAME}"
  WriteRegStr HKCU "Software\Classes\*\shell\OpenKamil\command" "" '"$INSTDIR\${APP_EXECUTABLE_FILENAME}" "%1"'
  WriteRegStr HKCU "Software\Classes\Directory\shell\OpenKamil" "" "$R8"
  WriteRegStr HKCU "Software\Classes\Directory\shell\OpenKamil" "Icon" "$INSTDIR\${APP_EXECUTABLE_FILENAME}"
  WriteRegStr HKCU "Software\Classes\Directory\shell\OpenKamil\command" "" '"$INSTDIR\${APP_EXECUTABLE_FILENAME}" "%1"'
  ; Kopia instalatora (tyle co cały plik z pobierania) jest dla aktualizatora, którego nie używamy (mamy aktualizacje.js).
  !insertmacro usunFolder "$LOCALAPPDATA\openkamil-komputer-updater"
!macroend

!macro customUnInstall
  ; Aktualizacja też woła odinstalowanie starej wersji: wtedy wybory człowieka (start z systemem, dane) zostają.
  ${IfNot} ${isUpdated}
    DeleteRegKey HKCU "Software\Classes\*\shell\OpenKamil"
    DeleteRegKey HKCU "Software\Classes\Directory\shell\OpenKamil"
    DeleteRegKey HKCU "Software\Classes\openkamil"
    ; Electron zapisuje start z systemem pod znakiem aplikacji, a starsze wersje pod „electron.app.<nazwa>”.
    DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "${APP_ID}"
    DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "electron.app.OpenKamil"
    DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run" "${APP_ID}"
    DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run" "electron.app.OpenKamil"

    ; Programy dostawców AI Kamil pobierze sobie znowu, a rozmowy i pamięć nie: o nie pytamy. Cicho: zostają.
    StrCpy $R8 "Also delete Kamil's conversations, memory and files from this computer?$\r$\n$\r$\nIf you choose No, they come back after you reinstall."
    ${If} $LANGUAGE == 1045
      StrCpy $R8 "Usunąć też rozmowy, pamięć i pliki Kamila z tego komputera?$\r$\n$\r$\nGdy wybierzesz „Nie”, wrócą po ponownej instalacji."
    ${EndIf}
    SetShellVarContext current
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "$R8" /SD IDNO IDNO kamil_dane_zostaja
      !insertmacro usunFolder "$APPDATA\OpenKamil"
    kamil_dane_zostaja:
    !insertmacro usunFolder "$APPDATA\OpenKamil\programy"
    !insertmacro usunFolder "$LOCALAPPDATA\openkamil-komputer-updater"
  ${EndIf}
!macroend
