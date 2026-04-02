# 🎓 슈퍼 튜토리얼 Part 4: CV 재촬영 감지 · 중복 감지 · 전체 총정리

---

## 1. OpenCV 화면 재촬영 감지 — 4가지 방법

"화면 재촬영" = 모니터/폰 화면에 나오는 영상을 다시 카메라로 촬영한 것 (부정 리뷰)

코드에는 4가지 감지 방법이 있고, **투표**로 최종 판단합니다.

### 방법 ①: 어두운 테두리 감지 (`_has_uniform_dark_border`)

모니터를 촬영하면 화면 주변에 검은 베젤(테두리)이 보입니다.

```python
def _has_uniform_dark_border(gray, border_ratio=0.06):
    h, w = gray.shape
    bh = max(4, int(h * border_ratio))  # 테두리 높이 (6%)
    
    top    = float(np.mean(gray[:bh, :]))       # 상단 테두리 평균 밝기
    bottom = float(np.mean(gray[h-bh:, :]))     # 하단 테두리 평균 밝기
    left   = float(np.mean(gray[:, :bw]))       # 좌측 테두리 평균 밝기
    right  = float(np.mean(gray[:, w-bw:]))     # 우측 테두리 평균 밝기
    
    # 가운데 영역 밝기
    inner = gray[int(h*0.2):int(h*0.8), int(w*0.2):int(w*0.8)]
    center_mean = float(np.mean(inner))
    
    all_dark = all(v < 60 for v in [top, bottom, left, right])  # 테두리 모두 어두운가?
    contrast = center_mean - border_mean                         # 가운데와 차이가 큰가?
    return all_dark and contrast > 30
```

```
모니터 촬영 영상:
┌─────────────────────┐
│▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓│ ← 상단 검은 테두리 (밝기 < 60)
│▓┌─────────────────┐▓│
│▓│                 │▓│ ← 가운데는 밝음 (밝기 > 90)
│▓│   화면 내용      │▓│
│▓│                 │▓│
│▓└─────────────────┘▓│
│▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓│ ← 하단 검은 테두리
└─────────────────────┘
```

### 방법 ②: 모아레 패턴 감지 (`_has_moire_pattern`)

모니터 화면을 카메라로 찍으면 물결무늬(모아레 패턴)가 나타납니다.

```python
def _has_moire_pattern(gray):
    f = np.fft.fft2(gray.astype(np.float32))    # 2D 푸리에 변환
    fshift = np.fft.fftshift(f)                   # 주파수 중심 이동
    magnitude = np.log1p(np.abs(fshift))          # 주파수별 에너지
    
    # 중간 주파수 대역의 에너지 비율 계산
    mid_band_mask = (dist >= max_r * 0.15) & (dist <= max_r * 0.40)
    mid_energy = float(np.sum(magnitude[mid_band_mask]))
    return (mid_energy / total_energy) > 0.35     # 35% 이상이면 모아레 감지
```

> **푸리에 변환이란?**: 이미지를 "주파수 성분"으로 분해하는 수학적 방법입니다. 모아레 패턴은 특정 중간 주파수 대역에 에너지가 집중됩니다.

### 방법 ③: 상태바 감지 (`_has_statusbar_pattern`)

스마트폰 화면 재촬영 시 상단에 상태바(시간, 배터리, 와이파이)가 보입니다.

```python
def _has_statusbar_pattern(gray):
    bar_h = max(6, int(h * 0.05))          # 상단 5% 영역
    region = gray[:bar_h, :]                # 상단 영역만 잘라냄
    edges = cv2.Canny(region, 30, 90)       # 엣지 감지 (아이콘의 윤곽선)
    edge_density = float(np.sum(edges > 0)) / edges.size  # 엣지 밀도
    std_brightness = float(np.std(region))   # 밝기 편차
    return edge_density > 0.25 and std_brightness < 40
    # 조건: 작은 아이콘이 많이(엣지 밀도 높음) + 배경이 균일(편차 낮음)
```

### 방법 ④: 화면 속 화면 감지 (`_has_screen_in_screen`)

```python
def _has_screen_in_screen(gray):
    edges = cv2.Canny(blur, 40, 120)                    # 엣지 감지
    contours, _ = cv2.findContours(edges, ...)           # 윤곽선 찾기
    for cnt in contours:
        approx = cv2.approxPolyDP(cnt, 0.03 * peri, True)  # 다각형 근사
        if len(approx) != 4: continue                    # 사각형만 관심
        area = cv2.contourArea(cnt)
        if not (frame_area * 0.30 < area < frame_area * 0.90): continue
        # → 프레임 면적의 30~90% 크기인 사각형을 찾음 = 화면 속 화면!
```

### 투표 방식 (`detect_screen_recapture_cv`)

```python
def detect_screen_recapture_cv(frames_bgr):
    for frame in frames_bgr:
        # 각 프레임마다 4가지 방법으로 검사
        if _has_uniform_dark_border(gray): frame_signals.append("dark_border")
        if _has_screen_in_screen(gray):    frame_signals.append("screen_in_screen")
        if _has_moire_pattern(gray):       frame_signals.append("moire_pattern")
        if _has_statusbar_pattern(gray):   frame_signals.append("statusbar")
        
        # 강한 신호 1개 OR 약한 신호 2개 이상 → "재촬영 의심" 투표
        strong = [s for s in frame_signals if s in ("dark_border", "screen_in_screen")]
        weak   = [s for s in frame_signals if s in ("moire_pattern", "statusbar")]
        frame_vote = bool(strong) or (len(weak) >= 2)
    
    # 40% 이상의 프레임이 "재촬영 의심" → 최종 감지
    vote_ratio = sum(votes) / len(votes)
    if vote_ratio >= 0.40:
        return (main_signal, confidence)  # 감지됨!
    return None  # 정상 영상
```

> **왜 투표 방식?**: 한 프레임에서만 감지되면 오판일 수 있습니다. 여러 프레임에서 반복적으로 감지되어야 진짜 재촬영으로 판단합니다.

---

## 2. 중복 영상 감지 (`check_and_register_hash`)

같은 회원이 같은 영상을 여러 리뷰에 올리는 것을 감지합니다.

```python
def check_and_register_hash(frames_bgr, duration_sec, member_id, review_id):
    # 프레임 3장에서 해시 생성
    for idx in indices:
        pil_f = Image.fromarray(cv2.cvtColor(frames_bgr[idx], cv2.COLOR_BGR2RGB))
        avg_hashes.append(imagehash.average_hash(pil_f))  # 평균 해시
        p_hashes.append(imagehash.phash(pil_f))            # 지각 해시
    
    # 같은 회원의 이전 영상들과 비교
    for stored in global_seen_hashes[member_id]:
        if abs(duration_sec - stored_dur) > 0.5: continue  # 길이 다르면 스킵
        avg_dist = ...  # 해시 거리 계산
        if avg_dist <= 15:  # 해시 거리가 15 이하면 → 중복!
            return seen_review_id
```

> **이미지 해시란?**: 이미지를 축소 → 흑백 변환 → 각 픽셀이 평균보다 밝은지 확인 → 64비트 숫자로 변환. 비슷한 이미지는 비슷한 해시값을 가집니다.

---

## 3. 🗺️ 전체 시스템 총정리 — 데이터 흐름

```
📊 검수파일.xlsx (입력)
 │
 ├→ 리뷰URL, 카테고리, 회원번호 추출
 │
 ▼
🌐 크롤링 (fetch_review_metadata)
 │  리뷰 페이지 HTML → 상품명, 옵션, 본문, 상품이미지URL, 영상URL 수집
 │
 ▼
📥 영상 다운로드 (download_video_direct)
 │  mp4 파일을 temp_videos/ 에 임시 저장
 │
 ▼
🎞️ 프레임 추출 (extract_frames) — OpenCV
 │  mp4 → 대표 프레임 8~15장 (BGR 이미지)
 │  ├ 가중 샘플링 (전반40% + 후반50% + 끝5%)
 │  ├ MSE 중복 제거 (같은 장면 제거)
 │  └ 검은 화면/재생 불가 감지
 │
 ├──────────────────────────────────┐
 ▼                                  ▼
🔍 2단계: 부적합 탐지               📝 3단계: 5점제 평가
 │                                  │
 ├ CV 감지 (OpenCV)                 ├ 프레임 → 그리드 이미지 → base64
 │  ├ 어두운 테두리                   ├ 프롬프트 생성 (채점 기준)
 │  ├ 모아레 패턴                    └ GPT-4o API 호출
 │  ├ 상태바                           ↓
 │  └ 화면 속 화면                   {quality, visibility, action}
 │                                   총점 = 품질 + 가시성 + 행동성
 ├ 중복 해시 감지
 │
 ├ 프레임 → 그리드 이미지 → base64
 ├ 프롬프트 생성 (rules.json 기반)
 └ GPT-4o API 호출
    ↓
 {is_wrong_product, is_irrelevant, 
  is_screen_recapture, is_unverifiable, ...}
    ↓
 0점이면 → 3단계 스킵
 pass이면 → 3단계로 →──────────────→┘
 │
 ▼
📊 output/ 결과 엑셀 저장
   각 리뷰의 부적합 판정, 5점제 점수, 사유 기록
```

---

## 4. 핵심 개념 용어 사전

| 용어 | 설명 |
|------|------|
| **OpenCV** | 이미지/영상 처리 라이브러리. 프레임 추출, 색상 변환, 엣지 감지 등 |
| **프레임(Frame)** | 동영상의 한 장면 이미지. 30fps = 초당 30장 |
| **BGR** | OpenCV의 색상 순서 (Blue-Green-Red). 일반적인 RGB와 반대 |
| **Base64** | 바이너리→텍스트 변환. API로 이미지를 보내기 위해 필요 |
| **프롬프트** | AI에게 보내는 지시문. 규칙과 질문을 포함 |
| **temperature** | AI 응답의 랜덤성. 0.0=항상 같은 답, 1.0=다양한 답 |
| **MSE** | Mean Squared Error. 두 이미지의 차이를 숫자로 측정 |
| **가중 샘플링** | 영상의 특정 부분에서 더 많은 프레임을 추출하는 방법 |
| **Semaphore** | 동시 작업 수를 제한하는 장치 |
| **async/await** | 파이썬 비동기 프로그래밍. 여러 작업을 동시에 처리 |
| **이미지 해시** | 이미지를 고정 길이 숫자로 변환. 유사 이미지 비교용 |
| **모아레 패턴** | 화면 재촬영 시 나타나는 물결 무늬 |
| **푸리에 변환** | 이미지를 주파수 성분으로 분해하는 수학적 방법 |
| **XPath** | HTML에서 특정 요소를 찾는 경로 표현식 |

---

## 5. 한 줄 요약

```
엑셀에서 리뷰 URL 읽기
  → 페이지 크롤링으로 영상URL·상품정보 수집
  → 영상 다운로드 → OpenCV로 프레임 추출
  → 프레임을 그리드 이미지로 합쳐서 base64로 변환
  → GPT-4o에게 "이 규칙대로 판단해줘" + 이미지 전송
  → AI의 JSON 응답을 엑셀에 기록
```

> **이 시스템의 본질**: OpenCV(전통적 컴퓨터 비전)로 1차 필터링 → GPT-4o(AI)로 최종 판단하는 **하이브리드 방식**입니다. CV가 사전에 걸러내고, AI가 세밀하게 판단합니다.
