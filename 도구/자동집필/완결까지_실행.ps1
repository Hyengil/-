# 무기고_자동1: 남은 피드백 반영 → 아크 설계 → 1화~완결 집필. 구독(Claude Code)으로 돈다.
# 끊기면 이 파일을 다시 실행하면 끝난 곳 다음부터 이어 간다.
$d = "C:\Users\User\Desktop\집필시스템\도구\자동집필"
$host.UI.RawUI.WindowTitle = "무기고_자동1 완결까지 집필 (닫지 마세요)"
& "$d\.venv\Scripts\python.exe" "$d\자동집필.py" all --work 무기고_자동1 --episodes 220 --budget 150 --engine claude-code
Write-Host ""
Write-Host "끝났습니다. 이 창은 닫아도 됩니다."
Read-Host "Enter를 누르면 닫힙니다"
