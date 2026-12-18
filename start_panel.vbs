' Steam Family Panel - silent start + open browser (ASCII only, portable python detection)
Option Explicit
Dim fso, ws, root, py, ex, line
Set fso = CreateObject("Scripting.FileSystemObject")
Set ws = CreateObject("WScript.Shell")

root = fso.GetParentFolderName(WScript.ScriptFullName)
py = ""

If fso.FileExists(root & "\.venv\Scripts\python.exe") Then
  py = root & "\.venv\Scripts\python.exe"
ElseIf fso.FileExists(root & "\python.exe") Then
  py = root & "\python.exe"
Else
  On Error Resume Next
  Set ex = ws.Exec("where python")
  Do While Not ex.StdOut.AtEndOfStream
    line = Trim(ex.StdOut.ReadLine)
    If Len(line) > 0 Then
      py = line
      Exit Do
    End If
  Loop
  On Error GoTo 0
End If

If Len(py) = 0 Then
  MsgBox "Python not found. Install Python 3.10+ or create .venv in this folder.", vbExclamation
  WScript.Quit 1
End If

ws.CurrentDirectory = root
' run.py checks port 8000 first: if already running, it just returns
ws.Run """" & py & """ """ & root & "\run.py"" --no-browser --port 8000", 0, False
WScript.Sleep 1500
ws.Run "http://127.0.0.1:8000", 1, False
