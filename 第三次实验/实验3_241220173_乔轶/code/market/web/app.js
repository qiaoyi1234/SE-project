"use strict";

const root = document.querySelector("#root");
const dialog = document.querySelector("#dialog");
let user = null;
let csrf = "";
let view = "home";
let filters = {};
let authMode = "login";
let dialogSubmit = null;
let toastTimer;
const roleNames = { BUYER: "买家", SELLER: "卖家", ADMIN: "管理员" };
const icons = { 数码: "⌨️", 图书: "📚", 生活: "💡", 运动: "👟" };
const labels = {
  DRAFT: "草稿", PENDING: "待处理", REJECTED: "已驳回", PUBLISHED: "已发布",
  RESERVED: "已预约", TRADING: "交易中", COMPLETED: "已完成", OFFLINE: "已下架",
  WAIT_SELLER: "待卖家确认", CONFIRMED: "已确认", CANCELLED: "已取消",
  EXPIRED: "已失效", VOID: "已作废", WAIT_PLACE: "待下单", PLACED: "已下单",
  VALID: "举报成立", INVALID: "不成立", APPROVED: "已同意",
};

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);
}
function stamp(value) { return value ? new Date(value * 1000).toLocaleString("zh-CN", { hour12: false }) : "—"; }
function badge(state, label) { return `<span class="badge ${esc(state)}">${esc(label || labels[state] || state)}</span>`; }
function button(label, action, id = "", extra = "", kind = "") {
  return `<button class="${kind}" data-action="${action}" data-id="${id}" ${extra}>${label}</button>`;
}
function toast(message, error = false) {
  clearTimeout(toastTimer);
  const node = document.querySelector("#toast");
  node.textContent = message;
  node.className = error ? "visible error-toast" : "visible";
  toastTimer = setTimeout(() => { node.className = ""; }, 4500);
}
async function api(path, method = "GET", data = {}) {
  const options = { method, headers: {}, credentials: "same-origin" };
  if (method !== "GET") {
    options.headers = { "Content-Type": "application/json", "X-CSRF-Token": csrf };
    options.body = JSON.stringify(data);
  }
  const response = await fetch(`/api/v1${path}`, options);
  const result = await response.json();
  if (!response.ok) {
    if (response.status === 401 && user) { user = null; authPage(); }
    throw new Error(result.message);
  }
  return result.data;
}
function field(name, label, type = "text", value = "", options = {}) {
  let control;
  if (type === "textarea") control = `<textarea name="${name}" maxlength="2000" ${options.optional ? "" : "required"}>${esc(value)}</textarea>`;
  else if (type === "select") control = `<select name="${name}">${options.values.map(([v, l]) => `<option value="${esc(v)}" ${String(value) === String(v) ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  else control = `<input name="${name}" type="${type}" value="${esc(value)}" ${options.optional ? "" : "required"} ${type === "number" ? 'min="0" step="0.01"' : ""} ${type === "password" ? 'minlength="8" autocomplete="current-password"' : ""} ${type === "file" ? 'accept="image/png,image/jpeg,image/webp"' : ""}>`;
  return `<label>${esc(label)}${control}</label>`;
}
function openForm(title, fields, callback, submitLabel = "确认") {
  dialogSubmit = callback;
  document.querySelector("#dialog-content").innerHTML = `
    <div class="dialog-head"><h2>${esc(title)}</h2>${button("✕", "close")}</div>
    <form id="dialog-form">${fields}<p class="error" id="dialog-error"></p>
    <div class="actions">${button("取消", "close", "", 'type="button"')}<button class="primary" type="submit">${submitLabel}</button></div></form>`;
  if (!dialog.open) dialog.showModal();
}
function reasonForm(title, callback, { optional = false, label = "理由 / 违规依据" } = {}) {
  openForm(title, field("reason", label, "textarea", "", { optional }), callback);
}
function authPage() {
  const register = authMode === "register";
  root.innerHTML = `<div class="auth-layout"><section class="auth-story">
    <div class="brand"><span class="brand-symbol">拾</span><span>拾光集<small>CAMPUS SECONDHAND</small></span></div>
    <div><div class="eyebrow">GOOD THINGS, ANOTHER CHAPTER</div><h1>让闲置好物，<br>遇见下一位主人。</h1><div class="story-art">📚 ⌨️ 🌱</div><p class="muted">从一本书、一盏灯开始，<br>让校园生活多一点轻盈。</p></div>
    <div class="note">校园闲置 · 预约交易 · 线下面交</div></section>
    <section class="auth-side"><div class="auth-card"><div class="eyebrow">WELCOME TO SHIGUANG</div><h2>${register ? "创建你的账号" : "欢迎回来"}</h2><p class="muted">${register ? "选择角色，开启好物的下一段旅程。" : "登录后，发现身边值得带走的好物。"}</p>
    <div class="auth-tabs">${button("登录", "auth-login", "", "", register ? "" : "active")}${button("注册", "auth-register", "", "", register ? "active" : "")}</div>
    <form id="auth-form">${field("username", "用户名")}${field("password", "密码（至少 8 位）", "password")}
    ${register ? field("role", "角色", "select", "BUYER", { values: Object.entries(roleNames) }) + field("contact", "联系方式（交易有效期间向对方可见）") + field("admin_invite", "管理员邀请码（买家、卖家无需填写）", "password", "", { optional: true }) : ""}
    <p class="error" id="auth-error"></p><button class="primary" type="submit">${register ? "创建账号" : "登 录"}</button></form>
    <p class="muted small">线下交付，自主确认。请如实描述商品与交易情况。</p></div></section></div>`;
}
function navigation() {
  const items = [["home", "⌂", "发现好物"]];
  if (user.role === "SELLER") items.push(["products", "▧", "我的商品"]);
  if (user.role === "ADMIN") items.push(["review", "✓", "商品审核"]);
  items.push(["reservations", "▦", user.role === "SELLER" ? "预约确认" : "预约记录"], ["orders", "▤", "交易订单"], ["messages", "✉", "消息通知"], ["reports", "⚑", "举报管理"], ["credit", "♧", "信用与封禁"], ["statistics", "▥", "交易统计"], ["logs", "◷", "操作记录"]);
  return items;
}
function shell() {
  const items = navigation();
  const title = items.find(x => x[0] === view)?.[2] || "发现好物";
  root.innerHTML = `<div class="shell"><aside class="sidebar"><div class="brand"><span class="brand-symbol">拾</span><span>拾光集<small>CAMPUS SECONDHAND</small></span></div><div class="nav-label">我的校园集市</div><nav class="nav" aria-label="主导航">${items.map(([key, icon, label]) => button(`<span class="symbol">${icon}</span>${label}`, "nav", key, "", key === view ? "active" : "")).join("")}</nav><div class="sidebar-foot">好物循环，生活常新。<br>校园二手交易系统 · 实验三</div></aside>
    <main class="main"><header class="topbar"><div class="crumb">校园集市 &nbsp; / &nbsp; <strong>${title}</strong></div><div class="profile"><span class="avatar">${esc(user.username.slice(0, 1).toUpperCase())}</span><span>${esc(user.username)} · ${roleNames[user.role]}</span>${button("消息 <span id='unread'></span>", "nav", "messages", "", "quiet")}${button("退出", "logout", "", "", "quiet")}</div></header><div class="workspace">${user.is_banned ? `<div class="notice">账号封禁至 ${stamp(user.banned_until)}。你仍可登录、搜索和申请提前解封。</div>` : ""}<div id="page"><p class="loading">正在读取数据…</p></div></div></main></div>`;
}
function heading(title, sub, action = "") { return `<div class="page-head"><div><h1>${title}</h1><p class="muted">${sub}</p></div>${action}</div>`; }
function empty(message = "暂时没有记录") { return `<div class="empty">${message}<br><span class="small">新的进展会显示在这里。</span></div>`; }
function table(headers, rows) { return rows.length ? `<div class="table-wrap"><table><thead><tr>${headers.map(x => `<th>${x}</th>`).join("")}</tr></thead><tbody>${rows.map(row => `<tr>${row.map(x => `<td class="wrap">${x}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : empty(); }
function productCard(p) {
  return `<article class="product"><button class="product-cover" data-action="detail" data-id="${p.id}" aria-label="查看${esc(p.title)}">${p.images?.length ? `<img src="${esc(p.images[0].url)}" alt="${esc(p.title)}">` : icons[p.category_tag] || "📦"}</button><div class="product-info"><h3>${esc(p.title)}</h3><div class="small muted">${esc(p.category_tag)} &nbsp;·&nbsp; ${esc(p.seller_name)}</div><div class="product-bottom"><span class="price"><small>¥</small> ${esc(p.price)}</span>${badge(p.state, p.state_label)}</div></div></article>`;
}
async function productsPage() {
  const scope = { home: "public", products: "mine", review: "review" }[view];
  const result = await api("/products?" + new URLSearchParams({ ...filters, scope }));
  const stateChoices = [["", "默认状态"], ...Object.entries(labels).filter(([key]) => ["DRAFT", "PENDING", "REJECTED", "PUBLISHED", "RESERVED", "TRADING", "COMPLETED", "OFFLINE"].includes(key))];
  return `${heading(view === "home" ? "发现身边的好物" : view === "review" ? "商品审核" : "我的商品", view === "home" ? "闲置的下一站，或许就是你的书桌。" : "每一步状态变化都有迹可循。", user.role === "SELLER" ? button("＋ 发布闲置", "create", "", "", "primary") : "")}
    ${view === "home" ? `<section class="hero"><div><div class="eyebrow">A LITTLE LESS WASTE</div><h2>旧物有新意，<br>好物正当时。</h2><p>先预约 · 再确认 · 校园里安心面交</p></div><div class="hero-art">📚 🌿</div></section>` : ""}
    <form id="product-filters" class="filters">${field("keyword", "关键词", "search", filters.keyword || "", { optional: true })}${field("category", "分类", "text", filters.category || "", { optional: true })}${field("min_price", "最低价", "number", filters.min_price || "", { optional: true })}${field("max_price", "最高价", "number", filters.max_price || "", { optional: true })}${field("state", "商品状态", "select", filters.state || "", { values: stateChoices })}<button class="primary" type="submit">搜索</button>${button("重置", "reset", "", 'type="button"')}</form>
    <div class="results-head"><span>找到 <strong>${result.total}</strong> 件好物</span><span>按发布时间展示</span></div><div class="grid">${result.items.map(productCard).join("")}</div>${!result.items.length ? empty("没有匹配的商品，试试调整筛选条件") : ""}
    <div class="pagination">${button("上一页", "page", result.page - 1, result.page <= 1 ? "disabled" : "")}<span>第 ${result.page} / ${Math.max(1, Math.ceil(result.total / result.size))} 页</span>${button("下一页", "page", result.page + 1, result.page * result.size >= result.total ? "disabled" : "")}</div>`;
}
async function detail(id) {
  const p = await api(`/products/${id}`);
  const own = p.seller_id === user.id;
  let controls = "";
  if (user.role === "BUYER" && p.state === "PUBLISHED") controls += button("预约这件好物", "reserve", p.id, "", "primary");
  if (own) {
    if (["DRAFT", "REJECTED", "OFFLINE"].includes(p.state)) controls += button("编辑商品", "edit", p.id) + button("提交审核", "submit", p.id, "", "primary");
    else if (p.state !== "COMPLETED") controls += button("调整价格", "price", p.id);
    if (["PUBLISHED", "RESERVED"].includes(p.state)) controls += button("下架", "offline", p.id);
  }
  if (user.role === "ADMIN") {
    if (p.state === "PENDING") controls += button("审核通过", "approve", p.id, "", "primary") + button("审核驳回", "reject", p.id);
    if (["PUBLISHED", "RESERVED", "TRADING"].includes(p.state)) controls += button("违规下架", "offline", p.id);
    if (p.state !== "COMPLETED") controls += button("删除违规商品", "delete-product", p.id, "", "danger");
  }
  if (!own) controls += button("查看卖家联系方式", "contact", p.id, `data-peer="${p.seller_id}"`);
  if (!own && user.role !== "ADMIN") controls += button("举报商品", "report-product", p.id);
  document.querySelector("#dialog-content").innerHTML = `<div class="dialog-head"><h2>${esc(p.title)}</h2>${button("✕", "close")}</div><div class="detail-images">${p.images.map(x => `<img src="${esc(x.url)}" alt="商品图片">`).join("")}</div><div class="between"><span class="price">¥ ${esc(p.price)}</span>${badge(p.state, p.state_label)}</div><p class="description">${esc(p.description || "卖家尚未填写商品描述。")}</p><p class="meta">分类：${esc(p.category_tag)}<br>卖家：${esc(p.seller_name)}（ID ${p.seller_id}）<br>商品编号：${p.id}<br>最近更新：${stamp(p.updated_at)}${p.review_reason ? `<br>审核说明：${esc(p.review_reason)}` : ""}</p><div class="actions">${controls}</div><p id="contact-result" class="meta"></p>`;
  if (!dialog.open) dialog.showModal();
}
async function reservationsPage() {
  const rows = await api("/reservations");
  return heading("预约记录", "每件商品同时只保留一条有效预约，卖家须在 24 小时内确认。") + (rows.length ? rows.map(r => {
    let controls = button("查看商品", "detail", r.product_id);
    if (!r.closed && r.state === "WAIT_SELLER") {
      if (user.id === r.buyer_id) controls += button("取消预约", "cancel-reservation", r.id);
      if (user.id === r.seller_id) controls += button("确认预约", "confirm", r.id, "", "primary");
    }
    if (!r.closed && user.role !== "ADMIN") controls += button("对方联系方式", "contact-modal", r.product_id, `data-peer="${user.id === r.buyer_id ? r.seller_id : r.buyer_id}"`);
    if (user.role === "ADMIN") controls += button("删除违规预约", "delete-reservation", r.id, "", "danger");
    return `<article class="card"><div class="between"><h3>${esc(r.title)}</h3>${badge(r.state, r.state_label + (r.closed ? " · 已结束" : ""))}</div><p class="meta small">预约 #${r.id} · 买家 ${esc(r.buyer_name)}<br>创建：${stamp(r.created_at)}<br>确认截止：${stamp(r.confirm_deadline)}</p><div class="actions">${controls}</div></article>`;
  }).join("") : empty("还没有预约，去发现一件喜欢的好物吧"));
}
async function ordersPage() {
  const rows = await api("/orders");
  return heading("交易订单", "本系统仅记录线下交易，请当面验货后确认交付。") + (rows.length ? rows.map(o => {
    let controls = "";
    if (o.buyer_id === user.id && o.state === "WAIT_PLACE") controls += button("立即下单", "place", o.id, "", "primary");
    if (o.buyer_id === user.id && ["WAIT_PLACE", "PLACED"].includes(o.state)) controls += button("取消下单", "cancel-order", o.id);
    if (o.state === "PLACED" && user.role !== "ADMIN") controls += button("确认线下交付", "complete", o.id, "", "primary");
    if (["WAIT_PLACE", "PLACED"].includes(o.state)) controls += button("对方联系方式", "contact-modal", o.product_id, `data-peer="${user.id === o.buyer_id ? o.seller_id : o.buyer_id}"`);
    return `<article class="card"><div class="between"><div><h3>${esc(o.title)}</h3><span class="price">¥ ${esc(o.price)}</span></div>${badge(o.state, o.state_label)}</div><p class="meta small">订单 #${o.id} · ${esc(o.order_no || "下单后生成订单号")}<br>买家 ID ${o.buyer_id} · 卖家 ID ${o.seller_id}<br>下单截止：${stamp(o.place_deadline)}${o.completed_at ? `<br>完成：${stamp(o.completed_at)}` : ""}</p><div class="actions">${controls}</div></article>`;
  }).join("") : empty());
}
async function messagesPage() {
  const data = await api("/notifications");
  return heading("消息通知", `共 ${data.unread} 条未读消息，业务通知会在这里保留。`) + (data.items.length ? data.items.map(n => `<article class="card"><div class="between"><h3>${esc(n.content)}</h3>${n.is_read ? "<span class='muted small'>已读</span>" : badge("WAIT_PLACE", "未读")}</div><div class="meta small">${stamp(n.created_at)} · ${esc(n.target_type)} #${n.target_id}</div>${!n.is_read ? `<div class="actions">${button("标记已读", "read", n.id)}</div>` : ""}</article>`).join("") : empty("暂时没有新消息"));
}
async function reportsPage() {
  const rows = await api("/reports");
  return heading("举报管理", "举报由管理员核实，同一人对同一对象只接受一次举报。", user.role !== "ADMIN" ? button("＋ 提交举报", "report", "", "", "primary") : "") + (rows.length ? rows.map(r => `<article class="card"><div class="between"><h3>举报 #${r.id} · ${esc(r.target_type)} #${r.target_id}</h3>${badge(r.status)}</div><p>${esc(r.reason)}</p><p class="meta small">提交人 ID ${r.reporter_id} · ${stamp(r.created_at)}<br>${esc(r.result_reason)}</p>${user.role === "ADMIN" && r.status === "PENDING" ? `<div class="actions">${button("核实成立", "report-valid", r.id, "", "primary")}${button("不成立", "report-invalid", r.id)}</div>` : ""}</article>`).join("") : empty());
}
async function creditPage() {
  const requests = await api("/unban-requests");
  let html = heading("信用与封禁", "六个自然月内累计五次违约，账号自动封禁六个月。", user.is_banned ? button("申请提前解封", "request-unban", "", "", "primary") : "");
  if (user.role === "ADMIN") {
    const users = await api("/users");
    html += table(["账号", "角色", "封禁状态", "联系方式"], users.map(u => [esc(u.username), roleNames[u.role], u.is_banned ? "封禁至 " + stamp(u.banned_until) : "正常", esc(u.contact)]));
  } else {
    const violations = await api("/violations");
    html += `<div class="card"><h3>我的违约记录</h3>${violations.length ? violations.map(v => `<p>${esc(v.reason)}<br><span class="muted small">${stamp(v.occurred_at)} · ${esc(v.kind)}</span></p>`).join("") : "<p class='muted'>暂无违约记录，请继续保持。</p>"}</div>`;
  }
  html += "<h2>解封申请</h2>" + (requests.length ? requests.map(r => `<article class="card"><div class="between"><h3>申请 #${r.id} · 用户 ID ${r.user_id}</h3>${badge(r.status)}</div><p>${esc(r.reason)}</p><p class="muted">${esc(r.result_reason)}</p>${user.role === "ADMIN" && r.status === "PENDING" ? `<div class="actions">${button("同意解封", "unban-yes", r.id, "", "primary")}${button("驳回申请", "unban-no", r.id)}</div>` : ""}</article>`).join("") : empty("暂无解封申请"));
  return html;
}
function timeFilters() {
  return field("start", "开始时间", "datetime-local", filters.start || "", { optional: true }) + field("end", "结束时间", "datetime-local", filters.end || "", { optional: true });
}
function timeQuery() {
  const query = { ...filters };
  for (const key of ["start", "end"]) if (query[key]) query[key] = Math.floor(new Date(query[key]).getTime() / 1000);
  return new URLSearchParams(query);
}
async function logsPage() {
  const data = await api("/logs?" + timeQuery());
  return heading("操作记录", "仅展示与你相关的记录；管理员可查询全部。记录不可修改或删除。") + `<form class="filters" id="log-filters">${field("operator_id", "操作人 ID", "text", filters.operator_id || "", { optional: true })}${field("target_type", "对象类型（如 ORDER）", "text", filters.target_type || "", { optional: true })}${field("target_id", "对象 ID", "text", filters.target_id || "", { optional: true })}${field("action", "操作类型（如 PLACE）", "text", filters.action || "", { optional: true })}${timeFilters()}<button type="submit" class="primary">查询</button></form>` + table(["时间", "操作人", "动作 / 对象", "状态变化", "原因"], data.items.map(l => [stamp(l.created_at), esc(l.operator_name), `${esc(l.action)}<br>${esc(l.target_type)} #${l.target_id}`, `${esc(l.before_state) || "—"} → ${esc(l.after_state)}`, esc(l.reason)])) + `<div class="pagination">${button("上一页", "page", data.page - 1, data.page <= 1 ? "disabled" : "")}<span>共 ${data.total} 条 · 第 ${data.page} 页</span>${button("下一页", "page", data.page + 1, data.page * data.size >= data.total ? "disabled" : "")}</div>`;
}
async function statisticsPage() {
  const data = await api("/statistics?" + timeQuery());
  const total = data.on_sale_by_category.reduce((sum, r) => sum + r.count, 0);
  const max = Math.max(1, ...data.on_sale_by_category.map(r => r.count));
  return heading("交易统计", "在售仅统计已发布商品；成交与交易次数仅统计已完成交易。") + `<form class="filters" id="stats-filters">${user.role === "ADMIN" ? field("user_id", "查询用户 ID", "text", filters.user_id || user.id) : ""}${timeFilters()}<button class="primary" type="submit">查询</button></form><div class="metric-grid"><div class="metric"><span class="muted">全站在售商品</span><strong>${total}<small> 件</small></strong></div><div class="metric"><span class="muted">该用户作为卖家的累计成交量</span><strong>${data.seller_completed}<small> 件</small></strong></div><div class="metric"><span class="muted">指定时间内的已完成交易</span><strong>${data.trades_in_range}<small> 次</small></strong></div></div><section class="card"><h3>在售商品分类分布</h3>${data.on_sale_by_category.length ? data.on_sale_by_category.map(c => `<div class="bar-row"><span>${esc(c.category_tag)}</span><progress max="${max}" value="${c.count}" aria-label="${esc(c.category_tag)}在售数量"></progress><span>${c.count} 件</span></div>`).join("") : "<p class='muted'>暂无在售商品</p>"}</section>`;
}
async function render() {
  shell();
  const current = view;
  const pages = { home: productsPage, products: productsPage, review: productsPage, reservations: reservationsPage, orders: ordersPage, messages: messagesPage, reports: reportsPage, credit: creditPage, logs: logsPage, statistics: statisticsPage };
  try {
    const html = await pages[view]();
    if (current === view && user) document.querySelector("#page").innerHTML = html;
    await unread();
  } catch (error) { if (user) document.querySelector("#page").textContent = error.message; toast(error.message, true); }
}
async function unread() {
  if (!user) return;
  try {
    const data = await api("/notifications?unread=1");
    const node = document.querySelector("#unread");
    if (node) node.textContent = data.unread ? `(${data.unread})` : "";
  } catch { /* A later poll or navigation can retry after a transient network failure. */ }
}
async function mutate(path, data = {}, method = "POST") {
  await api(path, method, data);
  dialog.close();
  toast("操作成功");
  const me = await api("/me");
  user = me.user;
  await render();
}
function productForm(p = null, onlyPrice = false) {
  let fields = onlyPrice ? "" : field("title", "商品名称", "text", p?.title || "") + field("category_tag", "分类标签", "text", p?.category_tag || "") + field("description", "商品描述", "textarea", p?.description || "", { optional: true });
  fields += field("price", "价格（元）", "number", p?.price || "");
  if (!onlyPrice) fields += field("image", "商品图片（可选，最多 6 MB）", "file", "", { optional: true });
  openForm(p ? onlyPrice ? "调整商品价格" : "编辑商品" : "发布一件闲置", fields, async (data, form) => {
    const file = form.get("image");
    delete data.image;
    const result = await api(p ? `/products/${p.id}` : "/products", p ? "PATCH" : "POST", data);
    const id = p?.id || result.id;
    if (file?.size) {
      const response = await fetch(`/api/v1/products/${id}/images`, { method: "POST", credentials: "same-origin", headers: { "Content-Type": file.type, "X-CSRF-Token": csrf }, body: file });
      const body = await response.json();
      if (!response.ok) {
        dialog.close(); view = "products"; filters = {}; await render();
        throw new Error("商品已保存，图片上传失败：" + body.message);
      }
    }
    dialog.close(); toast("商品已保存，可在详情中提交审核"); view = "products"; filters = {}; await render();
  }, "保存商品");
}
async function action(node) {
  const id = node.dataset.id;
  switch (node.dataset.action) {
    case "auth-login": authMode = "login"; authPage(); break;
    case "auth-register": authMode = "register"; authPage(); break;
    case "close": dialog.close(); break;
    case "nav": view = id; filters = {}; await render(); break;
    case "logout": await api("/logout", "POST"); user = null; csrf = ""; authPage(); break;
    case "reset": filters = {}; await render(); break;
    case "page": filters.page = id; await render(); break;
    case "detail": await detail(id); break;
    case "create": productForm(); break;
    case "edit": productForm(await api(`/products/${id}`)); break;
    case "price": productForm(await api(`/products/${id}`), true); break;
    case "reserve": await mutate(`/products/${id}/reserve`); view = "reservations"; await render(); break;
    case "submit": await mutate(`/products/${id}/submit`); break;
    case "approve": await mutate(`/products/${id}/review`, { approved: true }); break;
    case "reject": reasonForm("驳回审核（记卖家一次违约）", d => mutate(`/products/${id}/review`, { ...d, approved: false })); break;
    case "offline": reasonForm("下架商品", d => mutate(`/products/${id}/offline`, d), { optional: user.role === "SELLER", label: "下架理由（卖家未填写将记一次违约）" }); break;
    case "delete-product": reasonForm("删除违规商品并终止关联交易", d => mutate(`/products/${id}`, d, "DELETE")); break;
    case "delete-reservation": reasonForm("删除违规预约", d => mutate(`/reservations/${id}`, d, "DELETE")); break;
    case "cancel-reservation": await mutate(`/reservations/${id}/cancel`); break;
    case "confirm": await mutate(`/reservations/${id}/confirm`); break;
    case "place": await mutate(`/orders/${id}/place`); break;
    case "cancel-order": openForm("取消下单", "<p class='notice'>卖家已确认后取消，将记一次违约。取消后商品恢复发布。</p>", () => mutate(`/orders/${id}/cancel`), "确认取消下单"); break;
    case "complete": openForm("确认线下交付", "<p class='notice'>请确认货物已交付。完成后交易不可再变更，双方联系方式权限将被回收。</p>", () => mutate(`/orders/${id}/complete`), "交付已完成"); break;
    case "read": await mutate(`/notifications/${id}/read`); break;
    case "contact": {
      const data = await api(`/products/${id}/contact?peer_id=${node.dataset.peer}`);
      document.querySelector("#contact-result").textContent = `${data.username}：${data.contact}`;
      break;
    }
    case "contact-modal": {
      const data = await api(`/products/${id}/contact?peer_id=${node.dataset.peer}`);
      openForm("对方联系方式", `<p>${esc(data.username)}：${esc(data.contact)}</p>`, async () => dialog.close(), "关闭");
      break;
    }
    case "report":
      openForm("提交举报", field("target_type", "对象类型", "select", "USER", { values: [["USER", "用户"], ["PRODUCT", "商品"]] }) + field("target_id", "对象 ID") + field("reason", "举报理由", "textarea"), d => mutate("/reports", d)); break;
    case "report-product": reasonForm("举报商品", d => mutate("/reports", { ...d, target_type: "PRODUCT", target_id: id })); break;
    case "report-valid": case "report-invalid": reasonForm("核实举报", d => mutate(`/reports/${id}/handle`, { ...d, valid: node.dataset.action === "report-valid" })); break;
    case "request-unban": reasonForm("申请提前解封", d => mutate("/unban-requests", d)); break;
    case "unban-yes": case "unban-no": reasonForm("审批解封申请", d => mutate(`/unban-requests/${id}/handle`, { ...d, approved: node.dataset.action === "unban-yes" })); break;
  }
}
document.addEventListener("click", async event => {
  const node = event.target.closest("button[data-action]");
  if (!node) return;
  event.preventDefault();
  node.disabled = true;
  try { await action(node); } catch (error) { toast(error.message, true); }
  finally { node.disabled = false; }
});
document.addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.target;
  const formData = new FormData(form);
  const data = Object.fromEntries(formData);
  const submit = form.querySelector('button[type="submit"]');
  if (submit) submit.disabled = true;
  try {
    if (form.id === "auth-form") {
      if (authMode === "register") { await api("/register", "POST", data); authMode = "login"; authPage(); toast("注册成功，请登录"); }
      else { const result = await api("/login", "POST", data); user = result.user; csrf = result.csrf; view = "home"; filters = {}; await render(); }
    } else if (form.id === "dialog-form") await dialogSubmit(data, formData);
    else { filters = data; await render(); }
  } catch (error) {
    const errorNode = document.querySelector(form.id === "auth-form" ? "#auth-error" : "#dialog-error");
    if (errorNode) errorNode.textContent = error.message;
    toast(error.message, true);
  } finally { if (submit) submit.disabled = false; }
});
async function start() {
  try { const result = await api("/me"); user = result.user; csrf = result.csrf; await render(); }
  catch { authPage(); }
}
setInterval(unread, 15000);
start();
