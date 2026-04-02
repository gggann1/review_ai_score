# Snapshot implementation handoff

## Goal
- Server-side `process_excel_videos.py` should generate a per-review snapshot under `review/{contNo}/`:
  - `metadata.json`
  - `{contNo}.mp4`
  - `product_image.jpg`
- `main.py` should prefer `http://10.240.129.13/review/{contNo}/metadata.json`
- External crawl should remain fallback only
- Skip logic must be per-part completeness based: do **not** assume an existing folder means snapshot is complete

## User-added constraint
- Previous `process_excel_videos.py` only downloaded video, so many existing folders may be partial.
- Future implementation must check which parts are missing and download/fill only the missing parts.
- Images must be forced saved as `product_image.jpg`.

## Recommended changes

### 1. `video_utils.py`
Add:
- `extract_cont_no(page_url: str) -> str`
- `load_local_metadata(session, cont_no: str) -> dict | None`

Keep:
- `fetch_review_metadata()` as fallback path
- `get_image_b64()` for converting local JPG URL to base64 in scorer

### 2. `main.py`
In `process_one_review()`:
- parse contNo from `h_url`
- call `load_local_metadata()` first
- if metadata exists:
  - use `product.name`, `product.option`, `review.text`
  - use `product.image_local_url` for `get_image_b64()`
  - use `video.local_url` as primary mp4 link
- if metadata missing/unreadable:
  - fallback to `fetch_review_metadata()`

### 3. `process_excel_videos.py`
Implement snapshot-aware downloader.
Needed helpers:
- `extract_cont_no(url)`
- `extract_page_snapshot(session, page_url)` → fetch HTML once and return structured metadata
- `is_snapshot_complete(folder, cont_no)`
- `download_image_as_jpg(session, image_url, save_path)`
- `write_metadata_json(...)`

Required completeness logic:
- check each expected artifact independently:
  - `{contNo}.mp4`
  - `product_image.jpg`
  - `metadata.json`
- if some exist and some are missing, download/write only missing parts
- if metadata exists but is invalid JSON / missing required fields, rebuild it
- do not skip only because folder exists

### 4. Suggested `metadata.json` shape
```json
{
  "schema_version": 1,
  "cont_no": "257426232",
  "page_url": "https://www.11st.co.kr/products/admin/reviews/detail?contNo=257426232",
  "crawl_time": "2026-04-02T10:30:00",
  "product": {
    "name": "상품명",
    "option": "옵션명",
    "image_source_url": "https://...",
    "image_local_file": "product_image.jpg",
    "image_local_url": "http://10.240.129.13/review/257426232/product_image.jpg"
  },
  "review": {
    "text": "리뷰 본문"
  },
  "video": {
    "source_urls": ["https://cdn...mp4"],
    "local_file": "257426232.mp4",
    "local_url": "http://10.240.129.13/review/257426232/257426232.mp4"
  },
  "status": {
    "metadata_ok": true,
    "image_ok": true,
    "video_ok": true
  }
}
```

## TDD notes
I started a small unittest-based TDD path because `pytest` is not installed.
Useful first tests to add:
1. `load_local_metadata()` returns `None` on 404 / invalid JSON
2. `process_one_review()` prefers local snapshot over fallback crawl
3. `is_snapshot_complete()` returns false when any required artifact is missing

## Environment notes
- `pytest` not installed
- `python -m unittest discover -v` currently shows no tests
- repo is not a git repository

## Important caution
`process_excel_videos.py` currently exits on import if `리뷰동영상_*.xls*` is missing. That makes testing harder. A follow-up implementation may want to move Excel file resolution inside `async_main()` or another runtime path so helpers can be imported safely.
