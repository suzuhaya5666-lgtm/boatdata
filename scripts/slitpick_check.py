#!/usr/bin/env python3
"""自分のスリット予想(data/slitpick)を、レース後の本番STの形と照らして集計する。

・締切より前に押した保存の、最後のもの(取り消しなら数えない)をそのレースの読みにする
  (画面で押した時刻 at が締切前で、こちらで書いた時刻 saved が at から15分以内のもの)
・形はスリットの表(scripts/slit.py)と同じ: 6艇の本番STの真ん中との差で 0.05秒未満=並び、それより早い=のぞく、遅い=凹む
  (大のぞく・大凹むは、のぞく・凹むとして数える)
・比べる相手: 「全部並び」と読んだ場合
・4コースの差し・まくり差しが決まりやすい形(1〜4コースの形で、過去の表で普段の2倍以上)を読んだときに、実際に4の差し系が決まったか

攻め手予想(data/atkpick)も同じように集計する(attack)。攻め手は scripts/attack.py と同じ決め方
(本番のスリットで、すぐ内の艇より0.05秒以上早く出た艇。2〜5コース。複数なら内との差が一番大きい艇。いなければ なし=0)。
・自分の読みの当たり、いつも「なし」と読んだ場合、読んだ攻め手ごと・理由ごとの当たり
・自動の攻め手予想(保存した予想 data/pred の post.atk)の当たり: 一番ありそうな攻め手、普段の1.5倍以上と出たコースが本当に攻め手になった割合

  python scripts/slitpick_check.py   →  data/stats/slitpick.json
"""
import collections
import glob
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(DATA, "stats", "slitpick.json")


def st_of(s):
    if s is None or not re.fullmatch(r"0?\.\d\d", str(s)):
        return None
    return float(s)


def shape_of(race):
    by = {e.get("course"): e for e in race.get("entries") or []}
    if sorted(k for k in by if k) != [1, 2, 3, 4, 5, 6]:
        return None
    st = {c: st_of(by[c].get("st")) for c in range(1, 7)}
    if any(x is None for x in st.values()):
        return None
    s = sorted(st.values())
    base = (s[2] + s[3]) / 2
    return [0 if abs(st[c] - base) < 0.05 - 1e-9 else (-1 if st[c] < base else 1) for c in range(1, 7)]


def attack_of(race):
    by = {e.get("course"): e for e in race.get("entries") or []}
    st = {c: st_of(by[c].get("st")) if c in by else None for c in range(1, 7)}
    if any(x is None for x in st.values()):
        return None
    cand = {c: st[c - 1] - st[c] for c in range(2, 6) if st[c - 1] - st[c] >= 0.05 - 1e-9}
    return max(cand, key=lambda c: (cand[c], -c)) if cand else 0


def valid_last(hist, hd, dl):
    ok = [h for h in hist if (h.get("at") or "")[11:16] < dl and (h.get("at") or "")[:10].replace("-", "") == hd]
    ok = [h for h in ok if not h.get("saved") or h["saved"][:16] <= (h["at"][:11] + _plus(h["at"][11:16], 15))]
    return None if not ok or ok[-1].get("cancel") else ok[-1]


def day_of(hd):
    try:
        with open(os.path.join(DATA, "races", hd[:4], f"{hd}.json"), encoding="utf-8") as fp:
            return json.load(fp)
    except (OSError, ValueError):
        return None


def pred_attack(hd, code, no, c):
    """保存した予想(展示後があれば展示後)で、そのコースの艇が1着になる確率。攻めて勝つ確率は保存していないので、1着の確率で比べる"""
    try:
        with open(os.path.join(DATA, "pred", hd, f"{code}.json"), encoding="utf-8") as f:
            slot = (json.load(f).get("races") or {}).get(str(no)) or {}
    except (OSError, ValueError):
        return None
    p = (slot.get("post") or slot.get("pre") or {})
    order, w = p.get("order") or "", p.get("win") or {}
    if len(order) >= c and order[c - 1] in w:   # win は艇番ごと、order は1〜6コースの艇番
        return float(w[order[c - 1]])
    return None


def attack_stats():
    try:
        with open(os.path.join(DATA, "model", "attack.json"), encoding="utf-8") as f:
            am = json.load(f)
        tot = sum(am["count"])
        base = {c: am["count"][j] / tot for j, c in enumerate(am["cls"])}
    except (OSError, ValueError, KeyError):
        am, base = None, {}
    rows, turn = [], []
    for f in sorted(glob.glob(os.path.join(DATA, "atkpick", "*.json"))):
        hd = os.path.basename(f)[:8]
        day = day_of(hd)
        try:
            with open(f, encoding="utf-8") as fp:
                picks = json.load(fp)
        except (OSError, ValueError):
            continue
        if not day:
            continue
        for key, hist in picks.items():
            code, no = key.split("_")
            race = day.get("venues", {}).get(code, {}).get("races", {}).get(str(int(no)))
            if not race:
                continue
            pick = valid_last(hist, hd, race.get("deadline") or "99:99")
            if pick is None or pick.get("a") is None:
                continue
            win = next((e for e in race["entries"] if e.get("place") == 1), None)
            if pick.get("type") == "turn":   # 1マークの攻め手: その艇がその決まり手で勝ったか、攻めて勝ったか
                if win is None:
                    continue
                turn.append({"date": hd, "venue": code, "race": int(no), "phase": pick.get("phase", ""), "a": pick["a"], "t": pick.get("t"),
                             "why": pick.get("why") or [], "win_course": win.get("course"), "kimarite": race.get("kimarite") or "",
                             "pred": pred_attack(hd, code, int(no), pick["a"])})
                continue
            act = attack_of(race)
            if act is None:
                continue
            rows.append({"date": hd, "venue": code, "race": int(no), "phase": pick.get("phase", ""), "w": pick.get("w"),
                         "a": pick["a"], "act": act, "why": pick.get("why") or [], "win_course": win.get("course") if win else None,
                         "kimarite": race.get("kimarite") or ""})
    out = {"races": len(rows), "by_phase": {}, "rows": rows[-500:]}
    for ph in ("all", "pre", "post"):
        rr = [r for r in rows if ph == "all" or r["phase"] == ph]
        if not rr:
            continue
        n = len(rr)
        by_pick = []
        for a in (0, 2, 3, 4, 5):
            s = [r for r in rr if r["a"] == a]
            by_pick.append({"a": a, "n": len(s), "hit": round(sum(r["act"] == a for r in s) / len(s) * 100, 1) if s else None,
                            "base": round(base.get(a, 0) * 100, 1)})
        why = {}
        for r in rr:
            for w in r["why"]:
                why.setdefault(w, []).append(r)
        out["by_phase"][ph] = {"races": n, "hit": round(sum(r["a"] == r["act"] for r in rr) / n * 100, 1),
                               "none_hit": round(sum(r["act"] == 0 for r in rr) / n * 100, 1), "by_pick": by_pick,
                               "by_why": [{"why": w, "n": len(s), "hit": round(sum(r["a"] == r["act"] for r in s) / len(s) * 100, 1)}
                                          for w, s in sorted(why.items(), key=lambda x: -len(x[1]))]}
    if turn:
        n = len(turn)
        ok = [r for r in turn if r["pred"] is not None]
        out["turn"] = {"races": n, "hit": round(sum(r["win_course"] == r["a"] and r["kimarite"] == r["t"] for r in turn) / n * 100, 1),
                       "atk_hit": round(sum(r["win_course"] == r["a"] and r["kimarite"] in ("差し", "まくり", "まくり差し") for r in turn) / n * 100, 1),
                       "pred": round(sum(r["pred"] for r in ok) / len(ok) * 100, 1) if ok else None,
                       "by_why": [{"why": w, "n": len(s), "atk_hit": round(sum(r["win_course"] == r["a"] and r["kimarite"] in ("差し", "まくり", "まくり差し") for r in s) / len(s) * 100, 1)}
                                  for w, s in sorted({w: [r for r in turn if w in r["why"]] for r in turn for w in r["why"]}.items(), key=lambda x: -len(x[1]))],
                       "rows": turn[-300:]}
    # 自動の攻め手予想(保存した予想の post.atk)
    auto = []
    for f in sorted(glob.glob(os.path.join(DATA, "pred", "*", "*.json"))):
        hd = os.path.basename(os.path.dirname(f))
        if hd in ("20261213", "20261214"):   # 予想の保存が止まっていた2日(pnl.py の EXCLUDE_DAYS と同じ)
            continue
        try:
            with open(f, encoding="utf-8") as fp:
                pr = json.load(fp)
        except (OSError, ValueError):
            continue
        day = day_of(hd)
        if not day:
            continue
        for no, slot in (pr.get("races") or {}).items():
            p = (slot.get("post") or {}).get("atk")
            race = day.get("venues", {}).get(pr.get("venue"), {}).get("races", {}).get(str(no))
            act = attack_of(race) if p and race else None
            if act is None:
                continue
            auto.append((p, act))
    if auto and base:
        cls = [0, 2, 3, 4, 5]
        hit = sum(cls[max(range(5), key=lambda j: p[j])] == act for p, act in auto)
        strong = [(c, act) for p, act in auto for j, c in enumerate(cls) if c and p[j] >= 1.5 * base[c]]
        out["auto"] = {"races": len(auto), "top_hit": round(hit / len(auto) * 100, 1),
                       "strong": len(strong), "strong_hit": round(sum(c == a for c, a in strong) / len(strong) * 100, 1) if strong else None,
                       "strong_base": round(sum(base[c] for c, _ in strong) / len(strong) * 100, 1) if strong else None}
    return out


def kim4_shapes():
    """1〜4コースの形ごとに、4コースの差し・まくり差しの勝ちが普段の2倍以上の形(40レース以上)"""
    try:
        with open(os.path.join(DATA, "model", "slit_table.json"), encoding="utf-8") as f:
            t = json.load(f)
    except (OSError, ValueError):
        return set()
    n, k = collections.Counter(), collections.Counter()
    for s, v in t.get("shape", {}).items():
        n[",".join(s.split(",")[:4])] += v[0]
    for sk, v in t.get("kim", {}).items():
        s, w = sk.split("|")
        if w == "4":
            k[",".join(s.split(",")[:4])] += v.get("差し", 0) + v.get("まくり差し", 0)
    tot = sum(n.values())
    base = sum(k.values()) / tot if tot else 0
    return {s for s in n if n[s] >= 40 and k[s] / n[s] >= 2 * base}


def main():
    good = kim4_shapes()
    rows = []
    for f in sorted(glob.glob(os.path.join(DATA, "slitpick", "*.json"))):
        hd = os.path.basename(f)[:8]
        try:
            with open(f, encoding="utf-8") as fp:
                picks = json.load(fp)
            with open(os.path.join(DATA, "races", hd[:4], f"{hd}.json"), encoding="utf-8") as fp:
                day = json.load(fp)
        except (OSError, ValueError):
            continue
        for key, hist in picks.items():
            code, no = key.split("_")
            race = day.get("venues", {}).get(code, {}).get("races", {}).get(str(int(no)))
            if not race:
                continue
            dl = race.get("deadline") or "99:99"
            ok = [h for h in hist if (h.get("at") or "")[11:16] < dl and (h.get("at") or "")[:10].replace("-", "") == hd]
            ok = [h for h in ok if not h.get("saved") or h["saved"][:16] <= (h["at"][:11] + _plus(h["at"][11:16], 15))]
            if not ok or ok[-1].get("cancel"):
                continue
            pick = ok[-1]
            act = shape_of(race)
            if act is None:
                continue
            p3 = [(x > 0) - (x < 0) for x in pick["lv"]]
            win = next((e for e in race["entries"] if e.get("place") == 1), None)
            kim = race.get("kimarite") or ""
            rows.append({"date": hd, "venue": code, "race": int(no), "phase": pick.get("phase", ""), "w": pick.get("w"),
                         "pick": p3, "act": act, "win_course": win.get("course") if win else None, "kimarite": kim,
                         "good_pick": ",".join(map(str, p3[:4])) in good, "good_act": ",".join(map(str, act[:4])) in good})
    out = {"races": len(rows), "by_phase": {}, "rows": rows[-500:]}
    for ph in ("all", "pre", "post"):
        rr = [r for r in rows if ph == "all" or r["phase"] == ph]
        if not rr:
            continue
        n = len(rr)
        exact4 = sum(r["pick"][:4] == r["act"][:4] for r in rr)
        flat4 = sum(r["act"][:4] == [0, 0, 0, 0] for r in rr)
        per = []
        for c in range(6):
            said = [r for r in rr if r["pick"][c] != 0]
            per.append({"course": c + 1, "hit": round(sum(r["pick"][c] == r["act"][c] for r in rr) / n * 100, 1),
                        "flat_hit": round(sum(r["act"][c] == 0 for r in rr) / n * 100, 1),
                        "said": len(said), "said_hit": round(sum(r["pick"][c] == r["act"][c] for r in said) / len(said) * 100, 1) if said else None})
        gp = [r for r in rr if r["good_pick"]]
        k4 = lambda r: r["win_course"] == 4 and r["kimarite"] in ("差し", "まくり差し")
        out["by_phase"][ph] = {
            "races": n, "exact4": round(exact4 / n * 100, 1), "flat4": round(flat4 / n * 100, 1), "per_course": per,
            "kim4_pick": {"races": len(gp), "shape_hit": round(sum(r["good_act"] for r in gp) / len(gp) * 100, 1) if gp else None,
                          "kim4_win": round(sum(k4(r) for r in gp) / len(gp) * 100, 1) if gp else None},
            "kim4_all": round(sum(k4(r) for r in rr) / n * 100, 1)}
    out["attack"] = attack_stats()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(f"自分のスリット予想 {len(rows)}レース・攻め手予想 {out['attack']['races']}レース → {OUT}")


def _plus(hm, minutes):
    h, m = map(int, hm.split(":"))
    t = h * 60 + m + minutes
    return f"{min(t // 60, 23):02d}:{t % 60 if t // 60 < 24 else 59:02d}"


if __name__ == "__main__":
    main()
