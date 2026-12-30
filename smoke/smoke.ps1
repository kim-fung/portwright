# Installs an app on this machine, checks its files with Portwright, starts it and saves a picture.
# This runs the app. Use it only for something you built or trust, on a machine that you can throw away.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Setting($name) { "$([Environment]::GetEnvironmentVariable("PORTWRIGHT_$name"))".Trim() }
function Output($name, $value) { if ($env:GITHUB_OUTPUT) { "$name=$("$value" -replace '[\r\n]', ' ')" | Add-Content $env:GITHUB_OUTPUT } }
# File names and window titles must not be read as commands for GitHub.
function Say($text) { $line = "$text" -replace '[\r\n]+', ' ' -replace '##\[', '## [' -replace '^::', ': :'; Write-Host $line; $script:report.Add($line) }
function Stop-Test($text) { throw [InvalidOperationException]::new($text) }

function Get-Kind($file) {
  if ($file.Extension -eq '.msi') { return 'msi' }
  $stream = $file.OpenRead()
  try { $bytes = [byte[]]::new([Math]::Min(16MB, $file.Length)); $count = $stream.ReadAtLeast($bytes, $bytes.Length, $false) } finally { $stream.Dispose() }
  $text = [Text.Encoding]::Latin1.GetString($bytes, 0, $count)
  if ($text.Contains('NullsoftInst')) { return 'nsis' }
  if ($text.Contains('Inno Setup')) { return 'inno' }
  if ($text.Contains('.wixburn')) { return 'burn' }
  ''
}

function Get-Installed {
  $keys = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*'
  foreach ($item in Get-ItemProperty $keys -ErrorAction Ignore) { [pscustomobject]@{ Key = "$($item.PSPath)|$($item.DisplayVersion)"; Name = "$($item.DisplayName)"; Folder = "$($item.InstallLocation)".Trim('"', ' '); Icon = "$($item.DisplayIcon)"; Remove = "$($item.UninstallString)" } }
}

$places = @("$env:LOCALAPPDATA\Programs", $env:LOCALAPPDATA, $env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:APPDATA) | Where-Object { $_ }
function Get-Folders { Get-ChildItem $places -Directory -ErrorAction Ignore | ForEach-Object FullName }

function Get-Shortcuts {
  $shell = New-Object -ComObject WScript.Shell
  $menus = [Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('CommonPrograms'), [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('CommonDesktopDirectory')
  foreach ($file in Get-ChildItem $menus -Filter *.lnk -Recurse -ErrorAction Ignore) {
    $target = $shell.CreateShortcut($file.FullName).TargetPath
    if ($target -like '*.exe') { [pscustomobject]@{ Key = "$($file.FullName)|$target"; Name = $file.BaseName; Target = $target } }
  }
}

# Windows installs and updates these by itself, perhaps at the same moment.
$others = '(?i)\\Microsoft\\(OneDrive|Edge\w*|Teams|WindowsApps|Windows)(\\|$)'
$helper = '(?i)^(unins|uninstall|setup|install|update|elevate|crashpad|createdump|vc_?redist|squirrel)|helper|crash|updater'
$setup_name = '(?i)(?<![a-z])(set-?up|install(er)?)(?![a-z])'

# A Windows setup page or the Start menu covers the screen of a new machine.
function Close-Setup { Get-Process StartMenuExperienceHost, WWAHost, UserOOBEBroker, WebExperienceHostApp, CloudExperienceHost* -ErrorAction Ignore | Stop-Process -Force -ErrorAction Ignore }

# The program that a portable app unpacked and started, if there is one.
function Get-Unpacked($id, $processes) {
  foreach ($process in $processes) {
    if ($process -eq $id) { continue }
    $path = try { (Get-Process -Id $process).Path } catch { }
    if ($path -like '*.exe' -and $path -match '(?i)\\Te?mp\\' -and (Split-Path $path -Leaf) -notmatch $helper) { return $path }
  }
}
function Get-Owners($windows) { @($windows | Where-Object { $_ } | Sort-Object { $_[2] * $_[3] } -Descending | ForEach-Object { $_[5] }) }

function Install-App($file, $kind, $try = 0) {
  $given = Setting 'INSTALL_ARGUMENTS'
  $log = Join-Path $results 'install.log'
  $program, $options = switch ($kind) {
    'msi' { 'msiexec.exe', "/i `"$($file.FullName)`" /qn /norestart /l*v `"$log`" $given" }
    'nsis' { $file.FullName, $(if ($given) { $given } else { '/S' }) }
    'inno' { $file.FullName, $(if ($given) { $given } else { "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /LOG=`"$log`"" }) }
    'burn' { $file.FullName, $(if ($given) { $given } else { "/quiet /norestart /log `"$log`"" }) }
    default { if (!$given) { Stop-Test "$($file.Name) is an installer of an unknown kind. Set install-arguments to the options that make it run without questions." }; $file.FullName, $given }
  }
  $apps = @(Get-Installed | ForEach-Object Key); $links = @(Get-Shortcuts | ForEach-Object Key); $folders = @(Get-Folders)
  Close-Setup
  $script:began = Get-Date
  $setup = Start-Process $program -ArgumentList $options -PassThru
  $null = $setup.Handle
  $end = $script:began.AddMinutes(10); $seen = 0
  while (!$setup.WaitForExit(5000)) {
    $family = @(Get-Family $setup.Id); $open = [PortwrightWindows]::List([int[]]$family)
    # A portable app unpacks itself and shows its own window. An installer that was told to be quiet doesn't.
    $inner = if (!$given -and $kind -eq 'nsis') { Get-Unpacked $setup.Id (Get-Owners $open) }
    $seen = if ($inner) { $seen + 1 } else { 0 }
    if ($seen -ge 3) { Stop-Process -Id $family -Force -ErrorAction Ignore; Start-Sleep 3; Say 'Portable: this file starts the app without installing it.'; $script:portable = $true; return $file.FullName }
    if ((Get-Date) -gt $end) {
      foreach ($window in $open) { $text = Limit (Read-Window $window); Say "Window: '$($window[1])'$(if ($text) { ": $text" })" }
      Save-Pictures $open; $setup.Kill($true)
      Stop-Test 'The installer did not finish in 10 minutes. It may be waiting for an answer. See the pictures.'
    }
  }
  # Windows itself is installing something, which happens on new machines.
  if ($setup.ExitCode -eq 1618 -and $try -lt 5) { Say 'Note: Windows was busy with another installation. Trying again in a minute.'; Start-Sleep 60; return Install-App $file $kind ($try + 1) }
  # Some installers hand over to a second process before they finish.
  for ($wait = 0; $wait -lt 15; $wait++) {
    Start-Sleep 2
    $new = @(Get-Installed | Where-Object { $_.Key -notin $apps -and $_.Name -notmatch '^Microsoft (OneDrive|Edge)' }); $shortcuts = @(Get-Shortcuts | Where-Object { $_.Key -notin $links -and $_.Target -notmatch $others })
    $made = @(Get-Folders | Where-Object { $_ -notin $folders -and $_ -notmatch $others })
    if (($new -or $shortcuts -or $made) -and $wait -ge 3) { break }
  }
  # 3010 means that Windows wants to restart.
  if ($setup.ExitCode -notin 0, 3010, 1641) { Stop-Test "The installer stopped with exit code $($setup.ExitCode)." }
  Say "Installed: the installer finished with exit code $($setup.ExitCode)."

  $named = Setting 'MAIN'
  $guesses = [Collections.Generic.List[string]]::new()
  foreach ($link in $shortcuts) { $guesses.Add($link.Target) }
  foreach ($app in $new) { $icon = $app.Icon -replace ',-?\d+$' -replace '"'; if ($icon -like '*.exe') { $guesses.Add($icon) } }
  $guesses = @($guesses | Where-Object { $_ -notmatch $others -and (Split-Path $_ -Leaf) -notmatch $helper -and (!$named -or (Split-Path $_ -Leaf) -eq $named) } | Select-Object -Unique)
  $roots = @($new | ForEach-Object Folder) + @($new | ForEach-Object { if ($_.Remove -match '^"?([^"]+?\.exe)') { Split-Path $Matches[1] } }) + $made | Where-Object { $_ -and $_ -notlike "$env:windir*" -and $_ -notmatch $others -and (Test-Path -LiteralPath $_ -PathType Container) } | Select-Object -Unique
  $app = $guesses | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
  # The shortcut says what the app is. Another program in the folder is not a replacement for it.
  if (!$app -and $guesses) { Stop-Test "The installer reported success, but the app isn't there: $($guesses[0]) is missing." }
  if (!$app) { foreach ($root in $roots) { if ($app = Find-App $root $true) { break } } }
  if (!$app) { Stop-Test "The installer reported success, but no app was found$(if ($named) { " with the name $named" })$(if ($roots) { " in $($roots -join ', ')" }). Set main to the file name of the app's EXE." }
  $app
}

# Whether a program was made to show a window. The others are for the command line.
function Test-Windowed($file) {
  $reader = [IO.BinaryReader]::new([IO.File]::OpenRead($file.FullName))
  try { $reader.BaseStream.Position = 60; $reader.BaseStream.Position = $reader.ReadInt32() + 92; $reader.ReadUInt16() -eq 2 } catch { $false } finally { $reader.Dispose() }
}

function Expand-Download($file) {
  $folder = Join-Path $env:RUNNER_TEMP "portwright-app-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
  if ($file.Extension -eq '.zip') { Expand-Archive -LiteralPath $file.FullName $folder }
  else {
    if (!(Get-Command 7z -ErrorAction Ignore)) { Stop-Test "7-Zip is needed to unpack $($file.Name)." }
    $null = 7z x $file.FullName "-o$folder" -y
    if ($LASTEXITCODE) { Stop-Test "$($file.Name) could not be unpacked." }
  }
  Get-Item -LiteralPath $folder
}

# A folder that was uploaded by a build often holds one installer or archive, and not the app itself.
function Find-Download($folder) {
  $named = Setting 'MAIN'
  $all = @(Get-ChildItem -LiteralPath $folder -Recurse -File)
  if ($named -and ($all | Where-Object Name -EQ (Split-Path $named -Leaf))) { return }
  # An installer often lies beside the unpacked app, so the top folder decides when it has anything to choose from.
  $top = @(Get-ChildItem -LiteralPath $folder -File)
  $files = if ($top | Where-Object Extension -In '.exe', '.msi') { $top } else { $all }
  if ($files | Where-Object Extension -In '.dll', '.asar') { return }
  $programs = @($files | Where-Object { $_.Extension -eq '.exe' -and $_.Name -notmatch '(?i)^unins' })
  $setups = @($programs | Where-Object { $_.BaseName -match $setup_name -or (Get-Kind $_) })
  # A program that is no installer is the app, and the other files belong to it.
  if ($programs | Where-Object { $_ -notin $setups -and $_.Name -notmatch $helper }) { return }
  $found = @($setups) + @($files | Where-Object Extension -In '.msi', '.zip', '.7z')
  $installers = @($found | Where-Object Extension -NotIn '.zip', '.7z')
  # The same app is often there as an installer and as an archive. The installer has more that can go wrong.
  if ($found.Count -gt 1 -and $installers.Count -eq 1) { Say "Note: only the installer is tested. Also there: $(($found | Where-Object FullName -NE $installers[0].FullName | Select-Object -First 5 | ForEach-Object Name) -join ', ')."; $found = $installers }
  if ($found.Count -gt 1) { Stop-Test "The folder holds several downloads: $(($found | Select-Object -First 5 | ForEach-Object Name) -join ', '). Set path to one of them, for example $((Resolve-Path -Relative -LiteralPath $found[0].FullName) -replace '\\', '/')." }
  $found
}

function Find-App($folder, $quiet) {
  $named = Setting 'MAIN'
  $all = @(Get-ChildItem -LiteralPath $folder -Filter *.exe -Recurse -File -ErrorAction Ignore)
  if ($named) { $all = @($all | Where-Object { $_.Name -eq $named -or $_.FullName -like "*\$($named -replace '/', '\')" }) } else { $all = @($all | Where-Object Name -notmatch $helper) }
  if (!$named) { $apps = @($all | Where-Object { $_.BaseName -notmatch $setup_name }); if ($apps) { $all = $apps } }
  if (!$all) { if ($quiet) { return }; Stop-Test "No app was found in $folder$(if ($named) { " with the name $named" })." }
  $depth = ($all | ForEach-Object { $_.FullName.Split('\').Count } | Measure-Object -Minimum).Minimum
  $top = @($all | Where-Object { $_.FullName.Split('\').Count -eq $depth })
  if ($top.Count -gt 1 -and !$named -and (Setting 'WINDOW') -ne 'false') { $windowed = @($top | Where-Object { Test-Windowed $_ }); if ($windowed.Count -eq 1) { $top = $windowed } }
  if ($top.Count -gt 1 -and !$named) {
    if ($quiet) { return ($top | Sort-Object Length -Descending)[0].FullName }
    Stop-Test "Several programs were found: $(($top | Select-Object -First 5 | ForEach-Object Name) -join ', '). Set main to the one to start."
  }
  $top[0].FullName
}

Add-Type -ReferencedAssemblies System.Runtime, System.Collections, System.Runtime.InteropServices, System.Threading.Thread @"
using System; using System.Collections.Generic; using System.Runtime.InteropServices; using System.Text;
public static class PortwrightWindows {
  delegate bool Each(IntPtr window, IntPtr data);
  [StructLayout(LayoutKind.Sequential)] struct Area { public int Left, Top, Right, Bottom; }
  [DllImport("user32.dll")] static extern bool EnumWindows(Each each, IntPtr data);
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr window);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr window, StringBuilder text, int size);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr window, StringBuilder text, int size);
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr window, out Area area);
  [DllImport("user32.dll")] static extern bool IsIconic(IntPtr window);
  [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr window, int kind);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr window, IntPtr target, uint flags);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr window);
  [DllImport("kernel32.dll")] public static extern uint SetErrorMode(uint mode);
  [DllImport("kernel32.dll")] static extern bool GetProcessInformation(IntPtr process, int kind, ushort[] data, uint size);
  public static int Machine(IntPtr process) { var data = new ushort[4]; return GetProcessInformation(process, 9, data, 8) ? data[0] : 0; }
  public static object[][] List(int[] processes) {
    var wanted = new HashSet<uint>(Array.ConvertAll(processes, item => (uint)item)); var found = new List<object[]>();
    EnumWindows((window, data) => {
      uint process; GetWindowThreadProcessId(window, out process);
      if (wanted.Contains(process) && IsWindowVisible(window)) {
        // A small part of the taskbar is all that is left of a minimized window.
        if (IsIconic(window)) { ShowWindow(window, 9); System.Threading.Thread.Sleep(1000); }
        Area area; GetWindowRect(window, out area); var title = new StringBuilder(300); GetWindowText(window, title, 300); var kind = new StringBuilder(100); GetClassName(window, kind, 100);
        if (area.Right - area.Left >= 50 && area.Bottom - area.Top >= 50) found.Add(new object[] { window, title.ToString(), area.Right - area.Left, area.Bottom - area.Top, kind.ToString(), (int)process });
      }
      return true; }, IntPtr.Zero);
    return found.ToArray();
  }
}
"@

function Get-Family($id) {
  $all = @(Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, CreationDate); $family = [Collections.Generic.HashSet[int]]::new(); $null = $family.Add($id)
  do { $size = $family.Count; foreach ($item in $all) { if ($item.CreationDate -ge $script:began -and $family.Contains([int]$item.ParentProcessId)) { $null = $family.Add([int]$item.ProcessId) } } } while ($family.Count -gt $size)
  # A launcher can leave before the app does.
  $folder = if ($script:app) { (Split-Path $script:app) + '\' }
  if ($folder) { foreach ($item in Get-Process -ErrorAction Ignore) { if ($item.Path -and $item.Path.StartsWith($folder, 'OrdinalIgnoreCase')) { $null = $family.Add($item.Id) } } }
  @($family | Where-Object { Get-Process -Id $_ -ErrorAction Ignore })
}

$machines = @{ 0xAA64 = 'Arm64'; 0x8664 = 'x64'; 0x014C = 'x86' }
function Get-Machine($id) { try { $machines[[PortwrightWindows]::Machine((Get-Process -Id $id).Handle)] } catch { } }

# The words in a message box, so that nobody has to read them from a picture.
function Read-Window($window) {
  try {
    Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
    $all = [Windows.Automation.AutomationElement]::FromHandle($window[0]).FindAll('Descendants', [Windows.Automation.Condition]::TrueCondition)
    $text = (@($all | Where-Object { $_.Current.ControlType.ProgrammaticName -in 'ControlType.Text', 'ControlType.Document', 'ControlType.Pane' } | ForEach-Object { $_.Current.Name }) | Where-Object { $_ -and $_ -notmatch '^&?(OK|Yes|No|Cancel|Close|Quit|Continue|Retry|Abort|Ignore)$' } | Select-Object -Unique) -join "`n"
    if ($text) { Add-Content (Join-Path $results 'messages.txt') "[$($window[1])]`n$text`n" }
    $text
  } catch { }
}
function Limit($text) { $line = "$text" -replace '\s+', ' '; if ($line.Length -gt 300) { $line.Substring(0, 300) + '...' } else { $line } }

function Save-Picture($width, $height, $draw, $name) {
  $picture = [Drawing.Bitmap]::new($width, $height); $canvas = [Drawing.Graphics]::FromImage($picture)
  try { & $draw $canvas $picture; $picture.Save((Join-Path $results $name)) } catch { Say "Note: no picture was saved. $($_.Exception.Message)" } finally { $canvas.Dispose(); $picture.Dispose() }
}

function Save-Pictures($windows) {
  Add-Type -AssemblyName System.Windows.Forms, System.Drawing
  $area = [Windows.Forms.Screen]::PrimaryScreen.Bounds
  Close-Setup
  if ($windows) { $null = [PortwrightWindows]::SetForegroundWindow($windows[0][0]); Start-Sleep 1 }
  Save-Picture $area.Width $area.Height { param($canvas, $picture) $canvas.CopyFromScreen(0, 0, 0, 0, $picture.Size) } 'screen.png'
  $number = 0
  foreach ($window in @($windows) | Select-Object -First 5) {
    Save-Picture $window[2] $window[3] { param($canvas) $target = $canvas.GetHdc(); $null = [PortwrightWindows]::PrintWindow($window[0], $target, 2); $canvas.ReleaseHdc($target) } "window-$((++$number)).png"
  }
}

function Invoke-Inspect {
  $python = 'python', 'python3' | Where-Object { Get-Command $_ -ErrorAction Ignore } | Where-Object { & $_ -c 'import sys; print(sys.version_info >= (3, 11))' | Select-String True -Quiet } | Select-Object -First 1
  if (!$python) { Stop-Test 'Python 3.11 or newer was not found. Add actions/setup-python before this step.' }
  $code = 'import sys; sys.path.insert(0, sys.argv.pop(1)); from portwright.cli import main; sys.exit(main())'
  $text = & $python -I -X utf8 -c $code (Split-Path $PSScriptRoot) inspect @args --expect (Setting 'EXPECT') --json 2>&1 | ForEach-Object { "$_" }
  if ($LASTEXITCODE) { Stop-Test "The app's files could not be checked. $("$($text | Select-Object -Last 1)" -replace '^portwright: ')" }
  $text | ConvertFrom-Json
}

function Test-Files($app) {
  $found = Invoke-Inspect (Split-Path $app) --main (Split-Path $app -Leaf)
  $needed = @($found.files | Where-Object code -EQ 'required-mismatch')
  @($found.result, $found.next, '') + @($found.files | Where-Object code -NotIn 'match', 'other-architecture', 'windows-copy' | ForEach-Object { "$($_.arch)  $($_.role)  $($_.code)  $($_.path)" }) | Set-Content (Join-Path $results 'files.txt')
  # The app may never load the other files, and this test shows whether it starts without them.
  if ($needed) { $script:mismatch = $true; $script:problems.Add("$($found.result). See files.txt for the list.") }
  else { Say "Files: $($found.result)$(if ($found.unexplained) { '. That is no problem if the app never loads them; see files.txt' })." }
}

function Invoke-Script($app, $id) {
  $file = Join-Path $env:RUNNER_TEMP "portwright-$([guid]::NewGuid().ToString('N')).ps1"
  "`$ErrorActionPreference = 'Stop'`n$(Setting 'SCRIPT')" | Set-Content $file
  $env:APP_PATH = $app; $env:APP_PROCESS_ID = $id; $env:RESULTS = $results
  pwsh -NoProfile -NonInteractive -File $file | Out-Host
  if ($LASTEXITCODE) { $script:problems.Add("Your script stopped with exit code $LASTEXITCODE.") } else { Say 'Script: your commands finished.' }
}

# An Arm64EC app can report either kind, so it is not judged by its process.
$wrong = @{ arm64 = 'x64', 'x86'; x64 = 'Arm64', 'x86'; x86 = 'Arm64', 'x64' }

function Start-App($app) {
  Close-Setup
  try { (New-Object -ComObject Shell.Application).MinimizeAll(); Start-Sleep 3 } catch { }
  $start = [Diagnostics.ProcessStartInfo]::new($app, (Setting 'ARGUMENTS'))
  $start.WorkingDirectory = Split-Path $app
  # Started through the Windows shell, the app would not get the error setting below.
  $start.UseShellExecute = $false
  $wanted = (Setting 'WINDOW') -ne 'false'
  if (!$wanted) { $start.RedirectStandardOutput = $start.RedirectStandardError = $true }
  $script:began = Get-Date
  # Without this, Windows shows a box about a missing DLL and waits.
  $null = [PortwrightWindows]::SetErrorMode(3)
  try { $process = [Diagnostics.Process]::Start($start) } catch { Stop-Test "Windows could not start $(Split-Path $app -Leaf): $($_.Exception.Message)" }
  if (!$wanted) { $texts = $process.StandardOutput.ReadToEndAsync(), $process.StandardError.ReadToEndAsync() }
  $null = $process.Handle
  $machine = $machines[[PortwrightWindows]::Machine($process.Handle)]
  $end = (Get-Date).AddSeconds([Math]::Clamp([int](Setting 'SECONDS'), 5, 600))
  # The first start on a new machine can be slow, so an app without a window gets another minute.
  $last = $end.AddSeconds($(if ($wanted) { 60 } else { 0 }))
  do {
    Start-Sleep 1
    $family = @(Get-Family $process.Id)
    # A launcher can open the app and leave while the list is made, so look once more.
    if (!$family -and $process.HasExited -and !($family = @(Get-Family $process.Id))) { break }
    $now = Get-Date
    $windows = @(if ($wanted -and $now -ge $end) { [PortwrightWindows]::List([int[]]$family) })
  } while ($now -lt $end -or (!$windows -and $now -lt $last))
  if (!$wanted) { foreach ($number in 0, 1) { if ($texts[$number].Wait(1000)) { $texts[$number].Result | Set-Content (Join-Path $results ('output.txt', 'errors.txt')[$number]) } } }
  if ($wanted) { Save-Pictures $windows }
  $crashes = @(Get-WinEvent -FilterHashtable @{ LogName = 'Application'; Id = 1000, 1026; StartTime = $began } -ErrorAction Ignore | Where-Object { $_.Message -match [regex]::Escape((Split-Path $app -Leaf)) })
  if ($crashes) { $crashes | Select-Object -First 3 | ForEach-Object Message | Set-Content (Join-Path $results 'crash.txt') }
  $name = Split-Path $app -Leaf
  if (!$family) {
    $code = '{0} (0x{0:X8})' -f $process.ExitCode
    if (!$wanted -and $process.ExitCode -eq 0) { Say "Started: $name finished with exit code 0." }
    else {
      $why = if ($process.ExitCode -eq -1073741515) { ' A DLL that it needs is missing.' } elseif ($process.ExitCode -eq -1073741701) { ' It needs a DLL, but found one for another processor.' } elseif ($wanted -and $process.ExitCode -eq 0) { ' If it is a command-line app, set window to false.' }
      if ($script:portable -and !$why) { $why = try { " $((Invoke-Inspect $app).summary | Where-Object { $_ -match 'leaves? out the app' } | Select-Object -First 1)".TrimEnd() } catch { } }
      $script:problems.Add("$name closed by itself with exit code $code.$why")
    }
  } else {
    Say "Started: $name is still running after $([int]((Get-Date) - $began).TotalSeconds) seconds$(if ($machine -and !$script:portable) { ", and its process is $machine" })."
    $main = $windows | Where-Object { $_[4] -ne '#32770' } | Sort-Object { $_[2] * $_[3] } -Descending | Select-Object -First 1
    foreach ($window in $windows | Select-Object -First 5) {
      $owner = try { Split-Path (Get-Process -Id $window[5]).Path -Leaf } catch { 'an unknown program' }; $kind = Get-Machine $window[5]
      Say "Window: '$($window[1])', $($window[2]) x $($window[3]), from $owner$(if ($kind) { " ($kind)" })"
      # The program on the disk can be a launcher. This is the one that people use.
      if (!$script:mismatch -and $main -and $window[0] -eq $main[0] -and $kind -and $wrong[(Setting 'EXPECT')] -contains $kind) { $script:problems.Add("The window belongs to $owner, which runs as $kind and not as $(Setting 'EXPECT').") }
      if ($window[4] -eq '#32770') {
        $text = Read-Window $window
        if ($text) { Say "Message: $(Limit $text)" }
        if ("$($window[1])" -match '(?i)error|exception|failed|unhandled' -or $text -match '(?i)(uncaught|unhandled) exception|fatal error|failed to (load|start|open|create|initiali[sz]e)|cannot find|unable to start|0xc0000|not a valid win32') { $script:problems.Add("$name shows an error message$(if ($text) { ": $(Limit $text)" } else { '. See the pictures' }).") }
      }
    }
    if ($wanted -and !$windows) { $script:problems.Add("$name is running, but shows no window. Set window to false if that is right.") }
    if (!$script:mismatch -and !$wanted -and !$script:portable -and $machine -and $wrong[(Setting 'EXPECT')] -contains $machine) { $script:problems.Add("$name runs as $machine and not as $(Setting 'EXPECT').") }
    if ($script:portable) {
      $inner = Get-Unpacked $process.Id (@(Get-Owners $windows) + $family)
      if ($inner) { Say "Unpacked: $(Split-Path $inner -Leaf)"; Test-Files $inner } else { $script:problems.Add("$name is running, but the app that it unpacks was not found.") }
    }
    if ($crashes) { $script:problems.Add("Windows recorded a crash of $name. See crash.txt.") }
    if (Setting 'SCRIPT') { Invoke-Script $app $process.Id }
    Stop-Process -Id @(Get-Family $process.Id) -Force -ErrorAction Ignore
  }
}

$app = $null; $portable = $mismatch = $false; $report = [Collections.Generic.List[string]]::new(); $problems = [Collections.Generic.List[string]]::new()
$results = Join-Path $(if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { $env:TEMP }) "portwright-smoke-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
$null = New-Item -ItemType Directory $results
Output 'results' $results
# Text that the installer or the app prints must not be read as commands for GitHub either.
$token = [guid]::NewGuid().ToString('N')
Write-Host "::stop-commands::$token"
try {
  if ($env:GITHUB_ACTIONS -ne 'true' -and $env:PORTWRIGHT_RUN_HERE -ne 'true') { Stop-Test 'This installs and starts an app. Run it on a GitHub Actions machine, or set PORTWRIGHT_RUN_HERE to true if this PC is only for tests.' }
  $expect = Setting 'EXPECT'
  if ($expect -like 'arm64*' -and [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'Arm64') { Stop-Test 'This machine cannot run Arm64 apps. Use runs-on: windows-11-arm for this job.' }
  $path = Setting 'PATH'
  if (!$path) { Stop-Test 'Set path to the app you built.' }
  $found = @(if (Test-Path -LiteralPath $path) { Get-Item -LiteralPath $path } else { Get-Item $path -ErrorAction Ignore })
  if ($found.Count -ne 1) { Stop-Test "Expected one file or folder at '$path', and found $($found.Count). Check the path, and that the build ran first." }
  $target = $found[0]
  Say "Testing: $($target.Name)"
  for ($layer = 0; $layer -lt 3; $layer++) {
    if ($target.Extension -in '.zip', '.7z' -and !$target.PSIsContainer) { $target = Expand-Download $target }
    if (!$target.PSIsContainer -or !($inside = Find-Download $target.FullName)) { break }
    $target = $inside; Say "Found inside: $($target.Name)"
  }
  $kind = if (!$target.PSIsContainer) { Get-Kind $target }
  $app = if ($target.PSIsContainer) { Find-App $target.FullName }
  elseif ($kind -eq 'nsis' -and !(Setting 'INSTALL_ARGUMENTS') -and $target.Name -match '(?i)portable' -and $target.Name -notmatch '(?i)\.paf\.') { $portable = $true; $target.FullName }
  elseif ($kind -or (Setting 'INSTALL_ARGUMENTS') -or $target.BaseName -match $setup_name) { Install-App $target $kind }
  elseif ($target.Extension -eq '.exe') { $target.FullName }
  else { Stop-Test 'Pass an installer (EXE or MSI), a ZIP or 7z file, an app folder or one EXE.' }
  Say "App: $app"
  Output 'app' $app
  if (!$portable) { Test-Files $app }
  Start-App $app
} catch { $problems.Add($_.Exception.Message) }
Write-Host "`n::${token}::"

$passed = $problems.Count -eq 0
foreach ($problem in $problems) { $report.Add("Problem: $problem"); $text = $problem -replace '%', '%25' -replace '\r', '%0D' -replace '\n', '%0A'; Write-Host "::error title=Portwright::$text" }
if ($passed) { Say 'Passed. This shows that the app installs and starts. Test its main features too.' }
$report | Set-Content (Join-Path $results 'report.txt')
if ($env:GITHUB_STEP_SUMMARY) {
  $lines = $report | ForEach-Object { '- ' + ([Net.WebUtility]::HtmlEncode($_) -replace '([`|*_\[\]~!\\])', '\$1') }
  @("## Install and start test: $(if ($passed) { 'passed' } else { 'failed' })", '', $lines, '') | Add-Content $env:GITHUB_STEP_SUMMARY
}
Output 'passed' "$passed".ToLower()
exit [int]!$passed
