"""
config.py — 설정값·경로·API 클라이언트
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
모든 모듈이 공통으로 사용하는 설정값을 여기에 모아둡니다.
경로·모델·동시처리 수 등을 바꿀 때 이 파일만 수정하면 됩니다.
"""

import os
import time
import json
from openai import OpenAI
from dotenv import load_dotenv

# ==========================================
# 환경 변수 로드
# ==========================================
# 1. 고정 경로 시도
dotenv_path = r"D:\zubong\test\python\.env"
if os.path.exists(dotenv_path):
    load_dotenv(dotenv_path=dotenv_path)
else:
    # 2. 현재 작업 디렉토리의 .env 시도
    load_dotenv()

# ==========================================
# 경로 설정 (현재 스크립트 위치 기준)
# ==========================================
# 현재 파일(config.py)이 있는 폴더 경로를 BASE_DIR로 설정
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

TEMP_VIDEO_DIR = os.path.join(BASE_DIR, "temp_videos")
AI_INPUT_DIR = BASE_DIR   # 입력 파일을 main.py와 같은 폴더에 두기 위해 수정
AI_OUTPUT_DIR = os.path.join(BASE_DIR, "output")

# 파일 경로 지정
INPUT_EXCEL_PATH = os.path.join(AI_INPUT_DIR, "검수파일.xlsx")
ZERO_RULES_FILE = os.path.join(BASE_DIR, "zero_point_rules.json")
OUTPUT_FILE = os.path.join(AI_OUTPUT_DIR,
                    f"5Point_Integrated_{time.strftime('%Y%m%d_%H%M%S')}.xlsx")

os.makedirs(AI_INPUT_DIR, exist_ok=True)
os.makedirs(AI_OUTPUT_DIR, exist_ok=True)
os.makedirs(TEMP_VIDEO_DIR, exist_ok=True)

# ==========================================
# OpenAI API 설정
# ==========================================
openai_client = OpenAI(
    base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
    api_key=os.getenv("OPENAI_API_KEY")
)
GPT_MODEL = "gpt-4o"

# ==========================================
# 실행 설정
# ==========================================
MAX_CONCURRENT_TASKS = 10
TEST_MODE = False
TEST_LIMIT = 5

# ==========================================
# 중복 영상 감지 설정
# ==========================================
global_seen_hashes = {}  # {member_id: [(avg_hashes, phashes, duration, review_id), ...]}
DUPLICATE_HASH_THRESHOLD = 15
DUPLICATE_DURATION_MARGIN = 0.5
DUPLICATE_HASH_FRAMES = 3


# ==========================================
# 공통 유틸리티
# ==========================================
def log(msg: str):
    """로그 출력 (나중에 파일 로깅 등으로 확장 가능)"""
    print(msg)


def load_zero_point_rules() -> dict:
    """zero_point_rules.json 로드"""
    path = ZERO_RULES_FILE
    if not os.path.exists(path):
        alt = os.path.join(os.path.dirname(os.path.abspath(__file__)), "zero_point_rules.json")
        if os.path.exists(alt):
            path = alt
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            log(f"[경고] zero_point_rules.json 파싱 오류: {e}")
    log("[경고] zero_point_rules.json 을 찾지 못했습니다.")
    return {}
