# 검사 통과 확인 → HWP 생성 → 바탕화면 노벨피아 폴더로 복사.
#   & build.ps1 -Match '^8[5-7]화' -Out '85~87'            # 바탕화면\노벨피아\85~87\ 에 회차별 HWP + 합본
#   & build.ps1 -Match '^86화' -Out '86' -NoCombined
#   -Force : 검사에서 고칠 것이 남아도 만든다(작가 문장이 걸린 경우 등, 이유를 보고서에 적을 것)
param([string]$Match, [string]$Out, [string]$Dir, [switch]$NoCombined, [switch]$Force)
$tool = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $tool
if (-not $Dir) { $Dir = Join-Path $root '원고' }
$U8 = [Text.Encoding]::UTF8
$files = @(Get-ChildItem -LiteralPath $Dir -Filter *.txt | Where-Object { $_.Name -match $Match } | Sort-Object { [int]($_.Name -replace '^(\d+).*', '$1') })
if ($files.Count -eq 0) { "대상 회차 없음: $Match"; exit 1 }

$lint = & (Join-Path $tool 'lint.ps1') -Path ($files | ForEach-Object { $_.FullName }) -Brief
$lint
$bad = @($lint | Where-Object { $_ -match '^판정: 고칠 것 있음' })
# 확정 회차의 실패는 막지 않는다(손대지 않는 원고)
$lockedNames = @($lint | Where-Object { $_ -match '^==== .*\[확정 회차' })
if ($bad.Count -gt $lockedNames.Count -and -not $Force) { "== 검사를 통과하지 못해 HWP를 만들지 않았다. lint.ps1로 자세히 보고 고친 뒤 다시 실행. (작가 문장 때문이면 -Force)"; exit 1 }

$stamp = Get-Date -Format 'MMdd_HHmmss'
$tin = Join-Path $env:TEMP "novel_hin_$stamp"; $tout = Join-Path $env:TEMP "novel_hout_$stamp"
New-Item -ItemType Directory -Force $tin, $tout | Out-Null
foreach ($f in $files) { Copy-Item -LiteralPath $f.FullName -Destination $tin }
if (-not $NoCombined -and $files.Count -gt 1) {
  $first = $files[0].Name -replace '^(\d+).*', '$1'; $last = $files[$files.Count-1].Name -replace '^(\d+).*', '$1'
  $txt = ($files | ForEach-Object { [IO.File]::ReadAllText($_.FullName, $U8).Replace("`r`n", "`n").TrimEnd() }) -join "`n`n`n"
  [IO.File]::WriteAllText((Join-Path $tin "${first}~${last}화 합본.txt"), $txt, (New-Object Text.UTF8Encoding($false)))
}
# 한글 COM은 별도 프로세스에서(바탕화면 경로에 직접 저장하면 멈춘 적이 있어 임시 폴더에 먼저 만든다)
$j = Start-Job { param($s, $i, $o) & $s -InDir $i -OutDir $o } -ArgumentList (Join-Path $tool 'tohwp.ps1'), $tin, $tout
Wait-Job $j -Timeout 300 | Out-Null
Receive-Job $j
$dest = Join-Path 'C:\Users\User\Desktop\노벨피아' $Out
New-Item -ItemType Directory -Force $dest | Out-Null
Get-ChildItem $tout -Filter *.hwp | Copy-Item -Destination $dest -Force
"== HWP 위치: $dest"
Get-ChildItem $dest -Filter *.hwp | Sort-Object Name | ForEach-Object { "  {0}  {1}" -f $_.Name, $_.LastWriteTime.ToString('MM-dd HH:mm') }
