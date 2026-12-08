# 작가가 HWP를 직접 고쳤을 때: HWP → 텍스트로 뽑아 원고 txt와 비교하고, 바뀐 줄을 작가수정기록에 남긴다.
#   & sync.ps1 -Hwp "C:\Users\User\Desktop\노벨피아\84~87\84화. 내 건물 안이다.hwp"          # 비교만
#   & sync.ps1 -Hwp "...hwp" -Apply                                                         # 원고 txt를 작가본으로 교체
# 채팅에 붙여 준 작가 원고는 txt로 저장한 뒤 -TxtIn 으로 넘긴다.
#   다른 작품이면 -Work "작품\<이름>" (집필시스템 기준 상대 경로도 됨)
param([string]$Hwp, [string]$TxtIn, [switch]$Apply, [string]$Work)
$tool = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $tool
if ($Work) {
  if (-not [IO.Path]::IsPathRooted($Work)) { $Work = Join-Path $root $Work }
  $root = $Work
  New-Item -ItemType Directory -Force (Join-Path $root '작가수정기록'), (Join-Path $root '원고') | Out-Null
}
$U8 = [Text.Encoding]::UTF8
$stamp = Get-Date -Format 'MMdd_HHmmss'
if ($Hwp) {
  $name = [IO.Path]::GetFileNameWithoutExtension($Hwp)
  $tmpH = Join-Path $env:TEMP "novel_sync_$stamp.hwp"; Copy-Item -LiteralPath $Hwp $tmpH
  $tmpT = Join-Path $env:TEMP "novel_sync_$stamp.txt"
  $j = Start-Job { param($s, $i, $o) & $s -InFile $i -OutFile $o } -ArgumentList (Join-Path $tool 'hwp2txt.ps1'), $tmpH, $tmpT
  Wait-Job $j -Timeout 180 | Out-Null; Receive-Job $j | Out-Null
  $newText = [IO.File]::ReadAllText($tmpT, $U8)
} else {
  $name = [IO.Path]::GetFileNameWithoutExtension($TxtIn)
  $newText = [IO.File]::ReadAllText($TxtIn, $U8)
}
$newText = $newText.Replace("`r`n", "`n").Replace("`r", "`n").TrimStart([char]0xFEFF)
$ep = $name -replace '^(\d+).*', '$1'
$cur = Get-ChildItem (Join-Path $root '원고') -Filter *.txt | Where-Object { $_.Name -match ('^' + $ep + '화') } | Select-Object -First 1
if (-not $cur) { "원고 폴더에 ${ep}화가 없다. 새 파일로 저장한다."; $curLines = @() } else { $curLines = [IO.File]::ReadAllText($cur.FullName, $U8).Replace("`r`n", "`n") -split "`n" }
$newLines = ($newText -split "`n") | ForEach-Object { $_.TrimEnd() }
$diff = Compare-Object ($curLines | Where-Object { $_.Trim() -ne '' }) ($newLines | Where-Object { $_.Trim() -ne '' })
$out = New-Object System.Collections.Generic.List[string]
$out.Add("# ${ep}화 작가 수정 ($((Get-Date).ToString('yyyy-MM-dd HH:mm')))")
$out.Add("# <= 내 원고에만 있던 줄 / => 작가본에만 있는 줄")
foreach ($d in $diff) { $out.Add(("{0} {1}" -f $d.SideIndicator, $d.InputObject)) }
$log = Join-Path $root ("작가수정기록\${ep}화_" + (Get-Date -Format 'MMdd_HHmm') + '.txt')
[IO.File]::WriteAllLines($log, $out, (New-Object Text.UTF8Encoding($false)))
"바뀐 줄 {0}개 → {1}" -f $diff.Count, $log
$out | Select-Object -First 80
if ($Apply) {
  $target = $(if ($cur) { $cur.FullName } else { Join-Path $root ("원고\" + $name + '.txt') })
  if ($cur) { Copy-Item $cur.FullName (Join-Path $env:TEMP ("novel_bak_" + $stamp + '_' + $cur.Name)) }
  [IO.File]::WriteAllText($target, ($newLines -join "`n").TrimEnd() + "`n", (New-Object Text.UTF8Encoding($false)))
  "원고 교체 완료: $target (이전 본은 %TEMP%\novel_bak_$stamp* 에 백업)"
}
