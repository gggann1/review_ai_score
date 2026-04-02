# 🎓 리뷰 AI 자동 채점 시스템 — 슈퍼 튜토리얼

## Part 1: 전체 구조와 실행 흐름

---

## 1. 이 프로그램은 뭘 하는 건가?

> **한 줄 요약**: 11번가 쇼핑몰에 올라온 **동영상 리뷰**를 AI가 자동으로 보고 점수를 매기는 프로그램

### 왜 필요한가?

11번가에는 매일 수천 개의 동영상 리뷰가 올라옵니다. 사람이 일일이 보고 "이 리뷰 괜찮은가?"를 판단하려면 너무 오래 걸립니다. 이 프로그램은 그 작업을 **AI가 자동**으로 합니다.

### 프로그램이 판단하는 것

| 판단 항목 | 설명 | 예시 |
|-----------|------|------|
| **부적합 리뷰** (0점) | 리뷰로서 가치가 없는 영상 | 다른 상품 영상, 화면 재촬영, 바닥만 찍힌 영상 |
| **품질 점수** (0~5점) | 리뷰 영상의 품질을 5점 만점으로 채점 | 상품이 잘 보이는지, 다양한 각도인지, 움직임이 있는지 |

---

## 2. 파일 구성 — 각 파일이 하는 일

```
리뷰 AI 자동 채점 파일/
├── .env                    ← API 키 저장 (비밀번호 같은 것)
├── config.py               ← 설정값 모음 (경로, 모델명 등)
├── main.py                 ← 프로그램 시작점 (엑셀 읽기 → 처리 → 저장)
├── video_utils.py          ← 영상 관련 (다운로드, 프레임추출, 크롤링)
├── zero_point.py           ← 2단계: 부적합(0점) 판정
├── five_point.py           ← 3단계: 5점제 품질 채점
├── zero_point_rules.json   ← 부적합 판정 규칙 (JSON 설정파일)
├── 검수파일.xlsx            ← 입력 파일 (리뷰 목록)
├── output/                 ← 결과 엑셀이 저장되는 폴더
└── temp_videos/            ← 다운로드된 영상 임시 저장 폴더
```

---

## 3. 전체 실행 흐름 — 리뷰 1건이 처리되는 과정

```mermaid
flowchart TD
    A["🚀 main.py 실행"] --> B["📊 엑셀에서 리뷰 목록 읽기"]
    B --> C["🔄 리뷰 1건씩 비동기 처리 시작"]
    
    C --> D["1️⃣ 메타데이터 수집\n(리뷰 페이지 크롤링)"]
    D --> E["2️⃣ 영상 다운로드\n(mp4 파일 저장)"]
    E --> F["3️⃣ 프레임 추출\n(OpenCV로 영상→이미지)"]
    
    F --> G{"프레임 추출 성공?"}
    G -->|실패/검은화면| H["❌ 0점 처리"]
    G -->|성공| I["4️⃣ 2단계: 부적합 탐지\n(CV감지 + GPT-4o)"]
    
    I --> J{"부적합?"}
    J -->|"0점 (부적합)"| K["❌ 0점 확정"]
    J -->|"pass (정상)"| L["5️⃣ 3단계: 5점제 평가\n(GPT-4o)"]
    
    L --> M["📝 결과를 엑셀에 저장"]
    H --> M
    K --> M
```

### 핵심 포인트
- **1단계** (프레임 추출)은 **1번만** 실행하고, 그 결과를 2단계와 3단계가 **공유**합니다
- **2단계**에서 부적합이면 3단계는 **건너뜁니다** (시간 절약)
- 여러 리뷰를 **동시에** 처리합니다 (비동기 처리, 최대 10건 동시)

---

## 4. 핵심 코드로 보는 실행 흐름

### 4-1. 프로그램 시작 (`main.py` 444행)

```python
if __name__ == "__main__":
    main()
```

> **배경지식**: `if __name__ == "__main__"` 은 "이 파일을 직접 실행했을 때만 아래 코드를 실행해라"라는 뜻입니다. 다른 파일에서 import할 때는 실행되지 않습니다.

### 4-2. 엑셀에서 리뷰 데이터 읽기 (`main.py` 217~260행)

```python
# 엑셀 파일 열기
df = pd.read_excel(INPUT_EXCEL_PATH, header=1)

# 각 행에서 필요한 정보 추출
for i in range(len(df)):
    rev_id = df.iloc[i, get_idx(["리뷰번호"], 3)]      # 리뷰 고유번호
    h_url  = df.iloc[i, get_idx(["리뷰URL"], 7)]       # 리뷰 페이지 URL
    cat1   = str(df.iloc[i, get_idx(["대카테고리"], 11)]) # 대카테고리
    cat2   = str(df.iloc[i, get_idx(["중카테고리"], 12)]) # 중카테고리
    cat3   = str(df.iloc[i, get_idx(["소카테고리"], 13)]) # 소카테고리
    category_info = " > ".join([cat1, cat2, cat3])
    # → 예: "패션의류 > 남성의류 > 티셔츠"
```

> 엑셀의 카테고리 정보는 나중에 GPT-4o에게 "이 영상에 나온 물건이 이 카테고리와 맞는지" 판단하게 할 때 사용됩니다.

### 4-3. 리뷰 1건 통합 처리 (`main.py` 41~183행)

```python
async def process_one_review(sem, session, row_data, zero_rules):
    # 1) 메타데이터 수집 (크롤링)
    mp4_links, p_img_url, p_name, p_opt, p_text = await fetch_review_metadata(session, h_url)
    
    # 2) 영상 다운로드
    dl_ok = await download_video_direct(session, url, tmp)
    
    # 3) 프레임 추출 (1회만 — 2,3단계 공유)
    status, frames_bgr, duration_sec, avg_motion = extract_frames(tmp)
    
    # 4) 2단계: 부적합 탐지
    zero_res = await run_zero_point_phase(frames_bgr, ...)
    
    # 5) pass이면 → 3단계: 5점제 평가
    if zero_res["zero_score"] != "0":
        quality_res = await run_5point_phase(frames_bgr, category_info)
```

> **`async`/`await`란?**: 여러 작업을 동시에 처리하기 위한 파이썬 문법입니다. 리뷰 A의 다운로드를 기다리는 동안 리뷰 B의 처리를 시작할 수 있습니다.

### 4-4. 동시 처리 (`main.py` 281~283행)

```python
sem   = asyncio.Semaphore(MAX_CONCURRENT_TASKS)  # 최대 10개 동시 처리
tasks = [safe_process(sem, session, d, zero_rules) for d in tasks_data]
results = await tqdm_asyncio.gather(*tasks)  # 모든 리뷰 동시 처리 + 진행바 표시
```

> **Semaphore**: "동시에 최대 10개까지만 처리해라"라는 제한을 거는 장치입니다. 너무 많이 동시에 하면 서버에 부담이 됩니다.

---

## 5. config.py — 설정의 중심

```python
# OpenAI API 클라이언트 생성
openai_client = OpenAI(
    base_url=os.getenv("OPENAI_BASE_URL"),  # API 서버 주소
    api_key=os.getenv("OPENAI_API_KEY")     # API 인증 키
)
GPT_MODEL = "gpt-4o"  # 사용할 AI 모델

MAX_CONCURRENT_TASKS = 10  # 동시 처리 리뷰 수
TEST_MODE = False          # True면 5건만 테스트
```

> **`.env` 파일**: API 키 같은 민감한 정보를 코드에 직접 적지 않고 별도 파일에 저장합니다. `load_dotenv()`가 이 파일을 읽어서 환경변수로 등록합니다.

---

> **📌 Part 2에서 다룰 내용**: 크롤링(메타데이터 수집)과 OpenCV(프레임 추출)의 상세 원리
