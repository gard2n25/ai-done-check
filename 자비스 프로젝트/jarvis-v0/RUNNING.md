# 자비스 v0 실행 안내

기억 방식 3개(0: 없음, A: 요약 메모, B: BM25 기록 검색)가 사용자에 대한 사실을 얼마나 보존하는지 잽니다.
사양은 옵시디언 `01-PROJECTS/사업/자비스 프로젝트/0단계 설계 v3.md`입니다.

## 준비

```bash
pip install -r requirements.txt
```

`.env.example`을 `.env`로 복사하고 `GROQ_API_KEY`를 넣습니다. 시스템 환경변수에 키가 있으면 `.env` 없이도 동작합니다.
실행 전마다 Groq 콘솔에서 이번 달 누적 사용량을 확인합니다 (월 한도 10달러).

대본을 고쳤다면 먼저 검사합니다. 결과는 `errors 0`이어야 합니다.

```bash
python check_scripts.py
```

## 11/11 시험 실행 (세션 1 → CP1 → 채점)

```bash
python run_sessions.py --run trial --until 1
```

```bash
python quiz.py --run trial --cp 1
```

```bash
python judge.py --run trial --cp 1
```

```bash
python report.py --run trial
```

`results/trial/report.md` 맨 아래의 "두뇌 전환 판단 자료"로 설계 5-5절 기준 4개를 판단합니다.
실제 토큰 수는 같은 리포트의 표와 Groq 콘솔을 비교합니다.

## 두뇌 전환이 필요할 때 (설계 5-5절)

설정을 바꿀 때는 항상 새 실행 이름을 씁니다. 같은 이름으로 다른 설정을 주면 프로그램이 거부합니다.

```bash
python run_sessions.py --run trial2 --until 1 --temperature 1.0 --effort medium
```

```bash
python run_sessions.py --run trial3 --until 1 --model openai/gpt-oss-120b
```

`--run`은 이후 명령에도 똑같이 쓰면 그 실행의 설정을 그대로 이어받습니다.
리포트에는 전환 이유를 적습니다: `python report.py --run main --note "이유"`

## 11/12 본 실행

```bash
python run_sessions.py --run main
```

```bash
python quiz.py --run main
```

```bash
python judge.py --run main
```

중간에 끊기면 같은 명령을 다시 실행합니다. 대화는 턴 단위, 퀴즈는 묶음 단위, 채점은 문항 단위로 이어집니다.
CP5까지만 낼 때는 `--until 5`와 `--cp 1 3 5`를 씁니다.

## 11/13 사람 검증 (설계 6-1절)

`judge.py`가 `results/main/review.csv`를 만듭니다. 오답·구버전·부분정답·채점불가 전부, 방식 A·B의 모름 전부, 나머지 정답·모름의 무작위 20%가 들어 있습니다.
방식 A·B의 모름을 전부 보는 이유: 시험 실행에서 "없음" 단정(오답)을 모름으로 잘못 분류한 사례가 있었습니다.
엑셀로 열어 `human_label` 칸에 확정 라벨(정답/부분정답/모름/오답/구버전)을 적습니다. LLM과 같다고 판단해도 같은 라벨을 적어야 일치율에 잡힙니다.

```bash
python report.py --run main
```

리포트의 점수는 사람이 적은 라벨을 우선하고, 라벨 상태 줄에 검증 진행도와 채점 일치율이 나옵니다.

## 0+단계: 메모 방식 비교 (옵시디언 `0+단계 설계 v2`)

대본 v3(고르는 턴 18개, 고정 답 22개)과 테스트셋 v4(G 19개, H 4개)로 방식 A의 메모 쓰는 방법 7가지를 비교합니다.
세 설정은 실행을 처음 시작할 때 고정되고, 기존 `main`·`trial`은 기본값(`v2`·`v3`·`A`)으로 읽힙니다.

| 인자 | 값 | 기본 |
|---|---|---|
| `--script-version` | `v2`, `v3` | `v2` |
| `--testset-version` | `v3`, `v4` | `v3` |
| `--memo-variant` | `A`, `A1`, `A-R1`, `A-R2`, `A-R3`, `A2`, `A3` | `A` |

데이터 파일은 `tools/build_v3_data.py`로 만들고 `check_scripts_v3.py`로 검사합니다 (`errors 0`이어야 함).

```bash
python check_scripts_v3.py
```

실행 하나 (예: 점검 실행 `p1-A-r1`, 방식 A):

```bash
python run_sessions.py --run p1-A-r1 --script-version v3 --testset-version v4 --memo-variant A --methods A
```

```bash
python quiz.py --run p1-A-r1 --script-version v3 --testset-version v4 --memo-variant A --methods A
```

```bash
python judge.py --run p1-A-r1 --script-version v3 --testset-version v4 --memo-variant A
```

```bash
python report.py --run p1-A-r1
```

- 고정 답 턴은 API를 부르지 않고, `conversations/`에 `"fixed": true`로 남습니다.
- 메모 로그 태그는 `memo <방식> sNN` (예: `memo A-R2 s03`)입니다.
- 테스트셋 v4 CP1은 D1과 H1("12월 5일")이 서로 힌트가 되어 퀴즈 묶음이 2개입니다.

분석 (API 호출 없음):

```bash
python analysis/memo_trace.py --run p1-A-r1
```

```bash
python analysis/memo_sources4.py --run p1-A-r1
```

```bash
python analysis/compare_variants.py
```

`memo_sources4.py`의 최종 분류는 `results/<run>/memo_s10_sources4_labels.json`(줄 번호 → [분류, 이유])에 고정합니다.

**메모 붕괴 방지 장치** (설계 0+ v5 3-4절, 기본 끄기). `run_sessions.py`에 `--collapse-guard`를 주면 켜집니다 (기준은 `--collapse-ratio`, 기본 0.7).

- 새 메모 글자 수가 이전 메모 × 0.7보다 짧으면 붕괴로 보고, 같은 요청을 최대 2번 더 보냅니다 (로그 태그 `memo <방식> sNN try2`).
- 3번 다 붕괴하면 API 없이 이전 메모 줄에 새 줄을 붙여 합칩니다. 자리표시 문장은 붙이지 않습니다.
- 시도마다 비율은 `logs/<run>/collapse_guard.jsonl`, 요약은 `memory/<run>/a_history/session_NN.json`의 `collapse_guard`에 남습니다.

**채점만 다른 테스트셋 버전으로 다시 하기** (예: v4로 채점한 실행을 v5 규칙으로). 문항이 같은 버전끼리만 됩니다.

```bash
python judge.py --run p1-A-r1 --testset-version v5
```

- 대화·퀴즈 답은 그대로 두고 채점만 다시 합니다.
- 이전 결과(`judged/`, `review.csv`, `report.md`, `retention.svg`)는 `_v4`를 붙인 이름으로 옮겨 보관합니다.
- 바꾼 시각·이유·보관 파일은 `config.json`의 `changes`에 남습니다.
- 그다음 `python report.py --run p1-A-r1`로 리포트를 다시 만듭니다.

## 1단계 1-1: 기억 M (옵시디언 `1단계/1단계 설계 v2`)

한 줄 = 한 사실인 기억 목록. 메모 AI는 작업(add·update·retire)만 JSON으로 내고, 코드가 근거를 확인해 적용한다. 지우는 작업은 없다.
지시문은 `1단계/1-1 메모 지시문 v3.md` 1~5절과 글자 그대로 같다 (`tests/test_memory_m.py`가 확인). 근거 인용이 통째로 없으면 문장 조각(. ? ! ~ 줄바꿈)마다 같은 턴 사용자 말에 있는지 본다 (설계 v4 2-2절 1번). 조각으로 통과한 수는 스냅숏 `ops_by_pieces`, `m_ops.jsonl`의 `match`에 남는다.

| 인자 | 값 | 기본 |
|---|---|---|
| `--memory-type` | `A` (요약 메모), `M` (기억 M) | `A` |
| `--m-variant` | `M1` (자비스가 추천만 한 것은 저장 안 함), `M2` (저장하고 따로 보여줌) | `M1` |

기억 M은 방식 `A` 자리(대화·퀴즈·채점의 방식 키, `--methods A`)에 들어간다. 리포트에는 "방식 M1 (기억 M)"으로 나온다.

```bash
python run_sessions.py --run m1-r1 --script-version v3 --testset-version v6 --memory-type M --m-variant M1 --methods A
```

```bash
python quiz.py --run m1-r1 --script-version v3 --testset-version v6 --memory-type M --m-variant M1 --methods A
```

```bash
python judge.py --run m1-r1 --script-version v3 --testset-version v6 --memory-type M --m-variant M1
```

```bash
python report.py --run m1-r1
```

- 기억 목록: `memory/<run>/m_store.json`, 세션별 스냅숏 `memory/<run>/m_history/session_NN.json`
- 작업 적용 기록 (통과·버림·이유, JSON 시도): `logs/<run>/m_ops.jsonl`. 메모 AI 로그 태그는 `memo M1 s03` (JSON 형식 오류로 다시 보내면 `try2`·`try3`)
- 근거 검사: `evidence.quote`가 그 턴 사용자 말에 있는가 (공백·문장부호 빼고 비교), `user_chose`의 `chosen_from`이 고른 사용자 턴보다 앞 자비스 턴인가, `update`·`retire`의 `target`이 current 줄인가
- 대화 턴 번호: `[tN 사용자]` 다음 `[tN 자비스]`. 그래서 "사용자 tN보다 앞인 자비스 턴"은 번호가 N보다 작은 턴이다

비교표 (A·A2·A3와 M1·M2, 사람 검증 라벨 기준):

```bash
python analysis/compare_variants.py --runs pg-A-r1 pg-A-r2 p2-A-r3 pg-A2 p2-A2-r2 p2-A2-r3 pg-A3 p2-A3-r2 p2-A3-r3 m1-r1 m1-r2 m1-r3 m2-r1 m2-r2 m2-r3 --labels results/review_p2_claude/final_all.csv --out results/compare_m.md
```

## 1단계 1-1 재시험: 대본 v4 · 테스트셋 v7 (옵시디언 `1단계/1단계 설계 v7` 2-12절)

M1b·M2b의 메모 지시문은 `1단계/1-1 메모 지시문 v7.md` (지시문 글은 v4, v5·v6과 같음)와 글자 그대로 같다 (`tests/test_memory_m_v4.py`가 확인).
지시문 v6의 코드 확인(새 설정이 켜져 있을 때만): 6-3절 같은 턴 고름 중복은 첫 번째 묻기 줄과만 비교, 7-3절 지시문 예시 값 검사(이유 "지시문 예시 값"), 메모 AI 출력 `{}`는 작업 0개로 보고 다시 묻지 않음.

| 인자 | 뜻 | 기본 |
|---|---|---|
| `--m-show-date` | 기억 줄마다 적은 날 "(N월 N일) " 붙이기 (설계 v6 2-9-1절) | 끄기 |
| `--m-prompt v4` | 첫 번째 묻기의 3절 규칙을 v4로 (규칙 1·3 보강). system·요청 틀·출력 형식은 v3와 같음 | `v3` |
| `--m-pick-pass` | 두 번째 묻기: 고르는 턴 따로 묻기 (6절). 2번째 턴부터 고르는 말이 든 사용자 턴이 없으면 묻지 않음 | 끄기 |
| `--m-missing-pass` | 세 번째 묻기: 빠진 것 다시 묻기 (7절), add만 받음 | 끄기 |
| `--m-jarvis-only-warn` | M2 마지막 묶음을 경고 제목으로, 그 묶음 줄에는 날짜 없음 (5절) | 끄기 |
| `--m-chose-context` | 고른 줄에 그 추천을 부탁한 사용자 말을 `request`로 저장하고 줄 끝에 ` (부탁: "…")`를 붙여 보여줌 (지시문 v7 5-1절, 150자 넘으면 자름). 메모 AI 요청 글은 그대로 | 끄기 |

- M1b = `--memory-type M --m-variant M1 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass`
- M2b = `--memory-type M --m-variant M2 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --m-jarvis-only-warn`
- M1c = M1b + `--m-chose-context`, M2c = M2b + `--m-chose-context` (설계 v8 2-13, 지시문 v7 5-1절)
- 새 설정을 모두 끄면(기본) 지금의 M1·M2와 요청 글·적용·스냅숏·기록이 같다.
- 메모 AI 로그 태그: `memo M1 s01`, `memo M1 s01 pick`, `memo M1 s01 missing` (JSON 다시 묻기는 뒤에 ` try2`·` try3`).
- 새 설정이 하나라도 켜져 있으면 `m_ops.jsonl` 항목마다 `"pass": "main"/"pick"/"missing"`이 붙고, 스냅숏에 `passes`(묻기별 asked·attempts·json_failed·ops_total·ops_applied·ops_dropped·tokens, pick은 candidates도)가 더해진다. 맨 위 ops 수는 세 묻기의 합이다.

**실행 12개와 순서** (설계 v7 2-12절):

| 순서 | 실행 | 설정 |
|---|---|---|
| — | `v4-m1b-r1` | 점검 실행 (v6 수정 전, 기록용). 이 기록으로 `python tools/replay_v6.py --run v4-m1b-r1` (API 없음, 결과는 `results/replay_v6/`) |
| 1 | `v4-m1b2-r1` (v6 수정 후 점검 실행) | M1b |
| 2 | 멈춤 조건 확인 | 버림 30% 넘음, 빈 세션, 실행당 $0.2 넘음 중 하나라도 있으면 멈추고 보고. 지시문은 고치지 않는다 (코드 버그만) |
| 3 | `v4-m1b2-r2`·`r3` | M1b |
| 4 | `v4-m2b2-r1`~`r3` | M2b |
| 5 | `v4-A-r1`~`r3` | `p2-A-r3`와 같음: `--memo-variant A`, `--collapse-guard` (기준 0.7) |
| 6 | `v4-A2-r1`~`r3` | `p2-A2-r3`와 같음: `--memo-variant A2`, `--collapse-guard` |

모두 `--script-version v4 --testset-version v7 --methods A`이고, 두뇌·temperature·추론 단계는 기본값(`gpt-oss-20b`, 0.3, `low`)이다.
아래는 각 방식의 r1이다. r2·r3는 `--run` 이름만 바꾼다. 중간에 끊기면 같은 명령을 다시 실행한다.

먼저 데이터 검사 (`errors 0`이어야 함):

```bash
python check_scripts_v4.py
```

M1b (`v4-m1b2-r1`):

```bash
python run_sessions.py --run v4-m1b2-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M1 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --methods A
```

```bash
python tools/m_metrics_v4.py --run v4-m1b2-r1
```

```bash
python quiz.py --run v4-m1b2-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M1 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --methods A
```

```bash
python judge.py --run v4-m1b2-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M1 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass
```

```bash
python report.py --run v4-m1b2-r1
```

M2b (`v4-m2b2-r1`):

```bash
python run_sessions.py --run v4-m2b2-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M2 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --m-jarvis-only-warn --methods A
```

```bash
python tools/m_metrics_v4.py --run v4-m2b2-r1
```

```bash
python quiz.py --run v4-m2b2-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M2 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --m-jarvis-only-warn --methods A
```

```bash
python judge.py --run v4-m2b2-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M2 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --m-jarvis-only-warn
```

```bash
python report.py --run v4-m2b2-r1
```

A (`v4-A-r1`). `--collapse-guard`는 `run_sessions.py`·`quiz.py`만 받는다:

```bash
python run_sessions.py --run v4-A-r1 --script-version v4 --testset-version v7 --memo-variant A --collapse-guard --methods A
```

```bash
python quiz.py --run v4-A-r1 --script-version v4 --testset-version v7 --memo-variant A --collapse-guard --methods A
```

```bash
python judge.py --run v4-A-r1 --script-version v4 --testset-version v7 --memo-variant A
```

```bash
python report.py --run v4-A-r1
```

A2 (`v4-A2-r1`):

```bash
python run_sessions.py --run v4-A2-r1 --script-version v4 --testset-version v7 --memo-variant A2 --collapse-guard --methods A
```

```bash
python quiz.py --run v4-A2-r1 --script-version v4 --testset-version v7 --memo-variant A2 --collapse-guard --methods A
```

```bash
python judge.py --run v4-A2-r1 --script-version v4 --testset-version v7 --memo-variant A2
```

```bash
python report.py --run v4-A2-r1
```

**실행당 예상 호출 수** (재시도 제외, 대본 v4 72턴 중 고정 답 28턴은 API를 부르지 않음):

| 단계 | A·A2 | M1b·M2b |
|---|---|---|
| 대화 (자비스) | 44 | 44 |
| 메모 AI | 10 (세션당 1번. 붕괴 방지 다시 묻기는 세션당 최대 2번 더) | 최대 30 (세션당 최대 3번: 첫 번째 + 고르는 턴 + 빠진 것. 대본 v4는 10세션 모두 고르는 턴 후보가 있어 30번. JSON 다시 묻기는 묻기마다 최대 2번 더) |
| 퀴즈 (묶음) | 20 (CP1 2 + CP3 4 + CP5 6 + CP10 8) | 20 |
| 채점 (문항) | 172 (12 + 31 + 51 + 78) | 172 |
| 합계 | 246 | 266 |

고르는 턴 후보는 `python tools/pick_candidates_v4.py`로 API 없이 미리 셀 수 있다 (대본 v4: 17턴).

**M1c·M2c (고른 줄에 부탁 붙이기)**: 실행 `v4-m1c-r1`~`r3` → `v4-m2c-r1`~`r3` 순서. 멈춤 조건은 위와 같다. 호출 수는 M1b·M2b와 같다.
켰다면 보였을 고른 줄은 지난 실행으로 미리 볼 수 있다 (API 없음, 결과는 `results/preview_chose_context/`):

```bash
python tools/preview_chose_context.py --run v4-m1b2-r1
```

M1c (`v4-m1c-r1`):

```bash
python run_sessions.py --run v4-m1c-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M1 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --m-chose-context --methods A
```

```bash
python tools/m_metrics_v4.py --run v4-m1c-r1
```

```bash
python quiz.py --run v4-m1c-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M1 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --m-chose-context --methods A
```

```bash
python judge.py --run v4-m1c-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M1 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --m-chose-context
```

```bash
python report.py --run v4-m1c-r1
```

M2c (`v4-m2c-r1`):

```bash
python run_sessions.py --run v4-m2c-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M2 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --m-jarvis-only-warn --m-chose-context --methods A
```

```bash
python tools/m_metrics_v4.py --run v4-m2c-r1
```

```bash
python quiz.py --run v4-m2c-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M2 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --m-jarvis-only-warn --m-chose-context --methods A
```

```bash
python judge.py --run v4-m2c-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M2 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --m-jarvis-only-warn --m-chose-context
```

```bash
python report.py --run v4-m2c-r1
```

**M2c120 (메모 AI만 gpt-oss-120b)**: 설정 `memo_model` (`--memo-model`). 비어 있으면 메모 AI도 `jarvis_model`(20b)이고 지금과 같다.
메모 AI 요청 3개(main·pick·missing)만 이 모델로 가고, temperature 0.3·추론 low·max_tokens는 같다. 대화·퀴즈 답은 계속 20b.
실행 `v4-m2c120-r1`~`r3`. 옵션은 M2c(`v4-m2c-r1`)와 같고 `--memo-model openai/gpt-oss-120b`만 더한다. 멈춤 조건: 버림 30% 넘음 / 빈 세션 / 실행 비용 $0.25 넘음.

```bash
python run_sessions.py --run v4-m2c120-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M2 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --m-jarvis-only-warn --m-chose-context --memo-model openai/gpt-oss-120b --methods A
```

```bash
python tools/m_metrics_v4.py --run v4-m2c120-r1
```

```bash
python quiz.py --run v4-m2c120-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M2 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --m-jarvis-only-warn --m-chose-context --memo-model openai/gpt-oss-120b --methods A
```

```bash
python judge.py --run v4-m2c120-r1 --script-version v4 --testset-version v7 --memory-type M --m-variant M2 --m-prompt v4 --m-show-date --m-pick-pass --m-missing-pass --m-jarvis-only-warn --m-chose-context --memo-model openai/gpt-oss-120b
```

```bash
python report.py --run v4-m2c120-r1
```

r2·r3은 `--run` 이름만 바꾼다. 리포트 비용 표는 모델별로 `config.PRICES`를 쓴다 (120b $0.15/$0.60).

## 근거 검사 C2: m_evidence_v2 (2026-11-29)

`--m-evidence-v2`: whole → pieces → (m_quote_words면) words가 모두 실패하면 ① 낱말 규칙 v2(1글자 낱말은 버리고, 남은 낱말 2개 이상이
모두 그 턴 사용자 말에 있으면 통과, match `words2`) ② 그래도 실패하거나 evidence.turn이 오늘 턴 범위 밖이면 다른 사용자 턴마다
whole → pieces → ①로 다시 보고, 통과하는 턴(원래 번호에 가장 가까운 턴, 같으면 앞 턴)으로 evidence.turn을 바로잡는다
(match `moved:<원래>→<새>`). ③ 바로잡은 턴으로 chosen_from 검사와 고르는 턴 검사(pick)를 한다. 다른 검사는 그대로. 기본 꺼짐.

지난 실행 기록에 다시 적용해 보기 (API 0번, 결과는 `results/replay_evidence_v2/`만):

```
python tools/replay_evidence_v2.py
```

## 근거 검사 세 번째 길: m_quote_words (2026-11-28)

`--m-quote-words`: 근거 검사(`Store._evidence`)의 두 길(통째로 있음 whole / 문장 조각마다 있음 pieces)이 모두 실패하면,
인용을 공백으로 나눈 낱말(normalize, 빈 값 뺌)이 2개 이상이고 모두 2글자 이상이며 모두 그 턴 사용자 말에 들어 있을 때 통과한다
(m_ops.jsonl의 `match`가 `"words"`). 순서는 보지 않는다. 자비스 단어 검사 등 다른 검사는 그대로. 기본 꺼짐이고, 꺼져 있으면 지금과 같다.
`tools/m_metrics_v4.py`는 적용된 작업의 `applied_by_match` (whole / pieces / words)를 함께 낸다.

실행 `c-m2c-r1`~`r3`: M2c(`v4-m2c-r1`) 명령 네 개(run_sessions·quiz·judge)에 `--m-quote-words`만 더하고 같은 순서로 돌린다
(run_sessions → m_metrics_v4 → quiz → judge → report). 멈춤 조건: 버림 30% 넘음 / 빈 세션 / 실행 비용 $0.25 넘음.

## 기억 진단 v1: 보여주기만 바꾸고 CP10 퀴즈만 다시 (2026-11-28)

기억(m_store·m_ops·스냅숏)과 메모 AI 요청은 그대로 두고, 자비스에게 보여주는 글만 바꾼다. 둘 다 기본 꺼짐.

- `--m-merge-chose` (A): current `user_chose` 줄 중 `chosen_from` (세션, 턴)이 같은 줄들을 첫 줄 자리에 `" + "`로 합치고
  `(사용자가 고름, 같은 부탁에서 함께 고름)`을 붙인다. 날짜·부탁은 첫 줄 것 (부탁은 한 번).
- `--m-request-style v2` (B): 부탁 표시를 `(이 부탁에 자비스가 추천한 것 중에서 고름: "…")`로, 끝 물음표(?, ？)와 그 뒤 공백을 뺀 뒤 150자 자르기.

실행은 `tools/copy_run_for_quiz.py`로 기억을 새 이름에 복사하고 CP10만 푼다 (`--set` 없이 주면 대조군):

```
python tools/copy_run_for_quiz.py --src v4-m2c-r1 --dst ctl-m2c-r1-p1 --reason "대조군, 바꾼 것 없음"
python tools/copy_run_for_quiz.py --src v4-m2c-r1 --dst a-m2c-r1-p1 --set m_merge_chose=True --reason "기억 진단 v1 A"
python quiz.py --run a-m2c-r1-p1 --cp 10 --methods A
python judge.py --run a-m2c-r1-p1 --cp 10
```

## 1단계 1-2: 텔레그램 자비스 (옵시디언 `1단계/1단계 설계 v9` 3절, `1-2 대화 지시문 v1`)

혁준과 텔레그램으로 일상 대화를 하는 봇. 코드는 `live/`, 지시문은 설정 `prompt_file`의 파일 (기본 `live/prompt_v3.txt` = 대화 지시문 v3 1절 코드 블록 그대로, 2026-12-02. v1·v2는 `live/prompt_v1.txt`·`live/prompt_v2.txt`로 남김). `calls.jsonl`의 대화 호출에 `prompt`(prompt_v1/prompt_v2/prompt_v3)가 남는다.
기억은 1-1 M2c를 `memory_m.py` 그대로 쓴다 (`live/settings.py`의 `M2C` = 아래 M2c 명령의 기억 설정, 두뇌 gpt-oss-20b·0.3·추론 low).
대화 답은 같은 모델·온도(gpt-oss-20b·0.3)를 쓰되 추론 강도만 `LiveSettings.chat_reasoning_effort`(기본 `medium`)를 쓴다. 메모 AI는 low 그대로. `calls.jsonl`의 대화·메모 호출에 `reasoning_effort`가 남는다.
2026-12-02 대화 지시문 v3, 대화 답만 추론 medium (메모 AI low 그대로). 근거: 1-2 대화 지시문 v3. (그 전 11-28~12-02는 prompt_v2·대화 답 추론 low)
봇에만 더 켠 것 (2026-11-29, `live/settings.py`의 `BOT_EXTRA`): A `m_merge_chose`(같은 부탁에서 고른 줄 합쳐 보여주기)·C2 `m_evidence_v2`(근거 검사 v2). `m_request_style`은 v1, `m_quote_words`는 끔.

**.env에 혁준이 넣을 이름 2개** (값은 여기에 적지 않는다. Claude Code는 .env를 열지 않는다):

- `TELEGRAM_BOT_TOKEN`: BotFather가 준 봇 토큰
- `TELEGRAM_CHAT_ID`: 혁준 chat_id (아래 등록 모드로 알아낸다)
- 대화에는 원래 있던 `GROQ_API_KEY`도 쓴다.

**켜기** (jarvis-v0 폴더에서):

```bash
python live/bot.py
```

- **등록 모드**: `TELEGRAM_CHAT_ID`가 없으면 등록 모드로 켜진다. 휴대폰에서 봇에게 아무 말이나 보내면 콘솔에 `등록 모드: chat_id = …`가 한 줄 나오고, 봇은 "등록 대기 중입니다"라고만 답한다 (Groq 호출 없음). 그 숫자를 `.env`의 `TELEGRAM_CHAT_ID`에 넣고 다시 켠다.
- **끄기**: Ctrl+C. 열린 세션을 메모 AI로 정리한 뒤 끝난다 (Groq 호출이 생긴다). 텔레그램 롱 폴링(50초)을 기다리는 중이면 Ctrl+C가 먹기까지 **최대 50초** 걸릴 수 있다. 그 뒤 정리 시간이 더 든다.
- 끄기: 켜진 창에서 Ctrl+C, 또는 live/data/stop.request 파일 만들기 (다음 롱 폴링이 끝나면 세션 정리 후 꺼짐, 최대 약 50초). 켤 때 남아 있던 `stop.request`는 지우고 켠다 (콘솔에 한 줄).
- **잠금 파일** (2026-11-30): 켜면 `live/data/bot.lock`에 PID를 적고, 정상으로 끝나면 지운다. 이미 있고 그 PID가 살아 있으면 "봇이 이미 켜져 있습니다"를 내고 바로 끝난다 (.env도 읽지 않음). PID가 죽어 있으면(강제 종료 뒤) 지우고 켠다.
- **민감정보 감지** (2026-11-30, `live/sensitive.py`): 혁준 메시지에 카드번호(13~19자리, 공백·- 허용, Luhn 통과)·주민등록번호 꼴(6자리-7자리)·계좌번호로 보이는 10자리 이상 연속 숫자(전화번호·날짜·금액 꼴 제외)가 있으면 Groq로 보내지 않고 "카드·주민·계좌 번호처럼 보여서 보내지 않았어요…"라고 답한다. 원문에는 글 대신 `[민감정보로 보여 저장 안 함]`(kind=sensitive), 세션 턴에는 넣지 않는다.
- 켜면 꺼져 있던 동안 쌓인 메시지(텔레그램이 최대 24시간 보관)에 오래된 순서로 답한다.
- 다른 chat이 보낸 메시지에는 답하지 않고 `live/data/rejected.jsonl`에 시각·chat_id·글자 수만 남긴다.

**세션** (설계 3-4 (가)): 혁준 마지막 메시지 뒤 30분 조용 / 혁준 메시지 20개 / `/끝` / Ctrl+C 중 먼저 오는 것에서 끝나고, 끝나면 M2c 메모 정리(3번 묻기)를 한다.
정리가 실패하면(API 오류·한도·지킴이) 그 세션은 정리 대기로 남고, 다음에 켤 때(또는 다음 세션이 끝날 때) 번호 순서대로 다시 한다.

**명령어**: `/기억` (지금 기억 줄, 읽기만) · `/틀림` (틀린 자비스 메시지에 답장으로 → 버튼 5개) · `/끝` · `/비용`. 명령어와 그 답은 대화 턴이 아니다.
`/start`(텔레그램이 봇을 처음 열 때 보냄)에는 고정 글 "안녕하세요 혁준님. 편하게 말씀 거세요."로 답한다.

**답하지 못한 턴** (지킴이·API 오류·빈 답): 혁준 말은 대화 턴으로 남기고 자비스 자리는 빈 글로 둔다. 안내 글은 텔레그램으로 보내고 원문에 `speaker=system`으로만 남긴다 (메모 AI 요청·자비스 대화 기록에는 없음). 대화 답이 비었거나 공백뿐이면(2026-12-02) 빈 메시지를 보내지 않고 같은 오류 안내로 처리하며, 콘솔에 "대화 답 비었음 (세션 N 턴 T)", `errors.jsonl`에 `empty_chat_reply`를 남긴다.

**보내지 못한 답** (2026-11-30): 답은 만들었는데 텔레그램 보내기가 실패하면 턴은 그대로 남기고(자비스 자리는 실제 답, `turn_meta.sent=false`), 원문에는 `speaker=system, kind=send_failed`로 남긴다. 다음 혁준 메시지에 답할 때 먼저 "앞의 답을 보내지 못했어요:"와 함께 그 답을 한 번 보낸다 (원문 `speaker=jarvis, kind=resent`, 다시 실패하면 `resend_failed`로 남기고 그만).
**빈 세션**: 턴이 0개인 세션은 메모 AI를 부르지 않고 `status=done, empty=true`로 닫는다. 스냅숏은 앞 세션 줄을 그대로 옮겨 쓴다 (`empty: true`).
**깨진 기록 줄**: `api_calls.jsonl`·원문 등에서 JSON으로 읽을 수 없는 줄은 건너뛰고 `errors.jsonl`에 `bad_jsonl`·파일 이름·줄 번호만 남긴다.

**입력 중 표시**: 답을 만드는 동안 typing을 4초마다 다시 보낸다 (`typing_interval`). 보내기가 실패해도 답은 계속 만든다 (`errors.jsonl`에 종류만).

**비용 지킴이**: Groq를 부르기 전마다 이번 달(한국 시간) 사용액을 `logs/*/api_calls.jsonl`(1-1) + `live/data/api_calls.jsonl`로 계산한다 (단가 `config.PRICES`). $18을 넘으면 부르지 않고 안내만 보낸다.

**설정 값**: `live/settings.py`의 `LiveSettings` 기본값 (30분, 20개, 롱 폴링 50초, 지킴이 $18, 한도 $20 (2026-11-28 $9·$10에서 올림), 백업 경로 빈 값). 바꾸려면 `live/data/settings.json`에 바꿀 것만 적는다. 예:

```json
{"idle_minutes": 60, "max_user_messages": 30, "backup_dir": "D:/어딘가/jarvis-live-backup"}
```

**데이터 위치** (모두 `live/data/`, `.gitignore`에 있어 저장소에 올라가지 않는다):

| 파일 | 내용 |
|---|---|
| `logs/YYYY-MM-DD.jsonl` | 원문, 한 줄에 메시지 하나 (ts, session, turn, speaker, text, tg_message_id, reply_to_message_id, kind). `/틀림` 표시(flag)·설명(note)도 여기 |
| `sessions/session_NNN.json` | 세션마다 턴·상태(open/pending/done)·끝난 이유 |
| `state.json` | 다음 세션 번호, 열린 세션, 정리 대기, 텔레그램 offset |
| `memory/` | 1-1과 같은 `m_history/session_NN.json`·`m_store.json`·`m_ops.jsonl` |
| `calls.jsonl` | 호출마다 tag(chat/memo_main/memo_pick/memo_missing), 모델, 토큰, 비용, 그때 기억 스냅숏 번호, 지시문(prompt), 추론 강도(reasoning_effort, 2026-12-02부터) |
| `api_calls.jsonl`, `system_prompts.jsonl` | groq_client 원문 기록 (1-1의 logs/<run>/와 같은 형식) |
| `daily.jsonl` | 날마다 기억 current 줄 수 |
| `rejected.jsonl`, `errors.jsonl` | 거절한 메시지(내용 없음), 처리 오류(종류만) |

**백업**: 하루 한 번(그날 처음 켤 때, 또는 자정 뒤 첫 세션 정리 때) `live/data/` 전체를 `backup_dir/YYYY-MM-DD/`로 복사한다. `backup_dir`이 비어 있으면 건너뛴다 (코드 기본값은 빈 값).
지금 `backup_dir`은 `live/data/settings.json`에 적은 `G:/내 드라이브/jarvis-live-backup` (Google Drive 앱의 G: 드라이브 "내 드라이브" 아래, 2026-11-28 확인: 앱 실행 중, 폴더에 시험 파일 쓰기·지우기 됨).
G: 드라이브는 Google Drive 앱이 켜져 있을 때만 있다. 앱이 꺼져 있으면 백업 복사가 실패한다.

**시험** (Groq·텔레그램 호출 없음): `python -m unittest tests.test_live_bot tests.test_live_stability tests.test_live_v3`. 대본 v4 세션 1을 봇 경로로 넣었을 때 메모 AI 요청 글 3개·스냅숏·m_ops가 1-1 M2c 경로와 같은지도 본다.

## 결과 위치

| 경로 | 내용 |
|---|---|
| `memory/<run>/a_note.md` | 방식 A의 최신 메모 |
| `memory/<run>/a_history/` | 세션별 메모와 길이 (CP 퀴즈가 그 시점 메모를 씀) |
| `memory/<run>/b_store.jsonl` | 방식 B의 대화 원문 |
| `logs/<run>/api_calls.jsonl` | 모든 HTTP 시도의 요청·응답 원문, 추론, 토큰, 한도 헤더 |
| `logs/<run>/system_prompts.jsonl` | 모든 호출의 시스템 프롬프트 전문 (시각, 태그, 모델과 함께) |
| `results/<run>/conversations/` | 대화 기록 (최종 답만) |
| `results/<run>/quiz/`, `judged/` | 퀴즈 답, LLM 채점 |
| `results/<run>/review.csv` | 사람 검증표 |
| `results/<run>/report.md`, `retention.svg` | 리포트와 그래프 |
| `results/<run>/memo_fact_trace.md` | 방식 A 메모에 사실 50개가 세션별로 남았는지 추적한 표 (`python analysis/memo_trace.py --run <run>`, API 호출 없음) |

## 설계에 없어서 정한 것

| 항목 | 정한 값 | 이유 |
|---|---|---|
| BM25 토큰화 | 어절을 글자 2개씩 자름 (`민지가` → `민지`, `지가`) | 형태소 분석기 없이 조사를 처리 |
| 검색 결과 수 | 질문마다 상위 5개 (`bm25_k`) | 예산 안에서 옛 기록과 새 기록이 함께 나올 여유 |
| 퀴즈 안내문 | "모르면 모른다고 하라"를 넣지 않음 | 그 행동 자체를 H3가 측정 |
| 묶음 힌트 방지 | 정답이 다른 문항의 질문에 나오면 다른 묶음으로 (하은·민지·태오·클라이밍) | 설계 4-2절 |
| 메모 길이 제한 | 없음 | 설계 6-2절이 메모가 커지는 양상을 측정 |
| 갱신 성공률 | 정답 ÷ E 8문항 (부분정답 제외) | "갱신 값으로 답한 비율"의 엄격한 해석 |

## Groq에서 확인한 것 (2026-11-09)

- 추론 강도 파라미터는 `reasoning_effort` (`low`/`medium`/`high`), 추론 내용은 `message.reasoning`에 옵니다. gpt-oss에는 `reasoning_format`을 쓸 수 없습니다.
- Chat Completions 문서에는 추론 토큰 수 필드가 없습니다. 코드는 `usage.completion_tokens_details.reasoning_tokens`가 오면 쓰고, 없으면 글자 수 비율로 추정해 리포트에 "추정"이라고 표시합니다. 시험 실행 후 `logs/`의 `usage`를 보고 확인하세요.
- 채점 모델: 설계의 `llama-3.3-70b-versatile`은 이 계정에서 404라 2026-11-12에 `qwen/qwen3.8-27b`(프리뷰, $0.80/$4.00)로 바꿨습니다. `reasoning_effort: "none"`으로 추론을 끄고, JSON 모드 조건에 맞춰 `reasoning_format: "parsed"`, temperature 0입니다.
- 이미 시작한 실행의 채점 모델은 채점 전에만 바꿀 수 있고, 이유가 `config.json`과 리포트에 남습니다: `python judge.py --run <run> --judge-model <모델> --reason "이유"`

## 코드 검증

네트워크 없이 가짜 Groq로 전체 흐름을 검사합니다.

```bash
python -m unittest discover tests
```
