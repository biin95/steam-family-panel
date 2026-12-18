/* Steam 家庭库推荐面板 前端逻辑（无依赖） */
const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));

const S = { tab: "recommend", status: null };

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}
function money(cents) {
  if (cents == null) return "";
  return "¥" + (cents / 100).toFixed(2);
}
function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

async function jget(url) {
  const r = await fetch(url);
  return await r.json();
}
async function jpost(url, body) {
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  return await r.json();
}

let toastTimer = null;
function toast(msg, ms) {
  const el = $("#toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, ms || 1800);
}

async function copyName(name) {
  if (!name) return;
  try {
    await navigator.clipboard.writeText(name);
  } catch (e) {
    const ta = document.createElement("textarea");
    ta.value = name;
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); } catch (e2) {}
    ta.remove();
  }
  toast("已复制：" + name);
}

/* ------------------------------------------------------------ status */
async function loadStatus() {
  const st = await jget("/api/status");
  S.status = st;
  const f = st.family || {};
  const c = st.counts || {};
  const gd = st.global_deals || {};
  $("#fam-line").textContent =
    "家庭组：" + (f.name || "—") + " · " + (f.members || []).length +
    " 人 · " + (c.playable || 0) + " 款可玩 · 全站折扣已抓 " + (gd.fetched || 0) +
    " / " + (gd.total_global || 0).toLocaleString();
  $("#members").innerHTML = (f.members || []).map((m) =>
    '<span class="member">' +
    (m.avatar ? '<img src="' + esc(m.avatar) + '" alt="" />' : "") +
    esc(m.personaname || m.steamid) + "</span>"
  ).join("");
  const meta = st.meta || {};
  $("#updated").textContent =
    "家庭库 " + (meta.family_fetched_at || "—") +
    " ｜ 价格 " + (meta.price_updated_at || "—") +
    " ｜ 全站折扣 " + (gd.updated_at || "—");
  const sl = st.steam_login || {};
  const slEl = $("#steam-login-state");
  if (slEl) {
    const map = { "1": "已登录", "0": "未登录", "unknown": "未知" };
    slEl.textContent = "Steam 登录：" + (map[sl.status] || "未知");
  }
  if (st.refresh && st.refresh.busy) setRefreshing(true, "刷新中…");
}

/* ------------------------------------------------------------ cards */
function reviewText(a) {
  if (a.total_positive_ratio != null) {
    return Math.round(a.total_positive_ratio) + "% 好评 (" + (a.review_count || 0) + ")";
  }
  if (a.total_positive != null && a.total_negative != null) {
    const tot = (a.total_positive || 0) + (a.total_negative || 0);
    if (tot > 0) return Math.round((100 * a.total_positive) / tot) + "% 好评 (" + tot + ")";
  }
  if (a.review_score_desc) return a.review_score_desc;
  if (a.recommendations_total) return "评测数 " + a.recommendations_total;
  return "";
}

function cardHtml(a, kind) {
  const badges = [];
  if (kind === "deals") {
    if (a.is_lowest === 1) badges.push('<span class="badge low">🔥 史低</span>');
    if (a.discount_pct) badges.push('<span class="badge disc">-' + a.discount_pct + "%</span>");
    if (a.current_price != null) {
      badges.push('<span class="badge">' + money(a.current_price) +
        (a.original_price ? " <s>" + money(a.original_price) + "</s>" : "") + "</span>");
    }
    if (a.lowest_price != null) badges.push('<span class="badge">史低 ' + money(a.lowest_price) + "</span>");
  } else {
    if (a.playtime_forever === 0) badges.push('<span class="badge good">未玩过</span>');
    const rt = reviewText(a);
    if (rt) badges.push('<span class="badge good">' + esc(rt) + "</span>");
    if (a.owner_count > 1) badges.push('<span class="badge fam">' + a.owner_count + " 人共享</span>");
  }

  const metaBits = [];
  if (a.genres && a.genres.length) metaBits.push(a.genres.slice(0, 3).join(" / "));
  if (a.release_date) metaBits.push(a.release_date);
  if (kind === "recommend" && a.rt_playtime) metaBits.push("家庭时长 " + Math.round(a.rt_playtime / 60) + " 小时");

  const cover = a.cover_url || a.header_image ||
    ("https://cdn.steamstatic.com/steam/apps/" + a.appid + "/header.jpg");
  const capsule = a.capsule_filename
    ? "https://shared.st.dl.eccdnx.com/store_item_assets/steam/apps/" + a.appid + "/" + a.capsule_filename
    : "";
  const img = '<img loading="lazy" src="' + esc(cover) +
    '" onerror="if(!this.dataset.fb){this.dataset.fb=1;this.src=\'' + esc(capsule) +
    '\';}else{this.style.display=\'none\'}" />';

  return (
    '<article class="card" data-appid="' + a.appid + '">' +
      '<div class="cover">' + img + "</div>" +
      '<div class="body">' +
        '<div class="name" title="' + esc(a.name) + '">' + esc(a.name) + "</div>" +
        '<div class="badges">' + badges.join("") + "</div>" +
        '<div class="meta">' + esc(metaBits.join(" · ")) + "</div>" +
        '<div class="actions">' +
          '<button class="btn btn-copy" data-name="' + esc(a.name) + '">📋 复制名字</button>' +
          '<a class="btn" target="_blank" rel="noopener" href="https://store.steampowered.com/search/?term=' +
            encodeURIComponent(a.name || "") + '">Steam</a>' +
        "</div>" +
      "</div>" +
    "</article>"
  );
}

function renderGrid(el, items, kind) {
  el.innerHTML = items.map((a) => cardHtml(a, kind)).join("");
}

/* ------------------------------------------------------------ recommend */
let genreInit = false;
async function loadRecommend() {
  const q = $("#q").value.trim();
  const genre = $("#genre").value;
  const unplayed = $("#unplayed").checked ? "1" : "0";
  const d = await jget(
    "/api/recommend?limit=300&q=" + encodeURIComponent(q) +
    "&genre=" + encodeURIComponent(genre) + "&unplayed=" + unplayed
  );
  if (!genreInit && d.genres && d.genres.length) {
    genreInit = true;
    $("#genre").innerHTML = '<option value="">全部类型</option>' +
      d.genres.map((g) => '<option value="' + esc(g) + '">' + esc(g) + "</option>").join("");
    $("#genre").value = genre;
  }
  $("#recommend-line").textContent = "共 " + d.count + " 款 · 按推荐分排序（未玩过 / 好评 / 家人共享 / 评分）";
  const empty = $("#recommend-empty");
  if (!d.items.length) {
    empty.hidden = false;
    empty.innerHTML = '<div class="big">没有符合条件的游戏</div>' +
      '<div class="desc">试试清空搜索词或取消筛选。</div>';
  } else {
    empty.hidden = true;
  }
  renderGrid($("#grid-recommend"), d.items, "recommend");
}

/* ------------------------------------------------- 全站史低好价（global_deals） */
function gReviewText(a) {
  if (a.total_positive_ratio != null) {
    return Math.round(a.total_positive_ratio) + "% 好评 (" + (a.review_count || 0) + ")";
  }
  if (a.review_label) return a.review_label;
  return "";
}

function gcardHtml(a) {
  const badges = [];
  if (a.is_lowest === 1) badges.push('<span class="badge low">🔥 史低</span>');
  if (a.discount_pct) badges.push('<span class="badge disc">-' + a.discount_pct + "%</span>");
  if (a.current_price != null) {
    badges.push('<span class="badge">' + money(a.current_price) +
      (a.original_price ? " <s>" + money(a.original_price) + "</s>" : "") + "</span>");
  }
  if (a.lowest_price != null) badges.push('<span class="badge">史低 ' + money(a.lowest_price) + "</span>");
  const rt = gReviewText(a);
  if (rt) badges.push('<span class="badge good">' + esc(rt) + "</span>");
  if (a.in_family) badges.push('<span class="badge fam">我家库</span>');
  const img = a.capsule_image
    ? '<img loading="lazy" src="' + esc(a.capsule_image) + '" onerror="this.style.display=\'none\'" />'
    : "";
  return '<article class="card" data-appid="' + a.appid + '">' +
    '<div class="cover">' + img + "</div>" +
    '<div class="body">' +
      '<div class="name" title="' + esc(a.name) + '">' + esc(a.name) + "</div>" +
      '<div class="badges">' + badges.join("") + "</div>" +
      '<div class="meta">' + esc(a.review_label || "") + "</div>" +
      '<div class="actions">' +
        '<button class="btn btn-copy" data-name="' + esc(a.name) + '">📋 复制名字</button>' +
        '<a class="btn" target="_blank" rel="noopener" href="https://store.steampowered.com/search/?term=' +
          encodeURIComponent(a.name || "") + '">Steam</a>' +
      "</div>" +
    "</div>" +
  "</article>";
}

async function loadGlobalDeals() {
  const q = ($("#gq") && $("#gq").value.trim()) || "";
  const minRatio = ($("#g-min-ratio") && $("#g-min-ratio").value) || "0";
  const disc = ($("#g-disc") && $("#g-disc").value) || "0";
  const sort = ($("#g-sort") && $("#g-sort").value) || "score";
  const fam = ($("#g-family") && $("#g-family").value) || "all";
  const d = await jget(
    "/api/global_deals?limit=300&q=" + encodeURIComponent(q) +
    "&min_ratio=" + encodeURIComponent(minRatio) +
    "&discount_min=" + encodeURIComponent(disc) +
    "&sort=" + encodeURIComponent(sort) +
    "&family_mode=" + encodeURIComponent(fam)
  );
  const c = d.counts || {};
  $("#deals-summary").textContent =
    "全站打折 " + (d.total_global || 0).toLocaleString() + " · 已抓 " + (c.fetched || 0) +
    " · 我家库 " + (c.in_family || 0) + " · 库里没有 " + (c.not_in_family || 0) +
    " · 史低 " + (c.lowest || 0) +
    (d.updated_at ? " · 更新 " + d.updated_at : "");

  const empty = $("#deals-empty");
  const grid = $("#grid-deals");
  if (!d.items.length) {
    grid.innerHTML = "";
    empty.hidden = false;
    if (!c.fetched) {
      empty.innerHTML =
        '<div class="big">📭 还没有全站折扣数据</div>' +
        '<div class="desc">点右上角「⟳ 刷新」拉取全站打折（Steam specials 搜索）。</div>';
    } else {
      empty.innerHTML =
        '<div class="big">没有符合条件的全站折扣</div>' +
        '<div class="desc">试试放宽好评率 / 折扣筛选或清空搜索词。</div>';
    }
  } else {
    empty.hidden = true;
    grid.innerHTML = d.items.map(gcardHtml).join("");
  }
}

window.__dealsShowAll = function () { loadGlobalDeals(); };

/* ------------------------------------------------------------ refresh */
function setRefreshing(busy, text) {
  $("#btn-refresh").disabled = !!busy;
  $("#refresh-status").textContent = text || "";
}

async function refreshNow() {
  const r = await jpost("/api/refresh", { scope: "deals_global" });
  if (!r.started) { toast("正在刷新中，请稍候…"); return; }
  setRefreshing(true, "刷新中… 正在刷新全站史低");
  let st;
  for (;;) {
    await sleep(700);
    st = await jget("/api/refresh/status");
    if (!st.busy) break;
    const p = st.progress || {};
    let t = "刷新中… " + (p.stage || "");
    if (p.total) t += " " + (p.done || 0) + "/" + p.total;
    if (p.detail) t += " · " + p.detail;
    setRefreshing(true, t);
  }
  setRefreshing(false, "");
  if (st.last_result) toast(st.last_result.ok ? "刷新完成 ✅" : "刷新失败：" + st.last_result.message);
  await loadStatus();
  await reloadCurrent();
}

async function steamLogin() {
  const r = await jpost("/api/steam_login", {});
  if (!r.started) { toast("已有登录窗口在等待：请找到弹出的 Chromium 窗口；窗口关掉后会自动恢复，可再点一次"); }
  else toast("请在弹出的浏览器窗口里登录 Steam…");
  for (;;) {
    await sleep(1000);
    const st = await jget("/api/steam_login/status");
    if (!st.busy) {
      toast(st.logged_in ? "Steam 登录成功 ✅" : (st.message || "未检测到登录"));
      await loadStatus();
      return;
    }
  }
}

async function refreshFamily() {
  const r = await jpost("/api/refresh", { scope: "family" });
  if (!r.started) { toast("正在刷新中，请稍候…"); return; }
  toast("正在刷新家庭库…");
  for (;;) {
    await sleep(700);
    const st = await jget("/api/refresh/status");
    if (!st.busy) {
      if (st.last_result) toast(st.last_result.ok ? "家庭库刷新完成 ✅" : ("家庭库刷新失败：" + st.last_result.message));
      await loadStatus();
      await loadRecommend();
      return;
    }
  }
}

async function reloadCurrent() {
  if (S.tab === "recommend") await loadRecommend();
  else await loadGlobalDeals();
}

/* ------------------------------------------------------------ tabs */
function showTab(name) {
  S.tab = name;
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  $("#panel-recommend").hidden = name !== "recommend";
  $("#panel-deals").hidden = name !== "deals";
  if (name === "recommend") loadRecommend();
  else loadGlobalDeals();
}

/* ------------------------------------------------------------ random */
async function doRandom() {
  const it = (await jget("/api/random")).item;
  if (!it) { toast("没有可抽的游戏"); return; }
  $("#random-body").innerHTML =
    '<div style="font-size:20px;font-weight:600;padding:6px 0 8px">' + esc(it.name) + "</div>" +
    '<div class="badges">' +
      (it.playtime_forever === 0 ? '<span class="badge good">未玩过</span>' : "") +
      (reviewText(it) ? '<span class="badge good">' + esc(reviewText(it)) + "</span>" : "") +
      (it.owner_count > 1 ? '<span class="badge fam">' + it.owner_count + " 人共享</span>" : "") +
    "</div>" +
    '<div style="margin-top:12px"><button class="btn primary" onclick="window.__copyRandom()">📋 复制名字</button></div>';
  window.__lastRandomName = it.name;
  $("#random-mask").hidden = false;
}
window.__copyRandom = function () { copyName(window.__lastRandomName || ""); };

/* ------------------------------------------------------------ init */
function bind() {
  $$(".tab").forEach((t) => t.addEventListener("click", () => showTab(t.dataset.tab)));
  $("#btn-refresh").addEventListener("click", refreshNow);
  if ($("#btn-steam-login")) $("#btn-steam-login").addEventListener("click", steamLogin);
  if ($("#btn-family-refresh")) $("#btn-family-refresh").addEventListener("click", refreshFamily);
  $("#btn-random").addEventListener("click", doRandom);
  $("#btn-random-again").addEventListener("click", doRandom);
  $("#btn-close-random").addEventListener("click", () => { $("#random-mask").hidden = true; });

  let timer = null;
  const debounce = () => { clearTimeout(timer); timer = setTimeout(loadRecommend, 250); };
  $("#q").addEventListener("input", debounce);
  $("#genre").addEventListener("change", loadRecommend);
  $("#unplayed").addEventListener("change", loadRecommend);

  let gtimer = null;
  const gdebounce = () => { clearTimeout(gtimer); gtimer = setTimeout(loadGlobalDeals, 250); };
  ["#g-min-ratio", "#g-disc", "#g-sort", "#g-family"].forEach((s) => {
    const el = $(s); if (el) el.addEventListener("change", loadGlobalDeals);
  });
  if ($("#gq")) $("#gq").addEventListener("input", gdebounce);

  document.addEventListener("click", (e) => {
    const b = e.target.closest(".btn-copy");
    if (b) copyName(b.dataset.name);
  });

  const btt = $("#back-to-top");
  if (btt) {
    const onScroll = () => { btt.hidden = window.scrollY <= window.innerHeight; };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    btt.addEventListener("click", () => window.scrollTo({ top: 0, behavior: "smooth" }));
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  bind();
  await loadStatus();
  await showTab("recommend");
});
