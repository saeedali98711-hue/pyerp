Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = base

Function Ping()
  On Error Resume Next
  Set http = CreateObject("MSXML2.XMLHTTP")
  http.Open "GET", "http://127.0.0.1:8069/api/ping", False
  http.send
  If Err.Number = 0 Then
    If http.Status = 200 Then Ping = True Else Ping = False
  Else
    Ping = False
  End If
  On Error Goto 0
End Function

' 1) start PostgreSQL + server if not already up
If Not Ping() Then
  sh.Run "wscript.exe """ & base & "\run-hidden.vbs""", 0, False
  For i = 1 To 40
    WScript.Sleep 1000
    If Ping() Then Exit For
  Next
End If

' 2) fixed public URL via Tailscale Funnel (tailscaled serves it automatically at boot)
url = "https://pyerp.tailbaa071.ts.net"
On Error Resume Next
Set o = fso.CreateTextFile(base & "\server_url.txt", True)
o.WriteLine url
o.Close
On Error Goto 0

sh.Run "rundll32 url.dll,FileProtocolHandler http://127.0.0.1:8069/?v=47&t=" & Timer, 1, False