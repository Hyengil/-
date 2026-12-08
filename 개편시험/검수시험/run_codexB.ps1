$ErrorActionPreference = 'Stop'
$here = 'C:\Users\User\Desktop\노벨피아\집필시스템\개편시험'
$U8 = [Text.Encoding]::UTF8
$j = [IO.File]::ReadAllText('C:\Users\User\Desktop\webnovel_studio_0.8.2\docs\통합프롬프트_2.0\prompt_2.0.ko.json', $U8) | ConvertFrom-Json
$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine('# 공통 지시'); [void]$sb.AppendLine($j.system); [void]$sb.AppendLine()
foreach ($m in 'review','longrun','opening') { [void]$sb.AppendLine("# 작업 지시 ($m)"); [void]$sb.AppendLine($j.modules.$m); [void]$sb.AppendLine() }
[void]$sb.AppendLine('# 이번 작업')
[void]$sb.AppendLine(@'
연재작 《행성 최악의 악당들을 농장으로 잡아왔다》를 작가 지시로 1화부터 다시 쓴 개편판 1~3화를 검수한다. 집필은 다른 모델(Claude)이 했다. 너는 독립 검수자다. 고쳐 쓰지 말고 지적 목록만 낸다.

작가의 개편 지시(이번 원고가 지켜야 할 약속):
1. 주인공(관리자, 1인칭)의 성격을 웹소설에서 흔한 주인공 성격으로 바꿔 감정의 폭을 살린다. 원작의 "관리자는 담담하고 짜증·버럭이 없다"는 규칙은 이번 개편에서 폐기됐다. 감정 표현이 크다는 것 자체는 결함이 아니다. 다만 감정이 근거 없이 튀거나, 같은 감정이 반복되거나, 인물이 흔들려 보이면 지적한다.
2. 잡아 오는 악당마다 한 편의 이야기(옴니버스)로 세운다. 이번 편의 악당은 진무백이다. 그의 서사(피해자, 철학, 뿌리, 꺾이는 방식)가 한 편으로 서는지 본다.
3. 메인은 행성 이야기와 새 인물의 서사다.
4. 초월자 커뮤니티는 문제가 생기면 윤활유, 이야기가 한쪽으로 쏠리면 환기 장치다. 2화의 커뮤니티 장면이 그 역할을 하는지 본다.
5. 범위는 진무백을 잡아 오는 장면까지다.

검수 관점:
- 2.0 검수 모듈의 P0·P1, S1~S4, E1~E5(+높임·말끝 일관성, 사물·인물 지칭 일관성), R1~R4를 적용한다.
- 추가로 초반 배치표(1화 첫 3줄, 1화에 정체·결핍·제목의 약속·첫 사건, 2~3화에 약속을 실제로 돌림·치트 비용)를 기준으로 평가한다.
- 문장 수치(분량, 어미 비율, '~다.' 연속)는 프로그램이 이미 통과시켰으니 세지 않는다.

검수 패널 규칙: 아래 '# 검수 패널' 문서의 1절(모든 검수자가 지킬 것)과 2절(결과 형식)을 지킨다. 3절의 독자 셋(장르 독자, 첫 화 독자, 연속성 독자)을 차례로 수행한다. 한 독자를 끝내고 결과를 적은 뒤 다음 독자로 넘어가고, 앞 독자의 결과에 맞춰 뒤 결과를 바꾸지 않는다. 그다음 2.0 검수 단위(P0~E5, R1~R4)를 수행한다. 마지막에 4절대로 합친다.

출력 형식:
0. 독자별 결과: 장르 독자 / 첫 화 독자(덮는 지점 포함) / 연속성 독자('인물이 아는 것' 표 포함). 각각 2절 표 형식.
1. 반드시 수정 (2절 표 형식, 인용 필수, 중요도 순)
2. 판단 필요 (작가 판단으로 올릴 것)
3. 지키라(손대지 말 것): 이 원고에서 잘된 대사·장면
4. 성공작 기준 평가: 1화를 다 읽은 독자가 2화를 누를 이유, 2화→3화 이유, 3화 뒤 4화 이유를 각각 한 줄로. 그리고 10점 만점 점수(초반 흡입력, 주인공 매력, 악당 서사, 장르 약속)를 근거와 함께.
'@)
[void]$sb.AppendLine()
[void]$sb.AppendLine('# 검수 패널'); [void]$sb.AppendLine([IO.File]::ReadAllText('C:\Users\User\Desktop\노벨피아\집필시스템\규칙\4_검수패널.md', $U8)); [void]$sb.AppendLine()
[void]$sb.AppendLine('# 개편 설계 (작가 지시를 회차 카드로 바꾼 것)')
[void]$sb.AppendLine([IO.File]::ReadAllText((Join-Path $here '설계_개편1~3화.md'), $U8))
foreach ($f in Get-ChildItem (Join-Path $here '검수시험\원고') -Filter '개편*.txt' | Sort-Object Name) {
  [void]$sb.AppendLine("# 원고: $($f.BaseName)")
  [void]$sb.AppendLine([IO.File]::ReadAllText($f.FullName, $U8)); [void]$sb.AppendLine()
}
$rv = Join-Path $here '검수시험'; New-Item -ItemType Directory -Force $rv | Out-Null
$prompt = Join-Path $rv 'codexB_prompt.md'
[IO.File]::WriteAllText($prompt, $sb.ToString(), (New-Object Text.UTF8Encoding $false))
$o = Join-Path $rv 'codexB_결과.md'
$cx = Join-Path $env:APPDATA 'npm\codex.cmd'
$run = Join-Path $env:TEMP 'codex_rundir'; New-Item -ItemType Directory -Force $run | Out-Null
$argList = @('exec','--skip-git-repo-check','--ephemeral','-s','read-only','-C',('"' + $run + '"'),'-o',('"' + $o + '"'),'-')
$p = Start-Process -FilePath $cx -ArgumentList $argList -RedirectStandardInput $prompt -RedirectStandardOutput ($o + '.log') -RedirectStandardError ($o + '.err') -NoNewWindow -Wait -PassThru
"codex exit=$($p.ExitCode)"
