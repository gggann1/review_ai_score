# 🎓 슈퍼 튜토리얼 Part 3: GPT-4o API 요청/응답 · Rules의 원리

---

## 1. GPT-4o란?

> **GPT-4o** = OpenAI가 만든 멀티모달 AI 모델. **텍스트 + 이미지**를 동시에 이해할 수 있습니다.

이 프로그램이 GPT-4o를 쓰는 이유:
- ✅ 이미지(프레임)를 보고 "이게 무슨 상품인지" 판단 가능
- ✅ 규칙(프롬프트)을 이해하고 그에 따른 JSON 결과를 출력 가능
- ✅ 한국어 이해 가능

---

## 2. API 요청 구조 — GPT-4o에게 뭘 보내나?

### 2-1. 전체 요청 구조

```python
openai_client.chat.completions.create(
    model="gpt-4o",           # ① 사용할 모델
    messages=[                # ② 대화 메시지 (시스템 + 사용자)
        {"role": "system", "content": "..."},   # 시스템 역할 지시
        {"role": "user",   "content": [...]}    # 사용자 질문 (텍스트+이미지)
    ],
    response_format={"type": "json_object"},  # ③ JSON으로만 응답하라
    max_tokens=2000,          # ④ 응답 최대 길이
    temperature=0.0           # ⑤ 창의성 0 (항상 같은 답)
)
```

### 각 파라미터의 의미

| 파라미터 | 값 | 의미 |
|----------|-----|------|
| `model` | `"gpt-4o"` | GPT-4o 모델 사용 (이미지 이해 가능) |
| `messages` | 배열 | AI와의 대화 내용. system(역할)과 user(질문)로 구분 |
| `response_format` | `{"type":"json_object"}` | 반드시 유효한 JSON으로만 응답하게 강제 |
| `max_tokens` | `2000` | 응답이 최대 2000토큰(약 3000자)까지만 |
| `temperature` | `0.0` | 동일 입력에 항상 동일한 결과 (랜덤성 제거) |

> **temperature 이해하기**:
> - `0.0` = 가장 확률 높은 답만 선택 (채점에 적합 — 일관성 중요)
> - `1.0` = 다양한 답 중 랜덤 선택 (창작에 적합)

### 2-2. messages 상세 구조

```python
messages = [
    # ① system: "너는 누구다" (역할 부여)
    {
        "role": "system",
        "content": "당신은 전자상거래 리뷰 영상의 0점 감지를 수행하는 한국어 전문 심사위원입니다. 
                    ONLY output a valid JSON object."
    },
    # ② user: "이걸 분석해줘" (질문 + 이미지)
    {
        "role": "user",
        "content": [
            {"type": "text", "text": "프롬프트 (규칙 + 지시사항)"},
            {"type": "text", "text": "공식 상품 대표 이미지:"},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,..."}},
            {"type": "text", "text": "유저 리뷰 영상 프레임:"},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,..."}}
        ]
    }
]
```

> **핵심**: user의 content는 **배열**입니다. 텍스트와 이미지를 섞어서 보낼 수 있습니다. 이것이 "멀티모달"의 핵심입니다.

### 2-3. 실제 보내는 내용 정리

```
┌─ system message ─────────────────────────────┐
│ "너는 리뷰 영상 심사위원이야. JSON만 출력해."    │
└──────────────────────────────────────────────┘
┌─ user message ───────────────────────────────┐
│ [텍스트] 프롬프트 (0점 판정 규칙 전체)          │
│ [텍스트] "공식 상품 대표 이미지:"              │
│ [이미지] 🖼️ 상품 대표 이미지 (base64)         │
│ [텍스트] "유저 리뷰 영상 프레임:"              │
│ [이미지] 🖼️ 프레임 그리드 이미지 (base64)      │
└──────────────────────────────────────────────┘
```

---

## 3. API 응답 구조 — GPT-4o가 뭘 돌려주나?

### 2단계(부적합) 응답 예시

```json
{
  "is_wrong_product": false,
  "wrong_product_reason": "",
  "is_irrelevant": false,
  "is_delivery_box_only": false,
  "is_screen_recapture": false,
  "screen_recapture_type": "",
  "is_unverifiable": false,
  "unverifiable_reason": ""
}
```

| 필드 | 타입 | 의미 |
|------|------|------|
| `is_wrong_product` | boolean | 영상 속 상품이 주문 상품과 다른가? |
| `wrong_product_reason` | string | 다르다면 그 이유 |
| `is_irrelevant` | boolean | 상품과 무관한 영상인가? (바닥, 하늘만 찍힌 경우) |
| `is_delivery_box_only` | boolean | 택배 상자만 보이는가? (v1.9부터 pass 처리) |
| `is_screen_recapture` | boolean | 모니터/폰 화면을 재촬영한 영상인가? |
| `is_unverifiable` | boolean | 상품이 있지만 품질 문제로 확인 불가한가? |

### 3단계(5점제) 응답 예시

```json
{
  "quality": 1,
  "visibility": 2,
  "action": 1,
  "total_score": 4,
  "reason": {
    "quality_reason": "상품이 선명하게 식별됨",
    "visibility_reason": "여러 각도에서 상품 확인 가능",
    "action_reason": "손으로 상품을 조작하는 장면 있음",
    "overall_reason": "상품을 다양한 각도에서 보여주는 양질의 리뷰"
  }
}
```

### 응답을 코드에서 처리하는 방법

```python
# API 호출
res = openai_client.chat.completions.create(...)

# 응답에서 JSON 텍스트 추출
json_text = res.choices[0].message.content.strip()
# → '{"is_wrong_product": false, ...}'

# JSON 텍스트를 파이썬 딕셔너리로 변환
data = json.loads(json_text)
# → {"is_wrong_product": False, ...}

# 이제 파이썬에서 사용
if data["is_wrong_product"]:
    print("다른 상품!")
```

> **`res.choices[0]`**: API는 여러 개의 응답을 생성할 수 있지만, 우리는 1개만 요청했으므로 `choices[0]`에 결과가 있습니다.

---

## 4. Rules(규칙)가 채점에 미치는 영향 — 원리 해설

### 핵심 원리: "프롬프트 엔지니어링"

> GPT-4o는 **주어진 텍스트 지시(프롬프트)**를 최대한 따르려 합니다. 규칙을 프롬프트에 넣으면 AI가 그 규칙대로 판단합니다.

### 규칙이 AI에 전달되는 과정

```
zero_point_rules.json     →  build_zero_point_prompt()  →  GPT-4o API
(설정 파일)                  (프롬프트 텍스트로 변환)         (AI가 읽고 따름)
```

### `build_zero_point_prompt()` 가 하는 일 (`zero_point.py` 141~269행)

```python
def build_zero_point_prompt(product_info_str, no_info_note, cv_hint, rules):
    items = rules.get("zero_point_items", {})  # JSON에서 규칙 가져오기
    
    prompt = f"""이 영상이 0점 처리 대상인지 판단하세요.
아래 5가지 항목 중 하나라도 해당하면 0점입니다.
[0점 감지 항목]"""
    
    # JSON의 각 규칙을 텍스트로 변환
    for key, item in items.items():
        prompt += f"{key}: {item['desc']}\n"        # 설명
        prompt += f"   ▶ {item['criteria']}\n"      # 판단 기준
        # true 예시, false 예시도 추가...
```

### 실제 생성되는 프롬프트 예시 (요약)

```
공식 상품명: '나이키 에어맥스 90'
상품 카테고리: 패션의류 > 남성의류 > 운동화

[CV 사전 감지 결과] 화면 재촬영 징후 없음

이 영상이 0점 처리 대상인지 판단하세요.
아래 5가지 항목 중 하나라도 해당하면 0점입니다.

1. is_wrong_product: 공식 상품과 영상 속 상품이 명백히 다른 제품이면 true
   ▶ 카테고리가 같으면 기본적으로 false (보수적 판단)
   ▶ true 예시: 의류 카테고리인데 과자가 나옴
   ▶ false 예시: 색상 차이만 있고 동일 제품

2. is_irrelevant: 상품이 전혀 보이지 않고 무관한 것만 찍히면 true
   ...

[중요 - 보수적 판단 강화]
의심스러우면 무조건 false로 판단하세요!
```

### 규칙이 채점을 바꾸는 구체적 예시

#### 예시 1: `v1.7_same_category_options` 규칙

```json
"rules": [
    "같은 카테고리 내 다른 옵션(클렌징 폼, 스킨, 로션 등)은 같은 상품군 → false"
]
```

**이 규칙이 없으면**: "스킨 주문했는데 로션이 나왔네 → 다른 상품 → 0점"
**이 규칙이 있으면**: "같은 브랜드 스킨케어라인이니까 → 같은 상품군 → pass"

#### 예시 2: `v1.8_core_rules` (화면 재촬영)

```json
"CV_결과_준수": "CV 사전 감지 결과가 '징후 없음'이면 is_screen_recapture = false (절대 변경 불가)"
```

**이 규칙이 없으면**: AI가 라벨 텍스트를 보고 "화면 재촬영이다!" 라고 오판
**이 규칙이 있으면**: CV가 "징후 없음"이면 → AI가 무조건 false로 판단 (오판 방지)

#### 예시 3: `v1.9` 택배 상자 규칙

```json
"is_delivery_box_only": {
    "desc": "택배 상자만 보이면 pass 처리",
    "reason": "택배 상자만 보여도 상품이 도착했다는 의미이므로 정상"
}
```

이 규칙이 `analyze_zero_point()` 함수에서 코드로도 반영됩니다:

```python
def analyze_zero_point(features):
    if features.get("is_delivery_box_only", False):
        return "pass", "택배 상자만 노출 (상품 도착 확인)", []  # 0점 아닌 pass!
```

### 규칙의 우선순위 체계

```python
# analyze_zero_point() 의 판정 순서 (zero_point.py 354~380행)

# 1순위: 다른 상품이면 → 0점 (가장 심각)
if features.get("is_wrong_product"):
    return "0", "다른 상품", ["is_wrong_product"]

# 2순위: 무관한 영상이면 → 0점
if features.get("is_irrelevant"):
    return "0", "무관한 영상", ["is_irrelevant"]

# 3순위: 택배 상자만이면 → pass (0점 아님!)
if features.get("is_delivery_box_only"):
    return "pass", "택배 상자만 노출", []

# 4순위: 화면 재촬영이면 → 0점
if features.get("is_screen_recapture"):
    return "0", "화면 재촬영", ["is_screen_recapture"]

# 5순위: 확인 불가이면 → 0점
if features.get("is_unverifiable"):
    return "0", "확인 불가", ["is_unverifiable"]

# 모두 해당 없으면 → pass (5점제 평가로 넘어감)
return "pass", "정상", []
```

> **핵심**: 택배 상자(`is_delivery_box_only`)가 화면 재촬영(`is_screen_recapture`)보다 **먼저** 체크됩니다. 택배 상자를 찍었는데 화면 재촬영으로 오판하는 것을 방지합니다.

---

## 5. 5점제 채점 규칙의 원리 (`five_point.py`)

### 점수 구성

```
총점(0~5) = 품질(0~1) + 가시성(0~2) + 행동성(0~2)
```

| 항목 | 범위 | 판단 기준 |
|------|------|-----------|
| 품질(Quality) | 0~1 | 상품이 식별 가능한가? |
| 가시성(Visibility) | 0~2 | 상품이 충분히 보이는가? |
| 행동성(Action) | 0~2 | 프레임 간 변화(움직임)가 있는가? |

### 규칙이 점수를 완화하는 방식

프롬프트에 다음 규칙들이 들어갑니다:

```
[점수 완화 규칙 — 매우 중요]
- 상품이 보이면 가시성은 최소 1점을 부여한다
- 작은 움직임이라도 존재하면 행동성은 최소 1점을 부여한다
- 애매한 경우 0점이 아니라 1점을 우선 부여한다
```

> 이 규칙이 없으면 AI가 너무 엄격하게 채점해서 대부분 2~3점이 됩니다. 규칙을 통해 "관대하게 채점해라"라고 지시하는 것입니다.

---

> **📌 Part 4에서 다룰 내용**: CV(OpenCV) 화면 재촬영 감지 원리, 중복 영상 감지, 비동기 처리 원리
