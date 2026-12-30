; The Windows installer. makensis -DAPP="The name" -DVERSION=0.11.0 -DAPPDIR=... [-DTOOLSDIR=...] -DOUT=... setup.nsi
; With TOOLSDIR, yt-dlp, FFmpeg and Deno are inside. Without it, the app downloads them itself.
Unicode true
!include MUI2.nsh
!include FileFunc.nsh
!include LogicLib.nsh
!include nsDialogs.nsh

!define OLD "Chuds youtube downloader"      ; its name up to 0.12.0
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP}"
; Windows remembers icons by their file, and can go on showing the old one of the .exe for days.
; So the shortcuts take it from here. Give the file another name when the icon changes again.
!define ICON "$INSTDIR\_internal\icon.ico"
!define RUN "Software\Microsoft\Windows\CurrentVersion\Run"

Name "${APP} ${VERSION} beta"
Caption "Setup: ${APP} ${VERSION} beta"
OutFile "${OUT}"
InstallDir "$LOCALAPPDATA\Programs\${APP}"
RequestExecutionLevel user
SetCompressor /SOLID lzma
!ifdef TOOLSDIR
SetCompressorDictSize 256
!else
SetCompressorDictSize 64
!endif
ManifestDPIAware true
BrandingText "${APP} ${VERSION} beta"

VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APP}"
VIAddVersionKey "FileDescription" "Setup of ${APP}"
VIAddVersionKey "FileVersion" "${VERSION} beta"
VIAddVersionKey "LegalCopyright" ""

!define MUI_COMPONENTSPAGE_SMALLDESC          ; the description below, so long names fit
!define MUI_ICON "icon.ico"
!define MUI_UNICON "icon.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "side.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "side.bmp"
!define MUI_WELCOMEPAGE_TITLE "${APP} ${VERSION} beta"
!ifdef TOOLSDIR
!define MUI_WELCOMEPAGE_TEXT "This installs the app with everything it needs: Python and its add-ons, yt-dlp, FFmpeg and Deno.$\r$\n$\r$\nYour music, settings and themes stay as they are. If the app is open, quit it first with its icon by the clock.$\r$\n$\r$\nNot affiliated with YouTube or Google. Free software under the GNU GPL 3."
!else
!define MUI_WELCOMEPAGE_TEXT "This installs the app. Python and its add-ons are inside. yt-dlp, FFmpeg and Deno are downloaded when the app starts for the first time.$\r$\n$\r$\nYour music, settings and themes stay as they are. If the app is open, quit it first with its icon by the clock.$\r$\n$\r$\nNot affiliated with YouTube or Google. Free software under the GNU GPL 3."
!endif
!define MUI_FINISHPAGE_RUN "$INSTDIR\${APP}.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Open ${APP}"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
Page custom FilesPage FilesLeave
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!define MUI_COMPONENTSPAGE_TEXT_TOP "Only what you tick is deleted. Your music, videos, cover art and cookies files stay on this PC unless you tick them."
!define MUI_COMPONENTSPAGE_TEXT_COMPLIST "Tick what to delete:"
!insertmacro MUI_UNPAGE_COMPONENTS
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

; ---- Where the files of the user go: the music, covers, videos and cookies ----
; Only asked when the app is not installed yet. An update leaves everything where it is.
Var Files            ; the folder that was chosen. Empty: leave it as it is
Var Default
Var Own              ; the folder typed or picked on the page
Var Choice           ; default or own
Var DefaultButton
Var OwnButton
Var OwnBox
Var BrowseButton

Function FilesPage
    ${If} ${FileExists} "$INSTDIR\${APP}.exe"
    ${OrIf} ${FileExists} "$LOCALAPPDATA\Programs\${OLD}\${OLD}.exe"
        StrCpy $Files ""
        Abort                                ; an update: skips this page
    ${EndIf}
    StrCpy $Default "$PROFILE\Music\${APP}"
    ${If} $Choice == ""
        StrCpy $Choice "default"
    ${EndIf}
    !insertmacro MUI_HEADER_TEXT "Where should your files go?" "Your music, covers, videos and cookies file."
    nsDialogs::Create 1018
    Pop $0
    ${NSD_CreateLabel} 0 0 100% 18u "The app makes four folders in the place you choose: Downloads, Art Covers, Videos and Cookies. You can change them later in the app's Settings."
    Pop $0
    ${NSD_CreateRadioButton} 0 26u 100% 10u "Use the default folder"
    Pop $DefaultButton
    ${NSD_OnClick} $DefaultButton FilesClick
    ${NSD_CreateLabel} 12u 37u 95% 9u $Default
    Pop $0
    SetCtlColors $0 666666 transparent
    ${NSD_CreateRadioButton} 0 54u 100% 10u "Choose my own folder"
    Pop $OwnButton
    ${NSD_OnClick} $OwnButton FilesClick
    ${NSD_CreateText} 12u 66u 215u 13u $Own
    Pop $OwnBox
    ${NSD_CreateButton} 232u 66u 60u 13u "Browse..."
    Pop $BrowseButton
    ${NSD_OnClick} $BrowseButton FilesBrowse
    ${If} $Choice == "default"
        ${NSD_Check} $DefaultButton
    ${Else}
        ${NSD_Check} $OwnButton
    ${EndIf}
    Call FilesShow
    nsDialogs::Show
FunctionEnd

Function FilesShow                           ; the box only works with its own choice
    StrCpy $0 0
    ${If} $Choice == "own"
        StrCpy $0 1
    ${EndIf}
    EnableWindow $OwnBox $0
    EnableWindow $BrowseButton $0
FunctionEnd

Function FilesClick
    Pop $0
    ${If} $0 == $DefaultButton
        StrCpy $Choice "default"
    ${Else}
        StrCpy $Choice "own"
    ${EndIf}
    Call FilesShow
    ${If} $Choice == "own"
        ${NSD_SetFocus} $OwnBox
    ${EndIf}
FunctionEnd

Function Trim                                ; $1: a folder, without \ at the end
    ${Do}
        StrCpy $2 $1 1 -1
        ${If} $2 != "\"
        ${AndIf} $2 != " "
            ${ExitDo}
        ${EndIf}
        StrCpy $1 $1 -1
    ${LoopUntil} $1 == ""
FunctionEnd

Function FilesBrowse
    ${NSD_GetText} $OwnBox $0
    nsDialogs::SelectFolderDialog "Choose the folder for your music, covers, videos and cookies file" $0
    Pop $1
    ${If} $1 == "error"
        Return
    ${EndIf}
    Call Trim
    ; A folder of its own in there, unless this is one of the app already
    StrLen $3 "\${APP}"
    StrCpy $2 $1 "" -$3
    ${If} $2 != "\${APP}"
    ${AndIfNot} ${FileExists} "$1\Art Covers\*.*"
    ${AndIfNot} ${FileExists} "$1\Cookies\*.*"
        StrCpy $1 "$1\${APP}"
    ${EndIf}
    ${NSD_SetText} $OwnBox $1
FunctionEnd

Function FilesLeave
    StrCpy $Files ""
    ${NSD_GetText} $OwnBox $1
    StrCpy $Own $1
    ${If} $Choice == "default"
        StrCpy $1 $Default
    ${Else}
        Call Trim
        StrCpy $2 $1 2 1
        StrCpy $3 $1 2
        ${If} $2 != ":\"
        ${AndIf} $3 != "\\"
            MessageBox MB_ICONEXCLAMATION "Choose a folder first. Click Browse, or type all of it, such as D:\Music."
            Abort
        ${EndIf}
        StrCpy $Own $1
        ${NSD_SetText} $OwnBox $1
    ${EndIf}
    ; Can files be saved there? Not in Program Files, for example
    StrCpy $4 0
    ${If} ${FileExists} "$1\*.*"
        StrCpy $4 1
    ${EndIf}
    ClearErrors
    CreateDirectory $1
    FileOpen $3 "$1\setup-test.tmp" w
    ${If} ${Errors}
        MessageBox MB_ICONEXCLAMATION "Files can't be saved in this folder:$\r$\n$\r$\n$1$\r$\n$\r$\nWindows protects some folders, such as Program Files. Choose another one."
        Abort
    ${EndIf}
    FileClose $3
    Delete "$1\setup-test.tmp"
    ${If} $4 = 0
        RMDir $1                             ; the setup can still be canceled
    ${EndIf}
    StrCpy $Files $1
FunctionEnd

; The app keeps running by the clock. Its files can't be replaced then, and a new version would
; only show the old one. A window of it can be found by its title, which starts with the name.
; Without a window, the file of the program shows it: that is locked while it runs.
!macro WAITCLOSED UN
Function ${UN}Locked                         ; $6: a program file. Sets $1 when it is running
    IfFileExists "$6" 0 free
    ClearErrors
    FileOpen $7 "$6" a
    IfErrors 0 close
    StrCpy $1 "${APP}"
    Return
  close:
    FileClose $7
  free:
FunctionEnd

Function ${UN}WaitClosed
    StrCpy $5 0
    StrLen $3 "${APP} "
    StrLen $8 "${OLD} "
  again:
    StrCpy $0 0
  next:
    FindWindow $0 "" "" 0 $0
    IntCmp $0 0 files
    System::Call 'user32::GetWindowTextW(p r0, w .r1, i 200)'
    StrCpy $2 $1 $3
    StrCmp $2 "${APP} " ours
    StrCpy $2 $1 $8
    StrCmp $2 "${OLD} " 0 next
  ours:
    System::Call 'user32::GetClassNameW(p r0, w .r4, i 200)'
    StrCpy $4 $4 2
    StrCmp $4 "Qt" running next
  files:
    StrCpy $1 ""
    StrCpy $6 "$INSTDIR\${APP}.exe"
    Call ${UN}Locked
    StrCpy $6 "$LOCALAPPDATA\Programs\${OLD}\${OLD}.exe"
    Call ${UN}Locked
    StrCmp $1 "" closed
  running:
    IfSilent 0 ask
    IntOp $5 $5 + 1                          ; an update: the app is about to close
    IntCmp $5 90 giveup 0 giveup
    Sleep 1000
    Goto again
  giveup:
    SetErrorLevel 2
    Quit
  ask:
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$1 is still running.$\r$\n$\r$\nRight-click its icon by the clock, choose Quit, then click Retry." IDRETRY again
    Quit
  closed:
FunctionEnd
!macroend
!insertmacro WAITCLOSED ""
!insertmacro WAITCLOSED "un."

Section "!The app" SecApp
    SectionIn RO
    Call WaitClosed
    SetOutPath "$INSTDIR"
    RMDir /r "$INSTDIR\_internal"            ; of an older version
    File /r "${APPDIR}/*"
    File "/oname=LICENSE.txt" "../LICENSE"
    Delete "$INSTDIR\FFmpeg-license.txt"
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    ; Downloads, Art Covers, Videos and Cookies. The app knows where they belong. From 0.9.0 on.
    ${If} $Files == ""
        ExecWait '"$INSTDIR\${APP}.exe" --folders'
    ${Else}
        ExecWait '"$INSTDIR\${APP}.exe" --folders "--folder=$Files"'
    ${EndIf}
    CreateShortcut "$SMPROGRAMS\${APP}.lnk" "$INSTDIR\${APP}.exe" "" "${ICON}"

    ; The copy with the old name. Its settings are with the new one now (--folders did that)
    StrCpy $9 "$LOCALAPPDATA\Programs\${OLD}"
    IfFileExists "$9\Uninstall.exe" 0 noold
    RMDir /r "$9\_internal"
    Delete "$9\${OLD}.exe"
    Delete "$9\FFmpeg-license.txt"
    Delete "$9\Uninstall.exe"
    RMDir "$9"
    DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${OLD}"
    Delete "$SMPROGRAMS\${OLD}.lnk"
    Delete "$DESKTOP\${OLD}.lnk"
  noold:
    ReadRegStr $0 HKCU "${RUN}" "${OLD}"
    StrCmp $0 "" norun
    DeleteRegValue HKCU "${RUN}" "${OLD}"
    WriteRegStr HKCU "${RUN}" "${APP}" '"$INSTDIR\${APP}.exe" --quiet'
  norun:

    ; Start with Windows, when it was on: open this version from now on
    ReadRegStr $0 HKCU "${RUN}" "${APP}"
    StrCmp $0 "" +2
    WriteRegStr HKCU "${RUN}" "${APP}" '"$INSTDIR\${APP}.exe" --quiet'

    WriteRegStr HKCU "${KEY}" "DisplayName" "${APP}"
    WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION} beta"
    WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\${APP}.exe"
    WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegStr HKCU "${KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
    WriteRegDWORD HKCU "${KEY}" "NoModify" 1
    WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
    ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
    WriteRegDWORD HKCU "${KEY}" "EstimatedSize" $0
SectionEnd

!ifdef TOOLSDIR
Section "yt-dlp, FFmpeg and Deno" SecTools
    SectionIn RO
    ; Copies that the app has already are as new or newer, so they stay
    SetOverwrite off
    SetOutPath "$LOCALAPPDATA\${APP}\tools"
    File "${TOOLSDIR}/yt-dlp.exe"
    File "${TOOLSDIR}/ffmpeg.exe"
    File "${TOOLSDIR}/ffprobe.exe"
    File "${TOOLSDIR}/deno.exe"
    File "${TOOLSDIR}/versions.json"
    SetOverwrite on
    SetOutPath "$INSTDIR"
SectionEnd
!endif

Section "Desktop icon" SecDesktop
    ; An update leaves it away when it was thrown away
    ${GetParameters} $0
    ClearErrors
    ${GetOptions} $0 "/UPDATE" $1
    IfErrors make
    IfFileExists "$DESKTOP\${APP}.lnk" make 0
    Return
  make:
    CreateShortcut "$DESKTOP\${APP}.lnk" "$INSTDIR\${APP}.exe" "" "${ICON}"
SectionEnd

; The app updates itself with: /S /UPDATE /REOPEN=window
Function .onInstSuccess
    System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'   ; draw the icons again
    IfSilent 0 done
    ${GetParameters} $0
    ClearErrors
    ${GetOptions} $0 "/REOPEN=" $1
    IfErrors done
    SetOutPath "$INSTDIR"
    StrCmp $1 "quiet" 0 +3
    Exec '"$INSTDIR\${APP}.exe" --quiet'
    Goto done
    Exec '"$INSTDIR\${APP}.exe"'
  done:
FunctionEnd

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
    !insertmacro MUI_DESCRIPTION_TEXT ${SecApp} "The app, with Python and its add-ons inside."
!ifdef TOOLSDIR
    !insertmacro MUI_DESCRIPTION_TEXT ${SecTools} "What downloads and converts the music. The app keeps them up to date."
!endif
    !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} "A shortcut on the Desktop."
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "un.The app" UnApp
    SectionIn RO
    Call un.WaitClosed
    Call un.OwnFiles                         ; needs the app and its settings, so it goes first
    RMDir /r "$INSTDIR\_internal"
    Delete "$INSTDIR\${APP}.exe"
    Delete "$INSTDIR\LICENSE.txt"
    Delete "$INSTDIR\Uninstall.exe"
    SetOutPath "$TEMP"
    RMDir "$INSTDIR"
    Delete "$SMPROGRAMS\${APP}.lnk"
    Delete "$DESKTOP\${APP}.lnk"
    ReadRegStr $0 HKCU "${RUN}" "${APP}"
    StrCmp $0 '"$INSTDIR\${APP}.exe" --quiet' 0 +2
    DeleteRegValue HKCU "${RUN}" "${APP}"
    DeleteRegKey HKCU "${KEY}"
SectionEnd

Section /o "un.yt-dlp, FFmpeg, Deno, settings and themes" UnData
    RMDir /r "$LOCALAPPDATA\${APP}"
SectionEnd

; The files of the user. Never ticked at first. The app does the work: it knows which files it
; made, asks once more, and moves them to the Recycle Bin.
Section /o "un.Also delete my music" UnMusic
SectionEnd
Section /o "un.Also delete my videos" UnVideos
SectionEnd
Section /o "un.Also delete my cover art" UnArt
SectionEnd
Section /o "un.Also delete my cookies files" UnCookies
SectionEnd

Function un.OwnFiles
    IfSilent done
    StrCpy $9 ""
    ${If} ${SectionIsSelected} ${UnMusic}
        StrCpy $9 "$9music,"
    ${EndIf}
    ${If} ${SectionIsSelected} ${UnVideos}
        StrCpy $9 "$9videos,"
    ${EndIf}
    ${If} ${SectionIsSelected} ${UnArt}
        StrCpy $9 "$9art,"
    ${EndIf}
    ${If} ${SectionIsSelected} ${UnCookies}
        StrCpy $9 "$9cookies,"
    ${EndIf}
    StrCmp $9 "" done
    DetailPrint "Looking for your files..."
    ExecWait '"$INSTDIR\${APP}.exe" --delete=$9'
  done:
FunctionEnd

!insertmacro MUI_UNFUNCTION_DESCRIPTION_BEGIN
    !insertmacro MUI_DESCRIPTION_TEXT ${UnApp} "The app itself."
    !insertmacro MUI_DESCRIPTION_TEXT ${UnData} "What the app keeps for itself. None of your own files are in there."
    !insertmacro MUI_DESCRIPTION_TEXT ${UnMusic} "The songs and playlists the app downloaded, to the Recycle Bin. It asks once more first."
    !insertmacro MUI_DESCRIPTION_TEXT ${UnVideos} "The videos the app downloaded, to the Recycle Bin. It asks once more first."
    !insertmacro MUI_DESCRIPTION_TEXT ${UnArt} "The saved covers, to the Recycle Bin. It asks once more first."
    !insertmacro MUI_DESCRIPTION_TEXT ${UnCookies} "The cookies files, to the Recycle Bin. It asks once more first."
!insertmacro MUI_UNFUNCTION_DESCRIPTION_END
