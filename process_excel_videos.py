"""
process_excel_videos.py — 엑셀 기반 영상 + 메타데이터 스냅샷 다운로더
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
리뷰동영상_*.xls* 파일에서 URL을 읽어 스냅샷 일괄 생성
· 엑셀 파싱
· 비동기 다운로드 (영상 + 상품이미지 + metadata.json)
· 부분 완료 상태 관리 (누락된 부분만 보충)
· 실패 재시도 로직
· 진행률 표시
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pandas as pd
import re
import json
import time
import asyncio
import aiohttp
import aiofiles
import glob
import numpy as np
import cv2
from datetime import datetime, timezone, timedelta

try:
    from lxml import html as lxml_html
    LXML_AVAILABLE = True
except ImportError:
    LXML_AVAILABLE = False

# ── 설정 ──
_dir = os.path.dirname(os.path.abspath(__file__))
BASE_SAVE_DIR = r'E:\nginx-1.20.2\dist\review'
NGINX_BASE_URL = "http://10.240.129.13/review"
MAX_CONCURRENT = 10       # 동시 다운로드 수
CHUNK_SIZE = 1024 * 512   # 512 KB
MAX_RETRY = 3             # 실패분 재시도 라운드 수

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/120.0.0.0 Safari/537.36",
    "Referer": "http://11st.co.kr/",
}

CRAWL_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://www.11st.co.kr/",
}

KST = timezone(timedelta(hours=9))


def extract_cont_no(url: str) -> str | None:
    """URL에서 contNo 파라미터 값을 추출"""
    if not url:
        return None
    m = re.search(r'contNo=(\d+)', url, re.IGNORECASE)
    return m.group(1) if m else None


async def extract_page_snapshot(session, page_url: str) -> dict | None:
    """
    HTML 페이지에서 영상URL + 상품/리뷰 메타데이터를 추출하여 스냅샷 딕셔너리 반환.
    실패 시 None 반환.
    """
    if page_url.startswith("http://"):
        page_url = "https://" + page_url[7:]

    snapshot = {
        "product": {
            "name": "",
            "option": "",
            "image_source_url": "",
        },
        "review": {
            "text": "",
        },
        "video": {
            "source_urls": [],
        },
    }

    try:
        async with session.get(
            page_url,
            headers=CRAWL_HEADERS,
            timeout=aiohttp.ClientTimeout(total=15),
            allow_redirects=True,
            ssl=False,
        ) as resp:
            if resp.status != 200:
                return None
            html_text = await resp.text(errors="replace")
    except Exception:
        return None

    # lxml 파싱 시도
    if LXML_AVAILABLE:
        try:
            tree = lxml_html.fromstring(html_text)

            # 영상 URL
            for attr in ("src", "data-src", "data-url", "data-video-src"):
                vals = tree.xpath(f'//*[@id="review-detail-video"]/source/@{attr}')
                for v in vals:
                    v = str(v).strip()
                    if v and v.startswith("http") and not v.startswith("blob"):
                        snapshot["video"]["source_urls"].append(v)
                if snapshot["video"]["source_urls"]:
                    break

            # 상품 이미지 (페이지 내 첫 번째 img 태그)
            img_nodes = tree.xpath('//img/@src')
            if img_nodes:
                for src in img_nodes:
                    src = str(src).strip()
                    if src and src.startswith("http"):
                        snapshot["product"]["image_source_url"] = src
                        break

            # 상품명 (a 태그 안 img 뒤 텍스트)
            name_nodes = tree.xpath('//a[@target="blank"]//text()')
            if name_nodes:
                snapshot["product"]["name"] = " ".join(
                    [n.strip() for n in name_nodes if n.strip()][:3]
                )

            # 옵션
            opt_nodes = tree.xpath('//*[@id="review-detail-option"]//text()')
            if opt_nodes:
                snapshot["product"]["option"] = " ".join(
                    [n.strip() for n in opt_nodes if n.strip()]
                )

            # 리뷰 본문
            txt_nodes = tree.xpath('//p[@class="cont_text"]//text()')
            if txt_nodes:
                snapshot["review"]["text"] = " ".join(
                    [n.strip() for n in txt_nodes if n.strip()]
                )[:500]

        except Exception:
            pass

    # 정규식 fallback
    # 영상 URL
    if not snapshot["video"]["source_urls"]:
        m = re.search(r'name=["\']movieUrl["\'][^>]*value=["\']([^"\']+)["\']', html_text)
        if not m:
            m = re.search(r'<input type="hidden" name="movieUrl"\s+value="([^"]+)"', html_text)
        if not m:
            m = re.search(r'<source src="([^"]+\.mp4)"', html_text)
        if m:
            snapshot["video"]["source_urls"].append(m.group(1))

    # 상품 이미지 (정규식 fallback)
    if not snapshot["product"]["image_source_url"]:
        m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', html_text)
        if m:
            snapshot["product"]["image_source_url"] = m.group(1)

    # 상품명 (정규식 fallback)
    if not snapshot["product"]["name"]:
        m = re.search(r'target=["\']blank["\'][^>]*><img[^/]*/></a>', html_text)
        if not m:
            m = re.search(r'target=["\']blank["\']><img[^>]*>\s*([^<]+)', html_text)
        if m:
            snapshot["product"]["name"] = m.group(1).strip()

    # 옵션 (정규식 fallback)
    if not snapshot["product"]["option"]:
        m = re.search(r'review-detail-option[^>]*>([^<]+)', html_text)
        if m:
            snapshot["product"]["option"] = m.group(1).strip()

    # 리뷰 본문 (정규식 fallback)
    if not snapshot["review"]["text"]:
        m = re.search(r'class=["\']cont_text["\'][^>]*>(.*?)</p>', html_text, re.DOTALL)
        if m:
            snapshot["review"]["text"] = re.sub(r'<[^>]+>', '', m.group(1)).strip()[:500]

    # 중복 제거
    snapshot["video"]["source_urls"] = list(dict.fromkeys(snapshot["video"]["source_urls"]))[:3]

    return snapshot


def is_snapshot_complete(folder: str, cont_no: str) -> bool:
    """
    contNo 폴더의 스냅샷이 완전한지 확인.
    mp4, metadata.json, product_image.jpg 모두 존재해야 True.
    """
    mp4_path = os.path.join(folder, f"{cont_no}.mp4")
    img_path = os.path.join(folder, "product_image.jpg")
    meta_path = os.path.join(folder, "metadata.json")

    if not (os.path.exists(mp4_path) and os.path.getsize(mp4_path) > 0):
        return False
    if not (os.path.exists(img_path) and os.path.getsize(img_path) > 0):
        return False
    if not _is_valid_metadata(meta_path, cont_no):
        return False
    return True


def _is_valid_metadata(meta_path: str, cont_no: str) -> bool:
    """metadata.json이 존재하고 유효한지 확인"""
    if not os.path.exists(meta_path):
        return False
    try:
        with open(meta_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return False
        if data.get("cont_no") != cont_no:
            return False
        if "product" not in data or "video" not in data:
            return False
        return True
    except (json.JSONDecodeError, OSError):
        return False


async def download_image_as_jpg(session, image_url: str, save_path: str) -> bool:
    """이미지를 다운로드하여 JPG로 변환 저장. 성공 시 True"""
    if not image_url:
        return False
    if image_url.startswith("//"):
        image_url = "https:" + image_url
    try:
        async with session.get(
            image_url,
            headers={"User-Agent": HEADERS["User-Agent"]},
            timeout=aiohttp.ClientTimeout(total=15),
        ) as r:
            if r.status != 200:
                return False
            data = await r.read()

        arr = np.frombuffer(data, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return False

        # 적절한 크기로 리사이즈
        h, w = img.shape[:2]
        if max(h, w) > 800:
            scale = 800 / max(h, w)
            img = cv2.resize(img, (int(w * scale), int(h * scale)))

        cv2.imwrite(save_path, img, [cv2.IMWRITE_JPEG_QUALITY, 90])
        return os.path.exists(save_path) and os.path.getsize(save_path) > 0
    except Exception:
        return False


def write_metadata_json(meta_path: str, cont_no: str, page_url: str,
                         snapshot: dict, video_ok: bool, image_ok: bool) -> bool:
    """metadata.json 작성. 성공 시 True"""
    now = datetime.now(KST).strftime("%Y-%m-%dT%H:%M:%S")
    metadata = {
        "schema_version": 1,
        "cont_no": cont_no,
        "page_url": page_url,
        "crawl_time": now,
        "product": {
            "name": snapshot.get("product", {}).get("name", ""),
            "option": snapshot.get("product", {}).get("option", ""),
            "image_source_url": snapshot.get("product", {}).get("image_source_url", ""),
            "image_local_file": "product_image.jpg",
            "image_local_url": f"{NGINX_BASE_URL}/{cont_no}/product_image.jpg",
        },
        "review": {
            "text": snapshot.get("review", {}).get("text", ""),
        },
        "video": {
            "source_urls": snapshot.get("video", {}).get("source_urls", []),
            "local_file": f"{cont_no}.mp4",
            "local_url": f"{NGINX_BASE_URL}/{cont_no}/{cont_no}.mp4",
        },
        "status": {
            "metadata_ok": True,
            "image_ok": image_ok,
            "video_ok": video_ok,
        },
    }
    try:
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


async def download_one(session, semaphore, url, filepath, counter):
    """
    단일 리뷰 스냅샷 생성.
    mp4 + metadata.json + product_image.jpg 중 누락된 부분만 다운로드/작성.
    성공=None, 실패=(url, filepath) 반환
    """
    cont_no = os.path.splitext(os.path.basename(filepath))[0]
    folder = os.path.dirname(filepath)

    async with semaphore:
        try:
            # ── 완전성 체크 ──
            mp4_exists = os.path.exists(filepath) and os.path.getsize(filepath) > 0
            image_path = os.path.join(folder, "product_image.jpg")
            image_exists = os.path.exists(image_path) and os.path.getsize(image_path) > 0
            meta_path = os.path.join(folder, "metadata.json")
            meta_exists = _is_valid_metadata(meta_path, cont_no)

            if mp4_exists and image_exists and meta_exists:
                counter['skip'] += 1
                print(f"  [SKIP] 스냅샷 완료: {cont_no}")
                return None

            # ── HTML 크롤링: 메타데이터 + 영상 URL 추출 ──
            snapshot = await extract_page_snapshot(session, url)
            if not snapshot:
                counter['skip'] += 1
                print(f"  [SKIP] 페이지 파싱 실패: {cont_no}")
                return None

            os.makedirs(folder, exist_ok=True)

            # ── 영상 다운로드 (필요 시) ──
            video_ok = mp4_exists
            if not mp4_exists:
                video_url = None
                if snapshot.get("video", {}).get("source_urls"):
                    video_url = snapshot["video"]["source_urls"][0]
                if video_url:
                    async with session.get(
                        video_url, timeout=aiohttp.ClientTimeout(total=120)
                    ) as r:
                        r.raise_for_status()
                        async with aiofiles.open(filepath, "wb") as f:
                            async for chunk in r.content.iter_chunked(CHUNK_SIZE):
                                await f.write(chunk)
                    video_ok = os.path.exists(filepath) and os.path.getsize(filepath) > 0
                else:
                    print(f"  [WARN] 영상 URL 없음: {cont_no}")

            # ── 상품 이미지 다운로드 (필요 시) ──
            image_ok = image_exists
            if not image_exists:
                image_url = snapshot.get("product", {}).get("image_source_url", "")
                if image_url:
                    image_ok = await download_image_as_jpg(session, image_url, image_path)
                else:
                    print(f"  [WARN] 이미지 URL 없음: {cont_no}")

            # ── metadata.json 작성 (필요 시) ──
            if not meta_exists:
                write_metadata_json(meta_path, cont_no, url, snapshot,
                                    video_ok=video_ok, image_ok=image_ok)

            # ── 결과 보고 ──
            parts = f"v={'O' if video_ok else 'X'} i={'O' if image_ok else 'X'} m={'O' if meta_exists else 'O'}"
            if video_ok:
                size_mb = os.path.getsize(filepath) / 1024 / 1024
                counter['ok'] += 1
                done = counter['ok'] + counter['fail'] + counter['skip']
                total = counter['total']
                remain = total - done
                elapsed = time.time() - counter['t0']
                speed = done / elapsed if elapsed > 0 else 0
                eta = remain / speed if speed > 0 else 0
                eta_str = f"{eta/60:.1f}분" if eta >= 60 else f"{eta:.0f}초"
                print(f"  [OK] {cont_no}  ({size_mb:.1f} MB)  [{done}/{total}]  {parts}  남은시간≈{eta_str}")
            else:
                counter['fail'] += 1
                done = counter['ok'] + counter['fail'] + counter['skip']
                print(f"  [ERR] {cont_no}: 영상 다운로드 실패  [{done}/{counter['total']}]")
                if os.path.exists(filepath):
                    try:
                        os.remove(filepath)
                    except OSError:
                        pass

            return None

        except Exception as e:
            counter['fail'] += 1
            done = counter['ok'] + counter['fail'] + counter['skip']
            print(f"  [ERR] {cont_no}: {e}  [{done}/{counter['total']}]")
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except OSError:
                    pass
            folder = os.path.dirname(filepath)
            if os.path.exists(folder) and not os.listdir(folder):
                try:
                    os.rmdir(folder)
                except OSError:
                    pass
            return (url, filepath)


async def run_batch(session, semaphore, tasks, counter):
    """배치 다운로드 실행, 실패 목록 반환"""
    coros = [download_one(session, semaphore, u, fp, counter) for u, fp in tasks]
    results = await asyncio.gather(*coros)
    return [r for r in results if r is not None]


async def async_main():
    # 엑셀 파일 찾기 (runtime에 수행하여 import 시 sys.exit 방지)
    excel_files = glob.glob(os.path.join(_dir, "리뷰동영상_*.xls*"))
    if not excel_files:
        print("❌ 오류: '리뷰동영상_*.xls' 또는 '.xlsx' 파일을 찾을 수 없습니다.")
        return
    excel_file = max(excel_files, key=os.path.getmtime)

    print(f"엑셀 읽는 중: {excel_file}")
    df = pd.read_excel(excel_file, header=None)
    raw = df.iloc[:, 7].dropna().astype(str).tolist()

    tasks = []
    seen = set()
    for url in raw:
        m = re.search(r'contNo=(\d+)', url)
        if not m:
            continue
        cont_no = m.group(1)
        if cont_no in seen:
            continue
        seen.add(cont_no)

        folder = os.path.join(BASE_SAVE_DIR, cont_no)
        filepath = os.path.join(folder, f"{cont_no}.mp4")

        # 완전성 기반 스킵: 모든 파일이 있어야 스킵
        if is_snapshot_complete(folder, cont_no):
            continue
        tasks.append((url, filepath))

    print(f"다운로드 대상: {len(tasks)} 건  |  동시 {MAX_CONCURRENT} 개\n")
    if not tasks:
        print("새로운 대상이 없습니다.")
        return

    counter = {'ok': 0, 'fail': 0, 'skip': 0, 'total': len(tasks), 't0': 0}
    semaphore = asyncio.Semaphore(MAX_CONCURRENT)

    connector = aiohttp.TCPConnector(
        limit=20, limit_per_host=10,
        ttl_dns_cache=600, enable_cleanup_closed=True,
    )

    t0 = time.time()
    counter['t0'] = t0

    async with aiohttp.ClientSession(connector=connector, headers=HEADERS) as session:
        # 1차: 전체 다운로드
        failed = await run_batch(session, semaphore, tasks, counter)

        # 2차~: 실패분만 재시도
        for retry_round in range(1, MAX_RETRY + 1):
            if not failed:
                break
            print(f"\n── 재시도 {retry_round}/{MAX_RETRY} ({len(failed)}건) ──\n")
            counter['fail'] -= len(failed)
            time.sleep(3)
            failed = await run_batch(session, semaphore, failed, counter)

    elapsed = time.time() - t0
    ok, fail, skip = counter['ok'], counter['fail'], counter['skip']
    speed = len(tasks) / elapsed if elapsed > 0 else 0
    print(f"\n완료! 성공 {ok} / 실패 {fail} / 스킵 {skip}  ({elapsed:.0f}초, {speed:.1f}건/초)")


def main():
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
