' PyERP hidden launcher: starts the server with no visible CMD windows,
' then opens the app in the default browser.
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "C:\Users\saeed\AppData\Roaming\Kilo Desktop\chats\session-nEItIa\pyERP"
' 0 = hidden window, False = do not wait
sh.Run "cmd /c start-server.bat", 0, False
' give the server + database time to start, then open the browser
WScript.Sleep 5000
sh.Run "http://localhost:8069", 1, False