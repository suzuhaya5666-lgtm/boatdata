#!/usr/bin/env python3
"""保存済みの競走成績から、場平均・選手別成績・モーター成績を計算する。

  data/stats/venues.json          対象5場のコース別・レース番号別成績(総合/一般戦/G2・G3/SG・G1/女子戦)
  data/stats/racers/<登番>.json   選手ごとのコース別成績(他艇含む)・平均ST・枠別着率・決まり手
  data/stats/motors.json          対象5場のモーター成績(今のモーターの使い始めから)

グレード区分(重ならない): ippan=一般戦(男女混合), g2g3=G2・G3, sgg1=SG・G1, women=女子戦(ヴィーナス・オールレディース)
all=総合 はすべて
"""
import collections
import math
import datetime as dt
import glob
import gzip
import json
import os
import re
import statistics

import numpy as np
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collect import DATA, JST, VENUES, load_grades, parse_results, sections  # noqa: E402

ALL_VENUES = {
    "01": "桐生", "02": "戸田", "03": "江戸川", "04": "平和島", "05": "多摩川", "06": "浜名湖",
    "07": "蒲郡", "08": "常滑", "09": "津", "10": "三国", "11": "びわこ", "12": "住之江",
    "13": "尼崎", "14": "鳴門", "15": "丸亀", "16": "児島", "17": "宮島", "18": "徳山",
    "19": "下関", "20": "若松", "21": "芦屋", "22": "福岡", "23": "唐津", "24": "大村",
}
# ナイター開催の場(レースの時刻が成績ファイルに無いため、場で判定する)
NIGHT = {"01", "07", "12", "15", "19", "20", "24"}
POINTS = {1: 10, 2: 8, 3: 6, 4: 4, 5: 2, 6: 1}
CATS = ("all", "ippan", "g2g3", "sgg1", "women")


def grade_cat(g):
    if g is None:
        return None
    if g["type"] in ("ヴィーナス", "レディース"):
        return "women"
    if g["grade"] in ("SG", "G1"):
        return "sgg1"
    if g["grade"] in ("G2", "G3"):
        return "g2g3"
    return "ippan"


def female_list():
    """女子選手の登番(female.py が作る data/model/female.json)。無ければ空"""
    try:
        with open(os.path.join(DATA, "model", "female.json"), encoding="utf-8") as f:
            return set(json.load(f))
    except Exception:
        return set()


FEMALE = None


def lady_cc(g, race):
    """SGの日でも、出走が全員女子のレースは同じ節のG2レディースCC(SGに女子6人のレースは無い)"""
    global FEMALE
    if not g or g.get("grade") != "SG":
        return False
    if FEMALE is None:
        FEMALE = female_list()
    regs = [e.get("regno") for e in race["entries"].values() if e.get("regno")]
    return bool(FEMALE) and bool(regs) and all(r in FEMALE for r in regs)


def load_races():
    """(日付, 場コード, レース) を全期間ぶん返す。"""
    for p in sorted(glob.glob(os.path.join(DATA, "raw", "K", "*", "k*.txt*"))):
        name = os.path.basename(p)
        if not name.endswith(".all.txt.gz"):
            # 5場だけの古い保存は、全場版が同じ日にあれば使わない
            if os.path.exists(p.replace(".txt", ".all.txt.gz")):
                continue
        m = re.match(r"k(\d{6})", name)
        date = dt.datetime.strptime(m.group(1), "%y%m%d").date()
        opener = gzip.open if p.endswith(".gz") else open
        with opener(p, "rt", encoding="utf-8") as f:
            text = f.read()
        for code, lines in sections(text, "K", all_venues=True).items():
            for race in parse_results(lines).values():
                yield date, code, race


def counter():
    return {"n": 0, "p1": 0, "p2": 0, "p3": 0}


def add(c, place):
    c["n"] += 1
    if place in (1, 2, 3):
        c[f"p{place}"] += 1


def st_value(s):
    """ST の数値。フライング・出遅れは平均に入れない。"""
    if not s or not re.match(r"^\d?\.\d+$", s):
        return None
    return float(s)


def started(e):
    """欠場(K0/K1)は出走に数えない。"""
    return e.get("course") is not None and not (e.get("status") or "").startswith("K")


def in_cat(cat, rec_cat):
    return cat == "all" or cat == rec_cat


# ---------------------------------------------------------------- 場平均
def venue_stats(races):
    v = {"course": {str(k): counter() for k in range(1, 7)},
         "kimarite": {str(k): {} for k in range(1, 7)}, "race": {}}
    for _, _, race, ents, _ in races:
        for e in ents:
            add(v["course"][str(e["course"])], e.get("place"))
            if e.get("place") == 1 and race.get("kimarite"):
                km = v["kimarite"][str(e["course"])]
                km[race["kimarite"]] = km.get(race["kimarite"], 0) + 1
        r = v["race"].setdefault(str(race["no"]), {
            "n": 0, "boat_win": {str(b): 0 for b in range(1, 7)},
            "course_win": {str(c): 0 for c in range(1, 7)}, "tri": []})
        r["n"] += 1
        for e in ents:
            if e.get("place") == 1:
                r["boat_win"][str(e["boat"])] += 1
                r["course_win"][str(e["course"])] += 1
        tri = race.get("payouts", {}).get("3連単")
        if tri:
            r["tri"].append((tri[0]["yen"], tri[0]["pop"]))
    out = {}
    for no, r in sorted(v["race"].items(), key=lambda x: int(x[0])):
        yen = [t[0] for t in r["tri"]]
        out[no] = {
            "n": r["n"], "boat_win": r["boat_win"], "course_win": r["course_win"],
            "tri_avg": round(statistics.mean(yen)) if yen else None,
            "tri_median": round(statistics.median(yen)) if yen else None,
            "man_rate": round(sum(y >= 10000 for y in yen) / len(yen) * 100, 1) if yen else None,
            "fav_rate": round(sum(t[1] == 1 for t in r["tri"]) / len(yen) * 100, 1) if yen else None,
        }
    return {"course": v["course"], "kimarite": v["kimarite"], "race": out}


# ---------------------------------------------------------------- 3・4コースの平均ST差
ST34_BINS6 = [(-9, -0.03, "4が.03以上遅い"), (-0.03, -0.01, "4が.01〜.03遅い"), (-0.01, 0.01, "ほぼ同じ(±.01)"),
              (0.01, 0.03, "4が.01〜.03早い"), (0.03, 0.05, "4が.03〜.05早い"), (0.05, 9, "4が.05以上早い")]
ST34_BINS3 = [(-9, -0.01, "4が遅い(.01以上)"), (-0.01, 0.01, "ほぼ同じ(±.01)"), (0.01, 9, "4が早い(.01以上)")]


def st34(races):
    """3コースと4コースの選手の「そのコースでの平均ST」(その日より前)の差で分けた、各コースの着順率。"""
    acc = {}
    rows = []
    day = None
    pending = []
    for date, code, race, ents, _ in races:
        if date != day:
            for regno, c, v in pending:
                a = acc.setdefault((regno, c), [0.0, 0])
                a[0] += v
                a[1] += 1
            pending, day = [], date
        cs = {e["course"]: e for e in ents}
        if sorted(cs) == [1, 2, 3, 4, 5, 6]:
            a3 = acc.get((cs[3]["regno"], 3)); a4 = acc.get((cs[4]["regno"], 4))
            if a3 and a4 and a3[1] >= 5 and a4[1] >= 5:
                rows.append((a3[0] / a3[1] - a4[0] / a4[1], code, [cs[k].get("place") for k in range(1, 7)]))
        for e in ents:
            v = st_value(e.get("st"))
            if v is not None:
                pending.append((e["regno"], e["course"], v))

    def table(rs, bins):
        out = []
        for lo, hi, lab in bins:
            m = [r for r in rs if lo <= r[0] < hi]
            n = len(m)
            out.append({"bin": lab, "n": n, "c": {str(k): [round(sum(1 for r in m if r[2][k - 1] is not None and r[2][k - 1] <= j) / n * 100, 1) if n else None
                                                         for j in (1, 2, 3)] for k in range(1, 7)}})
        return out
    return {"overall": table([r for r in rows if r[1] != "03"], ST34_BINS6),  # 江戸川は特殊なので除く
            "venues": {c: table([r for r in rows if r[1] == c], ST34_BINS3) for c in VENUES}}


# ---------------------------------------------------------------- 選手
# 1走の記録: (日付, 場, コース, 着, 自分の決まり手, 負けた決まり手, 1コースが勝ったか, 区分, ST, 他艇[(コース, 着)])
def sheet(recs):
    """コース別全艇成績と平均ST。"""
    course, others = {}, {}
    st = {k: [] for k in ("total", "slow", "dash", "day", "night", "c1", "c2", "c3", "c4", "c5", "c6")}
    f = l = 0
    for date, code, c, place, _, _, _, _, st_raw, oth, status, *_ in recs:
        add(course.setdefault(str(c), counter()), place)
        o = others.setdefault(str(c), {})
        for oc, op in oth:
            add(o.setdefault(str(oc), counter()), op)
        if (st_raw or "").startswith("F") or (status or "").startswith("F"):
            f += 1
        if (status or "").startswith("L"):
            l += 1
        v = st_value(st_raw)
        if v is not None:
            for k in ("total", f"c{c}", "slow" if c <= 3 else "dash", "night" if code in NIGHT else "day"):
                st[k].append(v)
    return {"course": course, "others": others, "f": f, "l": l,
            "st": {k: {"n": len(x), "avg": round(statistics.mean(x), 3) if x else None} for k, x in st.items()}}


FDELTA = {1: 0.018, 2: 0.061}  # F持ちで平均STが遅くなる量(F1本・2本以上、過去データから)


def f_period(d):
    """F数を数える期: 11/1〜4/30, 5/1〜10/31"""
    if d.month >= 11:
        return (d.year, 2)
    if d.month <= 4:
        return (d.year - 1, 2)
    return (d.year, 1)


def f_state(recs, today):
    """今の期のF数と、F持ちを考えた平均ST(出目確率の材料)。
    st: コース別(0=全体)に、F持ちでないとき(n)・F1本のとき(f1)・F2本以上のとき(f2)の [平均, 本数](全期間)。"""
    fcnt = collections.Counter()
    n = [0.0, 0]
    fs = [0.0, 0]
    byc = {c: {"n": [0.0, 0], "f1": [0.0, 0], "f2": [0.0, 0]} for c in range(7)}
    for date, _, c, _, _, _, _, _, st_raw, _, status, *_ in recs:
        v = st_value(st_raw)
        if v is not None:
            k = fcnt[f_period(date)]
            a = fs if k else n
            a[0] += v
            a[1] += 1
            key = "n" if not k else "f1" if k == 1 else "f2"
            for cc in (0, c if c in byc else None):
                if cc is not None:
                    byc[cc][key][0] += v
                    byc[cc][key][1] += 1
        if (st_raw or "").startswith("F") or (status or "").startswith("F"):
            fcnt[f_period(date)] += 1
    st = {str(c): {k: [round(x[0] / x[1], 4), x[1]] for k, x in d.items() if x[1]} for c, d in byc.items()}
    f = fcnt[f_period(today)]
    tp = f_period(today)
    fp = fcnt[(tp[0], 1) if tp[1] == 2 else (tp[0] - 1, 2)]  # 前の期のF(F休みの前は、まだ慎重になりがち)
    normal = n[0] / n[1] if n[1] else None
    if f == 0:
        adj = normal
    elif fs[1] >= 5:
        adj = fs[0] / fs[1]
    else:
        adj = normal + FDELTA[min(f, 2)] if normal is not None else None
    # スタート安定率(ばらつき)と出遅れ率: 6艇そろったレースの直近60走。ばらつき=STの標準偏差、出遅れ率=STの中央値から0.11秒以上遅れた割合
    sm = [(st_value(r[8]), r[12]) for r in recs if len(r) > 12 and r[12] is not None][-60:]
    stab = None
    if len(sm) >= 20:
        stab = [round(statistics.pstdev([a for a, _ in sm]), 4), round(sum(b >= 0.11 - 1e-9 for _, b in sm) / len(sm), 4), len(sm)]
    # コース別の凹み率: そのコースの直近30走(6艇そろったレース)で、STの中央値から0.05秒以上遅れた割合 [率, 本数, 平均ST]。10走未満は出さない
    lag = {}
    for c in range(1, 7):
        xs = [(r[12], st_value(r[8])) for r in recs if r[2] == c and len(r) > 12 and r[12] is not None and st_value(r[8]) is not None][-30:]
        if len(xs) >= 10:   # [凹み率, 本数, その30走の平均ST]
            lag[str(c)] = [round(sum(x >= 0.05 - 1e-9 for x, _ in xs) / len(xs), 4), len(xs), round(sum(v for _, v in xs) / len(xs), 4)]
    return {"f": f, "fp": fp, "st_adj": round(adj, 4) if adj is not None else None, "st": st, "stab": stab, "lag": lag}


KM3 = ("差し", "まくり", "まくり差し")


def kim_counts(recs):
    """全期間の決まり手の回数。1コース: 出走と負けた決まり手、2〜6コース: 出走と勝った決まり手。"""
    c1 = [0, 0, 0, 0]
    ck = {k: [0, 0, 0, 0] for k in range(2, 7)}
    for _, _, c, place, own, lost, _, _, _, _, _, *_ in recs:
        if c == 1:
            c1[0] += 1
            if lost in KM3:
                c1[1 + KM3.index(lost)] += 1
        elif 2 <= c <= 6:
            ck[c][0] += 1
            if own in KM3:
                ck[c][1 + KM3.index(own)] += 1
    return c1, ck


KIM_M = 40  # 回数が少ない選手は全体の率に40走分寄せる(出目の検証と同じ)


def bucket(recs):
    """枠別着率と決まり手。"""
    b = {"n": 0, "p1": 0, "p2": 0, "p3": 0, "win": {}, "lost": {}, "nigashi": 0}
    for _, _, _, place, own, lost, c1won, _, _, _, _, *_ in recs:
        b["n"] += 1
        if place in (1, 2, 3):
            b[f"p{place}"] += 1
        if own:
            b["win"][own] = b["win"].get(own, 0) + 1
        if lost:
            b["lost"][lost] = b["lost"].get(lost, 0) + 1
        if c1won:
            b["nigashi"] += 1
    if not b["win"]:
        del b["win"]
    if not b["lost"]:
        del b["lost"]
    return b


def bycourse(recs, last):
    six = last - dt.timedelta(days=182)
    year = last - dt.timedelta(days=365)
    recs = [r for r in recs if r[0] > year]  # 選手の成績は直近1年(過去分を多く取り込んでも変わらない)
    out = {k: {} for k in ("10", "6m", "1y", "local")}
    for c in range(1, 7):
        rc = [r for r in recs if r[2] == c]
        if not rc:
            continue
        sets = {"10": rc[-10:], "1y": rc, "6m": [r for r in rc if r[0] >= six]}
        for cat in CATS[1:]:
            sets[f"1y_{cat}"] = [r for r in rc if r[7] == cat]
            sets[f"6m_{cat}"] = [r for r in sets["6m"] if r[7] == cat]
        for k, rs in sets.items():
            if rs:
                out.setdefault(k, {})[str(c)] = bucket(rs)
        for code in VENUES:
            rl = [r for r in rc if r[1] == code]
            if rl:
                out["local"].setdefault(code, {})[str(c)] = bucket(rl)
    return out


# ---------------------------------------------------------------- モーター
def motor_starts():
    """番組表のモーター2連率が一斉に0に戻った日を、今のモーターの使い始めとする。"""
    starts = {}
    for code in VENUES:
        prev = None
        for p in sorted(glob.glob(os.path.join(DATA, "races", "*", "*.json"))):
            with open(p, encoding="utf-8") as f:
                day = json.load(f)
            v = day["venues"].get(code)
            if not v:
                continue
            m = [e["motor_2"] for r in v["races"].values() for e in r["entries"] if e.get("motor_2") is not None]
            if not m:
                continue
            med = statistics.median(m)
            if prev is not None and prev > 20 and med < 3:
                starts[code] = day["date"]
            prev = med
    return starts


def main():
    grades = load_grades()
    races = []
    for date, code, race in load_races():
        ents = [e for e in race["entries"].values() if started(e)]
        if len(ents) < 2:
            continue
        g = grades.get((code, date.isoformat()))
        cat = grade_cat(g)
        if cat == "sgg1" and lady_cc(g, race):
            cat = "women"
        races.append((date, code, race, ents, cat))
    first = min(r[0] for r in races)
    last = max(r[0] for r in races)
    period = {"from": first.isoformat(), "to": last.isoformat(), "races": len(races),
              "graded": sum(r[4] is not None for r in races),
              "updated": dt.datetime.now(JST).strftime("%Y-%m-%d %H:%M")}
    os.makedirs(os.path.join(DATA, "stats", "racers"), exist_ok=True)

    # ---- 場平均
    out = {"period": period, "venues": {}}
    for code, name in VENUES.items():
        mine = [r for r in races if r[1] == code]
        out["venues"][code] = {"name": name}
        for cat in CATS:
            out["venues"][code][cat] = venue_stats([r for r in mine if in_cat(cat, r[4])])
    out["st34"] = st34(races)
    with open(os.path.join(DATA, "stats", "venues.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))

    # ---- 選手・モーターの記録
    hist, names, venues_count, motors = {}, {}, {}, {}
    # 腕: 2〜6コースでスリットが内の艇より出ていなかった(差0.05秒未満)レースで、まくり・まくり差しで勝った割合 [回数, 勝ち]
    # (スタートが揃っても全速ターンで攻め手になれるか。scripts/attack.py の検証: 揃ったレースで腕の上位2割は下位2割の約4倍)
    arm = collections.defaultdict(lambda: [0, 0])
    # 壁: 2コースのとき3コースが、3コースのとき4コースが、まくり・まくり差しで勝った割合 [回数, 勝ち](外にまくられやすいか)
    # 検証(新しい4割 約2.2万R): 上位1割の選手が内にいると外のまくり系は予想より1.5〜2pt多く、下位1割なら1〜1.5pt少ない
    kabe = {2: collections.defaultdict(lambda: [0, 0]), 3: collections.defaultdict(lambda: [0, 0])}
    # 展示のクセ: レース内の展示タイムの速さ(z、速いほど+)の合計と回数。いつも展示タイムが出にくい選手は、展示が悪くても予想より残る
    # 検証(新しい4割 約2.2万R): 3連単の対数尤度 正確性重視 +0.0015±0.0008、補正なし +0.0021 など寄せ方すべてで良くなる
    exq = collections.defaultdict(lambda: [0.0, 0])
    # イン逃げとそれ以外で分けたコース別成績(2〜6コース): 逃げ [走, 2着, 3着]・逃げ以外 [走, 1着, 2着, 3着]
    # 検証(新しい4割 約2.2万R、展示のクセの上に): 3連単の対数尤度 補正なし +0.0010・正確性重視 +0.0006・決まり手から組む +0.0008 など寄せ方すべてで良くなる
    ncn = collections.defaultdict(lambda: [0, 0, 0])
    nco = collections.defaultdict(lambda: [0, 0, 0, 0])
    ngn = {c: [0, 0, 0] for c in range(2, 7)}
    ngo = {c: [0, 0, 0, 0] for c in range(2, 7)}
    # まくられたときの残し率: (選手, 自コース1〜5, まくった艇がいくつ外か1〜3) -> [回数, 2・3着に残った]
    # 外がまくり・まくり差しで勝ったレース。決まり手から組む出目で、残りにくい(死にやすい)選手の2・3着を少し下げる
    nkc = collections.defaultdict(lambda: [0, 0])
    # 進入の読み(data/model/shinnyu.json と組で使う)。全場
    #   sin[(選手,号艇)] [回数, 枠より内のコース]・stg[選手] 内に入ったときのコース1〜6・so6[選手] 1〜5号艇で [回数, 6コース]
    #   sds[選手] 1〜4号艇で外の艇に枠番以内へ入られたとき [回数, 枠より外に出た]
    sin = collections.defaultdict(lambda: [0, 0])
    stg = collections.defaultdict(lambda: [0] * 7)
    so6 = collections.defaultdict(lambda: [0, 0])
    sds = collections.defaultdict(lambda: [0, 0])
    g_in = [[0, 0] for _ in range(7)]
    g_tg = [[0] * 7 for _ in range(7)]
    g_o6 = [0, 0]
    g_ds = [0, 0]
    max_regno = 0
    # チルト跳ね(展示でチルト+1.0以上)と、号艇ごとの外付け(枠より外のコース)。チルトは直前情報(before・before_past・before_other)
    stj = collections.defaultdict(lambda: [0, 0])
    sob = collections.defaultdict(lambda: [0, 0])
    g_tj = [0, 0]
    g_ob = [[0, 0] for _ in range(7)]
    _bday = {}

    def before_of(day, code, no):
        if day not in _bday:
            _bday.clear()
            d = {}
            for sub in ("before_other", "before_past"):
                p_ = os.path.join(DATA, sub, f"{day:%Y}", f"{day:%Y%m%d}.json.gz")
                if os.path.exists(p_):
                    with gzip.open(p_, "rt", encoding="utf-8") as f_:
                        d.update(json.load(f_))
            bd = os.path.join(DATA, "before", f"{day:%Y%m%d}")
            if os.path.isdir(bd):
                for fn in os.listdir(bd):
                    try:
                        with open(os.path.join(bd, fn), encoding="utf-8") as f_:
                            d.setdefault(fn[:-5], json.load(f_))
                    except Exception:
                        pass
            _bday[day] = d
        return _bday[day].get(f"{code}_{int(no):02d}") or {}
    nkg = collections.defaultdict(lambda: [0, 0])
    prof = {}   # 選手の級別・支部・年齢など(出走表に載った一番新しい値)
    for date, code, race, ents, cat in races:
        km = race.get("kimarite")
        winner = next((e for e in ents if e.get("place") == 1), None)
        c1won = winner is not None and winner["course"] == 1
        sts = [st_value(e.get("st")) for e in ents]   # 6艇そろったレースだけ、STの中央値との差(スタート安定率・出遅れ率用)
        smed = (sorted(sts)[2] + sorted(sts)[3]) / 2 if len(ents) == 6 and all(x is not None for x in sts) and not any(e.get("status") for e in ents) else None
        exv = [(e["regno"], float(e["exh"])) for e in ents if e.get("exh")]
        if len(exv) >= 5:
            xs = [x for _, x in exv]
            mu = sum(xs) / len(xs)
            sd = (sum((x - mu) ** 2 for x in xs) / len(xs)) ** 0.5
            if sd > 0:
                for rg, x in exv:
                    exq[rg][0] += -(x - mu) / sd
                    exq[rg][1] += 1
        csn = {e["course"]: e for e in ents}
        bsn = {e.get("boat"): e for e in ents}
        if sorted(csn) == [1, 2, 3, 4, 5, 6] and sorted(k for k in bsn if k) == [1, 2, 3, 4, 5, 6]:
            for e in ents:
                max_regno = max(max_regno, int(e["regno"]))
            for b in range(1, 7):
                e = bsn[b]
                rg, c = e["regno"], e["course"]
                for a in (sin[(rg, b)], g_in[b]):
                    a[0] += 1
                    a[1] += int(c < b)
                if c < b:
                    stg[rg][c] += 1
                    g_tg[b][c] += 1
                if b <= 5:
                    for a in (so6[rg], g_o6):
                        a[0] += 1
                        a[1] += int(c == 6)
                if b <= 5:
                    for a in (sob[(rg, b)], g_ob[b]):
                        a[0] += 1
                        a[1] += int(c > b)
                tl = ((before_of(date if not isinstance(date, str) else dt.date.fromisoformat(date), code, race["no"]).get("entries") or {}).get(str(b)) or {}).get("tilt")
                if tl is not None:
                    for a in (stj[rg], g_tj):
                        a[0] += 1
                        a[1] += int(float(tl) >= 1)
                if b <= 4 and any(bsn[o]["course"] <= b for o in range(b + 1, 7)):
                    for a in (sds[rg], g_ds):
                        a[0] += 1
                        a[1] += int(c > b)
        if sorted(csn) == [1, 2, 3, 4, 5, 6] and winner is not None and km in ("まくり", "まくり差し"):
            wc = winner["course"]
            for c in range(max(1, wc - 3), wc):
                kept = int(csn[c].get("place") in (2, 3))
                a, g = nkc[(csn[c]["regno"], c, wc - c)], nkg[(c, wc - c)]
                a[0] += 1
                a[1] += kept
                g[0] += 1
                g[1] += kept
        if sorted(csn) == [1, 2, 3, 4, 5, 6] and winner is not None:
            nige = winner is csn[1] and km == "逃げ"
            for c in range(2, 7):
                pl = csn[c].get("place")
                a, g = (ncn[(csn[c]["regno"], c)], ngn[c]) if nige else (nco[(csn[c]["regno"], c)], ngo[c])
                xs = [1, int(pl == 2), int(pl == 3)] if nige else [1, int(pl == 1), int(pl == 2), int(pl == 3)]
                for i, x in enumerate(xs):
                    a[i] += x
                    g[i] += x
        if code != "02":
            csx = {e["course"]: e for e in ents}
            if sorted(csx) == [1, 2, 3, 4, 5, 6] and winner is not None:
                for c in (2, 3):
                    k = kabe[c][csx[c]["regno"]]
                    k[0] += 1
                    k[1] += int(winner is csx[c + 1] and km in ("まくり", "まくり差し"))
            stc = {e["course"]: st_value(e.get("st")) for e in ents}
            if sorted(stc) == [1, 2, 3, 4, 5, 6] and all(v is not None for v in stc.values()):
                for e in ents:
                    c = e["course"]
                    if c >= 2 and stc[c - 1] - stc[c] < 0.05 - 1e-9:
                        a = arm[e["regno"]]
                        a[0] += 1
                        a[1] += int(e is winner and km in ("まくり", "まくり差し"))
        for e in ents:
            oth = tuple((o["course"], o.get("place")) for o in ents if o is not e)
            hist.setdefault(e["regno"], []).append((
                date, code, e["course"], e.get("place"),
                km if e.get("place") == 1 and km else None,
                km if e["course"] == 1 and winner is not None and winner is not e and km else None,
                e["course"] >= 2 and c1won, cat, e.get("st"), oth, e.get("status"), e.get("boat"),
                round(st_value(e.get("st")) - smed, 3) if smed is not None else None))
            if e.get("name"):
                names[e["regno"]] = e["name"]

            vc = venues_count.setdefault(e["regno"], {})
            vc[code] = vc.get(code, 0) + 1
            if code in VENUES and e.get("motor_no") is not None:
                motors.setdefault(code, {}).setdefault(e["motor_no"], []).append(
                    (date, POINTS.get(e.get("place"), 0), e.get("place")))

    # 級別・支部・年齢など: 5場の出走表(data/races)に載った一番新しい値
    for p in sorted(glob.glob(os.path.join(DATA, "races", "*", "*.json"))):
        try:
            with open(p, encoding="utf-8") as f:
                dd = json.load(f)
        except Exception:
            continue
        ds = os.path.basename(p)[:8]
        ds = f"{ds[:4]}-{ds[4:6]}-{ds[6:]}"
        for code, v in (dd.get("venues") or {}).items():
            for race in (v.get("races") or {}).values():
                for e in race.get("entries") or []:
                    if e.get("regno") and (e.get("class") or e.get("branch")):
                        prof[e["regno"]] = {"date": ds, "class": e.get("class"), "branch": e.get("branch"), "age": e.get("age"),
                                            "weight": e.get("weight"), "nat_win": e.get("nat_win"), "nat_2": e.get("nat_2")}

    # ---- 選手(直近1年)
    year_ago = last - dt.timedelta(days=365)
    rperiod = {**period, "from": (year_ago + dt.timedelta(days=1)).isoformat()}
    # 決まり手率(全期間・全場、少ない選手は全体の率に寄せる)
    kc = {regno: kim_counts(recs) for regno, recs in hist.items()}
    g1 = np.sum([v[0] for v in kc.values()], axis=0)
    gk = {k: np.sum([v[1][k] for v in kc.values()], axis=0) for k in range(2, 7)}
    arm_g = sum(a[1] for a in arm.values()) / max(sum(a[0] for a in arm.values()), 1)
    def lg(p):
        p = min(max(p, 1e-6), 1 - 1e-6)
        return math.log(p / (1 - p))

    def nige_dev(regno, c):
        a, b, gn, go = ncn[(regno, c)], nco[(regno, c)], ngn[c], ngo[c]
        pn2 = (a[1] + 20 * (gn[1] + 1) / (gn[0] + 2)) / (a[0] + 20)
        po1 = (b[1] + 20 * (go[1] + 1) / (go[0] + 2)) / (b[0] + 20)
        po2 = (b[2] + 20 * (go[2] + 1) / (go[0] + 2)) / (b[0] + 20)
        gall = max(gn[0] + go[0], 1)
        n_all = a[0] + b[0]
        pa1 = (b[1] + 20 * go[1] / gall) / (n_all + 20)
        pa2 = (a[1] + b[2] + 20 * (gn[1] + go[2]) / gall) / (n_all + 20)
        return [round(lg(pn2) - lg(pa2), 4), round(lg(po1) - lg(pa1), 4), round(lg(po2) - lg(pa2), 4)]

    def noko_dev(regno, c):
        num = den = kept = 0
        for d in (1, 2, 3):
            a, g = nkc[(regno, c, d)], nkg[(c, d)]
            if not a[0] or not g[0]:
                continue
            gp = (g[1] + 1) / (g[0] + 2)
            num += a[0] * (lg((a[1] + 20 * gp) / (a[0] + 20)) - lg(gp))
            den += a[0]
            kept += a[1]
        return [round(num / den, 4) if den else 0, den, round(kept / den, 4) if den else None]

    kabe_g = {c: sum(a[1] for a in kabe[c].values()) / max(sum(a[0] for a in kabe[c].values()), 1) for c in (2, 3)}

    def shrink(cnt, g):
        return [round((cnt[1 + i] + KIM_M * g[1 + i] / g[0]) / (cnt[0] + KIM_M), 4) for i in range(3)]
    fd = {k: {str(c): [0.0, 0] for c in range(7)} for k in ("f1", "f2")}
    rindex = []   # 選手検索用: [登番, 名前, 級別, 支部, 年齢, 最後に走った日, 直近1年の出走数]
    # SGの出場歴(2023/11以降、全場): 開催グレード(data/grades)でSGの日を拾い、同じ場で3日以内に続く日を1節とする
    grades = {}
    for gp in glob.glob(os.path.join(DATA, "grades", "*.json")):
        try:
            with open(gp, encoding="utf-8") as f:
                for gcode, days in json.load(f).items():
                    for ds, gi in days.items():
                        if (gi or {}).get("grade") == "SG":
                            grades[(gcode, ds)] = gi.get("title") or ""
        except Exception:
            pass

    def sg_series(recs):
        ser = []
        # SGの日でも全員女子のレース(G2レディースCC)は女子戦扱いなので数えない
        for d, c in sorted({(r[0], r[1]) for r in recs if (r[1], r[0].isoformat()) in grades and r[7] == "sgg1"}):
            if ser and ser[-1][0] == c and (d - ser[-1][2]).days <= 3:
                ser[-1][2] = d
            else:
                ser.append([c, d, d])
        return [[c, a.isoformat()] for c, a, _ in ser]

    for regno, recs in hist.items():
        recs1y = [r for r in recs if r[0] > year_ago]
        if not recs1y:
            continue  # 直近1年に走っていない選手は作らない
        rr = {"regno": regno, "name": names.get(regno, ""), "period": rperiod,
              "last": recs[-1][0].isoformat(), "prof": prof.get(regno),
              # 直近の出走(新しい順20走): [日付, 場, コース, 着, ST, 枠, 状態]
              "recent": [[r[0].isoformat(), ALL_VENUES.get(r[1], r[1]), r[2], r[3], r[8], r[11], r[10]] for r in recs[-20:][::-1]],
              "venues": {ALL_VENUES.get(k, k): n for k, n in sorted(collections.Counter(r[1] for r in recs1y).items(), key=lambda x: -x[1])},
              "female": any(r[7] == "women" for r in recs1y),
              "sheet": {cat: sheet(rs) for cat in CATS
                        for rs in [[r for r in recs1y if in_cat(cat, r[7])]] if rs},
              "bycourse": bycourse(recs, last),
              "fst": f_state(recs, dt.datetime.now(JST).date()),
              # SGの節(2023/11以降): [場, 初日]。出目確率の「SG初出場」の補正に使う
              "sg": sg_series(recs),
              # 5場それぞれを最後に走った日(初日の想定STの「久しぶりか」に使う)
              "lastv": {c: max(r[0] for r in recs if r[1] == c).isoformat() for c in VENUES if any(r[1] == c for r in recs)},
              "kim": {"c1": {"n": kc[regno][0][0], "rate": shrink(kc[regno][0], g1)},
                      **{str(k): {"n": kc[regno][1][k][0], "rate": shrink(kc[regno][1][k], gk[k])} for k in range(2, 7)}},
              # 腕 [率(全体へ40走分寄せる), 揃ったレース数, 全体の率]
              "arm": [round((arm[regno][1] + KIM_M * arm_g) / (arm[regno][0] + KIM_M), 4), arm[regno][0], round(arm_g, 4)],
              # 壁 [2コースの率(全体へ40走分寄せる), 2コースの回数, 3コースの率, 3コースの回数, 全体の率(2), 全体の率(3)]
              "kabe": [round((kabe[2][regno][1] + KIM_M * kabe_g[2]) / (kabe[2][regno][0] + KIM_M), 4), kabe[2][regno][0],
                       round((kabe[3][regno][1] + KIM_M * kabe_g[3]) / (kabe[3][regno][0] + KIM_M), 4), kabe[3][regno][0],
                       round(kabe_g[2], 4), round(kabe_g[3], 4)],
              # コースごとの全期間の成績 [走, 1着, 3着内](コース1〜6)。市場のオッズに材料を足す見込み(pred.js の mixBets)の得意コースに使う
              "capt": [[sum(1 for r in recs if r[2] == c), sum(1 for r in recs if r[2] == c and r[3] == 1), sum(1 for r in recs if r[2] == c and r[3] in (1, 2, 3))] for c in range(1, 7)],
              # 展示のクセ [いつもの展示の速さ(10走分0へ寄せる、+なら速い), 回数]
              "exq": [round(exq[regno][0] / (exq[regno][1] + 10), 4), exq[regno][1]],
              # コースごとの [逃げのときの2着・逃げ以外の1着・逃げ以外の2着] の、分けない率との差(ロジット、20走分寄せる)
              "nige": {str(c): nige_dev(regno, c) for c in range(2, 7)},
              # まくられたときの残し率 コースごと [全体との差(ロジット、外の数ごとに20走分寄せて回数で平均), 回数, 残った割合]
              "nokoshi": {str(c): noko_dev(regno, c) for c in range(1, 6)},
              # 進入の読み [号艇1〜6ごとの [回数, 枠より内], 内に入ったときのコース1〜6, [1〜5号艇の回数, 6コース], [入られた回数, 外に出た]]
              "shin": [[sin[(regno, b)] for b in range(1, 7)], stg[regno][1:], so6[regno], sds[regno], stj[regno], [sob[(regno, b)] for b in range(1, 6)]]}
        with open(os.path.join(DATA, "stats", "racers", f"{regno}.json"), "w", encoding="utf-8") as f:
            json.dump(rr, f, ensure_ascii=False, separators=(",", ":"))
        pf = rr["prof"] or {}
        rindex.append([regno, rr["name"], pf.get("class"), pf.get("branch"), pf.get("age"), rr["last"], len(recs1y)])
        for c, d in rr["fst"]["st"].items():  # F持ちで平均STがどれだけ遅くなるか(選手ごとの差を本数で重み付け)
            if d.get("n", [0, 0])[1] >= 10:
                for k in ("f1", "f2"):
                    if k in d:
                        fd[k][c][0] += (d[k][0] - d["n"][0]) * d[k][1]
                        fd[k][c][1] += d[k][1]
    with open(os.path.join(DATA, "stats", "shin_g.json"), "w", encoding="utf-8") as f:   # 進入の読みの全体の値
        json.dump({"in": g_in, "tg": g_tg, "o6": g_o6, "ds": g_ds, "tj": g_tj, "ob": g_ob, "max_regno": max_regno}, f, separators=(",", ":"))
    with open(os.path.join(DATA, "stats", "racer_index.json"), "w", encoding="utf-8") as f:
        json.dump({"period": rperiod, "racers": sorted(rindex)}, f, ensure_ascii=False, separators=(",", ":"))
    print(f"選手検索 {len(rindex)}人")
    fdelta = {k: {c: round(x[0] / x[1], 4) if x[1] else None for c, x in v.items()} for k, v in fd.items()}
    with open(os.path.join(DATA, "stats", "fdelta.json"), "w", encoding="utf-8") as f:
        json.dump({"period": period, "delta": fdelta, "n": {k: {c: x[1] for c, x in v.items()} for k, v in fd.items()}}, f, ensure_ascii=False)
    print("F持ちの遅れ", fdelta)

    # ---- 前付け(枠番 → 進入コース)。直近1年・全場。前付けする選手だけ data/stats/maetsuke.json に
    mae = {}
    for regno, recs in hist.items():
        recs1y = [r for r in recs if r[0] > year_ago and r[11] and r[2] and 1 <= r[2] <= 6]
        if len(recs1y) < 10:
            continue
        m = [[0] * 7 for _ in range(7)]   # m[枠][コース]
        for r in recs1y:
            m[r[11]][r[2]] += 1
        n_out = sum(sum(m[b]) for b in range(2, 7))
        n_mae = sum(m[b][c] for b in range(2, 7) for c in range(1, b))
        if n_out < 5 or n_mae / n_out < 0.05:
            continue
        mae[regno] = {"name": names.get(regno, ""), "n": n_out, "rate": round(n_mae / n_out, 3),
                      "m": {str(b): m[b][1:] for b in range(1, 7) if sum(m[b])}}
    with open(os.path.join(DATA, "stats", "maetsuke.json"), "w", encoding="utf-8") as f:
        json.dump({"period": rperiod, "racers": mae}, f, ensure_ascii=False, separators=(",", ":"))
    print(f"前付けする選手 {len(mae)}人")

    # ---- モーター
    starts = motor_starts()
    mout = {"period": period, "venues": {}}
    for code, ms in motors.items():
        start = dt.date.fromisoformat(starts[code]) if code in starts else first
        spans = {"1m": last - dt.timedelta(days=30), "3m": last - dt.timedelta(days=91),
                 "6m": last - dt.timedelta(days=182), "all": start}
        res = {}
        for no, recs in ms.items():
            res[str(no)] = {}
            for key, since in spans.items():
                rs = [r for r in recs if r[0] >= max(since, start)]
                if rs:
                    res[str(no)][key] = {"n": len(rs), "pts": sum(r[1] for r in rs),
                                         "p1": sum(r[2] == 1 for r in rs), "p2": sum(r[2] == 2 for r in rs),
                                         "p3": sum(r[2] == 3 for r in rs)}
        # 入れ替え後に何節目か(開催日が2日以上あいたら次の節)。3節目までは画面に「新」を出す
        held = sorted({d for d, c, *_ in races if c == code and d >= start})
        setsu = 0
        for j, d in enumerate(held):
            if j == 0 or (d - held[j - 1]).days > 1:
                setsu += 1
        mout["venues"][code] = {"start": start.isoformat(), "setsu": setsu, "last": held[-1].isoformat() if held else None, "motors": res}
    with open(os.path.join(DATA, "stats", "motors.json"), "w", encoding="utf-8") as f:
        json.dump(mout, f, ensure_ascii=False, separators=(",", ":"))

    print(f"集計: {period['from']}〜{period['to']} {len(races)}レース"
          f"(グレード判明 {period['graded']})、選手 {len(hist)}人")


if __name__ == "__main__":
    main()
