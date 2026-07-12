"""
下載烏克蘭 + 俄羅斯國界輪廓，供地圖畫一條明顯的國界線。
產生：
  data/boundaries/borders.geojson  （烏克蘭 + 俄羅斯合併，畫線用）

注意：此處用的是低解析度輪廓，只適合畫線，不拿來當佔領率分母
（分母仍用 config.py 的常數，或你自行放置的精確 ukraine.geojson）。

用法：
    python fetch_boundaries.py
只需執行一次（國界不太會變）。
"""
from __future__ import annotations

import json

import requests

import config as C


def main() -> None:
    C.BORDERS_FILE.parent.mkdir(parents=True, exist_ok=True)

    combined = {"type": "FeatureCollection", "features": []}
    for name, url in C.COUNTRY_BORDER_URLS.items():
        print(f"下載 {name} 國界：{url}")
        r = requests.get(url, timeout=C.HTTP_TIMEOUT)
        r.raise_for_status()
        gj = r.json()
        for ft in gj.get("features", []):
            ft.setdefault("properties", {})["country"] = name
            combined["features"].append(ft)

    C.BORDERS_FILE.write_text(json.dumps(combined), encoding="utf-8")
    print(f"已存國界線檔 {C.BORDERS_FILE}（{len(combined['features'])} 個國家輪廓）")


if __name__ == "__main__":
    main()
