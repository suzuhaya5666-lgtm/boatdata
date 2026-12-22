#!/usr/bin/env python3
"""公式サイトの直前情報(展示タイム・チルト・部品交換・スタート展示・水面気象)を取る。

締切の少し前から締切後までのレースだけを取りに行き、
展示がそろったら data/before/<日付>/<場>_<R>.json に保存する。
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collect import DATA, JST, VENUES  # noqa: E402
import orgtenji  # noqa: E402

URL = "https://www.boatrace.jp/owpc/pc/race/beforeinfo?rno={rno}&jcd={jcd}&hd={hd}"
# 締切の何分前から何分後まで取りに行くか(GitHub の定期実行は遅れることがあるので広めに)
BEFORE_MIN, AFTER_MIN = 45, 20
# オッズは締切20分前から締切まで、毎回(5分ごと)取り直す
ODDS_BEFORE_MIN = 20
# 締切直前は細かく: 締切 NEAR_MIN 分前〜締切1分後のレースは NEAR_SEC 秒ごとに取り直して、展示後の予想(期待値の買い目)も作り直す
NEAR_MIN, NEAR_SEC = 6, 30
PUSH_GAP = 60   # 締切直前オッズなどのコミットの間隔(秒)


def fetch_live_odds(day, now, before_min=ODDS_BEFORE_MIN, after_min=2):
    """締切 before_min 分前〜締切 after_min 分後のレースのオッズを取り、data/live/<日付>/<場>_<R>.json に保存する。
    戻り値: 取りに行った (場, R) のリスト"""
    from concurrent.futures import ThreadPoolExecutor
    from odds import get_race_full
    targets = []
    for code, v in day["venues"].items():
        for no, race in v["races"].items():
            if not race.get("deadline"):
                continue
            hh, mm = map(int, race["deadline"].split(":"))
            dl = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if dl - dt.timedelta(minutes=before_min) <= now <= dl + dt.timedelta(minutes=after_min):
                targets.append((code, int(no)))
    if not targets:
        return []
    outdir = os.path.join(DATA, "live", f"{now:%Y%m%d}")

    def one(t):
        code, no = t
        try:
            o = get_race_full(no, code, f"{now:%Y%m%d}")
        except Exception as e:
            return f"{VENUES[code]}{no}R オッズ失敗 {e}"
        if not o or not o["3t"]:
            return f"{VENUES[code]}{no}R オッズまだ"
        o["time"] = dt.datetime.now(JST).strftime("%H:%M:%S")
        os.makedirs(outdir, exist_ok=True)
        with open(os.path.join(outdir, f"{code}_{no:02d}.json"), "w", encoding="utf-8") as f:
            json.dump(o, f, separators=(",", ":"))
        return None

    with ThreadPoolExecutor(max_workers=3) as ex:
        for msg in ex.map(one, targets):
            if msg:
                print(msg)
    print(f"{now:%H:%M:%S} オッズ {len(targets)}レース")
    return targets


def text(s):
    s = re.sub(r"<[^>]+>", " ", s).replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", s).strip()


def num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def parse(html):
    out = {"entries": {}, "start": [], "weather": {}}
    for tb in re.findall(r'<tbody class="is-fs12[^"]*">(.*?)</tbody>', html, re.S):
        tds = [text(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", tb, re.S)]
        if len(tds) < 13 or not tds[0].isdigit():
            continue
        boat = int(tds[0])
        out["entries"][str(boat)] = {
            "boat": boat, "name": tds[2], "weight": tds[3].replace("kg", "") or None,
            "exh": num(tds[4]), "tilt": num(tds[5]), "propeller": tds[6] or None,
            "parts": tds[7].split() if tds[7] else [],
            "adjust": num(tds[12]),
        }
    m = re.search(r"スタート展示.*?<tbody[^>]*>(.*?)</tbody>", html, re.S)
    if m:
        for course, td in enumerate(re.findall(r"<td[^>]*>(.*?)</td>", m.group(1), re.S), start=1):
            t = text(td)
            bm = re.match(r"^([1-6])\s*([FL]?\.?\d*)", t)
            if bm:
                out["start"].append({"course": course, "boat": int(bm.group(1)), "st": bm.group(2) or None})
    body = text(html[html.find("水面気象情報"):][:3000]) if "水面気象情報" in html else ""
    w = out["weather"]
    for key, pat, cast in (("air", r"気温\s*([\d.]+)", float), ("wind", r"風速\s*(\d+)", int),
                           ("water", r"水温\s*([\d.]+)", float), ("wave", r"波高\s*(\d+)", int)):
        mm = re.search(pat, body)
        if mm:
            w[key] = cast(mm.group(1))
    sky = re.search(r"気温\s*[\d.]+℃\s*(\S+)", body)
    if sky:
        w["sky"] = sky.group(1)
    wd = re.search(r"is-wind(\d+)", html[html.find("水面気象情報"):] if "水面気象情報" in html else "")
    if wd:
        w["wind_dir"] = int(wd.group(1))  # 1〜16(北から時計回り)
    at = re.search(r"(\d+)R時点", body)
    if at:
        w["as_of"] = int(at.group(1))
    return out


def complete(info):
    ents = info["entries"].values()
    return len(info["entries"]) == 6 and all(e["exh"] is not None for e in ents if e.get("weight"))


RESULT_URL = "https://www.boatrace.jp/owpc/pc/race/raceresult?rno={rno}&jcd={jcd}&hd={hd}"
RESULT_FROM, RESULT_TO = 3, 45   # 締切の何分後から何分後まで結果を取りに行くか
Z2H = str.maketrans("０１２３４５６７８９", "0123456789")


def parse_result(html):
    """公式サイトのレース結果ページ → 着順・決まり手・払戻・ST(速報)。"""
    import html as H
    out = {"places": [], "payouts": {}, "kimarite": None, "st": {}}
    t = html.split("スタート情報")[0]
    for m in re.finditer(r'<td class="is-fs14">([０-９0-9])</td>\s*<td class="is-fs14 is-fBold is-boatColor(\d)">\d</td>\s*'
                         r'<td class="is-p10-0">\s*<span class="is-fs12">(\d{4})</span>', t):
        out["places"].append({"place": int(m.group(1).translate(Z2H)), "boat": int(m.group(2)), "regno": m.group(3)})
    out["course"] = {}
    for c, m in enumerate(re.finditer(r'table1_boatImage1Number is-type\d">(\d)</span>.*?table1_boatImage1TimeInner[^>]*>([^<]*)<', html, re.S), 1):
        v = H.unescape(m.group(2)).replace("\xa0", " ").split()
        out["st"][m.group(1)] = v[0] if v else ""
        out["course"][m.group(1)] = c   # スタート情報は進入コースの順に並んでいる
    m = re.search(r'<th>決まり手</th>.*?<td class="is-fs16">([^<]+)</td>', html, re.S)
    if m:
        out["kimarite"] = H.unescape(m.group(1)).strip() or None
    for body in re.findall(r"<tbody>(.*?)</tbody>", html, re.S):
        bm = re.search(r'<td rowspan="\d+">(3連単|3連複|2連単|2連複|拡連複|単勝|複勝)</td>', body)
        if not bm:
            continue
        bet = bm.group(1)
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
            nums = re.findall(r'numberSet1_number[^>]*>(\d)<', tr)
            if not nums:
                nums = re.findall(r'<span class="numberSet1_number is-type(\d)"', tr)
            ym = re.search(r'is-payout1">&yen;([\d,]+)<', tr)
            if not nums or not ym:
                continue
            pm = re.findall(r"<td>(\d+)</td>", tr)
            combo = "-".join(sorted(nums) if "複" in bet else nums)
            out["payouts"].setdefault(bet, []).append({"combo": combo, "yen": int(ym.group(1).replace(",", "")),
                                                       "pop": int(pm[-1]) if pm else None})
    return out



def save_before(code, no, day, now=None):
    """1レース分の直前情報を取って data/before/<日付>/<場>_<R>.json に保存する。保存できたら True。"""
    now = now or dt.datetime.now(JST)
    outdir = os.path.join(DATA, "before", f"{day:%Y%m%d}")
    path = os.path.join(outdir, f"{code}_{no:02d}.json")
    url = URL.format(rno=no, jcd=code, hd=f"{day:%Y%m%d}")
    r = subprocess.run(["curl", "-sS", "-4", "--max-time", "20",
                        "-A", "Mozilla/5.0 (personal data collection)", url], capture_output=True)
    if r.returncode != 0:  # 1レース失敗しても続ける
        print(f"{VENUES[code]}{no}R: 取得失敗 {r.stderr.decode(errors='replace').strip()}")
        return False
    html = r.stdout.decode("utf-8", errors="replace")
    time.sleep(1)
    info = parse(html)
    if not any(e["exh"] is not None for e in info["entries"].values()):
        t = re.search(r"<title>(.*?)</title>", html, re.S)
        print(f"{VENUES[code]}{no}R: 展示前 ({len(html)}文字 {t.group(1).strip()[:30] if t else 'タイトルなし'})")
        return False
    if code in orgtenji.VENUES:  # 場独自のオリジナル展示(一周・まわり足・直線)
        org = orgtenji.fetch(code, day, no)
        if org:
            info["org"] = org
    done = complete(info) and (code not in orgtenji.VENUES or "org" in info)
    info.update({"complete": done, "fetched": now.strftime("%H:%M")})
    os.makedirs(outdir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{VENUES[code]}{no}R: 保存" + ("" if info["complete"] else "(途中)"))
    return True


def save_result(code, no, day):
    """1レース分の結果(速報)を取って data/live/<日付>/<場>_<R>_res.json に保存する。保存できたら True。"""
    outdir = os.path.join(DATA, "live", f"{day:%Y%m%d}")
    path = os.path.join(outdir, f"{code}_{no:02d}_res.json")
    r = subprocess.run(["curl", "-sS", "-4", "--max-time", "20", "-A", "Mozilla/5.0 (personal data collection)",
                        RESULT_URL.format(rno=no, jcd=code, hd=f"{day:%Y%m%d}")], capture_output=True)
    if r.returncode != 0:
        return False
    res = parse_result(r.stdout.decode("utf-8", errors="replace"))
    if not res["places"]:
        return False
    res["complete"] = bool(res["payouts"].get("3連単"))
    res["time"] = dt.datetime.now(JST).strftime("%H:%M")
    os.makedirs(outdir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, separators=(",", ":"))
    return True


def fetch_live_results(day, now):
    """締切3〜45分後のレースの結果(速報)を取り、data/live/<日付>/<場>_<R>_res.json に保存する。"""
    outdir = os.path.join(DATA, "live", f"{now:%Y%m%d}")
    got = 0
    for code, v in day["venues"].items():
        for no, race in v["races"].items():
            if not race.get("deadline"):
                continue
            hh, mm = map(int, race["deadline"].split(":"))
            dl = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if not (dl + dt.timedelta(minutes=RESULT_FROM) <= now <= dl + dt.timedelta(minutes=RESULT_TO)):
                continue
            path = os.path.join(outdir, f"{code}_{int(no):02d}_res.json")
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    if json.load(f).get("complete"):
                        continue
            if not save_result(code, int(no), now.date()):
                continue
            got += 1
    if got:
        print(f"{now:%H:%M} 結果(速報) {got}レース")
    return got


def results_only():
    """5分ごとの取得の合間に、結果の速報だけを1分ごとに見に行く(結果が早く出るように)。"""
    now = dt.datetime.now(JST)
    day_path = os.path.join(DATA, "races", f"{now:%Y}", f"{now:%Y%m%d}.json")
    if not os.path.exists(day_path):
        return 0
    with open(day_path, encoding="utf-8") as f:
        day = json.load(f)
    return fetch_live_results(day, now)


def run_pred(day_s, codes):
    """振り返り用の予想(展示前・展示後)を data/pred に残す。展示後は締切まで作り直し、締切後は固定"""
    try:
        r = subprocess.run(["node", os.path.join(os.path.dirname(__file__), "pred.js"), day_s, *codes],
                           capture_output=True, text=True, timeout=120)
        print((r.stdout or "").strip() or (r.stderr or "").strip()[-300:])
    except Exception as e:
        print(f"予想の保存失敗 {e}")


# いいレースの通知(ntfy)。締切直前に、決めた買い方の買い目が出たら1回だけ送る
NOTIFY = {"f2x": "2連複1.5切替", "f2x_m": "2連複1.5切替(中間)", "f3x": "3連複1.5切替",
          "bl2": "混ぜた確率 2連単1点", "bl10": "混ぜた確率 1位固定10%切替", "ex3_10sw_ev": "1位固定10%切替 期待値1.3"}
SITE = "https://suzuhaya5666-lgtm.github.io/boatdata/"


def notify(day_s, races, now, day=None):
    topic = os.environ.get("NTFY_TOPIC")   # GitHub の Secret があればそちら、なければ config/notify.json
    if not topic:
        cp = os.path.join(DATA, "..", "config", "notify.json")
        if os.path.exists(cp):
            with open(cp, encoding="utf-8") as f:
                topic = json.load(f).get("ntfy_topic")
    if not topic:
        return
    import pnl
    sent_p = os.path.join(DATA, "live", day_s, "notified.json")
    sent = {}
    if os.path.exists(sent_p):
        with open(sent_p, encoding="utf-8") as f:
            sent = json.load(f)
    changed = False
    for code, no in sorted(races):
        pp = os.path.join(DATA, "pred", day_s, f"{code}.json")
        lp = os.path.join(DATA, "live", day_s, f"{code}_{int(no):02d}.json")
        if not os.path.exists(pp):
            continue
        with open(pp, encoding="utf-8") as f:
            slot = (json.load(f).get("races") or {}).get(str(int(no))) or {}
        post = slot.get("post")
        if not post:
            continue
        live = None
        if os.path.exists(lp):
            with open(lp, encoding="utf-8") as f:
                live = json.load(f)
        try:
            b = pnl.bets(None, post, {}, live)
        except Exception as e:
            print("通知の買い目計算失敗", e)
            continue
        key = f"{code}_{int(no):02d}"
        done = set(sent.get(key, []))
        new = [k for k in NOTIFY if k in b and k not in done]
        if not new:
            continue
        lines = []
        for k in new:
            items = b[k][2]
            lines.append(f"【{NOTIFY[k]}】 " + " / ".join(f"{c} {a:,}円" for c, a, *_ in items))
        dl = (((day or {}).get("venues", {}).get(code) or {}).get("races", {}).get(str(int(no))) or {}).get("deadline") or ""
        if dl and f"{now:%H:%M}" >= dl:   # 締切を過ぎたら送らない
            continue
        title = f"{VENUES.get(code, code)} {int(no)}R 締切{dl}"
        try:
            subprocess.run(["curl", "-sS", "--max-time", "15", "-H", f"Title: {title}", "-H", "Tags: boat",
                            "-H", f"Click: {SITE}", "-d", "\n".join(lines), f"https://ntfy.sh/{topic}"],
                           capture_output=True, timeout=20)
            print("通知", title, lines)
        except Exception as e:
            print("通知失敗", e)
            continue
        sent[key] = sorted(done | set(new))
        changed = True
    if changed:
        os.makedirs(os.path.dirname(sent_p), exist_ok=True)
        with open(sent_p, "w", encoding="utf-8") as f:
            json.dump(sent, f, ensure_ascii=False)


def near_odds():
    """締切直前のレースだけ、オッズを取り直して展示後の予想を作り直す。取ったら True"""
    now = dt.datetime.now(JST)
    day_path = os.path.join(DATA, "races", f"{now:%Y}", f"{now:%Y%m%d}.json")
    if not os.path.exists(day_path):
        return False
    with open(day_path, encoding="utf-8") as f:
        day = json.load(f)
    t = fetch_live_odds(day, now, NEAR_MIN, 1)
    if not t:
        return False
    run_pred(f"{now:%Y%m%d}", sorted({c for c, _ in t}))
    notify(f"{now:%Y%m%d}", t, now, day)
    return True


STALL = 0   # 締切間際なのに展示が取れない状態が続いた回数(公式サイトにこの実行環境が弾かれている時など)


def queue_next():
    """次の実行を先に予約しておく。同じ concurrency の group なので、この実行が終わるとすぐ始まる
    (定期実行の遅れで、交代のあいだに締切が来たレースの展示後の予想が抜けるのを防ぐ)"""
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        return False
    r = subprocess.run(["gh", "api", "-X", "POST", f"repos/{repo}/actions/workflows/before.yml/dispatches", "-f", "ref=main"],
                       capture_output=True)
    print("次の実行を予約しました" if r.returncode == 0 else f"次の実行の予約に失敗 {r.stderr[-200:]!r}")
    return r.returncode == 0


def restart_elsewhere():
    """別の実行環境でやり直す(新しい実行を予約してから、この実行を終える)"""
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        return False
    r = subprocess.run(["gh", "api", "-X", "POST", f"repos/{repo}/actions/workflows/before.yml/dispatches", "-f", "ref=main"],
                       capture_output=True)
    print("展示が取れない状態が続くので、別の実行環境でやり直します", r.returncode)
    return r.returncode == 0


def fill_day(day_s):
    """取りこぼした日の直前情報を後から取る(公式サイトは終わったレースの展示も見られる)"""
    day = dt.date(int(day_s[:4]), int(day_s[4:6]), int(day_s[6:]))
    with open(os.path.join(DATA, "races", day_s[:4], f"{day_s}.json"), encoding="utf-8") as f:
        races = json.load(f)
    got = 0
    now = dt.datetime.now(JST)
    for code, v in races["venues"].items():
        for no, race in v["races"].items():
            # 今日のまだ終わっていないレースは、普段の取得に任せる(同じファイルを取り合わない)
            if day == now.date() and race.get("deadline"):
                hh, mm = map(int, race["deadline"].split(":"))
                if now < now.replace(hour=hh, minute=mm, second=0, microsecond=0) + dt.timedelta(minutes=20):
                    continue
            p = os.path.join(DATA, "before", day_s, f"{code}_{int(no):02d}.json")
            if not os.path.exists(p) and save_before(code, int(no), day):
                got += 1
    print(f"{day_s} 取りこぼしの直前情報 {got}件")


def fetch_once():
    """締切が近いレースの直前情報を取る。戻り値: (保存件数, 今日のまだ終わっていないレースがあるか)"""
    now = dt.datetime.now(JST)
    today = now.date()
    day_path = os.path.join(DATA, "races", f"{today:%Y}", f"{today:%Y%m%d}.json")
    if not os.path.exists(day_path):
        print("今日の出走表がまだありません")
        return 0, now.hour < 12  # 朝の出走表取り込み前なら待つ
    with open(day_path, encoding="utf-8") as f:
        day = json.load(f)
    outdir = os.path.join(DATA, "before", f"{today:%Y%m%d}")
    got = 0
    remaining = False
    late = []
    for code, v in day["venues"].items():
        for no, race in sorted(v["races"].items(), key=lambda x: int(x[0])):
            if not race.get("deadline"):
                continue
            hh, mm = map(int, race["deadline"].split(":"))
            dl = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if now <= dl + dt.timedelta(minutes=RESULT_TO):  # 結果の速報を取り終えるまで続ける
                remaining = True
            if not (dl - dt.timedelta(minutes=BEFORE_MIN) <= now <= dl + dt.timedelta(minutes=AFTER_MIN)):
                continue
            path = os.path.join(outdir, f"{code}_{int(no):02d}.json")
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    if json.load(f).get("complete"):
                        continue
            if save_before(code, int(no), today, now):
                got += 1
            elif now >= dl - dt.timedelta(minutes=3):   # 締切3分前を過ぎても展示が取れない(普通はありえない)
                late.append(f"{code}_{no}")
    print(f"{now:%H:%M} 直前情報 {got}件")
    global STALL
    STALL = STALL + 1 if len(late) >= 2 and got == 0 else 0
    if late:
        print("締切間際なのに展示が取れないレース", late)
    try:
        fetch_live_odds(day, now)
    except Exception as e:  # オッズが失敗しても直前情報は続ける
        print(f"オッズ失敗 {e}")
    try:
        fetch_live_results(day, now)
    except Exception as e:
        print(f"結果(速報)失敗 {e}")
    try:  # 節間平均の展示・オリ展・節間成績(出目確率用)。1日1回
        sdir = os.path.join(DATA, "series", today.strftime("%Y%m%d"))
        if not os.path.exists(os.path.join(sdir, ".done")):
            subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "series.py"), today.strftime("%Y%m%d")], timeout=300)
            os.makedirs(sdir, exist_ok=True)
            open(os.path.join(sdir, ".done"), "w").close()
    except Exception as e:
        print(f"節間平均の作成失敗 {e}")
    run_pred(today.strftime("%Y%m%d"), list(VENUES))   # 振り返り用の予想(全場)
    return got, remaining


def push():
    """取れた分をすぐ GitHub に保存する(画面はリポジトリから直接読む)。"""
    def run(*a):
        return subprocess.run(list(a), capture_output=True, text=True)
    paths = [p for p in (os.path.join(DATA, "before"), os.path.join(DATA, "live"), os.path.join(DATA, "pred"), os.path.join(DATA, "series"), os.path.join(DATA, "expect")) if os.path.exists(p)]
    if not paths:
        return
    run("git", "add", *paths)
    if run("git", "diff", "--cached", "--quiet").returncode == 0:
        return
    # 結果(速報)が新しく入ったら、保存のあとで公開し直す(収支タブのカレンダーに当日分を出すため)
    staged = run("git", "diff", "--cached", "--name-only").stdout.split()
    new_res = any(p.startswith("data/live/") and p.endswith("_res.json") for p in staged)
    run("git", "commit", "-m", f"直前情報 {dt.datetime.now(JST):%Y-%m-%d %H:%M}")
    for _ in range(3):
        # 同じファイルを別の実行が書いていても止まらないよう、ぶつかったら手元(新しく取った方)を優先する
        if run("git", "pull", "--rebase", "-q", "-X", "theirs").returncode != 0:
            run("git", "rebase", "--abort")
        if run("git", "push", "-q").returncode == 0:
            if new_res:
                redeploy()
            return
        time.sleep(5)
    print("保存に失敗(次の回でまとめて保存します)")


_last_deploy = [0.0]
_pending_deploy = [False]
REDEPLOY_GAP = 20 * 60   # 公開し直しは20分に1回まで(2026/12/22。結果ごとに1日70回以上動いていた。速報の結果は画面がリポジトリから直接読む)


def redeploy(force=False):
    """公開(pages)を動かす。失敗しても取得は続ける(夜の結果取得のあとにも公開し直される)。"""
    if not force and time.time() - _last_deploy[0] < REDEPLOY_GAP:
        _pending_deploy[0] = True
        return
    _last_deploy[0] = time.time()
    _pending_deploy[0] = False
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo or not os.environ.get("GH_TOKEN"):
        return
    r = subprocess.run(["gh", "api", "-X", "POST", f"repos/{repo}/actions/workflows/pages.yml/dispatches", "-f", "ref=main"],
                       capture_output=True, text=True)
    print("公開し直し: " + ("依頼しました" if r.returncode == 0 else f"失敗 {r.stderr.strip()[:200]}"))


def main():
    # --loop 分: 指定した時間まで5分ごとに取り続ける(GitHub の定期実行は遅れたり飛んだりするため)
    if "--fill" in sys.argv:
        fill_day(sys.argv[sys.argv.index("--fill") + 1])
        return
    if "--loop" not in sys.argv:
        fetch_once()
        return
    limit = float(sys.argv[sys.argv.index("--loop") + 1])
    start = time.time()
    queued = False
    while True:
        t_cycle = time.time()
        try:
            _, remaining = fetch_once()
            push()
        except Exception as e:  # 1回失敗しても続ける
            print(f"失敗 {e}")
            remaining = True
        if not remaining:
            print("今日のレースは終わりました")
            break
        if STALL >= 2 and restart_elsewhere():
            break
        # 終わる15分前に、まだレースが残っていれば次の実行を予約する(終わったらすぐ次が始まる)
        if not queued and time.time() - start > (limit - 15) * 60:
            queued = queue_next()
        if time.time() - start > limit * 60:
            print("時間になったので終了(次の実行に引き継ぎ)")
            break
        # 次の5分ごとの取得までは、NEAR_SEC 秒ごとに締切直前のオッズ(と展示後の予想)、1分ごとに結果の速報を見る
        tick = 0
        pend_push, last_push = False, time.time()
        while time.time() - t_cycle < 300 - NEAR_SEC:
            t_tick = time.time()
            changed = False
            try:
                changed |= near_odds()
            except Exception as e:
                print(f"直前オッズ失敗 {e}")
            if tick % max(1, 60 // NEAR_SEC) == max(1, 60 // NEAR_SEC) - 1:
                try:
                    changed |= bool(results_only())
                except Exception as e:
                    print(f"結果(速報)失敗 {e}")
            if changed:
                pend_push = True
            # コミットは60秒に1回まで(2026/12/22。30秒ごとに保存していて1日400回を超えていた)
            if pend_push and time.time() - last_push >= PUSH_GAP:
                push()
                pend_push, last_push = False, time.time()
            if _pending_deploy[0] and time.time() - _last_deploy[0] >= REDEPLOY_GAP:
                redeploy()
            tick += 1
            time.sleep(max(1, NEAR_SEC - (time.time() - t_tick)))
        if pend_push:
            push()
        time.sleep(max(5, 300 - (time.time() - t_cycle)))
    if _pending_deploy[0]:
        redeploy(force=True)   # 終わるときに、まだ公開していない結果があれば公開し直す


if __name__ == "__main__":
    main()
