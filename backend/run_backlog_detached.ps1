& "C:\Users\Administrator\Desktop\news-story\deploy\windows\load-env.ps1"
Set-Location "C:\Users\Administrator\Desktop\news-story\backend"
& ".\.venv\Scripts\python.exe" process_backlog_run.py *> "C:\Users\Administrator\Desktop\news-story\backend\backlog_progress.log"
