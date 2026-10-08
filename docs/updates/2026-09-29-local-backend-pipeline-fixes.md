# 로컬 백엔드 파이프라인 복구: 이미지/영상 생성이 안 되던 원인들

- 브랜치: `ui-ux-integration`
- 배경: "아이템 이미지 생성이랑 비디오 생성이 안 된다"는 문제를 따라가다 로컬 개발 환경(`mithril-backend`를 uvicorn/taskiq로 직접 띄우는 방식) 자체에 연쇄적인 문제가 있었던 것을 발견하고 고쳤다. 프론트엔드 코드 변경은 없음 — 전부 로컬 실행 환경/설정 문제였다.

## 발견된 문제와 원인 사슬

로컬에서 이미지 생성 작업(`prop-design-jobs`, `bg-sheet` 등)을 큐에 넣어도 프론트엔드가 완료 상태를 영영 못 받아오는 증상이 있었다. 원인을 역추적하니 다음이 순서대로 얽혀 있었다:

1. **`firebase_admin` 모듈 없음** — Windows Store Python으로 `uvicorn`은 떠 있었지만 백엔드 전체 의존성이 설치되어 있지 않았음. `pip install -r requirements.txt`로 해결.
2. **`taskiq==0.13.0`이 `taskiq-redis==1.2.2`와 깨짐** — `pip install`이 최신 `taskiq 0.13`을 받았는데, 이 버전이 `taskiq.compat.model_dump`/`model_validate`를 제거해서 `taskiq-redis`가 import 시점에 `ImportError`로 죽음(워커가 계속 크래시-재시작 루프). `requirements.txt`에 `taskiq>=0.11.0,<0.13.0`으로 상한을 걸어 고정.
3. **WSL Redis가 백그라운드로 띄우면 곧 꺼짐** — `wsl -d Ubuntu -- redis-server --daemonize yes`로 띄우면 처음엔 `PONG` 응답이 오지만, `wsl.exe` 프로세스가 종료되는 순간 WSL2 VM 자체가 함께 내려가면서 Redis도 같이 죽는다(데몬으로 띄워도 소용없음 — WSL2는 마지막 `wsl.exe`가 종료되면 VM을 자동 종료시킴). `wsl -d Ubuntu -- redis-server --port 6379`를 **포그라운드로, 백그라운드 셸 태스크 안에서** 실행해 `wsl.exe` 프로세스가 계속 붙어있게 해야 안정적으로 유지됨.
4. **(가장 중요) `FIRESTORE_EMULATOR_HOST`가 `.env`에만 있고 실제로는 한 번도 적용된 적이 없었음** — 아래 별도 절 참고.

## ⚠️ 중요: `.env`의 `FIRESTORE_EMULATOR_HOST`는 지금까지 아무 효과가 없었다

`mithril-backend/app/config.py`의 `Settings`는 `pydantic_settings.BaseSettings(env_file=".env")`를 쓴다. 이 방식은 **`Settings` 클래스에 필드로 선언된 값만** `.env`에서 읽어와 `Settings` 객체에 채워 넣는다 — `os.environ`(진짜 프로세스 환경 변수)에는 절대 반영하지 않는다.

그런데 `mithril-backend`의 어떤 Python 파일에도 `FIRESTORE_EMULATOR_HOST`를 `Settings` 필드로 선언한 곳이 없다(코드베이스 전체 검색 결과 0건). 즉 `.env`에 이 값을 적어둬도:
- `Settings` 객체가 읽어가지도 않고,
- `os.environ`에도 반영되지 않는다.

반면 `google-cloud-firestore` SDK는 에뮬레이터 사용 여부를 판단할 때 **`os.environ["FIRESTORE_EMULATOR_HOST"]`를 직접 읽는다.** 이 값이 `os.environ`에 없으면 SDK는 실제 프로덕션 Firestore 프로젝트에 연결한다.

**결론: `.env` 파일에만 `FIRESTORE_EMULATOR_HOST`를 적어두고 `uvicorn`/`taskiq`를 평소처럼 실행해 온 경우, 백엔드는 로컬 에뮬레이터가 아니라 실제 프로덕션 Firestore에 계속 쓰고 있었을 가능성이 있다.** 로컬 테스트로 만든 잡/문서/이미지 참조가 프로덕션 데이터에 섞여 들어갔을 수 있다는 뜻이므로, 프로덕션 Firestore의 `job_queue`, `props`, `backgrounds` 등 컬렉션에 테스트성 데이터가 있는지 한 번 확인해볼 가치가 있다.

### 임시 해결 방법 (이번에 적용)

`uvicorn`/`taskiq`를 띄우기 직전에 **실제 프로세스 환경 변수**로 지정한다:

```powershell
$env:FIRESTORE_EMULATOR_HOST = "localhost:8080"
python -m uvicorn app.main:app --reload --port 8000
```

```powershell
$env:FIRESTORE_EMULATOR_HOST = "localhost:8080"
python -m taskiq worker app.workers.broker:broker app.workers.tasks
```

이렇게 하면 `os.environ`에 직접 들어가므로 Firestore SDK가 정상적으로 에뮬레이터를 바라본다. `mithril-backend/.env`도 `172.26.208.1:8080`(WSL 게이트웨이 기준)에서 `localhost:8080`(네이티브 Windows 기준)으로 갱신해뒀지만, 위에서 설명했듯 **이 `.env` 값 자체는 여전히 아무 효과가 없다** — 사람이 참고할 문서 성격으로만 남겨둔 것이고, 실제로 에뮬레이터를 타게 하려면 매번 위 커맨드처럼 프로세스 환경 변수로 넘겨야 한다.

### 제안하는 영구 해결책 (미구현 — 별도 작업 필요)

이 프로젝트의 작업 원칙상(기획 → 승인 → 구현) 코드는 바로 고치지 않았다. 다음 중 하나를 정식 작업으로 진행하는 것을 제안한다:

1. `app/config.py`의 `Settings`에 `firestore_emulator_host: str | None = None`을 필드로 추가하고, 앱 시작 시(`main.py`의 startup 훅 등에서) 이 값이 있으면 `os.environ["FIRESTORE_EMULATOR_HOST"] = settings.firestore_emulator_host`로 명시적으로 반영. `.env` 파일 하나만 고치면 되게 만드는 방법.
2. 또는 로컬 개발 문서에 "반드시 `$env:FIRESTORE_EMULATOR_HOST`로 실행하라"고 못 박고, `README.md`/`mithril-backend/README.md`에 실행 커맨드 예시를 추가.

## 함께 고친, 이번 세션과 무관하지 않은 프론트엔드 버그

- **`personExclusion.ts`의 "no X or Y" 부정 스캔 한계**: 배경 생성 프롬프트에 `"no characters or people"`처럼 접속사로 묶어 쓰면, `NEGATION_RE`가 "no X" 패턴을 항목별로 하나씩만 인식해서 뒤쪽 "people"이 부정 처리 없이 그대로 금칙어로 걸린다. `generateIpBackground()`([PropDesigner/index.tsx](../src/components/Mithril/PropDesigner/index.tsx))의 프롬프트를 `"no characters, no people"`처럼 "no"를 항목마다 반복하는 문구로 바꿔서 해결. `personExclusion.ts` 정규식 자체를 고치는 것도 가능하지만, 이번에는 이 함수를 호출하는 다른 곳들에 영향이 갈 수 있어 프롬프트 문구만 조정.
- **`PropDesigner`의 스토리보드 게이트 버그**: IP→영상은 `hasStoryboard`가 항상 false라서 감지/생성 패널 전체가 숨겨져 있었다 — 사용자가 겪던 "아이템 이미지 생성이 안 된다"는 문제의 실제 원인. `hasWorkableProps`로 게이트 조건을 확장해 해결(자세한 내용은 [2026-09-29 캐릭터 생성 재설계](2026-09-29-ip-to-video-character-creation.md) 문서 참고).

## 검증 상태

- 위 조합(WSL Redis 포그라운드 + Firestore emulator 프로세스 환경 변수 + taskiq 버전 고정)으로 로컬에서 캐릭터/아이템 이미지 생성 잡이 제출 → 완료까지 정상 동작하는 것을 Firestore 에뮬레이터 REST API 직접 조회로 확인함(`job_queue` 문서가 `completed`로 전이되는 것 확인).
- 영구 해결책(1번 항목)은 코드 변경이 필요하므로 별도 승인 후 진행 필요.
