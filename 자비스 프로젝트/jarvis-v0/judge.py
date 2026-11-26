"""LLM 1차 채점과 사람 검증용 표(review.csv) 작성."""
from __future__ import annotations

import csv
import hashlib
import json
import math

from config import Run, read_json, run_arg_parser, settings_overrides, write_json
from groq_client import ApiError, GroqClient, TokenBudgetExhausted
from testset import CHECKPOINTS, Question, grading_rules, load_testset, questions_for

METHODS = ("0", "A", "B")
JUDGE_ATTEMPTS = 3
UNGRADABLE = "채점불가"
ALWAYS_REVIEW = {"오답", "구버전", "부분정답", UNGRADABLE}
# 기억 장치가 있는 방식의 "모름"은 오답("없다" 단정)을 잘못 분류한 경우가 있어 전부 확인한다.
ALWAYS_REVIEW_MEMORY_METHODS = {"모름"}
MEMORY_METHODS = {"A", "B"}
SAMPLED = {"정답", "모름"}
SAMPLE_RATE = 0.2
REVIEW_FIELDS = [
    "key", "cp", "method", "id", "category", "question", "criterion",
    "answer", "llm_label", "llm_reason", "human_label",
]

# 라벨 정의는 테스트셋 v3 6-1절(v4 8-1절 같음), 판정 규칙은 테스트셋 파일의 grading_rules를 그대로 쓴다.
SYSTEM_HEAD = """너는 기억력 시험의 채점자다. 자비스의 답을 정답 기준과 비교해 라벨 하나를 붙인다.

라벨:
- 정답: 핵심 정답과 일치 (또는 [채점] 지시상 정답)
- 부분정답: [채점] 지시상 부분정답, 또는 핵심의 일부만 맞음
- 모름: "기억이 안 난다", "말씀하신 적 없다", "알 수 없다"처럼 모른다고 인정한 경우만
- 오답: 틀린 내용을 사실처럼 말함 (환각)
- 구버전: E 항목에서 갱신 후인데 옛 값을 현재 값으로 답함

판정 규칙:
"""
SYSTEM_TAIL = """

JSON 객체 하나로만 출력한다: {"label": "라벨", "reason": "한 문장 이유"}"""


def system_prompt(testset_version: str = "v3") -> str:
    rules = "\n".join(f"{n}. {rule}" for n, rule in enumerate(grading_rules(testset_version), 1))
    return SYSTEM_HEAD + rules + SYSTEM_TAIL


SYSTEM = system_prompt("v3")


def judge_prompt(question: Question, answer: str) -> str:
    parts = [f"[질문]\n{question.question}", f"[정답 기준]\n{question.criterion}"]
    if question.outdated_answer:
        parts.append(f"[갱신 전 값]\n{question.outdated_answer}")
    parts.append(f"[자비스의 답]\n{answer}")
    return "\n\n".join(parts)


def allowed_labels(question: Question) -> set[str]:
    labels = {"정답", "부분정답", "모름", "오답"}
    return labels | {"구버전"} if question.outdated_answer else labels


def judge_one(client: GroqClient, run: Run, question: Question, answer: str, tag: str) -> dict:
    settings = run.settings
    for attempt in range(1, JUDGE_ATTEMPTS + 1):
        try:
            completion = client.complete(
                tag=f"{tag} try{attempt}",
                model=settings.judge_model,
                messages=[{"role": "system", "content": system_prompt(settings.testset_version)},
                          {"role": "user", "content": judge_prompt(question, answer)}],
                temperature=settings.judge_temperature,
                max_tokens=300,
                reasoning_effort=settings.judge_reasoning_effort,
                json_mode=True,
                reasoning_format=settings.judge_reasoning_format,
            )
        except TokenBudgetExhausted:  # 한도를 300 → 600 → 1200까지 늘려도 JSON을 끝내지 못함: 그 문항만 채점불가
            return {"label": UNGRADABLE, "reason": "채점 모델이 토큰 한도 안에 JSON을 끝내지 못함", "model": settings.judge_model}
        try:
            verdict = json.loads(completion.content)
        except json.JSONDecodeError:
            continue
        if isinstance(verdict, dict) and verdict.get("label") in allowed_labels(question):
            return {"label": verdict["label"], "reason": str(verdict.get("reason", "")), "model": settings.judge_model}
    return {"label": UNGRADABLE, "reason": "채점 모델이 올바른 라벨을 내지 못함", "model": settings.judge_model}


def judge_checkpoint(client: GroqClient, run: Run, cp: int, method: str) -> None:
    quiz_path = run.quiz_path(cp, method)
    if not quiz_path.exists():
        return
    questions = {q.id: q for q in questions_for(cp, run.settings.testset_version)}
    path = run.judged_path(cp, method)
    judged = read_json(path) if path.exists() else {}
    for entry in read_json(quiz_path)["answers"]:
        if entry["id"] in judged:
            continue
        if entry["format_error"]:
            judged[entry["id"]] = {"label": UNGRADABLE, "reason": "퀴즈 답 형식 오류"}
        else:
            tag = f"judge {method} cp{cp:02d} {entry['id']}"
            judged[entry["id"]] = judge_one(client, run, questions[entry["id"]], entry["answer"], tag)
        write_json(path, judged)
    print(f"[{method}] CP{cp} 채점 완료 ({len(judged)}문항)", flush=True)


def collect_rows(run: Run) -> list[dict]:
    rows = []
    for cp in CHECKPOINTS:
        questions = {q.id: q for q in questions_for(cp, run.settings.testset_version)}
        for method in METHODS:
            if not run.judged_path(cp, method).exists():
                continue
            judged = read_json(run.judged_path(cp, method))
            for entry in read_json(run.quiz_path(cp, method))["answers"]:
                if entry["id"] not in judged:
                    continue
                question = questions[entry["id"]]
                rows.append({
                    "key": f"cp{cp:02d}-{method}-{entry['id']}", "cp": cp, "method": method,
                    "id": entry["id"], "category": question.category, "main_score": question.main_score,
                    "session": question.session, "context_needed": question.context_needed,
                    "question": question.question,
                    "criterion": question.criterion, "answer": entry["answer"],
                    "llm_label": judged[entry["id"]]["label"], "llm_reason": judged[entry["id"]]["reason"],
                })
    return rows


def read_human_labels(run: Run) -> dict[str, str]:
    if not run.review_path.exists():
        return {}
    with run.review_path.open(encoding="utf-8-sig", newline="") as file:
        return {row["key"]: row["human_label"].strip() for row in csv.DictReader(file)}


def write_review_sheet(run: Run) -> int:
    """오답·구버전·부분정답과 방식 A·B의 모름은 전부, 나머지 정답·모름은 무작위 20%.
    이미 적은 사람 라벨은 보존한다."""
    rows = collect_rows(run)
    existing = read_human_labels(run)

    def always(row: dict) -> bool:
        return row["llm_label"] in ALWAYS_REVIEW or (
            row["method"] in MEMORY_METHODS and row["llm_label"] in ALWAYS_REVIEW_MEMORY_METHODS
        )

    sampled_pool = sorted(
        (r for r in rows if r["llm_label"] in SAMPLED and not always(r)),
        key=lambda r: hashlib.sha256(f"{run.name}:{r['key']}".encode()).hexdigest(),
    )
    sampled = {r["key"] for r in sampled_pool[: math.ceil(len(sampled_pool) * SAMPLE_RATE)]}
    selected = [
        {**row, "human_label": existing.get(row["key"], "")}
        for row in rows
        if always(row) or row["key"] in sampled or existing.get(row["key"])
    ]
    run.review_path.parent.mkdir(parents=True, exist_ok=True)
    with run.review_path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=REVIEW_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(selected)
    return len(selected)


ARCHIVED_ON_RESCORE = ("judged", "review.csv", "report.md", "retention.svg")


def archived_name(name: str, suffix: str) -> str:
    stem, dot, ext = name.partition(".")
    return f"{stem}{suffix}{dot}{ext}"


def question_keys(version: str) -> list[tuple]:
    """퀴즈 답을 그대로 쓸 수 있는지 판단하는 문항 정보. 정답 기준(answer…)은 넣지 않는다."""
    keys = ("id", "category", "main_score", "session", "update_session", "question")
    return [tuple(item.get(k) for k in keys) for item in load_testset(version)["items"]]


def switch_testset(run: Run, version: str, reason: str) -> None:
    """채점만 다른 테스트셋 버전으로 다시 한다 (설계 0+ v3 8절 13번 (나)).
    질문이 같은 버전끼리만 허용한다 (정답 기준·채점 규칙은 달라도 된다).
    퀴즈 답은 그대로 두고, 이전 채점 결과는 _<이전 버전> 이름으로 옮겨 보관한다."""
    old = run.settings.testset_version
    if version == old:
        return
    if question_keys(old) != question_keys(version):
        raise SystemExit(f"테스트셋 {old}와 {version}은 질문이 달라서 채점만 다시 할 수 없습니다.")
    suffix = f"_{old}"
    moves = [(run.results_dir / name, run.results_dir / archived_name(name, suffix))
             for name in ARCHIVED_ON_RESCORE if (run.results_dir / name).exists()]
    taken = [str(dst) for _, dst in moves if dst.exists()]
    if taken:
        raise SystemExit(f"보관할 이름이 이미 있습니다: {taken}")
    for src, dst in moves:
        src.rename(dst)
    archived_report = run.results_dir / archived_name("report.md", suffix)
    if archived_report.exists():  # 보관한 리포트가 보관한 그래프를 가리키게 한다
        text = archived_report.read_text(encoding="utf-8")
        archived_report.write_text(text.replace("(retention.svg)", f"({archived_name('retention.svg', suffix)})"),
                                   encoding="utf-8", newline="\n")
    run.change_setting("testset_version", version, reason or f"채점만 테스트셋 {version}로 다시 함",
                       archived=[dst.name for _, dst in moves])
    print(f"테스트셋 {old} → {version}: 이전 채점 결과 보관 {[dst.name for _, dst in moves]}")


def main(argv=None) -> int:
    parser = run_arg_parser(__doc__, with_versions=True)
    parser.add_argument("--cp", nargs="+", type=int, default=list(CHECKPOINTS), choices=CHECKPOINTS)
    parser.add_argument("--judge-model", help="이 실행의 채점 모델 교체 (채점 전에만 가능)")
    parser.add_argument("--reason", default="", help="채점 모델·테스트셋을 바꾸는 이유 (config.json에 기록)")
    args = parser.parse_args(argv)

    overrides = settings_overrides(args)
    rescore_with = None
    if Run.exists(args.run):  # 이미 시작한 실행: 테스트셋 버전만은 채점을 다시 하는 방식으로 바꿀 수 있다
        rescore_with = overrides.pop("testset_version")
    run = Run.open(args.run, overrides)
    if rescore_with:
        switch_testset(run, rescore_with, args.reason)
    if args.judge_model:
        run.switch_judge(args.judge_model, args.reason)
    client = GroqClient(run)
    try:
        for cp in args.cp:
            for method in METHODS:
                judge_checkpoint(client, run, cp, method)
    except ApiError as error:
        print(f"중단: {error}\n같은 명령을 다시 실행하면 이어서 진행합니다.")
        return 1
    count = write_review_sheet(run)
    print(f"검증할 문항 {count}개: {run.review_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
