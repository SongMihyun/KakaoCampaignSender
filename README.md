# KakaoCampaignSender (카센더)

연락처·캠페인·발송 작업을 관리하는 Windows 데스크톱 앱입니다.

## 프로젝트 구조

```
src/
├── app/              # 진입점, 경로, 버전
├── backend/
│   ├── core/         # lifecycle, logging, error_report
│   ├── database/     # SQLite 스키마·부트스트랩
│   ├── domains/      # contacts, campaigns, sending, logs, …
│   ├── integrations/ # kakaotalk, excel, windows
│   ├── stores/       # UI용 in-memory 캐시
│   └── updates/      # 온라인 업데이트
└── frontend/
    ├── app/          # MainWindow, splash
    ├── layout/       # header, navigation, statusbar
    ├── pages/        # 화면별 UI
    ├── dialogs/
    ├── utils/
    └── widgets/
```

레이어 책임·발송 흐름은 [ARCHITECTURE.md](ARCHITECTURE.md)를 참고하세요.

## 재사용 패키지 (팩스센더 등)

| 패키지 | 설명 |
|--------|------|
| `packages/kakao_win32` | Windows HWND·클립보드 |
| `packages/kakao_pc_driver` | 카카오톡 PC 발송 (`send_self_message`) |

팩스센더 `pyproject.toml` 예:

```toml
kakao-pc-driver = { path = "../KakaoCampaignSender/packages/kakao_pc_driver", develop = true }
```

```python
from kakao_pc_driver import send_self_message
send_self_message("팩스 처리 완료", my_name="본인이름")
```

예제: `examples/send_self.py` · 문서: `packages/kakao_pc_driver/README.md`

---

## 로컬 실행

```powershell
poetry install
poetry run python .\src\app\main.py
```

## 발송 대상 검색 위치

발송 화면 상단의 **검색 위치**에서 **친구 목록** 또는 **채팅 목록**을 선택합니다.
채팅 목록을 선택하려면 연락처의 **카카오톡검색명**에 카카오톡 PC에 표시되는 채팅방 제목을 정확히 입력하세요.
검색명이 비어 있으면 연락처 이름으로 검색합니다. 예약 발송은 예약을 저장할 때 선택한 위치에서 검색합니다.

## 빌드

```powershell
# 기본 (dist/build 정리 후 빌드)
.\build_exe.ps1

# 정리 없이 빌드만
.\build_exe.ps1 -NoClean
```

## 릴리스

```powershell
# 버전만 올리고 Push + Tag
.\release.ps1 -Version 0.1.16

# 로컬 빌드까지 포함
.\release.ps1 -Version 0.1.16 -BuildLocal

# dist/build 유지
.\release.ps1 -Version 0.1.16 -BuildLocal -NoClean
```

## 회귀 테스트

기능 변경 후 [REGRESSION_CHECKLIST.md](REGRESSION_CHECKLIST.md) 기준으로 확인합니다.
