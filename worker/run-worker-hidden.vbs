Option Explicit

Dim fso, shell, projectRoot, python, command
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

projectRoot = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
python = projectRoot & "\.venv310\Scripts\pythonw.exe"
If Not fso.FileExists(python) Then python = projectRoot & "\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(python) Then WScript.Quit 2

shell.CurrentDirectory = projectRoot
command = """" & python & """ -u -m worker.worker_entry"
shell.Run command, 0, True
