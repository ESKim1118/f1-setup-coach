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
const AFTER = [];      // 추천 화면을 그린 뒤에 부르는 것들(1.5에서 더한 카드). 저마다 제 자리(#s-…)를 채운다
const fold = (id, name, body, c = "") => `<details class="fold ${c}" data-fold="${esc(id)}"${open.has(id) ? " open" : ""}><summary>${name}</summary>${body}</details>`;
// 셋업 한 줄: 앞 / 뒤(디프는 온 / 오프)
const PAIRS = [["윙", "FW", "RW"], ["디프", "on", "off"], ["서스펜션", "FS", "RS"], ["안티롤바", "FA", "RA"], ["차고", "FRH", "RRH"], ["브레이크", "BB"], ["타이어", "FT", "RT"]];
const val = (s, k) => (S.params.find(p => p.k === k).step < 1 ? (+s[k]).toFixed(1) : s[k]);
const copyBtn = (head, s, race) => `<button class="link" data-copy="${esc([head, ...S.params.map(p => `${p.name} ${val(s, p.k)}${race && val(race, p.k) !== val(s, p.k) ? ` (레이스 ${val(race, p.k)})` : ""}`)].join("\n"))}">셋업 복사</button>`;
const strip = (s, ch = [] /* 파랗게 표시할 항목 */) => `<div class="strip">${PAIRS.map(([n, ...k]) => `<div${k.some(x => ch.includes(x)) ? ' class="chg"' : ""}><span>${n}</span><b>${k.map(x => ch.includes(x) ? `<em>${val(s, x)}</em>` : val(s, x)).join(" / ")}</b></div>`).join("")}</div>`;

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
    if (tab === "coach") coach(); else if (tab === "drill") drill(false); else if (tab === "settings") live();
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
  $("#sub").textContent = v ? [v.carName, v.stype, v.off ? (l ? `${v.long ? "레이스 연료" : "레이스"}는 추천에 안 씀` : "신호 없음") : on ? (l && l.num && l.status !== 0 ? `${l.num}랩 주행 중` : "차고") : "신호 없음"].filter(Boolean).join(" · ") : on ? "연결됨" : "게임 신호를 기다리는 중";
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
const lapsOf = c => `${c.by ? c.by + " " : ""}${c.need}랩`;      // 다른 용도의 랩으로 계산한 화면이면 어느 랩을 세는지도
const causes = c => {
  const top = c.setup.slice(0, 5), rest = c.setup.slice(5), tb = (L, f) => `<table class="mini"><tbody>${L.map(x => `<tr><td><b>T${esc(x.n)}</b> <span class="dim">${esc(x.cn)}</span></td>${f(x)}</tr>`).join("")}</tbody></table>`;
  return `<div class="cause spots"><div><h3>셋업 문제</h3>${top.length ? tb(top, x => `<td>${esc(x.name)}<small>${freq(x)}</small></td>`) + (rest.length ? `<p class="hint">그 밖에 ${turns(rest.map(x => x.n))}</p>` : "") : `<p class="hint">${c.need ? "랩이 더 필요합니다." : "없음"}</p>`}</div>
    <div><h3>운전 문제</h3>${c.need ? `<p class="hint">이 셋업으로 ${lapsOf(c)} 더 달리면 나옵니다.</p>` : c.drive.length ? tb(c.drive, x => `<td class="num"><b>${x.d.toFixed(2)}초</b></td><td>${x.why.map(w => `<div>${esc(w)}</div>`).join("")}</td>`) + `<p class="hint">이 셋업의 가장 빠른 통과보다 보통 랩이 잃는 시간입니다.</p>` : `<p class="hint">없음</p>`}${c.gain >= .05 ? `<p class="hint">이 셋업의 가장 빠른 통과만 이으면 <b>${clock(c.ideal)}</b> (이 셋업 최고보다 ${c.gain.toFixed(2)}초 빠름)</p>` : ""}</div></div>`;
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
  return `<h3>T${esc(c.n)} <span class="dim">${esc(c.cn)}</span></h3><dl>${li("s", "셋업", c.setup.length ? c.setup.map(x => `${esc(x.name)}<small>${freq(x)}</small>`).join("") : need ? `<span class="dim">${lapsOf(S.cause)} 더 필요</span>` : "괜찮음")}
    ${li("d", "운전", c.drive ? `이 셋업에서는 보통 <b>${c.drive.d.toFixed(2)}초</b> 잃음<small>${c.drive.why.map(esc).join(", ")}</small>` : c.lose == null ? need && S.drill && S.drill.lose[c.n] != null ? `모든 셋업의 랩으로 보면 보통 <b>${S.drill.lose[c.n].toFixed(2)}초</b> 잃음<small>코칭 탭에 자세히</small>` : `<span class="dim">${need ? `${lapsOf(S.cause)} 더 필요` : "자료 부족"}</span>` : `괜찮음<small>가장 빠른 통과와 ${c.lose.toFixed(2)}초 차이</small>`)}
    ${f ? li("", "추천대로면", sl.length ? sl.join(", ") : "거의 그대로") : ""}${fix ? li("", "이 코너만", fix.name ? `${arrow(Object.assign({}, fix, {frm: `${fix.name} ${fix.frm}`}))}<small>${SLIPS[fix.f]} ${fix.part ? `약 ${-fix.part}% 감소(시속 130km 코너에서 시험한 값)` : `${sgn(fix.d, 2)}°`}, 랩타임 ${sgn(fix.lap, 2)}초${Math.abs(fix.st || 0) >= .005 ? `, 직선 ${sgn(fix.st, 2)}초` : ""}${fix.against ? " (추천과 반대 방향)" : ""}</small>` : `<span class="dim">${SLIPS[fix.f]}: ${fix.slow ? "줄이려면 랩타임을 잃음" : "항목 하나로는 거의 안 줄어듦"}</span>`) : ""}${gear ? li("", "탈출 기어", `지금 <b>${gear}단</b><small>${gear + 1}단으로도 나가 보세요. 덜 헛돌지만 가속은 약해질 수 있습니다</small>`) : ""}</dl>`;
};
async function spots() {
  const v = S.view, c = S.cause, el = $("#map"), s = shapes[v.track] && shapes[v.track].x ? shapes[v.track] : await shape(v.track);
  if (tab !== "coach" || !el || !el.isConnected) return;
  if (!s.x || !c.spots.length) { $("#spots").className = ""; $("#spots").innerHTML = causes(c); return; }      // 지나간 자리가 없는 옛날 랩뿐이면 목록만
  const by = Object.fromEntries(c.spots.map(x => [x.n, x])), fix = Object.fromEntries((S.advice.spots || []).map(x => [x.n, x])), first = (c.setup[0] || c.drive[0] || c.spots[0]).n;
  if (!spot || spot.track !== v.track || !by[spot.n]) spot = {track: v.track, n: first, auto: true}; else if (spot.auto) spot.n = first;
  const marks = Object.fromEntries(c.spots.map(x => [x.n, {k: x.setup.length ? x.drive ? "b" : "s" : x.drive ? "d" : "", t: [x.setup.length && "셋업 문제", x.drive && "운전 문제"].filter(Boolean).join(", ") || (c.need ? "랩이 더 필요" : "괜찮음")}]));
  const show = n => { $("#spot").innerHTML = spotBox(by[n], fix[n], c.need, (c.cures || {})[n], (c.gears || {})[n]) + lineLink(n); };
  trackMap(el, s, marks, spot.n, n => { spot = {track: v.track, n}; show(n); }, `${v.trackName} 지도`); show(spot.n);
}

// ---- 추천
const SURE = ["낮음", "보통", "높음"];
// 예상 랩타임. 작아도 늘 적고, 그 가운데 직선에서 얻거나 잃는 것도 함께 적는다
const lapText = (d, st) => `<b>${sgn(d, 2)}초</b>${Math.abs(d) < .005 ? "" : d > 0 ? " 느려짐" : " 빨라짐"}${st != null && Math.abs(st) >= .005 ? ` <span class="dim">(직선 ${sgn(st, 2)}초)</span>` : ""}`;
const wide = sd => sd == null ? "" : ` <span class="dim">(±${sd.toFixed(2)})</span>`;      // 틀릴 수 있는 폭
const sure = r => r.conf == null ? "" : `<p class="sure"><span class="conf c${r.conf}"><i></i><i></i><i></i>확신 ${SURE[r.conf]}</span>${r.lap != null ? `<span>예상 ${lapText(r.lap, r.st)}</span>` : ""}</p>`;
const pickRow = r => `<div class="pick"><div class="top"><div class="nm">${esc(r.name)}<span class="en">${esc(en(r.k))}</span><small>${esc(r.short || r.why)}${(r.at || []).length ? ` (${turns(r.at.slice(0, 4))})` : ""}</small></div><div class="chg"><s>${esc(r.frm)}</s><i>→</i>${esc(r.to)}</div></div>
  ${fxGrid(r)}${sure(r)}${r.later ? `<span class="now">레이스 때 쓸 값</span>` : r.now != null ? `<span class="now ${r.done ? "ok" : ""}">${r.done ? `바꿨음${r.now === r.to ? "" : `(지금 ${esc(r.now)})`}` : r.now === r.frm ? "아직" : `지금 ${esc(r.now)}`}</span>` : ""}${fold("why" + r.k + (r.part || ""), "이유", `<p>${esc(r.why)}</p>${fxText(r)}${r.conf_why ? `<p class="hint">${esc(r.conf_why)}</p>` : ""}<div class="meta">${r.eff.map(e => `<span class="eff">${e.good ? "예상" : "대신"} ${esc(e.name)} <b>${sgn(e.d, 2)}${esc(e.unit)}</b></span>`).join("")}${r.sd != null ? `<span>예상 랩타임의 오차 ±${r.sd.toFixed(2)}초</span>` : ""}<span>근거: ${esc(r.src)}</span>${r.back ? "" : `<button class="link" data-skip="${esc(r.k)}">이 항목은 빼기</button>`}</div>`, "why")}</div>`;
// 파크페르메: 레이스 기준을 먼저, 퀄리 때만 바꿀 값은 따로 보여 준다
const parts = (L, a = {}) => {
  if (!L.some(r => r.part)) return L.map(pickRow).join("");
  const R = L.filter(r => r.part !== "quali"), Q = L.filter(r => r.part === "quali"), t = (x, L) => x && L.length > 1 ? ` <span class="dim">모두 ${lapText(x.d, x.st)}${wide(x.sd)}</span>` : "";
  return `<h3>레이스 기준${t(a.lap, R)}${a.raceBy === "quali" ? ` <span class="dim">(퀄리 주행으로 계산)</span>` : ""}</h3>${R.map(pickRow).join("") || `<p class="hint">바꿀 것이 없습니다.</p>`}`
    + (Q.length ? `<h3>퀄리 때만${t(a.qlap, Q)} <span class="dim">레이스 전에 되돌리세요.</span></h3>${Q.map(pickRow).join("")}` : "");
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

const WHEEL = ["BB", "on"];      // 달리면서 핸들로 바꿀 수 있는 항목
const racing = () => !!(S.view && S.view.live && S.view.stype.startsWith("레이스") && S.live && S.live.num && S.live.status);      // 레이스를 달리는 중: 지금은 셋업을 바꿀 수 없다

function coach() {
  const key = [S.ver, S.view && S.view.skey, purpose, S.view && S.view.live, S.view && S.view.purpose, S.view && S.view.off, S.view && S.view.track, S.advice && S.advice.note, S.advice && S.advice.left, S.prefs.asked, S.prefs.method, racing()].join();
  if (key === drawn) return; drawn = key;
  if (!S.view) {
    main.innerHTML = `<section class="card"><h2>시작하기</h2><ol class="how"><li>게임 설정 → Telemetry Settings → <b>UDP Telemetry On</b><br><span class="dim">UDP Send Rate는 10Hz면 됩니다. 높이면 온라인에서 핑이 튈 수 있습니다.</span></li><li>쓰던 셋업으로 <b>2~3랩</b> 달리기</li><li>여기 나온 대로 바꾸고 다시 달리기</li></ol></section>`; return;
  }
  const a = S.advice, v = S.view, P = a.plan, R = a.verdict, need = v.purpose === "quali" ? "2~3랩" : "3~4랩", fe = new Set(a.feels || []);
  const fwKeep = a.state === "ok" && !a.hold && fe.size ? (a.note || []).find(n => n.startsWith("프론트 윙을 내리면 나아질 수 있지만")) : null;      // 고른 문제를 줄일 것이 프론트 윙 내리기뿐이라 권하지 않았다(advise.FWKEEP)
  const slow = a.state === "ok" ? (a.note || []).find(n => n.endsWith("고른 느낌을 끄면 되돌릴 값이 나옵니다.")) : null;      // 앞 셋업이 더 빨랐지만 고른 느낌 때문에 되돌리라는 말을 접어 두었다
  let c;
  if (a.state === "plan") c = P.alt ? big(`'${esc(P.alt)}' 방향으로 다 바꿨습니다`, `${need} 달리면 결과가 나옵니다.`) + ahead(a.ahead) : P.rows.length ? `<p class="hint">${P.done === P.need ? `다 바꿨습니다. ${need} 달리면 결과가 나옵니다.` : `${P.need}개 중 ${P.done}개 바꿈`}</p>${parts(P.rows, a)}${fxKey(P.rows)}${[["다른 방향에서 고른 변경", P.side], ["추천에 없던 변경", P.other]].map(([t, L]) => L.length ? `<p class="note">${t}: ${L.map(r => `${esc(r.name)} ${esc(r.frm)}→${esc(r.now)}`).join(", ")}</p>` : "").join("")}${ahead(a.ahead)}` : big(`${need} 달려 주세요`, "바꾼 셋업의 결과를 비교합니다.");
  else if (!v.setup) c = big("차고에 들어가면 시작합니다");
  else if (a.state === "wait") c = big(`이 셋업으로 ${need} 달려 주세요`) + ahead(a.ahead) + (P ? `<h3>지난 추천 <span class="dim">${when(P.ts)}</span></h3><table class="mini"><tbody>${P.rows.map(r => `<tr><td>${esc(r.name)}${r.part === "quali" ? ` <span class="dim">퀄리 때만</span>` : ""}</td><td class="num">${arrow(r)}</td><td class="dim">${r.later ? "레이스 때" : `지금 ${esc(r.now)}`}</td></tr>`).join("")}</tbody></table>` : "");
  else if (a.state === "calc") c = a.left ? big("지난 랩을 다시 계산하고 있습니다", `${a.left}랩 남았습니다. 끝나면 추천이 나옵니다.`) : big("방금 달린 랩을 계산하고 있습니다", "몇 초면 끝납니다.");
  else if (a.state === "more") c = big(a.est && a.by && a.by !== v.purpose ? `${a.by === "race" ? "레이스" : "퀄리"} ${a.more}랩 더, 또는 ${v.purposeName} ${a.own}랩을 달려 주세요` : `${a.more}랩 더 달려 주세요`, "불편한 곳이 있으면 느낌을 골라 주세요. 기다리지 않고 바로 고칠 것을 알려 드립니다.");      // 다른 용도의 랩으로 세고 있으면 어느 랩인지 적는다
  else if (a.state === "good") c = big("좋은 셋업으로 기억했습니다");
  else if (a.hold) c = big("셋업은 그대로 두세요", a.hold === "drive" ? "셋업 문제로 보이는 코너가 없습니다. 아래의 운전 문제부터 고쳐 보세요." : S.cause && S.cause.setup && S.cause.setup.length ? "아래 셋업 문제는 고쳐도 효과가 작거나, 랩타임을 잃거나, 다른 곳이 나빠집니다. 불편하면 느낌을 골라 주세요." : "지금 권할 만한 변경으로 얻을 시간은 0.03초도 안 됩니다. 불편한 곳이 있으면 느낌을 골라 주세요.");
  else if (slow) c = big("고른 느낌을 고칠 변경이 없습니다", slow);
  else if (a.state === "ok") c = big("바꿀 것이 없습니다", fe.size ? fwKeep || "계산으로는 더 나아지는 변경이 없습니다." : (a.note || []).some(n => n.startsWith("남은 문제(")) ? "레이스 때 바꿀 수 있는 항목으로는 더 나아지지 않습니다." : S.cause && S.cause.setup && S.cause.setup.length ? "아래 셋업 문제는 고쳐도 효과가 작거나, 랩타임을 잃거나, 다른 곳이 나빠집니다. 불편하면 느낌을 골라 주세요." : "불편한 곳이 있으면 느낌을 골라 주세요.");
  else c = `<p class="hint">${a.state === "revert" ? "앞 셋업이 더 나은 것으로 나왔습니다. " : ""}${racing() && !(v.purpose === "race" && a.picks.every(r => WHEEL.includes(r.k))) ? "레이스가 끝나면 " : ""}${a.state === "revert" ? "되돌리고" : "이렇게 바꾸고"} ${need} 달려 주세요.${!a.two && a.lap && a.picks.length > 1 ? ` 모두 바꾸면 예상 ${lapText(a.lap.d, a.lap.st)}${wide(a.lap.sd)}` : ""}</p>${parts(a.picks, a)}${fxKey(a.picks)}`;
  if (a.top && a.top.rows.length) c += `<p class="note">이 차로 이 트랙에서 낸 ${esc(a.top.purpose)} 최고 <b>${clock(a.top.best)}</b>: 셋업 ${a.top.num} (${when(a.top.ts)}). ${a.top.rows.length > 6 ? `지금 셋업과 ${a.top.rows.length}개 항목이 다릅니다.` : `지금과 다른 것: ${chg(a.top.rows)}`}</p>`;
  if (a.state === "go" && !a.est) c += '<div id="s-road" class="slot"></div>';
  if (S.card) c += raceCard(S.card, a, v); else if (a.target) c += fold("all", "전체 셋업 보기", whole(P && P.alt ? {target: v.setup} : a, v));      // 다른 방향으로 다 바꿨으면 그 셋업이다
  if (v.off && (a.state === "wait" || a.state === "more")) c = "";      // 세지 않는 랩을 더 달리라고 하지 않는다
  const under = !!c;
  if ((a.raceBack || []).length && a.state !== "calc") c += `<p class="note">레이스 때 되돌릴 값: ${a.raceBack.map(r => `${esc(r.name)} ${esc(r.frm)}→${esc(r.to)}`).join(", ")}</p>`;
  if (v.off) c = `<p class="note off">${v.long ? `기름을 ${v.long}kg 넘게 실은 연습은 레이스로 보고` : "레이스는"} 추천에 쓰지 않습니다.${v.long ? ` ${v.long}kg까지만 싣고 나가면 씁니다.` : ""}${under && S.run ? " 아래는 마지막 퀄리의 추천입니다." : ""}</p>` + c;
  if (v.fresh) c = `<p class="note off">처음 타는 트랙입니다.</p>` + c;
  const res = R ? `<p class="res"><span class="badge ${R.state}">${word(R)}${R.dlap != null ? ` ${sgn(R.dlap)}초` : ""}</span><span class="dim">셋업 ${R.ref}에서 ${R.changes.length > 3 ? `${R.changes.length}개 항목을 바꿈` : chg(R.changes)}</span></p>` : "";
  // 앞 셋업이 한 랩뿐이거나 결과가 확실하지 않으면, 앞 셋업도 다시 달려 보라고 한 줄로 알린다
  const few = R && !R.apart && R.n[1] > 1 && R.n[0] < 2, again = R && R.n[1] > 1 && !R.met && (few || word(R) === "확실하지 않음") && a.state === "ok";
  const like = R && R.on ? "같은 조건으로 " : "";
  const tip = again ? [`셋업 ${R.ref}도 ${like}다시 ${need} 달리면 비교가 더 정확해집니다${few ? "(지금 1랩)" : ""}.`] : few ? [`${like ? "같은 조건으로 달린 " : ""}셋업 ${R.ref}의 랩이 1개라 비교가 덜 정확합니다.`] : [];
  const nm = Object.fromEntries(S.params.map(p => [p.k, p.name]));
  const skips = (a.skips || []).length ? `<p class="meta"><span>뺀 항목</span>${a.skips.map(k => `<button class="link" data-skip="${esc(k)}">${esc(nm[k])} 다시 넣기</button>`).join("")}</p>` : "";
  const feel = !v.setup ? "" : `<section class="card"><h2>타 보니 어땠나요?</h2><p class="hint">고른 것을 먼저 고칩니다.</p>
    ${S.feels.map(g => `<div class="fg" role="group" aria-label="${esc(g.name)}"><span>${esc(g.name)}</span><div class="feel">${g.items.map(x => `<button data-feel="${x.k}" aria-pressed="${fe.has(x.k)}">${esc(x.name)}</button>`).join("")}</div></div>`).join("")}
    ${S.run || fe.has("good") ? `<div class="fg"><span>전체</span><div class="feel"><button data-feel="good" aria-pressed="${fe.has("good")}">이 셋업 좋음</button></div></div>` : ""}</section>`;
  const mix = new Set((S.laps || []).map(l => l.purpose)).size > 1;      // 퀄리와 레이스의 랩이 함께 있으면 줄마다 어느 랩인지 적는다
  const run = S.run, sy = (S.symptoms || []).filter(x => x.sev > 0), box = (h, b) => `<section class="card"><h2>${h}</h2>${b}</section>`;
  const more = (run ? box("셋업 상태", tiles([["최고 랩", clock(run.best)], ["최고 속도", run.vmax && Math.round(run.vmax)], ["풀 브레이크 300→200", run.brk && run.brk.toFixed(0) + "m"], ["랩당 마모 앞/뒤", run.wearR && `${run.wearF.toFixed(1)} / ${run.wearR.toFixed(1)}%`]]) + syms(sy)) : "")
    + ((S.laps || []).length ? box("달린 랩", `<table><tbody>${S.laps.map(l => `<tr${l.clean ? "" : ' class="dim"'}><td class="num">${clock(l.ms / 1000)}</td><td class="num">${l.clean && l.d != null ? (l.d ? sgn(l.d) : "최고") : ""}</td><td>${mix ? `${esc(l.purpose)} · ` : ""}${esc(l.why || l.tyre)}</td><td>${lapBtn(l.id)}</td></tr>`).join("")}</tbody></table>`) : "")
    + ((S.alts || []).length ? box("다른 방향", `<table><tbody>${S.alts.map(x => `<tr><td><b>${esc(x.name)}</b></td><td>${chg(x.picks.filter(r => r.part !== "quali"))}${x.lap != null ? ` <span class="dim">예상</span> ${lapText(x.lap, x.st)}` : ""}</td></tr>`).join("")}</tbody></table>`) : "")
    + (R && R.rows.some(r => r.a != null) ? box("지난 변경의 결과", result(R.rows.filter(r => r.a != null), R.clean)) : "");
  const foc = document.activeElement && document.activeElement.dataset && document.activeElement.dataset.feel;
  main.innerHTML = `<div class="stack"><div class="cols"><div class="stack"><section class="card hero"><h2>${esc(v.purposeName)} 추천${v.num ? ` <span class="dim">셋업 ${esc(v.num)}</span>` : ""}</h2>${res}${c}${[...tip, ...(a.note || []).filter(n => n !== slow && (slow || n !== fwKeep))].map(n => `<p class="note">${esc(n)}</p>`).join("")}${skips}</section><div id="s-ask" class="slot"></div><div id="s-trip" class="slot"></div><div id="s-budget" class="slot"></div>${S.cause ? box("코너별 상태", `<div id="spots"><div class="spots2"><div><div id="map"></div><p class="legend"><span><i class="pt ks"></i>셋업 문제</span><span><i class="pt kd"></i>운전 문제</span><span><i class="pt k0"></i>${S.cause.need ? "랩이 더 필요" : "괜찮음"}</span></p></div><div id="spot"></div></div>${S.cause.gain >= .05 ? `<p class="hint">이 셋업의 가장 빠른 통과만 이으면 <b>${clock(S.cause.ideal)}</b> (이 셋업 최고보다 ${S.cause.gain.toFixed(2)}초 빠름)</p>` : ""}${fold("causes", "목록으로 보기", `<p class="hint">거의 매 랩 나오면 셋업, 셋업이 같은데 랩마다 다르면 운전 문제로 봅니다.</p>` + causes(S.cause))}</div>`) : ""}</div>${feel}</div>${more ? fold("more", "자세히 보기", `<div class="cols even">${more}</div>`, "wide") : ""}</div>`;
  if (foc) { const b = main.querySelector(`[data-feel="${foc}"]`); if (b) b.focus({preventScroll: true}); }
  if (S.cause) spots();
  for (const f of AFTER) f();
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
    <h3>셋업 ${copyBtn(`${r.trackName} · ${r.carName} · ${r.purpose === "race" ? "레이스" : "퀄리"} ${clock(r.best)}`, r.setup)}${x ? ` <span class="dim">파란 값은 셋업 ${esc(x.ref)}에서 바꾼 것</span>` : ""}</h3>${strip(r.setup, x ? x.changes.map(c => c.k) : [])}
    <h3>추천 변경점${r.old && r.picks.length ? ` <span class="dim">이전 버전의 추천</span>` : ""}</h3>${r.picks.length ? `<table class="mini"><tbody>${r.picks.map(p => `<tr><td>${esc(p.name)}${p.part === "quali" ? ` <span class="dim">퀄리 때만</span>` : ""}</td><td class="num">${arrow(p)}</td><td class="dim">${esc(p.short)}</td><td>${p.done ? `<span class="now ok">적용함</span>` : ""}</td></tr>`).join("")}</tbody></table>` : `<p class="hint">${r.short ? "랩이 모자라 추천하지 않았습니다." : "없음"}</p>`}
    <h3>달린 랩</h3><div class="scroll"><table class="laps"><thead><tr><th class="num">랩타임</th><th class="num">차이</th><th class="num">구간 1</th><th class="num">구간 2</th><th class="num">구간 3</th><th class="num">최고 속도</th><th>타이어</th><th>언제</th><th>비고</th><th></th></tr></thead><tbody>${L.map(lapRow).join("")}</tbody></table></div>
    ${r.laps.length > 5 ? `<button class="link" data-all="${esc(id)}">${all ? "최근 5랩만 보기" : `${r.laps.length}랩 모두 보기`}</button>` : ""}
    ${fold("rec" + id, "자세히 보기", `<div class="cols even"><section><h3>셋업 상태</h3>${r.sym ? tiles([["최고 속도", m.vmax && Math.round(m.vmax)], ["풀 브레이크 300→200", m.brk && m.brk.toFixed(0) + "m"], ["랩당 마모 앞/뒤", m.wearR && `${m.wearF.toFixed(1)} / ${m.wearR.toFixed(1)}%`]]) + syms(r.sym) : `<p class="hint">깨끗한 랩이 없어 계산하지 못했습니다.</p>`}${r.feels.length ? `<p class="hint">고른 느낌: ${r.feels.map(esc).join(", ")}</p>` : ""}</section>
      ${x ? `<section><h3>셋업 ${x.ref}에서 바꾼 것</h3><table><tbody>${x.changes.map(c => `<tr><td>${esc(c.name)}</td><td class="num">${arrow(c)}</td></tr>`).join("")}</tbody></table><h3>바꾼 결과</h3>${x.rows.length ? result(x.rows, x.clean) : `<p class="hint">${x.apart ? `${esc(x.apart)} 달라 비교하지 않았습니다.` : `${x.odd ? "랩타임을 뺀 나머지 비교에서는" : x.brk ? "미끄러짐이나 제동 거리에는" : "미끄러짐에는"} 뚜렷한 차이가 없습니다.`}</p>`}${x.on ? `<p class="hint">같은 조건(${esc(x.on)})으로 달린 랩끼리 비교했습니다.</p>` : ""}${x.odd ? `<p class="hint">${esc(x.odd)} 비교하지 않았습니다.</p>` : ""}${x.few && !x.apart ? `<p class="hint">한쪽은 한 랩으로만 비교해서 덜 정확합니다.</p>` : ""}</section>` : ""}</div>${r.cause ? causes(r.cause) : ""}
      <button class="link" data-hide="${rows.indexOf(r)}">${dropText(id)}</button>`)}</article>`; };
  const armed = () => auto && drop ? [...main.querySelectorAll("[data-hide]")].find(x => x.textContent === dropText(drop)) : null, b0 = armed(), y0 = b0 ? b0.getBoundingClientRect().top : -1;
  main.innerHTML = `${bar()}<div class="stack"><div class="maps">${maps.map(x => `<button data-map="${x.track}" aria-pressed="${x.track === m.track}"><b>${esc(x.trackName)}</b><span>${x.best ? clock(x.best / 1000) : "기록 없음"}</span></button>`).join("")}</div>
    ${cars.length > 1 ? `<div>${seg("car", [["", "모든 차"], ...cars.map(([k, n]) => [esc(k), esc(n)])], F.car, "차")}</div>` : ""}
    <div id="htrip" class="slot"></div>${rows.length ? `${fold("hhelp", "표 읽는 법", `<p class="hint">셋업은 앞 / 뒤 순서입니다. 디프는 온 / 오프. 굵은 구간 기록은 이 트랙에서 같은 차, 같은 용도(퀄리·레이스)로 낸 최고입니다. 셋업끼리의 차이는 셋업을 바꾸기 바로 앞 세 랩과 바로 뒤 세 랩(두 쪽 다 더 달렸으면 다섯 랩까지)의 평균끼리(레이스는 평소 랩끼리) 견준 것입니다. 앞 셋업으로 돌아와 달린 랩도 함께 견줍니다.</p>`)}${rows.map(card).join("")}` : `<section class="card">${big("이 트랙은 아직 기록이 없습니다")}</section>`}</div>`;
  tripH(rows, t);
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
    <div class="scroll"><table class="pair"><thead><tr><th></th><th class="num">랩타임</th><th class="num">구간 1</th><th class="num">구간 2</th><th class="num">구간 3</th><th class="num">최고 속도</th><th>셋업</th><th>타이어</th><th class="num">마모 앞/뒤</th><th></th></tr></thead><tbody>${line("볼 랩", a, "--s1")}${b ? line("비교할 랩", b, "--s2") + gap : ""}</tbody></table></div>${d.odd ? `<p class="hint">두 랩은 ${esc(d.odd)} 비교가 조금 어긋날 수 있습니다.</p>` : ""}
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
  const {a, b, rows} = LC, one = zoom && rows.find(r => r.n === zoom), jump = lineSeek && one; lineSeek = false;
  for (const x of el.previousElementSibling.children) x.setAttribute("aria-pressed", x.dataset.v === (one ? one.n : ""));
  if (!a) { el.innerHTML = `<p class="hint">오래된 랩이라 그래프 자료가 없습니다. 표는 볼 수 있습니다.</p>`; return; }
  const st = a.step, n = Math.min(a.v.length, b ? b.v.length : 1e9);
  const i0 = one ? Math.max(0, Math.round(Math.max(one.a - 100, one.p - 250) / st)) : 0, i1 = one ? Math.min(n - 1, Math.round(Math.min(one.b, one.p + 250) / st)) : n - 1;
  const W = Math.max(340, el.clientWidth), L = 48, R = 12, x = i => L + (W - L - R) * (i - i0) / (i1 - i0), cut = v => v.slice(i0, i1 + 1);
  const path = (v, f) => cut(v).map((q, i) => (i ? "L" : "M") + x(i + i0).toFixed(1) + " " + f(q).toFixed(1)).join("");
  const dl = b && a.t.slice(0, n).map((t, i) => (t - b.t[i] - (a.t[i0] - b.t[i0])) / 1000);
  const lat = one && b && hasLine(a, n) && hasLine(b, n) ? side(a, b, n, Math.round(one.p / st)) : null, ml = lat && Math.max(2, Math.ceil(Math.max(...cut(lat).map(Math.abs))));
  // 위에서부터 칸 하나에 한 가지씩: 속도, (코너를 고르면) 스로틀·브레이크, 시간 차이, (두 랩의 자리가 있으면) 라인 차이
  const vs = [...cut(a.v), ...(b ? cut(b.v) : [])], g = one && Math.max(...vs) - Math.min(...vs) < 130 ? 25 : 50, lo = one ? Math.floor(Math.min(...vs) / g) * g : 50, hi = Math.ceil(Math.max(...vs) / g) * g, m = dl && Math.max(one ? .05 : .1, ...cut(dl).map(Math.abs));
  const P = [{n: "속도 km/h", h: one ? 190 : 220, lo, hi, t: Array.from({length: (hi - lo) / g + 1}, (_, i) => lo + i * g), k: "v"}];
  if (one) P.push({n: "스로틀 %", h: 64, lo: 0, hi: 1, t: [0, 1], f: v => v * 100, k: "th"}, {n: "브레이크 %", h: 64, lo: 0, hi: 1, t: [0, 1], f: v => v * 100, k: "br"});
  if (dl) P.push({n: "시간 차이 초 (위로 갈수록 볼 랩이 느림)", h: 80, lo: -m, hi: m, t: [-m, 0, m], f: v => v ? sgn(v, 2) : "0", d: dl});
  if (lat) P.push({n: "라인 차이 m (위로 갈수록 비교할 랩보다 바깥쪽)", h: 64, lo: -ml, hi: ml, t: [-ml, 0, ml], f: v => v ? sgn(v, 0) : "0", d: lat});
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
  el.innerHTML = `<div class="legend"><span><i class="key" style="border-color:var(--s1)"></i>볼 랩</span>${b ? `<span><i class="key" style="border-color:var(--s2)"></i>비교할 랩</span>` : ""}</div><svg class="ch" viewBox="0 0 ${W} ${Y}" role="img" aria-label="${one ? `T${esc(one.n)} 부근의 속도, 스로틀, 브레이크` : "거리별 속도"} 그래프. 숫자는 아래 표에 있습니다.">${c}${s}${P.map(p => p.s).join("")}<line id="xh" class="gl" style="stroke:var(--soft)" y1="${y0}" y2="${Y - 14}" visibility="hidden"/></svg>${lat ? lineView(a, b, one, st, n, W, lat) : ""}`;
  const svg = el.querySelector("svg.ch"), tip = $("#tip"), xh = $("#xh");
  svg.onpointerdown = svg.onpointermove = e => {
    const r = svg.getBoundingClientRect(), i = Math.max(i0, Math.min(i1, i0 + Math.round(((e.clientX - r.left) * W / r.width - L) / (W - L - R) * (i1 - i0))));
    xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.setAttribute("visibility", "visible");
    const near = rows.reduce((p, q) => Math.abs(q.p - i * st) < Math.abs(p.p - i * st) ? q : p, rows[0]);
    const row = (nm, k, f) => `<tr><td>${nm}</td><td class="num">${f(a[k][i])}</td>${b ? `<td class="num">${f(b[k][i])}</td>` : ""}</tr>`, pc = v => Math.round(v * 100) + "%";
    tip.innerHTML = `<b>T${esc(near.n)} 부근, ${i * st}m</b><table><thead><tr><th></th><th class="num"><i class="key" style="border-color:var(--s1)"></i>볼 랩</th>${b ? `<th class="num"><i class="key" style="border-color:var(--s2)"></i>비교</th>` : ""}</tr></thead><tbody>${row("속도", "v", Math.round)}${row("스로틀", "th", pc)}${row("브레이크", "br", pc)}${row("뒤 미끄럼", "sr", v => v.toFixed(1) + "°")}</tbody></table>${dl ? `시간 차이 ${sgn(dl[i])}초` : ""}${lat ? `<br>라인 ${lineM(lat[i])}m${+lineM(lat[i]) ? lineOther(b, n, Math.round(one.p / st), i) ? " 차이(반대로 도는 구간)" : " " + lineWay(lat[i]) : ""}` : ""}`;
    tip.hidden = false; const w = tip.offsetWidth; tip.style.left = Math.max(8, Math.min(innerWidth - w - 8, e.clientX + 14)) + "px"; tip.style.top = Math.max(8, e.clientY - tip.offsetHeight - 12) + "px";
  };
  svg.onpointerleave = e => { if (e.pointerType === "mouse") lineTipOff(); }; svg.onpointercancel = lineTipOff;
  if (jump) $("#graph").scrollIntoView({block: "start"});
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
  const hz = r.age != null && r.age < 4 ? S.hz : 0;     // 게임이 지금 1초에 보내는 횟수. 아직 모르면 0
  put($("#rate"), hz && hz < 30 ? "이대로 쓰면 됩니다. 랩타임은 그대로 정확하고, 코너 수치만 조금 거칩니다(제동 거리는 2m쯤까지 길게 나올 수 있습니다)." : "");
  put($("#sig"), r.age != null && r.age < 4 ? `<span class="badge good">받는 중 (${r.port}번)${hz ? ` · ${hz}Hz` : ""}</span>` : r.open.length ? `신호 없음 (${r.open.join(", ")}번 대기)` : "포트를 열지 못함");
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
  <section class="card"><h2>게임 신호</h2>${row("상태", `<span id="sig"></span>`)}<p class="hint" id="rate"></p>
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
  return ({coach, drill: () => drill(true), history: () => sub.history === "list" ? history() : corners(true), style, settings})[t]();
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
  else { if (id === "race") purpose = "auto"; await post({do: "pref", k: id, v: PREF[id](v)}); if (id === "method") await post({do: "pref", k: "asked", v: true}); drawn = ""; await tick(); settings(); }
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
  if (e.target.dataset.copy) { const b = e.target; await navigator.clipboard.writeText(b.dataset.copy).then(() => { b.textContent = "복사했습니다"; }, () => { b.textContent = "복사하지 못했습니다"; }); setTimeout(() => { b.textContent = b.dataset.label || "셋업 복사"; }, 1600); }
  if (e.target.dataset.lap) { if (tab === "coach" || tab === "drill") F = {track: null, car: ""}; back = tab === "history" ? scrollY : 0; C = {lap: +e.target.dataset.lap, ref: e.target.dataset.ref && e.target.dataset.ref !== e.target.dataset.lap ? +e.target.dataset.ref : null}; zoom = e.target.dataset.zoom || null; lineSeek = !!zoom; sub.history = "corners"; go("history"); scrollTo(0, 0); main.focus({preventScroll: true}); }
});
// ---- 1.5 코칭
// 셋업을 가리지 않고 모은 랩으로 본 운전(/api/drill). 연습할 코너는 셋까지 보여 주고, 무엇을 바꿀지는 엔진이 확인한 줄(tell)만 적는다
const drillHalf = x => { const f = Math.floor(x); return x - f === .5 ? f + Math.abs(f % 2) : Math.round(x); };      // 파이썬의 round처럼 딱 절반은 짝수로: 엔진이 만든 '158 → 163'과 표의 숫자가 어긋나지 않게
const drillAt = x => x < 0 ? `정점 ${-x}m 앞` : x > 0 ? `정점 ${x}m 뒤` : "정점";
// 수치의 이름과 적는 법(앞의 아홉 개가 '자세히' 표의 줄). 거리는 5m, 속도는 1km/h, 페달은 1%까지만 적는다
const DRILL = {lift: ["스로틀 떼기", v => `정점 ${v}m 앞`], bk: ["브레이크 시작", v => `정점 ${v}m 앞`], pk: ["브레이크 최대", v => v + "%"], rel: ["브레이크 떼는 길이", v => v + "m"], vmin: ["최저 속도", v => v + "km/h"], full: ["풀스로틀", drillAt], vex: ["탈출 속도", v => v + "km/h"],
  trail: ["돌면서 밟은 브레이크", v => v + "m"], fix: ["핸들 고쳐 잡기", v => v + "번"], thmin: ["가장 뗐을 때 스로틀", v => v + "%"], coast: ["발을 떼고 간 거리", v => v + "m"]};
// raw: 엔진의 수치 그대로(페달은 0~1이고, 가운데 값이라 2.5m 같은 것도 있다). 아니면 이미 적을 단위로 온 값(방금 랩의 did)
const drillVal = (k, v, raw) => v == null ? "-" : (DRILL[k] || [k, String])[1](!raw ? v : /^(pk|thmin)$/.test(k) ? drillHalf(v * 100) : /^(vmin|vex|fix)$/.test(k) ? drillHalf(v) : 5 * drillHalf(v / 5));
// 잃는 곳 한 줄(w: 보통 통과가 가장 많이 늦어지는 60m). 직선에서 벌어진 코너는 창의 속도가 아니라 탈출 속도를 적는다
const drillWhere = (w, c) => {
  const st = w.zone === "straight", v = st ? c.vals.vex.map(x => drillHalf(x)) : w.v, th = w.th.map(x => drillHalf(x * 100));
  return `${st ? "탈출 속도가 낮아 직선에서 벌어짐" : w.even ? "코너 전체에서 조금씩" : `${c.to ? "T" + esc(w.n || c.n) + " " : ""}${drillAt(w.a)} ~ ${drillAt(w.b)}에서 ${w.d - (c.tot ?? c.lose) >= .005 ? "가장 많이" : w.d.toFixed(2) + "초"}`} · ${st ? "" : w.even ? "가장 벌어진 60m의 평균 속도: " : "이 구간 평균 속도: "}빠른 통과 ${v[0]}km/h, 보통 ${v[1]}km/h${!st && Math.abs(th[0] - th[1]) >= 8 ? ` · 스로틀 ${th[0]}% / ${th[1]}%` : ""}`;      // 스로틀은 뚜렷이(8%) 다를 때만. 뒤에서 되찾아 코너 전체보다 많이 잃은 곳은 시간을 적지 않는다
};
// 방금 랩이 이 코너에서 어땠는지. 깨끗하지 않은 랩은 첫 코너 아래에 한 번만 알린다. 게임 신호가 없으면 지난 세션의 랩이므로 "마지막 랩"이라고 적는다
const lastW = () => (S.drill || {}).now && S.rx && S.rx.age != null && S.rx.age < 4 ? "방금 랩" : "마지막 랩";      // now: 마지막 랩이 지금 세션의 랩이다(새 세션의 첫 랩 전이나 추천에 쓰지 않는 레이스 중에는 아니다)
const drillLast = (c, d, first) => {
  const z = d.last, k = z && z.clean && z.check.find(x => x.n === c.n);
  if (z && !z.clean) return first ? `<p class="drl">${lastW()}은 깨끗하지 않아 넣지 않았습니다${z.why ? `(${esc(z.why)})` : ""}</p>` : "";
  return k ? `<p class="drl">${lastW()}: ${k.d < .005 ? "<b>가장 빠른 통과!</b>" : `가장 빠른 통과보다 <b>${k.d.toFixed(2)}초</b> 느림`}${k.did.length ? " · " + k.did.map(x => `${(DRILL[x.k] || [x.k])[0]} ${drillVal(x.k, x.v)}(${x.ok ? "해냄" : "아직"})`).join(", ") : ""}</p>` : "";
};
// 코너 하나의 수치 표와, 그 코너의 그래프로 가는 단추(볼 랩: 마지막 깨끗한 랩, 비교할 랩: 이 코너를 가장 빨리 지난 랩)
const drillTable = (c, d) => {
  const z = d.last && d.last.clean ? d.last.vals[c.n] : null, see = d.last && d.last.clean ? d.last.id : ((S.laps || []).find(l => l.clean) || {id: d.best_id}).id, td = (k, v) => `<td>${drillVal(k, v, 1)}</td>`;
  return `<div class="scroll"><table class="drt"><thead><tr><th></th><th>빠른 통과</th><th>보통 통과</th>${z ? `<th>${lastW()}</th>` : ""}</tr></thead><tbody>${Object.keys(DRILL).slice(0, 9).map(k => `<tr><td class="dim">${DRILL[k][0]}</td>${td(k, c.vals[k][0])}${td(k, c.vals[k][1])}${z ? td(k, z[k]) : ""}</tr>`).join("")}</tbody></table></div>
  <p class="hint">빠른 통과: 이 ${c.to ? "구간을" : "코너를"} 가장 빨리 지난 ${c.fast.length}번의 가운데 값 · 보통 통과: 나머지 ${c.of - c.fast.length}번. 10m(속도 3km/h)보다 작은 차이는 랩마다 달라지는 폭 안입니다.</p>
  <p class="meta"><button class="link" data-lap="${see}" data-ref="${c.best_id !== see ? c.best_id : c.fast.find(i => i !== see) ?? ""}" data-zoom="${esc(c.n)}">그래프와 주행 라인 보기</button></p>`;
};
// 이어진 코너까지 한 묶음으로 센 것은 "T4~T5"
const drillName = c => `T${esc(c.n)}${c.to ? "~T" + esc(c.to) : ""}`;
const drillItem = (c, d, first) => `<div class="dri${first ? " one" : ""}"><div class="top"><span class="nm">${first ? "<i>1</i>" : ""}${drillName(c)} <span class="dim">${esc(c.cn)}</span></span><span>보통 <b>${(c.tot ?? c.lose).toFixed(2)}초</b> 잃음</span></div>
  ${c.where ? `<p>${drillWhere(c.where, c)}</p>` : ""}${c.to ? `<p class="hint">여기서 빠져나오는 속도가 T${esc(c.to)}까지 이어져서 함께 셌습니다.</p>` : ""}${c.tell.map(t => `<p class="do">${esc(t.text)}</p>`).join("")}${!d.race && !c.say ? `<p class="hint">8랩부터, 차이가 뚜렷하면 무엇을 바꿀지 알려 줍니다(지금 ${c.of}랩)</p>` : !d.race && !c.tell.length && !c.setup.length ? `<p class="hint">무엇을 바꿀지는 아직 뚜렷하지 않습니다. 아래 표에서 빠른 통과와 견줘 보세요.</p>` : ""}
  ${c.setup.length ? `<p class="hint">셋업도 관련: ${c.setup.map(y => `${esc(y.name)}(${y.of}랩 중 ${y.hit}랩)`).join(", ")}. ${S.advice && ((S.advice.picks || []).length || S.advice.state === "plan") ? S.advice.state === "plan" && (S.advice.plan.alt || S.advice.plan.done === S.advice.plan.need) ? "바꾼 셋업으로 먼저 달려 보세요." : "셋업 추천을 먼저 따르세요." : "셋업 때문일 수도 있습니다."}</p>` : ""}${drillLast(c, d, first)}${fold(`dr${d.track}_${c.n}`, `T${esc(c.n)} 자세히`, drillTable(c, d))}</div>`;
// 모든 코너의 표. 잃는 시간이 커도 연습할 코너로 삼지 않은 까닭을 옆에 적는다(엔진의 drill.plan이 고르는 규칙과 같다)
const drillAll = d => {
  const max = Math.max(.1, ...d.corners.map(c => c.lose || 0)), zone = c => (c.where || {}).zone, left = d.corners.filter(c => c.left >= .03).sort((a, b) => b.left - a.left).slice(0, 3);
  const why = c => !c.big || d.top.includes(c.n) ? "" : c.one ? "셋업 차이일 수 있음" : c.after ? `T${esc(c.after)}에서 이어짐` : c.flat ? "다 밟고 지남" : zone(c) === "start" ? "출발선" : zone(c) === "straight" && !(c.vals.vex[0] - c.vals.vex[1] >= 3 && c.where.v[0] - c.where.v[1] <= 2 * (c.vals.vex[0] - c.vals.vex[1])) ? "직선" : "";
  return `<div class="scroll"><table class="cor dra"><thead><tr><th>코너</th><th>보통 잃는 시간</th><th class="num">들쭉날쭉</th><th class="num">최고 랩에서 남긴 시간</th><th class="num">통과</th><th></th></tr></thead><tbody>${d.corners.map(c => `<tr><td>T${esc(c.n)} <span class="dim">${esc(c.cn)}</span></td>${c.lose != null ? `<td><span class="drb" aria-hidden="true"><i style="width:${(c.lose / max * 100).toFixed(1)}%"></i></span>${c.lose.toFixed(2)}초</td><td class="num">±${c.sd.toFixed(2)}초</td><td class="num">${c.left == null ? "-" : c.left.toFixed(2) + "초"}</td>`
    : `<td class="dim">-</td><td class="num dim">-</td><td class="num dim">-</td>`}<td class="num">${c.of}</td><td class="dim">${why(c)}</td></tr>`).join("")}</tbody></table></div>
  ${left.length ? `<p class="hint">최고 랩에서 남긴 시간이 큰 코너: ${left.map(c => `T${esc(c.n)} ${c.left.toFixed(2)}초`).join(", ")}</p>` : ""}`;
};
async function drill(force) {
  const v = S.view, key = "d" + [S.ver, S.total, purpose, v && v.track, v && v.skey, v && v.purpose, S.advice && S.advice.state, lastW()].join();
  if (!force && key === drawn) return; drawn = key;
  const my = ++turn, d = await get("/api/drill?" + q()).catch(() => null);
  if (my !== turn || tab !== "drill") return;
  if (!d) { drawn = ""; return; }                       // 답을 못 받았으면 다음 번에 다시 묻는다
  const C = Object.fromEntries(d.corners.map(c => [c.n, c])), top = d.top.map(n => C[n]), any = d.corners.some(c => c.big);
  const stat = [["최고 랩", d.best], ["노려볼 기록", d.goal != null && d.goal < d.best - .0005 ? d.goal : null, "코너마다 두 번째로 빨랐던 통과를 이은 기록"], ["이론상 최고", d.ideal == null ? null : Math.min(d.ideal, d.best), "코너마다 가장 빨랐던 통과를 이은 기록. 한 랩에 모두 해내기는 어렵습니다"]].filter((x, i) => x[1] != null && (!i || x[1] < d.best - .0005));
  const body = d.need ? big("깨끗한 랩이 5개 모이면 연습할 코너가 나옵니다", `지금 ${d.n}랩. 셋업을 바꿔도 이어서 셉니다. 마지막 깨끗한 랩과 같은 타이어·트랙션 컨트롤로 달린 랩만 세고, 많이 느린 랩은 뺍니다.`)
    : `${d.testing && top.length ? `<p class="note off">지금은 바꾼 셋업을 시험하는 중입니다. 평소처럼 2~3랩을 달린 뒤에 연습하세요.</p>` : ""}${d.race ? `<p class="note">레이스 랩은 앞차와 타이어의 영향이 섞여 있어 어디서 얼마나 잃는지만 보여 주고, 무엇을 바꿀지는 말하지 않습니다.</p>` : ""}
    <div class="tile drs">${stat.map(([n, t, tip]) => `<div${tip ? ` tabindex="0" data-tip="${tip}"` : ""}><span>${n}</span><b>${clock(t)}</b></div>`).join("")}</div>
    ${top.length ? drillItem(top[0], d, true) + (top.length > 1 ? `<h3>그다음</h3>${top.slice(1).map(c => drillItem(c, d)).join("")}` : "")
      : any ? big("연습할 코너로 꼽을 곳이 없습니다", "잃는 시간이 큰 코너는 셋업 차이나 직선, 앞 코너에서 이어진 것, 다 밟고 지나는 곳이라 뺐습니다. 아래 표에 있습니다.") : big("크게 잃는 코너가 없습니다", !d.race && d.median - d.best >= .1 ? `평소 랩은 최고 랩보다 ${(d.median - d.best).toFixed(2)}초 느리지만, 한 코너가 아니라 여러 코너에 조금씩 나뉘어 있습니다.` : "코너마다 고르게 달리고 있습니다.")}
    ${fold("drall", "코너마다 잃는 시간", drillAll(d))}`;
  const by = !d.trackName ? "" : [d.trackName, d.purposeName, d.need ? "" : `깨끗한 ${d.n}랩(셋업 ${d.sets}개)으로 계산`].filter(Boolean).map(esc).join(" · ");
  main.innerHTML = `<div class="stack"><section class="card drill"><h2>연습할 코너</h2>${by ? `<p class="hint">${by}</p>` : ""}${body}</section></div>`;
}

// ---- 1.5 시간: 운전에서 찾을 시간(연습할 코너에서 보통 잃는 시간의 합)과 셋업에서 찾을 시간(이번 추천의 계산)을 같은 자로 잰다
function budget() {
  const el = $("#s-budget"), d = S.drill, a = S.advice;
  if (!el || !d || !a) return;                          // 모은 랩이 없으면 카드도 없다
  const race = (S.view || {}).purpose === "race", drive = d.need || race ? null : d.sum, L = a.state === "go" && a.lap && a.lap.sd != null ? (!race && a.qlap && a.qlap.sd != null ? {d: a.lap.d + a.qlap.d, sd: a.picks.some(r => r.part === "quali" && a.picks.some(x => x.part !== "quali" && x.k === r.k)) ? a.lap.sd + a.qlap.sd : Math.hypot(a.lap.sd, a.qlap.sd)} : a.lap) : null;      // 레이스는 합계를 적지 않는다. 셋업의 숫자는 ±와 함께만 적는다
  const set = a.state === "plan" ? null : L ? L.d : a.state === "ok" || a.state === "good" ? 0 : null, max = Math.max(.3, drive || 0, Math.abs(set || 0));
  const bar = (x, c) => `<span class="budb" aria-hidden="true">${x ? `<i class="${c}" style="width:${(Math.abs(x) / max * 100).toFixed(1)}%"></i>` : ""}</span>`, see = `<button class="link" data-t2="drill">코칭 보기</button>`;
  const dr = d.need ? `<span class="wide dim">깨끗한 랩이 5개 모이면 나옵니다(지금 ${d.n}랩)</span>` : !d.top.length ? `<span class="wide">${d.big ? "연습할 코너로 꼽을 곳이 없습니다" : "크게 잃는 코너가 없습니다"} ${see}</span>`      // 크게 잃어도 셋업 차이나 직선 탓일 수 있으면 꼽지 않는다
    : `${race ? "" : bar(drive, "d")}<div${race ? ' class="wide"' : ""}>${race ? "" : `<b>${drive.toFixed(2)}초</b> `}<span class="dim">연습할 코너에서 한 랩에 보통 잃는 시간 ·</span> ${d.top.map(c => `<button class="link" data-t2="drill">${drillName(c)} ${c.lose.toFixed(2)}초</button> `).join("")}${see}</div>`;
  const se = `${bar(L && L.d <= -.005 ? L.d : 0, "s")}<div>${a.state === "plan" ? "시험 중" : L ? `${L !== a.lap ? "퀄리 기준 " : ""}계산상 <b>${sgn(L.d, 2)}초</b>${wide(L.sd)} <span class="dim">${sgn(L.d, 2)[0] === "+" ? (a.feels || []).some(f => f !== "good") ? "· 고른 느낌을 고치는 쪽으로" : "· 안정 쪽으로" : "이번 추천을 따르면"}</span>` : set === 0 ? (a.note || []).some(n => n.endsWith("고른 느낌을 끄면 되돌릴 값이 나옵니다.")) ? "앞 셋업이 더 빨랐음" : "바꿀 것 없음" : a.state === "revert" ? "앞 셋업이 더 빨랐음" : a.state === "go" ? "이 추천에는 랩타임 예상이 없습니다" : "-"}</div>`;
  const own = d.free != null ? d.free : drive;      // 셋업과 얽힌 코너는 운전 몫으로 치지 않는다
  const say = drive == null ? "" : own >= .1 && set != null && own >= 3 * (Math.abs(set) + (L ? L.sd : 0)) ? "지금은 운전에서 찾을 시간이 더 큽니다." : L && L.d < 0 && -L.d >= 2 * L.sd && -L.d >= Math.max(drive, .05) ? "셋업부터 바꿔 보세요." : "";
  el.innerHTML = `<section class="card bud"><h2>어디서 시간이 나오나 <span class="dim">깨끗한 ${d.n}랩(셋업 ${d.sets}개) · 최고 ${clock(d.best)} · 평소 ${clock(d.median)}</span></h2><div class="budr"><span>운전</span>${dr}</div><div class="budr"><span>셋업</span>${se}</div>${say ? `<p class="hint">${say}</p>` : ""}</section>`;
}
AFTER.push(budget);
main.addEventListener("click", e => { const t = e.target.dataset.t2; if (t) { go(t); scrollTo(0, 0); main.focus({preventScroll: true}); } });      // 코너 단추와 '코칭 보기': 그 탭으로

// ---- 1.5 셋업 카드
// 효과 그림: 추천 항목 하나만 바꿨을 때 뒤 흐름과 앞 밀림이 진입, 저속, 중속, 고속 코너에서 어떻게 되는지(state().fx). 모델이 없는 차는 fx가 없어서 그리지 않는다
const FXR = [["뒤 흐름", ["in_rear", "out_slow", "out_mid", "out_fast"]], ["앞 밀림", ["in_us", "mid_us_slow", "mid_us_mid", "mid_us_fast"]]], FXC = ["진입", "저속", "중속", "고속"];
const fxOf = r => (S.fx || {})[r.k + (r.part || "")];
const fxCls = v => v == null ? "no" : v <= -.05 ? "g2" : v <= -.02 ? "g1" : v >= .05 ? "b2" : v >= .02 ? "b1" : "";      // 100분의 1도라서 0.02° 밑은 비워 둔다(색이 숫자보다 확실해 보이지 않게). 그런 코너가 없는 트랙이면 칸을 긋기만 한다
const fxSay = f => FXR.flatMap(([n, K]) => K.map((k, i) => Math.abs(f[k] || 0) >= .02 ? `${FXC[i]} ${n} ${sgn(f[k], 2)}°` : "")).filter(Boolean).join(", ");
const fxGrid = r => { const f = fxOf(r); if (!f) return "";
  const cell = v => Math.abs(v || 0) >= .02 ? `<i class="${fxCls(v)}" title="${sgn(v, 2)}°">${v < 0 ? "−" : "+"}</i>` : `<i class="${fxCls(v)}"></i>`;      // 부호도 적는다: 색을 못 가려도 읽힌다
  return `<div class="fx" role="img" aria-label="${fxSay(f) || "미끄러짐은 거의 그대로"}"><span></span>${FXC.map(c => `<span>${c}</span>`).join("")}${FXR.map(([n, K]) => `<span class="rh">${n}</span>${K.map(k => cell(f[k])).join("")}`).join("")}</div>`; };
const fxText = r => { const f = fxOf(r), t = f && fxSay(f); return t ? `<p class="hint">이 항목만 바꿨을 때의 계산: ${t}</p>` : ""; };      // 이유 안에는 같은 칸을 숫자로
const fxKey = L => L.some(fxOf) ? `<p class="legend fxk"><span><i class="fxs g2"></i>덜 미끄러짐</span><span><i class="fxs b2"></i>더 미끄러짐</span><span>진할수록 큼(0.05° 이상)</span><span>빈 칸은 0.02° 미만</span></p>` : "";
// 퀄리 뒤에도 바꿀 수 있는 항목의 계산(state().card.trim). 칸 수만 적는다: 값을 적으면 추천으로 읽힌다
const trimTable = L => `<p class="hint">퀄리 뒤에도 바꿀 수 있는 항목 — 한 랩 기준 계산 (추천이 아닙니다)</p><table class="trim"><thead><tr><th>항목</th><th class="num">가장 나은 변경</th><th class="num">랩타임</th><th class="num">뒤 미끄러짐</th><th class="num">앞 밀림</th></tr></thead><tbody>${L.map(x => `<tr><td>${esc(x.name)}</td><td class="num">${x.n > 0 ? "+" : "−"}${Math.abs(x.n)}칸</td><td class="num">${sgn(x.lap, 2)}초 <span class="dim">(±${x.sd.toFixed(2)})</span></td><td class="num">${sgn(x.rear, 2)}°</td><td class="num">${sgn(x.front, 2)}°</td></tr>`).join("")}</tbody></table><p class="hint">±는 계산의 오차입니다. 오차보다 작은 차이는 달려 봐야 알 수 있습니다.</p>`;
// 레이스 셋업과 퀄리 셋업을 한자리에(state().card). 파크페르메의 퀄리 화면은 퀄리 때 무엇이 다른지, 다르지 않으면 같다는 것을 늘 말한다. 표는 한 번 눌러야 나온다
const raceCard = (K, a, v) => {
  const alt = a.plan && a.plan.alt, two = !!(K.parc && K.race && v.purpose !== "race" && !alt);      // 레이스 화면과, '다른 방향'으로 다 바꾼 셋업은 1.4.0처럼 한 셋업만 보여 준다
  const now = K.now, q = alt ? now : K.quali, r = two ? K.race : null, b = K.basis, B = K.best, span = x => x[0] === x[1] ? x[0] : `${x[0]}~${x[1]}`;
  const same = two && !K.qonly.length && S.params.every(p => val(r, p.k) === val(q, p.k));      // 퀄리 때만 쓰던 값이 차에 남아 있으면(레이스 때 되돌릴 값) 같은 셋업이 아니다
  const ans = same ? `<p class="qsame"><b>퀄리 때도 같은 셋업입니다.</b>${B ? ` <span class="dim">${B.lap < .005 ? `퀄리 뒤에 바꿀 수 있는 다섯 항목은 퀄리 때 바꿔도 계산상 가장 큰 차이가 ${sgn(B.lap, 2)}초(±${B.sd.toFixed(2)})입니다.` : "퀄리 뒤에 바꿀 수 있는 다섯 항목은 어느 쪽으로 바꿔도 계산상 빨라지지 않습니다."}</span>` : ""}</p>` : "";
  const qd = two && !same && !K.qonly.length ? S.params.filter(p => val(q, p.k) !== val(r, p.k) && val(q, p.k) !== val(now, p.k)) : [];      // 퀄리 때 쓸 값이 차에도 추천 줄에도 없는 항목
  const qdiff = qd.length ? `<p class="note qdiff">퀄리 때만 다른 값: ${qd.map(p => `${esc(p.name)} ${val(q, p.k)} (레이스 ${val(r, p.k)})`).join(", ")}</p>` : "";
  const cond = [b.fuel && `연료 ${span(b.fuel)}kg`, b.by === "race" && b.age && `타이어 ${span(b.age.map(x => x + 1))}랩째`].filter(Boolean).join(", "), n = `${b.n}랩${cond ? `(${cond})` : ""}`;      // 타이어 나이는 새 타이어가 0이다
  const more = (a.note || []).some(t => t.includes("레이스 주행도 함께 봤습니다")) ? "" : ` ${S.prefs.race ? "" : "설정 → 추천에 쓸 주행을 '레이스도'로 하고 "}레이스 연료(연습은 15kg 넘게)로 3랩 달리면 더 정확해집니다.`;
  const base = K.parc && !alt && b.n ? `<p class="hint basis">${b.by === "quali" ? `레이스 기준은 퀄리 주행 ${n}으로 계산했습니다.${more}` : `레이스 주행 ${n}으로 계산했습니다.`}</p>` : "";
  const cell = (s, k) => `<td class="num">${val(s, k) === val(now, k) ? val(s, k) : `<b class="new">${val(s, k)}</b>`}</td>`;
  const copy = (t, h, s) => `<button class="link" data-label="${t}" data-copy="${esc([`${v.trackName} · ${v.carName} · ${h}`, ...S.params.map(p => `${p.name} ${val(s, p.k)}`)].join("\n"))}">${t}</button>`;
  return `${ans}${qdiff}${base}` + fold("all", two ? "레이스 셋업 전체 보기" : "전체 셋업 보기", `<table class="whole"><thead><tr><th></th><th>항목</th><th class="num">지금</th>${r ? `<th class="num">레이스</th><th class="num">퀄리 때</th>` : `<th class="num">추천</th>`}</tr></thead><tbody>${S.params.map(p => `<tr${TABS[p.k] ? ' class="g"' : ""}><td class="dim">${TABS[p.k] || ""}</td><td>${esc(p.name)}${K.parc && p.race ? ` <span class="tag">퀄리 뒤 변경 가능</span>` : ""}</td><td class="num">${val(now, p.k)}</td>${r ? cell(r, p.k) + (val(q, p.k) === val(r, p.k) ? `<td class="num dim">〃</td>` : cell(q, p.k)) : cell(q, p.k)}</tr>`).join("")}</tbody></table>
  ${K.parc ? `<p class="hint">파크페르메: 퀄리 뒤에는 표시된 다섯 항목만 바꿀 수 있습니다.</p>` : ""}<p class="meta">${r ? copy("레이스 셋업 복사", "레이스", r) + copy("퀄리 셋업 복사", "퀄리", q) : copy("셋업 복사", v.purposeName, q)}<span>나머지 항목은 그대로 두세요.</span></p>${two && K.trim.length ? fold("trim", "다섯 항목 계산 보기", trimTable(K.trim)) : ""}`);
};

// ---- 1.5 길
// 앞으로의 길: 추천을 계속 따라 달린 결과가 계산대로 나올 때의 예상(/api/road). 추천을 두 번 더 계산하는 일이라 셋업이나 추천이 달라졌을 때만 묻고, 화면을 다시 그릴 때는 받아 둔 것으로 채운다
let way = {key: "", d: null};
const wayRow = r => `${esc(r.name)} ${sgn(r.d, 2)}${esc(r.unit)}`;
function wayHtml(d) {
  if (!d || !d.steps.length || d.steps.length < 2 && d.end !== "ok") return "";      // 다음 단계를 알 수 없으면(권한 셋업을 이미 달렸을 때처럼) 아무 말도 하지 않는다
  const t = d.total, n = d.steps.length - 1, R = d.rows, good = R.filter(r => r.good).slice(0, 3).map(wayRow), bad = R.filter(r => !r.good).slice(0, 3).map(wayRow);
  const lap = t ? ` · ${n ? "여기까지 " : ""}계산상 ${sgn(t.d, 2)}초 (${Math.abs(t.st) >= .005 ? `직선 ${sgn(t.st, 2)}초, ` : ""}±${t.sd.toFixed(2)})` : "";
  const line = `<p class="way"><b>${n ? `이대로 가면 ${d.end === "ok" ? "" : "적어도 "}${n}단계 더` : "이 변경 뒤에는 더 권할 것이 없을 것으로 보입니다"}</b>${lap}${n && R.length ? ` · ${good[0] || "대신 " + bad[0]}` : ""}</p>`;      // 한 단계뿐일 때의 느낌 변화는 위의 추천에 이미 있다
  if (!n) return line;                                  // 한 단계뿐이면 표는 위의 추천과 같아서 접어 둘 것이 없다
  const item = r => `${esc(r.name)} <span class="nb">${esc(r.frm)} → ${esc(r.to)}</span>${r.part === "quali" ? ` <span class="dim">퀄리 때만</span>` : ""}`;
  const rows = d.steps.map((s, i) => `<tr><td>${i ? `${s.n}단계 (예상)` : "지금 추천"}</td><td>${s.picks.map(item).join(", ")}</td><td class="num">${s.lap ? `${sgn(s.lap.d, 2)}초${i === n ? wide(s.lap.sd) : ""}` : "-"}</td></tr>`).join("");
  return line + fold("road", "앞으로의 길 보기", `<table class="mini ways"><thead><tr><th>단계</th><th>바꿀 것</th><th>여기까지 랩타임${d.steps.some(s => s.picks.some(r => r.part === "quali")) ? " (레이스 기준)" : ""}</th></tr></thead><tbody>${rows}<tr><td>그 뒤</td><td colspan="2">${d.end === "ok" ? "더 권할 것이 없을 것으로 보입니다" : "더 있을 수 있습니다"}</td></tr></tbody></table>
    ${R.length ? `<p class="hint">여기까지: ${[...good, bad.length ? (good.length ? "대신 " : "") + bad.join(", ") : ""].filter(Boolean).join(" · ")}</p>` : ""}<p class="hint">각 단계가 계산대로 나왔을 때의 길입니다. 달린 결과에 따라 달라지고, 한 번에 건너뛰면 맞는지 확인할 수 없습니다.</p>`);
}
async function road() {
  const a = S.advice, v = S.view;
  if (!$("#s-road")) return;
  const key = [S.ver, v.track, v.car, v.purpose, v.skey, S.prefs.method, S.prefs.count, a.n, a.feels, a.skips, a.lap ? a.lap.d.toFixed(2) : "", ...a.picks.map(r => r.k + r.to + (r.part || ""))].join();
  if (key !== way.key) {
    way = {key, d: null};
    const d = await get("/api/road?" + q()).catch(() => null);
    if (way.key !== key) return;                        // 기다리는 사이에 추천이 또 달라졌다. 나중에 물은 쪽이 채운다
    if (d) way.d = d; else way.key = "";                // 받지 못했으면 다음에 그릴 때 다시 묻는다
  }
  const el = $("#s-road");                              // 기다리는 사이에 화면을 다시 그렸으면 새로 생긴 자리다
  if (el && tab === "coach") el.innerHTML = wayHtml(way.d);
}
AFTER.push(road);

// ---- 1.5 여정: 이 트랙에서 같은 차·용도로 달린 셋업을 처음 달린 순서대로. 잇는 선은 견준 셋업, 색은 그 결과
// 점의 높이(high, 위가 빠름)는 엔진이 정한다(history): 견준 셋업의 높이에 잰 차이(verdict.dlap)를 더한 것이라, 잇는 선은 언제나 아래 숫자, 추천 카드의 숫자와 같은 쪽으로 간다
// 차이를 이어 붙인 높이는 그 셋업으로 달린 랩타임이 아니다. 그래서 점 옆에 시간을 적는 것은 레이스뿐이다(거기서는 그 셋업의 평소 랩이다)
// TRIP.at: 트랙·차·용도마다 눌러 둔 셋업(셋업이 늘거나 지금 셋업이 바뀌면 잊는다), key·rows: 추천 화면이 받아 둔 기록과 그 열쇠, wait: 받고 있는 열쇠, hist: 기록 화면에 그린 것(창 크기가 바뀌면 다시 그린다)
const TRIP = {at: {}, key: "", wait: "", rows: [], hist: null};
function journey(el, rows, cur, note = "", tap) {
  const L = rows.filter(r => r.high && r.best).sort((a, b) => a.first - b.first);
  if (L.length < 2) { el.innerHTML = ""; return; }      // 달린 셋업이 둘은 있어야 그린다
  const race = L[0].purpose === "race", what = "연료·타이어 마모 몫을 뺀 평소 랩";
  el.innerHTML = `<section class="card tripc"><h2>셋업 여정 <span class="dim">${note}위로 갈수록 빠름${race ? ` · 점은 ${what}` : ""}</span></h2><div class="trip"></div></section>`;
  const box = el.querySelector(".trip"), fam = [L[0].track, L[0].car, L[0].purpose].join();
  const W0 = Math.max(240, box.clientWidth), gap = Math.max(60, Math.min(130, (W0 - 76) / (L.length - 1))), W = Math.max(W0, 76 + gap * (L.length - 1)), hw = Math.min(gap, 72), top = 12, ph = 56, H = top + ph + 62;
  const hi = Math.max(...L.map(r => r.high)), fast = Math.min(...L.map(r => r.high));
  const y = t => +(top + (hi > fast ? (t - fast) / (hi - fast) : .5) * ph).toFixed(1), x = i => +(38 + gap * i).toFixed(1), at = Object.fromEntries(L.map((r, i) => [r.num, i]));
  const kc = r => { const w = r.verdict && word(r.verdict); return w === "좋아짐" ? "kg" : w === "나빠짐" ? "kb" : "k0"; };
  const T = TRIP.at[fam] || [], sel = T[1] === cur && T[2] === L.length && at[T[0]] != null ? T[0] : at[cur] != null ? cur : L[L.length - 1].num;
  box.innerHTML = `<div class="scroll"><svg${W > W0 ? "" : ' class="fit"'} viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="group" aria-label="셋업 여정">
    ${L.map((r, i) => { const j = r.verdict && r.verdict.dlap != null ? at[r.verdict.ref] : null; return j != null && j !== i ? `<line class="je" x1="${x(j)}" y1="${y(L[j].high)}" x2="${x(i)}" y2="${y(r.high)}"/>` : ""; }).join("")}
    ${L.map((r, i) => `<g class="jn ${kc(r)}" data-trip="${esc(r.num)}" tabindex="0" role="button" aria-pressed="false" aria-label="셋업 ${esc(r.num)}, ${race ? `${what} ${clock(r.high)}, ` : ""}최고 ${clock(r.best)}"><rect class="hit" x="${x(i) - hw / 2 + 2}" y="1" width="${hw - 4}" height="${H - 2}" rx="8"/>${r.num === cur ? `<circle class="cur" cx="${x(i)}" cy="${y(r.high)}" r="9.5"/>` : ""}<circle class="jd${r.n < 2 ? " jo" : ""}" cx="${x(i)}" cy="${y(r.high)}" r="${r.n < 2 ? 4.5 : 5.5}"/>
      ${race ? `<text class="tm${r.high === fast ? " topt" : ""}" x="${x(i)}" y="${y(r.high) + 21}" text-anchor="middle">${clock(r.high)}</text>` : ""}<text class="sn" x="${x(i)}" y="${top + ph + 40}" text-anchor="middle">${esc(r.num)}</text><text x="${x(i)}" y="${top + ph + 55}" text-anchor="middle">${r.verdict && r.verdict.dlap != null ? sgn(r.verdict.dlap, 2) : r.n + "랩"}</text></g>`).join("")}</svg></div>
    <p class="tripd"></p><p class="legend"><span><i class="pt kg"></i>좋아짐</span><span><i class="pt kb"></i>나빠짐</span><span><i class="pt k0"></i>비슷하거나 확실하지 않음</span><span>◯ 지금 셋업</span><span>아래 숫자는 선으로 이은 앞 셋업과 견준 차이(초)</span>${L.some(r => r.n < 2) ? `<span><i class="pt ko"></i>한 랩뿐</span>` : ""}</p>`;
  const show = (n, keep) => {      // keep: 직접 누른 것. 다시 그려도 그 셋업을 보여 주고, 기록 화면에서는 그 카드로 간다
    const r = L[at[n]], v = r.verdict, s = Math.max(0, ...(r.sym || []).filter(q => ["out_slow", "out_mid", "out_fast", "in_rear"].includes(q.k)).map(q => q.sev));      // 뒤 흐름: 탈출 셋과 진입 가운데 가장 큰 것
    if (keep) TRIP.at[fam] = [n, cur, L.length];
    for (const g of box.querySelectorAll(".jn")) g.setAttribute("aria-pressed", g.dataset.trip === n);
    box.querySelector(".tripd").innerHTML = `<b>셋업 ${esc(r.num)}</b> ${race ? `${what} ${clock(r.high)} · 최고(달린 그대로)` : "최고"} ${clock(r.best)} · 깨끗한 랩 ${r.n}개 · 뒤 흐름 ${r.sym ? s > 0 ? lv(s)[0] : "없음" : "-"}<br>${v ? `셋업 ${esc(v.ref)}에서 ${v.changes.length > 3 ? `${v.changes.length}개 항목을 바꿈` : chg(v.changes)} <span class="to">→ <span class="badge ${v.state}">${word(v)}${v.dlap != null ? ` ${sgn(v.dlap)}초` : ""}</span></span>${!v.apart && Math.min(...v.n) < 2 ? ` <span class="dim">한 랩만 달린 쪽이 있어 덜 정확합니다.</span>` : ""}` : "첫 셋업"}`;
    if (keep && tap) tap(n);
  };
  for (const g of box.querySelectorAll(".jn")) { g.onclick = () => show(g.dataset.trip, true); g.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); show(g.dataset.trip, true); } }; }
  show(sel); box.firstChild.scrollLeft = x(at[sel]) - box.clientWidth / 2;      // 셋업이 많아 옆으로 넘치면 고른 셋업이 보이는 데까지 민다
}
// 기록은 랩이 늘거나 셋업·용도가 바뀌거나 다시 계산이 끝났을 때만 받는다(랩이 많으면 0.1초 넘게 걸린다). 매초 받지 않는다
const tripKey = () => { const v = S.view; return [S.total, v.track, v.car, v.purpose, v.skey, !!S.advice && S.advice.state === "calc", S.prefs.bias_quali, S.prefs.bias_race, S.prefs.auto_quali, S.prefs.auto_race, ((S.advice || {}).verdict || {}).state].join(); };
async function trip() {      // 추천 화면: 지금 트랙·차·용도의 여정
  const draw = () => { const v = S.view, e = $("#s-trip"); if (v && e && tab === "coach") journey(e, TRIP.rows.filter(r => r.track === v.track && r.car === v.car && r.purpose === v.purpose), v.num); };
  draw();      // 받아 둔 것으로 먼저 그린다. 화면을 다시 그릴 때마다 깜빡이지 않는다
  const v = S.view, key = v && tripKey();
  if (!v || TRIP.key === key || TRIP.wait === key) return;
  TRIP.wait = key;
  const d = await get("/api/history?track=" + v.track).catch(() => null);
  if (TRIP.wait === key) TRIP.wait = "";
  if (d && S.view && tripKey() === key) { TRIP.key = key; TRIP.rows = d.rows; draw(); }      // 기다리는 사이에 랩이 늘었으면 버린다. 새 열쇠로 다시 받는 중이다
}
function tripH(rows, t) {      // 기록 화면 맨 위: 가장 최근에 달린 차·용도의 여정. 점을 누르면 그 셋업의 카드로 간다. t: 받아 온 트랙
  const h = $("#htrip"), r0 = rows[0], v = S.view; TRIP.hist = [rows, t];
  if (v && !F.car && t === v.track && TRIP.key === tripKey() && rows.length < TRIP.rows.length) TRIP.rows = rows;      // 기록을 뺐다: 랩 수는 그대로라 열쇠가 안 바뀌니, 추천 화면의 여정에서도 여기서 뺀다
  if (!h || !r0) return;
  const same = r => r.car === r0.car && r.purpose === r0.purpose;
  journey(h, rows.filter(same), v && v.track === r0.track && v.car === r0.car && v.purpose === r0.purpose ? v.num : null, rows.every(same) ? "" : `${esc(r0.carName)} · ${r0.purpose === "race" ? "레이스" : "퀄리"} · `,
    n => { const a = main.querySelectorAll("article.rec")[rows.findIndex(r => same(r) && r.num === n)]; if (a) a.scrollIntoView({block: "start"}); });
}
AFTER.push(trip);
addEventListener("resize", () => { if (!S) return; if (tab === "coach") trip(); else if (tab === "history" && sub.history === "list" && TRIP.hist) tripH(...TRIP.hist); });

// ---- 1.5 주행 라인: 코너 그래프에서 두 랩이 지나간 자리를 견준다. 트랙의 끝은 신호에 없어서 "비교할 랩보다" 안쪽인지 바깥쪽인지만 말한다
// 자리가 없는 옛 랩이거나 이웃한 두 칸이 15m 넘게 떨어져 있으면(되감기) 견주지 않는다
const hasLine = (t, n) => !!(t && t.x && t.z && t.x.length >= n && t.z.length >= n && t.x.some(v => v) && !t.x.slice(1, n).some((v, i) => Math.hypot(v - t.x[i], t.z[i + 1] - t.z[i]) > 15));
// 볼 랩의 i번째 자리에서 비교할 랩이 지나간 선까지 가장 가까운 점. 앞뒤 30m 안에서 찾는다. [거리 m, 선의 어느 쪽인지(±1), 그 점의 x, z]
function lineFoot(a, b, n, i) {
  const k = Math.max(1, Math.round(30 / (b.step || 5))); let o = null;
  for (let j = Math.max(1, i - k); j <= Math.min(n - 1, i + k); j++) {
    const x0 = b.x[j - 1], z0 = b.z[j - 1], dx = b.x[j] - x0, dz = b.z[j] - z0, l = dx * dx + dz * dz; if (l < 1e-6) continue;
    const u = Math.max(0, Math.min(1, ((a.x[i] - x0) * dx + (a.z[i] - z0) * dz) / l)), ex = a.x[i] - x0 - u * dx, ez = a.z[i] - z0 - u * dz, d = Math.hypot(ex, ez);
    if (!o || d < o[0]) o = [d, dx * ez - dz * ex > 0 ? 1 : -1, x0 + u * dx, z0 + u * dz];
  }
  return o;
}
// 비교할 랩이 정점 앞뒤 30m에서 도는 방향(±1). 안팎을 이것으로 정하므로 지도가 뒤집혀 있어도 같다
const lineBend = (b, n, ia) => { const k = Math.max(1, Math.round(30 / (b.step || 5))); let s = 0; for (let j = Math.max(1, ia - k); j <= Math.min(n - 2, ia + k); j++) s += (b.x[j] - b.x[j - 1]) * (b.z[j + 1] - b.z[j]) - (b.z[j] - b.z[j - 1]) * (b.x[j + 1] - b.x[j]); return s > 0 ? 1 : -1; };
// 볼 랩(a)이 비교할 랩(b)의 라인에서 옆으로 벗어난 거리(m). +는 이 코너의 바깥쪽. n: 칸 수, ia: 정점의 칸
function side(a, b, n, ia) {
  const t = -lineBend(b, n, ia);
  return Array.from({length: n}, (_, i) => { const f = lineFoot(a, b, n, i); return f ? f[0] * f[1] * t : 0; });
}
const lineWay = v => v > 0 ? "바깥쪽" : "안쪽", lineM = v => Math.abs(v).toFixed(1);
// i번째 칸 앞뒤 30m에서 길이 이 코너(ia)와 반대로 3도 넘게 꺾이면 true: 거기서는 안쪽·바깥쪽이라는 말이 뒤집히므로 쓰지 않는다
const lineOther = (b, n, ia, i) => { const k = Math.max(1, Math.round(30 / (b.step || 5))), st = b.step || 5; let s = 0; for (let j = Math.max(1, i - k); j <= Math.min(n - 2, i + k); j++) s += (b.x[j] - b.x[j - 1]) * (b.z[j + 1] - b.z[j]) - (b.z[j] - b.z[j - 1]) * (b.x[j + 1] - b.x[j]); return s * lineBend(b, n, ia) < -.05 * st * st; };
// 코너 하나를 위에서 본 두 랩의 라인(정점 앞뒤 120m). 네모: 브레이크 시작, 동그라미: 가장 느린 곳, 세모: 풀스로틀
// 제 크기로는 1.5m가 서너 픽셀이라, 볼 랩이 비교할 랩에서 옆으로 벗어난 만큼을 3배로 키워 그린다. 숫자(lat)는 키우지 않은 값이다
function lineView(a, b, one, st, n, W, lat) {
  const ia = Math.round(one.p / st), r = Math.round(120 / st), i0 = Math.max(0, ia - r), i1 = Math.min(n - 1, ia + r), w = Math.min(W, 560), H = Math.round(Math.min(300, w * .75)), pad = 30, A = [], B = [];
  for (let i = i0; i <= i1; i++) { const f = lineFoot(a, b, n, i); B.push([b.x[i], b.z[i]]); A.push(f ? [f[2] + 3 * (a.x[i] - f[2]), f[3] + 3 * (a.z[i] - f[3])] : [a.x[i], a.z[i]]); }
  const xs = [...A, ...B].map(p => p[0]), zs = [...A, ...B].map(p => p[1]), x0 = Math.min(...xs), z0 = Math.min(...zs), bw = Math.max(...xs) - x0 || 1, bh = Math.max(...zs) - z0 || 1, k = Math.min((w - 2 * pad) / bw, (H - 2 * pad) / bh);
  const xy = p => [(w - bw * k) / 2 + (p[0] - x0) * k, (H - bh * k) / 2 + (p[1] - z0) * k], f1 = v => v.toFixed(1);
  const ln = (P, c, wd) => `<path class="ln" style="stroke:var(${c});stroke-width:${wd}" d="M${P.map(p => xy(p).map(f1).join(" ")).join("L")}"/>`;
  // 브레이크 시작은 아래 표와 같은 값이다. 한 랩이라도 그림 밖에서 밟기 시작했으면 둘 다 그리지 않는다(한쪽만 있으면 다른 랩은 안 밟은 것으로 읽힌다). 가장 느린 곳은 이 코너의 구간 안에서, 풀스로틀은 그 뒤에서 찾는다
  const j0 = Math.min(ia, Math.max(i0, Math.round(one.a / st))), j1 = Math.max(ia, Math.min(i1, Math.round(one.b / st))), bi = d => Math.round((one.p - d) / st), sqs = [one.brake, one.brake2].every(d => !d || bi(d) >= i0 && bi(d) <= i1);
  const mk = (t, P, c, brake) => { let m = j0; for (let i = j0; i <= j1; i++) if (t.v[i] < t.v[m]) m = i;
    let th = m; while (th <= i1 && !(t.th[th] > .9)) th++;
    const at = i => xy(P[i - i0]), f = `class="mk" style="fill:var(${c})"`, sq = sqs && brake && at(bi(brake)), dot = at(m), tri = th > m && th <= i1 && at(th);
    return (sq ? `<rect ${f} x="${f1(sq[0] - 4)}" y="${f1(sq[1] - 4)}" width="8" height="8"/>` : "") + `<circle ${f} cx="${f1(dot[0])}" cy="${f1(dot[1])}" r="4.5"/>` + (tri ? `<path ${f} transform="translate(${f1(tri[0])} ${f1(tri[1])})" d="M0 -5.5L5 4H-5Z"/>` : ""); };
  // 달리는 방향: 들어오는 쪽 끝에, 코너의 바깥쪽으로 비켜서 그린다
  const p0 = xy(B[0]), p1 = xy(B[Math.min(2, B.length - 1)]), dir = Math.atan2(p1[1] - p0[1], p1[0] - p0[0]) * 180 / Math.PI, ay = -14 * lineBend(b, n, ia);
  const d = lat[ia], far = lat.slice(i0, i1 + 1).reduce((p, q, j) => Math.abs(q) > Math.abs(p[0]) && !lineOther(b, n, ia, j + i0) ? [q, j + i0] : p, [0, ia]), key = c => `<i class="key" style="border-color:var(${c})"></i>`;
  return `<h3>주행 라인 <span class="dim">위에서 본 T${esc(one.n)}, 정점 앞뒤 120m</span></h3><svg class="ch lview" viewBox="0 0 ${w} ${H}" role="img" aria-label="T${esc(one.n)}를 위에서 본 두 랩의 주행 라인">${ln(B, "--s2", 3)}${ln(A, "--s1", 2)}${mk(b, B, "--s2", one.brake2)}${mk(a, A, "--s1", one.brake)}
    <path class="go" transform="translate(${f1(p0[0])} ${f1(p0[1])}) rotate(${f1(dir)})" d="M2 ${ay}H20M14 ${ay - 5}L20 ${ay}L14 ${ay + 5}"/><line class="sc" x1="12" x2="${f1(12 + 20 * k)}" y1="${H - 10}" y2="${H - 10}"/><text x="${f1(18 + 20 * k)}" y="${H - 6}">20m</text></svg>
    <p class="say">${Math.abs(d) < .5 ? "정점에서 두 랩의 라인은 거의 같습니다(0.5m 안)." : `정점에서 비교할 랩보다 <b>${lineM(d)}m ${lineWay(d)}</b>으로 지나갔습니다.`}${Math.abs(far[0]) >= 1 && far[1] !== ia && Math.abs(far[0] - d) >= .5 ? ` 가장 많이 다른 곳은 정점 ${Math.abs(far[1] - ia) * st}m ${far[1] < ia ? "앞" : "뒤"}(${lineM(far[0])}m ${lineWay(far[0])}).` : ""}</p>
    <p class="legend"><span>${key("--s1")}볼 랩</span><span>${key("--s2")}비교할 랩</span><span>■ 브레이크 시작</span><span>● 가장 느린 곳</span><span>▲ 풀스로틀</span></p>
    <p class="hint">좌우 차이는 3배로 키워 그렸습니다. 0.5m까지는 오차입니다.<br>트랙 가장자리(흰 선)는 게임 신호에 없어 그리지 못합니다.</p>`;
}
// 추천 화면의 코너 상자 아래: 마지막 깨끗한 랩을 최고 랩과 견준 그래프로 간다(그 코너만 크게)
const lineLink = n => (S.laps || []).some(l => l.clean) ? `<p class="meta"><button class="link" data-lap="${S.laps.find(l => l.clean).id}" data-zoom="${esc(n)}">이 코너 그래프 보기</button></p>` : "";
// 손가락으로 누른 그래프의 숫자는 손을 떼도 남긴다. 그래프 밖을 누르거나 화면을 밀면 지운다
let lineSeek = false;      // 코너를 골라서 넘어왔다: 그래프가 그려지면 그 자리로 내린다
const lineTipOff = () => { $("#tip").hidden = true; const x = $("#xh"); if (x) x.setAttribute("visibility", "hidden"); };
addEventListener("pointerdown", e => { if (e.pointerType !== "mouse" && !(e.target.closest && e.target.closest("svg.ch:not(.lview)"))) lineTipOff(); });

// ---- 1.5 질문
// 파크페르메를 쓰는지 한 번만 묻는다. 답은 기록 폴더에 적어 두므로(prefs.asked) 포트나 브라우저가 바뀌어도 다시 묻지 않는다
function ask() {
  const b = $("#s-ask"), p = S.prefs;
  if (!b || p.method !== "split" || p.asked || !S.view || !S.view.setup) return;
  b.innerHTML = `<section class="card ask"><h2>레이스에서 파크페르메(퀄리 뒤 셋업 <span>고정)를</span> 쓰나요?</h2><div class="btns"><button class="btn" data-ask="parc">네, 레이스 기준으로 추천받기</button><button class="btn" data-ask="split">아니요, 지금처럼</button></div><p class="hint">레이스 셋업을 먼저 정하고, 퀄리 때만 바꿀 값을 따로 보여 줍니다. 설정 → 셋업 방식에서 언제든 바꿀 수 있습니다.</p></section>`;
  b.onclick = async e => {
    const to = e.target.dataset.ask, L = [...b.querySelectorAll("button")];
    if (!to) return;
    L.forEach(x => x.disabled = true);                  // 적는 동안에는 눌리지 않는다: 한 번 더 눌러도 두 번 적지 않는다
    const put = (k, v) => post({do: "pref", k, v}).then(o => o.ok, () => false);
    if ((to !== "parc" || await put("method", "parc")) && await put("asked", true)) await tick();      // 설정이 달라졌으니 추천을 다시 그린다. 카드는 그때 사라진다
    else L.forEach(x => x.disabled = false);            // 적지 못했다(프로그램이 꺼져 있다): 카드를 그대로 둔다
  };
}
AFTER.push(ask);

main.addEventListener("toggle", e => { const i = e.target.dataset.fold; if (i) e.target.open ? open.add(i) : open.delete(i); }, true);
addEventListener("resize", () => { if (tab === "history" && sub.history === "corners") chart(); });
tick().then(() => go("coach")); setInterval(() => { if (!busy || Date.now() - busy > 15000) tick(); }, 1000);      // 랩이 많고 PC가 느리면 답이 1초 넘게 걸린다. 요청이 쌓이지 않게 기다린다
