# 俄烏戰爭網站 — 階段一+二（資料管線 + 空間運算）

依「修正後開發藍圖」實作的後端預先計算（pre-compute）腳本。
把「俄軍每日佔領範圍」整理好、算出面積/佔領率/已奪回，輸出成 CSV 與簡化 GeoJSON，
供之後的 Streamlit 介面（階段三、四）直接讀取，避免使用者拖時間軸時才做龐大運算。

## 檔案結構
```
ukr_war_pipeline/
├── config.py          # 共用設定（路徑、來源網址、投影、總面積常數）
├── fetch_data.py      # 階段一：下載並正規化每日佔領多邊形
├── geoprocess.py      # 階段二：等積面積 + 累積聯集算已奪回 + 匯出
├── requirements.txt
└── data/              # 執行後自動產生
    ├── raw_geojson/           # 階段一輸出：YYYY-MM-DD.geojson（4326，單一 MultiPolygon）
    └── processed/
        ├── timeline_stats.csv      # 階段二輸出：儀表板讀這個
        ├── occupied_geojson/       # 每日佔領圖層（簡化、4326，供 Folium）
        └── recaptured_geojson/     # 每日已奪回圖層（簡化、4326，供 Folium）
```

## 安裝
```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## 執行
```bash
# 階段一：下載資料（預設來源 consolidated）
python fetch_data.py

# 階段二：空間運算 + 匯出
python geoprocess.py
```

## ⚠ 關於資料涵蓋範圍（重要）
實測 cyterat/deepstate-map-data 這個 repo（整合檔與每日檔）目前**只可靠覆蓋約 2025-11 至今**；
更早的歷史圖徵在整合檔裡 `date` 多為 null，每日檔也只保留近期。三種來源取捨：

| `--source` | 涵蓋範圍 | 優點 | 缺點 |
|---|---|---|---|
| `consolidated`（預設） | 約近 7 個月 | 一次下載、乾淨、快 | 無完整歷史 |
| `perday` | 約近 7 個月 | 同上，逐日檔 | 同上 |
| `api` | **完整 2022-02-24 ~ 今** | 唯一有完整歷史 | 需連 deepstatemap.live；原始 GeoJSON 需過濾佔領圖徵 |

要拿完整時間軸，請用官方 API：
```bash
# 先檢視一份官方原始回應，確認佔領圖徵的過濾條件是否需調整
python fetch_data.py --source api --inspect
# 再抓完整歷史
python fetch_data.py --source api --start 2022-02-24
```
官方 API 的 GeoJSON 含多種圖徵（佔領區、推進方向、地名…），`_extract_occupied()` 預設
以「面積最大的面狀圖徵」當佔領區；用 `--inspect` 看過屬性後若有更精準的標記欄位，
可在該函式內改成更嚴格的過濾。

## 兩個正確性原則（對應藍圖的兩個關鍵修正）
1. **面積一律用等積投影 EPSG:6933**，切勿用 EPSG:3857。實測同一天佔領面積：
   等積 ≈ 116,927 km²、3857 ≈ 253,878 km²（高估約 **2.17 倍**）。
2. **「已奪回」用累積聯集，不用單一基準日**：
   `recaptured(D) = (截至 D 的每日佔領聯集) − occupied(D)`。
   這樣不論俄軍推進發生在哪一天都涵蓋得到；某地被奪回後若再被佔，也會自動排除。

## 佔領率分母
預設用國際公認總面積 `603,628 km²`（含克里米亞）。
若想「僅大陸部分」，把 `config.py` 的 `UKRAINE_TOTAL_AREA_KM2` 改成約 `576604`，
或放一個本地國界檔到 `data/boundaries/ukraine.geojson`（Stage 2 會優先採用它計算）。

## 輸出範例（timeline_stats.csv）
```
date,occupied_area_km2,recaptured_area_km2,occupation_pct,occupied_delta_km2,recaptured_delta_km2,occupation_pct_delta
2025-11-28,115729.1,0.0,19.172,,,
...
2026-06-12,116926.8,205.5,19.371,0.9,0.0,0.0
```

## 階段三、四（app.py 已含在內）
```bash
streamlit run app.py
```
功能：時間軸滑桿（拖曳換日期）、側邊欄「被攻佔/已奪回」模式切換、
三張 KPI 卡片（佔領面積/累計奪回/佔領率，附與前一日漲跌）、
Folium 地圖（佔領=紅、奪回=綠）、展開式趨勢圖（佔領率與奪回面積全程曲線）。

效能：`@st.cache_data` 快取 CSV 與圖層、地圖讀的是 Stage 2 簡化過的幾何、
`st_folium(..., returned_objects=[])` 讓地圖平移縮放不觸發整頁 rerun。
介面層完全不做空間運算——拖滑桿只是換讀一個小檔，重繪可在 1~2 秒內完成。
