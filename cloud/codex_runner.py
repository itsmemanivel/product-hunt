"""Run only as the unprivileged CLI account. No database, R2 or dotenv imports."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def invoke(request: dict) -> dict:
    home = Path.home()
    env = {"HOME": str(home), "PATH": f"{home}/.local/bin:/usr/local/bin:/usr/bin:/bin",
           "LANG": "C.UTF-8", "CODEX_HOME": str(home / ".codex")}
    codex = shutil.which("codex", path=env["PATH"])
    if not codex:
        raise RuntimeError("Codex executable not found")
    with tempfile.TemporaryDirectory() as clean:
        def call(args, **kwargs):
            return subprocess.run([codex, *args], cwd=clean, env=env, capture_output=True,
                                  text=True, encoding="utf-8", **kwargs)

        login = call(["login", "status"], timeout=15)
        if login.returncode or "logged in using chatgpt" not in (login.stdout + login.stderr).lower():
            raise RuntimeError("ChatGPT login required")
        schema = Path(clean) / "output.schema.json"
        schema.write_text(json.dumps(request["schema"]), encoding="utf-8")
        result = call([
            "exec", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config",
            "--sandbox", "read-only", "--json", "-c", 'approval_policy="never"',
            "-c", "features.shell_tool=false", "-c", 'web_search="disabled"',
            "--model", request["model"], "--output-schema", str(schema), "-",
        ], input=request["prompt"], timeout=600)
        if result.returncode:
            failure = (result.stdout + result.stderr).lower()
            if any(term in failure for term in ("usage limit", "rate limit", "rate_limit", "usage_limit", "quota", "429 too many")):
                return {"error": "quota"}
            return {"error": "cli"}
        text, tokens = None, 0
        for line in result.stdout.splitlines():
            event = json.loads(line)
            if event["type"] == "turn.completed":
                usage = event["usage"]
                tokens += usage["input_tokens"] + usage["output_tokens"]
            if event["type"] == "item.completed" and event["item"]["type"] == "agent_message":
                text = event["item"]["text"]
        if not text:
            raise ValueError("No final message")
        return {"data": json.loads(text), "tokens": tokens}


if __name__ == "__main__":
    try:
        response = invoke(json.load(sys.stdin))
    except Exception as exc:
        response = {"error": type(exc).__name__}
    print(json.dumps(response))
