"use strict";
const $ = s => document.querySelector(s), main = $("#main");
const esc = x => String(x ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const clock = s => s == null ? "-" : `${Math.floor(s / 60)}:${(s % 60).toFixed(3).padStart(6, "0")}`;
const sgn = (x, n = 3) => (x > 0 ? "+" : x < 0 ? "−" : "±") + Math.abs(x).toFixed(n);
const dec = x => typeof x === "number" ? x.toFixed(1).replace("-", "−") : esc(x);
const when = t => { const d = new Date(t * 1000); return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
const get = async u => { const r = await fetch(u); if (!r.ok) throw new Error(r.status); return r.json(); };
const post = a => fetch("/api/act", {method: "POST", headers: {"Content-Type": "application/json", "X-Coach": "1"}, body: JSON.stringify(a)}).then(r => r.json());
let S = null, tab = "coach", purpose = "auto", drawn = "", dead = false;
let hist = "", at = null, F = {track: null, car: ""}, B = {track: null, car: null, purpose: null}, open = new Set(), LC = null;
const q = () => purpose === "auto" ? "" : "purpose=" + purpose;
const TEAMS = [["EQ","이퀄(모든 차 동일)"],["476","메르세데스"],["477","페라리"],["478","레드불"],["479","윌리엄스"],["480","애스턴마틴"],["481","알핀"],["482","RB"],["483","하스"],["484","맥라렌"],["485","아우디"],["486","캐딜락"]];
const TRACKS = [[0,"호주 멜버른"],[2,"중국 상하이"],[13,"일본 스즈카"],[3,"바레인"],[29,"사우디 제다"],[30,"마이애미"],[27,"이몰라"],[6,"캐나다"],[5,"모나코"],[4,"스페인 바르셀로나"],[17,"오스트리아"],[7,"영국 실버스톤"],[10,"벨기에 스파"],[9,"헝가리"],[26,"네덜란드 잔드보르트"],[11,"이탈리아 몬차"],[42,"마드리드"],[20,"아제르바이잔 바쿠"],[12,"싱가포르"],[15,"미국 텍사스"],[19,"멕시코"],[16,"브라질"],[31,"라스베이거스"],[32,"카타르"],[14,"아부다비"]];
const en = k => (S.params.find(p => p.k === k) || {}).en || "";
const lv = s => s <= 0 ? ["좋음", "m0"] : s < .35 ? ["조금", "m1"] : s < .8 ? ["꽤 있음", "m2"] : ["심함", "m3"];

async function tick() {
  if (dead) return;
  try {
    const n = await get("/api/state?" + q());
    if (S && S.build !== n.build) return location.reload();
    S = n; lost(false); head();
    if (S.view && S.view.track !== at) {                // 트랙이 바뀌면 기록과 시작 셋업도 그 트랙으로
      if (at != null) { F = {...F, track: null, car: ""}; B = {track: null, car: null, purpose: null}; if (tab === "starts") starts(); }
      at = S.view.track;
    }
    if (tab === "coach") coach(); else if (tab === "corners") corners(false); else if (tab === "settings") signal(); else if (tab === "history" && hist && hist !== histKey()) history();
  }
  catch (e) { lost(true); }
}
let miss = 0;
function lost(x) {
  miss = x ? miss + 1 : 0;
  if (miss > 2) { $("#dot").className = "dot off"; $("#sub").textContent = "프로그램이 꺼져 있습니다. 'F1 셋업 코치'를 다시 실행하세요."; }
}
function head() {
  const v = S.view, r = S.rx, on = r.age != null && r.age < 4;
  $("#dot").className = "dot " + (on ? "on" : r.game ? "warn" : "off");
  $("#title").textContent = v ? v.trackName : "F1 셋업 코치";
  const l = S.live;
  $("#sub").textContent = v ? [v.carName, v.stype, v.off ? (S.live ? "레이스라 받지 않음" : "신호 없음") : on ? (l && l.num && l.status !== 0 ? `${l.num}랩 주행 중` : "차고") : "신호 없음(마지막 주행)"].join(" · ") : on ? "세션에 들어가면 자동으로 시작합니다" : "게임 신호를 기다리는 중";
  $("#lapbar i").style.width = (l ? l.pct * 100 : 0) + "%";
  for (const b of $("#purpose").children) { b.setAttribute("aria-pressed", b.dataset.v === purpose); if (b.dataset.v === "auto") b.textContent = v ? `자동(${v.auto === "race" ? "레이스" : "퀄리"})` : "자동"; }
  $("#purpose").hidden = !S.prefs.race;
  for (const b of $("#rec").children) b.setAttribute("aria-pressed", (b.dataset.v === "1") === !!S.prefs.race);
  for (const b of $("#method").children) b.setAttribute("aria-pressed", b.dataset.v === S.prefs.method);
  const a = $("#alert"); let h = "";
  if (r.bad) h = `<b>게임의 UDP 형식이 ${esc(r.bad)}로 되어 있습니다</b><ol><li>게임 설정 → Telemetry Settings → UDP Format을 2026으로 바꿔 주세요.</li></ol>`;
  else if (!r.open.length) h = `<b>${S.prefs.udp ? "지정한 포트를" : "신호를 받을 포트를 모두"} 다른 프로그램이 쓰고 있습니다</b><ol>${Object.entries(r.blocked).map(([p, n]) => `<li>${esc(p)}번: ${esc(n)}</li>`).join("")}<li>안 쓰는 프로그램을 끄면 바로 연결됩니다. 설정에서 다른 UDP 포트를 지정해도 됩니다.</li></ol>`;
  else if (!on && r.game) h = `<b>게임은 켜져 있는데 신호가 오지 않습니다</b><ol><li>게임 설정 → Telemetry Settings → UDP Telemetry를 <b style="display:inline">On</b>으로 바꾸세요.</li><li>UDP IP Address 127.0.0.1, UDP Port ${S.prefs.udp || 20777}, UDP Format 2026인지 확인하세요.</li><li>메뉴나 일시정지 중에는 신호가 없는 것이 정상입니다.</li></ol>`;
  if (S.app.ready) h += `<b>새 버전 ${esc(S.app.ready)}이 준비됐습니다</b><p>다음에 켤 때 저절로 바뀝니다. 기록은 그대로 있습니다. <button class="link" data-update="1">지금 바꾸기</button></p>`;
  a.hidden = !h; if (a.dataset.h !== h) { a.innerHTML = h; a.dataset.h = h; }
}
const left = r => `<span class="now ${r.done ? "ok" : ""}">${r.done ? "바꿨음" : r.now === r.frm ? "아직 안 바꿈" : `지금 ${esc(r.now)}`}</span>`;
const pickRow = r => `<div class="pick"><div class="top"><div class="nm">${esc(r.name)}<span class="en">${esc(en(r.k))}</span></div><div class="chg"><s>${esc(r.frm)}</s><i>→</i>${esc(r.to)}</div></div>${r.now != null ? left(r) : ""}
  <p>${esc(r.why)}</p><div class="meta">${r.eff.map(e => `<span class="eff">${e.good ? "예상" : "대신"} ${esc(e.name)} <b>${sgn(e.d, 2)}${esc(e.unit)}</b></span>`).join("")}<span>근거: ${esc(r.src)}</span>${r.back ? "" : `<button class="link" data-skip="${esc(r.k)}">이 항목은 빼기</button>`}</div></div>`;

function coach() {
  const key = [S.ver, S.view && S.view.skey, purpose, S.view && S.view.live, S.view && S.view.purpose, S.view && S.view.off, S.view && S.view.track].join();
  if (key === drawn) return; drawn = key;
  if (!S.view) {
    main.innerHTML = `<div class="card"><h2>처음 한 번만 준비하면 됩니다</h2><ol class="how"><li>게임 설정 → Telemetry Settings에서 <b>UDP Telemetry</b>를 <b>On</b>으로 바꿉니다.</li><li>평소처럼 트랙에 나가 2~3랩을 달립니다. 트랙, 차, 이퀄·논이퀄, 셋업은 자동으로 알아냅니다.</li><li>여기 나온 대로 셋업을 바꾸고 다시 2~3랩을 달리면, 좋아졌는지 비교하고 다음 추천을 냅니다.</li></ol>${S.pro ? `<p class="note">달리기 전에 '시작 셋업'에서 트랙별 셋업을 볼 수 있습니다.</p>` : `<p class="note">셋업은 쓰시던 것 그대로 시작하면 됩니다.</p>`}</div>`; return;
  }
  const a = S.advice, v = S.view, need = v.purpose === "quali" ? 2 : 3;
  let c = "";
  const P = a.plan, laps2 = `${need}~${need + 1}랩`;
  if (a.state === "plan") c = P.rows.length
    ? `<p class="hint">${P.done === P.rows.length ? `다 바꾸셨습니다. ${laps2}을 달리면 결과를 비교합니다.` : `${P.rows.length}개 중 ${P.done}개를 바꾸셨습니다. 다 바꾸고 달릴 때까지 이 추천은 그대로 남아 있습니다.`}</p>${P.rows.map(pickRow).join("")}${P.other.length ? `<p class="note">추천에 없던 변경: ${P.other.map(r => `${esc(r.name)} ${esc(r.frm)}→${esc(r.now)}`).join(", ")}</p>` : ""}`
    : `<p class="big">${a.base === "good" ? "방금 탄 셋업을 좋은 셋업으로 기억했습니다" : "방금 탄 셋업에서는 바꿀 것을 찾지 못했습니다"}</p><p class="hint">지금 바꾸신 셋업으로 ${laps2}을 달리면 결과를 비교합니다.</p>`;
  else if (!v.setup) c = `<p class="big">셋업 신호를 기다리는 중입니다</p><p class="hint">관전 중이거나 막 들어왔을 때는 내 셋업이 오지 않습니다. 차고에 들어가면 자동으로 시작합니다.</p>`;
  else if (a.state === "wait") c = `<p class="big">이 셋업으로 ${need}~${need + 1}랩을 달려 주세요</p><p class="hint">트랙 이탈이나 아웃랩은 세지 않습니다.${a.before ? ` 바로 전 셋업(${clock(a.before.best)})과 비교해 드립니다.` : ""}</p>`;
  else if (a.state === "good") c = `<p class="big">좋은 셋업으로 기억했습니다</p><p class="hint">'시작 셋업'에 나오${S.pro ? "고, 이 차로 다른 트랙을 탈 때 시작 셋업을 맞추는 데도 씁" : ""}니다. 더 고쳐 보려면 '이 셋업 좋음'을 다시 눌러 취소하세요.</p>`;
  else if (a.state === "ok") c = `<p class="big">${(a.feels || []).length ? "고르신 문제에 맞는 안전한 변경을 찾지 못했습니다" : "지금은 바꿀 것이 없습니다"}</p><p class="hint">${(a.feels || []).length ? "다른 느낌을 같이 고르거나, 취소하고 다시 골라 보세요." : (S.symptoms || []).some(x => x.sev > .6) ? `남은 문제는 '${esc(S.symptoms.find(x => x.sev > .6).name)}'입니다. 이것을 줄이면 다른 쪽을 더 잃을 것으로 보여 권하지 않지만, 그래도 고치고 싶으면 '타 보니 어땠나요?'에서 골라 주세요.` : a.gap > .1 && a.real != null ? `${esc(a.gapname)}보다 ${a.real.toFixed(2)}초 느리지만, 지금 자료로는 확실히 좋아질 변경을 찾지 못했습니다. 느낌을 눌러 주면 그쪽으로 다시 찾습니다.` : "느낌이 다르면 '타 보니 어땠나요?'에서 골라 주세요. 그 문제를 기준으로 다시 찾습니다."}</p>`;
  else c = (a.state === "revert" ? `<p class="hint">방금 바꾼 것이 더 나빴습니다. 아래처럼 되돌리${a.picks.some(p => !p.back) ? "고, 나머지는 새로 해 볼 것입니다" : "세요"}.</p>` : `<p class="hint">이대로 바꾸고 ${need}~${need + 1}랩을 달리면 결과를 비교합니다.</p>`) + a.picks.map(pickRow).join("");
  if (v.off) c = `<p class="note off">지금은 레이스라 기록하지 않습니다. ${S.run ? "아래는 마지막 퀄리 셋업의 추천입니다." : "퀄리에 들어가면 다시 받습니다."}${v.stype.startsWith("연습") || v.stype.includes("연습") ? " 연습이라도 기름을 5랩보다 많이 실으면 레이스로 봅니다." : ""}</p>` + (a.state === "wait" ? "" : c);
  if (v.fresh) c = `<p class="note off">이 트랙은 처음이라 추천을 새로 시작합니다. 다른 트랙의 추천은 '기록'에 그대로 있습니다.</p>` + c;
  const old = a.state === "wait" && P ? `<section class="card"><h2>지난 추천</h2><p class="hint">${when(P.ts)}${P.best ? `, ${clock(P.best)}를 달린` : ""} ${esc(P.purpose)} 셋업 기준입니다. 지금 셋업과는 다른 셋업입니다.</p><table><tbody>${P.rows.map(r => `<tr><td>${esc(r.name)}</td><td class="num">${esc(r.frm)} → <b>${esc(r.to)}</b></td><td class="dim">지금 ${esc(r.now)}</td></tr>`).join("")}</tbody></table></section>` : "";
  const past = (S.past || []).length ? `<section class="card"><h2>이 트랙의 이전 추천</h2><table><tbody>${S.past.map(x => `<tr><td class="dim">${when(x.ts)}${x.best ? `<br>${clock(x.best)}` : ""}</td><td>${x.picks.map(r => `${esc(r.name)} ${esc(r.frm)}→${esc(r.to)}`).join(", ")}</td></tr>`).join("")}</tbody></table></section>` : "";
  const alts = (S.alts || []).map(x => `<div><b>${esc(x.name)}</b> <span>${x.picks.map(p => `${esc(p.name)} ${esc(p.frm)}→${esc(p.to)}`).join(", ")}</span></div>`).join("");
  const nm = Object.fromEntries(S.params.map(p => [p.k, p.name]));
  const skips = (a.skips || []).length ? `<div class="meta"><span>추천에서 뺀 항목:</span>${a.skips.map(k => `<button class="link" data-skip="${esc(k)}">${esc(nm[k])} 다시 넣기</button>`).join("")}</div>` : "";
  const R = a.verdict, words = {good: "좋아졌습니다", bad: "나빠졌습니다", same: "차이가 뚜렷하지 않습니다"};
  const ver = R ? `<section class="card"><h2>방금 바꾼 결과</h2><p><span class="badge ${R.state}">${words[R.state]}</span></p><p class="hint">${R.changes.map(x => `${esc(x.name)} ${esc(x.frm)}→${esc(x.to)}`).join(", ")} (${R.n[0]}랩과 ${R.n[1]}랩 비교)</p>
    <table><tbody>${R.dlap != null ? `<tr><td>랩타임</td><td class="num">${sgn(R.dlap)}초</td></tr>` : ""}${R.rows.filter(r => r.a != null).map(r => `<tr><td>${esc(r.name)}</td><td class="num">${dec(r.a)}${esc(r.unit)} → ${dec(r.b)}${esc(r.unit)}</td></tr>`).join("")}</tbody></table></section>` : "";
  const fe = new Set(a.feels || []), run0 = S.run;
  const feel = !v.setup ? "" : `<section class="card"><h2>${a.state === "wait" ? "고치고 싶은 것이 있나요?" : "타 보니 어땠나요?"}</h2><p class="hint">${a.state === "wait" ? "달리기 전이라도 고르면 바로 추천합니다." : a.state === "plan" ? "바꾸기 전, 방금 탄 셋업의 느낌을 골라 주세요." : "고른 것을 가장 먼저 고칩니다."} 여러 개를 골라도 되고, 다시 누르면 취소됩니다.</p>
    ${S.feels.map(g => `<div class="fg" role="group" aria-label="${esc(g.name)}"><span>${esc(g.name)}</span><div class="feel">${g.items.map(x => `<button data-feel="${x.k}" aria-pressed="${fe.has(x.k)}">${esc(x.name)}</button>`).join("")}</div></div>`).join("")}
    ${run0 ? `<div class="fg"><span>전체</span><div class="feel"><button data-feel="good" aria-pressed="${fe.has("good")}">이 셋업 좋음</button></div></div>` : ""}</section>`;
  const sy = (S.symptoms || []).filter(x => x.sev > 0), run = S.run;
  const right = run ? `<section class="card"><h2>${a.state === "plan" ? "방금 탄 셋업의 상태" : "이 셋업의 상태"}</h2><div class="tile"><div><span>최고 랩</span><b>${clock(run.best)}</b></div><div><span>쓴 랩</span><b>${run.n}</b></div>${run.vmax ? `<div><span>최고 속도</span><b>${Math.round(run.vmax)}</b></div>` : ""}${run.brk ? `<div><span>제동 300→200</span><b>${run.brk.toFixed(0)}m</b></div>` : ""}${run.wearR ? `<div><span>랩당 마모 앞/뒤</span><b>${run.wearF.toFixed(1)} / ${run.wearR.toFixed(1)}%</b></div>` : ""}</div>
    ${sy.length ? sy.map(x => { const [w, m] = lv(x.sev); return `<div class="sym"><div class="r"><span>${esc(x.name)}</span><span class="lv">${w}</span></div><div class="meter"><i class="${m}" style="width:${Math.max(6, Math.min(100, x.sev / 1.2 * 100))}%"></i></div><small>${x.v == null ? "직접 고르신 것" : `${dec(x.v)}${esc(x.unit)}`}${x.v != null && x.ok != null ? ` (기준 ${dec(x.ok)}${esc(x.unit)})` : ""}${x.corners.length ? ` · ${x.corners.map(c => "T" + esc(c.n)).join(", ")}` : ""}${x.felt && x.v != null ? " · 직접 고르신 것" : ""}</small></div>`; }).join("") : `<p class="hint">기준을 넘은 문제가 없습니다.</p>`}</section>` : "";
  const race = S.race ? `<section class="card"><h2>레이스 때 바꿀 값</h2><p class="hint">시작 셋업에 든 파크페르메 셋업이 이 트랙에서 바꾸는 만큼을 지금 셋업에 적용했습니다.</p>${S.race.rows.length ? `<p class="big">${esc(S.race.title)}</p><p>${S.race.rows.map(r => `${esc(r.name)} ${esc(r.frm)}→${esc(r.to)}`).join(", ")}</p>` : `<p class="big">그대로 사용</p>`}</section>` : "";
  const laps = (S.laps || []).length ? `<section class="card"><h2>${a.state === "plan" ? "방금 탄 셋업으로 달린 랩" : "이 셋업으로 달린 랩"}</h2><div class="scroll"><table><thead><tr><th>랩</th><th class="num">시간</th><th class="num">차이</th><th>타이어</th><th></th></tr></thead><tbody>${S.laps.map(l => `<tr${l.clean ? "" : ' class="dim"'}><td>${l.num}</td><td class="num">${clock(l.ms / 1000)}</td><td class="num">${l.clean && l.d != null ? (l.d ? sgn(l.d) : "최고") : ""}</td><td>${esc(l.tyre)}${l.age != null ? ` ${l.age}랩` : ""}</td><td>${esc(l.why)}</td></tr>`).join("")}</tbody></table></div></section>` : "";
  const foc = document.activeElement && document.activeElement.dataset && document.activeElement.dataset.feel;
  main.innerHTML = `<div class="cols"><div class="stack"><section class="card"><h2>${esc(v.purposeName)} 추천</h2>${c}${alts ? `<div class="alts"><span>다른 방향</span>${alts}</div>` : ""}${(a.note || []).map(n => `<p class="note">${esc(n)}</p>`).join("")}${skips}</section>${old}${ver}</div><div class="stack">${feel}${right}${race}${laps}${past}</div></div>`;
  if (foc) { const b = main.querySelector(`[data-feel="${foc}"]`); if (b) b.focus({preventScroll: true}); }
}

// ---- 코너
async function corners(force) {
  const key = "c" + [S && S.ver, S && S.view && S.view.skey, purpose].join();
  if (!force && key === drawn) return; drawn = key;
  const d = await get("/api/corners?" + q());
  if (tab !== "corners") return;
  if (!d.rows) { main.innerHTML = `<div class="card"><h2>아직 랩이 없습니다</h2><p class="hint">한 랩을 끝까지 달리면 코너별로 보여 드립니다.</p></div>`; return; }
  const cell = x => x ? `<span class="st ${x.s > .6 ? "b" : x.s > 0 ? "a" : ""}">${dec(x.v)}°${x.s > 0 ? ` ${lv(x.s)[0]}` : ""}</span>` : `<span class="dim">-</span>`;
  main.innerHTML = `<div class="stack"><section class="card"><h2>속도 비교</h2>${d.ref ? `<div class="legend"><span><i style="border-color:var(--s1)"></i>지금 셋업 ${clock(d.ms / 1000)}</span><span><i style="border-color:var(--s2)"></i>${esc(d.how)} ${clock(d.refms / 1000)}</span></div>` : `<p class="hint">지금 셋업 ${clock(d.ms / 1000)}. 다른 셋업 기록이 생기면 겹쳐 보여 드립니다.</p>`}<div id="ch"></div>${d.ref && d.refsetup.length ? `<p class="hint">비교 셋업과 다른 값: ${d.refsetup.map(r => `${esc(r.name)} ${esc(r.a)} (비교 ${esc(r.b)})`).join(", ")}</p>` : ""}</section>
  <section class="card"><h2>코너별 상태</h2><p class="hint">${d.n}랩의 중간값입니다. 미끄럼과 밀림은 각도이고, 색이 있는 칸이 기준을 넘은 곳입니다.</p><div class="scroll"><table><thead><tr><th>코너</th><th class="num">최저 속도</th><th class="num">시간 차이</th><th>진입 뒤 미끄럼</th><th>진입 앞 밀림</th><th>중간 앞 밀림</th><th>탈출 뒤 미끄럼</th><th class="num">카운터 스티어</th><th class="num">풀스로틀까지</th></tr></thead><tbody>${d.rows.map(r => `<tr><td>T${esc(r.n)} <span class="dim">${esc(r.cn)}</span></td><td class="num">${r.vmin}${r.dv != null && r.dv ? ` <span class="dim">(${sgn(r.dv, 0)})</span>` : ""}</td><td class="num">${r.dt == null ? "-" : sgn(r.dt)}</td><td>${cell(r.sev.in)}</td><td>${cell(r.sev.us)}</td><td>${cell(r.sev.mid)}</td><td>${cell(r.sev.out)}</td><td class="num">${r.cs ? r.cs.toFixed(2) + "초" : "-"}</td><td class="num">${r.thr}m</td></tr>`).join("")}</tbody></table></div></section></div>`;
  const [a, b] = await Promise.all([get("/api/trace?id=" + d.lap), d.ref ? get("/api/trace?id=" + d.ref) : null]);
  LC = {a, b, rows: d.rows}; chart();
}
function chart() {
  const el = $("#ch"); if (!el || !LC || !LC.a || !LC.a.v) return;
  const {a, b, rows} = LC, W = Math.max(520, el.clientWidth), H1 = 230, H2 = b && b.t ? 96 : 0, L = 40, R = 10, T = 20, n = a.v.length, st = a.step;
  const x = i => L + (W - L - R) * i / (n - 1), mx = Math.ceil(Math.max(...a.v, ...(b ? b.v : [0])) / 50) * 50, y = v => T + (H1 - T - 8) * (1 - (v - 50) / (mx - 50));
  const path = (v, f) => v.map((q, i) => (i ? "L" : "M") + x(i).toFixed(1) + " " + f(q).toFixed(1)).join("");
  let s = "";
  for (let v = 50; v <= mx; v += 50) s += `<line class="gl" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
  let last = -99; for (const r of rows) { const px = x(r.p / st); s += `<line class="gl" x1="${px}" x2="${px}" y1="${T}" y2="${H1 + H2}"/>`; if (px - last > 22) { s += `<text x="${px}" y="12" text-anchor="middle">T${esc(r.n)}</text>`; last = px; } }
  let dl = null, y2;
  if (H2) {
    dl = a.t.map((t, i) => (t - b.t[Math.min(i, b.t.length - 1)]) / 1000);
    const m = Math.max(.1, ...dl.map(Math.abs)); y2 = v => H1 + H2 / 2 + 6 - v / m * (H2 / 2 - 14);
    s += `<line class="gl" style="stroke:var(--line2)" x1="${L}" x2="${W - R}" y1="${y2(0)}" y2="${y2(0)}"/><text x="${L - 6}" y="${y2(0) + 4}" text-anchor="end">0</text><text x="${L - 6}" y="${y2(m) + 4}" text-anchor="end">+${m.toFixed(1)}</text><text x="${L - 6}" y="${y2(-m) + 4}" text-anchor="end">−${m.toFixed(1)}</text>`;
    s += `<path class="ln" d="${path(b.v.slice(0, n), y)}" style="stroke:var(--s2)"/>`;
  }
  s += `<path class="ln" d="${path(a.v, y)}" style="stroke:var(--s1)"/>`;
  if (H2) s += `<path class="ln" d="${path(dl, y2)}" style="stroke:var(--soft)"/><text x="${W - R}" y="${H1 + H2 + 14}" text-anchor="end">비교 랩과의 시간 차이(초), 위로 갈수록 느림</text>`;
  el.innerHTML = `<svg class="ch" viewBox="0 0 ${W} ${H1 + H2 + 18}" role="img" aria-label="거리별 속도(km/h) 그래프. 같은 내용이 아래 표에 있습니다.">${s}<line id="xh" class="gl" style="stroke:var(--soft)" y1="${T}" y2="${H1 + H2}" visibility="hidden"/></svg>`;
  const svg = el.firstChild, tip = $("#tip"), xh = $("#xh");
  svg.onpointermove = e => {
    const r = svg.getBoundingClientRect(), i = Math.max(0, Math.min(n - 1, Math.round(((e.clientX - r.left) * W / r.width - L) / (W - L - R) * (n - 1))));
    xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.setAttribute("visibility", "visible");
    const c = rows.reduce((p, q) => Math.abs(q.p - i * st) < Math.abs(p.p - i * st) ? q : p, rows[0]);
    tip.innerHTML = `<b>${i * st}m</b> (T${esc(c.n)} 근처)<br>지금 ${Math.round(a.v[i])} km/h, 스로틀 ${Math.round(a.th[i] * 100)}%, 뒤 미끄럼 ${a.sr[i].toFixed(1)}°${dl ? `<br>비교 ${Math.round(b.v[i])} km/h, 스로틀 ${Math.round(b.th[i] * 100)}%, 뒤 미끄럼 ${b.sr[i].toFixed(1)}°<br>시간 차이 ${sgn(dl[i])}초` : ""}`;
    tip.hidden = false; const w = tip.offsetWidth; tip.style.left = Math.min(innerWidth - w - 8, e.clientX + 14) + "px"; tip.style.top = Math.max(8, e.clientY - tip.offsetHeight - 12) + "px";
  };
  svg.onpointerleave = () => { tip.hidden = true; xh.setAttribute("visibility", "hidden"); };
}

// ---- 기록
async function history() {
  const v = S && S.view, cur = v ? v.track : null, t = F.track ?? cur;
  const d = await get("/api/history" + (t == null ? "" : "?track=" + t));
  if (tab !== "history") return;
  hist = histKey();
  if (!d.maps.length) { main.innerHTML = `<div class="card"><h2>트랙별 기록</h2><p class="hint">아직 기록이 없습니다. 퀄리나 연습에서 한 랩을 끝까지 달리면 그 트랙 이름으로 저장됩니다.</p></div>`; return; }
  const maps = cur == null || d.maps.some(m => m.track === cur) ? d.maps : [{track: cur, trackName: v.trackName, laps: 0}, ...d.maps];
  const m = maps.find(m => m.track === t) || maps[0];
  const cars = [...new Map(d.rows.map(r => [r.car, r.carName]))], rows = d.rows.filter(r => !F.car || r.car === F.car), race = rows.some(r => r.purpose === "race");
  const w = {good: "좋아짐", bad: "나빠짐", same: "비슷"}, chg = L => L.map(c => `${esc(c.name)} ${esc(c.frm)}→${esc(c.to)}`).join(", "), n = race ? 8 : 7;
  main.innerHTML = `<div class="stack"><section class="card"><h2>트랙별 기록</h2><p class="hint">트랙마다 따로 저장됩니다. 고르면 그 트랙의 기록만 나옵니다.</p>
  <div class="maps">${maps.map(x => `<button data-map="${x.track}" aria-pressed="${x.track === m.track}"><b>${esc(x.trackName)}</b><span class="t">${x.best ? clock(x.best / 1000) : "-"}</span><span>${x.laps ? `셋업 ${x.sets}개, ${x.laps}랩` : "아직 기록 없음"}</span><span>${x.track === cur ? "지금 트랙" : when(x.ts).split(" ")[0]}</span></button>`).join("")}</div></section>
  <section class="card"><h2>${esc(m.trackName)}</h2>${rows.length ? `<p class="hint">셋업을 바꿀 때마다 한 줄입니다. 결과는 바로 전 셋업과 비교한 것입니다.</p>${cars.length > 1 ? `<div class="filters"><label>차<select id="fc"><option value="">전체</option>${cars.map(([k, x]) => `<option value="${esc(k)}"${k === F.car ? " selected" : ""}>${esc(x)}</option>`).join("")}</select></label></div>` : ""}
  <div class="scroll"><table><thead><tr><th>날짜</th><th>차</th>${race ? "<th>용도</th>" : ""}<th class="num">최고 랩</th><th class="num">랩</th><th>바꾼 것</th><th>결과</th><th></th></tr></thead><tbody>${rows.map((r, i) => { const x = r.verdict, id = r.track + r.car + r.purpose + r.skey, on = open.has(id);
    return `<tr><td>${when(r.ts)}</td><td>${esc(r.carName)}</td>${race ? `<td>${r.purpose === "race" ? "레이스" : "퀄리"}</td>` : ""}<td class="num">${clock(r.best)}</td><td class="num">${r.n}/${r.all}</td><td>${x ? chg(x.changes) : '<span class="dim">첫 셋업</span>'}</td><td>${x ? `<span class="badge ${x.state}">${w[x.state]}</span>${x.dlap != null ? ` <span class="dim">${sgn(x.dlap)}초</span>` : ""}` : ""}${r.feels.length ? `<div class="dim">${r.feels.map(esc).join(", ")}</div>` : ""}</td><td><button class="link" data-open="${i}" aria-expanded="${on}">${on ? "접기" : "자세히"}</button></td></tr>${on ? `<tr><td colspan="${n}"><dl class="more"><dt>셋업</dt><dd>${S.params.map(p => `${esc(p.name)} <b>${esc(r.setup[p.k])}</b>`).join(" · ")}</dd>${r.picks.length ? `<dt>추천</dt><dd>${chg(r.picks)}</dd>` : ""}<dt>랩</dt><dd>${r.laps.map(l => l.clean ? `<b>${clock(l.ms / 1000)}</b>` : `<span class="dim">${clock(l.ms / 1000)} (${esc(l.why)})</span>`).join(", ")}</dd></dl><button class="link" data-hide="${i}">이 기록 빼기</button></td></tr>` : ""}`; }).join("")}</tbody></table></div>` : `<p class="hint">이 트랙은 아직 기록이 없습니다. 퀄리나 연습에서 한 랩을 끝까지 달리면 여기에 저장됩니다.</p>`}</section></div>`;
  main.querySelectorAll("[data-map]").forEach(b => b.onclick = async () => { F.track = +b.dataset.map; F.car = ""; await history(); const x = main.querySelector(`[data-map="${F.track}"]`); if (x) x.focus({preventScroll: true}); });
  if ($("#fc")) $("#fc").onchange = e => { F.car = e.target.value; history(); };
  main.querySelectorAll("[data-open]").forEach(b => b.onclick = () => { const r = rows[b.dataset.open], id = r.track + r.car + r.purpose + r.skey; open.has(id) ? open.delete(id) : open.add(id); history(); });
  main.querySelectorAll("[data-hide]").forEach(b => b.onclick = async () => { const r = rows[b.dataset.hide]; if (b.dataset.sure) { await post({do: "hide", track: r.track, car: r.car, purpose: r.purpose, skey: r.skey}); history(); } else { b.dataset.sure = 1; b.textContent = "한 번 더 누르면 추천 계산에서 뺍니다"; } });
}
const histKey = () => [S.total, S.view && S.view.track].join();

// ---- 시작 셋업
async function starts() {
  const v = S && S.view;
  if (B.track == null) B = {track: v ? v.track : 4, car: v ? v.car : "EQ", purpose: v ? v.purpose : "quali"};
  const d = await get(`/api/starts?track=${B.track}&car=${B.car}&purpose=${B.purpose}`);
  if (tab !== "starts") return;
  const o = (L, x) => L.map(([k, n]) => `<option value="${esc(k)}"${String(k) === String(x) ? " selected" : ""}>${esc(n)}</option>`).join(""), first = d.rows[0];
  main.innerHTML = `<div class="card"><h2>시작 셋업</h2>${first ? `<p class="hint">이 중 하나로 시작해 2~3랩을 달리면 추천이 나옵니다.${d.rows.length > 1 ? " 굵은 숫자는 맨 왼쪽 셋업과 다른 값입니다." : ""}</p>` : ""}<div class="filters"><label>트랙<select id="bt">${o(TRACKS, B.track)}</select></label><label>차<select id="bc">${o(TEAMS.map(([k, n]) => [k, k === "EQ" ? n : "논이퀄 " + n]), B.car)}</select></label><label>용도<select id="bp">${o([["quali", "퀄리"], ["race", "레이스"]], B.purpose)}</select></label></div>
  ${first ? `<div class="scroll"><table class="setups"><thead><tr><th></th>${d.rows.map(r => `<th><span class="tag">${esc(r.tag)}</span><b>${esc(r.name)}</b>${esc(r.note)}${r.title ? `<br>퀄리에서 바꿀 값: ${esc(r.title)}` : ""}</th>`).join("")}</tr></thead><tbody>${S.params.map(p => `<tr><td>${esc(p.name)}<br><span class="dim">${esc(p.en)}</span></td>${d.rows.map((r, i) => `<td class="${i && r.s[p.k] !== first.s[p.k] ? "diff" : ""}">${p.step < 1 ? r.s[p.k].toFixed(1) : r.s[p.k]}</td>`).join("")}</tr>`).join("")}</tbody></table></div>${S.pro ? `<p class="note">표에 없는 값은 모두 같습니다: 앞 캠버 −3.5, 뒤 캠버 −2.0, 앞 토 0.00, 뒤 토 0.10, 엔진 브레이크와 브레이크 압력은 쓰던 값.</p>` : ""}` : `<p class="hint">이 트랙과 차로 달린 셋업이 아직 없습니다. 쓰시던 셋업으로 2~3랩을 달리면 가장 빨랐던 셋업이 여기에 남습니다.</p>`}</div>`;
  for (const [i, k] of [["bt", "track"], ["bc", "car"], ["bp", "purpose"]]) $("#" + i).onchange = e => { B[k] = e.target.value; starts(); };
}

// ---- 배운 것
async function learned() {
  const d = await get("/api/learned" + (F.lc ? "?car=" + F.lc : ""));
  if (tab !== "learned") return;
  const ms = Object.keys(d.metrics), short = {out_slow: "저속 탈출 뒤 미끄럼", out_mid: "중속 탈출 뒤 미끄럼", out_fast: "고속 뒤 미끄럼", in_rear: "진입 뒤 불안", in_us: "진입 앞 밀림", mid_us_slow: "저속 앞 밀림", mid_us_mid: "중속 앞 밀림", mid_us_fast: "고속 앞 밀림", brk: "제동 거리(m)", top: "최고 속도 손해(km/h)", lap: "랩타임(초)"};
  const car = d.cars.length ? `<div class="filters"><label>차<select id="lc">${d.cars.map(([k, n]) => `<option value="${esc(k)}"${k === d.car ? " selected" : ""}>${esc(n)}</option>`).join("")}</select></label></div>` : "";
  const cell = (x, m) => { const z = Math.abs(x.v) / (x.sd || 1), w = m === "lap" ? 3 : 2; return z < .8 && x.moved < .25 ? `<span class="dim">${m === "lap" ? "모름" : "·"}</span>` : `${x.moved >= .25 ? "<b>" : ""}${sgn(x.v, w)}${x.moved >= .25 ? "</b>" : ""}`; };
  const T = {pace: "랩타임(초)", vmax: "최고 속도", out_slow: "저속 탈출 미끄럼", out_mid: "중속 탈출 미끄럼", out_fast: "고속 미끄럼", in_rear: "진입 불안", mid_us_slow: "저속 밀림", mid_us_mid: "중속 밀림", mid_us_fast: "고속 밀림", brk: "제동 거리(m)", wearF: "앞 마모", wearR: "뒤 마모"};
  main.innerHTML = `<div class="stack"><section class="card"><h2>항목별 효과: ${esc(d.carName)}</h2><p class="hint">한 칸 올렸을 때의 변화입니다(+는 나빠짐). 굵은 숫자는 이 차로 직접 달리며 고쳐진 값, 나머지는 게임에서 잰 값과 일반적인 경향입니다. 지금까지 셋업 비교 ${d.obs}번(전체 ${d.all}번)으로 배웠습니다.</p>${car}<div class="scroll"><table><thead><tr><th>항목 (한 칸)</th>${ms.map(m => `<th class="num">${short[m]}</th>`).join("")}</tr></thead><tbody>${d.rows.map(r => `<tr><td>${esc(r.name)} <span class="dim">+${esc(r.step)}</span></td>${ms.map(m => `<td class="num">${cell(r.eff[m], m)}</td>`).join("")}</tr>`).join("")}</tbody></table></div></section>
  <section class="card"><h2>차마다 다른 성향</h2><p class="hint">같은 트랙을 다른 차로도 달리면, 셋업 차이를 뺀 차 자체의 차이를 보여 줍니다(다른 차 평균 대비).</p>${d.traits.some(t => t.n) ? `<div class="scroll"><table><thead><tr><th>차</th><th class="num">비교한 트랙</th>${Object.values(T).map(n => `<th class="num">${n}</th>`).join("")}</tr></thead><tbody>${d.traits.filter(t => t.n).map(t => `<tr><td>${esc(t.name)}</td><td class="num">${t.n}</td>${Object.keys(T).map(m => `<td class="num">${t.d[m] == null ? "-" : sgn(t.d[m], m === "vmax" ? 0 : 2)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : `<p>아직 비교할 기록이 없습니다. 같은 트랙을 두 가지 차로 2랩 이상씩 달리면 나옵니다.</p>`}</section></div>`;
  if ($("#lc")) $("#lc").onchange = e => { F.lc = e.target.value; learned(); };
}

// ---- 설정
function signal() {
  const el = $("#sig"), r = S.rx; if (!el) return;
  const h = `<tr><td>상태</td><td>${r.age != null && r.age < 4 ? `받는 중 (${r.port}번 포트)` : "신호 없음"}</td></tr><tr><td>듣고 있는 포트</td><td>${r.open.join(", ") || "없음"}</td></tr>${Object.entries(r.blocked).map(([k, n]) => `<tr><td>못 여는 포트</td><td>${esc(k)} (${esc(n)} 사용 중)</td></tr>`).join("")}${r.errors ? `<tr><td>해석 오류</td><td>${r.errors}번: ${esc(r.error)}</td></tr>` : ""}`;
  if (el.dataset.h !== h) { el.innerHTML = h; el.dataset.h = h; }
}
function settings() {
  const p = S.prefs;
  const rng = (k, n) => `<div class="set"><b>${n}</b><div class="rng"><span>안정</span><input type="range" min="-1" max="1" step="0.1" value="${p[k]}" data-pref="${k}" aria-label="${n}"><span>속도</span></div></div>`;
  main.innerHTML = `<div class="cols"><section class="card"><h2>추천 방식</h2>${rng("bias_quali", "퀄리에서 무엇을 먼저 볼까요")}${rng("bias_race", "레이스에서 무엇을 먼저 볼까요")}<div class="set"><b>한 번에 바꿀 항목 수</b><div class="seg" id="cnt" style="justify-self:start">${[1, 2, 3].map(n => `<button data-n="${n}" aria-pressed="${p.count === n}">${n}개</button>`).join("")}</div><p class="hint">1개면 무엇이 효과였는지 정확히 배우고, 3개면 빨리 바뀝니다.</p></div></section>
  <div class="stack"><section class="card"><h2>게임 신호</h2><table><tbody id="sig"></tbody></table>
  <form class="set" id="udp"><label for="port"><b>UDP 포트</b></label><div class="port"><input id="port" type="text" inputmode="numeric" maxlength="5" autocomplete="off" placeholder="자동" value="${p.udp || ""}" aria-describedby="porthint portmsg"><button class="btn">저장</button><button class="btn" type="button" id="auto"${p.udp ? "" : " disabled"}>자동으로</button></div><p id="portmsg" class="msg" role="status"></p>
  <p class="hint" id="porthint">게임의 UDP Port와 같은 번호를 넣으세요. 비워 두면 자동으로 20777, 20778, 20779를 같이 듣습니다.</p></form>
  <p class="note">게임의 포트를 20777에서 바꾸면 SimHub처럼 20777을 쓰는 프로그램은 신호를 못 받습니다. SimHub와 같이 쓸 때는 게임은 그대로 두고, SimHub가 신호를 넘겨주는 포트를 여기에 넣으세요.</p></section>
  <section class="card"><h2>기록 파일</h2><p class="hint">모든 기록은 이 PC에만 저장되고 밖으로 보내지 않습니다. 저장한 랩 ${S.total}개.</p><p><code>${esc(S.dir)}</code></p><p class="hint">버전 ${esc(S.app.version)}${S.app.auto ? `. 새 버전이 있는지 확인할 때만 GitHub에 접속합니다.${S.app.error ? " 마지막 확인은 실패했습니다." : ""}` : ""}</p><div class="set"><button class="btn" id="quit">프로그램 끄기</button></div></section></div></div>`;
  main.querySelectorAll("[data-pref]").forEach(i => i.onchange = () => post({do: "pref", k: i.dataset.pref, v: +i.value}).then(tick));
  $("#cnt").onclick = async e => { const n = +e.target.dataset.n; if (n) { await post({do: "pref", k: "count", v: n}); await tick(); settings(); } };
  signal();
  const save = async v => {
    const m = $("#portmsg"); m.classList.remove("err");
    if (v !== 0 && !(Number.isInteger(v) && v >= 1024 && v <= 65535)) { m.classList.add("err"); m.textContent = "1024부터 65535 사이의 숫자를 넣어 주세요."; return; }
    const o = await post({do: "pref", k: "udp", v}); if (!o.ok) { m.classList.add("err"); m.textContent = "저장하지 못했습니다."; return; }
    $("#port").value = v || ""; $("#auto").disabled = !v; m.textContent = v ? `저장했습니다. 이제 ${v}번 포트로만 받습니다.` : "저장했습니다. 세 포트를 자동으로 듣습니다.";
  };
  $("#udp").onsubmit = e => { e.preventDefault(); const t = $("#port").value.trim(); save(t === "" ? 0 : /^\d+$/.test(t) ? +t : NaN); };
  $("#auto").onclick = () => save(0);
  $("#quit").onclick = async () => { await post({do: "quit"}); dead = true; main.innerHTML = `<div class="card"><h2>프로그램을 껐습니다</h2><p class="hint">이 창은 닫아도 됩니다.</p></div>`; $("#dot").className = "dot off"; $("#sub").textContent = "꺼짐"; };
}

function go(t) {
  tab = t; drawn = ""; $("#tip").hidden = true;
  for (const b of $("#tabs").children) t === b.dataset.t ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current");
  if (!S) return;
  ({coach, corners: () => corners(true), history, starts, learned, settings})[t]();
}
$("#tabs").onclick = e => { if (e.target.dataset.t) go(e.target.dataset.t); };
$("#purpose").onclick = e => { if (e.target.dataset.v) { purpose = e.target.dataset.v; drawn = ""; tick(); } };
$("#alert").addEventListener("click", async e => { if (e.target.dataset.update) { e.target.disabled = true; e.target.textContent = "바꾸는 중입니다"; await post({do: "update"}); } });
$("#rec").onclick = async e => { if (e.target.dataset.v) { purpose = "auto"; await post({do: "pref", k: "race", v: e.target.dataset.v === "1"}); drawn = ""; tick(); } };
$("#method").onclick = async e => { if (e.target.dataset.v) { await post({do: "pref", k: "method", v: e.target.dataset.v}); drawn = ""; tick(); } };
main.addEventListener("click", async e => {
  const f = e.target.dataset.feel, k = e.target.dataset.skip;
  if (f) { await post({do: "feel", what: f, purpose: S.view.purpose}); tick(); }
  if (k) { await post({do: "skip", k}); tick(); }
});
addEventListener("resize", () => { if (tab === "corners") chart(); });
tick().then(() => go("coach")); setInterval(tick, 1000);
