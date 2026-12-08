# 본문 자동 검사기. 사용:
#   & lint.ps1 -Path "원고\86화. 주인 없는 집.txt"
#   & lint.ps1 -Dir "원고" -Match '^8[5-7]화'
#   -Brief : 회차별 요약만
param([string[]]$Path, [string]$Dir, [string]$Match = '.', [switch]$Brief)

$tool = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $tool
$U8 = [Text.Encoding]::UTF8

# ---------- 설정 읽기 ----------
$pats = @()
foreach ($l in [IO.File]::ReadAllLines((Join-Path $tool 'lint_patterns.tsv'), $U8)) {
  if ($l.Trim() -eq '' -or $l.StartsWith('#')) { continue }
  $p = $l.Split("`t")
  if ($p.Count -lt 5) { continue }
  $pats += [pscustomobject]@{ Lv=$p[0]; Sc=$p[1]; Cat=$p[2]; Re=(New-Object regex($p[3])); Hint=$p[4] }
}
$names = @()
foreach ($l in [IO.File]::ReadAllLines((Join-Path $tool 'names.txt'), $U8)) {
  if ($l.Trim() -eq '' -or $l.StartsWith('#')) { continue }
  $names += $l.Trim()
}
$locked = @{}
$lf = Join-Path $root '설정\확정회차.txt'
if (Test-Path $lf) {
  foreach ($l in [IO.File]::ReadAllLines($lf, $U8)) {
    $s = $l.Trim(); if ($s -eq '' -or $s.StartsWith('#')) { continue }
    if ($s -match '^(\d+)\s*-\s*(\d+)$') { for ($i = [int]$matches[1]; $i -le [int]$matches[2]; $i++) { $locked[$i] = $true } }
    elseif ($s -match '^\d+$') { $locked[[int]$s] = $true }
  }
}

# 서술 문장이 끝날 수 있는 마지막 글자
$narrEnd = '다까네지나군걸데가니냐야요죠래자마봐어아해게라걸랴오소세'
# 대사·속생각에서 문장 끝으로 볼 수 있는 끝말
$dlgEnders = @('다','요','어','아','지','네','까','냐','니','라','나','군','게','자','죠','야','해','래','데','걸','고','서','며','면','가','마','세','오','든','대','려','봐','줘','와','돼','워','뭐','함','음','임','님','쇼','거든','는데','잖아','구나','소','오','랴','렴','께','진','걔','쟤','얘','먼','늘','내','는','로군','니까','더라','다니','라니')

function Get-Files {
  $fs = @()
  if ($Path) { foreach ($p in $Path) { $fs += Get-Item -LiteralPath $p } }
  if ($Dir) { $fs += Get-ChildItem -LiteralPath $Dir -Filter *.txt | Where-Object { $_.Name -match $Match } | Sort-Object { [int]($_.Name -replace '^(\d+).*','$1') } }
  return $fs
}

# 작품 폴더(작품\<이름>\원고)의 파일이면 그 작품의 확정 회차와 이름표를 쓴다.
$files = @(Get-Files)
if ($files.Count -gt 0) {
  $wdir = Split-Path -Parent $files[0].FullName
  if ((Split-Path -Leaf $wdir) -eq '원고') {
    $wroot = Split-Path -Parent $wdir
    if ($wroot -ne $root) {
      $locked = @{}; $names = @()
      $wl = Join-Path $wroot '설정\확정회차.txt'
      if (Test-Path $wl) {
        foreach ($l in [IO.File]::ReadAllLines($wl, $U8)) {
          $s = $l.Trim(); if ($s -eq '' -or $s.StartsWith('#')) { continue }
          if ($s -match '^(\d+)\s*-\s*(\d+)$') { for ($i = [int]$matches[1]; $i -le [int]$matches[2]; $i++) { $locked[$i] = $true } }
          elseif ($s -match '^\d+$') { $locked[[int]$s] = $true }
        }
      }
      $wn = Join-Path $wroot '설정\names.txt'
      if (Test-Path $wn) {
        foreach ($l in [IO.File]::ReadAllLines($wn, $U8)) { if ($l.Trim() -ne '' -and -not $l.StartsWith('#')) { $names += $l.Trim() } }
      }
    }
  }
}

$q2 = [string][char]0x201D; $q1 = [string][char]0x2019
$sentRe = New-Object regex('[^.!?…]+[.!?…]+[' + $q2 + $q1 + ']?|[^.!?…]+$')
$DA = [char]0xB2E4
$allPass = $true

foreach ($f in $files) {
  $t = [IO.File]::ReadAllText($f.FullName, $U8).Replace("`r`n", "`n")
  $lines = $t -split "`n"
  $ep = 0; if ($f.Name -match '^(\d+)') { $ep = [int]$matches[1] }
  $issues = New-Object System.Collections.Generic.List[object]
  $sents = @()
  $len = ([regex]::Matches($t, '[가-힣A-Za-z0-9]')).Count

  for ($i = 1; $i -lt $lines.Count; $i++) {   # 0번 줄은 제목
    $ln = $i + 1
    $raw = $lines[$i]
    $s = $raw.Trim()
    if ($s -eq '') { continue }
    $c0 = $s[0]
    $kind = 'narr'
    if ($s -eq '***') { $kind = 'sep' }
    elseif ($c0 -eq [char]0x201C -or $c0 -eq '"') { $kind = 'dlg' }
    elseif ($c0 -eq [char]0x2018 -or $c0 -eq "'") { $kind = 'dlg' }
    elseif ($c0 -eq '[') { $kind = 'sys' }

    # 1) 패턴
    if ($kind -ne 'sep') {
      foreach ($p in $pats) {
        if ($p.Sc -eq 'narr' -and $kind -ne 'narr') { continue }
        if ($p.Sc -eq 'dlg' -and $kind -ne 'dlg') { continue }
        foreach ($m in $p.Re.Matches($raw)) {
          $issues.Add([pscustomobject]@{ L=$ln; Lv=$p.Lv; Cat=$p.Cat; Txt=$m.Value; Hint=$p.Hint; Ctx=$s })
        }
      }
      # 2) 인명 오타
      foreach ($n in $names) {
        $pre = $n.Substring(0, $n.Length - 1); $last = $n.Substring($n.Length - 1)
        foreach ($m in [regex]::Matches($raw, [regex]::Escape($pre) + '([가-힣])')) {
          $tok = $pre + $m.Groups[1].Value
          if ($m.Groups[1].Value -eq $last) { continue }
          $ok = $false; foreach ($n2 in $names) { if ($n2.StartsWith($tok)) { $ok = $true } }
          if (-not $ok) { $issues.Add([pscustomobject]@{ L=$ln; Lv='E'; Cat='인명오타'; Txt=$tok; Hint="$n 아닌지"; Ctx=$s }) }
        }
      }
    }

    # 3) 조각문(도치) 의심
    if ($kind -eq 'narr') {
      # 완결된 문장 뒤에 붙은 조각만 본다(한 줄짜리 명사 묘사는 작가도 씀)
      $nss = @($sentRe.Matches($s) | ForEach-Object { $_.Value.Trim() } | Where-Object { $_ -ne '' })
      for ($k = 1; $k -lt $nss.Count; $k++) {
        $x = $nss[$k]
        $w = $x.TrimEnd('.', '!', '?', ' ', [char]0x2026, [char]0x201D, [char]0x2019, ',')
        if ($w.Length -eq 0) { continue }
        if ($x.EndsWith('?') -or $x.EndsWith('!') -or $x.EndsWith([string][char]0x2026)) { continue }
        if ($w.Length -le 3) { continue }   # 웅. 씨익. 같은 의성어 한 줄
        $lc = [string]$w[$w.Length - 1]
        if ($narrEnd.IndexOf($lc) -lt 0) { $issues.Add([pscustomobject]@{ L=$ln; Lv='W'; Cat='조각문의심'; Txt=$x; Hint='서술 도치·조각문 아닌지(장소 제시·단독 강조는 허용)'; Ctx=$s }) }
      }
    } elseif ($kind -eq 'dlg') {
      $inner = $s.Trim([char]0x201C, [char]0x201D, [char]0x2018, [char]0x2019, '"', "'")
      $ss = @($sentRe.Matches($inner) | ForEach-Object { $_.Value.Trim() } | Where-Object { $_ -ne '' })
      for ($k = 1; $k -lt $ss.Count; $k++) {
        $sk = $ss[$k].TrimEnd([char]0x201D, [char]0x2019)
        if ($sk.EndsWith('!') -or $sk.EndsWith('?') -or $sk.TrimEnd('.').EndsWith([string][char]0x2026)) { continue }   # 외침·질문·말줄임은 허용
        $w = $ss[$k].TrimEnd('.', '!', '?', [char]0x2026, ' ', ',', [char]0x201D, [char]0x2019)
        if ($w.Length -eq 0) { continue }
        $ok = $false; foreach ($e in $dlgEnders) { if ($w.EndsWith($e)) { $ok = $true; break } }
        if ($w.EndsWith('거') -or $w.EndsWith('것')) { $ok = $false }
        if (-not $ok) { $issues.Add([pscustomobject]@{ L=$ln; Lv='W'; Cat='대사조각의심'; Txt=$ss[$k]; Hint='대사 도치·조각 아닌지(급박한 외침은 허용)'; Ctx=$s }) }
      }
    }

    # 4) 문장 끝 분류(수치용)
    if ($kind -ne 'narr') { $sents += [pscustomobject]@{ L=$ln; S='|'; K='brk'; T='' }; continue }
    foreach ($m in $sentRe.Matches($s)) {
      $x = $m.Value.Trim(); if ($x -eq '') { continue }
      $w = $x.TrimEnd('.', '!', '?', ' ', [char]0x2026, [char]0x201D, [char]0x2019)
      $k = 'other'
      if ($w.Length -ge 1 -and $w[$w.Length - 1] -eq $DA -and $x.EndsWith('.')) {
        $k = 'pres'
        if ($w.Length -ge 2) { $pc = [int][char]$w[$w.Length - 2]; if ($pc -ne 0xC788 -and $pc -ge 0xAC00 -and $pc -le 0xD7A3 -and (($pc - 0xAC00) % 28) -eq 20) { $k = 'past' } }
      }
      $tail = ''; if ($w.Length -ge 2) { $tail = $w.Substring($w.Length - 2) }
      $sents += [pscustomobject]@{ L=$ln; S=$x; K=$k; T=$tail }
    }
  }

  # ---------- 수치 ----------
  $narr = @($sents | Where-Object { $_.K -ne 'brk' })
  $n = [math]::Max(1, $narr.Count)
  $past = @($narr | Where-Object { $_.K -eq 'past' }).Count
  $pres = @($narr | Where-Object { $_.K -eq 'pres' }).Count
  $daRuns = @(); $pRuns = @(); $same = @(); $cur = @(); $pcr = @()
  for ($i = 0; $i -lt $sents.Count; $i++) {
    $e = $sents[$i]
    if ($e.K -eq 'past' -or $e.K -eq 'pres') { $cur += $e } else { if ($cur.Count -ge 4) { $daRuns += ,@($cur) }; $cur = @() }
    if ($e.K -eq 'past') { $pcr += $e } else { if ($pcr.Count -ge 4) { $pRuns += ,@($pcr) }; $pcr = @() }
    if ($i -ge 2) { $a = $sents[$i-2]; $b = $sents[$i-1]
      if ($a.K -ne 'brk' -and $b.K -ne 'brk' -and $e.K -ne 'brk' -and $e.T -ne '' -and $a.T -eq $b.T -and $b.T -eq $e.T) { $same += $e } }
  }
  if ($cur.Count -ge 4) { $daRuns += ,@($cur) }
  if ($pcr.Count -ge 4) { $pRuns += ,@($pcr) }
  $ci = @($narr | Where-Object { $_.S.TrimEnd('.').EndsWith('이다') }).Count
  $ct = @($narr | Where-Object { $_.S.TrimEnd('.').EndsWith('있다') }).Count
  $cb = @($narr | Where-Object { $_.S.TrimEnd('.').EndsWith('본다') }).Count
  $chc = ([regex]::Matches($t, '한참')).Count
  $swear = ([regex]::Matches($t, '씨발')).Count
  $pp = [math]::Round(100 * $past / $n); $rp = [math]::Round(100 * $pres / $n)

  $gates = @(
    @('글자수', $len, ($len -gt 3000), '>3000'),
    @('과거형%', $pp, ($pp -ge 30 -and $pp -le 43), '30~43'),
    @('현재형%', $rp, ($rp -ge 38 -and $rp -le 54), '38~54'),
    @('다4연속', $daRuns.Count, ($daRuns.Count -eq 0), '0'),
    @('과거4연속', $pRuns.Count, ($pRuns.Count -eq 0), '0'),
    @('SAME3', $same.Count, ($same.Count -eq 0), '0'),
    @('이다', $ci, ($ci -le 10), '<=10'),
    @('있다', $ct, ($ct -le 10), '<=10'),
    @('본다', $cb, ($cb -ge 1 -and $cb -le 3), '1~3'),
    @('한참', $chc, ($chc -le 3), '<=3'),
    @('욕설반복', $swear, ($swear -le 1), '<=1')
  )
  $fails = @($gates | Where-Object { -not $_[2] })
  $eIss = @($issues | Where-Object { $_.Lv -eq 'E' })
  $wIss = @($issues | Where-Object { $_.Lv -eq 'W' })
  $lockTag = ''; if ($locked.ContainsKey($ep)) { $lockTag = ' [확정 회차: 고치지 말고 보고만]' }

  "==== {0}{1}" -f $f.Name, $lockTag
  ($gates | ForEach-Object { $mk = 'O'; if (-not $_[2]) { $mk = 'X' }; '{0}{1}={2}({3})' -f $mk, $_[0], $_[1], $_[3] }) -join '  '
  $verdict = '통과'
  if ($fails.Count -gt 0 -or $eIss.Count -gt 0) { $verdict = '고칠 것 있음'; $allPass = $false }
  "판정: {0} | 수치 미달 {1} | 반드시 고침(E) {2} | 읽고 판단(W) {3}" -f $verdict, $fails.Count, $eIss.Count, $wIss.Count
  if ($Brief) { continue }
  foreach ($r in $daRuns) { "  [수치] 다{0}연속 L{1}-{2}: {3}" -f $r.Count, $r[0].L, $r[$r.Count-1].L, (($r | ForEach-Object { $_.S }) -join ' / ') }
  foreach ($r in $pRuns) { "  [수치] 과거형{0}연속 L{1}-{2}: {3}" -f $r.Count, $r[0].L, $r[$r.Count-1].L, (($r | ForEach-Object { $_.S }) -join ' / ') }
  foreach ($e in $same) { "  [수치] SAME3 L{0} [{1}] {2}" -f $e.L, $e.T, $e.S }
  foreach ($x in ($eIss + $wIss)) { "  [{0}] L{1} {2}: '{3}' → {4}" -f $x.Lv, $x.L, $x.Cat, $x.Txt, $x.Hint }
}
if ($allPass) { "== 전체 판정: 통과" } else { "== 전체 판정: 고칠 것 있음" }
