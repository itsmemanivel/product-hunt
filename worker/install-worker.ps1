param(
  [string]$ProjectRoot = (Resolve-Path "$PSScriptRoot\.."),
  [string]$TaskName = "ProductHuntResearchWorker",
  [string]$TrayTaskName = "ProductHuntResearchTray"
)

$python = Join-Path $ProjectRoot ".venv310\Scripts\python.exe"
$alternatePython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python) -and (Test-Path $alternatePython)) { $python = $alternatePython }
if (-not (Test-Path $python)) { throw "Python environment not found. Expected .venv or .venv310 under $ProjectRoot" }

$pythonw = Join-Path (Split-Path $python -Parent) "pythonw.exe"
if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found under $ProjectRoot" }

$escapedProjectRoot = [System.Security.SecurityElement]::Escape($ProjectRoot)
$escapedPythonw = [System.Security.SecurityElement]::Escape($pythonw)
$workerArguments = '-m worker.worker_entry'
$escapedWorkerArguments = [System.Security.SecurityElement]::Escape($workerArguments)
$eventSubscription = @"
<QueryList>
  <Query Id="0" Path="System">
    <Select Path="System">*[System[Provider[@Name='Microsoft-Windows-Power-Troubleshooter'] and EventID=1]]</Select>
  </Query>
</QueryList>
"@
$taskXml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task" version="1.4">
  <RegistrationInfo><Description>Runs the Product Hunt worker after startup, logon, and resume from sleep.</Description></RegistrationInfo>
  <Triggers>
    <BootTrigger><Enabled>true</Enabled></BootTrigger>
    <LogonTrigger><Enabled>true</Enabled></LogonTrigger>
    <EventTrigger><Enabled>true</Enabled><Subscription><![CDATA[$eventSubscription]]></Subscription></EventTrigger>
  </Triggers>
  <Principals><Principal id="Author"><UserId>$env:USERDOMAIN\$env:USERNAME</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <StartWhenAvailable>true</StartWhenAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <RestartOnFailure><Interval>PT1M</Interval><Count>3</Count></RestartOnFailure>
  </Settings>
  <Actions Context="Author"><Exec><Command>$escapedPythonw</Command><Arguments>$escapedWorkerArguments</Arguments><WorkingDirectory>$escapedProjectRoot</WorkingDirectory></Exec></Actions>
</Task>
"@
$xmlPath = Join-Path $env:TEMP "product-hunt-worker-task.xml"
$taskXml | Set-Content -LiteralPath $xmlPath -Encoding Unicode
try {
  & schtasks.exe /Create /TN $TaskName /XML $xmlPath /F | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "schtasks failed with exit code $LASTEXITCODE" }
} finally {
  Remove-Item -LiteralPath $xmlPath -Force -ErrorAction SilentlyContinue
}

if (Test-Path $pythonw) {
  $trayXml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task" version="1.4">
  <RegistrationInfo><Description>Product Hunt worker progress tray icon.</Description></RegistrationInfo>
  <Triggers><BootTrigger><Enabled>true</Enabled></BootTrigger><LogonTrigger><Enabled>true</Enabled></LogonTrigger><EventTrigger><Enabled>true</Enabled><Subscription><![CDATA[$eventSubscription]]></Subscription></EventTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>$env:USERDOMAIN\$env:USERNAME</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings><Hidden>true</Hidden><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><ExecutionTimeLimit>PT0S</ExecutionTimeLimit><AllowStartOnDemand>true</AllowStartOnDemand><StartWhenAvailable>true</StartWhenAvailable><RestartOnFailure><Interval>PT1M</Interval><Count>3</Count></RestartOnFailure></Settings>
  <Actions Context="Author"><Exec><Command>$escapedPythonw</Command><Arguments>-m worker.tray_app</Arguments><WorkingDirectory>$escapedProjectRoot</WorkingDirectory></Exec></Actions>
</Task>
"@
  $trayXmlPath = Join-Path $env:TEMP "product-hunt-worker-tray-task.xml"
  $trayXml | Set-Content -LiteralPath $trayXmlPath -Encoding Unicode
  try {
    & schtasks.exe /Create /TN $TrayTaskName /XML $trayXmlPath /F | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "tray schtasks failed with exit code $LASTEXITCODE" }
  } finally {
    Remove-Item -LiteralPath $trayXmlPath -Force -ErrorAction SilentlyContinue
  }
  Write-Host "Installed $TrayTaskName tray icon for logon."
} else {
  Write-Warning "pythonw.exe not found; tray icon task was not installed."
}
Write-Host "Installed $TaskName for startup, logon, and resume from sleep/hibernate."
Write-Host "Start it now with: Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "Start tray now with: Start-ScheduledTask -TaskName '$TrayTaskName'"
