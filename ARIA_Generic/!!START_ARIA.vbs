' ARIA silent launcher. Finds its own folder and a Python that has ARIA's packages. No fixed paths.
Option Explicit
Dim sh, fso, here, script, py, cmds, i, probe
Set sh  = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here   = fso.GetParentFolderName(WScript.ScriptFullName)
script = here & "\ARIA_Desktop_v7_GUI3COL.py"
If Not fso.FileExists(script) Then
    MsgBox "ARIA script not found next to this launcher:" & vbCrLf & script, vbCritical, "ARIA - File Missing"
    WScript.Quit
End If
sh.CurrentDirectory = here

' A Python saved by setup (aria_python.txt next to this file) wins; otherwise the first one that has ARIA's
' packages: the py launcher, then python on PATH, then each Python the py launcher lists.
py = ""
If fso.FileExists(here & "\aria_python.txt") Then
    py = Trim(fso.OpenTextFile(here & "\aria_python.txt", 1).ReadLine())
End If
If py = "" Then
    cmds = Array("pyw -3", "pythonw", "pyw -3.13", "pyw -3.12", "pyw -3.11", "pyw -3.10")
    For i = 0 To UBound(cmds)
        probe = Replace(Replace(cmds(i), "pyw", "py"), "pythonw", "python")
        If sh.Run("cmd /c " & probe & " -c ""import customtkinter"" >nul 2>nul", 0, True) = 0 Then
            py = cmds(i)
            Exit For
        End If
    Next
End If
If py = "" Then
    MsgBox "No Python with ARIA's packages was found." & vbCrLf & vbCrLf & _
           "Run setup.exe (or ARIA_first_run.bat) once to install them.", vbExclamation, "ARIA - Setup Needed"
    WScript.Quit
End If

' Ollama settings (threads, loaded models) come from ARIA's hardware profile when ARIA starts.
sh.Run "ollama serve", 0, False
WScript.Sleep 2500
sh.Run py & " """ & script & """", 0, False
