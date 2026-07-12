"""
階段三+四：Streamlit 互動介面 + 地圖渲染 (app.py)
====================================================
讀取 Stage 2 的預先計算結果（timeline_stats.csv + 兩個圖層資料夾），
完全不在介面層做空間運算 —— 拖曳時間軸只是「換讀一個小檔」，以達成 1~2 秒重繪目標。

啟動：
    streamlit run app.py

三種顯示模式：被攻佔 / 已奪回 / 兩邊同時。
另可疊上烏克蘭+俄羅斯國界線（先跑過 fetch_boundaries.py 產生 borders.geojson）。

效能與互動設計：
  - @st.cache_data 快取 CSV、每日 GeoJSON、國界檔
  - 圖層用 Stage 2 已簡化過的幾何；面積數字來自原始精度計算
  - 切換日期時保留地圖目前的縮放與位置（不會跳回預設），且不會在背景持續刷新
"""
from __future__ import annotations

import json
from pathlib import Path

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

import config as C

# ─────────────────────────────────────────────────────────────
# 頁面設定（必須是第一個 st.* 呼叫）
# ─────────────────────────────────────────────────────────────
st.set_page_config(page_title="俄烏戰爭領土追蹤", page_icon="🗺️", layout="wide")

DEFAULT_CENTER = [48.3794, 31.1656]  # 烏克蘭地理中心（非基輔）
DEFAULT_ZOOM = 6
MAP_KEY = "warmap"  # st_folium 的固定 key；用它保存縮放/位置狀態

MODE_OCCUPIED = "被攻佔（俄軍佔領中）"
MODE_RECAPTURED = "已奪回（烏軍收復）"
MODE_BOTH = "兩邊同時"

STYLE_OCCUPIED = {"fillColor": "#c0392b", "color": "#8e2418", "weight": 1, "fillOpacity": 0.45}
STYLE_RECAPTURED = {"fillColor": "#27ae60", "color": "#1d8348", "weight": 1, "fillOpacity": 0.55}
STYLE_BORDER = {"fillOpacity": 0, "color": "#1a1a1a", "weight": 2.2, "opacity": 0.9}


# ─────────────────────────────────────────────────────────────
# 資料載入（全部加快取）
# ─────────────────────────────────────────────────────────────
@st.cache_data(show_spinner=False)
def load_stats() -> pd.DataFrame:
    df = pd.read_csv(C.STATS_CSV)
    df["date"] = df["date"].astype(str)
    return df


@st.cache_data(show_spinner=False)
def load_layer(kind: str, date_str: str) -> dict | None:
    """kind: 'occupied' 或 'recaptured'。檔案不存在或為空回傳 None。"""
    folder = C.OCCUPIED_DIR if kind == "occupied" else C.RECAPTURED_DIR
    path = Path(folder) / f"{date_str}.geojson"
    if not path.exists():
        return None
    gj = json.loads(path.read_text(encoding="utf-8"))
    return gj if gj.get("features") else None


@st.cache_data(show_spinner=False)
def load_borders() -> dict | None:
    if not C.BORDERS_FILE.exists():
        return None
    gj = json.loads(C.BORDERS_FILE.read_text(encoding="utf-8"))
    return gj if gj.get("features") else None


# ─────────────────────────────────────────────────────────────
# 地圖建構
# ─────────────────────────────────────────────────────────────
def build_map(mode: str, date_str: str, center: list, zoom: int, show_border: bool) -> folium.Map:
    m = folium.Map(location=center, zoom_start=zoom,
                   tiles="CartoDB positron", prefer_canvas=True)

    draw_occ = mode in (MODE_OCCUPIED, MODE_BOTH)
    draw_rec = mode in (MODE_RECAPTURED, MODE_BOTH)

    # 先畫填色面
    if draw_occ:
        occ = load_layer("occupied", date_str)
        if occ:
            folium.GeoJson(occ, name="俄軍佔領區",
                           style_function=lambda _f: STYLE_OCCUPIED).add_to(m)
    if draw_rec:
        rec = load_layer("recaptured", date_str)
        if rec:
            folium.GeoJson(rec, name="烏軍已奪回區",
                           style_function=lambda _f: STYLE_RECAPTURED).add_to(m)

    # 國界線最後畫，疊在填色上方，線條清晰
    if show_border:
        borders = load_borders()
        if borders:
            folium.GeoJson(borders, name="國界（烏/俄）",
                           style_function=lambda _f: STYLE_BORDER).add_to(m)
    return m


def current_view() -> tuple[list, int]:
    """從 st_folium 上一輪保存的狀態取出目前的縮放/位置；首次使用回傳預設值。
    這是『切換日期時不跳回預設』的關鍵：用使用者目前的視野重建地圖。"""
    state = st.session_state.get(MAP_KEY)
    if isinstance(state, dict):
        c = state.get("center")
        z = state.get("zoom")
        if c and z is not None:
            return [c["lat"], c["lng"]], z
    return list(DEFAULT_CENTER), DEFAULT_ZOOM


def fmt_delta(v) -> str | None:
    return None if pd.isna(v) else f"{v:+,.1f} km²"


# ─────────────────────────────────────────────────────────────
# 介面
# ─────────────────────────────────────────────────────────────
def main() -> None:
    if not C.STATS_CSV.exists():
        st.error(
            "找不到 `data/processed/timeline_stats.csv`。\n\n"
            "請先依序執行：\n```\npython fetch_data.py\npython geoprocess.py\n```"
        )
        st.stop()

    df = load_stats()
    dates: list[str] = df["date"].tolist()
    has_border = load_borders() is not None

    # ── 側邊欄 ───────────────────────────────────────────────
    with st.sidebar:
        st.title("🗺️ 控制面板")
        mode = st.radio("顯示模式", [MODE_OCCUPIED, MODE_RECAPTURED, MODE_BOTH], index=0)
        if has_border:
            show_border = st.checkbox("顯示國界線（烏/俄）", value=True)
        else:
            show_border = False
            st.caption("（想加國界線，先執行 `python fetch_boundaries.py`）")
        st.divider()
        st.caption(
            f"資料範圍：{dates[0]} ～ {dates[-1]}（共 {len(dates)} 天）\n\n"
            "資料來源：DeepStateMap（社群開源戰況圖）\n\n"
            f"佔領率分母：{C.UKRAINE_TOTAL_AREA_KM2:,.0f} km²（國際公認全境，含克里米亞）\n\n"
            "「已奪回」= 截至當日的歷史最大佔領聯集 − 當日佔領範圍"
        )

    # ── 時間軸 ───────────────────────────────────────────────
    st.title("俄烏戰爭領土變化追蹤")
    date_str = st.select_slider("📅 時間軸", options=dates, value=dates[-1])
    row = df.loc[df["date"] == date_str].iloc[0]

    # ── KPI 卡片（三張，任何模式都顯示，方便兩邊對比）────────
    c1, c2, c3 = st.columns(3)
    c1.metric("俄軍總佔領面積", f"{row['occupied_area_km2']:,.0f} km²",
              delta=fmt_delta(row["occupied_delta_km2"]), delta_color="inverse")
    c2.metric("累計奪回面積", f"{row['recaptured_area_km2']:,.0f} km²",
              delta=fmt_delta(row["recaptured_delta_km2"]), delta_color="normal")
    pct_delta = row["occupation_pct_delta"]
    c3.metric("全國領土被佔領比例", f"{row['occupation_pct']:.2f} %",
              delta=None if pd.isna(pct_delta) else f"{pct_delta:+.3f} pp",
              delta_color="inverse")

    # ── 地圖（用目前視野重建，保留縮放/位置）─────────────────
    center, zoom = current_view()
    st_folium(
        build_map(mode, date_str, center, zoom, show_border),
        width=None, height=620,
        returned_objects=["center", "zoom"],  # 僅回傳視野，事件式 rerun，不會持續刷新
        key=MAP_KEY,
    )

    # ── 趨勢圖 ───────────────────────────────────────────────
    with st.expander("📈 攻佔率與奪回面積趨勢（整段時間軸）", expanded=False):
        t1, t2 = st.columns(2)
        with t1:
            st.caption("佔領率 (%)")
            st.line_chart(df.set_index("date")["occupation_pct"], height=240)
        with t2:
            st.caption("累計奪回面積 (km²)")
            st.line_chart(df.set_index("date")["recaptured_area_km2"], height=240)


if __name__ == "__main__":
    main()
