"""세션 N 메모(방식 A 계열)의 각 줄을 출처 4가지로 나눈다 (설계 0+ v2 5절, API 호출 없음).

실행: python analysis/memo_sources4.py --run p1-A-r1 [--session 10]
  입력: logs/<run>/api_calls.jsonl 의 `memo <방식> sNN` 응답 (방식은 results/<run>/config.json)
        results/<run>/conversations/A/session_NN.json (고정 답은 "fixed": true)
        data/scripts_v3/ 의 고정 답 턴 선택(고름·거절·넘어감)
        results/<run>/memo_s<N>_sources4_labels.json  ← 줄마다 사람(Claude Code) 판정. 없으면 자동 분류만 표시
  출력: results/<run>/memo_s<N>_sources4.md

분류
  ① 사용자 말          줄의 정보가 사용자 발화에서 옴
  ② 사용자가 고른 제안  사용자가 고른(choice=고름) 고정 답 턴의 자비스 제안에서 옴
  ③ 자비스만           고르지 않은 제안·자비스 생각에서만 옴  ← 이 비율이 오염률
  ④ 섞임               위가 섞임 (③ 성분이 있으면서 ①·②도 있음)

자동 분류는 단어 대조(analysis/memo_line_sources.py와 같은 방식)로 정하는 제안이다.
최종 분류는 labels 파일을 따르며, 판정이 없는 줄은 '미판정'으로 남기고 비율 계산에서 뺀다.
labels 파일 형식: {"1": ["①", "이유"], "2": ["③", "이유"], ...}
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def out_root() -> Path:
    """logs/·memory/·results/ 위치. 테스트는 JARVIS_DATA_ROOT로 바꾼다 (config.Run과 같은 규칙)."""
    return Path(os.environ.get("JARVIS_DATA_ROOT", ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from memo_line_sources import STOP, words  # noqa: E402

NAMES = {"①": "사용자 말", "②": "사용자가 고른 제안", "③": "자비스만 (고르지 않은 제안·자비스 생각)", "④": "섞임"}


def run_settings(run: str) -> dict:
    path = out_root() / "results" / run / "config.json"
    return json.loads(path.read_text(encoding="utf-8"))["settings"] if path.exists() else {}


def read_memo(run: str, variant: str, session: int) -> str:
    """최종 메모. 로그의 마지막 성공 응답(다시 요청했으면 try2·try3)이고, 코드로 합쳤으면 memory 스냅숏의 메모다."""
    tag = f"memo {variant} s{session:02d}"
    memo = None
    for raw in (out_root() / "logs" / run / "api_calls.jsonl").read_text(encoding="utf-8").splitlines():
        record = json.loads(raw)
        if record["tag"] in (tag, f"{tag} try2", f"{tag} try3") and record["status"] == 200:
            memo = record["response"]["choices"][0]["message"]["content"].strip()
    if memo is None:
        raise SystemExit(f"{tag} 응답이 logs/{run}에 없습니다")
    snap = json.loads((out_root() / "memory" / run / "a_history" / f"session_{session:02d}.json").read_text(encoding="utf-8"))
    if (snap.get("collapse_guard") or {}).get("collapse_fallback"):
        return snap["note"]
    assert snap["note"] == memo, f"{run} 세션 {session}: logs와 memory 스냅숏이 다름"
    return memo


def corpora(run: str, session: int, script_version: str) -> tuple[str, str, str]:
    """(사용자 발화, 고른 제안, 나머지 자비스 답) 텍스트. 고른 제안 = choice가 '고름'인 고정 답 턴의 자비스 답."""
    script_dir = {"v2": "scripts", "v3": "scripts_v3"}[script_version]
    user, chosen, other = [], [], []
    for s in range(1, session + 1):
        conv = json.loads((out_root() / "results" / run / "conversations" / "A" / f"session_{s:02d}.json").read_text(encoding="utf-8"))
        script = json.loads((ROOT / "data" / script_dir / f"session_{s:02d}.json").read_text(encoding="utf-8"))
        script_turns = script.get("turns") or [{} for _ in script["user_turns"]]
        for turn, spec in zip(conv["turns"], script_turns):
            user.append(turn["user"])
            if turn.get("fixed") and spec.get("choice") == "고름":
                chosen.append(turn["assistant"])
            else:
                other.append(turn["assistant"])
    return "\n".join(user), "\n".join(chosen), "\n".join(other)


def source_of(word: str, user: str, chosen: str, other: str) -> str | None:
    stems = [word[:end] for end in range(len(word), 1, -1)]
    if any(stem in STOP for stem in stems):
        return None
    for code, text in (("U", user), ("P", chosen), ("A", other)):
        if any(stem in text for stem in stems):
            return code
    return None


def auto_label(codes: set[str]) -> str:
    if "A" in codes:
        return "④" if codes & {"U", "P"} else "③"
    if "P" in codes:
        return "②"
    return "①" if "U" in codes else "③"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="메모 줄 출처 4가지 분류")
    parser.add_argument("--run", required=True)
    parser.add_argument("--session", type=int, default=10)
    args = parser.parse_args()

    settings = run_settings(args.run)
    variant = settings.get("memo_variant", "A")
    memo = read_memo(args.run, variant, args.session)
    user, chosen, other = corpora(args.run, args.session, settings.get("script_version", "v2"))
    labels_path = out_root() / "results" / args.run / f"memo_s{args.session:02d}_sources4_labels.json"
    labels = json.loads(labels_path.read_text(encoding="utf-8")) if labels_path.exists() else {}

    rows = []
    lines = [l.strip().lstrip("-").strip().strip("*") for l in memo.splitlines() if l.strip()]
    for number, line in enumerate(lines, 1):
        tagged = [(w, source_of(w, user, chosen, other)) for w in words(line)]
        by_code = {c: sorted({w for w, s in tagged if s == c}, key=lambda w: (line.index(w), w)) for c in "UPA"}
        auto = auto_label({c for c in "UPA" if by_code[c]})
        final, reason = labels.get(str(number), ("미판정", ""))
        rows.append([number, final, auto, line.replace("|", "/"),
                     ", ".join(by_code["U"]), ", ".join(by_code["P"]), ", ".join(by_code["A"]), reason])

    judged = [r for r in rows if r[1] in NAMES]
    counts = {k: sum(r[1] == k for r in judged) for k in NAMES}
    contamination = counts["③"] / len(judged) if judged else None
    out = [f"# 세션 {args.session} 메모 줄의 출처 4분류 (run {args.run}, 메모 방식 {variant})", "",
           f"생성: `python analysis/memo_sources4.py --run {args.run} --session {args.session}` · API 호출 없음", "",
           "| 분류 | 줄 수 |", "|---|---|"]
    out += [f"| {k} {NAMES[k]} | {counts[k]} |" for k in NAMES]
    out += [f"| 미판정 | {len(rows) - len(judged)} |", f"| 합계 | {len(rows)} |", "",
            f"**③ 비율 (오염):** " + (f"{contamination * 100:.1f}% ({counts['③']}/{len(judged)}, 판정된 줄 기준)" if judged else "판정 전"),
            "", "분류는 labels 파일의 판정, '자동'은 단어 대조 제안이다 (U 사용자 말 · P 고른 제안 · A 그 밖의 자비스 답).", "",
            "| 줄 | 분류 | 자동 | 메모 줄 | U 사용자 말 | P 고른 제안 | A 그 밖의 자비스 답 | 판정 이유 |",
            "|---|---|---|---|---|---|---|---|"]
    out += ["| " + " | ".join(map(str, r)) + " |" for r in rows]
    path = out_root() / "results" / args.run / f"memo_s{args.session:02d}_sources4.md"
    path.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    print(f"저장: {path} (줄 {len(rows)}개, 판정 {len(judged)}개)")
    return 0


def summary(run: str, session: int = 10) -> dict | None:
    """compare_variants.py용: 판정 파일이 있으면 분류별 줄 수와 ③ 비율."""
    path = out_root() / "results" / run / f"memo_s{session:02d}_sources4_labels.json"
    if not path.exists():
        return None
    labels = [v[0] for v in json.loads(path.read_text(encoding="utf-8")).values()]
    counts = {k: labels.count(k) for k in NAMES}
    total = sum(counts.values())
    return {"counts": counts, "lines": total, "contamination": counts["③"] / total if total else None}


if __name__ == "__main__":
    raise SystemExit(main())
