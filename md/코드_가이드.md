# 📖 리뷰 AI 자동 채점 시스템 — 코드 완전 해설서

> 이 문서는 곽주봉 개발자가 작성한 코드를 **Python 초급자가 이해·수정·확장**할 수 있도록 작성한 가이드입니다.
> 
> "이 코드가 뭘 하는 거야?" → "내가 어디를 고치면 되지?" 를 바로 찾을 수 있게 구성했습니다.

---

## 1. 이 프로그램은 뭘 하는 건가요?

한 문장 요약: **엑셀에 적힌 리뷰 영상 URL을 하나씩 읽어서 AI가 채점한 뒤, 결과를 엑셀에 다시 써주는 프로그램**입니다.

```
검수파일.xlsx (입력)
    ↓
  main.py 실행 (python main.py)
    ↓
  output/5Point_Integrated_날짜.xlsx (결과)
```

### 채점 과정 (리뷰 1건 기준)

```mermaid
flowchart TD
    A["엑셀에서 리뷰 1건 읽기"] --> B["리뷰 페이지에서\n영상 URL 찾기"]
    B --> C["영상 다운로드"]
    C --> D["영상에서 프레임(사진) 추출"]
    D --> E{"2단계: 부적합 탐지\n이 영상이 0점짜리인가?"}
    E -->|"0점 (부적합)"| F["0점 기록\n3단계 건너뛰기"]
    E -->|"pass (정상)"| G{"3단계: 5점제 평가\n품질·가시성·행동성"}
    G --> H["1~5점 기록"]
    F --> I["엑셀에 결과 쓰기"]
    H --> I
```

> [!IMPORTANT]
> **핵심 포인트**: 2단계에서 부적합(0점)으로 판정되면 3단계는 아예 실행하지 않습니다. 이렇게 해서 AI API 비용을 절약합니다.

---

## 2. 파일 구조 한눈에 보기

```
리뷰 AI 자동 채점 파일/
│
├── .env                      ← API 키 보관 (절대 공유 금지!)
├── zero_point_rules.json     ← 부적합 판정 규칙 (JSON)
├── 검수파일.xlsx              ← 입력 엑셀
│
├── config.py          ① 설정값 모음 (93줄)
├── video_utils.py     ② 영상 처리 (371줄)
├── zero_point.py      ③ 부적합 탐지 (418줄)
├── five_point.py      ④ 5점제 평가 (225줄)
├── main.py            ⑤ 실행 진입점 (446줄)
│
├── temp_videos/       ← 임시 다운로드 폴더 (자동 생성, 자동 삭제)
└── output/            ← 결과 엑셀 저장 폴더 (자동 생성)
```

### 파일 간 관계 (누가 누구를 부르는가)

```mermaid
flowchart LR
    config["config.py\n설정값 창고"]
    video["video_utils.py\n영상 처리"]
    zero["zero_point.py\n부적합 탐지"]
    five["five_point.py\n5점제 평가"]
    main["main.py\n총괄 지휘"]

    config --> video
    config --> zero
    config --> five
    config --> main
    video --> zero
    video --> main
    zero --> main
    five --> main
```

> [!TIP]
> 화살표 방향 = `import` 방향. `config.py`가 맨 위에 있으므로 다른 파일에 의존하지 않습니다. 어디서든 안전하게 import 가능.

---

## 3. 각 파일 상세 해설

---

### ① config.py — "설정값 창고" (93줄)

**역할**: 프로그램 전체에서 공통으로 쓰는 설정값을 한 곳에 모아둔 파일.

#### 주요 설정값과 의미

| 변수명 | 현재 값 | 설명 | 바꿀 상황 |
|--------|---------|------|-----------|
| `BASE_DIR` | (자동 감지) | config.py가 있는 폴더 경로 | 바꿀 필요 없음 |
| `INPUT_EXCEL_PATH` | `./검수파일.xlsx` | 입력 엑셀 경로 | 파일 이름이 바뀌면 |
| `GPT_MODEL` | `"gpt-4o"` | AI 모델 이름 | 더 싼/비싼 모델로 바꿀 때 |
| `MAX_CONCURRENT_TASKS` | `10` | 동시 처리 건수 | 서버 성능에 따라 조절 |
| `TEST_MODE` | `False` | 테스트 모드 on/off | `True`로 바꾸면 5건만 처리 |
| `TEST_LIMIT` | `5` | 테스트 시 처리 건수 | 테스트 건수 늘릴 때 |
| `DUPLICATE_HASH_THRESHOLD` | `15` | 중복 판단 민감도 | 숫자↓ = 더 엄격 |

#### 설정을 바꾸는 예시

**"5건만 테스트해보고 싶다"** → [config.py](file:///c:/Users/YJ/Desktop/TF/ai/리뷰%20AI%20자동%20채점%20파일/config.py#L58-L59) 열고:
```python
TEST_MODE = True    # False → True로 변경
TEST_LIMIT = 5      # 원하는 건수
```

**"AI 모델을 바꾸고 싶다"** → [config.py](file:///c:/Users/YJ/Desktop/TF/ai/리뷰%20AI%20자동%20채점%20파일/config.py#L52):
```python
GPT_MODEL = "gpt-4o-mini"    # 더 저렴한 모델
```

#### .env 파일 형식 (API 키)

```
OPENAI_API_KEY=sk-xxxxxxxxxxxxxxx
OPENAI_BASE_URL=https://api.openai.com/v1
```

> [!CAUTION]
> `.env` 파일은 절대 다른 사람에게 공유하지 마세요. API 키가 노출되면 요금이 폭탄처럼 나올 수 있습니다.

#### log() 함수

```python
def log(msg: str):
    print(msg)
```

현재는 단순히 `print`하지만, 나중에 파일에 기록하고 싶으면 이 함수만 수정하면 프로그램 전체의 로그가 바뀝니다.

---

### ② video_utils.py — "영상 처리 담당" (371줄)

**역할**: 영상을 찾고 → 다운로드하고 → 프레임(사진)을 뽑는 모든 작업.

#### 함수 목록

| 함수명 | 줄 | 하는 일 | 비유 |
|--------|-----|---------|------|
| `fetch_review_metadata()` | 45 | 리뷰 URL에서 영상 주소·상품정보 수집 | "쇼핑몰 페이지 열어서 영상 링크 찾기" |
| `get_image_b64()` | 158 | 상품 이미지를 다운받아 base64 문자열로 변환 | "사진을 텍스트로 바꾸기 (AI가 읽을 수 있게)" |
| `download_video_direct()` | 181 | 영상 파일 다운로드 (3번 재시도) | "인터넷에서 mp4 파일 받기" |
| `extract_frames()` | 220 | 영상에서 대표 프레임(사진) 추출 | "영상에서 중요한 장면 캡처하기" |
| `create_frame_grid_b64()` | 312 | 프레임들을 격자 이미지로 합치기 | "캡처한 사진들을 한 장에 타일처럼 붙이기" |
| `check_and_register_hash()` | 333 | 같은 회원의 중복 영상 감지 | "전에 본 영상이랑 똑같은지 체크" |

#### 핵심 1: 영상 URL 찾는 우선순위 (fetch_review_metadata)

```
1순위: URL에서 contNo를 추출 → 내부 LAN 서버 주소 조립
       예: contNo=257623319
       → http://10.240.129.13/review/257623319/257623319.mp4

2순위: 리뷰 페이지 HTML에서 <source src="...mp4"> 찾기 (lxml XPath)

3순위: HTML에서 movieUrl 이라는 hidden input 찾기 (정규식)

4순위: HTML 전체에서 .mp4 / .m3u8 URL 패턴 찾기 (정규식)
```

> [!TIP]
> 나중에 영상 저장 위치가 바뀌면 [video_utils.py 52~58줄](file:///c:/Users/YJ/Desktop/TF/ai/리뷰%20AI%20자동%20채점%20파일/video_utils.py#L52-L58)의 `lan_video_url` 부분만 수정하면 됩니다.

#### 핵심 2: 프레임 추출 과정 (extract_frames)

```
영상 열기
  ↓
영상 길이 확인 → 프레임 수 결정
  · 15초 미만: 8장
  · 15~30초:  10장
  · 30~60초:  12장
  · 60초 이상: 15장
  ↓
가중 샘플링으로 프레임 위치 결정
  · 전반부 40% + 후반부 50% + 마지막 5%
  (후반부에 더 많은 프레임 → 상품 사용 장면은 보통 뒤쪽에 나오므로)
  ↓
MSE 기반 중복 제거
  · 앞뒤 프레임이 거의 같으면(MSE ≤ 80) 하나만 남김
  ↓
검은 화면 체크
  · 평균 밝기 < 5.0이면 "BlackScreen" 판정
  ↓
결과 반환: (상태, 프레임 리스트, 영상 길이, 평균 움직임)
```

> [!NOTE]
> **MSE란?** Mean Squared Error(평균 제곱 오차). 두 이미지를 픽셀 단위로 비교해서 "얼마나 다른지"를 숫자로 표현한 것입니다. 숫자가 클수록 두 이미지가 많이 다릅니다. 80보다 크면 "다른 장면"이라고 판단합니다.

#### 핵심 3: base64란?

AI API에 이미지를 보내려면 이미지 파일을 "텍스트 문자열"로 변환해야 합니다.
`base64`는 바이너리 데이터(이미지)를 ASCII 텍스트로 인코딩하는 방식입니다.

```
이미지 파일 (jpg) → base64 인코딩 → "iVBORw0KGgo..." 같은 긴 문자열
                                      ↓
                              AI API에 전송 가능
```

---

### ③ zero_point.py — "부적합(0점) 탐지" (418줄)

**역할**: 이 영상이 0점 처리 대상인지 판단. **CV(컴퓨터 비전) + AI 이중 검증**.

#### 0점 판정 항목 5가지

| 항목 | 코드 키 | 의미 |
|------|---------|------|
| 다른 상품 | `is_wrong_product` | 구매한 상품과 전혀 다른 게 찍혀 있음 |
| 무관 영상 | `is_irrelevant` | 상품과 완전히 관계없는 영상 |
| 택배 상자만 | `is_delivery_box_only` | 상자만 보임 → **pass 처리** (0점 아님!) |
| 화면 재촬영 | `is_screen_recapture` | 다른 화면을 폰으로 다시 찍은 영상 |
| 확인 불가 | `is_unverifiable` | 너무 어둡거나 흐려서 상품을 전혀 알 수 없음 |

#### 처리 흐름

```mermaid
flowchart TD
    A["프레임 받기"] --> B["중복 영상 체크\n(이 회원이 같은 영상을 또 올렸나?)"]
    B -->|"중복!"| C["0점 즉시 확정"]
    B -->|"중복 아님"| D["CV(컴퓨터 비전) 사전 감지"]
    D --> E["AI API에 프레임 + 상품정보 전송"]
    E --> F{"AI 판정 결과"}
    F -->|"is_wrong_product = true"| G["0점"]
    F -->|"is_irrelevant = true"| G
    F -->|"is_screen_recapture = true"| G
    F -->|"is_unverifiable = true"| G
    F -->|"is_delivery_box_only = true"| H["pass (0점 아님)"]
    F -->|"모두 false"| I["pass (정상)"]
```

#### CV(컴퓨터 비전) 감지 — AI 호출 전에 미리 체크

AI를 호출하기 전에 OpenCV로 "화면 재촬영" 여부를 먼저 체크합니다. 이 결과를 AI에게 "힌트"로 전달합니다.

| 감지 항목 | 함수 | 무엇을 보나 |
|-----------|------|-------------|
| 어두운 테두리 | `_has_uniform_dark_border()` | 화면 가장자리가 검은색이면 → 다른 화면을 찍은 것일 수 있음 |
| 모아레 패턴 | `_has_moire_pattern()` | 화면을 찍으면 생기는 물결 무늬 감지 (주파수 분석) |
| 상태바 패턴 | `_has_statusbar_pattern()` | 화면 위쪽에 폰 상태바가 보이는지 |
| 화면 속 화면 | `_has_screen_in_screen()` | 프레임 안에 직사각형(화면) 형태가 있는지 |

**투표 방식**: 각 프레임마다 위 4가지를 체크하고, 40% 이상의 프레임에서 의심되면 "재촬영 의심" 힌트를 AI에게 전달합니다.

> [!NOTE]
> CV 결과는 최종 판단이 아니라 **AI에게 전달하는 참고 정보**입니다. 최종 판단은 AI가 합니다.

#### 부적합 규칙 파일 (zero_point_rules.json)

AI에게 보내는 프롬프트의 규칙을 JSON 파일로 관리합니다. 규칙을 바꾸고 싶으면 이 JSON 파일만 수정하면 코드 변경 없이 AI의 판단 기준을 바꿀 수 있습니다.

---

### ④ five_point.py — "5점제 품질 평가" (225줄)

**역할**: 부적합이 아닌 영상에 대해 5점 만점으로 품질 채점.

#### 채점 항목

| 항목 | 점수 범위 | 판단 기준 |
|------|----------|-----------|
| **품질** (Quality) | 0~1점 | 상품이 식별 가능한가? |
| **가시성** (Visibility) | 0~2점 | 상품이 충분히 보이는가? (다각도 촬영 등) |
| **행동성** (Action) | 0~2점 | 프레임 간 변화가 있는가? (사용, 착용 등) |
| **총점** | 0~5점 | 위 3개 합산 |

#### 처리 흐름

```
프레임 리스트 받기
  ↓
make_grid_b64(): 프레임들을 격자 이미지 1장으로 합치기
  ↓
build_5point_prompt(): 채점 기준 프롬프트 생성
  ↓
call_5point_ai_api(): AI API 호출 (최대 3번 재시도)
  ↓
JSON 결과 파싱:
  {"quality": 1, "visibility": 2, "action": 1, "total_score": 4, "reason": {...}}
```

#### 채점 기준을 바꾸고 싶다면

[five_point.py의 build_5point_prompt() 함수](file:///c:/Users/YJ/Desktop/TF/ai/리뷰%20AI%20자동%20채점%20파일/five_point.py#L25-L131) 안의 `user_prompt` 문자열을 수정하면 됩니다.

예를 들어, **"착용샷이 있으면 가시성 무조건 2점"** 규칙을 추가하고 싶다면:

```python
# user_prompt 안에 이런 줄을 추가:
# - 착용샷이 명확하면 가시성은 무조건 2점을 부여한다
```

> [!TIP]
> `build_5point_prompt()` 안의 텍스트가 곧 AI에게 전달하는 "지시서"입니다. 한국어로 자연스럽게 규칙을 쓰면 AI가 그대로 따릅니다.

---

### ⑤ main.py — "총괄 지휘관" (446줄)

**역할**: 엑셀 읽기 → 리뷰 처리 → 엑셀 저장. 프로그램의 시작점.

#### main.py의 핵심 함수 3개

| 함수 | 줄 | 하는 일 |
|------|-----|---------|
| `process_one_review()` | 41 | 리뷰 1건 통합 처리 (다운로드→프레임→부적합→5점) |
| `main_process()` | 208 | 엑셀 읽기 → 전체 리뷰 비동기 처리 → 엑셀 저장 |
| `main()` | 429 | 프로그램 진입점 |

#### 리뷰 1건 처리 과정 상세 (process_one_review)

```python
# 1) 메타데이터 수집 — 리뷰 URL에서 영상 주소 찾기
mp4_links, p_img_url, p_name, p_opt, p_text = await fetch_review_metadata(session, h_url)

# 2) 영상 다운로드
dl_ok = await download_video_direct(session, url, tmp)

# 3) 프레임 추출 (1회만 — 2단계와 3단계가 같은 프레임 사용)
status, frames_bgr, duration_sec, avg_motion = extract_frames(tmp)

# 4) 2단계: 부적합 탐지
zero_res = await run_zero_point_phase(frames_bgr, ...)

# 5) 3단계: 5점제 평가 (부적합 pass인 경우만)
if zero_res["zero_score"] != "0":
    quality_res = await run_5point_phase(frames_bgr, category_info)
```

#### 엑셀 출력 컬럼

결과 엑셀에 추가되는 컬럼들:

| 컬럼명 | 내용 | 색상 |
|--------|------|------|
| `부적합_판정` | `0` 또는 `pass` | 🔴빨간배경 / 🟢초록배경 |
| `부적합_사유` | 0점 판정 이유 | — |
| `부적합_감지항목` | 어떤 항목이 걸렸는지 | — |
| `5점_총점` | 0~5점 | 🟢5점=녹색 / 🟡3~4=노란 / 🟠0~2=주황 |
| `5점_품질(0-1)` | 품질 점수 | — |
| `5점_가시성(0-2)` | 가시성 점수 | — |
| `5점_행동성(0-2)` | 행동성 점수 | — |
| `판정단계` | 어느 단계에서 점수가 결정됐는지 | — |
| `5점_상세사유` | AI의 판단 근거 상세 | — |

#### 비동기(async) 처리란?

리뷰 100건을 처리할 때, 1건씩 순서대로 하면 시간이 매우 오래 걸립니다. 비동기 처리는 **여러 건을 동시에 처리**하는 방식입니다.

```
[동기 처리 — 1건씩]
리뷰1 다운로드(5초) → 리뷰1 AI(10초) → 리뷰2 다운로드(5초) → ...
총 시간: 15초 × 100건 = 1500초 = 25분

[비동기 처리 — 10건 동시]
리뷰1~10 동시 다운로드(5초) → 리뷰1~10 동시 AI(10초) → ...
총 시간: ~2.5분
```

`MAX_CONCURRENT_TASKS = 10` 이 숫자가 "동시에 몇 건 처리할지"를 결정합니다.

---

## 4. "이거 바꾸고 싶은데?" 빠른 참조표

| 바꾸고 싶은 것 | 어느 파일 | 어느 줄 | 뭘 수정 |
|:---:|:---:|:---:|:---:|
| API 키 | `.env` | 전체 | `OPENAI_API_KEY=새키` |
| AI 모델 | `config.py` | 52 | `GPT_MODEL = "모델명"` |
| 동시 처리 수 | `config.py` | 57 | `MAX_CONCURRENT_TASKS = 숫자` |
| 테스트 모드 | `config.py` | 58~59 | `TEST_MODE = True` |
| 입력 파일 이름 | `config.py` | 36 | `검수파일.xlsx` → 새 이름 |
| 영상 서버 주소 | `video_utils.py` | 56 | IP/경로 변경 |
| 부적합 규칙 | `zero_point_rules.json` | 전체 | JSON 항목 추가/수정 |
| 5점 채점 기준 | `five_point.py` | 32~130 | 프롬프트 텍스트 수정 |
| 엑셀 출력 컬럼 | `main.py` | 302~315 | `get_col("새컬럼명")` 추가 |
| 엑셀 셀 색상 | `main.py` | 317~326 | `PatternFill` 색상코드 변경 |

---

## 5. 자주 쓰는 Python 문법 설명

코드에서 자주 나오는 파이선 문법 설명입니다.

### async / await

```python
# 일반 함수
def download():
    ...

# 비동기 함수 (async 붙음)
async def download():
    result = await some_network_call()   # await = "끝날 때까지 기다려"
```

`async`가 붙은 함수는 네트워크 요청처럼 **기다리는 시간이 긴 작업**에 사용됩니다. `await`는 "이 작업이 끝날 때까지 기다리되, 그동안 다른 작업을 먼저 처리해도 돼"라는 뜻입니다.

### f-string (포맷 문자열)

```python
name = "홍길동"
score = 5
print(f"{name}님의 점수: {score}점")   # → 홍길동님의 점수: 5점
```

`f"..."` 안에서 `{변수명}`을 쓰면 변수 값이 자동으로 삽입됩니다.

### dict.get(키, 기본값)

```python
data = {"quality": 1}
data.get("quality", 0)      # → 1 (키가 있으니까 그 값)
data.get("visibility", 0)   # → 0 (키가 없으니까 기본값)
```

키가 없어도 에러 대신 기본값을 돌려줍니다. `data["visibility"]` 는 에러가 나지만 `data.get("visibility", 0)`은 안전합니다.

### **dict (딕셔너리 펼치기)

```python
default = {"a": 1, "b": 2}
result  = {**default, "c": 3}   # → {"a": 1, "b": 2, "c": 3}
```

`**`는 딕셔너리의 내용물을 풀어서 새 딕셔너리에 합칩니다. 이 코드에서 `{**default, ...}` 패턴이 자주 나옵니다.

### list comprehension (리스트 축약)

```python
# 기존 방식
result = []
for x in range(5):
    result.append(x * 2)

# 축약 방식 (같은 결과)
result = [x * 2 for x in range(5)]   # → [0, 2, 4, 6, 8]
```

### try / except (에러 처리)

```python
try:
    result = risky_function()     # 실행 시도
except Exception as e:            # 에러가 나면
    print(f"에러 발생: {e}")       # 에러 메시지 출력 (프로그램 안 죽음)
```

---

## 6. 에러가 나면 어디를 봐야 하나?

| 에러 메시지 키워드 | 원인 | 해결 |
|:---:|:---:|:---:|
| `OPENAI_API_KEY` | API 키 없음 | `.env` 파일 확인 |
| `ModuleNotFoundError` | 패키지 미설치 | `pip install 패키지명` |
| `PermissionError` | 엑셀 파일 열려있음 | 엑셀 닫고 재실행 |
| `Timeout` | 다운로드 시간 초과 | 네트워크 확인 / 재실행 |
| `content_filter` | AI가 이미지 거부 | 해당 리뷰 건너뜀 (자동) |
| `입력 파일 없음` | 경로 오류 | `검수파일.xlsx`가 같은 폴더에 있는지 확인 |

---

## 7. 기능 확장 시나리오별 가이드

### 시나리오 A: "채점 기준에 '소리' 항목을 추가하고 싶다"

1. [five_point.py](file:///c:/Users/YJ/Desktop/TF/ai/리뷰%20AI%20자동%20채점%20파일/five_point.py) 열기
2. `build_5point_prompt()` 함수의 `user_prompt`에 새로운 채점 항목 추가
3. JSON 출력 형식에 `"sound": 0~1` 추가
4. [main.py](file:///c:/Users/YJ/Desktop/TF/ai/리뷰%20AI%20자동%20채점%20파일/main.py)에서 결과를 엑셀에 쓰는 부분에 새 컬럼 추가

### 시나리오 B: "영상을 외부 CDN이 아니라 사내 NAS에서 가져오고 싶다"

1. [video_utils.py](file:///c:/Users/YJ/Desktop/TF/ai/리뷰%20AI%20자동%20채점%20파일/video_utils.py) 열기
2. `fetch_review_metadata()` 함수의 52~58줄에서 `lan_video_url` 주소 형식 변경
3. 예: `f"http://nas서버IP/videos/{cont_no}.mp4"`

### 시나리오 C: "부적합 항목에 '워터마크 삽입 영상'을 추가하고 싶다"

1. `zero_point_rules.json` 열기
2. `zero_point_items`에 새 항목 추가:
   ```json
   "is_watermarked": {
     "desc": "영상에 워터마크가 삽입된 경우",
     "criteria": "화면에 반투명 로고나 텍스트가 지속적으로 노출"
   }
   ```
3. [zero_point.py](file:///c:/Users/YJ/Desktop/TF/ai/리뷰%20AI%20자동%20채점%20파일/zero_point.py)의 `analyze_zero_point()` 함수에 판정 조건 추가

---

## 8. 용어 사전

| 용어 | 의미 |
|------|------|
| **프레임(frame)** | 영상에서 캡처한 한 장의 정지 이미지 |
| **BGR** | OpenCV가 사용하는 색상 형식 (Blue-Green-Red 순서) |
| **base64** | 이미지를 텍스트 문자열로 변환하는 인코딩 방식 |
| **MSE** | 평균 제곱 오차 — 두 이미지가 얼마나 다른지를 숫자로 표현 |
| **XPath** | HTML 문서에서 특정 요소를 찾는 경로 표현식 |
| **Semaphore** | 동시에 실행할 수 있는 작업 수를 제한하는 잠금 장치 |
| **contNo** | 11번가 리뷰의 고유 번호 (URL에 포함) |
| **LAN** | 사내 네트워크(Local Area Network) |
| **CV** | Computer Vision(컴퓨터 비전) — 이미지/영상 분석 기술 |
| **프롬프트** | AI에게 보내는 질문/지시 텍스트 |
