"""
main.py — 엑셀 읽기·통합 처리·엑셀 저장·실행 진입점
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
프로그램의 시작점입니다.
· 엑셀 파일에서 리뷰 데이터 읽기
· 리뷰 1건씩 비동기 통합 처리 (다운로드 → 프레임 추출 → 부적합 탐지 → 5점제 평가)
· 결과를 엑셀에 저장

실행: python main.py
"""

import os
import time
import asyncio
import socket
import traceback
import concurrent.futures
import pandas as pd
import aiohttp
from tqdm.asyncio import tqdm_asyncio
from openpyxl import load_workbook
from openpyxl.styles import PatternFill, Font, Alignment
from openpyxl.utils import get_column_letter

from config import (
    INPUT_EXCEL_PATH, OUTPUT_FILE, TEMP_VIDEO_DIR,
    GPT_MODEL, MAX_CONCURRENT_TASKS, TEST_MODE, TEST_LIMIT,
    log, load_zero_point_rules,
)
from video_utils import (
    fetch_review_metadata, get_image_b64,
    download_video_direct, extract_frames,
    load_local_metadata, extract_cont_no,
)
from zero_point import run_zero_point_phase
from five_point import run_5point_phase


# ==========================================
# 리뷰 1건 통합 처리
# ==========================================
async def process_one_review(sem, session, row_data: tuple,
                              zero_rules: dict) -> dict:
    """
    리뷰 1건 통합 처리
    1) 메타데이터 수집 → 2) 다운로드 → 3) 프레임 추출 (1회)
    → 4) 2단계 부적합 탐지 → 5) pass이면 3단계 5점제 평가
    """
    async with sem:
        i, rev_id, h_url, u_url, category_info, text_len, member_id = row_data
        t0         = time.time()
        log_prefix = f"[리뷰 {rev_id}]"

        default = {
            "index": i, "review_id": rev_id,
            "mp4_url": "", "opt_name": "", "review_text": "",
            # 2단계
            "zero_score": "", "zero_reason": "", "zero_features": [],
            # 3단계
            "quality": 0, "visibility": 0, "action": 0,
            "total_score": 0, "quality_reason": "",
            "visibility_reason": "", "action_reason": "",
            "overall_reason": "",
            "reason": "유효한 링크 없음", "eval_stage": ""
        }

        # ── 메타데이터 수집 (로컬 snapshot 우선) ──
        mp4_links, p_img_b64, p_name, p_opt, p_text = [], "", "", "", ""
        if pd.notna(h_url) and str(h_url).startswith("http"):
            t1 = time.time()
            cont_no = extract_cont_no(str(h_url))
            local_meta = await load_local_metadata(session, cont_no) if cont_no else None

            if local_meta:
                p_name = local_meta.get("product", {}).get("name", "")
                p_opt = local_meta.get("product", {}).get("option", "")
                p_text = local_meta.get("review", {}).get("text", "")
                image_url = local_meta.get("product", {}).get("image_local_url", "")
                if image_url:
                    p_img_b64 = await get_image_b64(session, image_url)
                local_mp4 = local_meta.get("video", {}).get("local_url", "")
                if local_mp4:
                    mp4_links = [local_mp4]
                log(f"{log_prefix} [1]로컬메타 {time.time()-t1:.1f}s | mp4={len(mp4_links)}개")
            else:
                mp4_links, p_img_url, p_name, p_opt, p_text = await fetch_review_metadata(session, str(h_url))
                log(f"{log_prefix} [1]메타수집 {time.time()-t1:.1f}s | mp4={len(mp4_links)}개")
                if p_img_url:
                    p_img_b64 = await get_image_b64(session, p_img_url)

            default["opt_name"]    = p_opt
            default["review_text"] = p_text

        if not mp4_links and pd.notna(u_url) and str(u_url).startswith("http"):
            mp4_links = [str(u_url)]
        if not mp4_links:
            log(f"{log_prefix} mp4 링크 없음 → Error ({time.time()-t0:.1f}s)")
            return default

        GRADE_RANK = {"5": 5, "4": 4, "3": 3, "2": 2, "1": 1, "0": 0, "Check": -1, "Error": -2}
        best_val, best_res = -999, default

        for v_idx, url in enumerate(mp4_links):
            tmp = os.path.join(TEMP_VIDEO_DIR, f"integrated_{i}_{v_idx}.mp4")

            # ── 다운로드 ──
            t2    = time.time()
            dl_ok = await download_video_direct(session, url, tmp)
            src = "LAN" if url.startswith("http://10.") or url.startswith("https://10.") else "WEB"
            log(f"{log_prefix} [2]다운로드({src}) {time.time()-t2:.1f}s | {'성공' if dl_ok else '실패'}")

            if not dl_ok:
                if os.path.exists(tmp): os.remove(tmp)
                continue

            # ── 1단계: 프레임 추출 (1회 — 2·3단계 공유) ──
            t3 = time.time()
            status, frames_bgr, duration_sec, avg_motion = extract_frames(tmp)
            log(f"{log_prefix} [3]프레임추출 {time.time()-t3:.1f}s | "
                f"status={status} frames={len(frames_bgr) if frames_bgr else 0} dur={duration_sec:.1f}s")

            if os.path.exists(tmp): os.remove(tmp)

            if status != "Pass":
                reason_map = {
                    "ZeroSecond":  f"비정상 영상 (길이 {duration_sec:.1f}초 / 재생 불가)",
                    "BlackScreen": "비정상 영상 (검은 화면)",
                    "Error":       "비정상 영상 (프레임 추출 실패)"
                }
                eval_res = {
                    **default,
                    "zero_score": "0", "zero_reason": reason_map.get(status, f"비정상 ({status})"),
                    "total_score": 0, "duration_sec": duration_sec,
                    "reason": reason_map.get(status, f"비정상 ({status})"),
                    "eval_stage": "영상(오류)"
                }
                if GRADE_RANK.get(str(0), -3) > best_val:
                    best_val = GRADE_RANK.get(str(0), -3)
                    best_res = {**eval_res, "mp4_url": url}
                continue

            # ── 2단계: 부적합 탐지 ──
            t4 = time.time()
            zero_res = await run_zero_point_phase(
                frames_bgr, duration_sec, p_img_b64, p_name,
                category_info, str(rev_id), str(member_id), zero_rules
            )
            log(f"{log_prefix} [4]부적합 {time.time()-t4:.1f}s | zero_score={zero_res['zero_score']}")

            if zero_res["zero_score"] == "0":
                # 0점 확정 → 3단계 스킵
                eval_res = {
                    **default,
                    "mp4_url": url, "opt_name": p_opt, "review_text": p_text,
                    "zero_score":    zero_res["zero_score"],
                    "zero_reason":   zero_res["zero_reason"],
                    "zero_features": zero_res["zero_features"],
                    "total_score": 0, "duration_sec": duration_sec,
                    "reason": zero_res["zero_reason"],
                    "eval_stage": "부적합"
                }
                best_val = -998   # 최하 등록 (다른 URL에서 pass 나오면 덮어쓰기)
                best_res = eval_res
                # 다음 URL 시도 (더 나은 결과가 있을 수 있음)
                continue

            # ── 3단계: 5점제 평가 (부적합 pass인 경우만) ──
            t5 = time.time()
            quality_res = await run_5point_phase(frames_bgr, category_info)
            score = quality_res.get("total_score", 0)
            stage = quality_res.get("eval_stage", "?")
            log(f"{log_prefix} [5]5점제평가 {time.time()-t5:.1f}s | total={score} stage={stage}")

            reason_dict = quality_res.get("reason", {})
            eval_res = {
                **default,
                "mp4_url": url, "opt_name": p_opt, "review_text": p_text,
                "zero_score":    zero_res["zero_score"],
                "zero_reason":   zero_res["zero_reason"],
                "zero_features": zero_res["zero_features"],
                "quality": quality_res.get("quality", 0),
                "visibility": quality_res.get("visibility", 0),
                "action": quality_res.get("action", 0),
                "total_score": score,
                "quality_reason": reason_dict.get("quality_reason", ""),
                "visibility_reason": reason_dict.get("visibility_reason", ""),
                "action_reason": reason_dict.get("action_reason", ""),
                "overall_reason": reason_dict.get("overall_reason", ""),
                "reason": reason_dict.get("overall_reason", ""),
                "eval_stage": stage
            }
            if GRADE_RANK.get(str(score), -3) > best_val:
                best_val = GRADE_RANK.get(str(score), -3)
                best_res = eval_res
            if score == 5:
                break

        best_res["index"]               = i
        best_res["review_id"]           = rev_id
        log(f"{log_prefix} DONE 총 {time.time()-t0:.1f}s | 최종={best_res.get('total_score')}점 zero={best_res.get('zero_score')}")
        return best_res


async def safe_process(sem, session, row_data: tuple,
                        zero_rules: dict) -> dict:
    """에러 발생 시 안전하게 처리"""
    try:
        return await process_one_review(sem, session, row_data, zero_rules)
    except Exception as e:
        error_detail = traceback.format_exc()
        return {
            "index": row_data[0], "review_id": row_data[1],
            "mp4_url": "", "opt_name": "", "review_text": "",
            "zero_score": "Error", "zero_reason": f"시스템 에러: {str(e)}", "zero_features": [],
            "quality": 0, "visibility": 0, "action": 0,
            "total_score": 0,
            "reason": f"[에러] {type(e).__name__}: {str(e)}",
            "error_detail": error_detail,
            "eval_stage": "에러"
        }


# ==========================================
# 메인 처리 (엑셀 읽기 → 비동기 처리 → 엑셀 저장)
# ==========================================
async def main_process():
    if not os.path.exists(INPUT_EXCEL_PATH):
        log(f"[ERROR] 입력 파일 없음: {INPUT_EXCEL_PATH}")
        return

    zero_rules = load_zero_point_rules()
    log(f"[INFO] zero_point_rules 버전: {zero_rules.get('_version', '?')}")

    # 엑셀 로드
    temp_df = pd.read_excel(INPUT_EXCEL_PATH, nrows=2, header=None)
    if "동영상 리뷰 목록" in str(temp_df.iloc[0, 0]):
        df = pd.read_excel(INPUT_EXCEL_PATH, header=1)
        header_offset = 2
    else:
        df = pd.read_excel(INPUT_EXCEL_PATH, header=0)
        header_offset = 1
    df.columns = df.columns.astype(str).str.strip().str.replace('\n', '')

    log(f"[DEBUG] 컬럼: {df.columns.tolist()}")
    log(f"[DEBUG] 총 데이터: {len(df)}행")

    def get_idx(names, default):
        for n in names:
            if n in df.columns: return df.columns.get_loc(n)
        return default

    tasks_data = []
    for i in range(len(df)):
        vid_flag = df.iloc[i, get_idx(["동영상"], 9)]
        if str(vid_flag).strip() not in ("1", "2"):
            continue
        h_url  = df.iloc[i, get_idx(["리뷰URL", "URL"], 7)]
        if pd.isna(h_url) or not str(h_url).startswith("http"):
            continue
        u_url    = ""
        rev_id   = df.iloc[i, get_idx(["리뷰번호"], 3)]
        mem_id   = df.iloc[i, get_idx(["회원번호", "고객번호"], 4)]

        text_len_raw = df.iloc[i, get_idx(["텍스트"], 10)]
        try:    text_len = int(text_len_raw) if text_len_raw and str(text_len_raw) != 'nan' else 0
        except: text_len = 0

        cat1 = str(df.iloc[i, get_idx(["대카테고리"], 11)]).strip()
        cat2 = str(df.iloc[i, get_idx(["중카테고리"], 12)]).strip()
        cat3 = str(df.iloc[i, get_idx(["소카테고리"], 13)]).strip()
        cat_parts     = [c for c in [cat1, cat2, cat3] if c and c.lower() != "nan"]
        category_info = " > ".join(cat_parts)

        tasks_data.append((
            i, str(rev_id), str(h_url), u_url,
            category_info, text_len,
            str(mem_id) if pd.notna(mem_id) else ""
        ))

    if not tasks_data:
        log("[알림] 검수할 데이터가 없습니다.")
        return
    if TEST_MODE:
        tasks_data = tasks_data[:TEST_LIMIT]

    log(f"\n[통합 채점 START] 동영상 대상 {len(tasks_data)}건")
    log(f"  모델: {GPT_MODEL}  |  동시 처리: {MAX_CONCURRENT_TASKS}건")
    log("=" * 60)

    executor = concurrent.futures.ThreadPoolExecutor(max_workers=MAX_CONCURRENT_TASKS * 2)
    loop = asyncio.get_event_loop()
    loop.set_default_executor(executor)

    connector = aiohttp.TCPConnector(
        limit=50, use_dns_cache=True, ttl_dns_cache=600,
        resolver=aiohttp.ThreadedResolver(), family=socket.AF_INET,
    )
    async with aiohttp.ClientSession(connector=connector) as session:
        sem     = asyncio.Semaphore(MAX_CONCURRENT_TASKS)
        tasks   = [safe_process(sem, session, d, zero_rules) for d in tasks_data]
        results = await tqdm_asyncio.gather(*tasks, desc="[통합] AI 채점 진행 중")

    # ── 엑셀 출력 ──
    try:
        wb = load_workbook(INPUT_EXCEL_PATH)
        ws = wb.active
    except PermissionError:
        log("[오류] 입력 파일이 열려 있습니다."); return

    header_row = header_offset
    headers = [str(ws.cell(row=header_row, column=c).value).strip()
               for c in range(1, ws.max_column + 1)]

    def get_col(name: str) -> int:
        if name in headers: return headers.index(name) + 1
        ws.cell(row=header_row, column=len(headers) + 1).value = name
        headers.append(name)
        return len(headers)

    # 2단계 컬럼
    C_ZERO_SCORE    = get_col("부적합_판정")
    C_ZERO_REASON   = get_col("부적합_사유")
    C_ZERO_FEATURES = get_col("부적합_감지항목")
    # 3단계 컬럼 (5점제)
    C_OPT       = get_col("추출_옵션명")
    C_TEXT_EXT  = get_col("추출_리뷰본문")
    C_TOTAL_5PT = get_col("5점_총점")
    C_QUALITY   = get_col("5점_품질(0-1)")
    C_VISIBIL   = get_col("5점_가시성(0-2)")
    C_ACTION    = get_col("5점_행동성(0-2)")
    C_STAGE     = get_col("판정단계")
    C_REASON    = get_col("5점_판정사유")
    C_DETAIL    = get_col("5점_상세사유")

    # 셀 스타일
    fill_5    = PatternFill(start_color="90EE90", end_color="90EE90", fill_type="solid")
    fill_34   = PatternFill(start_color="FFFF99", end_color="FFFF99", fill_type="solid")
    fill_02   = PatternFill(start_color="FFD700", end_color="FFD700", fill_type="solid")
    fill_err  = PatternFill(start_color="FF6B6B", end_color="FF6B6B", fill_type="solid")
    fill_zero = PatternFill(start_color="FF4444", end_color="FF4444", fill_type="solid")
    fill_pass = PatternFill(start_color="CCFFCC", end_color="CCFFCC", fill_type="solid")
    bold_fnt  = Font(bold=True)
    red_fnt   = Font(bold=True, color="FFFFFF")
    wrap_top  = Alignment(wrap_text=True, vertical="top")

    for col_idx in range(1, ws.max_column + len(headers) + 5):
        ws.column_dimensions[get_column_letter(col_idx)].width = 9
    for row_idx in range(1, ws.max_row + len(results) + 5):
        ws.row_dimensions[row_idx].height = 14.75

    stats = {"5": 0, "4": 0, "3": 0, "2": 0, "1": 0, "0": 0, "Check": 0, "Error": 0}
    zero_stats = {"0": 0, "pass": 0, "Check": 0, "Error": 0}
    scores_list = []

    for res in results:
        row = res["index"] + header_offset + 1
        total_score = res.get("total_score", 0)
        z_score = res.get("zero_score", "")
        stage = res.get("eval_stage", "")

        # 통계
        if total_score is not None:
            stats[str(total_score)] = stats.get(str(total_score), 0) + 1
            if total_score > 0: scores_list.append(total_score)
        else:
            stats[res.get("eval_stage", "Error")] = stats.get(res.get("eval_stage", "Error"), 0) + 1
        zero_stats[z_score] = zero_stats.get(z_score, 0) + 1

        # 2단계 결과 쓰기
        z_cell       = ws.cell(row=row, column=C_ZERO_SCORE)
        z_cell.value = z_score
        z_cell.font  = bold_fnt
        if z_score == "0":
            z_cell.fill = fill_zero
            z_cell.font = red_fnt
        elif z_score == "pass":
            z_cell.fill = fill_pass

        ws.cell(row=row, column=C_ZERO_REASON).value   = res.get("zero_reason", "")
        ws.cell(row=row, column=C_ZERO_FEATURES).value = ", ".join(res.get("zero_features", []))

        # 3단계 결과 쓰기
        if res.get("opt_name"):    ws.cell(row=row, column=C_OPT).value      = res["opt_name"]
        if res.get("review_text"): ws.cell(row=row, column=C_TEXT_EXT).value = res["review_text"]

        ws.cell(row=row, column=C_TOTAL_5PT).value = total_score
        ws.cell(row=row, column=C_QUALITY).value   = res.get("quality", 0)
        ws.cell(row=row, column=C_VISIBIL).value   = res.get("visibility", 0)
        ws.cell(row=row, column=C_ACTION).value    = res.get("action", 0)
        ws.cell(row=row, column=C_STAGE).value     = stage
        ws.cell(row=row, column=C_REASON).value    = res.get("reason", "")

        detail_parts = []
        if res.get("quality_reason"):   detail_parts.append(f"[품질] {res['quality_reason']}")
        if res.get("visibility_reason"): detail_parts.append(f"[가시성] {res['visibility_reason']}")
        if res.get("action_reason"):     detail_parts.append(f"[행동성] {res['action_reason']}")
        if res.get("overall_reason"):    detail_parts.append(f"[종합] {res['overall_reason']}")
        if res.get("error_detail"):      detail_parts.append(f"【에러】\n{res['error_detail']}")
        d_cell           = ws.cell(row=row, column=C_DETAIL)
        d_cell.value     = "\n".join(detail_parts)
        d_cell.alignment = wrap_top

        # 스타일 적용
        score_cell = ws.cell(row=row, column=C_TOTAL_5PT)
        score_cell.font = bold_fnt
        if total_score == 5:
            score_cell.fill = fill_5
        elif 3 <= total_score <= 4:
            score_cell.fill = fill_34
        elif 0 <= total_score <= 2:
            score_cell.fill = fill_02
        else:
            score_cell.fill = fill_err

    try:
        wb.save(OUTPUT_FILE)
    except PermissionError:
        log("[오류] 출력 파일이 열려 있습니다."); return

    total = len(results)
    avg_score = sum(scores_list) / len(scores_list) if scores_list else 0

    print("\n" + "=" * 60)
    print("📊 5점제 통합 채점 결과 (2단계 부적합 + 3단계 5점제 평가)")
    print("=" * 60)
    print(f"총 검수:               {total}건")
    print(f"\n[2단계] 부적합 탐지")
    print(f"  0점 (부적합):        {zero_stats.get('0',   0)}건")
    print(f"  pass (정상):         {zero_stats.get('pass',0)}건")
    print(f"  확인 필요:           {zero_stats.get('Check',0)}건")
    print(f"\n[3단계] 5점제 평가 (부적합 pass 건)")
    print(f"  5점 (우수):          {stats.get('5',0)}건  ({stats.get('5',0)/total*100:.1f}%)")
    print(f"  4점:                 {stats.get('4',0)}건  ({stats.get('4',0)/total*100:.1f}%)")
    print(f"  3점:                 {stats.get('3',0)}건  ({stats.get('3',0)/total*100:.1f}%)")
    print(f"  2점:                 {stats.get('2',0)}건  ({stats.get('2',0)/total*100:.1f}%)")
    print(f"  1점:                 {stats.get('1',0)}건  ({stats.get('1',0)/total*100:.1f}%)")
    print(f"  0점:                 {stats.get('0',0)}건  ({stats.get('0',0)/total*100:.1f}%)")
    print(f"  확인 필요 (Check):   {stats.get('Check',0)}건")
    print(f"  에러:                {stats.get('Error',0)}건")
    print(f"  평균 총점:           {avg_score:.1f} / 5점")
    print(f"\n✅ 결과 저장: {OUTPUT_FILE}")


# ==========================================
# 실행 진입점
# ==========================================
def main():
    print(f"🚀 5점제 통합 AI 검수 시작 (입력 파일: {INPUT_EXCEL_PATH})")

    if not os.path.exists(INPUT_EXCEL_PATH):
        print(f"❌ 오류: 입력 파일을 찾을 수 없습니다! 아래 경로에 파일을 넣어주세요.\n경로: {INPUT_EXCEL_PATH}")
        return

    try:
        asyncio.run(main_process())
    except Exception as e:
        print(f"❌ 5점제 AI 검수 중 오류 발생: {e}")

    print("🎉 모든 작업 완료")


if __name__ == "__main__":
    main()
