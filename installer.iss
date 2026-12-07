; PIESEL ERP - Inno Setup 6 script — WERSJA BEZ UAC
;
; Instaluje w lokalizacji nalezacej do uzytkownika (nie Program Files),
; nie wymaga uprawnien administratora, nie pisze do rejestru HKLM.
; Dla wiekszosci przypadkow zalecany jest jednak portable ZIP (patrz build.bat)
; — ten instalator to opcja dla osob, ktore wola klasyczny "Setup.exe".
;
; Wymagania: Inno Setup 6 (https://jrsoftware.org/isinfo.php)
;
; Uzycie:
;   1. Zbuduj aplikacje: pyinstaller PIESEL.spec
;   2. Skompiluj instalator: iscc /DAppVersion=1.2.3 installer.iss  (build.bat robi to sam)
;   Wynik: Output\PIESEL_Setup_1.0.0.exe  (instalacja bez okna UAC)

#define AppName      "PIESEL ERP"
; Wersja przekazywana przez build.bat z mini_erp\_version.py (iscc /DAppVersion=...)
#ifndef AppVersion
  #define AppVersion "0.0.0-dev"
#endif
#define AppPublisher "Sibini44"
#define AppURL       "https://github.com/Sibini44/PIESEL"
#define AppExeName   "PIESEL.exe"
#define SourceDir    "dist\PIESEL"

[Setup]
; Unikalny GUID - wygeneruj nowy na: https://www.guidgenerator.com/
AppId={{52464353-1EF1-4CE9-AA29-01AD78EE6D84}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppUpdatesURL={#AppURL}

; --- KLUCZOWE USTAWIENIA: BRAK UAC ---
; "lowest" = instalator NIE prosi o podniesienie uprawnien (brak okna UAC).
; Wymaga to instalacji w lokalizacji, do ktorej zwykly uzytkownik ma prawo
; zapisu — dlatego DefaultDirName wskazuje na profil uzytkownika, NIE na
; "Program Files" (tam zapis wymaga uprawnien administratora).
PrivilegesRequired=lowest
DefaultDirName={localappdata}\{#AppName}
; ^ C:\Users\<user>\AppData\Local\PIESEL ERP — w pelni zapisywalne bez UAC

DefaultGroupName={#AppName}
AllowNoIcons=yes
DisableProgramGroupPage=yes
OutputDir=Output
OutputBaseFilename=PIESEL_Setup_{#AppVersion}
; SetupIconFile=assets\icon.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
MinVersion=10.0
ArchitecturesInstallIn64BitMode=x64

[Languages]
Name: "polish"; MessagesFile: "compiler:Languages\Polish.isl"

[Tasks]
Name: "desktopicon"; Description: "Utworz skrot na pulpicie"; GroupDescription: "Dodatkowe ikony:"; Flags: unchecked
Name: "startmenuicon"; Description: "Utworz skrot w menu Start"; GroupDescription: "Dodatkowe ikony:"; Flags: checked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}";            Filename: "{app}\{#AppExeName}"
Name: "{group}\Odinstaluj {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}";      Filename: "{app}\{#AppExeName}"; Tasks: desktopicon
Name: "{userstartmenu}\{#AppName}";    Filename: "{app}\{#AppExeName}"; Tasks: startmenuicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Uruchom {#AppName}"; Flags: nowait postinstall skipifsilent

; Deinstalacja usuwa tylko pliki programu. Folder {app}\data (baza danych,
; kopie zapasowe, ustawienia, pobrane aktualizacje kodu) ZOSTAJE - chyba ze
; uzytkownik wprost na to zgodzi sie w pytaniu ponizej (domyslnie: NIE).
; Przy deinstalacji cichej (/SILENT, /VERYSILENT) dane zawsze zostaja.

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep <> usPostUninstall then
    Exit;
  DataDir := ExpandConstant('{app}\data');
  if UninstallSilent or not DirExists(DataDir) then
    Exit;
  // Polskie litery jako kody Unicode (#$0105 = a z ogonkiem itd.), bo plik .iss nie ma BOM UTF-8.
  if MsgBox('Usun' + #$0105 + 'c tak' + #$017C + 'e dane programu (baza danych, kopie zapasowe, ustawienia)?' + #13#10#13#10 +
            DataDir + #13#10#13#10 +
            'Tej operacji nie mo' + #$017C + 'na cofn' + #$0105 + #$0107 + '. Wybierz NIE, aby zachowa' + #$0107 +
            ' dane (zalecane).',
            mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    DelTree(ExpandConstant('{app}'), True, True, True);
end;
