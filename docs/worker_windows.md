# Windows worker operations

The Windows worker runs Ollama jobs, creates the final comparison job, and sends reports to Discord. It is installed as a hidden Windows Scheduled Task, so no terminal window should remain open during normal operation.

Run PowerShell commands from the repository root:

```powershell
cd C:\Users\Admin\LLM_projects\product-hunt
```

## Install or repair the scheduled tasks

Run PowerShell **as Administrator**. This registers:

- `ProductHuntResearchWorker`: background queue worker
- `ProductHuntResearchTray`: tray icon and progress window

```powershell
powershell.exe -ExecutionPolicy Bypass -File .\worker\install-worker.ps1
```

Expected output includes:

```text
Installed ProductHuntResearchWorker
Installed ProductHuntResearchTray
```

If you receive `Access is denied`, reopen PowerShell with **Run as administrator**.

## Start the worker and tray

Start both tasks after installation or after manually stopping them:

```powershell
Start-ScheduledTask -TaskName 'ProductHuntResearchWorker'
Start-ScheduledTask -TaskName 'ProductHuntResearchTray'
```

The worker normally waits for pending jobs. It may appear idle when no job is available.

## Check task status

```powershell
Get-ScheduledTask -TaskName ProductHuntResearchWorker,ProductHuntResearchTray |
  Select-Object TaskName,State
```

Interpretation:

- `Running`: the task process is active.
- `Ready`: the task is installed but currently not executing.
- `Disabled`: enable or reinstall the task.

Check the exact executable and arguments:

```powershell
(Get-ScheduledTask -TaskName ProductHuntResearchWorker).Actions
(Get-ScheduledTask -TaskName ProductHuntResearchTray).Actions
```

The worker should use `pythonw.exe` or the hidden worker entrypoint. It should not launch a visible PowerShell window.

## Stop the worker cleanly

Use this first. It allows the process to finish its current safe shutdown path:

```powershell
Stop-ScheduledTask -TaskName ProductHuntResearchWorker -ErrorAction SilentlyContinue
```

Stop the tray separately:

```powershell
Stop-ScheduledTask -TaskName ProductHuntResearchTray -ErrorAction SilentlyContinue
```

## Force-stop a stuck worker

Use this only when the scheduled task remains running or a visible/flashing terminal keeps appearing:

```powershell
Stop-ScheduledTask -TaskName ProductHuntResearchWorker -ErrorAction SilentlyContinue
schtasks.exe /End /TN ProductHuntResearchWorker 2>$null | Out-Null
Start-Sleep -Seconds 1

Get-CimInstance Win32_Process |
  Where-Object {
    $_.CommandLine -and (
      $_.CommandLine -like '*run-worker-hidden*' -or
      $_.CommandLine -like '*-m worker.worker_entry*'
    )
  } |
  ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
  }
```

Verify that no worker process remains:

```powershell
Get-CimInstance Win32_Process |
  Where-Object {
    $_.CommandLine -and (
      $_.CommandLine -like '*product-hunt*worker*' -or
      $_.CommandLine -like '*run-worker-hidden*'
    )
  } |
  Select-Object ProcessId,Name,CommandLine
```

## Run one job manually

Use this for debugging only. It does not install a scheduled task:

```powershell
$env:WORKER_ONCE = 'true'
try {
  & .\.venv310\Scripts\python.exe -u -m worker.windows_worker
}
finally {
  Remove-Item Env:WORKER_ONCE -ErrorAction SilentlyContinue
}
```

Do not use this command while the scheduled worker is already running, because both processes could compete for the same queue.

## Check per-job logs

Worker logs are stored separately from job logs:

```powershell
Get-Content .\logs\worker.log -Tail 100
Get-ChildItem .\logs\jobs |
  Sort-Object LastWriteTime -Descending |
  Select-Object -First 10
```

Read the newest job log:

```powershell
$jobLog = Get-ChildItem .\logs\jobs |
  Sort-Object LastWriteTime -Descending |
  Select-Object -First 1
Get-Content $jobLog.FullName -Tail 200
```

The job log contains the actual exception and run ID. The general worker log contains lifecycle and queue messages.

## Check Ollama

Confirm that Ollama is available before diagnosing the worker:

```powershell
ollama ps
Invoke-RestMethod http://127.0.0.1:11434/api/tags
ollama run qwen2.5:7b 'Reply with only: OK'
```

If Ollama is not running, start the Ollama application or service. The worker cannot complete Ollama jobs without it.

## Check queue status in Supabase

Run this in the Supabase SQL Editor:

```sql
select
  job_id,
  engine,
  status,
  attempt_count,
  claimed_by,
  error,
  report_object_key,
  updated_at
from jobs
order by updated_at desc
limit 20;
```

A normal dual-engine run eventually shows:

```text
ollama      completed
codex       completed
comparison  completed
```

A failed job remains visible with `status = 'failed'` and its explanation in `error`.

## Check the tray app

The tray icon is started by:

```powershell
Start-ScheduledTask -TaskName 'ProductHuntResearchTray'
```

Click the tray icon to open progress. It reports the current job only; when no job is active, it should show an idle state. It does not perform the queue work itself.

## Reinstall after code changes

After pulling new worker code, stop the old tasks, then reinstall as Administrator:

```powershell
Stop-ScheduledTask -TaskName ProductHuntResearchWorker -ErrorAction SilentlyContinue
Stop-ScheduledTask -TaskName ProductHuntResearchTray -ErrorAction SilentlyContinue
powershell.exe -ExecutionPolicy Bypass -File .\worker\install-worker.ps1
Start-ScheduledTask -TaskName ProductHuntResearchWorker
Start-ScheduledTask -TaskName ProductHuntResearchTray

Get-ScheduledTask -TaskName ProductHuntResearchWorker,ProductHuntResearchTray
Get-Content .\logs\worker.log -Tail 50
Get-ChildItem .\logs\jobs | Sort-Object LastWriteTime -Descending | Select-Object -First 5
```

Do not run the worker from an interactive terminal for normal use. The scheduled task is intended to start it at logon, startup, and resume from sleep.
