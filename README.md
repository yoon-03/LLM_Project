# 📚 AI 학습 도우미 (AI Study Helper)

강의자료(`PDF`, `HWPX`)의 원하는 학습 범위를 지정하면 **핵심 요약**과 **맞춤형 문제(객관식·OX·서술형)**를 자동 생성하고, **AI 채점·이의심사·오답노트·문제 보관함**까지 한 번에 지원하는 학습 웹 애플리케이션입니다.

---

## ✨ 주요 기능

### 1. 다중 문서 포맷 및 범위 지정 학습
* **PDF 및 HWPX 지원**: PDF 페이지 단위 추출은 물론, 한글(`HWPX`) 문서의 본문·표 텍스트를 문단 경계(약 1,500자) 기준 파트 단위로 자동 분할해 범위별 학습을 지원합니다.
* **보안 PDF 잠금 해제**: 빈 암호 보안 PDF 자동 해제 및 열기 비밀번호가 설정된 PDF의 비밀번호 입력 잠금 해제를 지원합니다.

### 2. 비율(%) 기반 맞춤형 요약 및 문제 출제
* **유형별 비율 슬라이더**: 최대 생성 문항 수(1~20문항)를 설정한 뒤 **객관식 · OX 퀴즈 · 서술형** 비율(%)을 슬라이더로 조절하면 합계 100%에 맞춰 문항 수가 자동 배분됩니다.
* **억지 중복 출제 방지**: 선택한 범위의 교재 분량이 적을 경우 무리하게 유사 문제를 채우지 않고 출제 가능한 독립 개념만큼만 생성한 뒤 안내 메시지를 표시합니다.
* **LangGraph 기반 생성·검증 파이프라인**: `Structured Output`으로 응답 스키마를 강제하고, `LangGraph` 조건부 엣지를 통해 선택지 구성 및 출제 페이지 범위 이탈 여부를 자동 검증·재생성합니다.

### 3. AI 정밀 재검토(이의심사) 및 문제 교체
* **객관적 AI 이의심사**: 풀이 중 이상이 의심되는 문항에 대해 사유를 입력하면 AI가 교재 원문과 대조해 실제 출제 오류(사실 불일치, 복수 정답, 범위 이탈 등)가 인정될 때만 동일 유형의 새 문항으로 교체합니다.
* **즉시 교체**: 심사 없이 기존 문항과 중복되지 않는 동일 유형의 새 문제로 즉시 교체할 수 있습니다.

### 4. 자동 채점 · 서술형 AI 첨삭 · 근거 확인
* **유형별 채점**: 객관식·OX는 즉시 정답 여부를 판별하며, 서술형은 AI가 교재 원문 및 모범 답안과 대조해 0~100점 점수와 키워드 첨삭 피드백을 제공합니다(70점 이상 정답 인정).
* **교재 원문 근거 보기**: 채점 후 각 문항의 출처 페이지 원문 텍스트 및 PDF 페이지 이미지를 바로 펼쳐 확인할 수 있습니다.

### 5. 오답노트 및 문제 보관함
* **오답노트**: 틀린 문제는 자동 누적(`wrong_count`) 기록되며, 오답노트 탭에서 다시 풀어 정답(서술형은 70점 이상)을 맞히면 완료 처리됩니다.
* **문제 보관함**: 생성된 요약·문제·교재 원문 컨텍스트가 SQLite에 자동 저장되며, 보관함에서 이전 학습 세트를 원클릭으로 불러와 재응시하거나 삭제할 수 있습니다.

---

## 🛠 기술 스택

* **Language**: Python 3.12
* **Frontend**: Streamlit
* **AI / Agent**: LangChain, LangGraph, OpenAI API (`gpt-4o-mini`), Pydantic
* **Document Parsing**: PyMuPDF (`fitz`), Python Standard Library (`zipfile`, `xml.etree.ElementTree`)
* **Database**: SQLite3

---

## 📁 프로젝트 구조 (모듈별 역할 분담 기준)

```text
LLM_Project/
├── .env                  # OPENAI_API_KEY 환경변수 (Git 제외)
├── app.py                # Streamlit 메인 UI, 세션 상태 관리 및 탭 라우팅
├── ai_engine.py          # LangGraph 요약/출제 그래프, AI 이의심사/교체, 서술형 AI 채점
├── pdf_handler.py        # PDF/HWPX 파싱, 암호 해제, 범위 슬라이싱, 페이지 이미지 렌더링
├── database.py           # SQLite 스키마 관리, 학습 세트 보관/조회, 채점·오답노트 CRUD
├── schemas.py            # 모듈 간 공통 Pydantic 데이터 모델 정의
└── study_helper.db       # 로컬 SQLite 데이터베이스 파일 (실행 시 자동 생성)
```

---

## 🚀 설치 및 실행 방법

### 1. 가상환경 생성 및 활성화 (Windows PowerShell)
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

### 2. 패키지 설치
```powershell
python -m pip install streamlit langchain-openai langgraph pymupdf pydantic python-dotenv
```

### 3. 환경변수 설정
프로젝트 루트 경로에 `.env` 파일을 생성하고 OpenAI API 키를 입력합니다.
```env
OPENAI_API_KEY=sk-본인의_API_키_입력
```

### 4. 애플리케이션 실행
```powershell
python -m streamlit run app.py
```