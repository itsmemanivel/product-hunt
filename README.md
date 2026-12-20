# Product Hunt Research Orchestrator

Local-first, evidence-first opportunity research using LangGraph and an Ollama-compatible model.

## Current architecture

- Cloud collectors fetch source data and write `SourceDocument` JSON records.
- A Windows worker polls the local job store and sends heartbeats.
- LangGraph runs extraction, clustering, scoring, adversarial rejection, and publishing.
- Ollama runs the local LLM on the PC; configure `OLLAMA_MODEL` in `.env`.
- The Windows worker starts Ollama when the PC boots/logs in and waits for its local API before claiming LLM jobs.
- Ollama is configured for one loaded model and one parallel request by default; it uses available GPU memory first and falls back to system memory/CPU as needed.
- `OLLAMA_KEEP_ALIVE=-1` keeps the selected model loaded for the dedicated local worker. Ollama uses GPU offload automatically; it does not reserve or artificially fill all available VRAM.
- The first storage adapter is SQLite plus local JSON artifacts. `cloud/schema.sql` and `cloud/README.md` define the PostgreSQL/object-storage deployment contracts.

## Setup

```powershell
# Use the isolated environment created for this repository.
& .\.venv310\Scripts\python.exe -m pip install -e .
Copy-Item .env.example .env
```

Start Ollama and confirm the model is available, for example:

```powershell
ollama serve
ollama run gemma3:12b
```

Run a batch:

```powershell
$env:PYTHONPATH = "src"
& .\.venv310\Scripts\python.exe -m product_hunt.cli run examples/sample_batch.json
```

Install the Windows worker task from an **elevated PowerShell** when ready:

```powershell
.\worker\install-worker.ps1
Start-ScheduledTask -TaskName ProductHuntResearchWorker
```

The task starts at boot and logon, and also listens for Windows Power-Troubleshooter
Event ID 1, which is emitted when the PC resumes from sleep or hibernate. The
worker then claims pending jobs from `data/workflow.sqlite3`; already-running
instances are ignored.

See `collectors/README.md` for the cloud collector contract.
See `cloud/README.md` for PostgreSQL, object storage, and heartbeat API guidance.
