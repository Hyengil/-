# 집필시스템 밖에 있는 프롬프트를 _외부사본\ 으로 복사한 뒤 커밋하고 GitHub에 올린다.
# 사용: & "$S\도구\백업.ps1" [-Message "메모"] [-NoPush]
param([string]$Message = "", [switch]$NoPush)

$ErrorActionPreference = 'Stop'
$S = Split-Path $PSScriptRoot -Parent
# GitHub Desktop이 업데이트되면 폴더 이름(app-x.y.z)이 바뀌므로 가장 새 것을 찾는다.
$git = Get-ChildItem "$env:LOCALAPPDATA\GitHubDesktop" -Directory -Filter 'app-*' -ErrorAction SilentlyContinue |
    Sort-Object { [version]($_.Name -replace 'app-', '') } -Descending |
    ForEach-Object { "$($_.FullName)\resources\app\git\cmd\git.exe" } |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $git) { $git = 'git' }

$dst = Join-Path $S '_외부사본'
$copies = @(
    @{ From = "$env:USERPROFILE\.claude\skills\novel-writer";  To = 'claude\skills\novel-writer' },
    @{ From = "$env:USERPROFILE\.claude\skills\novel-planner"; To = 'claude\skills\novel-planner' },
    @{ From = "$env:USERPROFILE\.claude\agents\novel-reviewer.md"; To = 'claude\agents\novel-reviewer.md' },
    @{ From = "$env:USERPROFILE\Desktop\webnovel_studio_0.8.2\docs\통합프롬프트_2.0"; To = '통합프롬프트_2.0' },
    @{ From = "$env:USERPROFILE\Desktop\webnovel_studio_0.8.2\docs\AI교육용_프롬프트.md"; To = 'AI교육용_프롬프트.md' }
)
foreach ($c in $copies) {
    if (-not (Test-Path $c.From)) { Write-Warning "없음: $($c.From)"; continue }
    $target = Join-Path $dst $c.To
    New-Item -ItemType Directory -Force (Split-Path $target -Parent) | Out-Null
    if (Test-Path $c.From -PathType Container) {
        New-Item -ItemType Directory -Force $target | Out-Null
        robocopy $c.From $target /MIR /XF *.err *.log /NFL /NDL /NJH /NJS /NP | Out-Null
    } else {
        Copy-Item $c.From $target -Force
    }
}

& $git -C $S add -A
& $git -C $S diff --cached --quiet
if ($LASTEXITCODE -eq 0) { "바뀐 것 없음"; return }
if (-not $Message) { $Message = "백업 " + (Get-Date -Format 'yyyy-MM-dd HH:mm') }
& $git -C $S commit -q -m $Message
& $git -C $S log -1 --format="%h %s"
if (-not $NoPush) {
    $env:GIT_TERMINAL_PROMPT = '0'
    $ErrorActionPreference = 'Continue'
    & $git -C $S push -q 2>$null
    if ($LASTEXITCODE -eq 0) { "GitHub에 올림" }
    else { "커밋은 했지만 올리지 못함: GitHub Desktop에서 'Push origin'을 누르세요." }
}
