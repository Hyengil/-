param([string]$Base, [string]$Patch, [string]$OutDir)
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding $false
$b = [IO.File]::ReadAllText($Base, [Text.Encoding]::UTF8) | ConvertFrom-Json
$p = [IO.File]::ReadAllText($Patch, [Text.Encoding]::UTF8) | ConvertFrom-Json

$b.version = $p.version
$b.title = $p.title
$b.system = $p.system

# modules
foreach ($m in $p.modules_new.PSObject.Properties) { $b.modules | Add-Member -NotePropertyName $m.Name -NotePropertyValue $m.Value -Force }
foreach ($m in $p.modules_append.PSObject.Properties) {
  $old = $b.modules.($m.Name)
  if ($null -eq $old) { throw "missing module $($m.Name)" }
  $b.modules.($m.Name) = $old.TrimEnd() + "`n" + $m.Value
}
# routes
foreach ($r in $p.routes_add.PSObject.Properties) {
  $cur = @($b.routes.($r.Name))
  if ($cur.Count -eq 0 -or $null -eq $cur[0]) { throw "missing route $($r.Name)" }
  foreach ($x in $r.Value) { if ($cur -notcontains $x) { $cur += $x } }
  $b.routes.($r.Name) = $cur
}
# runtime
foreach ($k in $p.runtime_add.PSObject.Properties) { $b.runtime_contract | Add-Member -NotePropertyName $k.Name -NotePropertyValue $k.Value -Force }
$b | Add-Member -NotePropertyName claude_cards -NotePropertyValue $p.claude_cards -Force
$b.development_stages = @($b.development_stages) + $p.development_stage_add
$b.integration = @($b.integration) + @($p.integration_add)
$b | Add-Member -NotePropertyName changelog_2_0 -NotePropertyValue $p.changelog_2_0 -Force

$json = $b | ConvertTo-Json -Depth 30
$bs = [string][char]92
foreach ($pair in @(@('u003c',60), @('u003e',62), @('u0027',39), @('u0026',38))) { $json = $json.Replace($bs + $pair[0], [string][char]$pair[1]) }
$jsonPath = Join-Path $OutDir 'prompt_2.0.ko.json'
[IO.File]::WriteAllText($jsonPath, $json, $utf8)

# paste file
$L = $p.paste
$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine("# " + $L.title); [void]$sb.AppendLine()
[void]$sb.AppendLine($L.intro); [void]$sb.AppendLine()
[void]$sb.AppendLine("## " + $L.system_heading); [void]$sb.AppendLine()
[void]$sb.AppendLine('```text'); [void]$sb.AppendLine($b.system); [void]$sb.AppendLine('```'); [void]$sb.AppendLine()
[void]$sb.AppendLine("## " + $L.routes_heading); [void]$sb.AppendLine()
[void]$sb.AppendLine("| " + $L.routes_col1 + " | " + $L.routes_col2 + " |"); [void]$sb.AppendLine("|---|---|")
foreach ($r in $b.routes.PSObject.Properties) { [void]$sb.AppendLine("| " + $r.Name + " | " + ((@($r.Value) | ForEach-Object { '`' + $_ + '`' }) -join ' + ') + " |") }
[void]$sb.AppendLine()
[void]$sb.AppendLine("## " + $L.modules_heading); [void]$sb.AppendLine()
foreach ($m in $b.modules.PSObject.Properties) {
  [void]$sb.AppendLine("### " + $m.Name); [void]$sb.AppendLine()
  [void]$sb.AppendLine('```text'); [void]$sb.AppendLine($m.Value); [void]$sb.AppendLine('```'); [void]$sb.AppendLine()
}
[IO.File]::WriteAllText((Join-Path $OutDir $L.file), $sb.ToString(), $utf8)
"json chars: " + $json.Length
"modules: " + (($b.modules.PSObject.Properties.Name) -join ', ')
