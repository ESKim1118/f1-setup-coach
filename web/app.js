"use strict";
const $ = s => document.querySelector(s), main = $("#main");
const esc = x => String(x ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const clock = s => s == null ? "-" : `${Math.floor(s / 60)}:${(s % 60).toFixed(3).padStart(6, "0")}`;
const sgn = (x, n = 3) => { const t = Math.abs(x).toFixed(n); return (+t ? x > 0 ? "+" : "−" : "±") + t; };
const dec = x => typeof x === "number" ? x.toFixed(1).replace("-", "−") : esc(x);
const when = t => { const d = new Date(t * 1000); return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
const get = async u => { const r = await fetch(u); if (!r.ok) throw new Error(r.status); return r.json(); };
const post = a => fetch("/api/act", {method: "POST", headers: {"Content-Type": "application/json", "X-Coach": "1"}, body: JSON.stringify(a)}).then(r => r.json());
let S = null, tab = "coach", purpose = "auto", drawn = "", dead = false, unwiped = false;
let hist = "", at = null, F = {track: null, car: ""}, C = {lap: null, ref: null}, zoom = null, turn = 0, back = 0, LC = null, kind = "", going = false, fail = false;
const sub = {history: "list", style: "me"}, open = new Set();
const q = () => purpose === "auto" ? "" : "purpose=" + purpose;
const en = k => (S.params.find(p => p.k === k) || {}).en || "";
const lv = s => s <= 0 ? ["좋음", "m0"] : s < .35 ? ["조금", "m1"] : s < .8 ? ["꽤 있음", "m2"] : ["심함", "m3"];
const TC = ["TC 끔", "TC 중간", "TC 전체"];
const WORD = {good: "좋아짐", bad: "나빠짐", same: "비슷"};
const word = v => v.apart ? "비교 안 함" : v.state === "same" && v.dlap != null && Math.abs(v.dlap) >= .1 ? "확실하지 않음" : WORD[v.state];      // 랩타임은 달라졌지만 셋업 덕분인지 알 수 없을 때
const arrow = r => `${esc(r.frm)} → <b>${esc(r.to)}</b>`, chg = L => L.map(r => `${esc(r.name)} ${esc(r.frm)}→${esc(r.to)}`).join(", ");
const seg = (id, L, cur, label) => `<div class="seg" data-seg="${id}" role="group" aria-label="${label}">${L.map(([v, n]) => `<button data-v="${v}" aria-pressed="${String(v) === String(cur)}">${n}</button>`).join("")}</div>`;
const fold = (id, name, body, c = "") => `<details class="fold ${c}" data-fold="${esc(id)}"${open.has(id) ? " open" : ""}><summary>${name}</summary>${body}</details>`;
// 셋업 한 줄: 앞 / 뒤(디프는 온 / 오프)
const PAIRS = [["윙", "FW", "RW"], ["디프", "on", "off"], ["서스펜션", "FS", "RS"], ["안티롤바", "FA", "RA"], ["차고", "FRH", "RRH"], ["브레이크", "BB"], ["타이어", "FT", "RT"]];
const val = (s, k) => (S.params.find(p => p.k === k).step < 1 ? (+s[k]).toFixed(1) : s[k]);
const copyBtn = (head, s, race) => `<button class="link" data-copy="${esc([head, ...S.params.map(p => `${p.name} ${val(s, p.k)}${race && val(race, p.k) !== val(s, p.k) ? ` (레이스 ${val(race, p.k)})` : ""}`)].join("\n"))}">셋업 복사</button>`;
const strip = s => `<div class="strip">${PAIRS.map(([n, ...k]) => `<div><span>${n}</span><b>${k.map(x => val(s, x)).join(" / ")}</b></div>`).join("")}</div>`;

let busy = 0;      // 기다리는 요청을 보낸 때
async function tick() {
  if (dead) return;
  busy = Date.now();
  try {
    const n = await get("/api/state?" + q());
    if (dead) return;                                   // 기다리는 사이에 프로그램을 껐다
    if (S && S.build !== n.build) return location.reload();      // 새 버전으로 바뀌었다
    if (going && miss > 2) { going = false; fail = true; }      // 꺼졌다가 같은 버전으로 돌아왔다: 바꾸지 못했다
    S = n; lost(false); head();
    if (S.view && S.view.track !== at) {                // 트랙이 바뀌면 기록도 그 트랙으로
      if (at != null) { F = {track: null, car: ""}; C = {lap: null, ref: null}; zoom = null; }
      at = S.view.track;
    }
    if (tab === "coach") coach(); else if (tab === "settings") live();
    else if (tab === "history" && sub.history === "corners") corners(false); else if (tab === "history" && sub.history === "list" && hist && hist !== histKey()) history(true);
  }
  catch (e) { lost(true); }
  finally { busy = 0; }
}
let miss = 0;
function lost(x) {
  miss = x ? miss + 1 : 0;
  if (miss > 2) { $("#dot").className = "dot off"; $("#sub").textContent = going ? "새 버전으로 바꾸는 중입니다" : "프로그램이 꺼져 있습니다. 다시 실행하세요."; }
}
function head() {
  const v = S.view, r = S.rx, on = r.age != null && r.age < 4, l = S.live;
  $("#dot").className = "dot " + (on ? "on" : r.game ? "warn" : "off");
  $("#title").textContent = v ? v.trackName : "F1 셋업 코치";
  $("#sub").textContent = v ? [v.carName, v.stype, v.off ? (l ? "레이스는 추천에 안 씀" : "신호 없음") : on ? (l && l.num && l.status !== 0 ? `${l.num}랩 주행 중` : "차고") : "신호 없음"].filter(Boolean).join(" · ") : on ? "연결됨" : "게임 신호를 기다리는 중";
  $("#lapbar i").style.width = (l ? l.pct * 100 : 0) + "%";
  for (const b of $("#purpose").children) { b.setAttribute("aria-pressed", b.dataset.v === purpose); if (b.dataset.v === "auto") b.textContent = v ? `자동(${v.auto === "race" ? "레이스" : "퀄리"})` : "자동"; }
  $("#purpose").hidden = !S.prefs.race;
  let h = "";
  if (r.bad) h = `<b>게임의 UDP Format을 2026으로 바꿔 주세요</b><p>지금은 ${esc(r.bad)}입니다. 게임 설정 → Telemetry Settings에 있습니다.</p>`;
  else if (!r.open.length) h = `<b>다른 프로그램이 UDP 포트를 쓰고 있습니다</b><p>${Object.entries(r.blocked).map(([p, n]) => `${esc(p)}번: ${esc(n)}`).join(", ")}. 그 프로그램을 끄거나 설정에서 포트를 바꿔 주세요.</p>`;
  else if (!on && r.game) h = `<b>게임 신호가 오지 않습니다</b><p>게임 설정 → Telemetry Settings: UDP Telemetry On, IP 127.0.0.1, Port ${S.prefs.udp || 20777}, Format 2026. 메뉴나 일시정지 중이면 정상입니다.</p>`;
  notice(h);
}
function notice(h) {                                    // 위쪽 알림: 게임 신호, 자료를 보낸다는 것(확인을 누를 때까지), 새 버전
  const a = $("#alert"), u = S.app, x = S.send;
  if (x && !x.told) h += `<p class="up"><span><b>주행 자료와 셋업 값을 제작자에게 보냅니다</b>추천을 더 정확하게 고치는 데 씁니다. 이름과 게임 계정은 보내지 않습니다.${x.old ? " 1.4.0 전에 달린 랩도 보내지 않습니다." : ""}</span><span class="btns"><button class="btn" data-more="1">자세히</button><button class="btn go" data-seen="1">확인</button></span></p>`;
  if (u.ready || u.newer) h += `<p class="up"><span><b>새 버전 ${esc(u.ready || u.latest)}</b>${news(u.ready || u.latest)}</span><button class="btn go" data-update="1"${going ? " disabled" : ""}>${going ? "바꾸는 중" : "지금 업데이트"}</button></p>${fail ? "<p>업데이트하지 못했습니다. 잠시 뒤 다시 눌러 주세요.</p>" : ""}`;
  a.hidden = !h; if (a.dataset.h !== h) { a.innerHTML = h; a.dataset.h = h; }
}

// ---- 셋업 상태(추천 화면과 기록 카드가 같이 쓴다)
const tiles = L => `<div class="tile">${L.filter(x => x[1] != null && x[1] !== "").map(([n, v]) => `<div><span>${n}</span><b>${v}</b></div>`).join("")}</div>`;
const syms = L => L.length ? L.map(x => { const [w, m] = lv(x.sev); return `<div class="sym"><div class="r"><span>${esc(x.name)}</span><span class="lv">${w}</span></div><div class="meter"><i class="${m}" style="width:${Math.max(6, Math.min(100, x.sev / 1.2 * 100))}%"></i></div>${x.corners.length ? `<small>${x.corners.map(c => "T" + esc(c.n)).join(", ")}</small>` : ""}</div>`; }).join("") : `<p class="hint">큰 문제가 없습니다.</p>`;
const amt = (x, u) => (u === "초" ? x.toFixed(2) : dec(x)) + esc(u);
const result = (L, clean) => `<table><tbody>${L.map(r => `<tr><td>${esc(r.name)}</td><td class="num">${amt(r.a, r.unit)} → ${amt(r.b, r.unit)}</td><td class="dim">${r.good ? "좋아짐" : "나빠짐"}</td></tr>`).join("")}</tbody></table>${clean && L.some(r => r.unit === "°") ? `<p class="hint">미끄러짐은 운전 차이를 뺀 값입니다.</p>` : ""}`;
// 코너마다 셋업 문제인지 운전 문제인지
const turns = L => L.map(n => "T" + esc(n)).join(", ");
const causes = c => {
  const top = c.setup.slice(0, 5), rest = c.setup.slice(5), tb = (L, f) => `<table class="mini"><tbody>${L.map(x => `<tr><td><b>T${esc(x.n)}</b> <span class="dim">${esc(x.cn)}</span></td>${f(x)}</tr>`).join("")}</tbody></table>`;
  return `<div class="cause spots"><div><h3>셋업 문제</h3>${top.length ? tb(top, x => `<td>${esc(x.name)}<small>${freq(x)}</small></td>`) + (rest.length ? `<p class="hint">그 밖에 ${turns(rest.map(x => x.n))}</p>` : "") : `<p class="hint">${c.need ? "랩이 더 필요합니다." : "없음"}</p>`}</div>
    <div><h3>운전 문제</h3>${c.need ? `<p class="hint">이 셋업으로 ${c.need}랩 더 달리면 나옵니다.</p>` : c.drive.length ? tb(c.drive, x => `<td class="num"><b>${x.d.toFixed(2)}초</b></td><td>${x.why.map(w => `<div>${esc(w)}</div>`).join("")}</td>`) + `<p class="hint">내 가장 빠른 통과보다 보통 랩이 잃는 시간입니다.</p>` : `<p class="hint">없음</p>`}${c.gain >= .05 ? `<p class="hint">가장 빠른 통과만 이으면 <b>${clock(c.ideal)}</b> (최고 랩보다 ${c.gain.toFixed(2)}초 빠름)</p>` : ""}</div></div>`;
};
const lapBtn = id => `<button class="link" data-lap="${id}">코너 비교</button>`;

// ---- 트랙 지도. marks: {코너 번호: {k: 표시(s 셋업, d 운전, b 둘 다, 없으면 작은 점), r: 점 크기, t: 읽어 주는 말}}
const shapes = {};
async function shape(t) { if (!shapes[t] || !shapes[t].x) shapes[t] = await get("/api/map?track=" + t).catch(() => ({})); return shapes[t]; }
function trackMap(el, s, marks, cur, pick, label) {
  const W = Math.max(240, el.clientWidth), pad = 28, lo = a => a.reduce((p, q) => Math.min(p, q)), hi = a => a.reduce((p, q) => Math.max(p, q)), x0 = lo(s.x), z0 = lo(s.z), w = hi(s.x) - x0, h = hi(s.z) - z0;
  const k = Math.min((W - 2 * pad) / w, 250 / h), X = v => (W - w * k) / 2 + (v - x0) * k, Y = v => pad + (v - z0) * k, H = Math.round(h * k + 2 * pad), P = s.x.map((v, i) => [X(v), Y(s.z[i])]), n = P.length;
  const C = s.corners.map(c => { const m = marks[c.n] || {}, x = X(c.x), y = Y(c.z), i = P.reduce((b, p, j) => { const d = Math.hypot(p[0] - x, p[1] - y); return d < b[0] ? [d, j] : b; }, [1e9, 0])[1], a = P[(i + n - 5) % n], b = P[(i + 5) % n];
    const q = [x - (a[0] + b[0]) / 2, y - (a[1] + b[1]) / 2], l = Math.hypot(...q); return {n: c.n, m, x, y, r: m.k ? m.r || 7 : 3.5, o: l > .8 ? Math.atan2(q[1], q[0]) : Math.atan2(b[0] - a[0], a[1] - b[1])}; });
  // 이름은 코너 바깥쪽에. 다른 이름이나 점, 트랙과 겹치면 옆으로 돌려 놓고, 자리가 없으면 괜찮은 코너의 이름은 뺀다
  const box = [], hit = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
  for (const c of [...C].sort((a, b) => !a.m.k - !b.m.k)) {
    const tw = 7 * (c.n.length + 1); let best = null;
    [0, .6, -.6, 1.2, -1.2, 1.9, -1.9, 2.5, -2.5, 3.14].forEach((t, j) => [0, 7].forEach(f => {
      const d = c.r + 5 + f, u = Math.cos(c.o + t), v = Math.sin(c.o + t), cx = c.x + u * (d + tw / 2), cy = c.y + v * (d + 6), b = [cx - tw / 2, cy - 6, cx + tw / 2, cy + 6];
      const cost = j + f / 7 + 40 * box.filter(q => hit(b, q)).length + 40 * C.filter(q => q !== c && hit(b, [q.x - q.r, q.y - q.r, q.x + q.r, q.y + q.r])).length + 5 * Math.min(4, P.filter(q => hit(b, [q[0] - 2, q[1] - 2, q[0] + 2, q[1] + 2])).length) + (b[0] < 0 || b[2] > W || b[1] < 0 || b[3] > H ? 80 : 0);
      if (!best || cost < best[0]) best = [cost, cx, cy, b];
    }));
    if (c.m.k || best[0] < 30) { c.l = best; box.push(best[3]); }
  }
  const e = Math.atan2(P[3][1] - P[0][1], P[3][0] - P[0][0]) * 180 / Math.PI;
  const half = (c, a) => `<path class="k${a ? "d" : "s"}" d="M${c.x} ${c.y - c.r}A${c.r} ${c.r} 0 0 ${a} ${c.x} ${c.y + c.r}Z"/>`;
  el.innerHTML = `<svg class="map" viewBox="0 0 ${W} ${H}" role="group" aria-label="${esc(label)}"><path class="road" d="M${P.map(p => p.map(v => v.toFixed(1)).join(" ")).join("L")}Z"/><path class="go" transform="translate(${P[0][0].toFixed(1)} ${P[0][1].toFixed(1)}) rotate(${e.toFixed(1)})" d="M0 -8V8M7 -5L13 0L7 5"/>
    ${C.map(c => `<g class="tc${c.m.k ? "" : " fine"}" data-spot="${esc(c.n)}" tabindex="0" role="button" aria-pressed="${c.n === cur}" aria-label="T${esc(c.n)} ${esc(c.m.t || "")}"><circle class="hit" cx="${c.x}" cy="${c.y}" r="14"/><circle class="ring" cx="${c.x}" cy="${c.y}" r="${c.r + 2}"/>${c.m.k === "b" ? half(c, 0) + half(c, 1) : `<circle class="k${c.m.k || "0"}" cx="${c.x}" cy="${c.y}" r="${c.r}"/>`}${c.l ? `<text x="${c.l[1]}" y="${c.l[2] + 4}" text-anchor="middle">T${esc(c.n)}</text>` : ""}</g>`).join("")}</svg>`;
  const on = g => { for (const x of el.querySelectorAll(".tc")) x.setAttribute("aria-pressed", x === g); pick(g.dataset.spot); };
  for (const g of el.querySelectorAll(".tc")) { g.onclick = () => on(g); g.onkeydown = v => { if (v.key === "Enter" || v.key === " ") { v.preventDefault(); on(g); } }; }
}
// 고른 코너 하나. c: 그 코너의 상태, f: 추천대로 다 바꿨을 때의 예상 변화
let spot = null;
const SLIPS = {us_mid: "앞 밀림", us_in: "진입 때 앞 밀림", rs_in: "진입 때 뒤 흐름", rs_out: "탈출 때 뒤 흐름"};
const freq = x => (x.hit === x.of ? (x.of > 1 ? "매 랩" : "이번 랩") : `${x.of}랩 중 ${x.hit}랩`) + (x.only ? ", 이 셋업에서만" : x.also ? ", 다른 셋업에서도" : "");
const spotBox = (c, f, need, fix, gear) => {
  const own = k => c.setup.some(x => x.f === k);      // 이 코너의 문제가 어떻게 되는지부터 적는다
  const sl = f ? Object.keys(SLIPS).filter(k => Math.abs(f[k]) >= .02).sort((a, b) => own(b) - own(a) || Math.abs(f[b]) - Math.abs(f[a])).slice(0, 2).map(k => `${SLIPS[k]} <b>${sgn(f[k], 2)}°</b>`) : [];
  if (f && Math.abs(f.t) >= .005) sl.unshift(`<b>${sgn(f.t, 2)}초</b>`);
  const li = (k, n, b) => `<div><dt>${k ? `<i class="pt k${k}"></i>` : ""}${n}</dt><dd>${b}</dd></div>`;
  return `<h3>T${esc(c.n)} <span class="dim">${esc(c.cn)}</span></h3><dl>${li("s", "셋업", c.setup.length ? c.setup.map(x => `${esc(x.name)}<small>${freq(x)}</small>`).join("") : "괜찮음")}
    ${li("d", "운전", c.drive ? `보통 <b>${c.drive.d.toFixed(2)}초</b> 잃음<small>${c.drive.why.map(esc).join(", ")}</small>` : c.lose == null ? `<span class="dim">${need ? `${need}랩 더 필요` : "자료 부족"}</span>` : `괜찮음<small>가장 빠른 통과와 ${c.lose.toFixed(2)}초 차이</small>`)}
    ${f ? li("", "추천대로면", sl.length ? sl.join(", ") : "거의 그대로") : ""}${fix ? li("", "이 코너만", fix.name ? `${arrow(Object.assign({}, fix, {frm: `${fix.name} ${fix.frm}`}))}<small>${SLIPS[fix.f]} ${fix.part ? `약 ${-fix.part}% 감소(시속 130km 코너에서 시험한 값)` : `${sgn(fix.d, 2)}°`}, 랩타임 ${sgn(fix.lap, 2)}초${Math.abs(fix.st || 0) >= .005 ? `, 직선 ${sgn(fix.st, 2)}초` : ""}${fix.against ? " (추천과 반대 방향)" : ""}</small>` : `<span class="dim">${SLIPS[fix.f]}: ${fix.slow ? "줄이려면 랩타임을 잃음" : "항목 하나로는 거의 안 줄어듦"}</span>`) : ""}${gear ? li("", "탈출 기어", `지금 <b>${gear}단</b><small>${gear + 1}단으로도 나가 보세요. 덜 헛돌지만 가속은 약해질 수 있습니다</small>`) : ""}</dl>`;
};
async function spots() {
  const v = S.view, c = S.cause, el = $("#map"), s = shapes[v.track] && shapes[v.track].x ? shapes[v.track] : await shape(v.track);
  if (tab !== "coach" || !el || !el.isConnected) return;
  if (!s.x || !c.spots.length) { $("#spots").className = ""; $("#spots").innerHTML = causes(c); return; }      // 지나간 자리가 없는 옛날 랩뿐이면 목록만
  const by = Object.fromEntries(c.spots.map(x => [x.n, x])), fix = Object.fromEntries((S.advice.spots || []).map(x => [x.n, x])), first = (c.setup[0] || c.drive[0] || c.spots[0]).n;
  if (!spot || spot.track !== v.track || !by[spot.n]) spot = {track: v.track, n: first, auto: true}; else if (spot.auto) spot.n = first;
  const marks = Object.fromEntries(c.spots.map(x => [x.n, {k: x.setup.length ? x.drive ? "b" : "s" : x.drive ? "d" : "", t: [x.setup.length && "셋업 문제", x.drive && "운전 문제"].filter(Boolean).join(", ") || "괜찮음"}]));
  const show = n => { $("#spot").innerHTML = spotBox(by[n], fix[n], c.need, (c.cures || {})[n], (c.gears || {})[n]); };
  trackMap(el, s, marks, spot.n, n => { spot = {track: v.track, n}; show(n); }, `${v.trackName} 지도`); show(spot.n);
}

// ---- 추천
const SURE = ["낮음", "보통", "높음"];
// 예상 랩타임. 작아도 늘 적고, 그 가운데 직선에서 얻거나 잃는 것도 함께 적는다
const lapText = (d, st) => `<b>${sgn(d, 2)}초</b>${Math.abs(d) < .005 ? "" : d > 0 ? " 느려짐" : " 빨라짐"}${st != null && Math.abs(st) >= .005 ? ` <span class="dim">(직선 ${sgn(st, 2)}초)</span>` : ""}`;
const wide = sd => sd == null ? "" : ` <span class="dim">(±${sd.toFixed(2)})</span>`;      // 틀릴 수 있는 폭
const sure = r => r.conf == null ? "" : `<p class="sure"><span class="conf c${r.conf}"><i></i><i></i><i></i>확신 ${SURE[r.conf]}</span>${r.lap != null ? `<span>예상 ${lapText(r.lap, r.st)}</span>` : ""}</p>`;
const pickRow = r => `<div class="pick"><div class="top"><div class="nm">${esc(r.name)}<span class="en">${esc(en(r.k))}</span><small>${esc(r.short || r.why)}${(r.at || []).length ? ` (${turns(r.at.slice(0, 4))})` : ""}</small></div><div class="chg"><s>${esc(r.frm)}</s><i>→</i>${esc(r.to)}</div></div>
  ${sure(r)}${r.later ? `<span class="now">레이스 때 쓸 값</span>` : r.now != null ? `<span class="now ${r.done ? "ok" : ""}">${r.done ? `바꿨음${r.now === r.to ? "" : `(지금 ${esc(r.now)})`}` : r.now === r.frm ? "아직" : `지금 ${esc(r.now)}`}</span>` : ""}${fold("why" + r.k + (r.part || ""), "이유", `<p>${esc(r.why)}</p>${r.conf_why ? `<p class="hint">${esc(r.conf_why)}</p>` : ""}<div class="meta">${r.eff.map(e => `<span class="eff">${e.good ? "예상" : "대신"} ${esc(e.name)} <b>${sgn(e.d, 2)}${esc(e.unit)}</b></span>`).join("")}${r.sd != null ? `<span>예상 랩타임의 오차 ±${r.sd.toFixed(2)}초</span>` : ""}<span>근거: ${esc(r.src)}</span>${r.back ? "" : `<button class="link" data-skip="${esc(r.k)}">이 항목은 빼기</button>`}</div>`, "why")}</div>`;
// 파크페르메: 레이스 기준을 먼저, 퀄리 때만 바꿀 값은 따로 보여 준다
const parts = (L, a = {}) => {
  if (!L.some(r => r.part)) return L.map(pickRow).join("");
  const R = L.filter(r => r.part !== "quali"), Q = L.filter(r => r.part === "quali"), t = (x, L) => x && L.length > 1 ? ` <span class="dim">모두 ${lapText(x.d, x.st)}${wide(x.sd)}</span>` : "";
  return `<h3>레이스 기준${t(a.lap, R)}${a.raceBy === "quali" ? ` <span class="dim">(퀄리 주행으로 계산)</span>` : ""}</h3>${R.map(pickRow).join("") || `<p class="hint">바꿀 것이 없습니다.</p>`}`
    + (Q.length ? `<h3>퀄리 때만${t(a.qlap, Q)}</h3>${Q.map(pickRow).join("")}` : "");
};
// 추천대로 바꾼 셋업 전체. 게임의 셋업 화면과 같은 순서다
const TABS = {FW: "에어로", on: "변속기", FS: "서스펜션", BB: "브레이크", FT: "타이어"};
const whole = (a, v) => { const q = a.target, r = a.two && a.raceTarget ? a.raceTarget : null, now = v.setup, cell = (s, k) => `<td class="num">${val(s, k) === val(now, k) ? val(s, k) : `<b class="new">${val(s, k)}</b>`}</td>`;
  return `<table class="whole"><thead><tr><th></th><th>항목</th><th class="num">지금</th>${r ? `<th class="num">레이스</th><th class="num">퀄리</th>` : `<th class="num">추천</th>`}</tr></thead><tbody>${S.params.map(p => `<tr${TABS[p.k] ? ' class="g"' : ""}><td class="dim">${TABS[p.k] || ""}</td><td>${esc(p.name)}</td><td class="num">${val(now, p.k)}</td>${r ? cell(r, p.k) : ""}${cell(q, p.k)}</tr>`).join("")}</tbody></table>
  <p class="meta">${copyBtn(`${v.trackName} · ${v.carName} · ${v.purposeName}`, q, r)}<span>나머지 항목은 그대로 두세요.</span></p>`; };
// 아직 안 달린 셋업의 예상
const ahead = x => {
  if (!x) return "";
  const L = g => x.rows.filter(r => r.good === g).slice(0, 3).map(r => `${esc(r.name)} <b>${sgn(r.d, 2)}${esc(r.unit)}</b>`).join(", ");
  const R = [["좋아짐", L(true)], ["나빠짐", L(false)], ["랩타임", `${lapText(x.lap.d, x.lap.st)}${wide(x.lap.sd)}`]].filter(r => r[1]);
  return `<h3>달리기 전 예상 <span class="dim">셋업 ${x.ref} 기준</span></h3><table class="mini soon"><tbody>${R.map(r => `<tr><td class="dim">${r[0]}</td><td>${r[1]}</td></tr>`).join("")}</tbody></table>`;
};
const big = (t, h = "") => `<p class="big">${t}</p>${h ? `<p class="hint">${h}</p>` : ""}`;

function coach() {
  const key = [S.ver, S.view && S.view.skey, purpose, S.view && S.view.live, S.view && S.view.purpose, S.view && S.view.off, S.view && S.view.track, S.advice && S.advice.note, S.advice && S.advice.left].join();
  if (key === drawn) return; drawn = key;
  if (!S.view) {
    main.innerHTML = `<section class="card"><h2>시작하기</h2><ol class="how"><li>게임 설정 → Telemetry Settings → <b>UDP Telemetry On, UDP Send Rate 60Hz</b></li><li>쓰던 셋업으로 <b>2~3랩</b> 달리기</li><li>여기 나온 대로 바꾸고 다시 달리기</li></ol></section>`; return;
  }
  const a = S.advice, v = S.view, P = a.plan, R = a.verdict, need = v.purpose === "quali" ? "2~3랩" : "3~4랩", fe = new Set(a.feels || []);
  let c;
  if (a.state === "plan") c = P.alt ? big(`'${esc(P.alt)}' 방향으로 다 바꿨습니다`, `${need} 달리면 결과가 나옵니다.`) + ahead(a.ahead) : P.rows.length ? `<p class="hint">${P.done === P.need ? `다 바꿨습니다. ${need} 달리면 결과가 나옵니다.` : `${P.need}개 중 ${P.done}개 바꿈`}</p>${parts(P.rows, a)}${[["다른 방향에서 고른 변경", P.side], ["추천에 없던 변경", P.other]].map(([t, L]) => L.length ? `<p class="note">${t}: ${L.map(r => `${esc(r.name)} ${esc(r.frm)}→${esc(r.now)}`).join(", ")}</p>` : "").join("")}${ahead(a.ahead)}` : big(`${need} 달려 주세요`, "바꾼 셋업의 결과를 비교합니다.");
  else if (!v.setup) c = big("차고에 들어가면 시작합니다");
  else if (a.state === "wait") c = big(`이 셋업으로 ${need} 달려 주세요`) + ahead(a.ahead) + (P ? `<h3>지난 추천 <span class="dim">${when(P.ts)}</span></h3><table class="mini"><tbody>${P.rows.map(r => `<tr><td>${esc(r.name)}${r.part === "quali" ? ` <span class="dim">퀄리 때만</span>` : ""}</td><td class="num">${arrow(r)}</td><td class="dim">${r.later ? "레이스 때" : `지금 ${esc(r.now)}`}</td></tr>`).join("")}</tbody></table>` : "");
  else if (a.state === "calc") c = a.left ? big("지난 랩을 다시 계산하고 있습니다", `${a.left}랩 남았습니다. 끝나면 추천이 나옵니다.`) : big("방금 달린 랩을 계산하고 있습니다", "몇 초면 끝납니다.");
  else if (a.state === "good") c = big("좋은 셋업으로 기억했습니다");
  else if (a.hold) c = big("셋업은 그대로 두세요", "셋업 문제로 보이는 코너가 없습니다. 아래의 운전 문제부터 고쳐 보세요.");
  else if (a.state === "ok") c = big("바꿀 것이 없습니다", fe.size ? "계산으로는 더 나아지는 변경이 없습니다." : (a.note || []).some(n => n.includes("레이스 때 못 고칩니다")) ? "레이스 때 바꿀 수 있는 항목으로는 더 나아지지 않습니다." : S.cause && S.cause.setup && S.cause.setup.length ? "아래 셋업 문제는 고쳐도 효과가 작거나, 랩타임을 잃거나, 다른 곳이 나빠집니다. 불편하면 느낌을 골라 주세요." : "불편한 곳이 있으면 느낌을 골라 주세요.");
  else c = `<p class="hint">${a.state === "revert" ? "방금 변경이 더 나빴습니다. 되돌리고" : "이렇게 바꾸고"} ${need} 달려 주세요.${!a.two && a.lap && a.picks.length > 1 ? ` 모두 바꾸면 예상 ${lapText(a.lap.d, a.lap.st)}${wide(a.lap.sd)}` : ""}</p>${parts(a.picks, a)}`;
  if (a.top && a.top.rows.length) c += `<p class="note">이 차로 이 트랙에서 낸 ${esc(a.top.purpose)} 최고 <b>${clock(a.top.best)}</b>: 셋업 ${a.top.num} (${when(a.top.ts)}). ${a.top.rows.length > 6 ? `지금 셋업과 ${a.top.rows.length}개 항목이 다릅니다.` : `지금과 다른 것: ${chg(a.top.rows)}`}</p>`;
  if (a.target) c += fold("all", "전체 셋업 보기", whole(P && P.alt ? {target: v.setup} : a, v));      // 다른 방향으로 다 바꿨으면 그 셋업이다
  if (v.off && a.state === "wait") c = "";
  if ((a.raceBack || []).length && a.state !== "calc") c += `<p class="note">레이스 때 되돌릴 값: ${a.raceBack.map(r => `${esc(r.name)} ${esc(r.frm)}→${esc(r.to)}`).join(", ")}</p>`;
  if (v.off) c = `<p class="note off">레이스는 추천에 쓰지 않습니다.${S.run ? " 아래는 마지막 퀄리의 추천입니다." : ""}</p>` + c;
  if (v.fresh) c = `<p class="note off">처음 타는 트랙입니다.</p>` + c;
  const res = R ? `<p class="res"><span class="badge ${R.state}">${word(R)}${R.dlap != null ? ` ${sgn(R.dlap)}초` : ""}</span><span class="dim">셋업 ${R.ref}에서 ${R.changes.length > 3 ? `${R.changes.length}개 항목을 바꿈` : chg(R.changes)}</span></p>` : "";
  // 앞 셋업이 한 랩뿐이거나 결과가 확실하지 않으면, 앞 셋업도 다시 달려 보라고 한 줄로 알린다
  const few = R && !R.apart && R.n[1] > 1 && R.n[0] < 2, again = R && R.n[1] > 1 && !R.met && (few || word(R) === "확실하지 않음") && ["go", "ok"].includes(a.state);
  const like = R && R.on ? "같은 조건으로 " : "";
  const tip = again ? [`셋업 ${R.ref}도 ${like}다시 ${need} 달리면 비교가 더 정확해집니다${few ? "(지금 1랩)" : ""}.`] : few ? [`${like ? "같은 조건으로 달린 " : ""}셋업 ${R.ref}의 랩이 1개라 비교가 덜 정확합니다.`] : [];
  const nm = Object.fromEntries(S.params.map(p => [p.k, p.name]));
  const skips = (a.skips || []).length ? `<p class="meta"><span>뺀 항목</span>${a.skips.map(k => `<button class="link" data-skip="${esc(k)}">${esc(nm[k])} 다시 넣기</button>`).join("")}</p>` : "";
  const feel = !v.setup ? "" : `<section class="card"><h2>타 보니 어땠나요?</h2><p class="hint">고른 것을 먼저 고칩니다.</p>
    ${S.feels.map(g => `<div class="fg" role="group" aria-label="${esc(g.name)}"><span>${esc(g.name)}</span><div class="feel">${g.items.map(x => `<button data-feel="${x.k}" aria-pressed="${fe.has(x.k)}">${esc(x.name)}</button>`).join("")}</div></div>`).join("")}
    ${S.run || fe.has("good") ? `<div class="fg"><span>전체</span><div class="feel"><button data-feel="good" aria-pressed="${fe.has("good")}">이 셋업 좋음</button></div></div>` : ""}</section>`;
  const run = S.run, sy = (S.symptoms || []).filter(x => x.sev > 0), box = (h, b) => `<section class="card"><h2>${h}</h2>${b}</section>`;
  const more = (run ? box("셋업 상태", tiles([["최고 랩", clock(run.best)], ["최고 속도", run.vmax && Math.round(run.vmax)], ["제동 300→200", run.brk && run.brk.toFixed(0) + "m"], ["랩당 마모 앞/뒤", run.wearR && `${run.wearF.toFixed(1)} / ${run.wearR.toFixed(1)}%`]]) + syms(sy)) : "")
    + ((S.laps || []).length ? box("달린 랩", `<table><tbody>${S.laps.map(l => `<tr${l.clean ? "" : ' class="dim"'}><td class="num">${clock(l.ms / 1000)}</td><td class="num">${l.clean && l.d != null ? (l.d ? sgn(l.d) : "최고") : ""}</td><td>${esc(l.why || l.tyre)}</td><td>${lapBtn(l.id)}</td></tr>`).join("")}</tbody></table>`) : "")
    + ((S.alts || []).length ? box("다른 방향", `<table><tbody>${S.alts.map(x => `<tr><td><b>${esc(x.name)}</b></td><td>${chg(x.picks.filter(r => r.part !== "quali"))}${x.lap != null ? ` <span class="dim">예상</span> ${lapText(x.lap, x.st)}` : ""}</td></tr>`).join("")}</tbody></table>`) : "")
    + (R && R.rows.some(r => r.a != null) ? box("지난 변경의 결과", result(R.rows.filter(r => r.a != null), R.clean)) : "");
  const foc = document.activeElement && document.activeElement.dataset && document.activeElement.dataset.feel;
  main.innerHTML = `<div class="stack"><div class="cols"><div class="stack"><section class="card hero"><h2>${esc(v.purposeName)} 추천${v.num ? ` <span class="dim">셋업 ${esc(v.num)}</span>` : ""}</h2>${res}${c}${[...tip, ...(a.note || [])].map(n => `<p class="note">${esc(n)}</p>`).join("")}${skips}</section>${S.cause ? box("코너별 상태", `<p class="hint">거의 매 랩 나오면 셋업, 셋업이 같은데 랩마다 다르면 운전 문제로 봅니다.</p><div id="spots"><div class="spots2"><div><div id="map"></div><p class="legend"><span><i class="pt ks"></i>셋업 문제</span><span><i class="pt kd"></i>운전 문제</span><span><i class="pt k0"></i>괜찮음</span></p></div><div id="spot"></div></div>${S.cause.gain >= .05 ? `<p class="hint">가장 빠른 통과만 이으면 <b>${clock(S.cause.ideal)}</b> (최고 랩보다 ${S.cause.gain.toFixed(2)}초 빠름)</p>` : ""}${fold("causes", "목록으로 보기", causes(S.cause))}</div>`) : ""}</div>${feel}</div>${more ? fold("more", "자세히 보기", `<div class="cols even">${more}</div>`, "wide") : ""}</div>`;
  if (foc) { const b = main.querySelector(`[data-feel="${foc}"]`); if (b) b.focus({preventScroll: true}); }
  if (S.cause) spots();
}

// ---- 기록: 셋업 기록 / 코너 비교
const bar = () => `<div class="bar">${seg("history", [["list", "셋업 기록"], ["corners", "코너 비교"]], sub.history, "기록 종류")}</div>`;
const histKey = () => [S.total, S.view && S.view.track, S.ver].join(), recId = r => r.track + r.car + r.purpose + r.skey, dropText = id => drop === id ? "한 번 더 누르면 뺍니다" : "이 기록 빼기";
let drop = "";                                                // 빼려고 한 번 누른 기록. 목록을 다시 그려도 남는다
async function history(auto) {
  const v = S && S.view, cur = v ? v.track : null, t = F.track ?? cur;
  const d = await get("/api/history" + (t == null ? "" : "?track=" + t));
  if (tab !== "history" || sub.history !== "list") return;
  hist = histKey();
  if (!d.maps.length) { main.innerHTML = `${bar()}<section class="card">${big("아직 기록이 없습니다", "퀄리나 연습에서 한 랩을 달리면 저장됩니다.")}</section>`; return; }
  const maps = cur == null || d.maps.some(m => m.track === cur) ? d.maps : [{track: cur, trackName: v.trackName, laps: 0}, ...d.maps];
  const m = maps.find(m => m.track === t) || maps[0];
  const cars = [...new Map(d.rows.map(r => [r.car, r.carName]))], rows = d.rows.filter(r => !F.car || r.car === F.car);
  const top = (l, i) => l.sec ? (l.top[i] ? `<b>${(l.sec[i] / 1000).toFixed(3)}</b>` : (l.sec[i] / 1000).toFixed(3)) : "-";
  const tcs = new Set(d.rows.flatMap(r => r.laps.map(l => l.tc)).filter(x => x != null)).size > 1;       // 트랙션 컨트롤을 바꿔 가며 달렸을 때만 적는다
  const lapRow = l => `<tr${l.clean ? "" : ' class="dim"'}><td class="num"><b>${clock(l.ms / 1000)}</b></td><td class="num">${l.d == null ? "" : l.d || !l.clean ? sgn(l.d) : "최고"}</td>${[0, 1, 2].map(i => `<td class="num">${top(l, i)}</td>`).join("")}<td class="num">${l.vmax ? Math.round(l.vmax) : "-"}</td><td>${esc(l.tyre)}${tcs && l.tc != null ? ` <span class="dim">${TC[l.tc]}</span>` : ""}</td><td>${when(l.ts)}</td><td>${esc(l.why)}</td><td>${lapBtn(l.id)}</td></tr>`;
  const card = r => { const x = r.verdict, id = recId(r), all = open.has("all" + id), L = all ? r.laps : r.laps.slice(0, 5), m = r.m;
    return `<article class="card rec"><header><b class="t">${clock(r.best)}</b><b>셋업 ${r.num}</b><span>${when(r.ts)}</span><span>${esc(r.carName)}${r.purpose === "race" ? " · 레이스" : ""}</span>${x ? `<span class="badge ${x.state}">${word(x)}${x.dlap != null ? ` ${sgn(x.dlap)}초` : ""}</span>` : `<span class="dim">${r.n ? "첫 셋업" : "깨끗한 랩 없음"}</span>`}</header>
    <h3>셋업 ${copyBtn(`${r.trackName} · ${r.carName} · ${r.purpose === "race" ? "레이스" : "퀄리"} ${clock(r.best)}`, r.setup)}</h3>${strip(r.setup)}
    <h3>추천 변경점${r.old && r.picks.length ? ` <span class="dim">이전 버전의 추천</span>` : ""}</h3>${r.picks.length ? `<table class="mini"><tbody>${r.picks.map(p => `<tr><td>${esc(p.name)}${p.part === "quali" ? ` <span class="dim">퀄리 때만</span>` : ""}</td><td class="num">${arrow(p)}</td><td class="dim">${esc(p.short)}</td><td>${p.done ? `<span class="now ok">적용함</span>` : ""}</td></tr>`).join("")}</tbody></table>` : `<p class="hint">없음</p>`}
    <h3>달린 랩</h3><div class="scroll"><table class="laps"><thead><tr><th class="num">랩타임</th><th class="num">차이</th><th class="num">구간 1</th><th class="num">구간 2</th><th class="num">구간 3</th><th class="num">최고 속도</th><th>타이어</th><th>언제</th><th>비고</th><th></th></tr></thead><tbody>${L.map(lapRow).join("")}</tbody></table></div>
    ${r.laps.length > 5 ? `<button class="link" data-all="${esc(id)}">${all ? "최근 5랩만 보기" : `${r.laps.length}랩 모두 보기`}</button>` : ""}
    ${fold("rec" + id, "자세히 보기", `<div class="cols even"><section><h3>셋업 상태</h3>${r.sym ? tiles([["최고 속도", m.vmax && Math.round(m.vmax)], ["제동 300→200", m.brk && m.brk.toFixed(0) + "m"], ["랩당 마모 앞/뒤", m.wearR && `${m.wearF.toFixed(1)} / ${m.wearR.toFixed(1)}%`]]) + syms(r.sym) : `<p class="hint">깨끗한 랩이 없어 계산하지 못했습니다.</p>`}${r.feels.length ? `<p class="hint">고른 느낌: ${r.feels.map(esc).join(", ")}</p>` : ""}</section>
      ${x ? `<section><h3>셋업 ${x.ref}에서 바꾼 것</h3><table><tbody>${x.changes.map(c => `<tr><td>${esc(c.name)}</td><td class="num">${arrow(c)}</td></tr>`).join("")}</tbody></table><h3>바꾼 결과</h3>${x.rows.length ? result(x.rows, x.clean) : `<p class="hint">${x.apart ? `${esc(x.apart)} 달라 비교하지 않았습니다.` : "랩타임 말고는 뚜렷한 차이가 없습니다."}</p>`}${x.on ? `<p class="hint">같은 조건(${esc(x.on)})으로 달린 랩끼리 비교했습니다.</p>` : ""}${Math.min(...x.n) < 2 && !x.apart ? `<p class="hint">한 랩만 달린 쪽이 있어 덜 정확합니다.</p>` : ""}</section>` : ""}</div>${r.cause ? causes(r.cause) : ""}
      <button class="link" data-hide="${rows.indexOf(r)}">${dropText(id)}</button>`)}</article>`; };
  const armed = () => auto && drop ? [...main.querySelectorAll("[data-hide]")].find(x => x.textContent === dropText(drop)) : null, b0 = armed(), y0 = b0 ? b0.getBoundingClientRect().top : -1;
  main.innerHTML = `${bar()}<div class="stack"><div class="maps">${maps.map(x => `<button data-map="${x.track}" aria-pressed="${x.track === m.track}"><b>${esc(x.trackName)}</b><span>${x.best ? clock(x.best / 1000) : "기록 없음"}</span></button>`).join("")}</div>
    ${cars.length > 1 ? `<div>${seg("car", [["", "모든 차"], ...cars.map(([k, n]) => [esc(k), esc(n)])], F.car, "차")}</div>` : ""}
    ${rows.length ? `<p class="hint">셋업은 앞 / 뒤 순서입니다. 디프는 온 / 오프. 굵은 구간 기록은 이 트랙에서 같은 차, 같은 용도(퀄리·레이스)로 낸 최고입니다. 셋업끼리의 차이는 셋업을 바꾸기 앞뒤로 세 랩까지의 평균끼리(레이스는 가운데 랩끼리) 견준 것입니다.</p>${rows.map(card).join("")}` : `<section class="card">${big("이 트랙은 아직 기록이 없습니다")}</section>`}</div>`;
  const b1 = armed(); if (b1 && y0 > 0 && y0 < innerHeight) scrollBy(0, b1.getBoundingClientRect().top - y0);      // 빼려고 한 번 누른 버튼은 목록이 저절로 다시 그려져도 보던 자리에 둔다
  main.querySelectorAll("[data-map]").forEach(b => b.onclick = async () => { F = {track: +b.dataset.map, car: ""}; C = {lap: null, ref: null}; zoom = null; await history(); const x = main.querySelector(`[data-map="${F.track}"]`); if (x) x.focus({preventScroll: true}); });
  main.querySelectorAll("[data-all]").forEach(b => b.onclick = async () => { const k = "all" + b.dataset.all; open.has(k) ? open.delete(k) : open.add(k); await history(); const x = [...main.querySelectorAll("[data-all]")].find(y => y.dataset.all === b.dataset.all); if (x) x.focus({preventScroll: true}); });
  main.querySelectorAll("[data-hide]").forEach(b => b.onclick = async () => { const r = rows[b.dataset.hide], id = recId(r); if (drop === id) { drop = ""; await post({do: "hide", track: r.track, car: r.car, purpose: r.purpose, skey: r.skey}); history(); } else { drop = id; main.querySelectorAll("[data-hide]").forEach(x => x.textContent = dropText(recId(rows[x.dataset.hide]))); } });
}
const CELLS = [["in", "진입 뒤"], ["us", "진입 앞"], ["mid", "중간 앞"], ["out", "탈출 뒤"]];
async function corners(force) {
  const key = "c" + [S && S.ver, S && S.view && S.view.track, purpose, C.lap, C.ref, F.track].join();
  if (!force && key === drawn) return; drawn = key;
  const my = ++turn, u = new URLSearchParams(purpose === "auto" ? {} : {purpose});
  for (const [k, v] of [["lap", C.lap], ["ref", C.ref], ["track", F.track]]) if (v != null) u.set(k, v);
  const d = await get("/api/corners?" + u), now = () => my === turn && tab === "history" && sub.history === "corners";
  if (!now()) return;
  if (!d.rows) { LC = null; main.innerHTML = `${bar()}<section class="card">${big("아직 랩이 없습니다", "한 랩을 달리면 여기서 비교합니다.")}</section>`; return; }
  const {a, b} = d, unlike = b ? [a.tyre !== b.tyre && "타이어", a.tc !== b.tc && "트랙션 컨트롤"].filter(Boolean) : [], other = unlike.join("와 "), cars = new Set(d.sets.map(x => x.car)).size > 1, races = new Set(d.sets.map(x => x.purpose)).size > 1;
  const opts = (cur, not) => d.sets.map(g => { const L = g.laps.filter(l => l.id !== not); return L.length ? `<optgroup label="${esc(["셋업 " + g.n, cars && g.car, races && g.purpose].filter(Boolean).join(" · "))}">${L.map(l => `<option value="${l.id}"${l.id === cur ? " selected" : ""}>${clock(l.ms / 1000)} · ${when(l.ts)}${l.why ? ` · ${esc(l.why)}` : ""}</option>`).join("")}</optgroup>` : ""; }).join("");
  const line = (n, l, c) => `<tr><td><i class="key" style="border-color:var(${c})"></i>${n}</td><td class="num"><b>${clock(l.ms / 1000)}</b></td>${[0, 1, 2].map(i => `<td class="num">${l.sec ? (l.sec[i] / 1000).toFixed(3) : "-"}</td>`).join("")}<td class="num">${l.vmax ? Math.round(l.vmax) : "-"}</td><td>셋업 ${l.n}${cars ? ` · ${esc(l.car)}` : ""}${races ? ` · ${esc(l.purpose)}` : ""}</td><td>${esc(l.tyre)}${unlike.includes("트랙션 컨트롤") ? dim(TC[l.tc]) : ""}</td><td class="num">${l.wearR != null ? `${l.wearF.toFixed(1)} / ${l.wearR.toFixed(1)}%` : "-"}</td><td class="dim">${esc(l.why)}</td></tr>`;
  const gap = b && `<tr><td>차이</td><td class="num"><b>${sgn((a.ms - b.ms) / 1000)}</b></td>${[0, 1, 2].map(i => `<td class="num">${a.sec && b.sec ? sgn((a.sec[i] - b.sec[i]) / 1000) : "-"}</td>`).join("")}<td class="num">${a.vmax && b.vmax ? sgn(a.vmax - b.vmax, 0) : "-"}</td><td></td><td></td><td></td><td></td></tr>`;
  const big3 = z => d.rows.filter(r => r.dt * z >= .02).sort((x, y) => (y.dt - x.dt) * z).slice(0, 3);
  const three = (t, L) => `<div><h3>${t}</h3>${L.length ? `<table class="mini"><tbody>${L.map(r => `<tr><td><button class="link" data-corner="${esc(r.n)}">T${esc(r.n)}</button></td><td class="num"><b>${sgn(r.dt)}</b></td><td>${r.why.length ? r.why.map(esc).join(", ") : `<span class="dim">한 가지로 꼽기 어려움</span>`}</td></tr>`).join("")}</tbody></table>` : `<p class="hint">없음</p>`}</div>`;
  const max = Math.max(.05, ...d.rows.map(r => Math.abs(r.dt || 0)));
  const dbar = v => `<span class="db" aria-hidden="true"><i class="${v > 0 ? "sl" : "fa"}" style="width:${Math.abs(v) / max * 50}%"></i></span>`;
  const dim = t => t ? ` <span class="dim">${t}</span>` : "", far = (v, more, less) => v ? dim(`${Math.abs(v)}m ${v > 0 ? more : less}`) : "", kmh = v => v ? dim(`(${sgn(v, 0)})`) : "";
  const cell = x => x ? `<span class="st ${x.s >= .8 ? "b" : x.s > 0 ? "a" : ""}">${lv(x.s)[0]}</span> <span class="dim">${dec(x.v)}°${x.d ? ` (${sgn(x.d, 1)})` : ""}</span>` : `<span class="dim">-</span>`;
  main.innerHTML = `${bar()}<div class="stack">
  <section class="card"><h2>${esc(d.trackName)}</h2><div class="filters two"><label><span><i class="key" style="border-color:var(--s1)"></i>볼 랩</span><select id="la"><option value="">마지막 랩 (자동)</option>${opts(d.lap)}</select></label>
    <label><span><i class="key" style="border-color:var(--s2)"></i>비교할 랩</span><select id="lb"><option value="">${b ? esc(d.ref ? "내 최고 랩" : d.how) : "없음"} (자동)</option>${opts(d.ref, a.id)}</select></label></div>
    <div class="scroll"><table class="pair"><thead><tr><th></th><th class="num">랩타임</th><th class="num">구간 1</th><th class="num">구간 2</th><th class="num">구간 3</th><th class="num">최고 속도</th><th>셋업</th><th>타이어</th><th class="num">마모 앞/뒤</th><th></th></tr></thead><tbody>${line("볼 랩", a, "--s1")}${b ? line("비교할 랩", b, "--s2") + gap : ""}</tbody></table></div>
    ${b ? `<div class="cols even spots"><div id="cbox"><div id="cmap"></div><p class="legend"><span><i class="pt kd"></i>빨랐던 코너</span><span><i class="pt ks"></i>느렸던 코너</span></p></div><div>${three("느렸던 코너", big3(1))}${three("빨랐던 코너", big3(-1))}</div></div>` : `<p class="hint">이 트랙에 다른 랩이 있으면 비교합니다.</p>`}</section>
  <section class="card" id="graph"><h2>그래프</h2><div class="turns" data-seg="zoom" role="group" aria-label="볼 코너"><button data-v="">전체</button>${d.rows.map(r => `<button data-v="${esc(r.n)}">T${esc(r.n)}</button>`).join("")}</div><div id="ch"><p class="hint">불러오는 중</p></div></section>
  <section class="card"><h2>코너별 차이</h2><div class="scroll"><table class="cor"><thead><tr><th>코너</th><th class="num">시간</th><th></th><th>브레이크 시작</th><th>최저 속도</th><th>탈출 속도</th><th>풀스로틀</th></tr></thead><tbody>${d.rows.map(r => `<tr><td><button class="link" data-corner="${esc(r.n)}">T${esc(r.n)}</button> <span class="dim">${esc(r.cn)}</span></td><td class="num">${r.dt == null ? "-" : sgn(r.dt)}</td><td>${r.dt == null ? "" : dbar(r.dt)}</td><td>${r.brake ? `${r.brake}m 앞${far(r.dbrake, "일찍", "늦게")}${b && !r.brake2 ? dim("비교할 랩은 안 밟음") : ""}` : `안 밟음${b && r.brake2 ? dim(`비교할 랩은 ${r.brake2}m 앞`) : ""}`}</td><td>${r.vmin}${kmh(r.dv)}</td><td>${r.vex}${kmh(r.dvex)}</td><td>${r.thr > 0 ? `${r.thr}m 뒤` : "바로"}${far(r.dthr, "늦게", "빨리")}</td></tr>`).join("")}</tbody></table></div><p class="hint">${b ? "막대가 파란색이면 볼 랩이, 주황색이면 비교할 랩이 빨랐습니다. " : ""}거리는 코너 정점 기준이고, 5~10m는 오차입니다.</p></section>
  <section class="card"><h2>코너별 미끄러짐</h2><div class="scroll"><table class="cor"><thead><tr><th>코너</th>${CELLS.map(c => `<th>${c[1]}</th>`).join("")}</tr></thead><tbody>${d.rows.map(r => `<tr><td>T${esc(r.n)} <span class="dim">${esc(r.cn)}</span></td>${CELLS.map(c => `<td>${cell(r.sev[c[0]])}</td>`).join("")}</tr>`).join("")}</tbody></table></div><p class="hint">뒤는 뒤가 흐른 정도, 앞은 앞이 밀린 정도입니다.${b ? " 괄호는 비교할 랩과의 차이." : ""}</p></section>
  ${b ? `<section class="card"><h2>셋업 차이</h2>${d.diff.length ? `<table class="mini"><thead><tr><th>항목</th><th>볼 랩</th><th>비교할 랩</th></tr></thead><tbody>${d.diff.map(x => `<tr><td>${esc(x.name)}</td><td><b>${esc(x.a)}</b></td><td>${esc(x.b)}</td></tr>`).join("")}</tbody></table>${other ? `<p class="hint">${other}도 다릅니다.</p>` : ""}` : `<p class="hint">${other ? `같은 셋업이지만 ${other}${other === "타이어" ? "가" : "이"} 다릅니다.` : "같은 셋업이라 시간 차이는 대부분 운전에서 났습니다."}</p>`}</section>` : ""}</div>`;
  const pickLap = (id, k) => $("#" + id).onchange = async e => { C[k] = e.target.value ? +e.target.value : null; if (k === "lap" && C.ref === C.lap) C.ref = null; await corners(true); const x = $("#" + id); if (x) x.focus({preventScroll: true}); };
  pickLap("la", "lap"); pickLap("lb", "ref");
  const view = n => { zoom = n; chart(); $("#graph").scrollIntoView({block: "start"}); };
  main.querySelectorAll("[data-corner]").forEach(x => x.onclick = () => view(x.dataset.corner));
  const [s, ...T] = await Promise.all([b ? shape(d.track) : {}, ...[a, b].map(l => l ? get("/api/trace?id=" + l.id) : null)]);
  if (!now()) return;
  // 볼 랩이 빨랐던 코너는 파란 점, 느렸던 코너는 주황 점. 차이가 클수록 크다
  if (s.x) trackMap($("#cmap"), s, Object.fromEntries(d.rows.map(r => [r.n, Math.abs(r.dt || 0) >= .02 ? {k: r.dt > 0 ? "s" : "d", r: 4 + 6 * Math.sqrt(Math.abs(r.dt) / max), t: `${sgn(r.dt)}초`} : {t: "비슷함"}])), null, view, `${d.trackName} 코너별 시간 차이 지도`);
  else if ($("#cbox")) $("#cbox").remove();
  LC = {a: ends(T[0], a.ms), b: ends(T[1], b && b.ms), rows: d.rows}; chart();
}
// 랩 끝의 몇 칸은 신호가 없어 시간이 멈춰 있다. 확정된 랩타임까지 고르게 잇는다
function ends(t, ms) {
  if (!t || !t.v) return null;
  const n = t.t.length - 1; let i = n - 1;
  while (i > n - 40 && t.t[i + 1] - t.t[i] < t.step / Math.max(20, t.v[i]) * 3600 * .8) i--;
  for (let k = i + 1; k <= n; k++) t.t[k] = t.t[i] + (ms - t.t[i]) * (k - i) / (n - i);
  return t;
}
function chart() {
  const el = $("#ch"); if (!el || !LC) return;
  $("#tip").hidden = true;
  const {a, b, rows} = LC, one = zoom && rows.find(r => r.n === zoom);
  for (const x of el.previousElementSibling.children) x.setAttribute("aria-pressed", x.dataset.v === (one ? one.n : ""));
  if (!a) { el.innerHTML = `<p class="hint">오래된 랩이라 그래프 자료가 없습니다. 표는 볼 수 있습니다.</p>`; return; }
  const st = a.step, n = Math.min(a.v.length, b ? b.v.length : 1e9);
  const i0 = one ? Math.max(0, Math.round(Math.max(one.a - 100, one.p - 250) / st)) : 0, i1 = one ? Math.min(n - 1, Math.round(Math.min(one.b, one.p + 250) / st)) : n - 1;
  const W = Math.max(340, el.clientWidth), L = 48, R = 12, x = i => L + (W - L - R) * (i - i0) / (i1 - i0), cut = v => v.slice(i0, i1 + 1);
  const path = (v, f) => cut(v).map((q, i) => (i ? "L" : "M") + x(i + i0).toFixed(1) + " " + f(q).toFixed(1)).join("");
  const dl = b && a.t.slice(0, n).map((t, i) => (t - b.t[i] - (a.t[i0] - b.t[i0])) / 1000);
  // 위에서부터 칸 하나에 한 가지씩: 속도, (코너를 고르면) 스로틀·브레이크, 시간 차이
  const vs = [...cut(a.v), ...(b ? cut(b.v) : [])], g = one && Math.max(...vs) - Math.min(...vs) < 130 ? 25 : 50, lo = one ? Math.floor(Math.min(...vs) / g) * g : 50, hi = Math.ceil(Math.max(...vs) / g) * g, m = dl && Math.max(one ? .05 : .1, ...cut(dl).map(Math.abs));
  const P = [{n: "속도 km/h", h: one ? 190 : 220, lo, hi, t: Array.from({length: (hi - lo) / g + 1}, (_, i) => lo + i * g), k: "v"}];
  if (one) P.push({n: "스로틀 %", h: 64, lo: 0, hi: 1, t: [0, 1], f: v => v * 100, k: "th"}, {n: "브레이크 %", h: 64, lo: 0, hi: 1, t: [0, 1], f: v => v * 100, k: "br"});
  if (dl) P.push({n: "시간 차이 초 (위로 갈수록 볼 랩이 느림)", h: 80, lo: -m, hi: m, t: [-m, 0, m], f: v => v ? sgn(v, 2) : "0", d: dl});
  let s = "", Y = 18;
  const y0 = Y;
  for (const p of P) {
    const top = Y + 18, y = v => top + p.h * (1 - (v - p.lo) / (p.hi - p.lo));
    s += `<text class="pn" x="${L}" y="${Y + 11}">${p.n}</text>` + p.t.map(v => `<line class="gl${p.d && !v ? " zero" : ""}" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text x="${L - 7}" y="${y(v) + 4}" text-anchor="end">${p.f ? p.f(v) : v}</text>`).join("");
    p.s = p.d ? `<path class="ln" d="${path(p.d, y)}" style="stroke:var(--soft)"/>` : (b ? `<path class="ln" d="${path(b[p.k], y)}" style="stroke:var(--s2)"/>` : "") + `<path class="ln" d="${path(a[p.k], y)}" style="stroke:var(--s1)"/>`;
    Y = top + p.h + 14;
  }
  let last = -99, c = "";
  for (const r of rows) { const px = x(r.p / st); if (px < L || px > W - R) continue; c += `<line class="gl" x1="${px}" x2="${px}" y1="${y0}" y2="${Y - 14}"/>`; if (px - last > 24) { c += `<text x="${px}" y="12" text-anchor="middle">T${esc(r.n)}</text>`; last = px; } }
  el.innerHTML = `<div class="legend"><span><i class="key" style="border-color:var(--s1)"></i>볼 랩</span>${b ? `<span><i class="key" style="border-color:var(--s2)"></i>비교할 랩</span>` : ""}</div><svg class="ch" viewBox="0 0 ${W} ${Y}" role="img" aria-label="${one ? `T${esc(one.n)} 부근의 속도, 스로틀, 브레이크` : "거리별 속도"} 그래프. 숫자는 아래 표에 있습니다.">${c}${s}${P.map(p => p.s).join("")}<line id="xh" class="gl" style="stroke:var(--soft)" y1="${y0}" y2="${Y - 14}" visibility="hidden"/></svg>`;
  const svg = el.lastChild, tip = $("#tip"), xh = $("#xh");
  svg.onpointermove = e => {
    const r = svg.getBoundingClientRect(), i = Math.max(i0, Math.min(i1, i0 + Math.round(((e.clientX - r.left) * W / r.width - L) / (W - L - R) * (i1 - i0))));
    xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.setAttribute("visibility", "visible");
    const near = rows.reduce((p, q) => Math.abs(q.p - i * st) < Math.abs(p.p - i * st) ? q : p, rows[0]);
    const row = (nm, k, f) => `<tr><td>${nm}</td><td class="num">${f(a[k][i])}</td>${b ? `<td class="num">${f(b[k][i])}</td>` : ""}</tr>`, pc = v => Math.round(v * 100) + "%";
    tip.innerHTML = `<b>T${esc(near.n)} 부근, ${i * st}m</b><table><thead><tr><th></th><th class="num"><i class="key" style="border-color:var(--s1)"></i>볼 랩</th>${b ? `<th class="num"><i class="key" style="border-color:var(--s2)"></i>비교</th>` : ""}</tr></thead><tbody>${row("속도", "v", Math.round)}${row("스로틀", "th", pc)}${row("브레이크", "br", pc)}${row("뒤 미끄럼", "sr", v => v.toFixed(1) + "°")}</tbody></table>${dl ? `시간 차이 ${sgn(dl[i])}초` : ""}`;
    tip.hidden = false; const w = tip.offsetWidth; tip.style.left = Math.max(8, Math.min(innerWidth - w - 8, e.clientX + 14)) + "px"; tip.style.top = Math.max(8, e.clientY - tip.offsetHeight - 12) + "px";
  };
  svg.onpointerleave = () => { tip.hidden = true; xh.setAttribute("visibility", "hidden"); };
}

// ---- 내 스타일: 이퀄 / 논이퀄 따로
const leanLine = s => { const x = s && s.quali, m = x ? [[x, "퀄리"], [s.race, "레이스"]].filter(q => !q[0].auto && (q[0] === x || S.prefs.race || S.prefs.method === "parc")).map(q => q[1]) : []; return !x ? "" : `<p class="hint">내 주행으로 본 추천 저울: <b>${x.mine < 0 ? `안정 쪽 ${(-x.mine).toFixed(1)}` : x.mine > 0 ? `속도 쪽 ${x.mine.toFixed(1)}` : "가운데"}</b>${x.why.length ? ` (${x.why.join(", ")})` : x.laps < 20 ? " (랩이 쌓이면 맞춰집니다)" : ""}${m.length ? ` · ${m.length > 1 ? "지금은" : m[0] + "는"} 설정에서 직접 정한 값을 씁니다` : ""}</p>`; };
async function style() {
  const d = await get("/api/style" + (kind ? "?kind=" + kind : ""));
  if (tab !== "style") return;
  kind = d.eq ? "eq" : "ne";
  const top = `<div class="bar">${seg("kind", [["eq", `이퀄 ${d.count.eq}랩`], ["ne", `논이퀄 ${d.count.ne}랩`]], kind, "차 종류")}${seg("style", [["me", "스타일"], ["learned", "배운 것"]], sub.style, "보기")}</div>`;
  if (sub.style === "learned") return learned(top, d.eq);
  if (!d.head) { main.innerHTML = `${top}<section class="card">${big("아직 자료가 없습니다", `${d.eq ? "이퀄" : "논이퀄"}로 2~3랩 달리면 나옵니다.`)}</section>`; return; }
  const max = Math.max(.05, ...d.loss.map(x => x.d));
  main.innerHTML = `${top}<div class="stack"><section class="card hero"><h2>내 운전 스타일</h2><p class="big">${esc(d.head)}</p><p class="hint">${d.tracks}개 트랙, ${d.laps}랩 기준${d.laps < 10 ? ". 10랩은 넘어야 정확합니다." : ""}</p>${leanLine(d.scale)}
    ${d.axes.map(x => `<div class="axis${x.p == null ? " none" : ""}"><b>${esc(x.name)}</b><span>${esc(x.lo)}</span><div class="line">${x.p == null ? "" : `<i style="left:${x.p * 100}%"></i>`}</div><span>${esc(x.hi)}</span><small>${x.p == null ? "랩이 더 필요함" : esc(x.v)}</small></div>`).join("")}</section>
    <div class="cols even">${d.tips.length ? `<section class="card"><h2>셋업 팁</h2><ul class="tips">${d.tips.map(t => `<li>${esc(t)}</li>`).join("")}</ul></section>` : ""}
    ${d.loss.length ? `<section class="card"><h2>랩마다 차이 나는 곳</h2><p class="hint">내 가장 빠른 통과보다 코너마다 잃는 시간</p>${d.loss.map(x => `<div class="sym"><div class="r"><span>${esc(x.name)} 코너</span><span class="lv">${x.d.toFixed(2)}초</span></div><div class="meter"><i class="mb" style="width:${Math.max(4, x.d / max * 100)}%"></i></div></div>`).join("")}${d.spots.filter(s => s.corners.length).map(s => `<p class="hint">${esc(s.trackName)}: ${s.corners.map(c => `T${esc(c.n)}`).join(", ")}</p>`).join("")}</section>` : ""}
    ${d.feels.length ? `<section class="card"><h2>자주 고른 문제</h2><table><tbody>${d.feels.map(f => `<tr><td>${esc(f.name)}</td><td class="num">${f.n}번</td></tr>`).join("")}</tbody></table></section>` : ""}</div>
    ${d.setup ? `<section class="card"><h2>내가 빨랐던 셋업의 평균</h2>${strip(d.setup)}</section>` : ""}</div>`;
}
const GOOD = {out_slow: ["저속 탈출 안정", "저속 탈출 불안"], out_mid: ["중속 탈출 안정", "중속 탈출 불안"], out_fast: ["고속 안정", "고속 불안"], in_rear: ["진입 안정", "진입 불안"], in_us: ["진입 앞 잘 돎", "진입 앞 밀림"],
  mid_us_slow: ["저속 앞 잘 돎", "저속 앞 밀림"], mid_us_mid: ["중속 앞 잘 돎", "중속 앞 밀림"], mid_us_fast: ["고속 앞 잘 돎", "고속 앞 밀림"], brk: ["제동 짧아짐", "제동 길어짐"], top: ["최고 속도 오름", "최고 속도 내림"], lap: ["랩타임 빨라짐", "랩타임 느려짐"]};
async function learned(top, eq) {
  const kind = k => (String(k).slice(0, 2) === "EQ") === eq, cur = S.view && kind(S.view.car) ? S.view.car : null, d0 = F.lc && kind(F.lc) ? F.lc : cur || (eq ? "EQ" : null);
  let d = await get("/api/learned" + (d0 ? "?car=" + d0 : ""));
  const cars = d.cars.filter(([k]) => kind(k));
  if (!cars.some(([k]) => k === d.car) && (cars.length || !eq)) { if (!cars.length) { if (tab === "style") main.innerHTML = `${top}<section class="card">${big("아직 배운 것이 없습니다", "논이퀄로 달리면 차마다 따로 배웁니다.")}</section>`; return; } d = await get("/api/learned?car=" + cars[0][0]); }
  if (tab !== "style" || sub.style !== "learned") return;
  const span = m => m === "lap" ? .25 : d.lev[m] ? d.lev[m].bad - d.lev[m].ok : 5;
  const eff = (r, g) => Object.entries(r.eff).filter(([m, x]) => (g ? x.v < 0 : x.v > 0) && (Math.abs(x.v) / (x.sd || 1) >= .8 || x.moved >= .25)).sort((a, b) => Math.abs(b[1].v) / span(b[0]) - Math.abs(a[1].v) / span(a[0])).slice(0, 2).map(([m]) => GOOD[m][g ? 0 : 1]).join(", ") || `<span class="dim">-</span>`;
  main.innerHTML = `${top}<div class="stack">${cars.length > 1 ? `<div>${seg("lc", cars.map(([k, n]) => [esc(k), esc(n.replace("논이퀄 ", ""))]), d.car, "차")}</div>` : ""}<section class="card"><h2>${esc(d.carName)}: 한 칸 올리면</h2><p class="hint">${d.calc ? `${esc(d.calc)}에서 달린 내 랩으로 계산했습니다. 바꿔 본 결과 ${d.obs}번으로 다듬었습니다.${d.check[0] >= 8 ? ` 셋업을 바꿔 크게 달라진 수치 ${d.check[0]}개 가운데 ${d.check[1]}개는 계산한 방향과 같았습니다.` : ""}` : `셋업 비교 ${d.obs}번으로 배웠습니다.`} ${eq ? "논이퀄" : "이퀄"} 기록은 섞지 않습니다.</p>
    <div class="scroll"><table class="learn"><thead><tr><th>항목</th><th>좋아짐</th><th>나빠짐</th><th>근거</th></tr></thead><tbody>${d.rows.map(r => `<tr><td><b>${esc(r.name)}</b> <span class="dim">+${esc(r.step)}</span></td><td>${eff(r, true)}</td><td>${eff(r, false)}</td><td>${r.flat ? `<span class="dim">재 보니 차이 작음</span>` : r.calc ? `<span class="now ok">내 랩 계산</span>` : Object.values(r.eff).some(x => x.moved >= .25) ? `<span class="now ok">직접 배움</span>` : `<span class="dim">기본값</span>`}</td></tr>`).join("")}</tbody></table></div></section></div>`;
}

// ---- 보내는 자료. 보내는 것, 쓰는 곳, 받는 사람, 보관하는 동안이 달라지면 이 글과 README를 고치고 coach/version.py의 NOTICE를 올린다. 그러면 위쪽 알림이 다시 나온다
const DATA = () => `<dl class="terms">${[["보내는 것", "1.4.0부터 달린 랩의 주행 자료와 셋업 값(돈을 주고 산 셋업도 포함), 받은 추천, 고른 느낌과 설정"], ["안 보내는 것", "이름, 게임 계정, 같이 달린 사람, PC의 다른 파일, 1.4.0 전에 달린 랩"],
  ["쓰는 곳", "추천 계산을 고치고 확인하는 데 씁니다. 셋업 값은 다른 사람에게 보여 주거나 주지 않습니다. 모두 합친 숫자(몇 명이 달렸고 추천이 얼마나 맞았는지)만 공개할 수 있습니다."],
  ["받는 사람", "제작자(GitHub ESKim1118). 싱가포르에 있는 서버(미국 회사 Railway)에 모으고, 제작자의 PC에 받아 분석합니다."],
  ["보관", "최대 3년. 설정에서 언제든 모두 지울 수 있습니다. 프로그램 폴더마다 따로 지워야 하고, 폴더를 먼저 지우면 지울 수 없습니다."]].map(([n, b]) => `<div><dt>${n}</dt><dd>${b}</dd></div>`).join("")}</dl>
  <ul class="tips">${["랩마다 트랙과 코너 위치, 세션 종류, 차, 몇 번째 랩인지, 랩타임, 달린 때, 타이어, 연료, 배터리, 차 손상, 날씨, 게임 설정, 게임과 프로그램의 버전, 5m마다의 위치·속도·조작·미끄러짐·차에 걸린 힘·차고·타이어 온도를 보냅니다. 레이스와 실수한 랩도 보내고, 끝내지 않은 랩은 트랙, 차, 셋업, 달린 때와 거리를 보냅니다.",
  "추천에는 계산에 쓴 보정 배율도 함께 적습니다(이 PC에 저장된 랩 전체로 맞춘 값입니다). 추천에서 뺀 항목과 기록에서 뺀 랩도 표시해서 보냅니다. 기록에서 빼도 이미 보낸 랩은 서버에 남습니다.", "암호화해서 자동으로 보냅니다. 달리는 동안에는 보내지 않고, 인터넷이 안 되면 나중에 보냅니다. 보내기만 끄는 설정은 없습니다.",
  "PC는 무작위 번호로만 구분하고, 누구인지 알아내려고 하지 않습니다. IP 주소는 자료에 넣지 않습니다. 다만 Railway의 접속 기록에는 남고, 제작자도 최근 7일치를 볼 수 있습니다.",
  "지우면 서버에서는 바로 없어지고(지웠다는 표시만 남음), 제작자 PC의 사본은 다음에 자료를 받을 때 지웁니다. 이미 고친 추천 계산은 되돌리지 않습니다.",
  `문의는 <a href="https://github.com/${esc(S.app.repo)}/issues" target="_blank" rel="noopener noreferrer">GitHub</a>에 남겨 주세요(누구나 볼 수 있습니다).`].map(x => `<li>${x}</li>`).join("")}</ul>`;
const WIPE = "보낸 자료 지우기";
async function wipe(e) {
  if (e.detail > 1) return;                             // 두 번 연달아 누른 것은 물어본 글을 읽지 못한 것이다
  const b = e.target;
  if (!b.dataset.sure) { b.dataset.sure = 1; b.textContent = "한 번 더 누르면 지웁니다"; return; }
  b.disabled = true; delete b.dataset.sure; b.textContent = WIPE;
  const o = await post({do: "wipe"}).catch(() => ({}));
  unwiped = !o.ok; await tick(); live();
}
async function quit() {
  await post({do: "quit"}).catch(() => 0); dead = true; $("#alert").hidden = true;
  main.innerHTML = `<section class="card">${big("프로그램을 껐습니다", S.send && S.send.drop ? "보낸 자료를 아직 지우지 못했습니다. 인터넷이 될 때 다시 켜 두면 지웁니다. 그 전에는 프로그램 폴더를 지우지 마세요." : "이 창은 닫아도 됩니다.")}</section>`; $("#dot").className = "dot off"; $("#sub").textContent = "꺼짐";
}

// ---- 설정
const row = (n, c, h = "") => `<div class="set row"><div><b>${n}</b>${h ? `<p class="hint">${h}</p>` : ""}</div>${c}</div>`;
const news = v => S.app.repo ? ` <a href="https://github.com/${esc(S.app.repo)}/releases/tag/v${esc(v)}" target="_blank" rel="noopener noreferrer">바뀐 점</a>` : "";
function live() {
  const put = (el, h) => { if (el && el.dataset.h !== h) { el.innerHTML = h; el.dataset.h = h; } }, r = S.rx, u = S.app;
  put($("#sig"), r.age != null && r.age < 4 ? `<span class="badge good">받는 중 (${r.port}번)</span>` : r.open.length ? `신호 없음 (${r.open.join(", ")}번 대기)` : "포트를 열지 못함");
  const t = !u.can ? "" : u.busy ? (u.busy === "받기" ? "받는 중" : "확인 중") : u.latest || "아직 모름";
  put($("#latest"), `<b>${esc(t)}</b>${u.latest && !u.busy ? ` <span class="dim">${u.newer ? "새 버전" : "최신입니다"}</span>${u.newer ? news(u.latest) : ""}` : ""}`);
  put($("#upmsg"), u.error ? (/^(PermissionError|OSError)/.test(u.error) ? "새 버전을 저장하지 못했습니다. 디스크 공간과 프로그램 폴더에 쓸 수 있는지 확인해 주세요." : /^ValueError/.test(u.error) ? "받은 새 버전 파일이 올바르지 않습니다. 잠시 뒤 다시 눌러 주세요." : "GitHub에 연결하지 못했습니다. 잠시 뒤 다시 눌러 주세요.") : u.checked ? `마지막 확인 ${when(u.checked)}` : "");
  const x = S.send; if (x) {
    put($("#sent"), `<b>${x.sent}랩</b>`);
    put($("#sentmsg"), x.drop ? "" : x.error ? esc(x.error) : x.left ? `아직 안 보낸 랩 ${x.left}개. 게임을 멈추거나 끄면 보냅니다.` : "");
    put($("#wipemsg"), x.drop ? (x.error ? "<b>아직 지우지 못했습니다.</b> 서버에 연결되는 대로 지웁니다. 그때까지 프로그램을 켜 두고, 프로그램 폴더를 지우지 마세요." : "서버에서 지우는 중입니다.")
      : x.wiped ? "보낸 자료를 서버에서 모두 지웠습니다." : unwiped ? "지우지 못했습니다. 프로그램이 켜져 있는지 확인하고 다시 눌러 주세요." : "이 PC의 기록은 그대로 남습니다. 지운 뒤에 달린 랩은 계속 보냅니다.");
    const w = $("#wipe"); if (w) w.disabled = x.drop;
  }
  const b = $("#upgo"); if (b) { b.disabled = going || !(u.newer || u.ready); b.classList.toggle("go", !b.disabled); }
}
function settings() {
  const p = S.prefs, u = S.app;
  // 추천 저울: 자동이면 이 PC에서 달린 사람의 주행으로 정한 자리. 직접 옮기면 그 값을 쓴다
  const rng = (k, n) => { const q = k.slice(5), x = (S.scale || {})[q] || {auto: true, v: 0, give: 0, why: [], laps: 0};
    const how = x.auto ? `자동: 내 주행에 맞춤${x.why.length ? ` (${x.why.join(", ")})` : x.laps < 20 ? " (랩이 쌓이면 맞춰집니다)" : ""}. ` : "직접 정함. ";
    return `<div class="set row slide"><div><b>${n}</b></div><div class="rng"><span>안정</span><input type="range" min="-1" max="1" step="0.1" value="${x.v}" data-pref="${k}" aria-label="${n}"><span>속도</span><div class="seg"><button data-auto="${q}" aria-pressed="${x.auto}" aria-label="${n} 자동">자동</button></div></div><p class="hint wide">${how}${x.give >= .005 ? `느려지는 변경은 권하지 않고, 뒤가 많이 불안하거나 고른 느낌을 고칠 때만 랩타임을 조금 내줍니다. 추천을 여러 번 따라도 모두 합쳐 ${x.give.toFixed(2)}초까지입니다${x.give < .09 ? "('더 안정적으로' 방향은 0.09초까지)" : ""}.` : "느려지는 변경은 권하지 않습니다."}${q === "quali" && p.method === "parc" ? " 파크페르메에서는 '퀄리 때만' 쓰는 값에만 씁니다." : ""}</p></div>`; };
  main.innerHTML = `<div class="cols even"><section class="card"><h2>업데이트</h2>${u.can ? `${row("자동 업데이트", seg("auto", [["1", "켬"], ["0", "끔"]], u.auto ? "1" : "0", "자동 업데이트"), "끄면 새 버전을 알려만 줍니다.")}
    ${row("현재 버전", `<span><b>${esc(u.version)}</b>${news(u.version)}</span>`)}${row("최신 버전", `<span id="latest"></span>`)}
    <div class="set"><div class="btns"><button class="btn" id="upchk">업데이트 확인</button><button class="btn" id="upgo">지금 업데이트</button></div><p class="hint" id="upmsg" role="status"></p></div>` : row("현재 버전", `<b>${esc(u.version)}</b>`)}</section>
  <section class="card"><h2>추천</h2>${row("추천에 쓸 주행", seg("race", [["0", "퀄리만"], ["1", "레이스도"]], p.race ? "1" : "0", "추천에 쓸 주행"), S.send ? "퀄리만 골라도 레이스 자료는 보냅니다." : "")}
    ${row("셋업 방식", seg("method", [["split", "퀄리·레이스 따로"], ["parc", "파크페르메"]], p.method, "셋업 방식"))}
    ${row("한 번에 바꿀 개수", seg("count", [[1, "1개"], [2, "2개"], [3, "3개"]], p.count, "한 번에 바꿀 개수"), "1개면 무엇 때문에 달라졌는지 알기 쉽고, 2~3개면 여러 항목을 나눠 고칩니다.")}
    ${rng("bias_quali", "퀄리 성향")}${p.race || p.method === "parc" ? rng("bias_race", "레이스 성향") : ""}</section>
  <section class="card"><h2>게임 신호</h2>${row("상태", `<span id="sig"></span>`)}
    <form class="set" id="udp"><label for="port"><b>UDP 포트</b></label><div class="port"><input id="port" type="text" inputmode="numeric" maxlength="5" autocomplete="off" placeholder="자동" value="${p.udp || ""}" aria-describedby="porthint portmsg"><button class="btn">저장</button><button class="btn" type="button" id="auto"${p.udp ? "" : " disabled"}>자동으로</button></div><p id="portmsg" class="msg" role="status"></p>
    <p class="hint" id="porthint">게임의 UDP Port와 같은 번호. SimHub와 같이 쓰면 SimHub가 넘겨주는 포트.</p></form></section>
  <section class="card"><h2>기록 파일</h2><p class="hint">이 PC에 저장합니다. ${S.total}랩.</p><p><code>${esc(S.dir)}</code></p><div class="set"><button class="btn" id="quit">프로그램 끄기</button></div></section>
  ${S.send ? `<section class="card" id="data"><h2>보내는 자료</h2><p class="hint">주행 자료와 셋업 값을 제작자에게 자동으로 보냅니다. 추천을 고치는 데 씁니다.</p>${row("보낸 랩", `<span id="sent"></span>`)}<p class="hint" id="sentmsg" role="status"></p>${fold("data", "무엇을 보내나요?", DATA())}
    <div class="set"><button class="btn" id="wipe">${WIPE}</button><p class="hint" id="wipemsg" role="status"></p></div></section>` : ""}</div>`;
  const again = async k => { drawn = ""; await tick(); settings(); const i = main.querySelector(k); if (i) i.focus({preventScroll: true}); };
  main.querySelectorAll("[data-pref]").forEach(i => i.onchange = () => post({do: "pref", k: i.dataset.pref, v: +i.value}).then(() => again(`[data-pref="${i.dataset.pref}"]`)));
  main.querySelectorAll("[data-auto]").forEach(b => b.onclick = () => post({do: "pref", k: "auto_" + b.dataset.auto, v: b.getAttribute("aria-pressed") !== "true"}).then(() => again(`[data-auto="${b.dataset.auto}"]`)));
  live();
  if ($("#upchk")) $("#upchk").onclick = async e => { e.target.disabled = true; $("#upmsg").textContent = "확인 중"; await post({do: "check"}); e.target.disabled = false; $("#upmsg").dataset.h = ""; tick(); };
  if ($("#upgo")) $("#upgo").onclick = update;
  const save = async v => {
    const m = $("#portmsg"); m.classList.remove("err");
    if (v !== 0 && !(Number.isInteger(v) && v >= 1024 && v <= 65535)) { m.classList.add("err"); m.textContent = "1024부터 65535 사이의 숫자를 넣어 주세요."; return; }
    const o = await post({do: "pref", k: "udp", v}); if (!o.ok) { m.classList.add("err"); m.textContent = "저장하지 못했습니다."; return; }
    $("#port").value = v || ""; $("#auto").disabled = !v; m.textContent = v ? `${v}번 포트로 받습니다.` : "자동으로 받습니다.";
  };
  $("#udp").onsubmit = e => { e.preventDefault(); const t = $("#port").value.trim(); save(t === "" ? 0 : /^\d+$/.test(t) ? +t : NaN); };
  $("#auto").onclick = () => save(0);
  $("#quit").onclick = quit;
  if ($("#wipe")) $("#wipe").onclick = wipe;
}
async function update() {
  if (going || miss > 2) return;
  going = true; fail = false; head(); live();
  const o = await post({do: "update"}).catch(() => ({ok: true}));
  if (!o.ok) { going = false; fail = true; head(); live(); const m = $("#upmsg"); if (m) m.textContent = "업데이트하지 못했습니다. 잠시 뒤 다시 눌러 주세요."; }
}

function go(t) {
  if (dead) return;
  tab = t; drawn = drop = ""; $("#tip").hidden = true;
  for (const b of $("#tabs").children) t === b.dataset.t ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current");
  if (!S) return;
  return ({coach, history: () => sub.history === "list" ? history() : corners(true), style, settings})[t]();
}
const PREF = {race: v => v === "1", method: v => v, count: v => +v};
async function pick(id, v) {
  if (id === "history") { const y = back; sub.history = v; back = 0; await go(tab); if (v === "list" && y) scrollTo(0, y); }      // 코너 비교를 보고 돌아오면 보던 카드로
  else if (id === "style") { sub.style = v; go(tab); }
  else if (id === "zoom") { zoom = v || null; chart(); return; }
  else if (id === "kind") { kind = v; await style(); }
  else if (id === "car") { F.car = v; await history(); }
  else if (id === "lc") { F.lc = v; await style(); }
  else if (id === "auto") { await post({do: "auto", v: v === "1"}); await tick(); settings(); }
  else { if (id === "race") purpose = "auto"; await post({do: "pref", k: id, v: PREF[id](v)}); drawn = ""; await tick(); settings(); }
  const b = main.querySelector(`[data-seg="${id}"] [data-v="${v}"]`); if (b) b.focus({preventScroll: true});
}
$("#tabs").onclick = e => { if (e.target.dataset.t) go(e.target.dataset.t); };
$("#purpose").onclick = e => { if (e.target.dataset.v) { purpose = e.target.dataset.v; drawn = ""; tick(); } };
$("#alert").addEventListener("click", async e => {
  const d = e.target.dataset;
  if (d.update) update();
  if (d.more) { open.add("data"); await go("settings"); $("#data summary").focus({preventScroll: true}); $("#data").scrollIntoView(); }
  if (d.seen) { await post({do: "seen"}).catch(() => 0); tick(); }
});
main.addEventListener("click", async e => {
  const f = e.target.dataset.feel, k = e.target.dataset.skip, s = e.target.closest("[data-seg]");
  if (s && e.target.dataset.v != null) return pick(s.dataset.seg, e.target.dataset.v);
  if (f) { await post({do: "feel", what: f, purpose: S.view.purpose}); tick(); }
  if (k) { await post({do: "skip", k}); tick(); }
  if (e.target.dataset.copy) { const b = e.target; await navigator.clipboard.writeText(b.dataset.copy).then(() => { b.textContent = "복사했습니다"; }, () => { b.textContent = "복사하지 못했습니다"; }); setTimeout(() => { b.textContent = "셋업 복사"; }, 1600); }
  if (e.target.dataset.lap) { if (tab === "coach") F = {track: null, car: ""}; back = tab === "history" ? scrollY : 0; C = {lap: +e.target.dataset.lap, ref: null}; zoom = null; sub.history = "corners"; go("history"); scrollTo(0, 0); main.focus({preventScroll: true}); }
});
main.addEventListener("toggle", e => { const i = e.target.dataset.fold; if (i) e.target.open ? open.add(i) : open.delete(i); }, true);
addEventListener("resize", () => { if (tab === "history" && sub.history === "corners") chart(); });
tick().then(() => go("coach")); setInterval(() => { if (!busy || Date.now() - busy > 15000) tick(); }, 1000);      // 랩이 많고 PC가 느리면 답이 1초 넘게 걸린다. 요청이 쌓이지 않게 기다린다
