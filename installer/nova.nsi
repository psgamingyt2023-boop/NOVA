; NOVA: written for this fork by Poorav Solanki, 27 December 2026.
;
; The installer for NOVA. It installs what he actually runs: the windowed app
; (NOVA.exe, tray icon and orb, no console window) and the server it starts
; (backend\nova-server.exe). Per user, no administrator password, no services,
; no registry beyond its own uninstall entry.
;
; It is deliberately not the Tauri bundler: the app no longer is a Tauri app, and
; NSIS is what produced the installer he already downloads, so the file he gets
; keeps its name and its behaviour.

Unicode true
!include "MUI2.nsh"

!define APPNAME "NOVA"
!define PUBLISHER "Poorav Solanki"
!ifndef VERSION
  !define VERSION "0.0.0"
!endif

Name "${APPNAME}"
OutFile "..\out\NOVA-Setup-x64.exe"
InstallDir "$LOCALAPPDATA\Programs\NOVA"
InstallDirRegKey HKCU "Software\NOVA" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64

!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "NOVA (required)" SecMain
  SectionIn RO
  ; NOVA: an upgrade lands on an app that is probably still running (the tray app
  ; never closes itself). Windows will not overwrite a running .exe, so the copy
  ; stops half way and the install is left half-replaced - which then looks like
  ; "NOVA's server will not start". Stop both processes first, with the same two
  ; lines the uninstall section already uses.
  nsExec::Exec 'taskkill /IM NOVA.exe /F'
  nsExec::Exec 'taskkill /IM nova-server.exe /F'
  Sleep 900
  SetOutPath "$INSTDIR"
  ; The windowed app and everything it needs beside it.
  File /r "..\stage\app\*.*"
  ; The server it starts, hidden, in its own folder.
  SetOutPath "$INSTDIR\backend"
  File /r "..\stage\backend\*.*"

  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateDirectory "$SMPROGRAMS\NOVA"
  CreateShortcut "$SMPROGRAMS\NOVA\NOVA.lnk" "$INSTDIR\NOVA.exe" "" "$INSTDIR\NOVA.exe" 0
  CreateShortcut "$DESKTOP\NOVA.lnk" "$INSTDIR\NOVA.exe" "" "$INSTDIR\NOVA.exe" 0

  WriteRegStr HKCU "Software\NOVA" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\NOVA" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\NOVA" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\NOVA" "Publisher" "${PUBLISHER}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\NOVA" "DisplayIcon" "$INSTDIR\NOVA.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\NOVA" "UninstallString" "$INSTDIR\Uninstall.exe"
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\NOVA" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\NOVA" "NoRepair" 1
SectionEnd

Section "Uninstall"
  ; Stop it first, or Windows keeps the files locked and the folder survives.
  nsExec::Exec 'taskkill /IM NOVA.exe /F'
  nsExec::Exec 'taskkill /IM nova-server.exe /F'
  Sleep 800
  Delete "$SMPROGRAMS\NOVA\NOVA.lnk"
  RMDir "$SMPROGRAMS\NOVA"
  Delete "$DESKTOP\NOVA.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\NOVA"
  DeleteRegKey HKCU "Software\NOVA"
  RMDir /r "$INSTDIR"
SectionEnd
