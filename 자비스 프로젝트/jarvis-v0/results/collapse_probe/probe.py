"""메모 붕괴 분석 2: 재현 실험 (API 호출). 붕괴 6건의 메모 요청을 logs의 요청과 글자까지 같게 각 5번 다시 보낸다.

실행: python results/collapse_probe/probe.py
- 요청 본문은 logs/<run>/api_calls.jsonl의 해당 메모 요청(성공한 마지막 시도)을 그대로 쓴다. 한 글자도 바꾸지 않는다.
- 429·5xx만 같은 요청으로 재시도한다. 답이 길이 한도에 걸려도 한도를 늘려 다시 보내지 않는다.
- 저장: results/collapse_probe/api_calls.jsonl (원문), probe_results.json, probe.md. 기존 실행 폴더는 건드리지 않는다.
- 이어서 실행: 이미 받은 (건, 회차)는 건너뛴다.
붕괴 판정(제안 기준과 같음): 새 메모 글자 수 ÷ [기존 메모] 글자 수 < 0.7
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from groq_client import GroqClient, parse_completion  # noqa: E402

CASES = [("p1-A-r2", "A", 7), ("p1-AR1", "A-R1", 7), ("p1-A2", "A2", 4), ("p1-A2", "A2", 7),
         ("p1-AR3", "A-R3", 10), ("p1-A3", "A3", 10)]
REPEATS = 5
THRESHOLD = 0.7


class ProbeRun:
    """GroqClient가 로그를 쓸 위치만 정해 주는 가짜 실행 (config.json을 만들지 않는다)."""
    api_log_path = HERE / "api_calls.jsonl"
    system_prompt_log_path = HERE / "system_prompts.jsonl"


def logged_request(run: str, variant: str, session: int) -> dict:
    tag = f"memo {variant} s{session:02d}"
    hits = [json.loads(l) for l in (ROOT / f"logs/{run}/api_calls.jsonl").read_text(encoding="utf-8").splitlines()
            if json.loads(l)["tag"] == tag and json.loads(l)["status"] == 200]
    return hits[-1]["request"]


def old_memo(request: dict) -> str:
    text = request["messages"][1]["content"]
    return text.split("[기존 메모]\n", 1)[1].split("\n\n[오늘 대화]", 1)[0]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    results_path = HERE / "probe_results.json"
    results = json.loads(results_path.read_text(encoding="utf-8")) if results_path.exists() else {}
    client = GroqClient(ProbeRun())
    for run, variant, session in CASES:
        key = f"{run} s{session:02d}"
        request = logged_request(run, variant, session)
        old_len = len(old_memo(request))
        for i in range(1, REPEATS + 1):
            if any(r["repeat"] == i for r in results.get(key, [])):
                continue
            body = client._post_until_ok(f"probe {key} #{i}", json.loads(json.dumps(request)))
            new = body.content.strip()
            ratio = len(new) / old_len
            results.setdefault(key, []).append({
                "repeat": i, "new_chars": len(new), "old_chars": old_len, "ratio": round(ratio, 3),
                "collapse": ratio < THRESHOLD, "finish": body.finish_reason, "lines": len([l for l in new.splitlines() if l.strip()]),
                "prompt_tokens": body.prompt_tokens, "completion_tokens": body.completion_tokens,
                "reasoning_tokens": body.reasoning_tokens, "memo": new,
            })
            results_path.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
            print(f"{key} #{i}: 비율 {ratio:.3f} {'붕괴' if ratio < THRESHOLD else '정상'} ({body.finish_reason})", flush=True)

    out = ["# 메모 붕괴 분석 2 — 재현 실험", "", "생성: `python results/collapse_probe/probe.py` (원래 요청을 글자까지 같게 각 5번)", "",
           f"붕괴 판정: 새 메모 글자 수 ÷ 기존 메모 글자 수 < {THRESHOLD}", "",
           "| 건 | 원래 비율 | 5번 중 붕괴 | 다시 보낸 5번의 비율 | 길이 한도에 걸림 |", "|---|---|---|---|---|"]
    history = {f"{r['run']} s{int(r['session']):02d}": r for r in
               __import__("csv").DictReader((HERE / "history.csv").open(encoding="utf-8-sig"))}
    total = 0
    for run, _, session in CASES:
        key = f"{run} s{session:02d}"
        rs = sorted(results[key], key=lambda r: r["repeat"])
        n = sum(r["collapse"] for r in rs)
        total += n
        out.append(f"| {key} | {history[key]['char_ratio']} | {n}/5 | {', '.join(str(r['ratio']) for r in rs)} | "
                   f"{sum(r['finish'] == 'length' for r in rs)} |")
    out += ["", f"**합계: 30번 중 {total}번 붕괴**"]
    (HERE / "probe.md").write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(out))


main()
