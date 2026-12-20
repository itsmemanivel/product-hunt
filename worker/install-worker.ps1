param(
  [string]$ProjectRoot = (Resolve-Path "$PSScriptRoot\.."),
  [string]$TaskName = "ProductHuntResearchWorker"
)

$python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$alternatePython = Join-Path $ProjectRoot ".venv310\Scripts\python.exe"
if (-not (Test-Path $python) -and (Test-Path $alternatePython)) { $python = $alternatePython }
if (-not (Test-Path $python)) { throw "Python environment not found. Expected .venv or .venv310 under $ProjectRoot" }

$escapedProjectRoot = [System.Security.SecurityElement]::Escape($ProjectRoot)
$escapedPython = [System.Security.SecurityElement]::Escape($python)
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
    <StartWhenAvailable>true</StartWhenAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <RestartOnFailure><Interval>PT1M</Interval><Count>3</Count></RestartOnFailure>
  </Settings>
  <Actions Context="Author"><Exec><Command>$escapedPython</Command><Arguments>-m worker.windows_worker</Arguments><WorkingDirectory>$escapedProjectRoot</WorkingDirectory></Exec></Actions>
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
Write-Host "Installed $TaskName for startup, logon, and resume from sleep/hibernate."
Write-Host "Start it now with: Start-ScheduledTask -TaskName '$TaskName'"
