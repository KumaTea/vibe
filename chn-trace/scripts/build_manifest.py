# /// script
# requires-python = ">=3.10"
# dependencies = ["shapely>=2.0"]
# ///
"""Build cleaned, topology-resolved WGS-84 street & city geometry assets for chn-trace.

Outputs (written to web/, gitignored in vibe and deployed to static site):
  1. web/manifest.json         - Geometry-free lookup index (stem-collision guard + OSM upgrades)
  2. web/corners-hd.txt        - Streaming NDJSON (~11m Ultra-HD, ~525 KB gzip) sorted major-cities-first
                                 for progressive render-as-it-downloads with zero runtime 3rd-party requests
  3. web/corners-lossless.txt  - Streaming NDJSON (~1m lossless original vertices, ~1.2 MB gzip),
                                 opt-in via Settings toggle (not fetched by default)
  4. web/cities.json           - Simplified WGS-84 polygons for all lit cities (~52 KB gzip)

Coordinate systems verified against OpenFreeMap / OSM WGS-84:
  - rooma1989/china_geo_data : WGS-84
  - OSM Overpass relations   : WGS-84
  - Aliyun DataV GeoAtlas    : GCJ-02 (rectified to WGS-84 via 5-step iterative inverse)
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_CSV = ROOT / "data" / "角落明细.csv"
EXCLUDES_TXT = ROOT / "excludes.txt"
OUT_MANIFEST = ROOT / "web" / "manifest.json"
OUT_HD = ROOT / "web" / "corners-hd.txt"
OUT_LOSSLESS = ROOT / "web" / "corners-lossless.txt"
OUT_CITIES = ROOT / "web" / "cities.json"

REPO_TREE_URL = (
    "https://api.github.com/repos/rooma1989/china_geo_data/git/trees/main?recursive=1"
)
REPO_BASE = "https://cdn.jsdelivr.net/gh/rooma1989/china_geo_data@main/"
REPO_FALLBACK = "https://raw.githubusercontent.com/rooma1989/china_geo_data/main/"
HK_URL = "https://geo.datav.aliyun.com/areas_v3/bound/810000_full.json"
DATAV_BOUND_TMPL = "https://geo.datav.aliyun.com/areas_v3/bound/{adcode}.json"
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

QUANT_SCALE = 2000  # 0.0005 deg (~50m) quantization for city polygons
HD_QUANT_SCALE = 10000  # 0.0001 deg (~11m) quantization for default streaming HD archive
LOSSLESS_QUANT_SCALE = 100000  # 0.00001 deg (~1.1m) lossless delta quantization

MAJOR_CITY_ORDER = [
    "北京市", "上海市", "广州市", "深圳市", "香港特别行政区",
    "汕头市", "杭州市", "成都市", "漳州市", "天津市", "武汉市", "厦门市",
]

# Historical county names in rooma1989/china_geo_data -> current county names
COUNTY_ALIAS: dict[tuple[str, str, str], list[str]] = {
    ("广东省", "深圳市", "龙华区"): ["宝安区"],
    ("广东省", "深圳市", "光明区"): ["宝安区"],
    ("广东省", "深圳市", "坪山区"): ["龙岗区"],
    ("福建省", "漳州市", "龙海区"): ["龙海市"],
    ("浙江省", "杭州市", "钱塘区"): ["江干区", "萧山区"],
    ("浙江省", "杭州市", "临平区"): ["余杭区"],
    ("河北省", "石家庄市", "藁城区"): ["藁城市"],
    ("河北省", "石家庄市", "鹿泉区"): ["鹿泉市"],
    ("河北省", "邯郸市", "永年区"): ["永年县"],
    ("河北省", "邢台市", "襄都区"): ["桥东区", "邢台县"],
    ("河北省", "邢台市", "任泽区"): ["任县"],
    ("河北省", "保定市", "莲池区"): ["北市区", "南市区"],
    ("河北省", "保定市", "清苑区"): ["清苑县"],
    ("河北省", "保定市", "徐水区"): ["徐水县"],
    ("河南省", "许昌市", "建安区"): ["许昌县"],
    ("湖南省", "株洲市", "渌口区"): ["株洲县"],
    ("四川省", "成都市", "双流区"): ["双流县"],
    ("四川省", "成都市", "郫都区"): ["郫县"],
    ("山东省", "菏泽市", "定陶区"): ["定陶县"],
    ("江西省", "南昌市", "新建区"): ["新建县"],
    ("江西省", "南昌市", "红谷滩区"): ["东湖区", "新建县"],
    ("江西省", "九江市", "濂溪区"): ["庐山区"],
    ("江西省", "九江市", "柴桑区"): ["九江县"],
}

# Verified naming variants in rooma1989/china_geo_data (same physical street)
STREET_ALIAS: dict[str, str] = {
    "00-065": "北京市/北京市/丰台区/geo_宛平城镇.json",
    "14-010": "安徽省/阜阳市/颍州区/geo_阜阳开发区京九街道.json",
    "19-012": "河北省/衡水市/桃城区/geo_中华街道.json",
    "19-018": "河北省/衡水市/深州市/geo_太古庄乡.json",
    "20-005": "湖南省/衡阳市/耒阳市/geo_太和圩乡.json",
    "20-006": "湖南省/衡阳市/衡南县/geo_向阳镇.json",
    "22-010": "山东省/菏泽市/曹县/geo_曹县仵楼乡.json",
    "22-012": "山东省/菏泽市/曹县/geo_曹县大集乡.json",
    "24-001": "广东省/惠州市/惠阳区/geo_大亚湾西区街道.json",
    "29-005": "江西省/九江市/九江县/geo_沙河街镇.json",
    "34-008": "江西省/南昌市/新建县/geo_九龙湖管理处.json",
    "47-018": "湖北省/武汉市/江岸区/geo_谌家矶街街道.json",
    "52-006": "湖北省/孝感市/大悟县/geo_三里镇.json",
    "54-006": "河南省/新乡市/红旗区/geo_开发区关堤乡.json",
    "55-003": "河南省/信阳市/淮滨县/geo_淮滨县台头乡.json",
    "58-015": "湖南省/岳阳市/云溪区/geo_云溪镇.json",
}

# Verified city centers (lat, lon) for strict geographic validation of OSM relations
CITY_CENTER: dict[str, tuple[float, float]] = {
    "北京市": (39.90, 116.40), "上海市": (31.23, 121.47), "广州市": (23.13, 113.26),
    "深圳市": (22.54, 114.06), "安阳市": (36.10, 114.39), "保定市": (38.87, 115.46),
    "亳州市": (33.84, 115.78), "沧州市": (38.30, 116.84), "长沙市": (28.23, 112.94),
    "潮州市": (23.66, 116.62), "成都市": (30.57, 104.07), "郴州市": (25.77, 113.01),
    "东莞市": (23.02, 113.75), "佛山市": (23.02, 113.12), "阜阳市": (32.89, 115.81),
    "抚州市": (27.95, 116.36), "邯郸市": (36.63, 114.49), "杭州市": (30.27, 120.15),
    "鹤壁市": (35.75, 114.30), "衡水市": (37.74, 115.67), "衡阳市": (26.89, 112.57),
    "河源市": (23.74, 114.70), "菏泽市": (35.23, 115.48), "黄冈市": (30.45, 114.87),
    "惠州市": (23.11, 114.42), "湖州市": (30.89, 120.09), "嘉兴市": (30.75, 120.76),
    "揭阳市": (23.55, 116.37), "济宁市": (35.41, 116.59), "九江市": (29.71, 115.99),
    "廊坊市": (39.54, 116.70), "聊城市": (36.46, 115.99), "龙岩市": (25.08, 117.02),
    "梅州市": (24.29, 116.12), "南昌市": (28.68, 115.86), "濮阳市": (35.76, 115.03),
    "清远市": (23.68, 113.06), "三明市": (26.26, 117.64), "商丘市": (34.41, 115.65),
    "汕头市": (23.35, 116.68), "汕尾市": (22.79, 115.38), "韶关市": (24.81, 113.60),
    "绍兴市": (30.00, 120.58), "石家庄市": (38.04, 114.51), "苏州市": (31.30, 120.59),
    "漯河市": (33.58, 114.02), "天津市": (39.08, 117.20), "武汉市": (30.59, 114.31),
    "厦门市": (24.48, 118.09), "香港特别行政区": (22.32, 114.17), "湘潭市": (27.83, 112.94),
    "咸宁市": (29.84, 114.32), "孝感市": (30.92, 113.92), "邢台市": (37.07, 114.50),
    "新乡市": (35.30, 113.93), "信阳市": (32.15, 114.09), "许昌市": (34.04, 113.85),
    "宜春市": (27.81, 114.42), "岳阳市": (29.36, 113.13), "漳州市": (24.51, 117.65),
    "郑州市": (34.75, 113.62), "驻马店市": (33.01, 114.02), "株洲市": (27.83, 113.13),
}

# --- GCJ-02 <-> WGS-84 exact iterative transform (<1mm accuracy) ---
_PI = math.pi
_A = 6378245.0
_EE = 0.00669342162296594323


def _transform_lat(x: float, y: float) -> float:
    ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * _PI) + 20.0 * math.sin(2.0 * x * _PI)) * 2.0 / 3.0
    ret += (20.0 * math.sin(y * _PI) + 40.0 * math.sin(y / 3.0 * _PI)) * 2.0 / 3.0
    ret += (160.0 * math.sin(y / 12.0 * _PI) + 320.0 * math.sin(y * _PI / 30.0)) * 2.0 / 3.0
    return ret


def _transform_lon(x: float, y: float) -> float:
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * _PI) + 20.0 * math.sin(2.0 * x * _PI)) * 2.0 / 3.0
    ret += (20.0 * math.sin(x * _PI) + 40.0 * math.sin(x / 3.0 * _PI)) * 2.0 / 3.0
    ret += (150.0 * math.sin(x / 12.0 * _PI) + 300.0 * math.sin(x / 30.0 * _PI)) * 2.0 / 3.0
    return ret


def wgs84_to_gcj02(lon: float, lat: float) -> tuple[float, float]:
    if not (72.004 <= lon <= 137.8347 and 0.8293 <= lat <= 55.8271):
        return lon, lat
    dlat = _transform_lat(lon - 105.0, lat - 35.0)
    dlon = _transform_lon(lon - 105.0, lat - 35.0)
    radlat = lat / 180.0 * _PI
    magic = math.sin(radlat)
    magic = 1.0 - _EE * magic * magic
    sqrtmagic = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((_A * (1.0 - _EE)) / (magic * sqrtmagic) * _PI)
    dlon = (dlon * 180.0) / (_A / sqrtmagic * math.cos(radlat) * _PI)
    return lon + dlon, lat + dlat


def gcj02_to_wgs84(lon: float, lat: float) -> tuple[float, float]:
    if not (72.004 <= lon <= 137.8347 and 0.8293 <= lat <= 55.8271):
        return lon, lat
    wlon, wlat = lon, lat
    for _ in range(5):
        glon, glat = wgs84_to_gcj02(wlon, wlat)
        wlon += lon - glon
        wlat += lat - glat
    return wlon, wlat


def convert_geom_gcj02_to_wgs84(geom: dict) -> dict:
    def walk(c):
        if isinstance(c[0], (int, float)):
            wlon, wlat = gcj02_to_wgs84(c[0], c[1])
            return [wlon, wlat]
        return [walk(x) for x in c]

    return {"type": geom["type"], "coordinates": walk(geom["coordinates"])}


# --- Geometry simplification & delta-quantized encoding ---
def _perp_dist_sq(pt: list[float], a: list[float], b: list[float]) -> float:
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    if dx == 0.0 and dy == 0.0:
        return (pt[0] - a[0]) ** 2 + (pt[1] - a[1]) ** 2
    t = ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    px = a[0] + t * dx
    py = a[1] + t * dy
    return (pt[0] - px) ** 2 + (pt[1] - py) ** 2


def simplify_rdp(pts: list[list[float]], tol: float) -> list[list[float]]:
    if len(pts) <= 4 or tol <= 0:
        return pts
    tol_sq = tol * tol
    keep = [False] * len(pts)
    keep[0] = True
    keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i0, i1 = stack.pop()
        if i1 - i0 <= 1:
            continue
        a, b = pts[i0], pts[i1]
        max_d = -1.0
        idx = -1
        for k in range(i0 + 1, i1):
            d = _perp_dist_sq(pts[k], a, b)
            if d > max_d:
                max_d = d
                idx = k
        if max_d > tol_sq and idx != -1:
            keep[idx] = True
            stack.append((i0, idx))
            stack.append((idx, i1))
    return [p for p, f in zip(pts, keep) if f]


def ring_area(ring: list[list[float]]) -> float:
    area = 0.0
    n = len(ring)
    for i in range(n - 1):
        area += ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1]
    return abs(area) * 0.5


def encode_ring(ring: list[list[float]], tol: float, scale: int = QUANT_SCALE) -> list[int] | None:
    if len(ring) < 4:
        return None
    # Simplify closed ring by splitting at farthest point from start (list() handles shapely tuples)
    ring_pts = list(ring)
    open_pts = (
        ring_pts[:-1]
        if (ring_pts[0][0] == ring_pts[-1][0] and ring_pts[0][1] == ring_pts[-1][1])
        else ring_pts
    )
    if len(open_pts) < 3:
        return None
    if tol <= 0:
        simp = open_pts
    else:
        xs = [p[0] for p in open_pts]
        ys = [p[1] for p in open_pts]
        diag = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
        eff_tol = min(tol, max(0.00025, diag * 0.028))

        # Split ring at point farthest from open_pts[0] to keep closure crisp
        p0 = open_pts[0]
        far_idx = max(range(1, len(open_pts)), key=lambda i: (open_pts[i][0] - p0[0]) ** 2 + (open_pts[i][1] - p0[1]) ** 2)
        seg1 = simplify_rdp(open_pts[: far_idx + 1], eff_tol)
        seg2 = simplify_rdp(open_pts[far_idx:] + [p0], eff_tol)
        simp = seg1[:-1] + seg2[:-1]
        if len(simp) < 3:
            simp = open_pts[:3]

    # Quantize & deduplicate consecutive identical quantized vertices
    qpts: list[tuple[int, int]] = []
    for lon, lat in simp:
        qx = round(lon * scale)
        qy = round(lat * scale)
        if not qpts or qpts[-1] != (qx, qy):
            qpts.append((qx, qy))
    if len(qpts) > 1 and qpts[0] == qpts[-1]:
        qpts.pop()
    if len(qpts) < 3:
        return None

    # Delta-encode flat array: [x0, y0, dx1, dy1, ...]
    out = [qpts[0][0], qpts[0][1]]
    px, py = qpts[0]
    for qx, qy in qpts[1:]:
        out.append(qx - px)
        out.append(qy - py)
        px, py = qx, qy
    return out


def encode_geom_lite(
    geom: dict,
    tol: float = 0.0018,
    min_rel_area: float = 0.025,
    max_polys: int = 8,
    keep_holes: bool = True,
    scale: int = QUANT_SCALE,
    min_hole_rel_area: float = 0.005,
) -> list[list[list[int]]] | None:
    if not geom or geom.get("type") not in ("Polygon", "MultiPolygon"):
        return None
    raw_polys = (
        [geom["coordinates"]]
        if geom["type"] == "Polygon"
        else geom["coordinates"]
    )
    scored = []
    for poly in raw_polys:
        if not poly or not poly[0]:
            continue
        a = ring_area(poly[0])
        scored.append((a, poly))
    if not scored:
        return None
    scored.sort(key=lambda x: -x[0])
    max_a = scored[0][0]

    encoded_polys: list[list[list[int]]] = []
    for idx, (a, poly) in enumerate(scored):
        if idx > 0 and (idx >= max_polys or (max_a > 0 and a < max_a * min_rel_area)):
            continue
        outer = encode_ring(poly[0], tol, scale=scale)
        if not outer:
            continue
        rings = [outer]
        if keep_holes and len(poly) > 1:
            for hole in poly[1:]:
                if max_a > 0 and ring_area(hole) >= max_a * min_hole_rel_area:
                    eh = encode_ring(hole, tol, scale=scale)
                    if eh:
                        rings.append(eh)
        encoded_polys.append(rings)
    return encoded_polys or None


def stem(name: str) -> str:
    return re.sub(
        r"(街道办事处|办事处|地区办事处|回族镇|回族乡|民族乡|满族乡|街道|地区|镇|乡|街|苏木)$",
        "",
        name,
    )


def fetch_json(url: str, data: bytes | None = None, timeout: int = 45) -> dict | list:
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "User-Agent": "chn-trace-manifest-builder/2.0",
            "Accept": "*/*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def encode_url_path(rel_path: str) -> str:
    return "/".join(urllib.parse.quote(seg, safe="") for seg in rel_path.split("/"))


def fetch_repo_json(rel_path: str) -> dict | list | None:
    enc = encode_url_path(rel_path)
    for base in (REPO_BASE, REPO_FALLBACK):
        try:
            return fetch_json(base + enc, timeout=30)
        except Exception:
            continue
    return None


def assemble_osm_relation(rel: dict) -> dict | None:
    ways = [
        m
        for m in rel.get("members", [])
        if m.get("type") == "way"
        and m.get("role", "") in ("outer", "")
        and isinstance(m.get("geometry"), list)
        and len(m["geometry"]) >= 2
    ]
    if not ways:
        return None
    segments = [[[pt["lon"], pt["lat"]] for pt in w["geometry"]] for w in ways]
    rings = []

    def key_of(pt):
        return f"{pt[0]:.6f},{pt[1]:.6f}"

    while segments:
        ring = list(segments.pop(0))
        changed = True
        while changed:
            changed = False
            start_k = key_of(ring[0])
            end_k = key_of(ring[-1])
            if start_k == end_k and len(ring) >= 4:
                break
            for i, seg in enumerate(segments):
                s0, s1 = key_of(seg[0]), key_of(seg[-1])
                if s0 == end_k:
                    ring.extend(seg[1:])
                    segments.pop(i)
                    changed = True
                    break
                if s1 == end_k:
                    ring.extend(reversed(seg[:-1]))
                    segments.pop(i)
                    changed = True
                    break
                if s1 == start_k:
                    ring = seg[:-1] + ring
                    segments.pop(i)
                    changed = True
                    break
                if s0 == start_k:
                    ring = list(reversed(seg[1:])) + ring
                    segments.pop(i)
                    changed = True
                    break
        if len(ring) >= 3:
            if key_of(ring[0]) != key_of(ring[-1]):
                ring.append(ring[0])
            if len(ring) >= 4:
                rings.append(ring)
    if not rings:
        return None
    if len(rings) == 1:
        return {"type": "Polygon", "coordinates": [rings[0]]}
    return {"type": "MultiPolygon", "coordinates": [[r] for r in rings]}


def query_osm_relations(unmatched_rows: list[dict]) -> dict[str, int]:
    """Query Overpass in one batched request with strict city-proximity & NBS code checks."""
    if not unmatched_rows:
        return {}
    names = sorted({r["高德角落"] for r in unmatched_rows})
    regex = "^(" + "|".join(re.escape(n) for n in names) + ")$"
    ql = (
        '[out:json][timeout:60];'
        'area["ISO3166-1"="CN"]->.cn;'
        f'relation["boundary"="administrative"]["name"~"{regex}"](area.cn);'
        'out tags center;'
    )
    payload = urllib.parse.urlencode({"data": ql}).encode("utf-8")
    res = None
    for endpoint in OVERPASS_URLS:
        try:
            res = fetch_json(endpoint, data=payload, timeout=70)
            break
        except Exception as exc:
            print(f"Overpass {endpoint} failed: {exc}", file=sys.stderr)
    if not res:
        return {}

    by_name: dict[str, list[dict]] = defaultdict(list)
    for el in res.get("elements", []):
        nm = el.get("tags", {}).get("name")
        if nm and "center" in el:
            by_name[nm].append(el)

    matched: dict[str, int] = {}
    for r in unmatched_rows:
        cands = by_name.get(r["高德角落"], [])
        if not cands:
            continue
        city_pos = CITY_CENTER.get(r["高德城市"])
        adcode = r["区划码"]
        valid: list[tuple[float, dict]] = []
        for c in cands:
            tags = c.get("tags", {})
            nbs = str(tags.get("ref:admin:CN:nbs", ""))
            if len(nbs) >= 4 and len(adcode) >= 4 and nbs[:4] != adcode[:4]:
                continue
            lat = float(c["center"]["lat"])
            lon = float(c["center"]["lon"])
            if city_pos:
                dist = ((lat - city_pos[0]) ** 2 + (lon - city_pos[1]) ** 2) ** 0.5
                if dist > 0.9:
                    continue
                valid.append((dist, c))
        if len(valid) == 1:
            matched[r["编号"]] = int(valid[0][1]["id"])
        elif len(valid) > 1:
            exact_nbs = [
                c
                for _, c in valid
                if len(adcode) == 6
                and str(c.get("tags", {}).get("ref:admin:CN:nbs", "")).startswith(adcode)
            ]
            if len(exact_nbs) == 1:
                matched[r["编号"]] = int(exact_nbs[0]["id"])
    return matched


def fetch_osm_geometries(rel_ids: list[int]) -> dict[int, dict]:
    """Fetch assembled WGS-84 GeoJSON geometries for a batch of OSM relation IDs."""
    unique_ids = sorted(set(rel_ids))
    if not unique_ids:
        return {}
    id_str = ",".join(str(x) for x in unique_ids)
    ql = f"[out:json][timeout:60];rel(id:{id_str});out geom;"
    payload = urllib.parse.urlencode({"data": ql}).encode("utf-8")
    osm_json = None
    for ep in OVERPASS_URLS:
        try:
            osm_json = fetch_json(ep, data=payload, timeout=75)
            break
        except Exception as exc:
            print(f"  Overpass {ep} failed: {exc}", file=sys.stderr)
    if not osm_json:
        return {}
    by_rel: dict[int, dict] = {}
    for el in osm_json.get("elements", []):
        g = assemble_osm_relation(el)
        if g:
            by_rel[int(el["id"])] = g
    return by_rel


def fetch_all_full_geometries(manifest: dict) -> dict[str, dict]:
    """Download all matched full-precision WGS-84 geometries (HK rectified from GCJ-02)."""
    items = manifest["items"]
    bundles = manifest["bundles"]

    bundle_tasks: dict[str, list[tuple[str, str]]] = defaultdict(list)
    indiv_tasks: list[tuple[str, str]] = []
    hk_tasks: list[tuple[str, str]] = []
    osm_tasks: list[tuple[str, int]] = []

    for cid, spec in items.items():
        kind = spec[0]
        if kind == "b":
            bundle_tasks[spec[1]].append((cid, spec[2]))
        elif kind == "r":
            indiv_tasks.append((cid, spec[1]))
        elif kind == "h":
            hk_tasks.append((cid, spec[1]))
        elif kind == "o":
            osm_tasks.append((cid, spec[1]))

    geoms_by_id: dict[str, dict] = {}

    # 1. Hong Kong (DataV GCJ-02 -> WGS-84)
    if hk_tasks:
        print(f"Fetching HK districts ({len(hk_tasks)}) from DataV (GCJ-02 -> WGS-84)...")
        hk_data = fetch_json(HK_URL, timeout=30)
        by_name = {f["properties"]["name"]: f["geometry"] for f in hk_data.get("features", [])}
        for cid, name in hk_tasks:
            g = by_name.get(name)
            if g:
                geoms_by_id[cid] = convert_geom_gcj02_to_wgs84(g)

    # 2. OSM Overpass batched
    if osm_tasks:
        print(f"Fetching OSM relations ({len(osm_tasks)}) from Overpass...")
        by_rel = fetch_osm_geometries([rid for _, rid in osm_tasks])
        for cid, rid in osm_tasks:
            g = by_rel.get(rid)
            if g:
                geoms_by_id[cid] = g

    # 3. Repo bundles + individual files concurrently
    def run_bundle(bkey: str, pairs: list[tuple[str, str]]) -> list[tuple[str, dict]]:
        data = fetch_repo_json(bundles[bkey])
        if not data:
            return []
        lst = data if isinstance(data, list) else data.get("features", [])
        by_town = {}
        for f in lst:
            nm = f.get("properties", {}).get("乡") or f.get("properties", {}).get("name")
            if nm and f.get("geometry"):
                by_town[nm] = f["geometry"]
        return [(cid, by_town[town]) for cid, town in pairs if town in by_town]

    def run_indiv(cid: str, rel_path: str) -> list[tuple[str, dict]]:
        data = fetch_repo_json(rel_path)
        if not data:
            return []
        raw_g = (
            data.get("geometry")
            if isinstance(data, dict)
            else (data[0].get("geometry") if isinstance(data, list) and data else None)
        )
        return [(cid, raw_g)] if raw_g else []

    total_repo_jobs = len(bundle_tasks) + len(indiv_tasks)
    print(f"Fetching {len(bundle_tasks)} county bundles + {len(indiv_tasks)} individual streets...")
    done_jobs = 0
    with ThreadPoolExecutor(max_workers=16) as pool:
        futs = []
        for bkey, pairs in bundle_tasks.items():
            futs.append(pool.submit(run_bundle, bkey, pairs))
        for cid, rpath in indiv_tasks:
            futs.append(pool.submit(run_indiv, cid, rpath))
        for fut in as_completed(futs):
            done_jobs += 1
            for cid, g in fut.result():
                geoms_by_id[cid] = g
            if done_jobs % 150 == 0 or done_jobs == total_repo_jobs:
                print(f"  fetch progress: {done_jobs}/{total_repo_jobs} ({len(geoms_by_id)} loaded)")

    return geoms_by_id


def resolve_geometry_overlaps(
    geoms_by_id: dict[str, dict],
    entries: dict[str, dict],
    rows_by_id: dict[str, dict],
) -> tuple[dict[str, dict], dict]:
    """Detect & resolve overlapping polygons caused by historical subdistrict splits/adjustments.

    Pipeline:
      1. Spatial index (STRtree) finds all pairwise overlaps (>= 5% of smaller polygon).
      2. Iterative OSM upgrade: older repo polygons overlapping newer OSM polygons are
         batch-upgraded to modern post-split OSM boundaries until convergence.
      3. Topological clipping: any remaining overlap >= 0.5% is cleanly clipped via
         Shapely difference (OSM beats older repo; within same source, smaller enclave
         cuts cleanly out of larger surrounding township).
    """
    from shapely.geometry import mapping, shape
    from shapely.ops import unary_union
    from shapely.strtree import STRtree
    from shapely.validation import make_valid

    def to_poly(geom_dict: dict):
        s = shape(geom_dict)
        if not s.is_valid:
            s = make_valid(s)
        if s.geom_type == "GeometryCollection":
            polys = [
                p for p in s.geoms
                if p.geom_type in ("Polygon", "MultiPolygon") and not p.is_empty
            ]
            s = unary_union(polys) if polys else None
        if s is None or s.is_empty or s.geom_type not in ("Polygon", "MultiPolygon"):
            return None
        return s

    def scan_overlaps(sh_map: dict, min_ratio: float = 0.05) -> list[tuple[float, float, float, str, str]]:
        ids = list(sh_map.keys())
        geoms = [sh_map[i] for i in ids]
        areas = [g.area for g in geoms]
        tree = STRtree(geoms)
        hits: list[tuple[float, float, float, str, str]] = []
        for i, (ca, ga, aa) in enumerate(zip(ids, geoms, areas)):
            if aa <= 0:
                continue
            for j in tree.query(ga):
                if j <= i:
                    continue
                cb, gb, ab = ids[j], geoms[j], areas[j]
                if ab <= 0:
                    continue
                inter = ga.intersection(gb)
                ia = inter.area
                if ia <= 0:
                    continue
                ra, rb = ia / aa, ia / ab
                mr = max(ra, rb)
                if mr >= min_ratio:
                    hits.append((mr, ra, rb, ca, cb))
        hits.sort(reverse=True)
        return hits

    sh_map: dict[str, object] = {}
    for cid, g in geoms_by_id.items():
        s = to_poly(g)
        if s is not None:
            sh_map[cid] = s

    initial_ov = scan_overlaps(sh_map, min_ratio=0.05)
    major_cnt = sum(1 for x in initial_ov if x[0] >= 0.50)
    partial_cnt = sum(1 for x in initial_ov if 0.05 <= x[0] < 0.50)
    print(
        f"Overlap audit (before): {len(initial_ov)} pairs >= 5% "
        f"({major_cnt} split/merge >= 50%, {partial_cnt} partial/adjustment 5%-50%)"
    )

    # Pass A: Iterative OSM upgrade for older repo polygons overlapping newer OSM polygons
    tried_osm: set[str] = set()
    upgraded_ids: list[str] = []
    for rnd in range(1, 4):
        ov = scan_overlaps(sh_map, min_ratio=0.05)
        to_upgrade: set[str] = set()
        for _, _, _, a, b in ov:
            sa, sb = entries[a]["src"], entries[b]["src"]
            if sa == "o" or sa == "osm":
                if sb == "repo" and b not in tried_osm:
                    to_upgrade.add(b)
            if sb == "o" or sb == "osm":
                if sa == "repo" and a not in tried_osm:
                    to_upgrade.add(a)
        if not to_upgrade:
            break
        tried_osm.update(to_upgrade)
        print(f"  OSM upgrade round {rnd}: querying modern boundaries for {len(to_upgrade)} overlapped repo streets...")
        osm_ids = query_osm_relations([rows_by_id[cid] for cid in sorted(to_upgrade)])
        if not osm_ids:
            break
        by_rel = fetch_osm_geometries(list(osm_ids.values()))
        round_hits = 0
        for cid, rid in osm_ids.items():
            g = by_rel.get(rid)
            if not g:
                continue
            s = to_poly(g)
            if s is not None:
                sh_map[cid] = s
                entries[cid] = {"src": "osm", "relId": rid}
                upgraded_ids.append(cid)
                round_hits += 1
        print(f"  OSM upgrade round {rnd}: upgraded {round_hits}/{len(to_upgrade)} streets")
        if round_hits == 0:
            break

    # Pass B: Topological clipping for any remaining overlap >= 0.5%
    rem_ov = scan_overlaps(sh_map, min_ratio=0.005)
    clipped_pairs = 0
    for mr, ra, rb, a, b in rem_ov:
        ga, gb = sh_map[a], sh_map[b]
        inter_a = ga.intersection(gb).area
        if inter_a <= 0:
            continue
        cur_mr = max(inter_a / ga.area, inter_a / gb.area)
        if cur_mr < 0.005:
            continue
        sa, sb = entries[a]["src"], entries[b]["src"]
        # Newer OSM beats older repo; within same source, smaller enclave beats larger host
        if sa == "osm" and sb != "osm":
            winner, loser = a, b
        elif sb == "osm" and sa != "osm":
            winner, loser = b, a
        elif ga.area <= gb.area:
            winner, loser = a, b
        else:
            winner, loser = b, a

        diff = sh_map[loser].difference(sh_map[winner])
        if not diff.is_valid:
            diff = make_valid(diff)
        if diff.geom_type == "GeometryCollection":
            polys = [
                p for p in diff.geoms
                if p.geom_type in ("Polygon", "MultiPolygon") and not p.is_empty
            ]
            diff = unary_union(polys) if polys else None
        if diff is not None and not diff.is_empty and diff.area > sh_map[loser].area * 0.05:
            sh_map[loser] = diff
            clipped_pairs += 1
        else:
            print(
                f"  WARN: skipped clip on {loser} ({rows_by_id[loser]['高德角落']}) "
                f"vs {winner} ({rows_by_id[winner]['高德角落']}) — would remove >95%",
                file=sys.stderr,
            )

    final_ov = scan_overlaps(sh_map, min_ratio=0.01)
    print(
        f"Overlap audit (after) : {len(final_ov)} pairs >= 1% "
        f"(upgraded {len(upgraded_ids)} to OSM, clipped {clipped_pairs} boundary slivers)"
    )

    cleaned: dict[str, dict] = {}
    for cid, s in sh_map.items():
        cleaned[cid] = mapping(s)

    report = {
        "beforePairs5pct": len(initial_ov),
        "upgradedToOsm": len(upgraded_ids),
        "clippedPairs": clipped_pairs,
        "afterPairs1pct": len(final_ov),
    }
    return cleaned, report


def write_streaming_ndjson(
    out_path: Path,
    geoms_by_id: dict[str, dict],
    rows_by_id: dict[str, dict],
    *,
    tol: float,
    scale: int,
    min_rel_area: float,
    max_polys: int,
    min_hole_rel_area: float,
) -> int:
    """Write progressive streaming NDJSON (.txt for universal gzip) ordered major-cities-first."""
    city_counts: dict[str, int] = defaultdict(int)
    for cid in geoms_by_id:
        city_counts[rows_by_id[cid]["高德城市"]] += 1

    major_rank = {c: idx for idx, c in enumerate(MAJOR_CITY_ORDER)}

    def sort_key(cid: str) -> tuple[int, int, str, str]:
        city = rows_by_id[cid]["高德城市"]
        if city in major_rank:
            return (0, major_rank[city], city, cid)
        return (1, -city_counts[city], city, cid)

    encoded_rows: list[tuple[str, list]] = []
    for cid in sorted(geoms_by_id.keys(), key=sort_key):
        enc = encode_geom_lite(
            geoms_by_id[cid],
            tol=tol,
            min_rel_area=min_rel_area,
            max_polys=max_polys,
            keep_holes=True,
            scale=scale,
            min_hole_rel_area=min_hole_rel_area,
        )
        if enc:
            encoded_rows.append((cid, enc))

    header = json.dumps(
        {"v": 3, "scale": scale, "total": len(encoded_rows)},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    lines = [header]
    for cid, enc in encoded_rows:
        lines.append(json.dumps([cid, enc], ensure_ascii=False, separators=(",", ":")))
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(encoded_rows)


def build_cities_asset(rows: list[dict]) -> dict:
    """Build compact WGS-84 city boundaries for all 62 lit cities (DataV GCJ-02 -> WGS-84)."""
    city_codes: dict[tuple[str, str], str] = {}
    for r in rows:
        prov, city, code = r["省级"], r["高德城市"], r["区划码"]
        key = (prov, city)
        if key in city_codes:
            continue
        if city == "香港特别行政区":
            city_codes[key] = "810000"
        elif prov in ("北京市", "上海市", "天津市", "重庆市"):
            city_codes[key] = code[:2] + "0000"
        else:
            city_codes[key] = code[:4] + "00"

    def fetch_city(prov: str, city: str, adcode: str) -> dict | None:
        url = DATAV_BOUND_TMPL.format(adcode=adcode)
        try:
            data = fetch_json(url, timeout=25)
        except Exception as exc:
            print(f"  City {city} ({adcode}) failed: {exc}", file=sys.stderr)
            return None
        feats = data.get("features", [])
        if not feats:
            return None
        wgs = convert_geom_gcj02_to_wgs84(feats[0]["geometry"])
        tol = 0.0022 if city in ("香港特别行政区", "厦门市", "深圳市", "汕头市", "东莞市") else 0.0032
        enc = encode_geom_lite(wgs, tol=tol, min_rel_area=0.008, max_polys=10, keep_holes=True)
        if not enc:
            return None
        return {"province": prov, "city": city, "adcode": adcode, "polys": enc}

    print(f"Fetching {len(city_codes)} city boundaries from DataV (GCJ-02 -> WGS-84)...")
    city_entries = []
    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = [
            pool.submit(fetch_city, prov, city, adcode)
            for (prov, city), adcode in sorted(city_codes.items())
        ]
        for fut in as_completed(futs):
            res = fut.result()
            if res:
                city_entries.append(res)
    city_entries.sort(key=lambda c: (c["province"], c["city"]))
    return {"v": 1, "scale": QUANT_SCALE, "cities": city_entries}


def load_excludes(path: Path = EXCLUDES_TXT) -> list[dict]:
    """Load persistent semantic exclusion rules (city, county, name, date) that survive re-exports."""
    if not path.exists():
        return []
    rules: list[dict] = []
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(maxsplit=4)
        if len(parts) < 4:
            continue
        city, county, name, date = parts[:4]
        reason = parts[4] if len(parts) > 4 else ""
        rules.append(
            {
                "city": city,
                "county": county,
                "name": name,
                "date": date,
                "reason": reason,
            }
        )
    return rules


def is_row_excluded(row: dict, rules: list[dict]) -> bool:
    for rule in rules:
        if rule["city"] != "*" and row["高德城市"] != rule["city"]:
            continue
        if rule["county"] != "*" and row["县区归组"] != rule["county"]:
            continue
        if rule["name"] != "*" and row["高德角落"] != rule["name"]:
            continue
        if rule["date"] != "*" and row["点亮日期"] != rule["date"]:
            continue
        return True
    return False


def build_manifest_dict(
    rows: list[dict],
    entries: dict[str, dict],
    still_missing: list[dict],
    county_bundles: dict[tuple[str, str, str], str],
    size_by_path: dict[str, int],
    overlap_report: dict | None = None,
    excludes: list[dict] | None = None,
    excluded_count: int = 0,
) -> dict:
    """Assemble web/manifest.json with size-aware county bundling."""
    county_hits: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for cid, info in entries.items():
        if info["src"] == "repo":
            parts = info["countyKey"].split("/")
            county_hits[(parts[0], parts[1], parts[2])].append(cid)

    bundles: dict[str, str] = {}
    est_bytes = 0
    for key, cids in county_hits.items():
        indiv_bytes = sum(size_by_path.get(entries[cid]["path"], 0) for cid in cids)
        b_path = county_bundles.get(key)
        b_bytes = size_by_path.get(b_path, 0) if b_path else 0
        if b_path and len(cids) >= 4 and (b_bytes <= indiv_bytes * 1.45 or b_bytes <= 160_000):
            bundles["/".join(key)] = b_path
            est_bytes += b_bytes
        else:
            est_bytes += indiv_bytes

    compact_items: dict[str, list] = {}
    for cid, info in entries.items():
        src = info["src"]
        if src == "hk":
            compact_items[cid] = ["h", info["name"]]
        elif src == "osm":
            compact_items[cid] = ["o", info["relId"]]
        elif src == "repo":
            ck = info["countyKey"]
            if ck in bundles:
                compact_items[cid] = ["b", ck, info["town"]]
            else:
                compact_items[cid] = ["r", info["path"]]

    stats = {
        "total": len(rows),
        "rawTotal": len(rows) + excluded_count,
        "excluded": excluded_count,
        "repo": sum(1 for v in entries.values() if v["src"] == "repo"),
        "hk": sum(1 for v in entries.values() if v["src"] == "hk"),
        "osm": sum(1 for v in entries.values() if v["src"] == "osm"),
        "unmatched": len(still_missing),
        "bundleFiles": len(bundles),
        "individualFiles": sum(1 for v in compact_items.values() if v[0] == "r"),
        "estFullBytes": est_bytes,
    }
    if overlap_report:
        stats["overlaps"] = overlap_report

    return {
        "version": 4,
        "repoBase": REPO_BASE,
        "repoFallback": REPO_FALLBACK,
        "hkUrl": HK_URL,
        "hkCoord": "gcj02",
        "overpassUrls": OVERPASS_URLS,
        "excludes": excludes or [],
        "stats": stats,
        "bundles": bundles,
        "items": compact_items,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest-only", action="store_true", help="Only rebuild web/manifest.json")
    parser.add_argument("--skip-cities", action="store_true", help="Skip rebuilding web/cities.json")
    args = parser.parse_args()

    tree = fetch_json(REPO_TREE_URL)
    all_paths: set[str] = set()
    size_by_path: dict[str, int] = {}
    by_pcc_t: dict[tuple[str, str, str, str], str] = {}
    by_pc_t: dict[tuple[str, str, str], list[tuple[str, str]]] = defaultdict(list)
    by_pcc_stem: dict[tuple[str, str, str, str], list[tuple[str, str]]] = defaultdict(list)
    by_pc_stem: dict[tuple[str, str, str], list[tuple[str, str, str]]] = defaultdict(list)
    county_bundles: dict[tuple[str, str, str], str] = {}

    for item in tree["tree"]:
        if item["type"] != "blob" or not item["path"].endswith(".json"):
            continue
        p = item["path"]
        all_paths.add(p)
        size_by_path[p] = int(item.get("size", 0))
        parts = p.split("/")
        if len(parts) == 3 and parts[2].startswith("geo_"):
            county_bundles[(parts[0], parts[1], parts[2][4:-5])] = p
        elif len(parts) == 4 and parts[3].startswith("geo_"):
            prov, city, county, fn = parts
            town = fn[4:-5]
            by_pcc_t[(prov, city, county, town)] = p
            by_pc_t[(prov, city, town)].append((county, p))
            by_pcc_stem[(prov, city, county, stem(town))].append((town, p))
            by_pc_stem[(prov, city, stem(town))].append((county, town, p))

    with DATA_CSV.open(encoding="utf-8-sig", newline="") as f:
        raw_rows = list(csv.DictReader(f))
    exclude_rules = load_excludes()
    rows: list[dict] = []
    excluded_rows: list[dict] = []
    for r in raw_rows:
        if is_row_excluded(r, exclude_rules):
            excluded_rows.append(r)
        else:
            rows.append(r)
    if excluded_rows:
        print(
            f"Excluded {len(excluded_rows)} record(s) via {EXCLUDES_TXT.name}: "
            + ", ".join(f"{r['编号']}({r['高德城市']}/{r['高德角落']} {r['点亮日期']})" for r in excluded_rows)
        )
    rows_by_id = {r["编号"]: r for r in rows}

    entries: dict[str, dict] = {}
    claimed_paths: set[str] = set()
    pending_fuzzy: list[dict] = []

    def accept_repo(cid: str, hit_path: str) -> None:
        parts = hit_path.split("/")
        r_prov, r_city, r_county, r_fn = parts
        r_town = r_fn[4:-5]
        entries[cid] = {
            "src": "repo",
            "path": hit_path,
            "countyKey": f"{r_prov}/{r_city}/{r_county}",
            "town": r_town,
        }
        claimed_paths.add(hit_path)

    # Pass 1: HK, explicit aliases, and exact name matches (prevents stem collisions like 海淀镇 vs 海淀街道)
    for r in rows:
        cid = r["编号"]
        prov, city, county, town = (
            r["省级"],
            r["高德城市"],
            r["县区归组"],
            r["高德角落"],
        )
        if prov == "香港特别行政区":
            entries[cid] = {"src": "hk", "name": town}
            continue

        hit_path: str | None = None
        if cid in STREET_ALIAS and STREET_ALIAS[cid] in all_paths:
            hit_path = STREET_ALIAS[cid]

        c_cands = [county] + COUNTY_ALIAS.get((prov, city, county), [])
        if not hit_path:
            for c in c_cands:
                if (prov, city, c, town) in by_pcc_t:
                    hit_path = by_pcc_t[(prov, city, c, town)]
                    break
        if not hit_path:
            cs = by_pc_t.get((prov, city, town), [])
            if len(cs) == 1:
                hit_path = cs[0][1]

        if hit_path:
            accept_repo(cid, hit_path)
        else:
            pending_fuzzy.append(r)

    # Pass 2: Stem fallback only for unclaimed paths
    unmatched: list[dict] = []
    for r in pending_fuzzy:
        cid = r["编号"]
        prov, city, county, town = (
            r["省级"],
            r["高德城市"],
            r["县区归组"],
            r["高德角落"],
        )
        c_cands = [county] + COUNTY_ALIAS.get((prov, city, county), [])
        hit_path: str | None = None
        st = stem(town)
        for c in c_cands:
            cs = [p for _, p in by_pcc_stem.get((prov, city, c, st), []) if p not in claimed_paths]
            if len(cs) == 1:
                hit_path = cs[0]
                break
        if not hit_path:
            cs = [p for _, _, p in by_pc_stem.get((prov, city, st), []) if p not in claimed_paths]
            if len(cs) == 1:
                hit_path = cs[0]

        if hit_path:
            accept_repo(cid, hit_path)
        else:
            unmatched.append(r)

    osm_ids = query_osm_relations(unmatched)
    still_missing: list[dict] = []
    for r in unmatched:
        cid = r["编号"]
        if cid in osm_ids:
            entries[cid] = {"src": "osm", "relId": osm_ids[cid]}
        else:
            still_missing.append(r)

    OUT_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    manifest = build_manifest_dict(
        rows,
        entries,
        still_missing,
        county_bundles,
        size_by_path,
        excludes=exclude_rules,
        excluded_count=len(excluded_rows),
    )

    if args.manifest_only:
        OUT_MANIFEST.write_text(
            json.dumps(manifest, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        print(f"Wrote {OUT_MANIFEST} ({OUT_MANIFEST.stat().st_size:,} bytes)")
        print("Stats:", json.dumps(manifest["stats"], ensure_ascii=False))
        return

    geoms_by_id = fetch_all_full_geometries(manifest)
    cleaned_geoms, overlap_report = resolve_geometry_overlaps(geoms_by_id, entries, rows_by_id)

    # Rebuild manifest with upgraded OSM entries & overlap audit stats
    manifest = build_manifest_dict(
        rows,
        entries,
        still_missing,
        county_bundles,
        size_by_path,
        overlap_report=overlap_report,
        excludes=exclude_rules,
        excluded_count=len(excluded_rows),
    )
    OUT_MANIFEST.write_text(
        json.dumps(manifest, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"Wrote {OUT_MANIFEST} ({OUT_MANIFEST.stat().st_size:,} bytes)")
    print("Stats:", json.dumps(manifest["stats"], ensure_ascii=False))

    hd_cnt = write_streaming_ndjson(
        OUT_HD,
        cleaned_geoms,
        rows_by_id,
        tol=0.0001,
        scale=HD_QUANT_SCALE,
        min_rel_area=0.001,
        max_polys=32,
        min_hole_rel_area=0.001,
    )
    print(f"Wrote {OUT_HD} ({OUT_HD.stat().st_size:,} bytes, {hd_cnt} corners)")

    lossless_cnt = write_streaming_ndjson(
        OUT_LOSSLESS,
        cleaned_geoms,
        rows_by_id,
        tol=0.0,
        scale=LOSSLESS_QUANT_SCALE,
        min_rel_area=0.0,
        max_polys=999,
        min_hole_rel_area=0.0,
    )
    print(f"Wrote {OUT_LOSSLESS} ({OUT_LOSSLESS.stat().st_size:,} bytes, {lossless_cnt} corners)")

    if not args.skip_cities:
        cities = build_cities_asset(rows)
        OUT_CITIES.write_text(
            json.dumps(cities, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        print(f"Wrote {OUT_CITIES} ({OUT_CITIES.stat().st_size:,} bytes, {len(cities['cities'])} cities)")


if __name__ == "__main__":
    main()
