param([string]$InDir, [string]$OutDir)
$ErrorActionPreference = "Stop"
$hwp = New-Object -ComObject HWPFrame.HwpObject
try { $null = $hwp.RegisterModule("FilePathCheckDLL", "FilePathCheckerModule") } catch {}
try { $null = $hwp.SetMessageBoxMode(0x2FFF1) } catch {}
try { $hwp.XHwpWindows.Item(0).Visible = $false } catch {}
Get-ChildItem -LiteralPath $InDir -Filter *.txt | Sort-Object { [int]($_.BaseName -replace '\D','') } | ForEach-Object {
    $text = [IO.File]::ReadAllText($_.FullName, [Text.Encoding]::UTF8) -replace "`r`n", "`n" -replace "`n", "`r`n"
    $null = $hwp.Clear(1)
    $act = $hwp.CreateAction("InsertText")
    $set = $act.CreateSet()
    $null = $act.GetDefault($set)
    $set.SetItem("Text", $text)
    $null = $act.Execute($set)
    $out = Join-Path $OutDir ($_.BaseName + ".hwp")
    $ok = $hwp.SaveAs($out, "HWP", "")
    $null = $hwp.Clear(1)
    $null = $hwp.Open($out, "HWP", "forceopen:true")
    $back = $hwp.GetTextFile("UNICODE", "")
    "{0} -> saved={1} | txt {2} / hwp {3} (no-space chars)" -f $_.Name, $ok, ($text -replace '\s','').Length, ($back -replace '\s','').Length
}
$null = $hwp.Clear(1)
$hwp.Quit()
