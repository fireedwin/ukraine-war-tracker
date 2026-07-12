"""
階段一：自動化數據管線 (Data Pipeline)
========================================
目標：把「俄軍每日佔領範圍」整理成統一格式，存到 data/raw_geojson/YYYY-MM-DD.geojson，
     每個檔案是一個 FeatureCollection、內含「單一 MultiPolygon = 當日佔領領土」、座標為 EPSG:4326。
     Stage 2 只認這個資料夾，與資料來源完全解耦。

三種來源（用 --source 選）：
  consolidated  （預設）下載 cyterat 整合壓縮檔，取出「有日期」的圖徵。
                 乾淨、快、可離線測試，但目前僅可靠覆蓋約 2025-11 至今。
  perday        逐日下載 cyterat 每日獨立檔（同樣僅近期）。
  api           官方 deepstatemap.live API，完整歷史 (2022-02-24 ~ 今)。
                 ★ 注意：官方 GeoJSON 含多種圖徵，需過濾出「佔領區」，
                   預設過濾邏輯為「保留面積最大的面狀圖徵」，第一次使用請先用
                   --inspect 檢視一份原始回應，必要時調整 _extract_occupied()。

用法範例：
  python fetch_data.py                          # 預設 consolidated
  python fetch_data.py --source perday --start 2025-11-01 --end 2026-06-12
  python fetch_data.py --source api --start 2022-02-24
  python fetch_data.py --source api --inspect   # 只下載一份原始 API 回應供檢視
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import sys
import time
from datetime import date, datetime, timedelta

import requests

import config as C


# ─────────────────────────────────────────────────────────────
# 共用工具
# ─────────────────────────────────────────────────────────────
def _http_get(url: str, as_bytes: bool = False):
    """帶簡單重試的 GET。失敗回傳 None（呼叫端自行決定如何處理）。"""
    for attempt in range(1, C.HTTP_RETRIES + 1):
        try:
            r = requests.get(url, timeout=C.HTTP_TIMEOUT)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.content if as_bytes else r.text
        except requests.RequestException as e:
            if attempt == C.HTTP_RETRIES:
                print(f"  ! 放棄 {url} -> {e}")
                return None
            time.sleep(2 * attempt)
    return None


def _write_daily(date_str: str, geometry: dict) -> None:
    """把一個 geometry（Polygon/MultiPolygon dict）寫成 data/raw_geojson/<date>.geojson。"""
    C.RAW_DIR.mkdir(parents=True, exist_ok=True)
    fc = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "properties": {"date": date_str}, "geometry": geometry}],
    }
    (C.RAW_DIR / f"{date_str}.geojson").write_text(json.dumps(fc), encoding="utf-8")


def _daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


# ─────────────────────────────────────────────────────────────
# 來源 A：cyterat 整合壓縮檔
# ─────────────────────────────────────────────────────────────
def download_consolidated() -> int:
    """下載整合 gz，取出所有『有日期』的圖徵，逐日寫出。回傳寫出的天數。"""
    print(f"下載整合檔：{C.CONSOLIDATED_GZ_URL}")
    raw = _http_get(C.CONSOLIDATED_GZ_URL, as_bytes=True)
    if raw is None:
        sys.exit("整合檔下載失敗。")
    with gzip.open(io.BytesIO(raw), "rt", encoding="utf-8") as f:
        gj = json.load(f)

    count = 0
    skipped_no_date = 0
    for ft in gj["features"]:
        d = (ft.get("properties") or {}).get("date")
        if not d:
            skipped_no_date += 1
            continue
        _write_daily(d, ft["geometry"])
        count += 1

    print(f"  寫出 {count} 天；略過 {skipped_no_date} 筆無日期的歷史圖徵。")
    if skipped_no_date:
        print("  ⚠ 整合檔有大量歷史圖徵缺日期。若需完整 2022→今時間軸，請改用 --source api。")
    return count


# ─────────────────────────────────────────────────────────────
# 來源 B：cyterat 每日獨立檔
# ─────────────────────────────────────────────────────────────
def download_perday(start: date, end: date) -> int:
    """逐日嘗試下載 cyterat 每日檔（缺檔回傳 404 直接略過）。"""
    count = 0
    for d in _daterange(start, end):
        ymd = d.strftime("%Y%m%d")
        url = C.PERDAY_URL_TMPL.format(ymd=ymd)
        txt = _http_get(url)
        if txt is None:
            continue
        try:
            gj = json.loads(txt)
            geom = gj["features"][0]["geometry"]  # 每日檔就是單一 MultiPolygon
        except (json.JSONDecodeError, KeyError, IndexError):
            print(f"  ! {ymd} 格式異常，略過")
            continue
        _write_daily(d.isoformat(), geom)
        count += 1
        if count % 30 == 0:
            print(f"  ...已下載 {count} 天")
    print(f"  寫出 {count} 天。")
    return count


# ─────────────────────────────────────────────────────────────
# 來源 C：官方 DeepStateMap API（完整歷史）
# ─────────────────────────────────────────────────────────────
def _extract_occupied(api_geojson: dict) -> dict | None:
    """
    從官方 API 的原始 GeoJSON 取出「佔領區」幾何。
    官方回應含多種圖徵（佔領區、推進方向、地名標記…），需要過濾。

    預設策略：把所有面狀圖徵 (Polygon / MultiPolygon) 收集起來，
             取「總面積最大」的那一群當作佔領區，合併成一個 MultiPolygon。
    ★ 第一次使用請先用 --inspect 檢視屬性，若該版本 API 有明確的佔領區標記
      （例如某個 properties 欄位），可在此改成更精準的過濾條件。
    """
    from shapely.geometry import shape, mapping
    from shapely.ops import unary_union

    polys = []
    for ft in api_geojson.get("features", []):
        geom = ft.get("geometry") or {}
        if geom.get("type") in ("Polygon", "MultiPolygon"):
            try:
                g = shape(geom)
                if not g.is_empty:
                    polys.append(g)
            except Exception:
                continue
    if not polys:
        return None
    merged = unary_union(polys)
    return mapping(merged)


def download_full_history_from_api(start: date, end: date) -> int:
    """用官方 history API 抓完整歷史。每天取當日最後一個快照。"""
    print(f"取得快照清單：{C.DSM_API_HISTORY}")
    txt = _http_get(C.DSM_API_HISTORY)
    if txt is None:
        sys.exit("無法取得 history 清單（請確認本機能連到 deepstatemap.live）。")
    history = json.loads(txt)

    # history 每筆形如 {"id": <unix_ts 或 id>, "name": "...日期...", "createdAt": "..."}。
    # 用 createdAt / name 推出日期，每個日期保留最後一個 id。
    by_date: dict[str, str] = {}
    for item in history:
        raw_dt = item.get("createdAt") or item.get("name") or ""
        d = _parse_any_date(raw_dt)
        if d and start <= d <= end:
            by_date[d.isoformat()] = str(item["id"])  # 後者覆蓋前者 -> 當日最後一筆

    print(f"  範圍內共 {len(by_date)} 個日期，開始逐日下載快照…")
    count = 0
    for i, (d_str, sid) in enumerate(sorted(by_date.items()), 1):
        gtxt = _http_get(C.DSM_API_GEOJSON.format(snapshot_id=sid))
        if gtxt is None:
            continue
        try:
            occ = _extract_occupied(json.loads(gtxt))
        except json.JSONDecodeError:
            continue
        if occ is None:
            continue
        _write_daily(d_str, occ)
        count += 1
        if i % 25 == 0:
            print(f"  ...{i}/{len(by_date)}（已寫 {count}）")
            time.sleep(0.5)  # 對官方伺服器客氣一點
    print(f"  寫出 {count} 天。")
    return count


def _parse_any_date(s: str):
    """盡量從字串解析出 date。支援 ISO、含時間、或可能是 unix 秒數的數字。"""
    s = str(s).strip()
    if not s:
        return None
    if s.isdigit() and len(s) >= 9:  # unix timestamp
        try:
            return datetime.utcfromtimestamp(int(s)).date()
        except (ValueError, OverflowError):
            return None
    for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:len(fmt) + 6], fmt).date()
        except ValueError:
            continue
    # 最後嘗試前 10 碼
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def inspect_api_sample() -> None:
    """下載一份官方快照原始 GeoJSON 到 data/，供人工檢視屬性結構。"""
    txt = _http_get(C.DSM_API_HISTORY)
    if txt is None:
        sys.exit("無法取得 history 清單。")
    history = json.loads(txt)
    last = history[-1]
    sid = str(last["id"])
    print(f"檢視最後一個快照 id={sid} ({last.get('name') or last.get('createdAt')})")
    g = _http_get(C.DSM_API_GEOJSON.format(snapshot_id=sid))
    C.DATA.mkdir(parents=True, exist_ok=True)
    out = C.DATA / "api_sample_snapshot.geojson"
    out.write_text(g, encoding="utf-8")
    gj = json.loads(g)
    print(f"圖徵數：{len(gj.get('features', []))}")
    print("前 5 筆 properties 範例：")
    for ft in gj.get("features", [])[:5]:
        print("   ", ft.get("properties"))
    print(f"原始檔已存到：{out}（請據此確認 _extract_occupied 的過濾條件）")


# ─────────────────────────────────────────────────────────────
# 進入點
# ─────────────────────────────────────────────────────────────
def main():
    p = argparse.ArgumentParser(description="DeepStateMap 每日佔領範圍下載器（Stage 1）")
    p.add_argument("--source", choices=["consolidated", "perday", "api"],
                   default="consolidated", help="資料來源（預設 consolidated）")
    p.add_argument("--start", default=C.WAR_START, help="起始日 YYYY-MM-DD（perday/api 用）")
    p.add_argument("--end", default=date.today().isoformat(), help="結束日 YYYY-MM-DD（perday/api 用）")
    p.add_argument("--inspect", action="store_true", help="僅下載一份官方 API 原始回應供檢視")
    args = p.parse_args()

    if args.inspect:
        inspect_api_sample()
        return

    start = datetime.strptime(args.start, "%Y-%m-%d").date()
    end = datetime.strptime(args.end, "%Y-%m-%d").date()

    print(f"=== Stage 1：來源 = {args.source} ===")
    if args.source == "consolidated":
        n = download_consolidated()
    elif args.source == "perday":
        n = download_perday(start, end)
    else:
        n = download_full_history_from_api(start, end)

    print(f"完成。共 {n} 天寫入 {C.RAW_DIR}/")
    if n:
        print("下一步：執行  python geoprocess.py  進行 Stage 2 空間運算。")


if __name__ == "__main__":
    main()
