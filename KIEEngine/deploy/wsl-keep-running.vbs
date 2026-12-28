' Start WSL (and its systemd services) at logon and keep it running.
CreateObject("WScript.Shell").Run "wsl.exe -d Ubuntu --exec sleep infinity", 0, False
