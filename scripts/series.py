"""節間(その節の前日まで)の展示タイム・オリジナル展示の平均を選手ごとにまとめる。

  python scripts/series.py YYYYMMDD [場コード...]   (省略時は 07)

data/series/YYYYMMDD/<場>.json に {"day": n日目, "racers": {登番: {exh, lap, turn, straight, n}}} を書く。
朝の(展示前の)出目確率で、節の2日目以降に使う。1日目は書かない。
"""
import datetime as dt
import gzip
import json
import re
import os
import sys

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collect import VENUES  # noqa: E402


def load(path):
    try:
        if path.endswith(".gz"):
            with gzip.open(path, "rt", encoding="utf-8") as f:
                return json.load(f)
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def st_num(s):
    """本番STの数値(F・L・欠場は None)。"""
    if not s or not re.match(r"^\d?\.\d+$", str(s)):
        return None
    return float(s)


def races_of(day, code):
    d = load(os.path.join(DATA, "races", f"{day:%Y}", f"{day:%Y%m%d}.json"))
    return (d or {}).get("venues", {}).get(code)


def org_of(day, code, no):
    b = load(os.path.join(DATA, "before", f"{day:%Y%m%d}", f"{code}_{no:02d}.json"))
    if b and b.get("org"):
        return b["org"]
    p = load(os.path.join(DATA, "org_past", f"{day:%Y}", f"{day:%Y%m%d}.json.gz")) or {}
    return p.get(f"{code}_{no:02d}") or {}


_expect = {}
_dayres = {}


def day_results(day, cm_all):
    """その日の5場の各選手の(着順 − 予想の着順)。予想がなければコース平均との差。"""
    if day not in _dayres:
        out = {}
        ex = None
        for code in VENUES:
            pv = races_of(day, code)
            if not pv or not cm_all.get(code):
                continue
            if ex is None:
                ex = expect_of(day)
            for r in pv.get("races", {}).values():
                for e in r.get("entries", []):
                    c = e.get("course") or e.get("boat")
                    if not 1 <= c <= 6 or (e.get("place") is None and not e.get("status")) or (e.get("status") or "").startswith("K"):
                        continue
                    ev = (ex.get(f"{code}_{int(r.get('no')):02d}") or {}).get(str(e.get("boat")))
                    out.setdefault(e.get("regno"), []).append((e.get("place") or 6) - (ev if ev is not None else cm_all[code][c]))
        _dayres[day] = out
    return _dayres[day]


def expect_of(day):
    """その日の各艇の予想の着順。なければ expect.js で作る。"""
    key = f"{day:%Y%m%d}"
    if key not in _expect:
        p = os.path.join(DATA, "expect", f"{key}.json")
        if not os.path.exists(p):
            import subprocess
            subprocess.run(["node", os.path.join(os.path.dirname(os.path.abspath(__file__)), "expect.js"), key], timeout=600)
        _expect[key] = load(p) or {}
    return _expect[key]


def build(day, code):
    v = races_of(day, code)
    if not v:
        return None
    n = v.get("day") or 1
    acc = {}
    sts, st_all = {}, []   # 節間の本番ST(6艇そろったレースだけ)。のぞき・凹みの注意の材料
    for back in range(1, n):
        d = day - dt.timedelta(days=back)
        pv = races_of(d, code)
        if not pv or pv.get("title") != v.get("title"):
            continue
        for no, r in pv.get("races", {}).items():
            ents = r.get("entries", [])
            sv = [st_num(e.get("st")) for e in ents]
            if len(ents) == 6 and all(x is not None for x in sv) and not any(e.get("status") for e in ents):
                for e, x in zip(ents, sv):
                    sts.setdefault(e.get("regno"), []).append(x)
                    st_all.append(x)
            org = org_of(d, code, int(no))
            for e in r.get("entries", []):
                rg = e.get("regno")
                if not rg:
                    continue
                o = org.get(str(e["boat"])) or {}
                a = acc.setdefault(rg, {k: [] for k in ("exh", "lap", "turn", "straight")})
                for k, x in (("exh", e.get("exh")), ("lap", o.get("lap")), ("turn", o.get("turn")), ("straight", o.get("straight"))):
                    if x:
                        a[k].append(float(x))
    racers = {}
    for rg, a in acc.items():
        racers[rg] = {k: round(sum(x) / len(x), 4) for k, x in a.items() if x}
        racers[rg]["n"] = len(a["exh"])
    for rg, xs in sts.items():
        racers.setdefault(rg, {})["st"] = round(sum(xs) / len(xs), 4)
        racers[rg]["st_n"] = len(xs)
    # 節間成績(出目確率の材料): 前日までの(着順 − 予想の着順)の平均を走数で0に寄せる。model.py と同じ。
    # 予想の着順は data/expect(なければ expect.js で作る)。予想がないレースはコース平均の着順との差
    w = load(os.path.join(DATA, "model", "weights.json")) or {}
    cm, kk = (w.get("setsu_cm") or {}).get(code), w.get("setsu_k", 3)
    if cm:
        today = {e.get("regno") for r in v.get("races", {}).values() for e in r.get("entries", [])}
        hist = {}
        for back in range(1, 11):
            pd = day - dt.timedelta(days=back)
            pv = races_of(pd, code)
            hist[back] = {}
            ex = expect_of(pd) if pv and w.get("setsu_mode") == "expect" else {}
            for r in (pv or {}).get("races", {}).values():
                for e in r.get("entries", []):
                    c = e.get("course") or e.get("boat")
                    if e.get("place") is None and not e.get("status"):
                        continue  # 欠場・未確定
                    ev = (ex.get(f"{code}_{int(r.get('no')):02d}") or {}).get(str(e.get("boat")))
                    hist[back].setdefault(e.get("regno"), []).append((e.get("place") or 6) - (ev if ev is not None else cm[c]))
        for rg in today:
            vals = []
            for back in range(1, 11):
                x = hist[back].get(rg)
                if not x:
                    break
                vals += x
            if vals:
                racers.setdefault(rg, {})["setsu"] = round(sum(vals) / len(vals) * len(vals) / (len(vals) + kk), 4)
                racers[rg]["setsu_n"] = len(vals)
    # モーターの調子: その場の直近 motor_days 日の(着順 − 予想の着順)の平均を走数で寄せる。model.py と同じ
    motors = {}
    md, mk = w.get("motor_days"), w.get("motor_k", 12)
    if cm and md:
        acc = {}
        for back in range(1, md + 1):
            pd = day - dt.timedelta(days=back)
            pv = races_of(pd, code)
            if not pv:
                continue
            ex = expect_of(pd)
            for r in pv.get("races", {}).values():
                for e in r.get("entries", []):
                    c = e.get("course") or e.get("boat")
                    if e.get("motor_no") is None or not 1 <= c <= 6 or (e.get("place") is None and not e.get("status")):
                        continue
                    ev = (ex.get(f"{code}_{int(r.get('no')):02d}") or {}).get(str(e.get("boat")))
                    acc.setdefault(e["motor_no"], []).append((e.get("place") or 6) - (ev if ev is not None else cm[c]))
            # モーターの入れ替え日(番組表のモーター2連率がほぼ0)より前は別のモーターなので、そこで止める
            m2 = sorted(e["motor_2"] for r in pv.get("races", {}).values() for e in r.get("entries", []) if e.get("motor_2") is not None)
            if m2 and m2[len(m2) // 2] < 3:
                break
        motors = {str(m): round(sum(x) / len(x) * len(x) / (len(x) + mk), 4) for m, x in acc.items()}
    # 直近の調子: 5場の直近N日(蒲郡180日・ほか365日)の(着順 − 予想の着順)の平均を走数で寄せる。model.py と同じ
    fdays = (w.get("form_days") or {}).get(code, w.get("form_days_default"))
    if fdays and w.get("setsu_cm"):
        fk = (w.get("form_k") or {}).get(str(fdays), 20)
        today_rg = {e.get("regno") for r in v.get("races", {}).values() for e in r.get("entries", [])}
        acc = {rg: [] for rg in today_rg}
        for back in range(1, fdays + 1):
            dr = day_results(day - dt.timedelta(days=back), w["setsu_cm"])
            for rg in today_rg:
                if rg in dr:
                    acc[rg] += dr[rg]
        for rg, xs in acc.items():
            if xs:
                racers.setdefault(rg, {})["form"] = round(sum(xs) / len(xs) * len(xs) / (len(xs) + fk), 4)
                racers[rg]["form_n"] = len(xs)
    out = {"day": n, "title": v.get("title"), "racers": racers, "motors": motors}
    if st_all:
        out["st_avg"], out["st_cnt"] = round(sum(st_all) / len(st_all), 4), len(st_all)
    return out


def main():
    day = dt.datetime.strptime(sys.argv[1], "%Y%m%d").date()
    for code in sys.argv[2:] or list(VENUES):
        out = build(day, code)
        if not out:
            print(f"節間平均 {code}: なし(1日目か開催なし)")
            continue
        path = os.path.join(DATA, "series", f"{day:%Y%m%d}", f"{code}.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
        print(f"節間平均 {code}: {out['day']}日目 {len(out['racers'])}人")


if __name__ == "__main__":
    main()
