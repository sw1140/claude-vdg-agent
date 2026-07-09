' start_web_bg.vbs
' ─────────────────────────────────────────────────────────────
' Windows background launcher for VDG Agent Streamlit Web UI.
' Double-click this file to start the server invisibly.
' The browser will open automatically at http://localhost:8501
'
' Requires:
'   - Python venv at <project root>\.venv\
'   - streamlit installed inside the venv (pip install streamlit)
'   - Run from the project root directory (same folder as app.py)
'
' Log file: <project root>\vdg_web.log
' To stop the server: open Task Manager → find "streamlit.exe" → End task
' ─────────────────────────────────────────────────────────────

Option Explicit

Dim oShell, oFSO
Dim sRoot, sStreamlit, sApp, sLog, sCmd

Set oShell = CreateObject("WScript.Shell")
Set oFSO   = CreateObject("Scripting.FileSystemObject")

' Resolve the directory containing this script as the project root
sRoot     = oFSO.GetParentFolderName(WScript.ScriptFullName)
sStreamlit = sRoot & "\.venv\Scripts\streamlit.exe"
sApp      = sRoot & "\app.py"
sLog      = sRoot & "\vdg_web.log"

' Validate that key files exist
If Not oFSO.FileExists(sStreamlit) Then
    MsgBox "streamlit.exe not found at:" & vbCrLf & sStreamlit & vbCrLf & vbCrLf & _
           "Please run:  .venv\Scripts\pip install streamlit", _
           vbCritical, "VDG Agent — 실행 오류"
    WScript.Quit 1
End If

If Not oFSO.FileExists(sApp) Then
    MsgBox "app.py not found at:" & vbCrLf & sApp, vbCritical, "VDG Agent — 실행 오류"
    WScript.Quit 1
End If

' Build the hidden command
' Window style 0 = invisible, bWaitOnReturn = False (non-blocking)
sCmd = "cmd /c """ & sStreamlit & """ run """ & sApp & """ " & _
       "--server.port 8501 --server.headless true " & _
       "--browser.gatherUsageStats false " & _
       "> """ & sLog & """ 2>&1"

oShell.Run sCmd, 0, False

' Brief wait then open browser
WScript.Sleep 3000
oShell.Run "http://localhost:8501", 1, False

MsgBox "VDG Agent Web UI 가 백그라운드에서 시작됐습니다." & vbCrLf & vbCrLf & _
       "브라우저 주소: http://localhost:8501" & vbCrLf & _
       "로그 파일:    " & sLog & vbCrLf & vbCrLf & _
       "종료하려면 작업 관리자에서 streamlit.exe를 종료하세요.", _
       vbInformation, "VDG Agent — 실행 중"
