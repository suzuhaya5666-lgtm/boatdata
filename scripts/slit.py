#!/usr/bin/env python3
"""スリットの形(各コースのスタートタイミングの差)ごとに、コース別の成績を集計する。

  python scripts/slit.py [--from 20231101] [--to 20261130] [--out data/stats/slit.json]

data/races の本番のST(entries[].st)と進入コース(entries[].course)を使う。
6艇がそろい、F・L・欠場がないレースだけ。
基準は6艇のSTの中央値(真ん中の2艇の平均)。各艇の差 d = ST − 基準 で、
  |d| < 0.05      → 並び(横一線)
  0.05 ≤ |d| < 0.11 → 半艇身(のぞく / 凹む)
  |d| ≥ 0.11      → 1艇身以上(のぞく / 凹む)
形の名前は「のぞく艇・凹む艇のコース」で、例: 「4のぞく」「3凹む」「1凹む・4のぞく」「全艇並び」。
大きさまで分けた形(例: 4が1艇身のぞく)も別に数える。
本番のSTはスリット通過の時刻なので、スリット写真の見た目(行き足・伸び)とは少し違う。
"""
import argparse
import collections
import glob
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NEAR, HALF = 0.05, 0.11


def st_of(s):
    if s is None or not re.fullmatch(r"0?\.\d\d", str(s)):
        return None
    return float(s)


def level(d):
    a = abs(d)
    if a < NEAR - 1e-9:
        return 0
    return (1 if a < HALF - 1e-9 else 2) * (-1 if d < 0 else 1)   # 負 = のぞく(早い)


def name(lv, detail=False):
    nz = [c for c in range(1, 7) if lv[c]]
    if not nz:
        return "全艇並び"
    if detail:
        mag = lambda c: "半艇身" if abs(lv[c]) == 1 else "1艇身"
        return "・".join(f"{c}{mag(c)}{'のぞく' if lv[c] < 0 else '凹む'}" for c in nz)
    ahead = "".join(str(c) for c in nz if lv[c] < 0)
    behind = "".join(str(c) for c in nz if lv[c] > 0)
    return "・".join(x for x in (f"{ahead}のぞく" if ahead else "", f"{behind}凹む" if behind else "") if x)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="frm", default="")
    ap.add_argument("--to", default="99999999")
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "stats", "slit.json"))
    ap.add_argument("--table", default=os.path.join(ROOT, "data", "model", "slit_table.json"),
                    help="出目確率の画面と予想(pred.js)が使う形の表。キーは1〜6コースの段階(-2=1艇身のぞく … 2=1艇身凹む)をカンマでつないだもの")
    a = ap.parse_args()
    tbl = {"shape": collections.defaultdict(lambda: [0] * 7), "detail": collections.defaultdict(lambda: [0] * 7)}
    # 形(のぞく・凹むだけ) × 1着のコース ごとの、決まり手と(2着,3着)の並び。手動のスリット予想で2・3着と予想決まり手を動かすのに使う
    kimc = collections.defaultdict(collections.Counter); pairc = collections.defaultdict(collections.Counter)
    auto4 = collections.defaultdict(lambda: [0] * 7)   # 1〜4コースの形(のぞく・並び・凹む)ごとの [レース数, 1着1〜6コースの回数]。自動のスリット予想用
    agg = {"shape": collections.defaultdict(lambda: {"n": 0, "w": [0] * 7, "r2": [0] * 7, "r3": [0] * 7, "venues": collections.Counter()}),
           "detail": collections.defaultdict(lambda: {"n": 0, "w": [0] * 7, "r2": [0] * 7, "r3": [0] * 7, "venues": collections.Counter()})}
    total, days = 0, []
    for f in sorted(glob.glob(os.path.join(ROOT, "data", "races", "*", "*.json"))):
        k = os.path.basename(f)[:8]
        if not (a.frm <= k <= a.to):
            continue
        days.append(k)
        for code, v in json.load(open(f, encoding="utf-8"))["venues"].items():
            for r in v["races"].values():
                E = r.get("entries") or []
                if len(E) != 6 or any(e.get("status") for e in E):
                    continue
                by = {e.get("course"): e for e in E}
                if sorted(by) != [1, 2, 3, 4, 5, 6]:
                    continue
                st = {c: st_of(by[c].get("st")) for c in by}
                pl = {c: by[c].get("place") for c in by}
                if any(x is None for x in st.values()) or sorted(p for p in pl.values() if p)[:3] != [1, 2, 3]:
                    continue
                s = sorted(st.values())
                base = (s[2] + s[3]) / 2
                lv = {c: level(st[c] - base) for c in st}
                total += 1
                pos = {pl[c]: c for c in pl if pl[c]}
                skey = ",".join(str((lv[c] > 0) - (lv[c] < 0)) for c in range(1, 7))
                a4 = auto4[",".join(skey.split(",")[:4])]
                a4[0] += 1
                a4[pos[1]] += 1
                if all(x in pos for x in (1, 2, 3)):
                    kimc[f"{skey}|{pos[1]}"][r.get("kimarite") or "その他"] += 1
                    pairc[f"{skey}|{pos[1]}"][f"{pos[2]}-{pos[3]}"] += 1
                for kind, key in (("shape", ",".join(str((lv[c] > 0) - (lv[c] < 0)) for c in range(1, 7))), ("detail", ",".join(str(lv[c]) for c in range(1, 7)))):
                    t = tbl[kind][key]
                    t[0] += 1
                    for c in range(1, 7):
                        t[c] += pl[c] == 1
                for kind, nm in (("shape", name(lv)), ("detail", name(lv, True))):
                    g = agg[kind][nm]
                    g["n"] += 1
                    g["venues"][code] += 1
                    for c in range(1, 7):
                        p = pl[c] or 9
                        g["w"][c] += p == 1
                        g["r2"][c] += p <= 2
                        g["r3"][c] += p <= 3
    out = {"from": days[0] if days else None, "to": days[-1] if days else None, "races": total,
           "rule": {"base": "6艇のSTの中央値", "near": NEAR, "half": HALF}}
    for kind in agg:
        out[kind] = {nm: {"n": g["n"], "win": g["w"][1:], "top2": g["r2"][1:], "top3": g["r3"][1:], "venues": dict(g["venues"])}
                     for nm, g in sorted(agg[kind].items(), key=lambda x: -x[1]["n"])}
    allw = [sum(v[c] for v in tbl["shape"].values()) for c in range(1, 7)]
    table = {"from": out["from"], "to": out["to"], "races": total, "near": NEAR, "half": HALF, "m": 30,
             "win": [x / total for x in allw],
             # 自動の仮想スリット: 想定ST(予報スリットと同じ)の中央値との差 × b に、ばらつき sd を乗せて形の確率を出す。重み w で出目確率へ
             "auto": {"b": 0.43, "sd": 0.047, "w": 0.25, "n": 300},
             "shape": dict(tbl["shape"]), "detail": {k: v for k, v in tbl["detail"].items() if v[0] >= 10},
             "kim": {k: dict(v) for k, v in kimc.items() if sum(v.values()) >= 5},
             "auto4": dict(auto4),
             "pair": {k: dict(v) for k, v in pairc.items() if sum(v.values()) >= 5}}
    os.makedirs(os.path.dirname(a.table), exist_ok=True)
    with open(a.table, "w", encoding="utf-8") as fp:
        json.dump(table, fp, ensure_ascii=False, separators=(",", ":"))
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fp:
        json.dump(out, fp, ensure_ascii=False, separators=(",", ":"))
    print("races", total, "shapes", len(out["shape"]), "detail", len(out["detail"]))


if __name__ == "__main__":
    main()
