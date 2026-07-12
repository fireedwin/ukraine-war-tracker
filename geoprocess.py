"""
階段二：空間幾何處理與面積預算 (Geoprocessing)
===============================================
讀 data/raw_geojson/*.geojson（Stage 1 產物），輸出：
  1) data/processed/timeline_stats.csv         ← 儀表板讀這個
  2) data/processed/occupied_geojson/<date>.geojson   ← 每日佔領圖層（簡化、4326，供 Folium）
  3) data/processed/recaptured_geojson/<date>.geojson ← 每日已奪回圖層（簡化、4326，供 Folium）

兩個關鍵正確性原則（對應修正後藍圖）：
  ① 面積一律用【等積投影 EPSG:6933】計算，切勿用 EPSG:3857（偽墨卡托會把面積高估約 2 倍）。
  ② 「已奪回」用【累積聯集】而非單一基準日：
        running_union(D) = 截至 D 為止所有每日佔領多邊形的聯集（= 截至 D 的歷史最大佔領範圍）
        recaptured(D)    = running_union(D) − occupied(D)
     這樣不論俄軍推進發生在哪一天都能正確涵蓋；且若某地被奪回後又被再佔，
     因為 occupied(D) 會再次包含它，differece 後自動排除，語意正確。
"""
from __future__ import annotations

import glob
import os

import geopandas as gpd
import pandas as pd
from shapely import make_valid
from shapely.geometry import mapping
from shapely.ops import unary_union

import config as C


# ─────────────────────────────────────────────────────────────
# 工具
# ─────────────────────────────────────────────────────────────
def _area_km2(geom) -> float:
    """把 4326 幾何投影到等積 CRS，回傳平方公里。空幾何回傳 0。"""
    if geom is None or geom.is_empty:
        return 0.0
    s = gpd.GeoSeries([geom], crs=C.GEO_CRS).to_crs(C.EQUAL_AREA_CRS)
    return float(s.area.iloc[0] / 1e6)


def _load_daily(path: str):
    """讀單日檔，修正無效幾何後合併成單一 geometry（4326）。"""
    g = gpd.read_file(path)
    if g.crs is None:
        g.set_crs(C.GEO_CRS, inplace=True)
    elif g.crs.to_epsg() != 4326:
        g = g.to_crs(C.GEO_CRS)
    fixed = g.geometry.apply(make_valid)
    return unary_union(fixed.values)


def _write_display_geojson(geom, date_str: str, out_dir):
    """把幾何簡化後寫成 4326 的 GeoJSON（給 Folium 顯示用）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    if geom is None or geom.is_empty:
        fc = {"type": "FeatureCollection", "features": []}
    else:
        simp = geom.simplify(C.SIMPLIFY_TOLERANCE_DEG, preserve_topology=True)
        fc = {
            "type": "FeatureCollection",
            "features": [{"type": "Feature", "properties": {"date": date_str},
                          "geometry": mapping(simp)}],
        }
    import json
    (out_dir / f"{date_str}.geojson").write_text(json.dumps(fc), encoding="utf-8")


def _total_area_km2() -> float:
    """總面積分母：優先用本地國界檔，否則用設定檔常數。"""
    if C.BOUNDARY_FILE.exists():
        b = gpd.read_file(C.BOUNDARY_FILE)
        if b.crs is None:
            b.set_crs(C.GEO_CRS, inplace=True)
        geom = unary_union(b.geometry.apply(make_valid).values)
        area = _area_km2(geom)
        print(f"分母採用本地國界檔 {C.BOUNDARY_FILE.name}：{area:,.0f} km²")
        return area
    print(f"分母採用設定常數 UKRAINE_TOTAL_AREA_KM2：{C.UKRAINE_TOTAL_AREA_KM2:,.0f} km²")
    return C.UKRAINE_TOTAL_AREA_KM2


# ─────────────────────────────────────────────────────────────
# 主流程
# ─────────────────────────────────────────────────────────────
def run() -> None:
    files = sorted(glob.glob(str(C.RAW_DIR / "*.geojson")))
    if not files:
        raise SystemExit(f"找不到任何輸入：{C.RAW_DIR}/*.geojson（請先跑 Stage 1）")

    total_area = _total_area_km2()
    print(f"=== Stage 2：處理 {len(files)} 天 ===")

    C.OCCUPIED_DIR.mkdir(parents=True, exist_ok=True)
    C.RECAPTURED_DIR.mkdir(parents=True, exist_ok=True)

    running_union = None   # 截至目前日期的歷史最大佔領範圍
    rows = []

    for i, fp in enumerate(files, 1):
        date_str = os.path.basename(fp)[:-len(".geojson")]
        occupied = _load_daily(fp)

        # ① 累積聯集（歷史最大佔領範圍，截至本日）
        running_union = occupied if running_union is None else unary_union([running_union, occupied])

        # ② 已奪回 = 累積最大 − 當前佔領
        recaptured = running_union.difference(occupied)

        occ_km2 = _area_km2(occupied)
        rec_km2 = _area_km2(recaptured)

        rows.append({
            "date": date_str,
            "occupied_area_km2": round(occ_km2, 1),
            "recaptured_area_km2": round(rec_km2, 1),
            "occupation_pct": round(100.0 * occ_km2 / total_area, 3),
        })

        # 顯示用圖層（簡化）
        _write_display_geojson(occupied, date_str, C.OCCUPIED_DIR)
        _write_display_geojson(recaptured, date_str, C.RECAPTURED_DIR)

        if i % 30 == 0 or i == len(files):
            print(f"  ...{i}/{len(files)}  ({date_str}: 佔領 {occ_km2:,.0f} km² / 奪回 {rec_km2:,.0f} km²)")

    # 統計表 + 與前一日相比的漲跌（儀表板的趨勢箭頭用）
    df = pd.DataFrame(rows)
    df["occupied_delta_km2"] = df["occupied_area_km2"].diff().round(1)
    df["recaptured_delta_km2"] = df["recaptured_area_km2"].diff().round(1)
    df["occupation_pct_delta"] = df["occupation_pct"].diff().round(3)

    C.PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(C.STATS_CSV, index=False, encoding="utf-8-sig")  # utf-8-sig 讓 Excel 正常顯示

    print("\n完成。輸出：")
    print(f"  統計表    : {C.STATS_CSV}")
    print(f"  佔領圖層  : {C.OCCUPIED_DIR}/  ({len(files)} 檔)")
    print(f"  已奪回圖層: {C.RECAPTURED_DIR}/  ({len(files)} 檔)")
    last = df.iloc[-1]
    print(f"\n最新一日 {last['date']}："
          f"佔領 {last['occupied_area_km2']:,.0f} km²、"
          f"累計奪回 {last['recaptured_area_km2']:,.0f} km²、"
          f"佔領率 {last['occupation_pct']}%")


if __name__ == "__main__":
    run()
