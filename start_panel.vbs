' Steam Family Panel - silent start + open browser (ASCII only)
Option Explicit
Dim fso, ws, root, py
Set fso = CreateObject("Scripting.FileSystemObject")
Set ws = CreateObject("WScript.Shell")

root = fso.GetParentFolderName(WScript.ScriptFullName)
py = "E:\dsh-home\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"

ws.CurrentDirectory = root
' run.py checks port 8000 first: if already running, it just returns
ws.Run """" & py & """ """ & root & "\run.py"" --no-browser --port 8000", 0, False
WScript.Sleep 1500
ws.Run "http://127.0.0.1:8000", 1, False
