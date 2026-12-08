param([int]$Repeat1 = 2, [int]$Repeat2 = 1, [int]$Repeat3 = 2, [string]$Tag = '')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $here
$fx = Join-Path $here 'fixtures'
$pr = Join-Path $here 'prompts'; $out = Join-Path $here 'outputs'; $run = Join-Path $here 'rundir'
foreach ($d in $pr, $out, $run) { New-Item -ItemType Directory -Force $d | Out-Null }
$utf8 = New-Object System.Text.UTF8Encoding $false
function Read-U([string]$p) { [IO.File]::ReadAllText($p, [Text.Encoding]::UTF8) }

$ver = @{
  '1.8' = (Read-U (Join-Path $root 'base_1.8.ko.json') | ConvertFrom-Json)
  '2.0' = (Read-U (Join-Path $root 'prompt_2.0.ko.json') | ConvertFrom-Json)
}
$work = Read-U (Join-Path $fx 'work.md')
$profile = Read-U (Join-Path $fx 'profile_2.0.md')

$tasks = @(
  @{ id = 't1'; file = 'task1_card.md';   mods = @{ '1.8' = @('episode','research'); '2.0' = @('episode','research','longrun') }; gap = 3; n = $Repeat1 },
  @{ id = 't2'; file = 'task2_draft.md';  mods = @{ '1.8' = @('prose');              '2.0' = @('prose') };                         gap = 3; n = $Repeat2 },
  @{ id = 't3'; file = 'task3_review.md'; mods = @{ '1.8' = @('review');             '2.0' = @('review','longrun') };              gap = 4; n = $Repeat3 }
)

$jobs = @()
foreach ($t in $tasks) {
  foreach ($v in '1.8','2.0') {
    $j = $ver[$v]
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.AppendLine('# 공통 지시'); [void]$sb.AppendLine($j.system); [void]$sb.AppendLine()
    foreach ($m in $t.mods[$v]) { [void]$sb.AppendLine("# 작업 지시 ($m)"); [void]$sb.AppendLine($j.modules.$m); [void]$sb.AppendLine() }
    if ($v -eq '2.0') { [void]$sb.AppendLine($profile.Replace('{GAP}', [string]$t.gap)); [void]$sb.AppendLine() }
    [void]$sb.AppendLine($work); [void]$sb.AppendLine()
    [void]$sb.AppendLine((Read-U (Join-Path $fx $t.file)))
    if ($t.n -lt 1) { continue }
    $promptPath = Join-Path $pr ("{0}_v{1}{2}.md" -f $t.id, $v, $Tag)
    [IO.File]::WriteAllText($promptPath, $sb.ToString(), $utf8)
    for ($i = 1; $i -le $t.n; $i++) {
      $o = Join-Path $out ("{0}_v{1}{2}_r{3}.md" -f $t.id, $v, $Tag, $i)
      $jobs += Start-Job -ArgumentList $promptPath, $o, $run -ScriptBlock {
        param($promptPath, $o, $run)
        $cx = Join-Path $env:APPDATA 'npm\codex.cmd'
        $log = $o + '.log'
        $argList = @('exec','--skip-git-repo-check','--ephemeral','-s','read-only','-C',('"' + $run + '"'),'-o',('"' + $o + '"'),'-')
        $p = Start-Process -FilePath $cx -ArgumentList $argList -RedirectStandardInput $promptPath -RedirectStandardOutput $log -RedirectStandardError ($o + '.err') -NoNewWindow -Wait -PassThru
        "{0} exit={1}" -f (Split-Path -Leaf $o), $p.ExitCode
      }
    }
  }
}
$jobs | Wait-Job | Receive-Job
$jobs | Remove-Job
