#!/usr/bin/env python3
"""画面の「スリット予想（自分で予想する）」で選んだ形と、「攻め手予想」で選んだ攻め手を保存する(.github/workflows/slitpick.yml から呼ばれる)。

攻め手(--kind attack)は data/atkpick/YYYYMMDD.json に、{"type": "start"(スタートの攻め手)/"turn"(1マークの攻め手), "a": 攻め手
(スタートは 0=なし・2〜5、1マークは 2〜6), "t": 1マークの攻め方(まくり・まくり差し・差し), "w": 自信度(1マークは決まり手補正の見込み),
"why": [理由...], "phase", "at", "saved"} を足していく。--extra に {"type": "start", "a": 3, "why": ["伸びが良い"]} の形で渡す。空なら取り消し。

data/slitpick/YYYYMMDD.json に、場_レース番号 ごとの保存の履歴として足していく。
  {"07_5": [{"lv": [0, 1, -1, -1, 0, 0], "w": 1, "phase": "post", "at": "2026-12-12T10:31:05+09:00", "saved": "..."}]}
lv は 1〜6コースの段階(-2=大のぞく -1=のぞく 0=並び 1=凹む 2=大凹む)。w は自信度(重み)。phase は pre(展示前)/post(展示後)。
at は画面で保存を押した時刻、saved はこちらで書いた時刻。締切より前に押したものだけを集計に使う(scripts/slitpick_check.py)。
lv が空のときは、そのレースの保存を取り消す(履歴に cancel として残す)。

  python scripts/slitpick.py --date 20261212 --venue 07 --race 5 --lv 0,1,-1,-1,0,0 --w 1 --phase post --at 2026-12-12T10:31:05+09:00
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")

JST = dt.timezone(dt.timedelta(hours=9))


def run(*a):
    return subprocess.run(list(a), capture_output=True, text=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--venue", required=True)
    ap.add_argument("--race", required=True)
    ap.add_argument("--lv", default="")
    ap.add_argument("--w", default="1")
    ap.add_argument("--phase", default="")
    ap.add_argument("--at", default="")
    ap.add_argument("--kind", default="slit")
    ap.add_argument("--extra", default="")
    a = ap.parse_args()
    if not re.fullmatch(r"\d{8}", a.date) or not re.fullmatch(r"\d{2}", a.venue) or not re.fullmatch(r"\d{1,2}", a.race):
        sys.exit(f"入力が正しくありません: {a.date} {a.venue} {a.race}")
    now = dt.datetime.now(JST).isoformat(timespec="seconds")
    rec = {"at": a.at[:40] or now, "saved": now}
    kind = "attack" if a.kind == "attack" else "slit"
    if kind == "attack":
        ex = json.loads(a.extra) if a.extra.strip() else None
        if ex:
            atk = int(ex.get("a"))
            ty = "turn" if ex.get("type") == "turn" else "start"
            if (ty == "start" and atk not in (0, 2, 3, 4, 5)) or (ty == "turn" and atk not in (2, 3, 4, 5, 6)):
                sys.exit(f"攻め手が正しくありません: {atk}")
            if ty == "turn" and ex.get("t") not in ("まくり", "まくり差し", "差し"):
                sys.exit(f"攻め方が正しくありません: {ex.get('t')}")
            w = float(a.w)
            if not 0 < w <= 10:
                sys.exit(f"重みが正しくありません: {a.w}")
            why = [str(x)[:20] for x in (ex.get("why") or [])][:15]
            rec.update({"type": ty, "a": atk, "w": w, "why": why, "phase": a.phase if a.phase in ("pre", "post") else ""})
            if ty == "turn":
                rec["t"] = ex["t"]
        else:
            rec["cancel"] = True
    elif a.lv.strip():
        lv = [int(x) for x in a.lv.split(",")]
        if len(lv) != 6 or any(x not in (-2, -1, 0, 1, 2) for x in lv):
            sys.exit(f"形が正しくありません: {a.lv}")
        w = float(a.w)
        if not 0 < w <= 10:
            sys.exit(f"重みが正しくありません: {a.w}")
        rec.update({"lv": lv, "w": w, "phase": a.phase if a.phase in ("pre", "post") else ""})
    else:
        rec["cancel"] = True
    path = os.path.join(DATA, "atkpick" if kind == "attack" else "slitpick", f"{a.date}.json")
    key = f"{a.venue}_{int(a.race)}"
    for n in range(5):
        run("git", "pull", "--rebase", "-q")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        d.setdefault(key, []).append(rec)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
        run("git", "add", path)
        if run("git", "diff", "--cached", "--quiet").returncode == 0:
            return
        run("git", "commit", "-q", "-m", f"{'攻め手予想' if kind == 'attack' else 'スリット予想'} {a.date} {a.venue} {int(a.race)}R")
        if run("git", "push", "-q").returncode == 0:
            print("保存しました", key, rec)
            return
        # ぶつかったら自分のコミットを捨てて読み直し、もう一度足す
        run("git", "reset", "-q", "--hard", "HEAD~1")
        time.sleep(3 + n * 2)
    sys.exit("保存に失敗しました")


if __name__ == "__main__":
    main()
