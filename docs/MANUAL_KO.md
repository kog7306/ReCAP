# ReCAP 사용 설명서

ReCAP(Response-first, Coverage-aware Patrol)은 CAGE4의 다섯 Blue 에이전트를 제어하는 규칙 기반 방어 정책이다. 각 에이전트는 관측한 침해 징후에 우선 대응하고, 그 시점에 다른 대응이 필요 없으면 담당 구역을 순찰한다. 이 설명서는 설치부터 첫 실행, 결과 확인, 기존 시뮬레이션 연결과 재현 검증까지 다룬다.

## 1. 준비 및 설치

Linux 또는 WSL2에서 Git과 Python 3.10을 준비한다. GPU, 학습된 가중치, 별도의 연구 데이터는 필요하지 않다. 저장소를 내려받거나 ZIP을 푼 뒤 `pyproject.toml`이 있는 폴더에서 실행한다. 아래 예시는 Bash 기준이다.

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
python scripts/setup_cage4.py
```

설치 스크립트는 CAGE4 공식 저장소에서 고정한 커밋을 `.deps/cage-challenge-4`에 내려받고, 현재 가상환경의 `recap_cage4.pth`에 소스 경로를 등록한다. 가상환경을 다시 열 때는 `source .venv/bin/activate`만 실행하면 된다. 설치 폴더를 옮겼다면 새 가상환경에서 다시 설치한다. [사용한 CAGE4 버전](https://github.com/cage-challenge/cage-challenge-4/tree/8c3c50ca54b176c2de199847944e8dcc035497e3)

기존 CAGE4 Git 작업 사본이 같은 커밋에 있고 CybORG에 로컬 수정이 없다면 마지막 명령을 다음과 같이 바꿀 수 있다. 경로는 본인의 실제 작업 사본을 지정한다.

```bash
python scripts/setup_cage4.py --source /absolute/path/to/cage-challenge-4
```

## 2. 첫 실행

설치 직후에는 8개 전이만 실행해 입력과 행동이 정상적으로 연결되는지 확인한다.

```bash
PYTHONHASHSEED=0 python -m recap --seed 42 --steps 8
```

JSON에서 `transitions`가 8이고 `complete`가 false인지 확인한다. `occupied_agent_ticks`의 모든 행동별 수치를 더하면 5명 × 8 tick = 40이 된다. 이 명령은 전체 시나리오의 앞부분만 실행하므로 임무 단계 길이는 그대로다.

에피소드 전체를 실행하고 결과를 파일로 저장하려면 다음 명령을 사용한다.

```bash
mkdir -p runs
PYTHONHASHSEED=0 python -m recap --seed 42 > runs/seed-42.json
python -m json.tool runs/seed-42.json
```

전체 실행에는 약간의 시간이 걸린다. 정상 종료 시 `complete`가 true이고 전이는 499회다. 관측 시각이 tick 0부터 tick 499까지이므로 두 관측 사이의 전이가 499개다. 팀의 전체 점유시간은 5명 × 499 tick = 2,495 agent-tick이다.

## 3. 실행 결과 읽기

| 출력 필드 | 의미 |
|---|---|
| `policy`, `version` | 실행한 방어 정책과 배포 패키지 버전 |
| `seeds` | 환경, 정책, 전역 난수 초기값 |
| `team_return` | 실제 실행한 전이에 대한 팀 보상의 합. 종료 전이가 있으면 포함 |
| `official_example_return` | CAGE4 평가 예제에 맞춰 마지막 전이를 제외한 팀 보상. 부분 실행에서는 null |
| `action_starts` | 행동 종류별로 새로 시작한 횟수 |
| `occupied_agent_ticks` | 진행 중인 행동까지 포함해 에이전트가 소비한 시간 |

CAGE4는 같은 팀 보상을 각 Blue 에이전트에 전달한다. 다섯 명의 보상을 합하면 다섯 배로 계산되므로 한 전이에서 한 번만 집계한다. 비용과 벌점이 반영된 보상은 높을수록 유리하다. 예를 들어 한 번의 Analyse를 끝내는 데 2 tick이 들면 시작 횟수는 1, 점유시간은 2 agent-tick이다. 임무 가용률이나 Impact 지연을 구하려면 해당 사건을 별도로 관측하는 평가기가 필요하다.

## 4. 동작 원리

1. 에이전트는 자신의 최신 관측과 과거 실행 기록을 읽는다. 진행 중인 행동이 있으면 관측을 갱신하고 해당 행동을 이어 간다.
2. 현재 임무 또는 다음 단계에 필요한 통신을 제때 다시 열 수 있도록 시간을 확보한다.
3. 근거와 유효기간에 따라 Restore, Remove, 대응 목적의 Analyse, 방향별 Block, 서버 Decoy 등의 우선순위를 판단한다. 성공한 복구 뒤에 다시 관측한 파일 근거는 복구 이전 사건과 구분한다.
4. 대기하게 된 시점에 적격한 Analyse를 수행할 여유가 있으면 미조사 호스트부터 선택한다. 모든 후보를 조사했다면 마지막 조사 완료 시각이 가장 오래된 호스트를 고른다. 동률은 균등 추첨한다.
5. 환경에서 실제 실행한 행동과 메시지를 확인한 뒤 실행 이력을 갱신한다. 점검 완료 시각은 담당자가 해당 호스트의 Analyse 완료를 확인한 시각이다.

예를 들어 tick 22에 점검 가능한 A, B, C의 마지막 조사 완료 시각이 각각 12, 미조사, 17이라면 B를 고른다. B의 완료가 tick 24에 확인되고 다음 순찰 시점에도 같은 호스트들이 적격하면 A가 우선이다. 그 사이 대응 업무가 생기면 다음 순찰 시각은 늦어질 수 있다. 세부 기준은 [정책 설명](POLICY.md)에 정리했다.

## 5. Python에서 직접 사용

[팀 실행 예제](../examples/run_team.py)는 주기별 행동 선택과 결과 수신을 보여준다. 아래 명령으로 실행할 수 있다.

```bash
PYTHONHASHSEED=0 python examples/run_team.py
```

다른 실험 코드에서 기본 환경 한 에피소드의 요약만 받으려면 다음과 같이 호출한다.

```python
from recap.runner import run_episode

summary = run_episode(env_seed=42, policy_seed=42, global_seed=42)
print(summary["team_return"], summary["action_starts"])
```

이미 만든 기본 Enterprise 환경이 있다면 초기화 전에 `build_team`을 호출한다.

```python
from recap import build_team

team = build_team(env, policy_seed=42, base_seed=42, horizon=500)
observations = team.reset(42)
```

이후 `team.decide(observations)`가 반환한 행동 객체를 그대로 `team.step(actions)`에 전달한다. 래퍼가 에이전트별 8비트 메시지와 실행 확인을 처리한다. 모든 에이전트가 종료되면 `team.finish(observations)`를 한 번 호출한다. 새 에피소드에는 새 팀을 생성한다. 정책을 비교할 때는 각 에피소드를 별도 프로세스에서 실행해 Python과 NumPy 전역 난수의 영향을 관리한다.

## 6. 재현 및 테스트

```bash
python -m unittest discover -s tests -v
PYTHONHASHSEED=0 python -m unittest discover -s tests -p parity_episode.py -v
```

첫 명령은 합성 입력으로 규칙을 검사한다. 두 번째 명령은 원본의 기술 검증 시드로 에피소드 전체를 재실행한다. 행동과 메시지, 관측, 실제 행동 점유와 조사 대상, 팀 보상, 마지막 관측의 다섯 가지 SHA-256 값이 기준과 일치하는지 확인한다.

같은 기술 검증 사례의 수치만 보고 싶으면 아래처럼 실행한다.

```bash
PYTHONHASHSEED=0 python -m recap --seed 1011898873 --policy-seed 1711983438 --global-seed 1984927156
```

원본의 기준값은 팀 보상 −156점, Analyse 시작 1,092회, Restore 시작 48회다. 이 값은 코드의 재현을 확인하는 한 사례다. 성능 비교에 쓰인 독립 시드 평균은 별도 실험에서 측정했다.

`--seed`는 환경과 순찰 동률 처리에 쓰인다. `--policy-seed`는 연구 실행 기록과 호환되도록 담당자별 시드를 정한다. CLI에서 이 값만 변경하면 순찰 동률 추첨 결과는 그대로다. `--global-seed`는 Python과 NumPy의 전역 난수를 설정한다. 두 선택 인자를 생략하면 `--seed` 값을 사용한다. `PYTHONHASHSEED`는 Python을 시작하기 전에 지정한다.

## 7. 자주 발생하는 문제

- **CybORG를 찾지 못할 때** 가상환경을 활성화하고 `python scripts/setup_cage4.py`를 실행한 뒤 Python을 다시 시작한다. `python -c "import CybORG; print(CybORG.__file__)"`로 실제 소스 위치를 확인한다.
- **다른 버전의 CAGE4를 불러올 때** 기존 `PYTHONPATH`와 현재 가상환경의 경로를 확인한다. 사용 중인 작업 사본에 수정사항이 있다면 새 가상환경과 별도 작업 사본을 사용한다.
- **Gym 유지보수 안내가 출력될 때** 표준 오류로 전달되는 안내와 JSON 실행 결과를 구분한다. 실행 성공 여부는 종료 코드와 `complete` 값으로 확인한다.
- **재현 검사가 실패할 때** 고정 커밋, Python 3.10, 세 시드, `PYTHONHASHSEED=0`을 확인하고 새 프로세스에서 검사를 반복한다. 어떤 항목이 달랐는지는 테스트의 `stream` 이름에서 확인할 수 있다.
