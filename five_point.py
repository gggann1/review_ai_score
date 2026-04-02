"""
five_point.py — 3단계: 5점제 품질 평가
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
5점 만점 품질 평가에 관한 모든 로직을 담당합니다.
· 채점 프롬프트 생성
· AI API 호출
· 프레임 그리드 생성 (5점제 전용)
· 평가 결과 처리

채점 기준을 바꿀 때 이 파일만 수정하면 됩니다.
"""

import json
import asyncio
import base64
import numpy as np
import cv2

from config import openai_client, GPT_MODEL, log


# ==========================================
# 5점제 채점 프롬프트
# ==========================================
def build_5point_prompt(category_info: str = "") -> tuple[str, str]:
    """5점제 채점 프롬프트 생성 — 카테고리 정보 기반 특수 규칙 적용"""

    system_role = """당신은 전자상거래 리뷰 영상을 5점 만점으로 채점하는 한국어 전문 심사위원입니다.
ONLY output a valid JSON object. No markdown, no code blocks.
모든 텍스트 필드는 반드시 한국어로 작성하세요."""

    user_prompt = """동영상 리뷰를 5점 만점으로 채점하고 반드시 JSON 객체로만 응답하세요.

[핵심 규칙]
- 영상 속 상품이 구매 상품과 일치하는지 판단하지 않는다 (상품 일치 검수는 제외)
- 오직 "영상 자체의 품질과 구성"만 평가한다
- 다각도 촬영 확인 시 가시성·행동성 긍정 반영
- 착용·사용·활용 장면 확인 시 가시성·행동성 긍정 반영
- 손 조작이 확인되면 행동성 긍정 반영

[점수 완화 규칙 — 매우 중요]
- 상품이 보이면 가시성은 최소 1점을 부여한다
- 작은 움직임이라도 존재하면 행동성은 최소 1점을 부여한다
- 완전히 불가능한 경우에만 0점을 부여한다
- 애매한 경우 0점이 아니라 1점을 우선 부여한다

[평가 기준]
총 3개 항목으로 평가한다.

### 1. 품질 (Quality) [0~1점]

1점:
- 상품 또는 주요 객체(상품, 손, 사용 장면)가 식별 가능하면 부여
- 약간의 흐림, 노이즈, 저해상도가 있어도 식별 가능하면 1점

0점:
- 매우 심한 흐림, 어두움, 깨짐 등으로 인해
- 상품이 무엇인지 전혀 판단할 수 없는 경우

※ 기본적으로 상품 식별이 가능하면 1점을 부여한다

### 2. 가시성 (Visibility) [0~2점]

2점:
- 상품 전체 또는 주요 디테일이 여러 프레임에서 충분히 확인됨
- 다양한 각도 또는 사용 장면이 포함된 경우

1점:
- 상품 일부라도 확인 가능하면 기본적으로 1점 부여
- 단일 각도라도 상품이 보이면 1점

0점:
- 상품이 거의 보이지 않거나 전혀 식별 불가

※ 상품이 보이기만 하면 기본 1점 부여

### 3. 행동성 (Action) [0~2점]

※ "노력도"가 아니라 "프레임 간 변화" 기준으로 판단

2점:
- 프레임 간 변화가 명확하며
- 상품의 위치 / 각도 / 상태 변화가 뚜렷함
  (회전, 사용, 착용 등)

1점:
- 손 조작, 위치 변화, 약간의 움직임 등
- 작은 변화라도 확인되면 1점 부여

0점:
- 완전히 동일한 프레임 반복
- 정지 촬영 수준

※ 미세한 변화라도 존재하면 1점 부여

[강제 룰 — 매우 중요]
1. 항목 독립성:
- 품질, 가시성, 행동성은 서로 영향을 주지 않는다

2. 행동성 판단 제한:
- 동일 장면에서 확대/크롭된 경우는 변화로 보지 않는다
- 단순 카메라 줌은 행동으로 인정하지 않는다

3. 0점 기준 제한:
- 품질 0점: 상품 식별 완전히 불가능한 경우만 해당
- 가시성 0점: 상품 전혀 안 보이는 경우만 해당
- 행동성 0점: 완전 정지 프레임일 경우만 해당

4. 판단 방식 제한:
- 모든 판단은 "프레임 이미지 기준"으로만 수행한다
- 시간 흐름이나 영상 전체 맥락은 고려하지 않는다

[최종 점수 계산]
총점 = 품질(0~1) + 가시성(0~2) + 행동성(0~2)
총점 범위: 0 ~ 5

[출력 형식 — JSON만 출력]
{
  "quality": 0 or 1,
  "visibility": 0~2,
  "action": 0~2,
  "total_score": int,
  "reason": {
    "quality_reason": "품질 점수 판단 근거 (구체적으로 작성)",
    "visibility_reason": "가시성 점수 판단 근거 (프레임 기준으로 상세히)",
    "action_reason": "행동성 점수 판단 근거 (프레임 변화 기준으로 상세히)",
    "overall_reason": "전체 점수에 대한 종합 판단"
  }
}
"""
    return system_role, user_prompt


# ==========================================
# AI API 호출
# ==========================================
async def call_5point_ai_api(grid_b64_list, system_prompt, user_prompt):
    loop = asyncio.get_event_loop()
    image_messages = [{"type":"image_url","image_url":{"url":f"data:image/jpeg;base64,{b}"}} for b in grid_b64_list]
    response = await loop.run_in_executor(None, lambda: openai_client.chat.completions.create(
        model=GPT_MODEL,
        messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": [{"type":"text","text":user_prompt}] + image_messages}],
        max_tokens=1500,
        temperature=0.0,
        response_format={"type": "json_object"}
    ))
    res_clean = response.choices[0].message.content.strip().replace('```json', '').replace('```', '').strip()
    data = json.loads(res_clean)

    return data


# ==========================================
# 프레임 그리드 생성 (5점제 전용)
# ==========================================
def make_grid_b64(frames_bgr, border_size=2):
    if not frames_bgr: return []
    n = len(frames_bgr)
    cols = 2 if n <= 4 else (3 if n <= 6 else 4)
    rows = (n + cols - 1) // cols
    h, w, c = frames_bgr[0].shape
    grid_h = h * rows + border_size * (rows - 1)
    grid_w = w * cols + border_size * (cols - 1)
    grid_img = np.full((grid_h, grid_w, c), 255, dtype=np.uint8)

    for i, frame in enumerate(frames_bgr):
        r, c_idx = i // cols, i % cols
        y_start, x_start = r * (h + border_size), c_idx * (w + border_size)
        grid_img[y_start:y_start+h, x_start:x_start+w] = frame

    encode_param = [int(cv2.IMWRITE_JPEG_QUALITY), 80]
    _, buf = cv2.imencode(".jpg", grid_img, encode_param)
    return [base64.b64encode(buf).decode("utf-8")]


# ==========================================
# AI 5점제 채점
# ==========================================
async def analyze_5point_with_ai(frames_bgr, category_info: str = ""):
    system_prompt, user_prompt = build_5point_prompt(category_info)
    grid_b64 = make_grid_b64(frames_bgr, border_size=2)

    for attempt in range(3):
        try:
            result = await call_5point_ai_api(grid_b64, system_prompt, user_prompt)
            return result
        except Exception as e:
            err_msg = str(e).lower()
            if "content_filter" in err_msg or "policy" in err_msg:
                log(f"  [AI 텍스트 필터 통과됨] 스킵합니다.")
                return None
            log(f"  [AI API 에러 발생] 시도 {attempt+1}/3: {e}")
            await asyncio.sleep(2 ** attempt)
            continue

    return None


# ==========================================
# 3단계 5점제 평가 실행 (외부에서 호출하는 메인 함수)
# ==========================================
async def run_5point_phase(frames_bgr: list, category_info: str = "") -> dict:
    """3단계 5점제 평가 실행"""
    result = await analyze_5point_with_ai(frames_bgr, category_info)

    if not result:
        return {
            "quality": 0,
            "visibility": 0,
            "action": 0,
            "total_score": 0,
            "reason": {
                "quality_reason": "AI 평가 실패",
                "visibility_reason": "",
                "action_reason": "",
                "overall_reason": "AI API 호출 오류"
            },
            "eval_stage": "5점제(API실패)"
        }

    return {
        **result,
        "eval_stage": "5점제"
    }
