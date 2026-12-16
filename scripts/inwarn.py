"""インの注意点(出走表の⚠️)。data/model/inwarn.json を作る。

選手ごとに直近3年のイン戦(全場、江戸川・戸田を除く)から、負け方・スタートの後れ・市場とのずれを数え、
ふだんと違うところを注意点として書き出す。出走表では1コース(進入前は1号艇)の選手に⚠️を出す。

検証(2026/12/16): これらの数字を出目確率や市場の見込みに機械的に足しても良くならない。
選手の読みの材料として表示するだけで、予想には使わない。
"""
import collections
import datetime as dt
import glob
import gzip
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collect import DATA, load_grades, parse_results, sections  # noqa: E402

YEARS = 3
SKIP = ("02", "03")  # 江戸川・戸田
LATE = 0.05          # 外の最速より 0.05秒以上遅い = 後れ
MIN_N = 60           # 注意点を出す最低のイン走数


def st(s):
    s = str(s or "")
    if not s or s[0] in "FL":
        return None
    try:
        return float(s)
    except ValueError:
        return None


def k_files(since):
    seen, out = set(), []
    for f in sorted(glob.glob(os.path.join(DATA, "raw_old", "K", "*", "*.gz")) + glob.glob(os.path.join(DATA, "raw", "K", "*", "*.all.txt.gz"))):
        ds = "20" + os.path.basename(f)[1:7]
        if ds < since or ds in seen:
            continue
        seen.add(ds)
        out.append((ds, f))
    return out


def count_in(since, grades):
    S = collections.defaultdict(collections.Counter)
    for ds, f in k_files(since):
        try:
            txt = gzip.open(f, "rt", encoding="utf-8").read()
        except OSError:
            continue
        secs = sections(txt, "K", all_venues=True)
        for code, lines in (secs.items() if isinstance(secs, dict) else secs):
            if code in SKIP:
                continue
            g = (grades.get((code, f"{ds[:4]}-{ds[4:6]}-{ds[6:]}")) or {}).get("grade")
            sg = g in ("SG", "G1", "PG1")
            try:
                res = parse_results(lines)
            except Exception:
                continue
            for r in res.values():
                es = list((r.get("entries") or {}).values())
                byc = {e.get("course"): e for e in es if e.get("course")}
                i = byc.get(1)
                w = next((e for e in es if e.get("place") == 1), None)
                if not i or not w or not w.get("course") or not i.get("regno"):
                    continue
                c = S[i["regno"]]
                km = r.get("kimarite") or ""
                c["n"] += 1
                c["sgn"] += sg
                if w is i:
                    c["win"] += 1
                    c["sgwin"] += sg
                elif km == "まくり":
                    c["l_mk"] += 1
                elif km == "まくり差し":
                    c["l_mks"] += 1
                elif km == "差し" and w["course"] == 2:
                    c["l_s2"] += 1
                else:
                    c["l_oth"] += 1
                # スタート
                s1 = st(i.get("st"))
                sts = {k: st(byc[k].get("st")) for k in range(2, 7) if k in byc}
                if s1 is None or len(sts) < 5 or None in sts.values():
                    continue
                late = s1 - min(sts.values()) >= LATE - 1e-9
                mk = w is not i and km == "まくり"
                c["sn"] += 1
                c["late"] += late
                c["mk_late" if late else "mk_ok"] += mk
                if mk:
                    sw = st(w.get("st"))
                    if sw is not None and s1 - sw >= 0.03 - 1e-9:
                        c["mk_own"] += 1
                    elif w["course"] >= 3 and sts[2] - s1 >= 0.03 - 1e-9:
                        c["mk_wall"] += 1
                    else:
                        c["mk_other"] += 1
    return S


def market(since_iso):
    """10場の保存オッズ: インの1着 実際と市場の見込み、インが負ける20倍以上の回収"""
    M = collections.defaultdict(lambda: [0, 0, 0.0, 0, 0])   # n, win, 市場, 買い, 払戻
    for f in sorted(glob.glob(os.path.join(DATA, "races", "*", "*.json"))):
        d = json.load(open(f, encoding="utf-8"))
        day = d.get("date", "")
        if day < since_iso:
            continue
        for code, v in d.get("venues", {}).items():
            for no, r in v.get("races", {}).items():
                es = r.get("entries") or []
                if isinstance(es, dict):
                    es = list(es.values())
                i = next((e for e in es if e.get("course") == 1), None)
                pay = (r.get("payouts") or {}).get("3連単")
                if not i or not pay or not i.get("place") or not i.get("regno"):
                    continue
                p = os.path.join(DATA, "odds", day.replace("-", ""), f"{code}_{int(no):02d}.json")
                try:
                    od = json.load(open(p, encoding="utf-8")).get("3t") or {}
                except (OSError, ValueError):
                    continue
                if len(od) < 110:
                    continue
                b1 = str(i["boat"])
                inv = {k: 1 / o for k, o in od.items() if o and o > 0}
                s = sum(inv.values())
                m = M[i["regno"]]
                m[0] += 1
                m[1] += i["place"] == 1
                m[2] += sum(x for k, x in inv.items() if k[0] == b1) / s
                for k, o in od.items():
                    if k[0] != b1 and o >= 20:
                        m[3] += 100
                        if k == pay[0]["combo"]:
                            m[4] += pay[0]["yen"]
    return M


def pct(a, b):
    return round(100 * a / b, 1) if b else None


def main():
    today = dt.date.today()
    since = today - dt.timedelta(days=365 * YEARS)
    S = count_in(since.strftime("%Y%m%d"), load_grades())
    M = market(since.isoformat())
    # MIN_N走以上の選手の中での順位で注意点を決める
    pool = {rg: c for rg, c in S.items() if c["n"] >= MIN_N}

    def q(vals, p):
        xs = sorted(x for x in vals if x is not None)
        return xs[min(len(xs) - 1, int(len(xs) * p))] if xs else None

    # 比べる相手: イン1着率が近い選手(帯)。強いインの中で目立つクセを出す
    BANDS = [(0, 55), (55, 70), (70, 101)]
    band = {rg: next(i for i, (a, b) in enumerate(BANDS) if a <= 100 * c["win"] / c["n"] < b) for rg, c in pool.items()}
    late_r = {rg: pct(c["late"], c["sn"]) for rg, c in pool.items()}
    mkok_r = {rg: pct(c["mk_ok"], c["sn"] - c["late"]) for rg, c in pool.items()}
    TH, base = {}, {}
    for bi in range(len(BANDS)):
        mem = [rg for rg in pool if band[rg] == bi]
        TH[bi] = (q([late_r[r] for r in mem], 0.85), q([mkok_r[r] for r in mem], 0.85))
        tot = collections.Counter()
        for r in mem:
            tot.update(pool[r])
        base[bi] = {
            "late": pct(tot["late"], tot["sn"]), "mk_ok": pct(tot["mk_ok"], tot["sn"] - tot["late"]),
            "l_mk": pct(tot["l_mk"], tot["n"] - tot["win"]), "l_s2": pct(tot["l_s2"], tot["n"] - tot["win"]),
            "mk_wall": pct(tot["mk_wall"], tot["l_mk"]), "mk_other": pct(tot["mk_other"], tot["l_mk"]), "racers": len(mem),
        }
    out = {}
    for rg, c in pool.items():
        n, lose = c["n"], c["n"] - c["win"]
        mkn = c["l_mk"]
        items = []
        lr, mo = late_r[rg], mkok_r[rg]
        th_late, th_mkok = TH[band[rg]]
        b = base[band[rg]]
        if lr is not None and lr >= th_late:
            items.append(["スタートで後れやすい", f"外の最速より0.05秒以上後れたイン戦が{lr}%（同じくらいの選手{b['late']}%）。後れた時のまくられ負けは{pct(c['mk_late'], c['late'])}%。"])
        if mo is not None and mo >= th_mkok:
            items.append(["後れなくてもまくられる", f"スタートで後れなかったイン戦でも{mo}%がまくられ負け（同じくらいの選手{b['mk_ok']}%）。少しの劣勢でも残しにくい。"])
        if mkn >= 12 and pct(c["mk_wall"], mkn) >= max(25, 1.8 * b["mk_wall"]):
            items.append(["壁崩れでやられやすい", f"まくられ負け{mkn}回のうち{pct(c['mk_wall'], mkn)}%は、自分は後れていないのに2コースが凹んで外にまくられた形（同じくらいの選手{b['mk_wall']}%）。2コースのスタートに注意。"])
        if mkn >= 12 and pct(c["mk_other"], mkn) >= max(30, 1.7 * b["mk_other"]):
            items.append(["スタートで負けずにまくられる", f"まくられ負け{mkn}回のうち{pct(c['mk_other'], mkn)}%は、スタートで負けていないのにまくられた形（同じくらいの選手{b['mk_other']}%）。ターン・足で押し切られる。"])
        if lose >= 20 and pct(c["l_mk"], lose) >= max(45, 1.35 * b["l_mk"]):
            items.append(["負けはまくりが多い", f"イン戦の負け{lose}回のうちまくり{pct(c['l_mk'], lose)}%、2コースの差し{pct(c['l_s2'], lose)}%（同じくらいの選手 まくり{b['l_mk']}%・2差し{b['l_s2']}%）。逆らうなら外のまくり。"])
        if lose >= 20 and pct(c["l_s2"], lose) >= max(30, 1.5 * b["l_s2"]):
            items.append(["2コースの差しに弱い", f"イン戦の負け{lose}回のうち2コースの差し{pct(c['l_s2'], lose)}%（同じくらいの選手{b['l_s2']}%）。逆らうなら2コースの差し。"])
        if c["sgn"] >= 40 and pct(c["sgwin"], c["sgn"]) <= 58:
            items.append(["記念のインが弱い", f"SG・G1のイン1着{pct(c['sgwin'], c['sgn'])}%（{c['sgn']}走）。全グレードでは{pct(c['win'], n)}%。"])
        m = M.get(rg)
        if m and m[0] >= 50:
            act, mk = 100 * m[1] / m[0], 100 * m[2] / m[0]
            roi = round(100 * m[4] / m[3]) if m[3] else None
            if act - mk <= -5:
                items.append(["市場がインを強く見すぎ", f"10場のイン戦{m[0]}回で、1着は実際{act:.1f}%・オッズの見込み{mk:.1f}%。インが負ける20倍以上を全部買った回収{roi}%。"])
            elif act - mk >= 15:
                items.append(["逆らうと損", f"10場のイン戦{m[0]}回で、1着は実際{act:.1f}%・オッズの見込み{mk:.1f}%。インが負ける20倍以上を全部買った回収{roi}%。"])
        if items:
            out[rg] = {"n": n, "win": pct(c["win"], n), "items": items}
    res = {"updated": today.isoformat(), "since": since.isoformat(), "min_n": MIN_N, "bands": BANDS, "base": base, "racers": out}
    os.makedirs(os.path.join(DATA, "model"), exist_ok=True)
    json.dump(res, open(os.path.join(DATA, "model", "inwarn.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("選手", len(pool), "注意点あり", len(out), "帯ごとの目安", base, "閾値", TH)


if __name__ == "__main__":
    main()
