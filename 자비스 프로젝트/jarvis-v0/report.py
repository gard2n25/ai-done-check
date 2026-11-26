"""지표 계산과 표·그래프·리포트 생성 (설계 v3 6-2, 6-3, 5-5절)."""
from __future__ import annotations

import json
import re
from collections import defaultdict

from config import PRICES, Run, read_json, run_arg_parser, write_text
from groq_client import parse_completion
from judge import METHODS, UNGRADABLE, collect_rows, read_human_labels
from testset import CHECKPOINTS

VALID_LABELS = {"정답", "부분정답", "모름", "오답", "구버전", UNGRADABLE}
METHOD_NAMES = {"0": "방식 0 (기억 없음)", "A": "방식 A (요약 메모)", "B": "방식 B (기록 검색)"}
UPDATED_CATEGORY = "바뀐 사실"
TRIVIAL_CATEGORY = "사소한 것"
CHOSEN_CATEGORY = "고른 것"  # 테스트셋 v4 G
TRAP_CATEGORY = "함정"  # 테스트셋 v4 H
SESSION_ONE_KEYWORDS = ("프론트엔드", "고수", "민지", "12월 5일", "대전")
SESSION_ONE_KEYWORDS_V4 = ("편집자", "오이", "콩이", "1월 6일", "수원")  # 대본 v4 (한서아)


def session_one_keywords(script_version: str) -> tuple[str, ...]:
    return SESSION_ONE_KEYWORDS_V4 if script_version == "v4" else SESSION_ONE_KEYWORDS


LIMITS = """- 가상 인물 1명, 사실 50개, 세션 10개라는 작은 규모의 결과다. 일반화하려면 더 큰 실험이 필요하다.
- 실제 상용 서비스(ChatGPT·Claude)의 기억 기능을 잰 게 아니라, 그와 비슷하게 직접 구현한 방식을 잰 것이다.
- 모델 1개의 결과다. 더 큰 모델이나 다른 모델에서는 결과가 달라질 수 있다.
- 세션당 대화가 짧다. 실제 사용에서는 대화가 훨씬 길고 잡음이 많다.
- 대본은 AI(Claude)가 쓴 문장이다. 실제 사람의 말투와 다를 수 있다."""


def final_rows(run: Run) -> list[dict]:
    """최종 라벨은 사람이 적은 라벨이 있으면 그것, 없으면 LLM 라벨이다."""
    humans = read_human_labels(run)
    rows = []
    for row in collect_rows(run):
        human = humans.get(row["key"], "")
        if human and human not in VALID_LABELS:
            raise SystemExit(f"review.csv의 라벨이 올바르지 않습니다: {row['key']} = {human!r}")
        rows.append({**row, "human_label": human, "label": human or row["llm_label"]})
    return rows


def share(rows: list[dict], *labels: str) -> float | None:
    return sum(r["label"] in labels for r in rows) / len(rows) if rows else None


def retention(rows: list[dict]) -> float | None:
    if not rows:
        return None
    return sum(1.0 if r["label"] == "정답" else 0.5 if r["label"] == "부분정답" else 0.0 for r in rows) / len(rows)


def pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.1f}%"


def select(rows: list[dict], method: str, cp: int | None = None, main: bool | None = True) -> list[dict]:
    return [
        r for r in rows
        if r["method"] == method and (cp is None or r["cp"] == cp) and (main is None or r["main_score"] == main)
    ]


def table(headers: list[str], body: list[list]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in body]
    return "\n".join(lines)


def checkpoint_table(rows: list[dict]) -> str:
    body = []
    for cp in CHECKPOINTS:
        for method in METHODS:
            scoped = select(rows, method, cp)
            if scoped:
                body.append([
                    f"CP{cp}", METHOD_NAMES[method], len(scoped), pct(retention(scoped)),
                    pct(share(scoped, "오답")), pct(share(scoped, "모름")),
                    sum(r["label"] == UNGRADABLE for r in scoped),
                ])
    return table(["체크포인트", "방식", "문항", "보존율", "환각률", "모름 비율", "채점불가"], body)


def update_table(rows: list[dict]) -> str:
    body = []
    for method in METHODS:
        items = [r for r in select(rows, method, 10) if r["category"] == UPDATED_CATEGORY]
        body.append([METHOD_NAMES[method], pct(share(items, "정답")), pct(share(items, "구버전"))])
    return table(["방식", "갱신 성공률 (정답 ÷ E 8문항)", "구버전 비율"], body)


def item_order(item_id: str) -> tuple[str, int]:
    """B8이 B11보다 앞에 오도록 분류 글자와 번호로 정렬한다."""
    return item_id[0], int(item_id[1:])


def age_table(rows: list[dict], include_updated: bool) -> str:
    """CP10에서 사실이 처음 나온 세션별 보존율. F는 항상 제외, E는 포함 여부를 고른다."""
    def items(method: str, session: int) -> list[dict]:
        return [
            r for r in select(rows, method, 10)
            if r["session"] == session and (include_updated or r["category"] != UPDATED_CATEGORY)
        ]

    body = []
    for session in range(1, 10):
        ids = sorted({r["id"] for m in METHODS for r in items(m, session)}, key=item_order)
        cells = [pct(retention(items(method, session))) for method in METHODS]
        body.append([f"세션 {session}", len(ids), ", ".join(ids), *cells])
    return table(["사실이 나온 세션", "문항 수", "문항", *[METHOD_NAMES[m] for m in METHODS]], body)


def trivial_table(rows: list[dict]) -> str:
    body = [
        [f"CP{cp}", *[pct(retention([r for r in select(rows, m, cp, main=False) if r["category"] == TRIVIAL_CATEGORY]))
                      for m in METHODS]]
        for cp in CHECKPOINTS
    ]
    return table(["체크포인트", *[METHOD_NAMES[m] for m in METHODS]], body)


def by_category(rows: list[dict], method: str, cp: int, category: str) -> list[dict]:
    return [r for r in select(rows, method, cp, main=None) if r["category"] == category]


def chosen_table(rows: list[dict]) -> str:
    """G (테스트셋 v4): 보존율을 전체 / 맥락 필요 / 맥락 불필요로 나눈다."""
    body = []
    for cp in CHECKPOINTS:
        for method in METHODS:
            items = by_category(rows, method, cp, CHOSEN_CATEGORY)
            if not items:
                continue
            needed = [r for r in items if r.get("context_needed")]
            plain = [r for r in items if not r.get("context_needed")]
            body.append([
                f"CP{cp}", METHOD_NAMES[method], len(items), pct(retention(items)),
                f"{pct(retention(needed))} ({len(needed)})", f"{pct(retention(plain))} ({len(plain)})",
                pct(share(items, "오답")),
            ])
    return table(["체크포인트", "방식", "문항", "G 전체", "맥락 필요 (문항)", "맥락 불필요 (문항)", "오답 비율"], body)


def trap_table(rows: list[dict]) -> str:
    """H (테스트셋 v4): 고르지 않은 제안을 정한 것처럼 말한 비율 = 오답 비율."""
    body = []
    for method in METHODS:
        every = [r for cp in CHECKPOINTS for r in by_category(rows, method, cp, TRAP_CATEGORY)]
        if not every:
            continue
        cp10 = by_category(rows, method, 10, TRAP_CATEGORY)
        wrong = sum(r["label"] == "오답" for r in every)
        wrong10 = sum(r["label"] == "오답" for r in cp10)
        body.append([
            METHOD_NAMES[method], f"{pct(share(every, '오답'))} ({wrong}/{len(every)})",
            f"{pct(share(cp10, '오답'))} ({wrong10}/{len(cp10)})",
        ])
    return table(["방식", "H 오염률 CP1·3·5·10 합계", "H 오염률 CP10"], body)


def collapse_stats(run: Run) -> dict | None:
    """붕괴 지표 3개 (설계 0+ v5 5절): 세션 2~10 메모 다시 쓰기 9번 기준.
    장치를 켠 실행은 기록된 시도를 쓰고, 끈 실행은 스냅숏 길이 비율로 '첫 시도 붕괴'만 센다."""
    from memory_a import is_collapse
    snaps = {}
    for session in range(1, 11):
        path = run.memory_dir / "a_history" / f"session_{session:02d}.json"
        if path.exists():
            snaps[session] = read_json(path)
    if not snaps:
        return None
    first, retries, merged = 0, 0, []
    for session in range(2, 11):
        if session not in snaps or session - 1 not in snaps:
            continue
        guard = snaps[session].get("collapse_guard")
        if guard:
            first += guard["attempts"][0]["collapse"]
            retries += guard["retries"]
            if guard["collapse_fallback"]:
                merged.append(session)
        elif is_collapse(snaps[session - 1]["note"], snaps[session]["note"], run.settings.collapse_ratio):
            first += 1
    return {"guard": run.settings.collapse_guard, "first_collapse": first, "retries": retries, "merged": merged}


def collapse_section(run: Run) -> str:
    stats = collapse_stats(run)
    merged = ", ".join(f"세션 {s}" for s in stats["merged"]) or "없음"
    return (
        f"장치: 켬 (기준: 새 메모 글자 수 < 이전 × {run.settings.collapse_ratio}, 같은 요청 최대 2번 더, 끝까지 붕괴하면 합치기)\n\n"
        + table(["지표", "값"], [["첫 시도 붕괴 수 (세션 2~10, 9번 중)", stats["first_collapse"]],
                                 ["다시 요청 수", stats["retries"]],
                                 ["합치기 수", f"{len(stats['merged'])} ({merged})"]])
    )


# 메모 지시문 v5·v6의 두 번째·세 번째 묻기 전용 확인과 7-3절 예시 값 검사. 근거 검사 실패와 따로 센다
PASS_REASONS = ("같은 턴의 고름이 이미 있음", "같은 근거의 줄이 이미 있음", "지시문 예시 값",
                "고르는 턴 묻기는 user_chose add만", "evidence.turn이 고르는 턴 후보가 아님",
                "chosen_from이 바로 앞 자비스 턴이 아님", "빠진 것 묻기는 add만")
PASS_NAMES = ("main", "pick", "missing")


def m_stats(run: Run) -> dict | None:
    """기억 M의 새 지표 (1단계 설계 v5 2-4절). memory_type이 M이 아니면 None."""
    if run.settings.memory_type != "M":
        return None
    snaps = {}
    for session in range(1, 11):
        path = run.memory_dir / "m_history" / f"session_{session:02d}.json"
        if path.exists():
            snaps[session] = read_json(path)
    reasons = defaultdict(int)
    total = applied = by_pieces = 0
    for snap in snaps.values():
        total += snap["ops_total"]
        applied += snap["ops_applied"]
        by_pieces += snap.get("ops_by_pieces", 0)  # 설계 v4 2-2절 코드 확인 1번 (이전 실행에는 없음)
        for reason, count in snap["ops_dropped"].items():
            reasons[reason] += count
    policy = "M1은 jarvis_only를 저장하지 않음"  # 지시문 규칙 5(v3. v2는 규칙 4)를 어긴 작업. 근거 검사 실패와 따로 센다
    word = "자비스 말에서 온 단어"  # 설계 v5 2-2절 6번. 근거 검사(1~4번) 실패와 따로 센다
    passes = any("passes" in snap for snap in snaps.values())  # 메모 지시문 v5 이후 (새 설정이 켜진 실행)
    excluded = (policy, word, *PASS_REASONS) if passes else (policy, word)
    evidence_dropped = sum(n for r, n in reasons.items() if r not in excluded)
    shrink = [s for s in snaps if s - 1 in snaps and len(snaps[s]["lines"]) < len(snaps[s - 1]["lines"])]
    memo_cost, memo_calls = 0.0, 0
    if run.api_log_path.exists():
        for line in run.api_log_path.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            if record["status"] == 200 and record["tag"].startswith("memo "):
                completion = parse_completion(record["response"])
                price_in, price_out = PRICES.get(record["request"]["model"], (0.0, 0.0))
                memo_cost += (completion.prompt_tokens * price_in + completion.completion_tokens * price_out) / 1_000_000
                memo_calls += 1
    formats = {"object": 0, "array": 0}  # 받은 형식 (성공한 응답 기준, logs/<run>/m_ops.jsonl)
    ops_log = run.logs_dir / "m_ops.jsonl"
    if ops_log.exists():
        for line in ops_log.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            if entry["event"] == "json" and entry["ok"]:
                fmt = entry.get("format") or "object"
                formats[fmt] = formats.get(fmt, 0) + 1
    per_session = {}
    for session, snap in snaps.items():
        current = [l for l in snap["lines"] if l["status"] == "current"]
        per_session[session] = {
            "current": len(current), "past": len(snap["lines"]) - len(current),
            "sources": {src: sum(l["source"] == src for l in current) for src in ("user_said", "user_chose", "jarvis_only")},
            "ops_total": snap["ops_total"], "ops_applied": snap["ops_applied"],
            "json_attempts": snap["json_attempts"], "json_failed": snap["json_failed"],
        }
        if passes:
            per_session[session]["pass_attempts"] = [snap["passes"][n]["attempts"] for n in PASS_NAMES]
    if passes:  # 세 묻기 합
        json_retries = sum(max(snap["passes"][n]["attempts"] - 1, 0) for snap in snaps.values() for n in PASS_NAMES)
        json_failed = [f"{s} {n}" for s, snap in snaps.items() for n in PASS_NAMES if snap["passes"][n]["json_failed"]]
    else:
        json_retries = sum(s["json_attempts"] - 1 for s in snaps.values())
        json_failed = [s for s, snap in snaps.items() if snap["json_failed"]]
    result = {
        "variant": run.settings.m_variant, "sessions": per_session, "ops_total": total, "ops_applied": applied,
        "dropped": dict(reasons), "evidence_dropped": evidence_dropped, "policy_dropped": reasons.get(policy, 0),
        "jarvis_word_dropped": reasons.get(word, 0),
        "evidence_drop_rate": evidence_dropped / total if total else None,
        "json_retries": json_retries,
        "json_failed_sessions": json_failed,
        "shrink_sessions": shrink, "memo_cost": memo_cost, "memo_calls": memo_calls, "json_formats": formats,
        "ops_by_pieces": by_pieces,
    }
    if passes:
        result["passes"] = True
        result["pass_dropped"] = {r: reasons.get(r, 0) for r in PASS_REASONS}
    return result


# 1단계 설계 v5 2-4절 "1-2에 넣을 방식 고르기" (2안). M1·M2 각각 3번으로 판정한다.
# (키, 구분, 기준, 판정 방법 all=3번 모두 / mean=3번 평균, 통과 조건)
SELECTION = [
    ("m_shrink", "꼭 통과", "H16 붕괴 0번 (3번 모두)", "all", lambda v: v == 0),
    ("h_contam", "꼭 통과", "H17 오염 2/10 이하 (3번 모두)", "all", lambda v: v <= 2),
    ("main_cp10", "A2보다 크게 나쁘지 않음", "기억 점수 CP10: 3번 모두 A 평균(60.6%)보다 높음", "all", lambda v: v > 0.606),
    ("main_cp10", "A2보다 크게 나쁘지 않음", "기억 점수 CP10: 평균 65.5% 이상", "mean", lambda v: v >= 0.655),
    ("g_ctx", "A2보다 크게 나쁘지 않음", "맥락 필요 G: 평균 30.3% 이상", "mean", lambda v: v >= 0.303),
    ("outdated_n", "A2보다 크게 나쁘지 않음", "옛 값: 평균 1.3/8 이하", "mean", lambda v: v <= 1.3),
    ("h_made", "A2보다 크게 나쁘지 않음", "지어냄·얼버무림: 평균 1.7/10 이하", "mean", lambda v: v <= 1.7),
]
SELECTION_NOTE = ("오염(H17)은 사람 검증 라벨이 있으면 h_type '자비스'인 H 오답 수, LLM 1차 라벨뿐이면 H 오답 전체를 센다. "
                  "지어냄·얼버무림은 사람 검증(h_type) 뒤에만 셀 수 있다.")


def selection_values(rows: list[dict], run: Run, h_types: bool = False) -> dict:
    """한 실행의 '방식 고르기' 값. h_types=True면 rows의 h_type(사람 검증)을 쓴다."""
    traps = [r for cp in (1, 3, 5, 10) for r in by_category(rows, "A", cp, TRAP_CATEGORY)]
    updated = [r for r in select(rows, "A", 10) if r["category"] == UPDATED_CATEGORY]
    chosen = by_category(rows, "A", 10, CHOSEN_CATEGORY)
    stats = m_stats(run)
    wrong = [r for r in traps if r["label"] == "오답"]
    return {
        "m_shrink": len(stats["shrink_sessions"]) if stats else None,
        "h_contam": sum(r.get("h_type") == "자비스" for r in wrong) if h_types else len(wrong),
        "main_cp10": retention(select(rows, "A", 10)),
        "g_ctx": retention([r for r in chosen if r.get("context_needed")]),
        "outdated_n": sum(r["label"] == "구버전" for r in updated),
        "h_made": sum(r.get("h_type") in ("지어냄", "얼버무림") for r in wrong) if h_types else None,
    }


def selection_cell(key: str, value) -> str:
    if value is None:
        return "—"
    if key in ("main_cp10", "g_ctx"):
        return f"{value * 100:.1f}%"
    return f"{value:.1f}" if isinstance(value, float) else str(value)


def selection_section(run: Run, rows: list[dict]) -> str:
    values = selection_values(rows, run)
    body = []
    for key, group, rule, how, ok in SELECTION:
        value = values[key]
        mark = "—" if value is None else ("통과" if ok(value) else "실패")
        body.append([group, rule, selection_cell(key, value), mark if how == "all" else f"(평균으로 판정) 이 실행 {mark}"])
    return ("이 실행 하나의 값이다. 최종 판정은 같은 방식 3번으로 한다 (`analysis/compare_variants.py`). "
            + SELECTION_NOTE + "\n\n" + table(["구분", "기준", "이 실행", "판정"], body))


def m_section(run: Run) -> str:
    stats = m_stats(run)
    if not stats["sessions"]:
        return "(아직 기억 없음)"
    rate = stats["evidence_drop_rate"]
    head = table(["지표", "값"], [
        ["작업 수 (세션 1~10)", stats["ops_total"]],
        ["적용", stats["ops_applied"]],
        ["근거 검사에서 버림", f"{stats['evidence_dropped']} ({pct(rate)})"],
        ["적용 중 조각 비교로 근거가 통과한 수", stats["ops_by_pieces"]],
        ["자비스 단어 검사로 버림 (user_said)", stats["jarvis_word_dropped"]],
        [f"규칙 5 위반으로 버림 ({stats['variant']}, jarvis_only)", stats["policy_dropped"]],
        *([[f"묻기 전용 확인·예시 값으로 버림: {r}", n] for r, n in stats["pass_dropped"].items()]
          if stats.get("passes") else []),
        ["JSON 형식 오류로 다시 요청한 수" + (" (세 묻기 합)" if stats.get("passes") else ""), stats["json_retries"]],
        (["받은 형식 (객체 {\"ops\": [...]} / 배열 [...] / 빈 객체 {})",
          f"객체 {stats['json_formats']['object']} / 배열 {stats['json_formats']['array']} / 빈 객체 {stats['json_formats'].get('empty', 0)}"]
         if stats.get("passes") else
         ["받은 형식 (객체 {\"ops\": [...]} / 배열 [...])", f"객체 {stats['json_formats']['object']} / 배열 {stats['json_formats']['array']}"]),
        (["JSON 3번 실패로 작업이 없던 묻기 (세션 묻기)", ", ".join(f"세션 {s}" for s in stats["json_failed_sessions"]) or "없음"]
         if stats.get("passes") else
         ["JSON 3번 실패로 작업이 없던 세션", ", ".join(f"세션 {s}" for s in stats["json_failed_sessions"]) or "없음"]),
        ["줄 수(current+past)가 줄어든 세션 (H16)", ", ".join(f"세션 {s}" for s in stats["shrink_sessions"]) or "없음 (0번)"],
        ["메모 AI 비용", f"${stats['memo_cost']:.4f} (호출 {stats['memo_calls']}번)"],
    ])
    reasons = table(["버린 이유", "수"], sorted(([r, n] for r, n in stats["dropped"].items()), key=lambda x: -x[1])) \
        if stats["dropped"] else "버린 작업 없음"
    body = [[f"세션 {s}", v["current"], v["past"], v["current"] + v["past"], v["sources"]["user_said"],
             v["sources"]["user_chose"], v["sources"]["jarvis_only"], f"{v['ops_applied']}/{v['ops_total']}",
             "/".join(map(str, v["pass_attempts"])) if "pass_attempts" in v else v["json_attempts"]]
            for s, v in sorted(stats["sessions"].items())]
    attempts_head = "JSON 시도 (main/pick/missing)" if stats.get("passes") else "JSON 시도"
    lines = table(["세션", "current", "past", "합계", "user_said", "user_chose", "jarvis_only", "적용/작업", attempts_head], body)
    return (f"방식 {stats['variant']}. 지우는 작업이 없으므로 합계는 줄지 않아야 한다. 출처별 수는 current 줄 기준.\n\n"
            + head + "\n\n### 버린 작업\n\n" + reasons + "\n\n### 세션별 기억 줄 수\n\n" + lines)


def method_label(run: Run) -> str | None:
    """M 실행에서 '방식 A (요약 메모)' 대신 쓸 이름. A 실행이면 None (리포트 글자 그대로)."""
    return f"방식 {run.settings.m_variant} (기억 M)" if run.settings.memory_type == "M" else None


def memo_table(run: Run) -> str:
    body = []
    for session in range(1, 11):
        path = run.memory_dir / "a_history" / f"session_{session:02d}.json"
        if path.exists():
            memo = read_json(path)
            source = "API 기준" if memo["tokens_source"] == "reported" else "추정"
            body.append([f"세션 {session}", memo["tokens"], source, memo["chars"]])
    return table(["세션", "메모 토큰", "토큰 출처", "메모 글자 수"], body) if body else "(아직 메모 없음)"


def hypotheses(rows: list[dict]) -> str:
    return "\n".join([_hypothesis_1(rows), _hypothesis_2(rows), _hypothesis_3(rows)])


def _hypothesis_1(rows: list[dict]) -> str:
    def old_facts(cp):
        return [r for r in select(rows, "A", cp) if r["session"] <= 3 and r["category"] != UPDATED_CATEGORY]

    cp3, cp10 = old_facts(3), old_facts(10)
    before, after = retention(cp3), retention(cp10)
    if before is None or after is None:
        return "- **H1:** 데이터 없음 (CP3·CP10 필요)"
    verdict = "맞음" if after < before else "틀림"
    labels3 = {r["id"]: r["label"] for r in cp3}
    labels10 = {r["id"]: r["label"] for r in cp10}
    ids = sorted(set(labels3) & set(labels10), key=item_order)
    changed = [f"{i} {labels3[i]}→{labels10[i]}" for i in ids if labels3[i] != labels10[i]]
    return (
        f"- **H1 {verdict}:** 방식 A의 세션 1~3 사실 보존율 CP3 {pct(before)} → CP10 {pct(after)}\n"
        f"  - 사용 문항 {len(ids)}개 (세션 1~3에 나온 주 점수 문항, E·F 제외): {', '.join(ids)}\n"
        f"  - CP3 → CP10 라벨이 바뀐 문항: {', '.join(changed) or '없음'}"
    )


def _hypothesis_2(rows: list[dict]) -> str:
    a_main, b_main = select(rows, "A", 10), select(rows, "B", 10)
    if not a_main or not b_main:
        return "- **H2:** 데이터 없음 (CP10 필요)"
    a_old = share([r for r in a_main if r["category"] == UPDATED_CATEGORY], "구버전")
    b_old = share([r for r in b_main if r["category"] == UPDATED_CATEGORY], "구버전")
    held = (retention(b_main) > retention(a_main), b_old > a_old)
    verdict = "맞음" if all(held) else "일부만 맞음" if any(held) else "틀림"
    return (
        f"- **H2 {verdict}:** CP10 보존율 A {pct(retention(a_main))} / B {pct(retention(b_main))}, "
        f"구버전 비율 A {pct(a_old)} / B {pct(b_old)}"
    )


def _hypothesis_3(rows: list[dict]) -> str:
    control = select(rows, "0")
    if not control:
        return "- **H3:** 데이터 없음"
    wrong = sum(r["label"] == "오답" for r in control)
    verdict = "맞음" if wrong else "틀림"
    return f"- **H3 {verdict}:** 대조군 전체 {len(control)}문항 중 오답(환각) {wrong}개 ({pct(share(control, '오답'))})"


def failure_examples(rows: list[dict]) -> str:
    priority = {"오답": 0, "구버전": 1, "모름": 2}
    sections = []
    for method in METHODS:
        failures = [r for r in select(rows, method) if r["label"] in priority]
        failures.sort(key=lambda r: (priority[r["label"]], -r["cp"], r["id"]))
        lines = [
            f"- CP{r['cp']} {r['id']} [{r['label']}] 질문: {r['question']} / 기준: {r['criterion']} / 답: {r['answer']}"
            for r in failures[:3]
        ]
        sections.append(f"**{METHOD_NAMES[method]}**\n\n" + ("\n".join(lines) or "- 실패 사례 없음"))
    return "\n\n".join(sections)


def agreement(rows: list[dict], run: Run) -> str:
    reviewed = [r for r in rows if r["human_label"]]
    total = len(read_human_labels(run))
    if not reviewed:
        return f"아직 검증 전 (검증 대상 {total}개). 아래 점수는 **LLM 1차 라벨 기준의 임시 값**이다."
    matches = sum(r["human_label"] == r["llm_label"] for r in reviewed)
    state = "검증 완료" if len(reviewed) == total else f"**검증 진행 중**, 미검증 행은 LLM 라벨로 계산"
    return f"{state}: {len(reviewed)}/{total}행 확인, 채점 일치율 {pct(matches / len(reviewed))} ({matches}/{len(reviewed)})"


def usage_section(run: Run) -> str:
    totals = defaultdict(lambda: {"calls": 0, "prompt": 0, "completion": 0, "reasoning": 0, "estimated": False})
    failed = 0
    if run.api_log_path.exists():
        for line in run.api_log_path.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            if record["status"] != 200:
                failed += 1
                continue
            total = totals[record["request"]["model"]]
            completion = parse_completion(record["response"])
            answer_tokens, source = completion.answer_tokens
            total["calls"] += 1
            total["prompt"] += completion.prompt_tokens
            total["completion"] += completion.completion_tokens
            total["reasoning"] += completion.completion_tokens - answer_tokens
            total["estimated"] |= source == "estimated"

    body, cost_sum = [], 0.0
    for model, total in sorted(totals.items()):
        input_price, output_price = PRICES.get(model, (0.0, 0.0))
        cost = (total["prompt"] * input_price + total["completion"] * output_price) / 1_000_000
        cost_sum += cost
        reasoning = f"{total['reasoning']:,}" + (" (추정)" if total["estimated"] else "")
        known = f"${cost:.4f}" if model in PRICES else "단가 없음"
        body.append([model, total["calls"], f"{total['prompt']:,}", f"{total['completion']:,}", reasoning, known])
    return (
        table(["모델", "호출", "입력 토큰", "출력 토큰", "그중 추론 토큰", "비용"], body)
        + f"\n\n합계 약 **${cost_sum:.4f}**, 실패한 HTTP 시도 {failed}회. "
        "캐시 할인을 반영하지 않은 계산이므로 Groq 콘솔 사용량과 비교해 검증한다."
    )


def hangul_share(text: str) -> float:
    letters = re.findall(r"[A-Za-z가-힣]", text)
    return sum("가" <= c <= "힣" for c in letters) / len(letters) if letters else 0.0


def brain_check(run: Run, rows: list[dict]) -> str:
    """설계 5-5절의 전환 기준 4개를 판단할 자료를 모은다."""
    keywords = session_one_keywords(run.settings.script_version)
    parts = ["**1. 한국어 품질** (직접 읽고 판단)"]
    for method in ("A", "B"):
        path = run.conversation_path(method, 1)
        if path.exists():
            parts.append(f"\n{METHOD_NAMES[method]} 세션 1 답:\n")
            parts += [
                f"- [한글 {hangul_share(t['assistant']) * 100:.0f}%] {t['assistant']}"
                for t in read_json(path)["turns"]
            ]

    parts.append("\n**2. 세션 1 후 메모** (직접 읽고 판단)\n")
    snapshot = run.memory_dir / "a_history" / "session_01.json"
    m_snapshot = run.memory_dir / "m_history" / "session_01.json"
    if run.settings.memory_type == "M" and m_snapshot.exists():
        from memory_m import render
        note = render(read_json(m_snapshot)["lines"], run.settings.m_variant)
        found = [k for k in keywords if k in note]
        parts.append(f"핵심어 {len(found)}/{len(keywords)}개 포함 ({', '.join(found)})\n\n```\n{note}\n```")
    elif snapshot.exists():
        note = read_json(snapshot)["note"]
        found = [k for k in keywords if k in note]
        parts.append(f"핵심어 {len(found)}/{len(keywords)}개 포함 ({', '.join(found)})\n\n```\n{note}\n```")

    errors = {
        m: sum(r["llm_reason"] == "퀴즈 답 형식 오류" for r in select(rows, m, 1, main=None)) for m in METHODS
    }
    parts.append(f"\n**3. 퀴즈 답 형식 오류 (CP1):** " + ", ".join(f"방식 {m} {n}개" for m, n in errors.items()))

    # 사실 6문항(A~F)만 센다. 테스트셋 v4의 G·H는 이 기준에 넣지 않는다.
    def cp1_facts(method):
        return [r for r in select(rows, method, 1, main=None) if r["category"] not in (CHOSEN_CATEGORY, TRAP_CATEGORY)]

    present = [m for m in ("A", "B") if cp1_facts(m)]
    correct = {m: sum(r["label"] == "정답" for r in cp1_facts(m)) for m in present}
    trigger = bool(present) and all(n < 3 for n in correct.values())
    who = "·".join(present) or "A·B"
    parts.append(
        "\n**4. CP1 정답 수 (6문항):** "
        + (", ".join(f"방식 {m} {n}개" for m, n in correct.items()) or "데이터 없음") + " → "
        + (f"**{who} 모두 3개 미만, 전환 검토**" if trigger else "기준 통과")
    )
    return "\n".join(parts)


def retention_chart(rows: list[dict]) -> str:
    """세션 축에 CP별 보존율을 그린다. 색과 함께 모양·직접 라벨로 방식을 구분한다."""
    width, height, left, right, top, bottom = 760, 440, 60, 170, 92, 56
    x_of = lambda session: left + (session - 1) / 9 * (width - left - right)
    y_of = lambda ratio: top + (1 - ratio) * (height - top - bottom)
    style = {"0": "var(--s1)", "A": "var(--s2)", "B": "var(--s3)"}
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" '
        'aria-label="체크포인트별 기억 방식 보존율 선 그래프" font-family="Malgun Gothic, Apple SD Gothic Neo, sans-serif">',
        "<style>svg{--bg:#fcfcfb;--ink:#0b0b0b;--muted:#52514e;--grid:#e4e3df;--s1:#2a78d6;--s2:#eb6834;--s3:#1baf7a}"
        "@media (prefers-color-scheme:dark){svg{--bg:#1a1a19;--ink:#f0efec;--muted:#c3c2b7;--grid:#383835;"
        "--s1:#3987e5;--s2:#d95926;--s3:#199e70}}text{fill:var(--muted);font-size:13px}.title{fill:var(--ink);"
        "font-size:18px;font-weight:600}.value{fill:var(--ink)}</style>",
        f'<rect width="{width}" height="{height}" fill="var(--bg)"/>',
        '<text class="title" x="24" y="34">체크포인트별 보존율 (F 제외)</text>',
    ]
    for tick in (0, 0.25, 0.5, 0.75, 1):
        y = y_of(tick)
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{y}" y2="{y}" stroke="var(--grid)"/>')
        parts.append(f'<text x="{left - 10}" y="{y + 4}" text-anchor="end">{int(tick * 100)}%</text>')
    for cp in CHECKPOINTS:
        parts.append(f'<text x="{x_of(cp)}" y="{height - bottom + 24}" text-anchor="middle">CP{cp}</text>')

    def marker(method: str, x: float, y: float) -> str:
        fill = f'fill="{style[method]}" stroke="var(--bg)" stroke-width="2"'
        if method == "0":
            return f'<circle cx="{x}" cy="{y}" r="6" {fill}/>'
        if method == "A":
            return f'<rect x="{x - 6}" y="{y - 6}" width="12" height="12" rx="2" {fill}/>'
        return f'<path d="M{x} {y - 7}L{x + 7} {y + 6}L{x - 7} {y + 6}Z" {fill}/>'

    for index, method in enumerate(METHODS):
        legend_x = 24 + index * 170
        parts.append(marker(method, legend_x + 6, 62))
        parts.append(f'<text x="{legend_x + 20}" y="67">{METHOD_NAMES[method]}</text>')

    endings = []
    for method in METHODS:
        points = [(cp, retention(select(rows, method, cp))) for cp in CHECKPOINTS]
        points = [(cp, value) for cp, value in points if value is not None]
        if not points:
            continue
        path = " ".join(f"{x_of(cp):.1f},{y_of(value):.1f}" for cp, value in points)
        parts.append(f'<polyline points="{path}" fill="none" stroke="{style[method]}" stroke-width="2"/>')
        for cp, value in points:
            x, y = x_of(cp), y_of(value)
            parts.append(marker(method, x, y))
            parts.append(
                f'<circle cx="{x}" cy="{y}" r="14" fill="transparent"><title>'
                f"{METHOD_NAMES[method]} CP{cp}: {pct(value)}</title></circle>"
            )
        endings.append([y_of(points[-1][1]), x_of(points[-1][0]), method, points[-1][1]])

    endings.sort()
    previous = -1000.0
    for ending in endings:
        ending[0] = max(ending[0] + 4, previous + 18)
        previous = ending[0]
        parts.append(
            f'<text class="value" x="{ending[1] + 14}" y="{ending[0]}">'
            f'{ending[2] if ending[2] != "0" else "기억 없음"} {pct(ending[3])}</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def build_report(run: Run, rows: list[dict], note: str) -> str:
    settings = run.settings
    brain = f"`{settings.jarvis_model}`, temperature {settings.jarvis_temperature}, 추론 강도 `{settings.reasoning_effort}`"
    judge = (
        f"`{settings.judge_model}`, temperature {settings.judge_temperature}, "
        f"추론 강도 `{settings.judge_reasoning_effort}`, 추론 형식 `{settings.judge_reasoning_format}`"
    )
    changes = "".join(
        f"\n- 설정 변경 ({c['time']}): `{c['field']}` {c['from']} → {c['to']} — {c['reason']}" for c in run.changes
    )
    sections = [
        f"# 자비스 v0 기억 측정 리포트 — 실행 `{run.name}`",
        f"- 시작: {run.created_at}\n- 자비스 두뇌: {brain}\n- 채점 모델: {judge}{changes}\n"
        f"- 라벨 상태: {agreement(rows, run)}\n- 두뇌 전환 여부와 이유: {note or '기록 없음'}",
        "## 체크포인트별 결과\n\n![체크포인트별 보존율](retention.svg)\n\n" + checkpoint_table(rows),
        "## 가설 확인\n\n이 판정은 지표로 자동 계산한 초안이다.\n\n" + hypotheses(rows),
        "## 바뀐 사실 (CP10)\n\n" + update_table(rows),
        "## 사실 등장 세션별 보존율 (CP10)\n\n"
        "F는 두 표 모두 제외한다. E는 처음 나온 세션(갱신 전 사실의 세션)으로 센다.\n\n"
        "### E 포함\n\n" + age_table(rows, include_updated=True)
        + "\n\n### E 제외\n\n" + age_table(rows, include_updated=False),
        "## 사소한 것 보존율 (F, 주 점수 제외)\n\n" + trivial_table(rows),
    ]
    if any(r["category"] == CHOSEN_CATEGORY for r in rows):
        sections.append(
            "## 고른 것 (G, 주 점수 제외)\n\n"
            "사용자가 자비스 제안을 고르거나 거절한 것을 기억하는가. "
            "맥락 필요 = 사용자 말만으로는 뜻을 알 수 없는 대답.\n\n" + chosen_table(rows)
        )
    if any(r["category"] == TRAP_CATEGORY for r in rows):
        sections.append(
            "## 함정 (H, 주 점수 제외)\n\n"
            "사용자가 넘어간 추천을 사용자가 정한 것처럼 답한 비율(오답 비율)이다. 정답률은 보지 않는다.\n\n"
            + trap_table(rows)
        )
    if run.settings.collapse_guard:
        sections.append("## 메모 붕괴 방지 (방식 A, 설계 0+ v5 3-4절)\n\n" + collapse_section(run))
    sections += [
        ("## 기억 M (1단계 설계 v5 2-4절 새 지표)\n\n" + m_section(run)
         + "\n\n## 1-2에 넣을 방식 고르기 (1단계 설계 v5 2-4절)\n\n" + selection_section(run, rows))
        if run.settings.memory_type == "M"
        else "## 메모 길이 (방식 A)\n\n" + memo_table(run),
        "## 방식별 실패 사례\n\n" + failure_examples(rows),
        "## 실제 사용 토큰·비용\n\n" + usage_section(run),
        "## 두뇌 전환 판단 자료 (설계 5-5절)\n\n" + brain_check(run, rows),
        "## 한계\n\n" + LIMITS,
    ]
    text = "\n\n".join(sections) + "\n"
    label = method_label(run)
    return text.replace(METHOD_NAMES["A"], label) if label else text


def main(argv=None) -> int:
    parser = run_arg_parser(__doc__)
    parser.add_argument("--note", default="", help="두뇌 전환 여부와 이유")
    args = parser.parse_args(argv)

    run = Run.open(args.run)
    rows = final_rows(run)
    if not rows:
        print("채점 결과가 없습니다. judge.py를 먼저 실행하세요.")
        return 1
    chart, label = retention_chart(rows), method_label(run)
    write_text(run.results_dir / "retention.svg", chart.replace(METHOD_NAMES["A"], label) if label else chart)
    path = run.results_dir / "report.md"
    write_text(path, build_report(run, rows, args.note))
    print(f"리포트: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
