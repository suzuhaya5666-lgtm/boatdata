#!/usr/bin/env python3
"""決まり手ごとの2着・3着の並び(出目確率の決まり手補正用)。

  python scripts/kim_table.py [--out data/model/kim_table.json]

data/races の結果(kimarite と entries[].course・place)から、
1着のコース × 決まり手 ごとに、(2着のコース, 3着のコース) の回数を数える。
「1着のコースだけ」の回数も持ち、画面ではその比を出目確率の2・3着に掛ける。
"""
import argparse
import collections
import glob
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIMS = ["逃げ", "差し", "まくり", "まくり差し", "抜き", "恵まれ"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "model", "kim_table.json"))
    a = ap.parse_args()
    by = collections.defaultdict(collections.Counter)    # "c|決まり手" -> {"b-c": 回数}
    first = collections.defaultdict(collections.Counter)  # "c" -> {"b-c": 回数}
    kim_n = collections.defaultdict(collections.Counter)  # "c" -> {決まり手: 回数}
    days = []
    for f in sorted(glob.glob(os.path.join(ROOT, "data", "races", "*", "*.json"))):
        days.append(os.path.basename(f)[:8])
        for v in json.load(open(f, encoding="utf-8"))["venues"].values():
            for r in v["races"].values():
                k = r.get("kimarite")
                E = r.get("entries") or []
                if k not in KIMS or len(E) != 6:
                    continue
                pos = {e.get("place"): e.get("course") for e in E if e.get("place")}
                if not all(pos.get(p) in range(1, 7) for p in (1, 2, 3)):
                    continue
                c1, key = pos[1], f"{pos[2]}-{pos[3]}"
                by[f"{c1}|{k}"][key] += 1
                first[str(c1)][key] += 1
                kim_n[str(c1)][k] += 1
    out = {"from": days[0], "to": days[-1], "m": 20,
           "first": {c: dict(v) for c, v in first.items()},
           "kim": {c: dict(v) for c, v in kim_n.items()},
           "by": {k: dict(v) for k, v in by.items()}}
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fp:
        json.dump(out, fp, ensure_ascii=False, separators=(",", ":"))
    print({c: dict(v) for c, v in sorted(kim_n.items())})


if __name__ == "__main__":
    main()
