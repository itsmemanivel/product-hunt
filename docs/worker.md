powershell.exe -ExecutionPolicy Bypass -File .\worker\install-worker.ps1


Start-ScheduledTask -TaskName 'ProductHuntResearchWorker'
Start-ScheduledTask -TaskName 'ProductHuntResearchTray'

Stop-ScheduledTask -TaskName ProductHuntResearchWorker -ErrorAction SilentlyContinue; 

Stop-ScheduledTask -TaskName ProductHuntResearchWorker -ErrorAction SilentlyContinue; schtasks.exe /End /TN ProductHuntResearchWorker 2>$null | Out-Null; Start-Sleep -Seconds 1; Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and (($_.CommandLine -like '"'*run-worker-hidden*') -or ("'$_.CommandLine -like '"'*-m worker.worker_entry*')) } | ForEach-Object { Stop-Process -Id "'$_.ProcessId -Force -ErrorAction SilentlyContinue }



Get-ScheduledTask -TaskName ProductHuntResearchWorker

(Get-ScheduledTask -TaskName ProductHuntResearchWorker).Actions