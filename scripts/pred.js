// 蒲郡の毎レース予想を保存する(振り返り用)。
//   node scripts/pred.js YYYYMMDD [場コード...]
// data/pred/YYYYMMDD/<場>.json に、レースごとに
//   pre : 展示前(出走表だけ)の予想。最初に1回だけ作る
//   post: 展示後(直前情報・オッズ込み)の予想。締切まで取り直し、締切後は固定
// を残す。計算は画面(index.html)の出目確率と同じ関数を読み込んで使う。
const fs = require("fs");
const path = require("path");
const ROOT = path.join(__dirname, "..");
const J = (p) => { try { return JSON.parse(fs.readFileSync(path.join(ROOT, p), "utf8")); } catch (e) { return null; } };

// index.html から必要な関数・定数だけ取り出す
const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");
function pick(name) {
  let i = html.indexOf(`\nfunction ${name}(`);
  if (i < 0) i = html.indexOf(`\nasync function ${name}(`);
  if (i < 0) i = html.indexOf(`\nconst ${name} =`);
  if (i < 0) throw new Error(`index.html に ${name} がない`);
  const start = i + 1, first = html.slice(start, html.indexOf("\n", start)).trimEnd();
  if (!/[{\[(]$/.test(first)) return first;
  const e = html.indexOf("\n}", start);
  return html.slice(start, html.indexOf("\n", e + 1));
}
const NAMES = ["ZERO", "CLS_NUM", "demeQ", "demeAdjust", "featGroups", "defaultMask", "raceKind", "ladyCC", "biasFor", "demeTri", "ARE", "WIND", "areWind", "areOf",
  // 勝負駆けの補正(節間の得点率から条件を出す)
  "PTS_TBL", "PTS_OUT", "isTrial", "trialKind", "ptsKind", "wCmp", "addDay", "dayPath", "isPrelimDay", "prelimRaces", "raceOutcome", "seriesPoints", "borderOthers", "statusText",
  "KAKE_ADJ", "SG_FIRST", "sgFirstCourses", "kakeRules", "kakeTri", "kakeLabels", "kakeByCourse", "isPrelimFinal", "kakeConds",
  // 自動の仮想スリット(画面の出目確率と同じ)
  "SLIT_LV", "slitRatio", "slitStOf", "slitAuto", "slitTri", "SLIT_WARN_X", "SLIT_GAP_K", "slitWarnOf", "SLIT_AUTO_W", "SLIT_AUTO_WS", "slitAutoW", "slitAutoWarn", "SLIT_CONF_HI", "slitConfOf", "slitApply",
  // 攻め手予想(自動、表示と振り返り用。出目には入れない)
  "atkX", "attackPredict", "modelFor",
  // 市場のオッズに予想と材料を足した見込み(mixBets)で使う
  "KUSE_W", "KUSE_W_SG", "raceSG", "kuseOf", "kuseTri", "NIGE_MU", "nigeOf", "NOKO_CUT", "kimBuildTri", "KIM_B3", "kimPredict", "KIM_OTH_SC", "kimAlign",
  // 展開買い目(画面の「決まり手から組む」と同じ計算)
  "KABE", "kabeOf", "kabeTri", "kabeKim", "slitApply", "sdPredict", "sdKey", "sdTri", "nokoOf", "NIGE_W", "nigeTri", "KIM_TSUKI", "kimTsuki"];
const src = NAMES.map(pick).join("\n");
var state = {};
eval(src.replace(/^const /gm, "var "));
// 画面の読み込み関数の代わり(ローカルのファイルを読む)
var cache = {};
var cached = async (p) => J(p);
var dayFile = async (d) => J(dayPath(d));
var liveRes = async (d, code, no) => J(`data/live/${d.replace(/-/g, "")}/${code}_${String(no).padStart(2, "0")}_res.json`);
var nowJST = () => { const x = new Date(Date.now() + 9 * 3600 * 1000).toISOString(); return { date: x.slice(0, 10), time: x.slice(11, 16) }; };

const day = process.argv[2];
const codes = process.argv.slice(3).length ? process.argv.slice(3) : ["07"];
const date = `${day.slice(0, 4)}-${day.slice(4, 6)}-${day.slice(6, 8)}`;
const dayData = J(`data/races/${day.slice(0, 4)}/${day}.json`);
state.date = date;
state.day = dayData;
if (!dayData) process.exit(0);
const MODEL0 = J("data/model/weights.json"), MODEL_SHIN = J("data/model/weights_shin.json"), vs = J("data/stats/venues.json");
let model = MODEL0;   // 進入が枠なりでないレースは predict() で weights_shin.json の重みに切り替える(modelFor)
const ATK_MODEL = J("data/model/attack.json");
const MIX = J("data/model/mix.json"), KIM_TRI = J("data/model/kim_tri.json"), KIM_MODEL = J("data/model/kimarite.json");
globalThis.GCOURSE = J("data/model/gcourse.json");   // SG・G1でのコース別成績
const nowD = new Date(Date.now() + 9 * 3600 * 1000).toISOString();
const now = nowD.slice(11, 16), today = nowD.slice(0, 10);
const SPLIT = 12;

// 穴12点: 決まった形(12点)ごとに、期待値(確率×オッズの合計)が最大になる艇を選ぶ。
//   A 1-4-4: X-ABCD-ABCD / B 1-3-5: X-ABC-残り全部 / C 2-3-5: XY-XYZ-(1艇除く5艇)
//   D 2-4-4: XY-XYZW-XYZW / E 3艇ボックス×2 。best はその中で期待値が最大の形
function ana12(tri, o3) {
  const B = ["1", "2", "3", "4", "5", "6"];
  const P = Object.fromEntries(tri.map((t) => [t.k, t.p]));
  const comb = (a, n) => (n === 0 ? [[]] : a.flatMap((x, i) => comb(a.slice(i + 1), n - 1).map((r) => [x, ...r])));
  const perm = (h, s2, s3) => h.flatMap((a) => s2.flatMap((b) => s3.filter((c) => a !== b && b !== c && a !== c).map((c) => `${a}-${b}-${c}`)))
    .filter((k) => new Set(k.split("-")).size === 3);
  const sh = { A: [], B: [], C: [], D: [], E: [] };
  for (const h of B) {
    const o = B.filter((x) => x !== h);
    comb(o, 4).forEach((s) => sh.A.push({ f: `${h}-${s.join("")}-${s.join("")}`, k: perm([h], s, s) }));
    comb(o, 3).forEach((s) => sh.B.push({ f: `${h}-${s.join("")}-${o.join("")}`, k: perm([h], s, o) }));
  }
  for (const hh of comb(B, 2)) {
    const o = B.filter((x) => !hh.includes(x));
    for (const c of o) for (const ex of o) if (ex !== c) {
      const s3 = B.filter((x) => x !== ex);
      sh.C.push({ f: `${hh.join("")}-${[...hh, c].sort().join("")}-${s3.join("")}`, k: perm(hh, [...hh, c], s3) });
    }
    comb(o, 2).forEach((s) => { const g = [...hh, ...s].sort(); sh.D.push({ f: `${hh.join("")}-${g.join("")}-${g.join("")}`, k: perm(hh, g, g) }); });
  }
  const t3 = comb(B, 3);
  for (let i = 0; i < t3.length; i++) for (let j = i + 1; j < t3.length; j++)
    sh.E.push({ f: `BOX${t3[i].join("")}+BOX${t3[j].join("")}`, k: [...perm(t3[i], t3[i], t3[i]), ...perm(t3[j], t3[j], t3[j])] });
  const r4 = (x) => Math.round(x * 10000) / 10000;
  const out = {};
  let best = null;
  for (const [name, cands] of Object.entries(sh)) {
    let top = null, tv = -1;
    for (const c of cands) { const v = c.k.reduce((s, k) => s + (P[k] || 0) * (o3[k] || 0), 0); if (v > tv) { tv = v; top = c; } }
    out[name] = { f: top.f, k: top.k, ev: r4(tv / 12), p: r4(top.k.reduce((s, k) => s + (P[k] || 0), 0)) };
    if (!best || out[name].ev > out[best].ev) best = name;
  }
  out.best = best;
  return out;
}

// 穴12点・絞り込み(ana12x): 12倍未満の目を除いて期待値(確率×オッズの合計)が最大の形を選び直し、12倍以上の目だけ買う。
//   予想逃げ率が場平均(枠なりのレースで1コースが1着の率、2023/11〜2026/11)より5pt以上低く、買う目の期待値(平均)が1.4以上のときだけ。
//   過去データ(2025/11〜2026/11・主な5場・最終オッズ)で 2,407R 回収85.6%(前半85.5%・後半85.7%)。2026/11/30 に実績で追い始めた
const NIGE_AVG = { "06": 0.552, "07": 0.581, "08": 0.605, "11": 0.547, "12": 0.591, "13": 0.602, "15": 0.584, "18": 0.641, "19": 0.625, "24": 0.64 };
function ana12x(tri, o3, nige, code) {
  const avg = NIGE_AVG[code];
  if (!avg) return null;
  const P = Object.fromEntries(tri.map((t) => [t.k, t.p]));
  const B = ["1", "2", "3", "4", "5", "6"];
  const comb = (a, n) => (n === 0 ? [[]] : a.flatMap((x, i) => comb(a.slice(i + 1), n - 1).map((r) => [x, ...r])));
  const perm = (h, s2, s3) => h.flatMap((a) => s2.flatMap((b) => s3.filter((c) => a !== b && b !== c && a !== c).map((c) => `${a}-${b}-${c}`)));
  const cands = [];
  for (const h of B) {
    const o = B.filter((x) => x !== h);
    comb(o, 4).forEach((s) => cands.push(perm([h], s, s)));
    comb(o, 3).forEach((s) => cands.push(perm([h], s, o)));
  }
  for (const hh of comb(B, 2)) {
    const o = B.filter((x) => !hh.includes(x));
    for (const c of o) for (const ex of o) if (ex !== c) cands.push(perm(hh, [...hh, c], B.filter((x) => x !== ex)));
    comb(o, 2).forEach((s) => { const g = [...hh, ...s].sort(); cands.push(perm(hh, g, g)); });
  }
  const t3 = comb(B, 3);
  for (let i = 0; i < t3.length; i++) for (let j = i + 1; j < t3.length; j++) cands.push([...perm(t3[i], t3[i], t3[i]), ...perm(t3[j], t3[j], t3[j])]);
  let top = null, tv = -1;
  for (const ks of cands) { const v = ks.reduce((s, k) => s + ((o3[k] || 0) >= 12 ? (P[k] || 0) * o3[k] : 0), 0); if (v > tv) { tv = v; top = ks; } }
  const k = (top || []).filter((x) => (o3[x] || 0) >= 12);
  const ev = k.length ? Math.round(tv / k.length * 10000) / 10000 : 0;
  const cond = nige <= avg - 0.05;
  return { k, ev, nige: Math.round(nige * 10000) / 10000, avg, buy: cond && ev >= 1.4 && k.length > 0 };
}

// 期待値軸(axev): 予想逃げ率60%以上のレースで、1コースの艇を頭に、1-軸-他・1-他-軸 の8点(3連単)。
// 軸は8点の期待値(確率×オッズ)の平均が一番高い艇。その艇の2・3着率(予想)が40%以上のときだけ買う。
// 過去データ(2025/11〜・最終オッズ)で 94.9%(539R、前半101・後半89)。2026/12/1から実績で追う
function axisEv(tri, o3, h, p23) {   // p23: 艇ごとの2着率＋3着率(予想の着順確率 adj.q のまま)
  const P = Object.fromEntries(tri.map((t) => [t.k, t.p]));
  const nige = tri.filter((t) => t.k.startsWith(h + "-")).reduce((a, t) => a + t.p, 0);
  const B = ["1", "2", "3", "4", "5", "6"].filter((x) => x !== h);
  let best = null;
  for (const x of B) {
    const ks = B.filter((y) => y !== x).flatMap((y) => [`${h}-${x}-${y}`, `${h}-${y}-${x}`]);
    if (!ks.every((k) => o3[k] > 0)) continue;
    const ev = ks.reduce((a, k) => a + (P[k] || 0) * o3[k], 0) / ks.length;
    if (!best || ev > best.ev) best = { x, ks, ev };
  }
  if (!best) return null;
  const r4 = (v) => Math.round(v * 10000) / 10000;
  // 資金配分(予算2000円): 確率上位2点を厚張り、ほかの6点は当たれば約2000円戻る額(元返し)。厚張り2点は当たったときの払戻がそろうように
  // 過去データ(最終オッズ)で 101.2%(前半105.6・後半97.5)。元返しだけで残りが200円未満なら買わない
  const BUD = 2000, top = [...best.ks].sort((a, b) => (P[b] || 0) - (P[a] || 0)).slice(0, 2);
  const amt = Object.fromEntries(best.ks.filter((k) => !top.includes(k)).map((k) => [k, Math.ceil(BUD / o3[k] / 100) * 100]));
  const rest = BUD - Object.values(amt).reduce((a, v) => a + v, 0);
  let heavy = null;
  if (rest >= 200) {
    const iv = top.map((k) => 1 / o3[k]), sv = iv.reduce((a, v) => a + v, 0);
    top.forEach((k, i) => { amt[k] = Math.max(100, Math.floor(rest * iv[i] / sv / 100) * 100); });
    heavy = best.ks.map((k) => [k, amt[k], o3[k]]);
  }
  return { axis: best.x, k: best.ks, ev: r4(best.ev), nige: r4(nige), p23: r4(p23[best.x] || 0), buy: nige >= 0.6 && (p23[best.x] || 0) >= 0.4, heavy };
}

// オッズの売れ方で絞る軸買い(2026/12/1から実績で追う。過去データは最終オッズで判定):
//   人気の1着率 = 3連単オッズの逆数を合計1にそろえて頭ごとに足したもの。予想の1着率は adj.q のまま
//   axev_ua: 一般〜G2・1コースA級・1コースの頭が予想より5pt以上売れていない → 期待値軸(2・3着率40%以上だけ、逃げ率の条件なし) 8点。過去 133.3%(253R、前半120・後半145)
//   axr_b:   一般〜G2・1コースB級・1コースの頭が予想より5pt以上売れていない・A級(2〜6コース)の頭が予想より5pt以上売れすぎ
//            → 2・3着率1位の艇を軸に 1-軸-他・1-他-軸、確率の低い目から合計10%分を切る。過去 99.0%(736R、前半113・後半87)
function axisMarket(tri, o3, order, q, ents, grade, p23) {
  if (!grade || grade === "SG" || grade === "G1") return null;
  const h = String(order[1]), mk = {};
  let s = 0;
  for (const [k, o] of Object.entries(o3)) if (o > 0) { const b = k.split("-")[0]; mk[b] = (mk[b] || 0) + 1 / o; s += 1 / o; }
  if (!s) return null;
  for (const b in mk) mk[b] /= s;
  const md = (c) => q[c]?.[0] || 0, cls = (c) => String(ents[order[c]]?.class || "");
  const under = md(1) - (mk[h] || 0);
  let over = -1;
  for (let c = 2; c <= 6; c++) if (cls(c).startsWith("A")) over = Math.max(over, (mk[String(order[c])] || 0) - md(c));
  const r4 = (v) => Math.round(v * 10000) / 10000;
  const out = { under: r4(under), over: r4(over), c1: cls(1) };
  // axev_ua
  const ev = axisEv(tri, o3, h, p23);
  if (ev) out.ua = { axis: ev.axis, k: ev.k, buy: cls(1).startsWith("A") && under >= 0.05 && ev.p23 >= 0.4 };
  // axr_b
  const B = ["1", "2", "3", "4", "5", "6"].filter((x) => x !== h);
  const x = B.reduce((a, b) => ((p23[b] || 0) > (p23[a] || 0) ? b : a), B[0]);
  const P = Object.fromEntries(tri.map((t) => [t.k, t.p]));
  let ks = B.filter((y) => y !== x).flatMap((y) => [`${h}-${x}-${y}`, `${h}-${y}-${x}`]);
  const tot = ks.reduce((a, k) => a + (P[k] || 0), 0);
  let cum = 0;
  const cut = new Set([...ks].sort((a, b) => (P[a] || 0) - (P[b] || 0)).filter((k) => (cum += (P[k] || 0) / tot) <= 0.1));
  ks = ks.filter((k) => !cut.has(k));
  out.rb = { axis: x, k: ks, buy: cls(1).startsWith("B") && under >= 0.05 && over >= 0.05 && ks.every((k) => o3[k] > 0) };
  return out;
}

// 2連単1位の目を頭・2着に固定した3連単。3着は確率の低い艇を切る
//   cut1: 1艇切(3点) / cut10・cut15・cut20: 3着になる確率の合計がその%を超えない所まで下から削る
//   o2: その2連単のオッズ。syn: 各買い目の3連単の合成オッズ(オッズがある時だけ)。
//   切替 = o2 > syn なら同じ金額で2連単1点、そうでなければ3連単
function ex3(tri, exs, o3, o2s) {
  const [top, pt] = exs[0];
  const rest = tri.filter((t) => t.k.startsWith(top + "-")).sort((a, b) => b.p - a.p);
  const r4 = (x) => Math.round(x * 10000) / 10000;
  const one = (t) => ({ k: t.k, p: r4(t.p), o: o3[t.k] || null });
  const cutTo = (x) => { const c = [...rest]; let cut = 0;
    while (c.length > 1 && cut + c[c.length - 1].p / pt <= x + 1e-12) { cut += c[c.length - 1].p / pt; c.pop(); }
    return c; };
  const syn = (ks) => (ks.every((t) => o3[t.k] > 0) ? Math.round(100 / ks.reduce((s, t) => s + 1 / o3[t.k], 0)) / 100 : null);
  const sets = { cut1: rest.slice(0, 3), cut10: cutTo(0.1), cut15: cutTo(0.15), cut20: cutTo(0.2) };
  const out = { k: top, p: r4(pt), o2: o2s[top] || null };
  for (const [n, ks] of Object.entries(sets)) { out[n] = ks.map(one); out[n + "_syn"] = syn(ks); }
  return out;
}

// 予想とオッズを混ぜた確率(過去データで一番当たった比率: 予想0.18・オッズ0.90)で期待値を出す
//  bl2 : 2連単 確率上位3つで期待値が一番高い目(1.1以上)の1点
//  bl10: 1位固定10%切替(2連単1位を固定、3連単の下10%を削り、2連単の方が高ければ2連単)。買う形の期待値1.1以上
const BL_A = 0.18, BL_B = 0.90, BL_EV = 1.1;
function blendBets(tri, o3, o2) {
  if (Object.keys(o3).length < 100) return null;
  const io = tri.map((t) => (o3[t.k] > 0 ? 1 / o3[t.k] : 0)), si = io.reduce((a, b) => a + b, 0);
  const lp = tri.map((t, i) => BL_A * Math.log(t.p + 1e-6) + BL_B * Math.log(io[i] / si + 1e-6));
  const mx = Math.max(...lp), ex = lp.map((x) => Math.exp(x - mx)), se = ex.reduce((a, b) => a + b, 0);
  const pb = {}; tri.forEach((t, i) => { pb[t.k] = ex[i] / se; });
  const out0 = { p3b: packP(pb) };
  const p2 = {}; for (const [k, p] of Object.entries(pb)) { const k2 = k.split("-").slice(0, 2).join("-"); p2[k2] = (p2[k2] || 0) + p; }
  const ord2 = Object.entries(p2).sort((a, b) => b[1] - a[1]);
  const r2 = (x) => Math.round(x * 100) / 100;
  const out = out0;
  const c2 = ord2.slice(0, 3).filter(([k, p]) => o2[k] > 0 && p * o2[k] >= BL_EV).sort((a, b) => b[1] * o2[b[0]] - a[1] * o2[a[0]]);
  if (c2.length) { const [k, p] = c2[0]; out.bl2 = { ev: r2(p * o2[k]), buy: [[k, 100, o2[k]]] }; }
  const [top, pt] = ord2[0];
  const c = Object.keys(pb).filter((k) => k.startsWith(top + "-")).sort((a, b) => pb[b] - pb[a]);
  let cut = 0;
  while (c.length > 1 && cut + pb[c[c.length - 1]] / pt <= 0.1 + 1e-12) { cut += pb[c[c.length - 1]] / pt; c.pop(); }
  if (c.every((k) => o3[k] > 0)) {
    const syn = 1 / c.reduce((a, k) => a + 1 / o3[k], 0);
    if (o2[top] > syn) { if (pt * o2[top] >= BL_EV) out.bl10 = { ev: r2(pt * o2[top]), buy: [[top, 100 * c.length, o2[top]]] }; }
    else { const ps = c.reduce((a, k) => a + pb[k], 0); if (ps * syn >= BL_EV) out.bl10 = { ev: r2(ps * syn), buy: c.map((k) => [k, 100, o3[k]]) }; }
  }
  return out;
}

const PERMS3 = [];
for (let a = 1; a <= 6; a++) for (let b = 1; b <= 6; b++) for (let c = 1; c <= 6; c++) if (a !== b && b !== c && a !== c) PERMS3.push(`${a}-${b}-${c}`);
const packP = (m) => PERMS3.map((k) => Math.round((m[k] || 0) * 10000));

const PER = 1000;   // 連複系(切替あり)の1点あたりの金額
function splitAmt(odds, total = PER) {
  const inv = odds.map((o) => 1 / o), sm = inv.reduce((a, b) => a + b, 0);
  const amt = inv.map((x) => Math.max(100, Math.round(total * x / sm / 100) * 100));
  while (amt.reduce((a, b) => a + b, 0) > total && Math.max(...amt) > 100) amt[amt.indexOf(Math.max(...amt))] -= 100;
  return amt;
}
const permsOf = (bs) => bs.length === 2 ? [[bs[0], bs[1]], [bs[1], bs[0]]]
  : bs.flatMap((a) => bs.filter((b) => b !== a).map((b) => [a, b, bs.find((c) => c !== a && c !== b)]));

// 連複系(本命寄りの出目確率)
//  f2ex: 2連複 確率上位3つで期待値が一番高い目(1.3以上)
//  f2x : 2連複 確率上位3つで期待値1.5以上(最大2点)。2連単2点の合成オッズの方が高ければ2連単に切替
//  f3x : 3連複 確率上位5つで期待値1.5以上(全部、びわこ・住之江は買わない)。3連複 / 3連単ボックス6点 / 1着率が一番低い艇の頭を切った4点 を期待値で比べて一番高い形
function f2of(adj, order, od, code, lean = 1) {
  const of2 = od?.["2f"] || {}, of3 = od?.["3f"] || {}, o2 = od?.["2t"] || {}, o3 = od?.["3t"] || {};
  const tri = slitCur(demeTri(adj.q, model, lean)).map((t) => ({ b: t.c.map((c) => order[c]), p: t.p }));
  const P3 = {}, pf = {}, pf3 = {}, win = {};
  for (const t of tri) {
    P3[t.b.join("-")] = t.p; win[t.b[0]] = (win[t.b[0]] || 0) + t.p;
    const k2 = t.b.slice(0, 2).sort((m, n) => m - n).join("="); pf[k2] = (pf[k2] || 0) + t.p;
    const k3 = [...t.b].sort((m, n) => m - n).join("="); pf3[k3] = (pf3[k3] || 0) + t.p;
  }
  const r4 = (x) => Math.round(x * 10000) / 10000, r2 = (x) => Math.round(x * 100) / 100;
  const tops = (pp, oo, n) => Object.entries(pp).sort((a, b) => b[1] - a[1]).slice(0, n)
    .map(([k, p]) => ({ k, p: r4(p), o: oo[k] || null, ev: oo[k] ? r2(p * oo[k]) : null }));
  const top = tops(pf, of2, 3);
  const best = top.filter((z) => z.ev != null).sort((a, b) => b.ev - a.ev)[0];
  const ok2 = Object.keys(of2).length >= 10, ok3 = Object.keys(of3).length >= 15 && Object.keys(o3).length > 60;
  const syn = (ks, oo) => ks.every((k) => oo[k] > 0) ? 1 / ks.reduce((a, k) => a + 1 / oo[k], 0) : null;
  const f2x = !ok2 ? null : top.filter((z) => z.ev != null && z.ev >= 1.5).sort((a, b) => b.ev - a.ev).slice(0, 2).map((z) => {
    const ks = permsOf(z.k.split("=").map(Number)).map((x) => x.join("-")), s = syn(ks, o2);
    if (s && s > z.o) { const a = splitAmt(ks.map((k) => o2[k])); return { ...z, syn: r2(s), buy: ks.map((k, i) => [k, a[i], o2[k]]) }; }
    return { ...z, syn: s ? r2(s) : null, buy: [[z.k, PER, z.o]] };
  });
  const f3x = !ok3 || ["11", "12"].includes(code) ? null : tops(pf3, of3, 5).filter((z) => z.ev != null && z.ev >= 1.5).map((z) => {
    const bs = z.k.split("=").map(Number), lo = bs.reduce((m, b) => ((win[b] || 0) < (win[m] || 0) ? b : m), bs[0]);
    const k6 = permsOf(bs).map((x) => x.join("-")), k4 = k6.filter((k) => Number(k[0]) !== lo);
    const c = [{ ev: z.ev, buy: [[z.k, PER, z.o]], f: "3連複" }];
    const s6 = syn(k6, o3), s4 = syn(k4, o3);
    if (s6) c.push({ ev: k6.reduce((a, k) => a + (P3[k] || 0), 0) * s6, ks: k6, f: "ボックス" });
    if (s4) c.push({ ev: k4.reduce((a, k) => a + (P3[k] || 0), 0) * s4, ks: k4, f: `${lo}頭切り` });
    const w = c.sort((a, b) => b.ev - a.ev)[0];
    if (w.ks) { const a = splitAmt(w.ks.map((k) => o3[k])); w.buy = w.ks.map((k, i) => [k, a[i], o3[k]]); }
    return { ...z, form: w.f, buy: w.buy };
  });
  return { f2: top, f2ex: ok2 && best && best.ev >= 1.3 ? [best] : null, f2x: f2x?.length ? f2x : null, f3x: f3x?.length ? f3x : null, p3h: packP(P3) };
}

// 自動のスリット予想の重みは買い方ごと(2025/11〜・9,255R・最終オッズで重み0〜5を比べ、前半・後半の悪い方が一番良く、重み0より2pt以上良いもの)。
//   2連複期待値・2連複1.5切替 0.5、混ぜた確率 1位固定10% 1、穴・穴12点 2、穴12点 絞り込み 3、ほかは0(使わない)
const SLIT_STRAT_W = { f2: 0.5, bl10: 1, ana: 2, ana12x: 3 };
// 正確性重視(画面の寄せ方と同じ: 補正表を pair.pow 乗・自動スリット0.5)で計算する本命系の買い方(2026/12/11〜)。
//   2025/11〜・9,255R・最終オッズで前半・後半とも良くなったものだけ: 展示後 本命 84.7→85.5、2連単期待値・流し切替 94.3→96.7、
//   混ぜた確率 2連単1点 115.8→121.3、1位固定10%切替 混戦除き 100.0→103.5。保存は hon_a・ex_a・ex1_a・bl2_a・ex3_a
const SLIT_ACC_W = 0.5;
let SLIT_CUR = { r: null, w: 0 };
const slitCur = (tri) => (SLIT_CUR.r && SLIT_CUR.w ? slitTri(tri, SLIT_CUR.r, SLIT_CUR.w) : tri);
// 市場のオッズを出発点に、予想(正確性重視・決まり手から組む)と材料(展示のクセ・逃げ以外の成績・A級1艇・得意コース・頭のコース)を足した3連単の見込み。
// log p = a×log(市場) + Σ係数×材料(data/model/mix.json)。見込みが市場の1.3倍以上・20倍まで(mix13)と1.4倍以上・50倍まで(mix14)の目を買う。
// 検証(10場・枠なり・オッズのある10,852R、前半で決めて後半で確かめる): 対数尤度 市場だけより +0.0101±0.0028。
//   回収率 1.3倍以上・20倍まで 103.6%・107.0%、1.4倍以上・50倍まで 135.6%・108.9%(誤差 ±16〜39%)。2026/12/26から
function mixBets(code, race, order, adj, racers, ents, o3) {
  if (!MIX || !KIM_TRI || !KIM_MODEL || Object.keys(o3).length < 100) return null;
  const sg = false, kq = kuseOf(racers, order), nz = nigeOf(racers, order);
  const accRaw = demeTri(adj.q, model, "acc");
  const accT = kuseTri(accRaw, kq, "acc", sg);
  state.venue = code;
  const kp = kimAlign(kimPredict(KIM_MODEL, model, adj.Z, order, racers, ents[order[3]]?.class), accRaw);
  const kimT = kp ? kuseTri(kimBuildTri(accRaw, demeTri(adj.q, model, "0"), kp, KIM_TRI, null), kq, "kim", sg) : accT;
  const key = (c) => c.map((x) => order[x]).join("-");
  const pA = {}, pK = {};
  accT.forEach((t) => { pA[t.c.join("")] = t.p; }); kimT.forEach((t) => { pK[t.c.join("")] = t.p; });
  const cls = [0, 1, 2, 3, 4, 5, 6].map((c) => c ? (CLS_NUM[ents[order[c]]?.class] || 0) >= 3 : false);
  const nA = cls.filter(Boolean).length;
  const apt = (c, j) => {   // 得意コース: そのコースの率(全コースの率へ apt_k 走分寄せる)÷全コースの率 のログ、コースの平均を引く
    const v = racers[order[c]]?.capt;
    if (!v) return 0;
    const al = v.reduce((a, x) => [a[0] + x[0], a[1] + x[1], a[2] + x[2]], [0, 0, 0]), own = v[c - 1];
    const b = (al[j] + 1) / (al[0] + 2);
    return Math.log((own[j] + MIX.apt_k * b) / (own[0] + MIX.apt_k)) - Math.log(b) - (j === 1 ? MIX.apt_mu1 : MIX.apt_mu3)[c];
  };
  const A1 = [0, 1, 2, 3, 4, 5, 6].map((c) => (c ? apt(c, 1) : 0)), A3 = [0, 1, 2, 3, 4, 5, 6].map((c) => (c ? apt(c, 2) : 0));
  const inv = {};
  let si = 0;
  const rows = [];
  for (let x = 1; x <= 6; x++) for (let y = 1; y <= 6; y++) for (let z = 1; z <= 6; z++) {
    if (x === y || y === z || x === z) continue;
    const k = key([x, y, z]), o = o3[k] > 0 ? o3[k] : 0;
    inv[k] = o ? 1 / o : 0; si += inv[k];
    rows.push({ c: [x, y, z], k, o });
  }
  if (!(si > 0)) return null;
  const sc = rows.map((r) => {
    const [x, y, z] = r.c, m = Math.max(inv[r.k] / si, 1e-7), lm = Math.log(m), cc = r.c.join("");
    r.m = m;
    let s = MIX.a * lm + MIX.acc * (Math.log(Math.max(pA[cc] || 0, 1e-9)) - lm) + MIX.kim * (Math.log(Math.max(pK[cc] || 0, 1e-9)) - lm);
    s += MIX.kuse[0] * kq[x] + MIX.kuse[1] * kq[y] + MIX.kuse[2] * kq[z];
    s += x === 1 ? MIX.nige[0] * nz[y][0] : MIX.nige[1] * nz[x][1] + MIX.nige[2] * nz[y][2];
    if (nA === 1 && cls[x]) s += MIX.loneA1;
    s += MIX.apt[0] * A1[x] + MIX.apt[1] * A3[y] + MIX.apt[2] * A3[z] + (MIX.head[x] || 0);
    return s;
  });
  const mx = Math.max(...sc), ex = sc.map((v) => Math.exp(v - mx)), sm = ex.reduce((a, b) => a + b, 0);
  const r4 = (v) => Math.round(v * 10000) / 10000;
  const all = rows.map((r, i) => ({ k: r.k, p: r4(ex[i] / sm), o: r.o || null, r: Math.round(ex[i] / sm / r.m * 100) / 100 }));
  const pick = (lo, oh) => all.filter((t) => t.o && t.o <= oh && t.r >= lo).sort((a, b) => b.r - a.r);
  return { r13: pick(1.3, 20), r14: pick(1.4, 50), top: all.sort((a, b) => b.p - a.p).slice(0, 10) };
}
// 展開買い目(2026/12/27 午後〜): 決まり手(展開)を先に3つ決めて、それぞれの決まり手だけの並びで6点ずつ組む。頭は3つとも別の艇なので目は重ならない。オッズは使わず毎レース出す
//   s[0] 本命 = 確率が一番高い決まり手 / s[1] 抑え = 残りで場の平均を一番大きく上回る決まり手 / s[2] 穴 = その次。平均を上回るものがなければ確率が一番高い決まり手(up: 0)
//   cx 穴に足す目(これだけオッズを使う): 本命以外で平均を上回る決まり手の艇を頭に、頭ごとに確率の高い6点のうち、期待値(確率×オッズ)1.3以上・20倍以上で、上の18点に入っていない目。null = オッズがまだ
// 検証(2025/10〜2026/12・10場 29,120R、選手成績は毎月その時点まで、節間成績なし): 本命 的中39.8%・回収81.3% / 抑え 11.7%・78.6%(平均超80.5%・なし66.7%) / 穴 6.7%・74.9%(平均超78.6%・なし70.0%)
//   穴に足す目(最終オッズのある14,315R中3,715R・平均2.5点): 的中1.7%・回収98.8±14.4%(前半119・後半83)。頭ごとに8点・12点まで広げると 90.5%・73.9% に下がる。平均を下回る艇まで広げると 75.5%
//   2026/12/28 同じ艇の決まり手を並べて出す形に: 63%のレースで2つ以上になる(抑えの54%・穴の23%・本命の6%)。6点のうち3〜4点は1つ目と重なることが多い
//   1つ目(確率が高いほう) 抑え 11.8%・77.5% / 穴 6.8%・75.2%、2つ目以降まとめて 的中18.9%・回収77.5±1.7%
//   それまでの 本線(確率順の6点)82.4%・逆目 77.7% とは誤差の範囲。確率順だと違う展開の目が混ざるので、展開ごとに分けた
// 2026/12/27: 出目確率タブの「決まり手から組む」と同じ計算にそろえた(正確性重視の1着・内の壁・自動スリット・スロー/ダッシュ・残し率・展示のクセ・逃げ/逃げ以外の成績。
//   手で入れた補正は入らない)。それまでは補正の入らない出目から組んでいて、画面の上位6点と違っていた
//   まくり展開の補正(kimTsuki、全コース)を入れたあと(同じ29,094R): 本線 82.7→82.4%・逆目 78.0→78.5%・広げる 104.5→104.6%(どれも誤差の範囲)。決まり手の確率は良くなる
// 展開買い目の並びだけの補正(2026/12/28〜。出目確率の数字は変えない): 4コースのまくりでは、まくられる3コースが2・3着に来る目を半分に下げる。道中で上がってくる分があるので切らない
//   検証(2025/10〜2026/12、4コースのまくりが場の平均より高い9,594R・6点): 回収 79.2→81.6%(差 +2.4±1.9、前半76→80・後半82→83)。完全に切ると +1.2±2.4
//   実際の枠(本命・抑え・穴に出た4コースのまくり 10,523枠): 回収 73.0→76.4%(前半69.5→74.9・後半76.5→78.0)。抑え全体は 77.5→78.5%
//   ほかの決まり手で同じことをすると下がる(逃げ以外の全部で −1.4±0.8)。平均の並びへ全体を寄せる強弱も、今の強さがほぼ一番良い
const TK_SINK = { "4まくり": { c: 3, x: 0.5 } };
function kimScreenTri(code, race, order, adj, racers, ents, bi, kc) {
  const kb = kabeOf(racers, order), slitTab = J("data/model/slit_table.json"), slitW = slitWarnOf(J("data/model/slit_warn.json"), order, racers, ents, bi);
  const sdP = sdPredict(ATK_MODEL, model, adj.Z, order, racers, code, ents, bi), sdK = sdKey(slitTab, null, slitW, "kim", false);
  const tri = sdTri(slitApply(kabeTri(kakeTri(demeTri(adj.q, model, "acc"), kc), kb), slitTab, order, racers, model, null, slitW, "kim"), ATK_MODEL, sdP, sdK);
  const pr = kabeKim(kimPredict(KIM_MODEL, model, adj.Z, order, racers, ents[order[3]]?.class), kb);
  if (!pr) return null;
  const { kp, tri: triT } = kimTsuki(kimAlign(pr, tri), tri);   // まくり展開の補正
  const all = kimBuildTri(triT, demeTri(adj.q, model, "0"), kp, KIM_TRI, nokoOf(racers, order));
  // 決まり手1つだけで決まったときの出目(その決まり手の並びの倍率だけで組む)。p は その決まり手の確率 × その中での割合
  const scene = (q) => {
    const only = kp.map((z) => ({ ...z, p: z.k === q.k && z.t === q.t ? 1 : 0 }));
    const l = nigeTri(kuseTri(kimBuildTri(triT, demeTri(adj.q, model, "0"), only, KIM_TRI, nokoOf(racers, order)), kuseOf(racers, order), "kim", raceSG({ ...race, _v: code }, model.female)), nigeOf(racers, order), "kim").filter((t) => t.c[0] === q.k)
      .map((t) => (TK_SINK[`${q.k}${q.t}`]?.c === t.c[1] || TK_SINK[`${q.k}${q.t}`]?.c === t.c[2] ? { ...t, p: t.p * TK_SINK[`${q.k}${q.t}`].x } : t));
    const sm = l.reduce((x, t) => x + t.p, 0) || 1;
    return l.map((t) => ({ c: t.c, p: q.p * t.p / sm })).sort((x, y) => y.p - x.p);
  };
  return { kp, scene, all: nigeTri(kuseTri(all, kuseOf(racers, order), "kim", raceSG({ ...race, _v: code }, model.female)), nigeOf(racers, order), "kim") };
}
const TK_WIDE = { top: 6, ev: 1.3, odds: 20 };
function tenkaiBets(code, race, order, adj, racers, ents, bi, kc, o3) {
  if (!KIM_TRI || !KIM_MODEL) return null;
  state.venue = code;
  const r = kimScreenTri(code, race, order, adj, racers, ents, bi, kc);
  if (!r) return null;
  const key = (t) => t.c.map((c) => order[c]).join("-"), r4 = (x) => Math.round(x * 10000) / 10000;
  const pAll = Object.fromEntries(r.all.map((t) => [key(t), t.p]));   // その目が出る確率(全部の決まり手の合計)
  // めったに出ない決まり手(平均1.5%未満で予想も3%未満。画面の予想決まり手の表に出ないもの)は「平均を上回る」に入れない
  const ks = r.kp.filter((q) => q.k >= 1 && q.t !== "その他" && q.p >= 0.012), up = (q) => q.p > q.avg && (q.avg >= 0.015 || q.p >= 0.03);
  const best = (l, f) => l.reduce((a, q) => (!a || f(q) > f(a) ? q : a), null);
  const pk = [best(ks, (q) => q.p)];
  if (!pk[0]) return null;
  for (let i = 0; i < 2; i++) {
    const l = ks.filter((q) => q.k >= 2 && !pk.some((x) => x.k === q.k));   // 抑え・穴に逃げは入れない(配当が安く穴にならない)
    const q = best(l.filter(up), (q) => q.p - q.avg) || best(l, (q) => q.p);
    if (q) pk.push(q);
  }
  // 同じ艇で場の平均を上回る決まり手が2つ以上あれば、確率の高い順に全部出す(1つ目が s[i]、2つ目からは s[i].ex)。どの艇を選ぶかは上のまま
  // nr まくりの枠だけ: 内の艇(3つ内まで)が、そのコースで外の艇にまくられたときに3着以内に残った割合 [艇番, 名字, 割合, 回数, 全体との差]。10回以上ある選手だけ(表示用。並びには NOKO で前から入っている)
  const nk = nokoOf(racers, order);
  const nr = (q) => (q.t !== "まくり" ? {} : { nr: [1, 2, 3, 4, 5].filter((c) => c < q.k && q.k - c <= 3 && nk[c] && nk[c][1] >= 10 && nk[c][2] != null).map((c) => [order[c], String(ents[order[c]]?.name || "").split(/[\s　]+/)[0], nk[c][2], nk[c][1], nk[c][0]]) });
  const set = (q) => ({ ...nr(q), t: q.t, p: r4(q.p), a: r4(q.avg), up: up(q) ? 1 : 0, it: r.scene(q).slice(0, 6).map((t) => ({ k: key(t), p: r4(pAll[key(t)] || t.p) })) });
  const s = pk.map((q) => {
    const l = ks.filter((x) => x.k === q.k && up(x)).sort((x, y) => y.p - x.p), m = l[0] && up(q) ? l : [q];
    return { b: order[q.k], ...set(m[0]), ex: m.slice(1).map(set) };
  });
  let cx = null;
  if (Object.keys(o3 || {}).length > 60) {
    const used = new Set(s.flatMap((x) => [x, ...x.ex].flatMap((y) => y.it.map((z) => z.k)))), hs = new Set(ks.filter((q) => q.k >= 2 && q.k !== pk[0].k && up(q)).map((q) => q.k));
    cx = [...hs].flatMap((h) => r.all.filter((t) => t.c[0] === h).slice(0, TK_WIDE.top)).map((t) => ({ k: key(t), p: r4(t.p), o: o3[key(t)] || 0, e: t.p * (o3[key(t)] || 0) }))
      .filter((z) => !used.has(z.k) && z.o >= TK_WIDE.odds && z.e >= TK_WIDE.ev).sort((a, b) => b.p - a.p).map(({ e, ...z }) => z);
  }
  // n1 本命が逃げでないレースの逃げの6点(おすすめの組み方の「逃げ一本」用)
  const q1 = pk[0].k !== 1 ? r.kp.find((q) => q.k === 1 && q.t === "逃げ") : null;
  return { s, cx, ...(q1 ? { n1: { b: order[1], ...set(q1) } } : {}), in1: order[1] };   // in1: 1コースの艇番(おすすめの組み方で インを切る ときに使う)
}
function predictAll(code, race, bi, od, kake) {
  const base = predict(code, race, bi, od, kake, 0);
  const at = {};
  const get = (w) => (at[w] ||= predict(code, race, bi, od, kake, w));
  const f2 = get(SLIT_STRAT_W.f2), b1 = get(SLIT_STRAT_W.bl10), a2 = get(SLIT_STRAT_W.ana), a3 = get(SLIT_STRAT_W.ana12x);
  const ac = predict(code, race, bi, od, kake, SLIT_ACC_W, "acc");
  return { ...base, f2ex: f2.f2ex, f2x: f2.f2x, bl10: b1.bl10, ana: a2.ana, ana12: a2.ana12, ana12x: a3.ana12x,
    hon_a: ac.hon, ex_a: ac.ex, ex1_a: ac.ex1, bl2_a: ac.bl2 ?? null, ex3_a: ac.ex3, mix: base.mix ?? null,
    slitW: SLIT_CUR.r ? SLIT_STRAT_W : null,
    slitConf: SLIT_CUR.conf != null ? +SLIT_CUR.conf.toFixed(4) : null };   // 想定スリットの自信度(一番ありそうな形の確率)   // null = 注意の材料がそろわず、スリットを使っていない
}
function predict(code, race, bi, od, kake, sw = 0, lean) {
  const racers = Object.fromEntries(race.entries.map((e) => [e.boat, J(`data/stats/racers/${e.regno}.json`)]));
  const ents = Object.fromEntries(race.entries.map((e) => [e.boat, e]));
  let order = [0, 1, 2, 3, 4, 5, 6];
  if (bi?.start?.length === 6) order = [0, ...bi.start.map((s) => s.boat)];
  model = modelFor(MODEL0, MODEL_SHIN, order);
  const adj = demeAdjust(demeQ(order, racers, vs.venues[code].all, model), order, ents, racers, bi, model, { ...race, _v: code });
  const kc = { ...kakeByCourse(kake, order), sg0: sgFirstCourses(order, racers, state.day?.venues?.[code]?.grade, code, state.date) };   // 勝負駆け・SG初出場の補正(画面の出目確率と同じ)
  // 自動のスリット予想(のぞき・凹みの注意から作る1〜4コースの形)。重み sw は買い方ごと(predictAll)
  const slitTab = J("data/model/slit_table.json"), slitWn = slitWarnOf(J("data/model/slit_warn.json"), order, racers, ents, bi), slitR = slitAutoWarn(slitTab, slitWn);
  SLIT_CUR = { r: slitR, w: sw, conf: slitConfOf(slitWn) };
  const tri = slitCur(kakeTri(lean ? demeTri(adj.q, model, lean) : demeTri(adj.q), kc)).map((t) => ({ k: t.c.map((c) => order[c]).join("-"), p: t.p }));
  const ex = {}; tri.forEach((t) => { const k = t.k.split("-").slice(0, 2).join("-"); ex[k] = (ex[k] || 0) + t.p; });
  const exs = Object.entries(ex).sort((a, b) => b[1] - a[1]);
  const o3 = od?.["3t"] || {}, o2 = od?.["2t"] || {};
  const hasOdds = Object.keys(o3).length > 60;
  const r4 = (x) => Math.round(x * 10000) / 10000;
  const one = (t) => ({ k: t.k, p: r4(t.p), o: o3[t.k] || null });
  const win = {}; tri.forEach((t) => { const b = t.k[0]; win[b] = (win[b] || 0) + t.p; });
  const a = areOf({ "3連単": Object.fromEntries(tri.map((t) => [t.k, t.p])) }, code, bi?.weather);
  const fav = hasOdds ? Math.min(...Object.values(o3).filter((x) => x > 0)) : null;
  return {
    time: now, exh: !!bi?.start?.length, odds: od?.time || null, order: order.slice(1).join(""), used: adj.used,
    atk: (() => { const x = attackPredict(ATK_MODEL, model, adj.Z, order, racers, code, ents, bi); return x ? x.map((r) => r4(r.p)) : null; })(),   // 攻め手の確率 [なし,2,3,4,5]
    ...(Object.keys(kake || {}).length ? { kake, kakeAdj: kakeLabels(kc) } : {}),
    nige: r4(win[String(order[1])] || 0), win: Object.fromEntries(Object.entries(win).map(([b, p]) => [b, r4(p)])),
    top10: r4(a?.s ?? 0), are: a?.label || null, fav,
    split: fav != null && fav >= SPLIT, combo: fav != null && fav >= SPLIT && ["07", "19"].includes(code) && a && a.lvl >= 2,
    hon: tri.slice(0, 3).map(one),
    top10list: tri.slice(0, 10).map(one),
    p3: packP(Object.fromEntries(tri.map((t) => [t.k, t.p]))),   // 中間の出目確率(120通り×10000)
    // 2連単の確率上位3つ: オッズ・期待値と、同じ1着・2着の3連単4点流しの合成オッズ(高ければ3連単に切り替える)
    ex1: exs.slice(0, 3).map(([k, p]) => {
      const t3 = Object.entries(o3).filter(([kk, v]) => kk.startsWith(k + "-") && v > 0).map(([, v]) => v);
      const syn = t3.length === 4 ? Math.round(100 / t3.reduce((a, v) => a + 1 / v, 0)) / 100 : null;
      return { k, p: r4(p), o: o2[k] || null, ev: o2[k] ? Math.round(p * o2[k] * 100) / 100 : null, syn };
    }),
    // オッズがあるときだけ(最終オッズでの検証と同じ選び方)
    bal: hasOdds ? tri.slice(0, 10).filter((t) => o3[t.k] && t.p * o3[t.k] >= 1).sort((x, y) => y.p * o3[y.k] - x.p * o3[x.k]).slice(0, 5).map(one) : null,
    ex: hasOdds ? exs.slice(0, 3).filter(([k, p]) => o2[k] && p * o2[k] >= 1.2).sort((x, y) => y[1] * o2[y[0]] - x[1] * o2[x[0]]).slice(0, 1).map(([k, p]) => ({ k, p: r4(p), o: o2[k] })) : null,
    ana: hasOdds ? tri.filter((t) => (o3[t.k] || 0) >= 100 && t.p * o3[t.k] >= 1.5).sort((x, y) => y.p * o3[y.k] - x.p * o3[x.k]).slice(0, 5).map(one) : null,
    ana12: hasOdds ? ana12(tri, o3) : null,
    ana12x: hasOdds ? ana12x(tri, o3, win[String(order[1])] || 0, code) : null,
    axev: hasOdds ? axisEv(tri, o3, String(order[1]), Object.fromEntries([1, 2, 3, 4, 5, 6].map((c) => [String(order[c]), (adj.q[c]?.[1] || 0) + (adj.q[c]?.[2] || 0)]))) : null,
    axmk: hasOdds ? axisMarket(tri, o3, order, adj.q, ents, state.day?.venues?.[code]?.grade, Object.fromEntries([1, 2, 3, 4, 5, 6].map((c) => [String(order[c]), (adj.q[c]?.[1] || 0) + (adj.q[c]?.[2] || 0)]))) : null,
    // グランプリのトライアル(1st・2nd)だけ: 1コース頭・2〜4コースで2・3着の6点(3連単)
    trial: /トライアル/.test(race?.name || "") ? [2, 3, 4].flatMap((a) => [2, 3, 4].filter((b) => b !== a).map((b) => `${order[1]}-${order[a]}-${order[b]}`)) : null,
    ex3: ex3(tri, exs, o3, o2),
    ...(blendBets(tri, o3, o2) || {}),
    // 2連複(本命寄りの出目確率): 確率上位3つと、その中で期待値が一番高い目(1.3以上なら買い)
    ...f2of(adj, order, od, code),
    // 同じ2連複1.5切替を中間の出目確率で(過去データで一番良かった形)
    f2x_m: f2of(adj, order, od, code, 0.5).f2x,
    ...(!sw && !lean ? { tk: (() => { try { return tenkaiBets(code, race, order, adj, racers, ents, bi, kc, o3); } catch (e) { console.log("tk", e.message); return null; } })() } : {}),
    ...(!sw && !lean && hasOdds ? { mix: (() => { try { return mixBets(code, race, order, adj, racers, ents, o3); } catch (e) { console.log("mix", e.message); return null; } })() } : {}),
  };
}

(async () => {
for (const code of codes) {
  const v = dayData.venues?.[code];
  if (!v) continue;
  const file = `data/pred/${day}/${code}.json`;
  const out = J(file) || { date, venue: code, races: {} };
  let changed = false;
  for (const race of Object.values(v.races).sort((a, b) => a.no - b.no)) {
    const no = String(race.no).padStart(2, "0");
    const slot = out.races[race.no] = out.races[race.no] || {};
    const closed = date < today || (date === today && race.deadline && now >= race.deadline);  // 締切の時刻になったら固定(締切後のオッズは使わない)
    // 節間のまとめ(節間成績・節間平均の展示)。画面の withSeries と同じ
    const sm = J("data/model/series.json")?.[code], sr = J(`data/series/${day}/${code}.json`);
    const withS = (b) => (sr?.racers ? { ...(b || {}), series: sr, seriesModel: sm } : b);
    const kake = !slot.pre || !closed ? await kakeConds(date, code, race) : {};
    if (!slot.pre) { slot.pre = predictAll(code, race, withS(null), null, kake); changed = true; }
    if (!closed || !slot.post) {
      const bi = J(`data/before/${day}/${code}_${no}.json`);
      if (bi?.start?.length === 6 && !closed) {
        slot.post = predictAll(code, race, withS(bi), J(`data/live/${day}/${code}_${no}.json`), kake);
        changed = true;
      }
    }
  }
  if (changed) {
    fs.mkdirSync(path.join(ROOT, `data/pred/${day}`), { recursive: true });
    fs.writeFileSync(path.join(ROOT, file), JSON.stringify(out));
  }
  console.log(`予想 ${code} ${changed ? "保存" : "変更なし"}`);
}
})();
