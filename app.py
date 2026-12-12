from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import os
from flask import Flask, jsonify, request, send_from_directory
import requests

from kb_part1 import DATA as _P1
from kb_part2 import DATA as _P2

REGIONS = _P1["r"]
COMPLEXES = _P1["c"] + _P2["c"]

app = Flask(__name__)

KB_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://kbland.kr/",
}


SIDO_TO_API = {
    "서울": "서울시",
    "경기": "경기도",
    "인천": "인천시",
    "부산": "부산시",
    "대구": "대구시",
    "대전": "대전시",
    "울산": "울산시",
    "세종": "세종특별자치시",
    "강원": "강원도",
    "충북": "충청북도",
    "충남": "충청남도",
    "전북": "전라북도",
    "광주": "전남광주",
    "전남": "전남광주",
    "경북": "경상북도",
    "경남": "경상남도",
    "제주": "제주특별자치도",
}

REGION_BY_CODE = {r["code"]: r for r in REGIONS}
_SIGUNGU_CACHE = {}
_HH_CACHE = {}


def fetch_sigungu_all_types(scode):
    if scode in _SIGUNGU_CACHE:
        return _SIGUNGU_CACHE[scode]
    reg = REGION_BY_CODE.get(scode)
    if not reg:
        return []
    sido_api = SIDO_TO_API.get(reg["sido"], reg["sido"])
    r_d = requests.get(
        f"https://api.kbland.kr/land-complex/map/stutDongAreaNameList?시도명={sido_api}&시군구명={reg['name']}",
        headers=KB_HEADERS,
        timeout=5,
    )
    dongs = r_d.json().get("dataBody", {}).get("data") or []
    if not dongs:
        return []

    def fetch_dong(d):
        dcode = d["법정동코드"]
        dname = d["법정동명"]
        try:
            r = requests.get(
                f"https://api.kbland.kr/land-complex/complexComm/hscmList?법정동코드={dcode}",
                headers=KB_HEADERS,
                timeout=6,
            )
            rows = r.json().get("dataBody", {}).get("data") or []
        except Exception:
            return []
        out = []
        for x in rows:
            cid = x.get("단지기본일련번호")
            cname = x.get("단지명")
            ptype = x.get("매물종별구분명") or "아파트"
            if cid and cname:
                out.append({
                    "cid": cid,
                    "name": cname,
                    "dong": f"{reg['name']} {dname}",
                    "sido": reg["sido"],
                    "scode": scode,
                    "hh": 0,
                    "ptype": ptype,
                })
        return out

    merged = {}
    with ThreadPoolExecutor(max_workers=10) as pool:
        for chunk in pool.map(fetch_dong, dongs):
            for it in chunk:
                if it["cid"] not in merged:
                    merged[it["cid"]] = it

    # Enrich household counts from COMPLEXES where available
    hh_map = {row[0]: row[5] for row in COMPLEXES if row[4] == scode}
    res = []
    for it in merged.values():
        cid = it["cid"]
        it["hh"] = _HH_CACHE.get(cid, hh_map.get(cid, 0) or 0)
        it["hhVerified"] = cid in _HH_CACHE
        res.append(it)
    _SIGUNGU_CACHE[scode] = res
    return res


def _to_int(v):
    try:
        if v is None or v == "":
            return 0
        return int(float(str(v).replace(",", "")))
    except Exception:
        return 0


def _to_float(v):
    try:
        if v is None or v == "":
            return 0.0
        return float(str(v).replace(",", ""))
    except Exception:
        return 0.0


def fetch_unit_price(cid, aid):
    url = (
        "https://api.kbland.kr/land-price/price/BasePrcInfoNew"
        f"?단지기본일련번호={cid}&면적일련번호={aid}"
    )
    r = requests.get(url, headers=KB_HEADERS, timeout=6)
    r.raise_for_status()
    data = r.json().get("dataBody", {}).get("data", {})
    si = (data.get("시세") or [{}])[0]
    tr = data.get("최근실거래가") or {}
    if isinstance(tr, list):
        tr = tr[0] if tr else {}

    trade_price = _to_int(tr.get("거래금액") or tr.get("거래가격") or si.get("매매거래금액"))
    trade_date = tr.get("계약년월일") or si.get("매매계약시작년월일") or ""
    trade_floor = str(tr.get("거래층") or tr.get("층수") or si.get("매매해당층수") or "")

    jeonse_trade_price = _to_int(si.get("전세거래금액"))
    jeonse_trade_date = si.get("전세계약시작년월일") or ""
    jeonse_trade_floor = str(si.get("전세해당층수") or "")

    return {
        "aid": aid,
        "saleLow": _to_int(si.get("매매하한가")),
        "saleMid": _to_int(si.get("매매일반거래가")),
        "saleHigh": _to_int(si.get("매매상한가")),
        "jeonseLow": _to_int(si.get("전세하한가")),
        "jeonseMid": _to_int(si.get("전세일반거래가")),
        "jeonseHigh": _to_int(si.get("전세상한가")),
        "baseDate": si.get("시세기준년월일") or "",
        "tradePrice": trade_price,
        "tradeDate": trade_date,
        "tradeFloor": trade_floor,
        "jeonseTradePrice": jeonse_trade_price,
        "jeonseTradeDate": jeonse_trade_date,
        "jeonseTradeFloor": jeonse_trade_floor,
    }


def fetch_complex_detail(cid):
    r = requests.get(
        f"https://api.kbland.kr/land-complex/complex/typInfo?단지기본일련번호={cid}",
        headers=KB_HEADERS,
        timeout=6,
    )
    r.raise_for_status()
    items = r.json().get("dataBody", {}).get("data") or []
    units = []
    for it in items:
        aid = it.get("면적일련번호")
        if not aid:
            continue
        sup_m2 = _to_float(it.get("공급면적"))
        exc_m2 = _to_float(it.get("전용면적"))
        py = _to_int(it.get("공급면적평")) or round(sup_m2 / 3.3058)
        units.append({
            "aid": aid,
            "type": str(it.get("주택형타입내용") or ""),
            "py": py,
            "supM2": round(sup_m2, 2),
            "excM2": round(exc_m2, 2),
            "households": _to_int(it.get("세대수")),
        })

    # Fetch KB prices for up to 16 unit types in parallel
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {u["aid"]: pool.submit(fetch_unit_price, cid, u["aid"]) for u in units[:16]}
        for u in units[:16]:
            try:
                p = futs[u["aid"]].result(timeout=7)
                u.update(p)
            except Exception:
                pass

    units.sort(key=lambda x: (x.get("supM2", 0), x.get("type", "")))
    return units


@app.get("/")
def index():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "index.html")


@app.get("/api/load")
def load():
    return jsonify(regions=REGIONS)


@app.get("/api/search")
def search():
    q = (request.args.get("q") or "").strip().lower()
    sido = (request.args.get("sido") or "").strip()
    sigungu = (request.args.get("sigungu") or "").strip()
    dong = (request.args.get("dong") or "").strip()
    ptype = (request.args.get("ptype") or "").strip()

    tokens = [t for t in q.split() if t]
    matches = []
    dong_set = set()
    ptype_set = set()

    if sigungu:
        source_items = fetch_sigungu_all_types(sigungu)
        if not source_items:
            source_items = [
                {
                    "cid": r[0], "name": r[1], "dong": r[2],
                    "sido": r[3], "scode": r[4], "hh": r[5] or 0, "ptype": "아파트",
                }
                for r in COMPLEXES if r[4] == sigungu
            ]
        for it in source_items:
            if it["dong"]:
                dong_set.add(it["dong"].split()[-1])
            ptype_set.add(it.get("ptype") or "아파트")
            if dong and not it["dong"].endswith(dong):
                continue
            if ptype and (it.get("ptype") or "아파트") != ptype:
                continue
            if tokens:
                hay = f"{it['name']} {it['dong']} {it['sido']} {it.get('ptype','')}".lower()
                if not all(t in hay for t in tokens):
                    continue
            matches.append(it)
    else:
        for row in COMPLEXES:
            cid, name, r_dong, r_sido, r_scode, hh = row
            if sido and r_sido != sido:
                continue
            if ptype and ptype != "아파트":
                continue
            if tokens:
                hay = f"{name} {r_dong} {r_sido}".lower()
                if not all(t in hay for t in tokens):
                    continue
            matches.append({
                "cid": cid,
                "name": name,
                "dong": r_dong,
                "sido": r_sido,
                "scode": r_scode,
                "hh": _HH_CACHE.get(cid, hh or 0),
                "hhVerified": cid in _HH_CACHE,
                "ptype": "아파트",
            })

    if tokens:
        q_joined = "".join(tokens)
        matches.sort(
            key=lambda x: (
                0 if x["name"].lower() == q_joined else (1 if x["name"].lower().startswith(q_joined) else 2),
                -(x["hh"] or 0),
                x["name"],
            )
        )
    else:
        matches.sort(key=lambda x: (-(x["hh"] or 0), x["name"]))

    return jsonify(
        total=len(matches),
        items=matches[:100],
        dongs=sorted(dong_set),
        ptypes=sorted(ptype_set),
    )


@app.get("/api/complex/<int:cid>")
def complex_detail(cid):
    meta = None
    for row in COMPLEXES:
        if row[0] == cid:
            meta = {
                "cid": row[0],
                "name": row[1],
                "dong": row[2],
                "sido": row[3],
                "scode": row[4],
                "hh": row[5] or 0,
            }
            break
    try:
        units = fetch_complex_detail(cid)
        total_hh = sum(u.get("households") or 0 for u in units)
        if total_hh > 0:
            _HH_CACHE[cid] = total_hh
            if meta is None:
                meta = {"cid": cid, "hh": total_hh, "hhVerified": True}
            else:
                meta["hh"] = total_hh
                meta["hhVerified"] = True
        return jsonify(ok=True, meta=meta, units=units)
    except Exception as e:
        return jsonify(ok=False, error=str(e), meta=meta, units=[]), 500


@app.get("/api/history/<int:cid>/<int:aid>")
def unit_history(cid, aid):
    years = _to_int(request.args.get("years") or 5)
    if years not in (1, 3, 5, 10):
        years = 5
    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=365 * years + 15)
    url = (
        "https://api.kbland.kr/land-price/price/complex/preSaleChart"
        f"?거래구분=0&단지기본일련번호={cid}&조회구분=2&면적일련번호={aid}"
        f"&면적그룹여부=0&조회시작일={start_dt.strftime('%Y%m%d')}&조회종료일={end_dt.strftime('%Y%m%d')}"
    )
    try:
        r = requests.get(url, headers=KB_HEADERS, timeout=8)
        r.raise_for_status()
        data = r.json().get("dataBody", {}).get("data") or {}
        raw_list = data.get("시세") or []
        months = []
        for m in raw_list:
            ym = str(m.get("기준년월") or "")
            if not ym:
                continue
            sale_trades = sorted([_to_int(v) for v in (m.get("매매실거래금액리스트") or []) if _to_int(v) > 0], reverse=True)
            jeonse_trades = sorted([_to_int(v) for v in (m.get("전세실거래금액리스트") or []) if _to_int(v) > 0], reverse=True)
            direct_trades = [_to_int(v) for v in (m.get("직거래금액리스트") or []) if _to_int(v) > 0]
            months.append({
                "ym": ym,
                "kbSale": _to_int(m.get("매매일반거래가")),
                "kbJeonse": _to_int(m.get("전세일반거래가")),
                "saleAvg": _to_int(m.get("매매실거래평균가")),
                "jeonseAvg": _to_int(m.get("전세실거래평균가")),
                "saleVol": _to_int(m.get("매매실거래거래량")),
                "jeonseVol": _to_int(m.get("전세실거래거래량")),
                "wolseVol": _to_int(m.get("월세실거래거래량")),
                "saleTrades": sale_trades,
                "jeonseTrades": jeonse_trades,
                "directTrades": direct_trades,
            })
        return jsonify(ok=True, months=months)
    except Exception as e:
        return jsonify(ok=False, error=str(e), months=[]), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
