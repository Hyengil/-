# 여러 곳을 한 번에 고치는 도구. TSV 한 줄 = 회차번호<TAB>찾을 문장<TAB>바꿀 문장 (\n = 줄바꿈)
# 확정 회차(설정\확정회차.txt)는 -Force 없이는 고치지 않는다. -Force는 작가 승인이 있을 때만 쓴다.
#   & apply_tsv.ps1 -Tsv 수정.tsv [-Dir 원고폴더] [-Force]
param([string]$Tsv, [string]$Dir, [switch]$Force)
$tool = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $tool
if (-not $Dir) { $Dir = Join-Path $root '원고' }
$U8 = [Text.Encoding]::UTF8
$locked = @{}
# 작품 폴더(작품\<이름>\원고)면 그 작품의 확정 회차를 쓴다. 없으면 잠금 없음.
$wroot = Split-Path -Parent (Resolve-Path $Dir).Path
$lf = Join-Path $wroot '설정\확정회차.txt'
if (-not (Test-Path $lf)) { $lf = $null }
if ($lf) { foreach ($l in [IO.File]::ReadAllLines($lf, $U8)) {
  $s = $l.Trim(); if ($s -eq '' -or $s.StartsWith('#')) { continue }
  if ($s -match '^(\d+)\s*-\s*(\d+)$') { for ($i = [int]$matches[1]; $i -le [int]$matches[2]; $i++) { $locked[$i] = $true } }
  elseif ($s -match '^\d+$') { $locked[[int]$s] = $true }
} }
$ok = 0; $miss = 0; $block = 0
foreach ($l in [IO.File]::ReadAllLines($Tsv, $U8)) {
  if ($l.Trim() -eq '' -or $l.StartsWith('#')) { continue }
  $p = $l.Split("`t")
  if ($p.Count -lt 3) { "형식 오류: $l"; continue }
  $ep = [int]($p[0] -replace '\D', '')
  if ($locked.ContainsKey($ep) -and -not $Force) { "막음 [{0}화는 확정 회차]: {1}" -f $ep, $p[1]; $block++; continue }
  $f = (Get-ChildItem -LiteralPath $Dir -Filter '*.txt' | Where-Object { $_.Name -match ('^' + $ep + '화') } | Select-Object -First 1).FullName
  if (-not $f) { "회차 파일 없음: $($p[0])"; continue }
  $t = [IO.File]::ReadAllText($f, $U8).Replace("`r`n", "`n")
  $old = $p[1].Replace('\n', "`n"); $new = $p[2].Replace('\n', "`n")
  if ($t.Contains($old)) {
    $t = $t.Replace($old, $new); [IO.File]::WriteAllText($f, $t, (New-Object Text.UTF8Encoding($false))); $ok++
  } else { "못 찾음 [{0}]: {1}" -f $p[0], $p[1]; $miss++ }
}
"고침 {0} / 못 찾음 {1} / 확정 회차라 막음 {2}" -f $ok, $miss, $block
