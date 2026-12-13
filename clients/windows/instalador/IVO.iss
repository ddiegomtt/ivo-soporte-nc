; Instalador de IVO para Windows (Inno Setup 6). "Llegar e instalar": programa nativo autocontenido (.NET incluido),
; agente de Outlook sin Python, nombre del servidor y certificado de la CA interna (configurar.ps1).
; Instalación por usuario (sin permisos de administrador, salvo el paso del certificado si falta).
; Compilar: iscc /DAppVer=<contenido de VERSION> IVO.iss   (lo hace .github/workflows/windows.yml)

#ifndef AppVer
  #define AppVer "0.0.0"
#endif

[Setup]
AppId={{6F2B8E57-3C1A-4D8B-9E0F-1A7C2D4B5E63}
AppName=IVO
AppVersion={#AppVer}
AppVerName=IVO {#AppVer}
AppPublisher=Soporte TI NC
VersionInfoVersion={#AppVer}
VersionInfoDescription=IVO, asistente de Soporte TI
DefaultDirName={localappdata}\Programs\IVO
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=salida
OutputBaseFilename=IVO_{#AppVer}_x64-setup
SetupIconFile=..\IVO\Recursos\ivo.ico
UninstallDisplayIcon={app}\IVO.exe
UninstallDisplayName=IVO
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=force
RestartApplications=no

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Files]
Source: "..\IVO\publicado\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "agentes\*"; DestDir: "{app}\agentes"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "recursos\*"; DestDir: "{app}\recursos"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\IVO"; Filename: "{app}\IVO.exe"; Comment: "Asistente de Soporte TI"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "IVO"; ValueData: """{app}\IVO.exe"""; Flags: uninsdeletevalue

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\recursos\configurar.ps1"""; StatusMsg: "Configurando la conexión con el servidor de IVO…"; Flags: runhidden waituntilterminated
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command ""Start-ScheduledTask -TaskPath \IVO\ -TaskName Outlook -ErrorAction SilentlyContinue; Start-ScheduledTask -TaskPath \IVO\ -TaskName AD -ErrorAction SilentlyContinue"""; Flags: runhidden
; también tras una actualización silenciosa: IVO vuelve solo
Filename: "{app}\IVO.exe"; Description: "Abrir IVO"; Flags: nowait postinstall

[UninstallRun]
Filename: "taskkill.exe"; Parameters: "/F /IM IVO.exe"; Flags: runhidden; RunOnceId: "CerrarIVO"
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\recursos\quitar.ps1"""; Flags: runhidden; RunOnceId: "QuitarAgente"

[Code]
procedure Ejecutar(const Archivo, Parametros: String);
var
  Codigo: Integer;
begin
  Exec(Archivo, Parametros, '', SW_HIDE, ewWaitUntilTerminated, Codigo);
end;

{ La versión anterior (Tauri, instalador NSIS) se quita sola y en silencio antes de instalar la nativa. }
procedure QuitarVersionAnterior;
var
  Claves: TArrayOfString;
  I: Integer;
  Nombre, Desinstalar, Ruta: String;
begin
  if not RegGetSubkeyNames(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall', Claves) then Exit;
  for I := 0 to GetArrayLength(Claves) - 1 do
  begin
    if Pos('_is1', Claves[I]) > 0 then Continue;
    Ruta := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\' + Claves[I];
    if RegQueryStringValue(HKCU, Ruta, 'DisplayName', Nombre) and (CompareText(Nombre, 'IVO') = 0) and
       RegQueryStringValue(HKCU, Ruta, 'UninstallString', Desinstalar) then
    begin
      Log('Quitando versión anterior: ' + Desinstalar);
      Desinstalar := RemoveQuotes(Desinstalar);
      Ejecutar(Desinstalar, '/S');
      Sleep(2500);
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Ejecutar(ExpandConstant('{sys}\taskkill.exe'), '/F /IM IVO.exe');
  Ejecutar(ExpandConstant('{sys}\taskkill.exe'), '/F /IM ivo-agentes.exe');
  QuitarVersionAnterior;
  Result := '';
end;
