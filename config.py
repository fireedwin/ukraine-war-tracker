"""
共用設定檔（Stage 1 與 Stage 2 都會 import 這個檔）。
集中管理路徑、資料來源網址、投影系統與面積常數，方便日後調整。
"""
from pathlib import Path

# ─────────────────────────────────────────────────────────────
# 路徑
# ─────────────────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"

# Stage 1 輸出：每日「俄軍佔領多邊形」，EPSG:4326，檔名為 YYYY-MM-DD.geojson
RAW_DIR = DATA / "raw_geojson"

# Stage 2 輸出
PROCESSED_DIR = DATA / "processed"
OCCUPIED_DIR = PROCESSED_DIR / "occupied_geojson"      # 每日佔領圖層（簡化、供 Folium 顯示）
RECAPTURED_DIR = PROCESSED_DIR / "recaptured_geojson"  # 每日已奪回圖層（簡化、供 Folium 顯示）
STATS_CSV = PROCESSED_DIR / "timeline_stats.csv"       # 時間軸統計表（儀表板讀這個）

# 選用：本地烏克蘭國界靜態檔。若存在，Stage 2 會用它算總面積分母；
# 不存在則退回用下方常數。可由 fetch_boundaries.py 自動下載產生。
BOUNDARY_FILE = DATA / "boundaries" / "ukraine.geojson"

# 國界線檔（烏克蘭 + 俄羅斯，僅供地圖畫一條明顯邊界線用），由 fetch_boundaries.py 產生
BORDERS_FILE = DATA / "boundaries" / "borders.geojson"

# 國界資料來源（低解析度國界輪廓，畫線足夠）
COUNTRY_BORDER_URLS = {
    "Ukraine": "https://raw.githubusercontent.com/johan/world.geo.json/master/countries/UKR.geo.json",
    "Russia": "https://raw.githubusercontent.com/johan/world.geo.json/master/countries/RUS.geo.json",
}

# ─────────────────────────────────────────────────────────────
# 資料來源
# ─────────────────────────────────────────────────────────────
# (A) cyterat 整合壓縮檔：乾淨的「佔領 MultiPolygon」，但只有近期資料帶日期
CONSOLIDATED_GZ_URL = (
    "https://raw.githubusercontent.com/cyterat/deepstate-map-data/main/"
    "deepstate-map-data.geojson.gz"
)
# (B) cyterat 每日獨立檔（日期在檔名；同樣只覆蓋近期）
PERDAY_URL_TMPL = (
    "https://raw.githubusercontent.com/cyterat/deepstate-map-data/main/"
    "data/deepstatemap_data_{ymd}.geojson"  # ymd = YYYYMMDD
)
# (C) 官方 DeepStateMap API：完整歷史（2022-02-24 ~ 今），但需自行過濾佔領圖徵
DSM_API_HISTORY = "https://deepstatemap.live/api/history"
DSM_API_GEOJSON = "https://deepstatemap.live/api/history/{snapshot_id}/geojson"

# 戰爭全面入侵起始日（官方 API 抓歷史時的預設起點）
WAR_START = "2022-02-24"

# ─────────────────────────────────────────────────────────────
# 投影與面積
# ─────────────────────────────────────────────────────────────
GEO_CRS = "EPSG:4326"          # 經緯度；topology 運算與 Folium 顯示用
EQUAL_AREA_CRS = "EPSG:6933"   # 全球等積投影；面積計算【務必用等積，切勿用 3857】

# 烏克蘭國際公認總面積（含克里米亞）km²。
# 若要「僅大陸部分」(排除 2014 年起被佔的克里米亞)，改成約 576604。
UKRAINE_TOTAL_AREA_KM2 = 603628.0

# 顯示用幾何簡化容差（單位：度。約 0.005° ≈ 500 公尺）。
# 注意：簡化只用於「顯示」，面積計算一律用原始精度幾何。
SIMPLIFY_TOLERANCE_DEG = 0.005

# 下載逾時 / 重試
HTTP_TIMEOUT = 60
HTTP_RETRIES = 3
