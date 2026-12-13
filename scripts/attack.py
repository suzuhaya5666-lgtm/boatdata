#!/usr/bin/env python3
"""攻め手の予想と、攻め手ごとの結果の表を作る(毎月、model.py のあと)。 → data/model/attack.json

攻め手: 本番のスリットで、すぐ内の艇より0.05秒以上早く出た艇(2〜5コース)。複数いれば内との差が一番大きい艇。いなければ「なし」。
  (ユーザーの見方: 人は「誰が攻めるか」から展開を考える。出目確率は強さは読めても、誰が攻め手になるかを捉えられていなかった)
・自動の予想: 攻め手(なし/2/3/4/5)の多項ロジット。材料は各コースの艇の材料(出目確率と同じレース内のz、20種)と、
  2〜5コースの差し・まくり・まくり差し率、1コースのやられ率、のぞき・凹みの注意の材料(ばらつき・出遅れ率・コース別の凹み率・節間のST差)、
  場ごとの切片。画面(index.html の attackPredict)でも同じ並びで計算する
  検証(古い6割で学習・新しい4割 21,763R): 対数尤度 −1.395→−1.303、AUC なし0.61・2コース0.69・3コース0.67・4コース0.67・5コース0.69。
  各コースの上位3%のレースで実際に攻め手になるのは30〜43%(普段9〜16%)
・攻め手ごとの結果の表: 1着コースの比(rw)と、1着コースごとの決まり手の割合の比(rk)。少ないときは全体へ寄せる(rw 30R・rk 20R)
  検証: 本当の攻め手が前もってわかれば、今の予想で1着の対数尤度 −1.0862→−1.0189(重み1)、決まり手 −1.5175→−1.4159。
  自動の予想で寄せると1着 +0.0017±0.0006(重み0.5)と小さいので、画面では表示だけにして出目確率には入れない

  python scripts/attack.py
"""
import datetime as dt
import json
import os
import re
import sys
import warnings

import numpy as np
from scipy.optimize import minimize

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import model as m  # noqa: E402

OUT = os.path.join(m.DATA, "model", "attack.json")
LEAD = 0.05
CL = [0, 2, 3, 4, 5]
FS = ["avg_st", "ex_st", "slit_own", "slit_late", "slit_out", "slit_in", "f_cnt", "class", "nat_win", "loc_win", "exh",
      "straight", "turn", "lap", "tilt", "setsu", "motor_2", "form", "parts", "b_fast"]
L2 = 0.003
K3 = ["差し", "まくり", "まくり差し"]
# スロー・ダッシュ: 本番STで 4〜6コースの平均 − 1〜3コースの平均 が −0.03秒以下ならダッシュ優勢、+0.03秒以上ならスロー優勢、間は互角。
#  予想は攻め手と同じ材料・同じ形の多項ロジット(3通り)。検証(古い6割で学習・新しい4割 21,763R): AUC スロー優勢0.65・ダッシュ優勢0.66。
#  ダッシュ優勢の予想が上位5%のレースで実際47%(普段24%)、そのとき4〜6コースの1着は実際32%・出目の予想24%
#  出目の1着の補正: log(1着) に b[コース] × S(S = ダッシュ優勢の確率 − スロー優勢の確率 を学習側の平均・標準偏差でそろえたもの)。
#  b は自動の想定スリットの重みごとに検証期間で決めた値(自動スリットと重なる分があるため。重み0.5で +0.0011±0.0007、前後半ともプラス。
#  重み2ではほぼ0)。手動のスリット予想・スタートの攻め手を選んだときは使わない
SD_GAP = 0.03
SD_B = {"0": [-0.0936, -0.0429, 0.016, 0.1131, 0.055, -0.0476], "0.25": [-0.0836, -0.0303, 0.0174, 0.0981, 0.0493, -0.0509],
        "0.5": [-0.0737, -0.0178, 0.0187, 0.083, 0.0438, -0.054], "1": [-0.054, 0.007, 0.0211, 0.0524, 0.0333, -0.0597],
        "2": [-0.0151, 0.0559, 0.025, -0.0104, 0.0144, -0.0698]}


def st_of(s):
    return float(s) if s is not None and re.fullmatch(r"0?\.\d\d", str(s)) else None


def arrays():
    """model.py の main と同じ手順で材料(レース内のz)をそろえる"""
    X, N, P, Y, F, H, V, S, KD, KR, KY, first, last = m.build()
    W, _ = m.fit(X, N, P, Y)
    prog = np.where(H)[0]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        F, _ = m.org_transform(F, V)
        Zp, _ = m.standardize(F[prog])
    Z = np.zeros((len(Y), 7, len(m.FEATURES)))
    Z[prog] = Zp
    LQ = m.base_lq(X, N, P, W)
    SI, MI = m.FEATURES.index("setsu"), m.FEATURES.index("motor_form")
    FI = [m.FEATURES.index("form"), m.FEATURES.index("form_young")]
    feats0 = [i for i in range(len(m.FEATURES)) if i not in (SI, MI, *FI, *m.GROUPS[m.SLIT_GROUP])]
    c0, b0 = m.fit_logit(LQ, Z, Y, V, S, KD, feats0, True, rows=prog)
    E = {}
    for st in range(0, len(prog), 4000):
        rr = prog[st:st + 4000]
        mg = m.predict_marg(LQ, Z, Y, V, S, KD, c0, b0, rr)
        ex_place = mg[:, :, 0] + 2 * mg[:, :, 1] + 3 * mg[:, :, 2] + 5 * (1 - mg.sum(2))
        for r_, i in enumerate(rr):
            code, day, no = m.ROWMETA[i][:3]
            for k in range(1, 7):
                E[(code, day, no, k)] = float(ex_place[r_, k])
    F[:, :, SI] = m.setsu_by_expect(E)
    F[:, :, MI] = m.motor_by_expect(E)
    F[:, :, FI] = m.form_by_expect(E)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        Zp, _ = m.standardize(F[prog])
    Z = np.zeros((len(Y), 7, len(m.FEATURES)))
    Z[prog] = Zp
    return Y, Z, H, V, KR, KY, first, last


def labels(n):
    atk = np.full(n, -1)
    sdl = np.full(n, -1)   # スロー・ダッシュ: 0 スロー優勢・1 互角・2 ダッシュ優勢
    for i, (code, day, no, _, _) in enumerate(m.ROWMETA):
        d = m._days.get(day.isoformat()) or {"venues": {}}
        r = d["venues"].get(code, {}).get("races", {}).get(str(no), {})
        st = {e.get("course"): st_of(e.get("st")) for e in (r.get("entries") or {}).values()} if isinstance(r.get("entries"), dict) else \
            {e.get("course"): st_of(e.get("st")) for e in r.get("entries") or []}
        if any(st.get(c) is None for c in range(1, 7)):
            continue
        lead = {c: st[c - 1] - st[c] for c in range(2, 6)}
        cand = {c: v for c, v in lead.items() if v >= LEAD - 1e-9}
        atk[i] = max(cand, key=lambda c: (cand[c], -c)) if cand else 0
        dd = (st[4] + st[5] + st[6]) / 3 - (st[1] + st[2] + st[3]) / 3
        sdl[i] = 2 if dd <= -SD_GAP + 1e-9 else 0 if dd >= SD_GAP - 1e-9 else 1
    return atk, sdl


WARN_DEF = [0.063, 0.017, 0.15, 0.0]


def warn_rows(n):
    """のぞき・凹みの注意の材料を、行ごと・コースごとに「その日より前」だけで作る(画面は stats.py の fst.stab・fst.lag と series の節間ST)。
    [ばらつき(直近60走のSTの標準偏差), 出遅れ率(中央値より0.11秒以上遅れ), そのコースの凹み率(直近30走で0.05秒以上遅れ),
     節間の平均ST − 同じ日々の場全体の平均ST × 走数/(走数+3)]。足りないときは WARN_DEF
    検証(新しい4割): 攻め手の対数尤度 −1.3045→−1.2995(+0.0050±0.0016、前後半とも)、AUC 0.003〜0.007 上がる"""
    import collections
    import statistics
    want = collections.defaultdict(list)
    for i, (code, day, no, _, _) in enumerate(m.ROWMETA):
        want[(day, code, int(no))].append(i)
    by_day = collections.defaultdict(list)
    for d, c, r in m.load_races():
        by_day[d].append((c, r, list(r["entries"].values())))
    hist, chist = collections.defaultdict(list), collections.defaultdict(list)
    vday, rday = collections.defaultdict(dict), collections.defaultdict(dict)
    out = np.tile(np.array(WARN_DEF, float), (n, 7, 1))
    for day in sorted(by_day):
        for code, race, ents in by_day[day]:
            idx = want.get((day, code, int(race["no"])))
            if not idx:
                continue
            for e in ents:
                c = e.get("course")
                if c not in range(1, 7):
                    continue
                v = list(WARN_DEF)
                h = hist[e["regno"]][-60:]
                if len(h) >= 20:
                    v[0] = statistics.pstdev([a for a, _ in h])
                    v[1] = sum(b >= 0.11 - 1e-9 for _, b in h) / len(h)
                ch = chist[(e["regno"], c)][-30:]
                if len(ch) >= 10:
                    v[2] = sum(b >= 0.05 - 1e-9 for b in ch) / len(ch)
                rd, sdays, d0, miss = rday[(e["regno"], code)], [], day - dt.timedelta(days=1), 0
                while miss <= 1 and (day - d0).days <= 8:
                    if d0 in rd:
                        sdays.append(d0)
                        miss = 0
                    else:
                        miss += 1
                    d0 -= dt.timedelta(days=1)
                if sdays:
                    n_me = sum(rd[x][1] for x in sdays)
                    vs = [vday[code].get(x, [0, 0]) for x in sdays]
                    n_v = sum(b for _, b in vs)
                    if n_me >= 1 and n_v >= 30:
                        v[3] = (sum(rd[x][0] for x in sdays) / n_me - sum(a for a, _ in vs) / n_v) * n_me / (n_me + 3)
                for i in idx:
                    out[i, c] = v
        for code, race, ents in by_day[day]:
            sts = {e.get("course"): st_of(e.get("st")) for e in ents}
            for e in ents:
                x = st_of(e.get("st"))
                if x is not None:
                    for dd in (vday[code].setdefault(day, [0.0, 0]), rday[(e["regno"], code)].setdefault(day, [0.0, 0])):
                        dd[0] += x
                        dd[1] += 1
            if len(ents) != 6 or len(sts) != 6 or any(e.get("status") for e in ents) or any(v is None for v in sts.values()):
                continue
            s_ = sorted(sts.values())
            med = (s_[2] + s_[3]) / 2
            for e in ents:
                x = st_of(e.get("st"))
                hist[e["regno"]].append((x, x - med))
                chist[(e["regno"], e["course"])].append(x - med)
    return out


def design(Z, KR, lr_mean=None, W=None, w_mu=None, w_sd=None):
    fi = [m.FEATURES.index(f) for f in FS]
    x = Z[:, 1:7][:, :, fi].reshape(len(Z), -1)
    lr = np.concatenate([np.log(KR[:, 2:6, :3] + 1e-3).reshape(len(Z), -1), np.log(KR[:, 1, :3] + 1e-3)], 1)
    if lr_mean is None:
        lr_mean = lr.mean(0)
    cols = [x, lr - lr_mean]
    if W is not None:   # のぞき・凹みの注意の材料(コース1〜6 × 4、学習側の平均・標準偏差でそろえる)
        w = W[:, 1:7, :].reshape(len(Z), -1)
        if w_mu is None:
            w_mu, w_sd = w.mean(0), w.std(0) + 1e-9
        cols.append((w - w_mu) / w_sd)
    return np.nan_to_num(np.concatenate(cols, 1)), lr_mean, w_mu, w_sd


def fit(X, y, v, nv, K=None):
    """多項ロジット(最初の選択肢を0に固定)。切片は場ごと。係数にL2"""
    R, p = X.shape
    K = K or len(CL)
    idx = np.arange(R)

    def f(t):
        A = np.concatenate([np.zeros((nv, 1)), t[:nv * (K - 1)].reshape(nv, K - 1)], 1)
        B = np.concatenate([np.zeros((p, 1)), t[nv * (K - 1):].reshape(p, K - 1)], 1)
        s = A[v] + X @ B
        s -= s.max(1, keepdims=True)
        lse = np.log(np.exp(s).sum(1))
        G = np.exp(s - lse[:, None])
        G[idx, y] -= 1
        G /= R
        gA = np.zeros((nv, K))
        np.add.at(gA, v, G)
        gB = X.T @ G
        Bk = B[:, 1:]
        return (-(s[idx, y] - lse).mean() + L2 * (Bk ** 2).sum(),
                np.concatenate([gA[:, 1:].ravel(), (gB[:, 1:] + 2 * L2 * Bk).ravel()]))
    t = minimize(f, np.zeros(nv * (K - 1) + p * (K - 1)), jac=True, method="L-BFGS-B", options={"maxiter": 1000}).x
    A = np.concatenate([np.zeros((nv, 1)), t[:nv * (K - 1)].reshape(nv, K - 1)], 1)
    B = np.concatenate([np.zeros((p, 1)), t[nv * (K - 1):].reshape(p, K - 1)], 1)
    return A, B


ZSD_FEATS = ["exh", "avg_st", "nat_win", "motor_2"]


def zsd(Z, V, rows):
    """場ごとの、レース内のz(材料のレース内の差)のばらつき。画面で偏差値 50 + 10 × z / ばらつき(展示・平均STは符号を逆に)を出すのに使う"""
    out = {}
    for vi, code in enumerate(m.VCODES):
        r = rows[V[rows] == vi]
        out[code] = {f: round(float(np.std(Z[r][:, 1:7, m.FEATURES.index(f)])), 4) for f in ZSD_FEATS}
    return out


def arm_rows(n):
    """行ごと・コースごとの腕(その日より前のレースだけで数える。stats.py の arm と同じ決め方、40走分を全体へ寄せる)"""
    import collections
    want = collections.defaultdict(list)
    for i, (code, day, no, _, _) in enumerate(m.ROWMETA):
        want[(day, code, int(no))].append(i)
    by_day = collections.defaultdict(list)
    for d, c, r in m.load_races():
        by_day[d].append((c, r, [e for e in r["entries"].values() if m.started(e)]))
    cnt = collections.defaultdict(lambda: [0, 0])
    g = [0, 0]
    TV = np.full((n, 7), np.nan)
    for day in sorted(by_day):
        for code, race, ents in by_day[day]:
            idx = want.get((day, code, int(race["no"])))
            if idx:
                gp = g[1] / max(g[0], 1)
                for e in ents:
                    if 2 <= e["course"] <= 6:
                        a = cnt[e["regno"]]
                        for i in idx:
                            TV[i, e["course"]] = (a[1] + 40 * gp) / (a[0] + 40)
        for code, race, ents in by_day[day]:
            if code == "02":
                continue
            cs = {e["course"]: e for e in ents}
            if sorted(cs) != [1, 2, 3, 4, 5, 6]:
                continue
            st = {c: st_of(cs[c].get("st")) for c in cs}
            if any(v is None for v in st.values()):
                continue
            w = next((e for e in ents if e.get("place") == 1), None)
            km = race.get("kimarite")
            for c in range(2, 7):
                if st[c - 1] - st[c] < LEAD - 1e-9:
                    x = int(w is cs[c] and km in ("まくり", "まくり差し"))
                    cnt[cs[c]["regno"]][0] += 1
                    cnt[cs[c]["regno"]][1] += x
                    g[0] += 1
                    g[1] += x
    return TV


def turn_table(Z, V, Y, KY, rows, TV, zs):
    """1マークの攻め力の段(0〜8): 腕・モーター・展示・平均STの内との差 を、それぞれコースごとの3分の1で0・1・2段にして足したもの。
    段ごとの、その艇が まくり・まくり差しで勝った割合(画面の「攻め力」の目安)。検証では今の予想も段に合わせてよく上がっていた
    (3コース 段0 実際1.1%・予想2.0% 〜 段8 25.1%・23.8%)"""
    out = {}
    fi = {f: m.FEATURES.index(f) for f in ("exh", "avg_st", "motor_2")}
    sd = {f: np.array([zs[c][f] for c in m.VCODES])[V[rows]] for f in ("exh", "avg_st", "motor_2")}
    for c in range(2, 7):
        z = Z[rows]
        ex = -z[:, c, fi["exh"]] / sd["exh"] * 10
        mo = z[:, c, fi["motor_2"]] / sd["motor_2"] * 10
        st = (-z[:, c, fi["avg_st"]] + z[:, c - 1, fi["avg_st"]]) / sd["avg_st"] * 10
        arm = TV[rows, c]
        good = np.isfinite(arm)
        q = {k: np.nanquantile(x[good], [1 / 3, 2 / 3]).round(4).tolist() for k, x in (("arm", arm), ("motor", mo), ("exh", ex), ("st", st))}
        lv = sum(np.digitize(x, q[k]) for k, x in (("arm", arm), ("motor", mo), ("exh", ex), ("st", st)))
        y = (Y[rows, 0] == c) & np.isin(KY[rows], [ai for ai, (k, t) in enumerate(m.KIM_ALT) if k == c and t in ("まくり", "まくり差し")])
        out[str(c)] = {"q": q, "rate": [round(float(y[good & (lv == L)].mean()), 4) if (good & (lv == L)).sum() else None for L in range(9)],
                       "n": [int((good & (lv == L)).sum()) for L in range(9)]}
    return out


def tables(atk, Y, KY, rows):
    yA = np.array([CL.index(a) for a in atk[rows]])
    yc = Y[rows, 0].astype(int) - 1
    ky = KY[rows]
    wsh = np.bincount(yc, minlength=6) / len(rows)
    rw, rk, cnt = [], [], []
    for j in range(len(CL)):
        s = yA == j
        cnt.append(int(s.sum()))
        rw.append((((np.bincount(yc[s], minlength=6) + 30 * wsh) / (s.sum() + 30)) / wsh).round(4).tolist())
        per = {}
        for c in range(2, 7):
            idx = [ai for ai, (k, _) in enumerate(m.KIM_ALT) if k == c]
            b = (yc == c - 1) & (ky != len(m.KIM_ALT) - 1)
            base = np.bincount(ky[b], minlength=len(m.KIM_ALT))[idx] / max(b.sum(), 1)
            s2 = s & b
            ct = np.bincount(ky[s2], minlength=len(m.KIM_ALT))[idx]
            per[str(c)] = {m.KIM_ALT[ai][1]: (round(float((ct[q] + 20 * base[q]) / (s2.sum() + 20) / base[q]), 4) if base[q] > 0 else 1.0)
                           for q, ai in enumerate(idx)}
        rk.append(per)
    return rw, rk, cnt


def main():
    t0 = dt.datetime.now()
    Y, Z, H, V, KR, KY, first, last = arrays()
    atk, sdl = labels(len(Y))
    rows = np.where(H & (atk >= 0))[0]
    print(f"攻め手のわかるレース {len(rows)}", {a: int((atk[rows] == a).sum()) for a in CL}, flush=True)
    W = warn_rows(len(Y))
    X, lr_mean, w_mu, w_sd = design(Z[rows], KR[rows], W=W[rows])
    y = np.array([CL.index(a) for a in atk[rows]])
    nv = len(m.VCODES)
    A, B = fit(X, y, V[rows], nv)
    s = A[V[rows]] + X @ B
    pr = np.exp(s - s.max(1, keepdims=True))
    pr /= pr.sum(1, keepdims=True)
    print(f"学習の当てはまり 対数尤度 {np.log(pr[np.arange(len(y)), y]).mean():.4f}", flush=True)
    # スロー・ダッシュ
    ys = sdl[rows]
    As, Bs = fit(X, ys, V[rows], nv, 3)
    ss = As[V[rows]] + X @ Bs
    ps = np.exp(ss - ss.max(1, keepdims=True))
    ps /= ps.sum(1, keepdims=True)
    sc = ps[:, 2] - ps[:, 0]
    print(f"スロー・ダッシュ 学習の当てはまり 対数尤度 {np.log(ps[np.arange(len(ys)), ys]).mean():.4f}", {k: int((ys == k).sum()) for k in range(3)}, flush=True)
    sd = {"gap": SD_GAP, "coef": Bs.T.round(5).tolist(), "a": {code: As[vi].round(5).tolist() for vi, code in enumerate(m.VCODES)},
          "s_mu": round(float(sc.mean()), 5), "s_sd": round(float(sc.std()), 5), "b": SD_B,
          "avg": {code: [round(float((ys[V[rows] == vi] == k).mean()), 4) if (V[rows] == vi).any() else None for k in range(3)] for vi, code in enumerate(m.VCODES)}}
    rw, rk, cnt = tables(atk, Y, KY, rows)
    zs = zsd(Z, V, rows)
    TV = arm_rows(len(Y))
    turn = turn_table(Z, V, Y, KY, rows, TV, zs)
    out = {"month": f"{dt.date.today():%Y-%m}", "from": str(first), "to": str(last), "races": int(len(rows)), "lead": LEAD,
           "cls": CL, "count": cnt, "feats": FS, "coef": B.T.round(5).tolist(), "lr_mean": lr_mean.round(5).tolist(),
           "warn_def": WARN_DEF, "warn_mu": w_mu.round(5).tolist(), "warn_sd": w_sd.round(5).tolist(),
           "a": {code: A[vi].round(5).tolist() for vi, code in enumerate(m.VCODES)}, "rw": rw, "rk": rk,
           "zsd": zs, "turn": turn, "sd": sd}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(f"→ {OUT}（{(dt.datetime.now() - t0).seconds}秒）")


if __name__ == "__main__":
    main()
