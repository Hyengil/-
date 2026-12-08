param([string]$InFile, [string]$OutFile)
$h = New-Object -ComObject HWPFrame.HwpObject
try { $h.RegisterModule("FilePathCheckDLL","FilePathCheckerModule") | Out-Null } catch {}
try { $h.XHwpWindows.Item(0).Visible = $false } catch {}
$ok = $h.Open($InFile, "HWP", "forceopen:true")
$t = $h.GetTextFile("UNICODE", "")
[IO.File]::WriteAllText($OutFile, $t, (New-Object Text.UTF8Encoding($true)))
"open=$ok len=$($t.Length)"
$h.Clear(1); $h.Quit()
