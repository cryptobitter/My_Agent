Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "C:\Users\2k24c\OneDrive\Desktop\projects\Agent\my-agent"
WshShell.Run """C:\Users\2k24c\OneDrive\Desktop\projects\Agent\my-agent\.venv\Scripts\pythonw.exe"" ""C:\Users\2k24c\OneDrive\Desktop\projects\Agent\my-agent\bot.py""", 0, False
