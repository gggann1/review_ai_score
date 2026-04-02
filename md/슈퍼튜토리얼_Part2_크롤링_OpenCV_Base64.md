# 🎓 슈퍼 튜토리얼 Part 2: 크롤링 · OpenCV · 프레임 추출 · Base64

---

## 1. 크롤링 — 리뷰 페이지에서 정보 긁어오기

### 크롤링이란?

> **크롤링(Crawling)** = 웹 페이지의 HTML 소스코드를 가져와서 원하는 정보를 추출하는 것

리뷰 URL (예: `https://www.11st.co.kr/review/...`) 에 접속하면 브라우저에 리뷰 페이지가 보입니다.
이 프로그램은 **브라우저 없이** 직접 HTTP 요청을 보내서 같은 HTML을 받아옵니다.

### 무엇을 수집하는가?

```
fetch_review_metadata() 가 수집하는 5가지:
┌─────────────────┬──────────────────────────┐
│ 수집 항목        │ 용도                      │
├─────────────────┼──────────────────────────┤
│ mp4_links       │ 동영상 URL (다운로드용)     │
│ p_img_url       │ 상품 대표 이미지 URL        │
│ p_name          │ 상품명 ("나이키 에어맥스")    │
│ p_opt           │ 옵션명 ("블랙 / 270mm")     │
│ p_text          │ 리뷰 본문 텍스트            │
└─────────────────┴──────────────────────────┘
```

### 이 정보가 채점에 어떻게 쓰이나?

- **상품 대표 이미지** → GPT-4o에게 "이게 공식 상품 사진이야, 영상이랑 비교해봐" 라고 보냄
- **상품명 + 카테고리** → "이 영상이 진짜 이 상품을 찍은 건지" 판단하는 근거
- **리뷰 본문** → 결과 엑셀에 기록용

### 핵심 코드 해설 (`video_utils.py` 45~162행)

```python
async def fetch_review_metadata(session, page_url: str):
    # 1) URL에서 contNo(리뷰번호) 추출 → 내부 LAN 영상 URL 생성
    match = re.search(r'contNo=(\d+)', page_url)
    if match:
        cont_no = match.group(1)
        # 회사 내부망에서 직접 영상 파일에 접근 (더 빠름)
        lan_video_url = f"http://10.240.129.13/review/{cont_no}/{cont_no}.mp4"
        links.append(lan_video_url)
```

> **`re.search(r'contNo=(\d+)', page_url)`**: 정규표현식으로 URL에서 `contNo=12345` 같은 패턴을 찾아 숫자만 추출합니다. `\d+`는 "숫자 1개 이상"이라는 뜻입니다.

```python
    # 2) HTTP 요청으로 HTML 가져오기
    async with session.get(page_url, headers=headers_req, ...) as resp:
        html_text = await resp.text()
        
        # 3) lxml로 HTML 파싱 (원하는 정보 추출)
        tree = lxml_html.fromstring(html_text)
        
        # XPath로 영상 URL 찾기
        vals = tree.xpath('//*[@id="review-detail-video"]/source/@src')
        
        # XPath로 상품명 찾기
        name_nodes = tree.xpath('/html/body/div/div/div/a//text()')
        
        # XPath로 리뷰 본문 찾기
        txt_nodes = tree.xpath('//*[@id="review-detail-content"]/p//text()')
```

> **XPath란?**: HTML 문서에서 특정 요소를 찾는 경로 표현식입니다.
> - `//*[@id="review-detail-video"]` = "id가 review-detail-video인 모든 요소를 찾아라"
> - `/source/@src` = "그 안의 source 태그의 src 속성값을 가져와라"

---

## 2. OpenCV란? — 컴퓨터 비전 라이브러리

### 기본 개념

> **OpenCV** = Open Source Computer Vision Library
> 이미지와 영상을 프로그래밍으로 다루기 위한 라이브러리

이 프로그램에서 OpenCV가 하는 일:

| 작업 | 함수 | 설명 |
|------|------|------|
| 영상 열기 | `cv2.VideoCapture()` | mp4 파일을 프레임 단위로 읽기 |
| 프레임 읽기 | `cap.read()` | 영상에서 한 장의 이미지(프레임) 가져오기 |
| 이미지 리사이즈 | `cv2.resize()` | 이미지 크기 조절 |
| 색상 변환 | `cv2.cvtColor()` | 컬러 → 흑백 변환 |
| 엣지 감지 | `cv2.Canny()` | 이미지에서 윤곽선 찾기 |
| JPEG 인코딩 | `cv2.imencode()` | 이미지를 JPEG로 압축 |

---

## 3. 프레임 추출 — 영상을 이미지로 바꾸기

### 왜 프레임을 추출하는가?

GPT-4o는 **동영상을 직접 볼 수 없습니다**. 그래서:

```
📹 30초 동영상 (초당 30프레임 = 총 900프레임)
    ↓ 전부 보내면 너무 많고 비싸다!
    ↓ 대표적인 8~15장만 뽑자
📸 대표 프레임 8~15장 추출
    ↓
🤖 GPT-4o에게 이 이미지들을 보내서 판단하게 함
```

### 핵심 코드 해설 (`video_utils.py` 230~316행)

#### Step 1: 영상 열기 & 기본 정보 읽기

```python
def extract_frames(video_path: str, max_frames: int = 8):
    cap = cv2.VideoCapture(video_path)   # 영상 파일 열기
    
    fc  = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))  # 총 프레임 수
    fps = cap.get(cv2.CAP_PROP_FPS)                # 초당 프레임 수
    duration_sec = fc / fps                         # 영상 길이(초)
```

> **프레임(Frame)**: 동영상은 사실 사진(프레임)을 빠르게 넘기는 것입니다. 30fps면 1초에 30장의 사진이 넘어갑니다.

#### Step 2: 영상 길이에 따라 추출할 프레임 수 결정

```python
    if duration_sec < 15:      target_frames = 8   # 짧은 영상
    elif duration_sec < 30:    target_frames = 10  # 중간 영상
    elif duration_sec < 60:    target_frames = 12  # 긴 영상
    else:                      target_frames = 15  # 매우 긴 영상
```

> 긴 영상일수록 더 많은 프레임이 필요합니다. 30초 영상을 8장으로 대표하기엔 부족하니까요.

#### Step 3: 가중 샘플링 — 어디서 프레임을 뽑을지 결정

```python
    # 전반부 40% + 후반부 50% + 마지막 5%
    early_positions = [int(fc * (k + 0.5) / (early_count + 1)) for k in range(early_count)]
    late_positions  = [int(fc * (0.5 + 0.45 * k / late_count)) for k in range(late_count)]
    ending_pos      = int(fc * 0.95)
```

```
영상 타임라인:
|=======전반부 40%=======|======후반부 50%======|끝5%|
  ↓  ↓  ↓               ↓  ↓  ↓  ↓           ↓
  프레임들을 여기서 추출     여기서 더 많이 추출    마지막
```

> 왜 후반부에서 더 많이 뽑나? → 보통 리뷰 영상은 후반부에 상품을 더 자세히 보여주기 때문입니다.

#### Step 4: 특정 위치의 프레임 읽기

```python
    def read_frame(pos: int):
        cap.set(cv2.CAP_PROP_POS_FRAMES, pos)  # 해당 위치로 이동
        ret, frame = cap.read()                  # 그 위치의 프레임 읽기
        scale = 512 / max(frame.shape[:2])       # 긴 변이 512px이 되도록 비율 계산
        return cv2.resize(frame, (...))          # 리사이즈
```

> `frame.shape` = `(높이, 너비, 채널)`. 예: `(1080, 1920, 3)` → 1080p 영상, 3은 BGR 색상 채널

#### Step 5: MSE 기반 중복 제거

```python
    # MSE = Mean Squared Error (평균 제곱 오차)
    def _mse(a, b):
        return np.sum((a.astype("float") - b.astype("float")) ** 2) / float(a.size)
    
    deduped = [raw_frames[0]]
    for i in range(1, len(raw_frames)):
        g_prev = cv2.cvtColor(deduped[-1], cv2.COLOR_BGR2GRAY)   # 이전 프레임 → 흑백
        g_curr = cv2.cvtColor(raw_frames[i], cv2.COLOR_BGR2GRAY) # 현재 프레임 → 흑백
        if _mse(g_prev, g_curr) > 80:    # 차이가 80 이상이면 "다른 장면"으로 판단
            deduped.append(raw_frames[i])  # → 보관
        # 차이가 80 미만이면 "거의 같은 장면" → 버림
```

> **MSE가 뭔가?**: 두 이미지의 같은 위치 픽셀을 비교해서 차이의 제곱의 평균을 구합니다. 값이 클수록 두 이미지가 다릅니다.

#### Step 6: 검은 화면 감지

```python
    avg_bright = np.mean([cv2.mean(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY))[0] for f in deduped])
    if avg_bright < 5.0:    # 평균 밝기가 5 미만이면 (거의 검은색)
        return "BlackScreen", None, duration_sec, 0.0
```

---

## 4. 프레임을 그리드 이미지로 합치기

### 왜 합치나?

GPT-4o에게 8장을 각각 보내면 API 호출 비용이 비쌉니다. **1장의 큰 이미지로 합치면** 비용을 아낄 수 있습니다.

### 코드 해설 (`video_utils.py` 322~337행)

```python
def create_frame_grid_b64(frames_bgr, cell_w=256, cell_h=192):
    cols = min(3, len(frames_bgr))                          # 열 수 (최대 3)
    rows = (len(frames_bgr) + cols - 1) // cols             # 행 수
    grid = Image.new("RGB", (cols*cell_w, rows*cell_h))     # 빈 캔버스 생성
    
    for idx, frame in enumerate(frames_bgr):
        r, c = divmod(idx, cols)                            # 행, 열 위치 계산
        img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        img.thumbnail((cell_w, cell_h))                     # 셀 크기에 맞게 축소
        grid.paste(img, (c*cell_w, r*cell_h))              # 캔버스에 붙이기
```

결과 이미지 예시 (8프레임 → 3×3 그리드):
```
┌──────────┬──────────┬──────────┐
│ 프레임 1  │ 프레임 2  │ 프레임 3  │
├──────────┼──────────┼──────────┤
│ 프레임 4  │ 프레임 5  │ 프레임 6  │
├──────────┼──────────┼──────────┤
│ 프레임 7  │ 프레임 8  │  (빈칸)   │
└──────────┴──────────┴──────────┘
```

---

## 5. Base64 변환 — 왜 필요한가?

### 문제: API에 이미지를 어떻게 보낼까?

GPT-4o API는 **텍스트(JSON)** 로 통신합니다. 이미지 파일은 바이너리(0과 1) 데이터인데, JSON에는 바이너리를 직접 넣을 수 없습니다.

### 해결: Base64 인코딩

> **Base64** = 바이너리 데이터를 `A-Z`, `a-z`, `0-9`, `+`, `/` 문자로 변환하는 방법

```python
# 이미지 → JPEG 바이트 → Base64 문자열
_, buf = cv2.imencode('.jpg', grid_img, [cv2.IMWRITE_JPEG_QUALITY, 80])
b64_string = base64.b64encode(buf).decode("utf-8")
# 결과: "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDA..." (매우 긴 문자열)
```

```
원본 이미지 (바이너리)     →  Base64 문자열 (텍스트)
01001010 11010110 ...     →  "/9j/4AAQSkZJRg..."
(JSON에 넣을 수 없음)      →  (JSON에 넣을 수 있음!)
```

### API에 보내는 형태

```python
{
    "type": "image_url",
    "image_url": {
        "url": "data:image/jpeg;base64,/9j/4AAQSkZJRg...",
        "detail": "high"
    }
}
```

> `data:image/jpeg;base64,` 접두사는 "이건 Base64로 인코딩된 JPEG 이미지야"라고 알려주는 것입니다.

---

> **📌 Part 3에서 다룰 내용**: GPT-4o API의 요청/응답 구조, Rules가 채점에 미치는 영향의 원리
