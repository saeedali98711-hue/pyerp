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

' 2) start the internet tunnel if cloudflared is not running
Set exec = sh.Exec("tasklist /FI ""IMAGENAME eq cloudflared.exe"" /NH")
list = exec.StdOut.ReadAll
If InStr(list, "cloudflared") = 0 Then
  sh.Run "cmd /c """"" & base & "\cloudflared\cloudflared.exe"" tunnel --url http://localhost:8069 --no-autoupdate > """ & base & "\tunnel.err"" 2>&1""", 0, False
End If

' 3) read the public URL (for reference) and open the app locally
url = ""
For i = 1 To 20
  WScript.Sleep 1500
  If fso.FileExists(base & "\tunnel.err") Then
    Set f = fso.OpenTextFile(base & "\tunnel.err")
    Do Until f.AtEndOfStream
      line = f.ReadLine
      If InStr(line, ".trycloudflare.com") > 0 Then
        p = InStr(line, "https://")
        If p > 0 Then
          q = InStr(p, line, ".trycloudflare.com") + Len(".trycloudflare.com")
          url = Mid(line, p, q - p)
        End If
      End If
    Loop
    f.Close
    If url <> "" Then Exit For
  End If
Next

If url <> "" Then
  On Error Resume Next
  Set o = fso.CreateTextFile(base & "\server_url.txt", True)
  o.WriteLine url
  o.Close
  On Error Goto 0
End If

sh.Run "rundll32 url.dll,FileProtocolHandler http://127.0.0.1:8069/?v=47&t=" & Timer, 1, False