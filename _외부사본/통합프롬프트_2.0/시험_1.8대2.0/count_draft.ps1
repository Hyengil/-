param([string[]]$Files)
foreach ($f in $Files) {
  $lines = [IO.File]::ReadAllLines($f, [Text.Encoding]::UTF8)
  $body = $lines | Select-Object -Skip 1
  $text = ($body -join "`n")
  $chars = ($text -replace '\s', '').Length
  $dlg = 0; $nar = 0; $run = 0; $maxRun = 0
  foreach ($l in $body) {
    $t = $l.Trim()
    if ($t -eq '') { continue }
    if ($t -match '^[“"\[「『]') { $dlg++; continue }
    $nar++
    # split narration line into sentences
    $sents = [regex]::Split($t, '(?<=[.!?…])\s+') | Where-Object { $_.Trim() -ne '' }
    foreach ($s in $sents) {
      if ($s.TrimEnd() -match '다\.$') { $run++; if ($run -gt $maxRun) { $maxRun = $run } } else { $run = 0 }
    }
  }
  $last = ($body | Where-Object { $_.Trim() -ne '' } | Select-Object -Last 1)
  [pscustomobject]@{ file = (Split-Path -Leaf $f); chars_nospace = $chars; dialogue_lines = $dlg; narration_lines = $nar; max_da_run = $maxRun; last_line = $last }
}
