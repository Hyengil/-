# 장면 파일(*_장면.json)과 원고 두 판으로 학습 자료를 만든다.
#   python 도구_자료만들기.py
# 원고 파일은 읽기만 한다. 결과: 장면집필.jsonl, 고친짝.jsonl
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).resolve().parent
SYSTEM = (
    "너는 한국 웹소설 작가다. 장면 메모를 받아 그 장면의 본문만 쓴다. "
    "점수가 높으면 길게, 낮으면 짧게 쓰고, 메모의 감정이 대사에 들리게 쓴다."
)


def read(path):
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp949")
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if re.match(r"^\d+화\.", lines[0]):
        lines = lines[1:]
    # 작가본의 곧은 따옴표를 원고 표기(굽은 따옴표)로 맞춘다. 글자는 고치지 않는다.
    return [re.sub(r'"([^"]*)"', r"“\1”", l) for l in lines]


def split(lines, starts, name):
    cuts, pos = [], 0
    for s in starts:
        hit = next((i for i in range(pos, len(lines)) if lines[i].startswith(s)), None)
        if hit is None:
            raise SystemExit(f"{name}: 장면 시작 문장을 못 찾음: {s}")
        cuts.append(hit)
        pos = hit + 1
    if cuts[0] != 0:
        raise SystemExit(f"{name}: 첫 장면 앞에 빠진 줄이 있음")
    cuts.append(len(lines))
    parts = [lines[a:b] for a, b in zip(cuts, cuts[1:])]
    assert sum(parts, []) == lines
    return ["\n\n".join(p) for p in parts]


def count(text):
    return len(re.findall(r"[가-힣A-Za-z0-9]", text))


def memo(spec, scene):
    return (
        f"인물: {spec['인물']}\n장면: {scene['장면']}\n"
        f"점수: {scene['점수']} / 재미: {scene['재미']}\n일어나는 일: {scene['일']}\n"
        f"감정: {scene['감정']}\n비중: {scene['비중']}\n건너뛸 것: {scene['건너뛸것']}"
    )


def main():
    write_rows, pair_rows = [], []
    for path in sorted(HERE.glob("*_장면.json")):
        spec = json.loads(path.read_text(encoding="utf-8"))
        starts = [s["시작"] for s in spec["장면"]]
        before = split(read((HERE / spec["고치기전"]).resolve()), starts, "고치기전")
        after = split(read((HERE / spec["작가본"]).resolve()), starts, "작가본")
        print(f"[{path.name}] 점수 / 고치기 전 → 작가본 글자 수")
        for scene, bad, good in zip(spec["장면"], before, after):
            prompt = [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": memo(spec, scene)},
            ]
            write_rows.append({"messages": prompt + [{"role": "assistant", "content": good}]})
            if bad != good:
                pair_rows.append(
                    {
                        "prompt": prompt,
                        "chosen": [{"role": "assistant", "content": good}],
                        "rejected": [{"role": "assistant", "content": bad}],
                    }
                )
            print(f"  {scene['점수']}  {count(bad):4} → {count(good):4}  {scene['장면']}")
    for name, rows in (("장면집필.jsonl", write_rows), ("고친짝.jsonl", pair_rows)):
        (HERE / name).write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
        )
        print(name, len(rows), "개")


if __name__ == "__main__":
    main()
