[Setup]
AppId=JianxuLocalStudio
AppName=剪序
AppVersion={#Release}
AppVerName=剪序 {#Release}
AppPublisher=剪序
VersionInfoVersion={#Release}.0
DefaultDirName={#Install}
PrivilegesRequired=lowest
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=no
UsePreviousAppDir=no
OutputBaseFilename=剪序安装包
SetupIconFile={#Payload}\jianxu.ico
UninstallDisplayIcon={app}\jianxu.ico
WizardStyle=modern
Compression=lzma2/fast
SolidCompression=yes
CloseApplications=no
RestartApplications=no
ArchitecturesAllowed=x64compatible
Uninstallable=not IsProbe
CreateUninstallRegKey=not IsProbe
SetupMutex=Local\JianxuLocalSetup

[Messages]
SetupAppTitle=剪序安装程序
SetupWindowTitle=安装 %1
ButtonInstall=安装
ButtonCancel=取消
ButtonFinish=完成
ButtonNext=下一步
ButtonBack=上一步
ButtonYes=是
ButtonNo=否
ReadyLabel1=准备安装剪序 {#Release}
ReadyLabel2a=安装到 {#Install}。保留素材和店铺配置。请先保存草稿并完全退出旧版。
ReadyLabel2b=安装后从桌面打开剪序。关闭窗口只收至托盘，右键可检查更新。
ReadyMemoDir=程序安装位置
PreparingDesc=正在准备安装剪序
InstallingLabel=正在安装剪序，请稍候。
StatusCreateDirs=正在创建程序目录…
StatusExtractFiles=正在安装程序文件…
StatusCreateIcons=正在创建剪序快捷方式…
StatusSavingUninstall=正在保存卸载信息…
StatusRunProgram=正在启动剪序…
FinishedHeadingLabel=剪序已安装
FinishedLabel=从桌面或开始菜单打开剪序。右键点击任务栏右下角的绿色播放图标，可检查更新。
FinishedLabelNoIcons=剪序安装完成。
ClickFinish=点击“完成”关闭安装程序。
ConfirmUninstall=确定卸载剪序吗？原片、成片、店铺配置和草稿将保留。
UninstallStatusLabel=正在卸载剪序…
UninstalledAll=剪序已卸载。本机素材和店铺配置已保留。

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userdesktop}\剪序"; Filename: "{app}\剪序.exe"; IconFilename: "{app}\jianxu.ico"; Check: not IsProbe
Name: "{userprograms}\剪序"; Filename: "{app}\剪序.exe"; IconFilename: "{app}\jianxu.ico"; Check: not IsProbe

[Run]
Filename: "{app}\剪序.exe"; Description: "立即打开剪序"; Flags: nowait postinstall skipifsilent; Check: not IsProbe
Filename: "{app}\剪序.exe"; Flags: nowait; Check: IsTrayUpdate

[Code]
function IsProbe: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:JXPROBE|0}') = '1') and
    (Pos(LowerCase(ExpandConstant('{#ProbeBase}\')), LowerCase(ExpandConstant('{app}\'))) = 1);
end;

function IsTrayUpdate: Boolean;
begin
  Result := WizardSilent and not IsProbe and (ExpandConstant('{param:JXUPDATE|0}') = '1');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  I: Integer;
begin
  Result := '';
  if not DirExists('{#Project}\library') or not DirExists('{#Project}\.vision') then begin
    Result := '本机版需要原剪序工作区。请检查 {#Project} 是否可用。';
    Exit;
  end;
  if IsProbe then Exit;
  for I := 1 to 800 do begin
    if not CheckForMutexes('Local\JianxuStudioService') then Exit;
    Sleep(150);
  end;
  Result := '剪序仍在运行。请先保存草稿，等剪辑和导入结束后，从托盘完全退出再安装。';
end;

function InitializeUninstall: Boolean;
begin
  Result := not CheckForMutexes('Local\JianxuStudioService');
  if not Result then
    MsgBox('请先在托盘中完全退出剪序。', mbInformation, MB_OK);
end;
