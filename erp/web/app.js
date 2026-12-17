/* PyERP SPA */
// Unregister any old service worker to prevent cached stale app.js
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.getRegistrations().then(function (registrations) {
    for (let reg of registrations) {
      reg.unregister();
    }
  });
}
// Hide splash screen immediately
try { var sp = document.getElementById("splash"); if (sp) { sp.style.display = "none"; } } catch (e) {}
const API = "/api/rpc";
let currentApp = null;
let currentModel = null;
let modelsCache = {};
let linesDirty = false;
let currentPickingType = null;
let DESCR = {};
let ALL_MODELS = [];

let AUTH_TOKEN = null;
try { AUTH_TOKEN = localStorage.getItem("pyerp_token"); } catch (e) {}

function saveToken(t) { AUTH_TOKEN = t; try { t ? localStorage.setItem("pyerp_token", t) : localStorage.removeItem("pyerp_token"); } catch (e) {} }

/* ---------- Browser Back / Forward navigation ----------
   The SPA pushes a history entry for every screen (and for the record
   form modal). Back closes the form first, then returns to the previous
   screen, and at the root it stays inside the system instead of exiting. */
let NAV_CURRENT = { v: "page", page: "login" };
let NAV_RESTORING = false;
function navPush(st) {
  if (NAV_RESTORING) return;
  try { if (JSON.stringify(st) === JSON.stringify(NAV_CURRENT)) return; } catch (e) {}
  NAV_CURRENT = st;
  try { history.pushState({ pyerpNav: st }, ""); } catch (e) {}
}
function navForMenu(menu) {
  if (!menu) return { v: "page", page: "home" };
  if (menu.custom === "pos_screen") return { v: "page", page: "pos" };
  if (menu.custom === "branch_receipt") return { v: "page", page: "receipt" };
  return { v: "page", page: "list", menu };
}
function navRenderPage(st) {
  if (!st) { showHome(); return; }
  if (st.page === "home") { showHome(); return; }
  if (st.page === "dashboard") { openDashboard(); return; }
  if (st.page === "pos") { openPosScreen(); return; }
  if (st.page === "receipt") { openBranchReceipt(); return; }
  if (st.page === "appHome" && st.appId) { openApp(st.appId); return; }
  if (st.page === "list" && st.menu) { openList(st.menu); return; }
  showHome();
}
function navCloseForm() {
  try { stopPosCamera(); } catch (e) {}
  const root = document.getElementById("modal-root");
  if (root) root.innerHTML = "";
}
window.addEventListener("popstate", (e) => {
  try {
    const st = (e.state && e.state.pyerpNav) || null;
    if (!AUTH_TOKEN) {
      NAV_CURRENT = { v: "page", page: "login" };
      try { history.replaceState({ pyerpNav: NAV_CURRENT }, ""); } catch (e2) {}
      showLogin();
      return;
    }
    const cur = NAV_CURRENT;
    // Back from an open form: close the modal, keep the page beneath it.
    if (cur && cur.v === "form" && (!st || st.v !== "form")) {
      navCloseForm();
      NAV_CURRENT = st || { v: "page", page: "home" };
      if (!st) { try { history.pushState({ pyerpNav: NAV_CURRENT }, ""); } catch (e2) {} }
      return;
    }
    // Forward into a form state: reopen it.
    if (st && st.v === "form") {
      NAV_CURRENT = st;
      NAV_RESTORING = true;
      try { openForm(st.model, st.id || null, st.menu || null); } finally { NAV_RESTORING = false; }
      return;
    }
    // A dialog (print preview etc.) is open: close it, cancel the back.
    const overlays = document.querySelectorAll(".modal-overlay");
    if (overlays.length && cur && cur.v !== "form") {
      overlays[overlays.length - 1].remove();
      try { history.pushState({ pyerpNav: cur }, ""); } catch (e2) {}
      return;
    }
    if (!st) {
      // Reached the initial entry: stay inside the system.
      try { history.pushState({ pyerpNav: cur || { v: "page", page: "home" } }, ""); } catch (e2) {}
      return;
    }
    NAV_CURRENT = st;
    NAV_RESTORING = true;
    try { navRenderPage(st); } finally { NAV_RESTORING = false; }
  } catch (err) {}
});

async function rpc(model, method, args = [], kwargs = {}) {
  const res = await fetch(API, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", id: Date.now(), method: "call_kw",
      params: { model, method, args, kwargs, token: AUTH_TOKEN } }),
  });
  const data = await res.json();
  if (data.error) {
    if (data.error.code === 401) { saveToken(null); showLogin(); }
    throw new Error(data.error.message || data.error);
  }
  return data.result;
}
async function rpcSys(method, params = {}) {
  const res = await fetch(API, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", id: Date.now(), method,
      params: Object.assign({ token: AUTH_TOKEN }, params) }),
  });
  const data = await res.json();
  if (data.error) {
    if (data.error.code === 401) { saveToken(null); showLogin(); }
    throw new Error(data.error.message || data.error);
  }
  return data.result;
}

// ---- App / menu definitions (Odoo-like) ----
const APPS = [
  { id: "sales", title: "المبيعات", icon: "📈", menus: [
    { title: "أوامر البيع", model: "sale.order", desc: "عروض الأسعار وأوامر البيع" },
    { title: "قوائم الأسعار", model: "product.pricelist", desc: "أسعار متدرجة حسب الكمية" },
    { title: "العملاء", model: "res.partner", domain: [["customer","=",true]] },
    { title: "تصنيفات جهات الاتصال", model: "res.partner.category" },
  ]},
  { id: "purchase", title: "المشتريات", icon: "🛒", menus: [
    { title: "أوامر الشراء", model: "purchase.order", desc: "طلبات الشراء والفواتير" },
    { title: "قوائم أسعار الموردين", model: "purchase.pricelist", desc: "أسعار كل مورد ومنتجاته" },
    { title: "الموردون", model: "res.partner", domain: [["supplier","=",true]] },
    { title: "📊 مقارنة العروض", report: "rfq_compare" },
  ]},
  { id: "inventory", title: "المخزون", icon: "📦", menus: [
    { title: "المنتجات", model: "product.product", desc: "المنتجات والخدمات" },
    { title: "أذونات النقل", model: "stock.picking", desc: "كل أذونات المخزن" },
    { title: "أذونات الاستلام", model: "stock.picking", domain: [["picking_type","=","incoming"]], defaults: { picking_type: "incoming" }, desc: "استلام الخامات من الموردين" },
    { title: "أذونات الشحن", model: "stock.picking", domain: [["picking_type","=","outgoing"]], defaults: { picking_type: "outgoing" }, desc: "شحن إلى العملاء" },
    { title: "صرف للإنتاج", model: "stock.picking", domain: [["picking_type","=","production"]], defaults: { picking_type: "production" }, desc: "صرف المواد للإنتاج" },
    { title: "الجرد الفعلي", model: "stock.inventory", desc: "جرد المخزون وتسوية الفروقات" },
    { title: "قواعد إعادة الطلب", model: "stock.reordering.rule", desc: "حدود الشراء التلقائي" },
    { title: "طلبات نواقص الفروع", model: "stock.requisition", desc: "طلبات الفروع الواردة للمخزن" },
    { title: "الإتلاف", model: "stock.scrap", desc: "المنتجات التالفة" },
    { title: "قواعد الإيداع", model: "stock.putaway.rule", desc: "أماكن الإيداع التلقائي" },
    { title: "الدفعات (Lots)", model: "stock.lot", desc: "تتبّع الدفعات والصلاحية" },
    { title: "🔍 تتبع دفعة", custom: "lot_trace", desc: "مسح باركود الدفعة وعرض حركتها كاملة" },
    { title: "المسارات (Routes)", model: "stock.route", desc: "مسارات الدفع/السحب" },
    { title: "قواعد المسارات", model: "stock.rule", desc: "قواعد push/pull" },
    { title: "المواقع", model: "stock.location" },
    { title: "المستودعات", model: "stock.warehouse" },
    { title: "📊 تقرير الرصيد", report: "balance" },
    { title: "📊 حركة الصنف", report: "ledger" },
    { title: "📊 الصلاحيات القادمة", report: "expiry" },
    { title: "📊 تقييم المخزون", report: "valuation" },
  ]},
  { id: "fleet", title: "الحركة", icon: "🚚", menus: [
    { title: "📊 لوحة الحركة", custom: "fleet_dash", desc: "العربيات والسواقين الجاهزين وتكاليف الشهر" },
    { title: "🔎 تتبع المسار السلعي", custom: "fleet_track", desc: "اتبع المنتج من طلب الفرع إلى التسليم" },
    { title: "🧾 حركات النقل", model: "fleet.trip", desc: "رحلات التوصيل والنقل وتكاليفها" },
    { title: "🚐 العربيات", model: "fleet.vehicle", desc: "أسطول النقل والتراخيص والعداد" },
    { title: "🧑‍✈️ السواقين", model: "fleet.driver", desc: "بيانات السائقين والرخص" },
  ]},
  { id: "crm", title: "علاقات العملاء", icon: "📈", menus: [
    { title: "الفرص", model: "crm.lead", desc: "خط المبيعات" },
    { title: "المراحل", model: "crm.stage", desc: "مراحل الفرص" },
    { title: "الأنشطة", model: "crm.activity", desc: "مكالمات ومهام" },
  ]},
  { id: "contracts", title: "العقود", icon: "📄", menus: [
    { title: "العقود", model: "contract.contract", desc: "عقود العملاء" },
  ]},
  { id: "tools", title: "أدوات", icon: "🛠", menus: [
    { title: "تقارير مخصصة", model: "custom.report", desc: "بناء تقارير" },
    { title: "البريد الصادر", model: "mail.mail", desc: "واتساب وبريد" },
    { title: "بوابات الدفع", model: "payment.gateway", desc: "الدفع الإلكتروني" },
    { title: "معاملات الدفع", model: "payment.transaction", desc: "سجل المدفوعات" },
    { title: "شركات الشحن", model: "shipping.carrier", desc: "الناقلون" },
    { title: "الشحنات", model: "shipping.shipment", desc: "الشحنات" },
    { title: "الجلسات", custom: "sessions", desc: "إدارة الجلسات" },
    { title: "إعدادات التكامل", model: "integration.config", desc: "SMTP / واتساب" },
  ]},
  { id: "accounting", title: "الحسابات", icon: "💰", menus: [
    { title: "الحركات / الفواتير", model: "account.move", desc: "القيود والفواتير" },
    { title: "دليل الحسابات", model: "account.account" },
    { title: "المدفوعات", model: "account.payment" },
    { title: "الضرائب", model: "account.tax" },
    { title: "المراكز التحليلية", model: "account.analytic.account" },
    { title: "الكشوف البنكية", model: "account.bank.statement" },
    { title: "📊 ميزان المراجعة", report: "trial_balance" },
    { title: "📊 دفتر الأستاذ", report: "general_ledger" },
    { title: "📊 قائمة الدخل", report: "profit_loss" },
    { title: "📊 المركز المالي", report: "balance_sheet" },
    { title: "📊 التدفق النقدي", report: "cash_flow" },
    { title: "📊 لوحة المؤشرات", report: "dashboard" },
    { title: "📊 أعمار الديون", report: "aging" },
    { title: "📊 أعمار ديون الموردين", report: "aging_payables" },
    { title: "🏢 أداء الفروع", report: "branches" },
  ]},
  { id: "pos", title: "نقطة البيع", icon: "🧾", menus: [
    { title: "🧾 شاشة البيع (كاشير)", custom: "pos_screen", desc: "مسح باركود بالكاميرا" },
    { title: "📥 استلام توريدة", custom: "branch_receipt", desc: "مسح منتجات التوريدة بالهاتف عند وصول السائق" },
    { title: "طلبات نقطة البيع", model: "pos.order", desc: "مبيعات الكاشير" },
    { title: "📦 طلبات النواقص", model: "stock.requisition", desc: "طلب نواقص الفرع وإرساله للمخزن" },
    { title: "الجلسات", model: "pos.session" },
  ]},
  { id: "contacts", title: "جهات الاتصال", icon: "👥", menus: [
    { title: "كل جهات الاتصال", model: "res.partner" },
    { title: "الشركات", model: "res.partner", domain: [["company_type","=","company"]] },
  ]},
  { id: "system", title: "النظام", icon: "⚙️", menus: [
    { title: "المستخدمون", model: "res.users" },
    { title: "المجموعات والصلاحيات", model: "res.groups" },
    { title: "الفروع", model: "res.branch" },
    { title: "سجل التدقيق", model: "audit.log" },
    { title: "الشركات", model: "res.company" },
    { title: "قواعد السجلات", model: "record.rule" },
  ]},
  { id: "branches", title: "الفروع", icon: "🏢", menus: [
    { title: "🏢 لوحة الفروع", custom: "branches_dash", desc: "مبيعات ونواقص كل فرع" },
    { title: "➕ إنشاء فرع جديد", custom: "branch_wizard", desc: "فرع + مستخدم + صلاحيات" },
    { title: "الفروع", model: "res.branch" },
    { title: "طلبات الفروع", model: "stock.requisition", desc: "نواقص وخامات ومنتجات الفروع" },
    { title: "مبيعات فروع نقطة البيع", model: "pos.order", desc: "بيع كل فرع" },
  ]},
  { id: "mrp", title: "الإنتاج", icon: "🏭", menus: [
    { title: "طلبات إنتاج الفروع", model: "stock.requisition", defaults: { request_type: "finished" }, desc: "منتجات نهائية طلبتها الفروع" },
    { title: "أوامر الإنتاج", model: "mrp.production", desc: "تنفيذ الإنتاج واستهلاك المكونات" },
    { title: "قوائم المواد (BOM)", model: "mrp.bom", desc: "المكونات والهدر ومركز العمل" },
    { title: "التقنيات (Routing)", model: "mrp.routing.step", desc: "خطوات التصنيع" },
    { title: "أوامر التشغيل", model: "mrp.workorder", desc: "المهام على مراكز العمل" },
    { title: "مراكز العمل", model: "mrp.workcenter", desc: "العمالة والتشغيل والطاقة" },
    { title: "نقاط فحص الجودة", model: "quality.check" },
    { title: "نتائج الفحص", model: "quality.inspection" },
    { title: "المعدات", model: "maintenance.equipment" },
    { title: "طلبات الصيانة", model: "maintenance.request" },
    { title: "⚙️ تخطيط تلقائي", plan: true, desc: "توليد أوامر إنتاج حسب نقص المخزون" },
  ]},
  { id: "mrp_cost", title: "تكاليف الإنتاج", icon: "💰", menus: [
    { title: "سجلات الساعات", model: "mrp.timesheet", desc: "ساعات العمل الفعلية" },
    { title: "📊 تحليل التكلفة", report: "cost", desc: "تكلفة المواد والعمالة والإجمالي لكل أمر" },
  ]},
  { id: "hr", title: "الموارد البشرية", icon: "👔", menus: [
    { title: "الموظفون", model: "hr.employee", desc: "بيانات الموظفين والرواتب" },
    { title: "الحضور والانصراف", model: "hr.attendance" },
    { title: "الإجازات", model: "hr.leave" },
    { title: "قسائم الرواتب", model: "hr.payslip" },
    { title: "الأقسام", model: "hr.department" },
  ]},
  { id: "settings", title: "الإعدادات", icon: "⚙️", menus: [
    { title: "📥 استيراد بيانات", import: true },
    { title: "المستخدمون", model: "res.users" },
    { title: "الشركات", model: "res.company" },
    { title: "قواعد السجلات", model: "record.rule" },
    { title: "العملات", model: "res.currency" },
    { title: "الدول", model: "res.country" },
  ]},
];

/* Day/night toggle (line icons, no emoji) — brand color stays separate (🎨 droplet). */
const MOON_ICON = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';
const SUN_ICON = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>';
function toggleTheme() {
  const dark = document.documentElement.classList.toggle("dark");
  const btn = document.getElementById("theme-toggle");
  if (btn) btn.innerHTML = dark ? SUN_ICON : MOON_ICON;
  applyCurrentBrandPalette();
  try { localStorage.setItem("pyerp_theme", dark ? "dark" : "light"); } catch (e) {}
}
(function initTheme() {
  try {
    localStorage.removeItem("pyerp_theme_preset");
    localStorage.removeItem("pyerp_color");
    if (localStorage.getItem("pyerp_theme") === "dark") {
      document.documentElement.classList.add("dark");
      document.addEventListener("DOMContentLoaded", () => {
        const b = document.getElementById("theme-toggle");
        if (b) b.innerHTML = SUN_ICON;
      });
    }
  } catch (e) {}
})();

/* 🎨 brand color picker — any color, saved per device; day/night stays separate (🌙). */
const BRAND_PRESETS = [
  { name: "بنفسجي 2050", p: "#6d5efc", a: "#22d3ee" },
  { name: "سماوي", p: "#0284c7", a: "#2dd4bf" },
  { name: "فيروزي", p: "#0d9488", a: "#22d3ee" },
  { name: "أخضر", p: "#059669", a: "#84cc16" },
  { name: "ليموني", p: "#65a30d", a: "#facc15" },
  { name: "ذهبي", p: "#d97706", a: "#f59e0b" },
  { name: "برتقالي", p: "#ea580c", a: "#f43f5e" },
  { name: "أحمر", p: "#dc2626", a: "#f97316" },
  { name: "وردي", p: "#e11d48", a: "#fb7185" },
  { name: "ماجنتا", p: "#c026d3", a: "#e879f9" },
  { name: "نيلي", p: "#4f46e5", a: "#818cf8" },
  { name: "أزرق ليلي", p: "#2563eb", a: "#38bdf8" },
];
const BRAND_DEFAULT = BRAND_PRESETS[0];
function _hexToHsl(hex) {
  let h = String(hex || "").replace("#", "");
  if (h.length === 3) h = h.split("").map(c => c + c).join("");
  const n = parseInt(h || "000000", 16);
  const r = ((n >> 16) & 255) / 255, g = ((n >> 8) & 255) / 255, b = (n & 255) / 255;
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b);
  let hue = 0, s = 0;
  const l = (mx + mn) / 2;
  if (mx !== mn) {
    const d = mx - mn;
    s = l > 0.5 ? d / (2 - mx - mn) : d / (mx + mn);
    if (mx === r) hue = (g - b) / d + (g < b ? 6 : 0);
    else if (mx === g) hue = (b - r) / d + 2;
    else hue = (r - g) / d + 4;
    hue *= 60;
  }
  return { h: hue, s: s * 100, l: l * 100 };
}
function _hslToHex(h, s, l) {
  h = (((h % 360) + 360) % 360) / 360;
  s = Math.max(0, Math.min(100, s)) / 100;
  l = Math.max(0, Math.min(100, l)) / 100;
  const f = (p, q, t) => {
    if (t < 0) t += 1;
    if (t > 1) t -= 1;
    if (t < 1 / 6) return p + (q - p) * 6 * t;
    if (t < 1 / 2) return q;
    if (t < 2 / 3) return p + (q - p) * (2 / 3 - t) * 6;
    return p;
  };
  let r, g, b;
  if (s === 0) { r = g = b = l; }
  else {
    const q = l < 0.5 ? l * (1 + s) : l + s - l * s;
    const p = 2 * l - q;
    r = f(p, q, h + 1 / 3); g = f(p, q, h); b = f(p, q, h - 1 / 3);
  }
  const to = (x) => Math.round(x * 255).toString(16).padStart(2, "0");
  return "#" + to(r) + to(g) + to(b);
}
function _shiftLight(hex, dl) {
  const c = _hexToHsl(hex);
  return _hslToHex(c.h, c.s, Math.max(4, Math.min(94, c.l + dl)));
}
function _shiftHueLight(hex, deg, minL, maxL) {
  const c = _hexToHsl(hex);
  return _hslToHex(c.h + deg, Math.max(c.s, 55), Math.max(minL, Math.min(maxL, c.l + 4)));
}
function _clampLight(hex, minL, maxL) {
  const c = _hexToHsl(hex);
  return _hslToHex(c.h, c.s, Math.max(minL, Math.min(maxL, c.l)));
}
function currentBrand() {
  try {
    const b = JSON.parse(localStorage.getItem("pyerp_brand") || "null");
    if (b && b.p && b.a) return { p: b.p.toLowerCase(), a: b.a.toLowerCase() };
  } catch (e) {}
  return { p: BRAND_DEFAULT.p, a: BRAND_DEFAULT.a };
}
function _hsla(h, s, l, a) {
  h = Math.round(((h % 360) + 360) % 360);
  s = Math.round(Math.max(0, Math.min(100, s)));
  l = Math.round(Math.max(0, Math.min(100, l)));
  return a === undefined ? `hsl(${h},${s}%,${l}%)` : `hsla(${h},${s}%,${l}%,${a})`;
}
/* Mature full palette from one hue: low-saturation tints for surfaces,
   the chosen hue kept pure only for accents/actions. No fixed color. */
function _paletteFor(hex, darkMode) {
  const c = _hexToHsl(hex), h = c.h, s = c.s;
  if (!darkMode) {
    return {
      "--bg": _hsla(h, s * 0.18 + 5, 96),
      "--bg-soft": _hsla(h, s * 0.22 + 6, 93),
      "--card": _hsla(h, s * 0.15 + 4, 99, .85),
      "--border": _hsla(h, s * 0.2 + 6, 88),
      "--text": _hsla(h, s * 0.18 + 6, 13),
      "--muted": _hsla(h, s * 0.14 + 5, 44),
      "--hover": _hsla(h, s * 0.28 + 8, 95),
      "--chrome": _hsla(h, s * 0.3 + 10, 11, .94),
      "--shadow-sm": `0 1px 2px ${_hsla(h, 30, 35, .06)}`,
      "--shadow": `0 1px 3px ${_hsla(h, 30, 35, .07)}, 0 12px 32px ${_hsla(h, 32, 38, .1)}`,
      "--shadow-lg": `0 2px 6px ${_hsla(h, 30, 35, .08)}, 0 24px 64px ${_hsla(h, 35, 40, .16)}`,
    };
  }
  return {
    "--bg": _hsla(h, s * 0.26 + 8, 7),
    "--bg-soft": _hsla(h, s * 0.24 + 8, 10),
    "--card": _hsla(h, s * 0.22 + 7, 15, .78),
    "--border": _hsla(h, s * 0.3 + 10, 72, .14),
    "--text": _hsla(h, s * 0.2 + 7, 94),
    "--muted": _hsla(h, s * 0.16 + 6, 68),
    "--hover": _hsla(h, s * 0.26 + 9, 16),
    "--chrome": _hsla(h, s * 0.28 + 9, 9, .9),
    "--shadow-sm": "0 1px 2px rgba(0,0,0,.4)",
    "--shadow": "0 12px 32px rgba(0,0,0,.35)",
    "--shadow-lg": "0 24px 64px rgba(0,0,0,.5)",
  };
}
const BRAND_VARS = ["--primary", "--primary-dark", "--accent", "--bg", "--bg-soft", "--card",
  "--border", "--text", "--muted", "--hover", "--chrome", "--shadow-sm", "--shadow", "--shadow-lg"];
function _storedBrand() {
  try {
    const b = JSON.parse(localStorage.getItem("pyerp_brand") || "null");
    return (b && b.p && b.a) ? b : null;
  } catch (e) { return null; }
}
function _applyBrandVars(brand) {
  const darkMode = document.documentElement.classList.contains("dark");
  let pal = brand[darkMode ? "dark" : "light"];
  if (!pal) { // legacy save (color only): derive + store full palettes now
    brand.light = _paletteFor(brand.p, false);
    brand.dark = _paletteFor(brand.p, true);
    pal = brand[darkMode ? "dark" : "light"];
    try { localStorage.setItem("pyerp_brand", JSON.stringify(brand)); } catch (e) {}
  }
  const st = document.documentElement.style;
  st.setProperty("--primary", brand.p);
  st.setProperty("--primary-dark", brand.d || _shiftLight(brand.p, -14));
  st.setProperty("--accent", brand.a);
  for (const k in pal) st.setProperty(k, pal[k]);
}
function applyCurrentBrandPalette() {
  const b = _storedBrand();
  if (b) _applyBrandVars(b);
}
function applyBrandColor(p, a, silent) {
  p = String(p || BRAND_DEFAULT.p).toLowerCase();
  a = String(a || BRAND_DEFAULT.a).toLowerCase();
  const brand = { p: p, a: a, d: _shiftLight(p, -14), light: _paletteFor(p, false), dark: _paletteFor(p, true) };
  try { localStorage.setItem("pyerp_brand", JSON.stringify(brand)); } catch (e) {}
  _applyBrandVars(brand);
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = p;
  if (!silent) toast("تم تغيير لون النظام");
}
function resetBrandColor() {
  try { localStorage.removeItem("pyerp_brand"); } catch (e) {}
  const st = document.documentElement.style;
  BRAND_VARS.forEach(k => st.removeProperty(k));
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = BRAND_DEFAULT.p;
  closeColorPanel();
  toast("رجع اللون الافتراضي");
}
applyCurrentBrandPalette();
function closeColorPanel() {
  const p = document.getElementById("color-panel");
  if (p) p.remove();
}
function toggleColorPanel() {
  const old = document.getElementById("color-panel");
  if (old) { old.remove(); return; }
  const anchor = document.getElementById("color-toggle");
  const r = anchor ? anchor.getBoundingClientRect() : { right: window.innerWidth - 70, bottom: 64 };
  const cur = currentBrand();
  const panel = el("div", { class: "color-panel", id: "color-panel" });
  const pw = Math.min(300, window.innerWidth * 0.92);
  const leftPos = Math.min(Math.max(8, r.left), Math.max(8, window.innerWidth - pw - 8));
  panel.style.left = leftPos + "px";
  panel.style.top = (r.bottom + 10) + "px";
  panel.appendChild(el("h4", {}, "لون النظام"));
  panel.appendChild(el("div", { class: "cp-desc" }, "اختر أي لون — بتتلوّن بيه الخلفية والبطاقات والقوائم والشريط العلوي كله بتناغم هادئ، ويُحفظ على هذا الجهاز. الليل/النهار من زر القمر لوحده."));
  const grid = el("div", { class: "color-grid" });
  BRAND_PRESETS.forEach(b => {
    const active = cur.p.toLowerCase() === b.p.toLowerCase();
    grid.appendChild(el("button", {
      class: "color-swatch" + (active ? " active" : ""),
      title: b.name,
      onclick: (ev) => { ev.stopPropagation(); applyBrandColor(b.p, b.a); closeColorPanel(); },
    }, [
      el("span", { class: "sw-dot", style: "background:linear-gradient(135deg," + b.p + "," + b.a + ")" }),
      active ? el("span", { class: "sw-check" }, "✓") : null,
    ]));
  });
  panel.appendChild(grid);
  const customRow = el("div", { class: "color-custom-row" }, [
    el("label", { class: "color-custom" }, [
      el("input", {
        type: "color", id: "brand-color-input", value: cur.p,
        onchange: (ev) => {
          const v = _clampLight(ev.target.value, 35, 62);
          applyBrandColor(v, _shiftHueLight(v, 140, 42, 58));
          closeColorPanel();
        },
      }),
      el("span", {}, "أي لون آخر"),
    ]),
    el("button", { class: "btn sm", onclick: () => resetBrandColor() }, "الافتراضي"),
  ]);
  panel.appendChild(customRow);
  document.body.appendChild(panel);
  const pr = panel.getBoundingClientRect();
  if (pr.bottom > window.innerHeight - 8) {
    panel.style.top = Math.max(8, window.innerHeight - pr.height - 8) + "px";
  }
  if (pr.right > window.innerWidth - 8) {
    panel.style.left = Math.max(8, window.innerWidth - pr.width - 8) + "px";
  }
  if (pr.left < 8) panel.style.left = "8px";
  setTimeout(() => {
    const close = (ev) => {
      if (!panel.contains(ev.target)) {
        closeColorPanel();
        document.removeEventListener("pointerdown", close);
      }
    };
    document.addEventListener("pointerdown", close);
  }, 0);
}

function el(tag, attrs = {}, children = []) {
  const e = document.createElement(tag);
  for (const k in attrs) {
    if (k === "class") e.className = attrs[k];
    else if (k === "html") e.innerHTML = attrs[k];
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), attrs[k]);
    else if (attrs[k] !== null && attrs[k] !== undefined) e.setAttribute(k, attrs[k]);
  }
  const flat = [];
  (function walk(x) {
    if (x == null) return;
    if (Array.isArray(x)) x.forEach(walk);
    else flat.push(x);
  })(children);
  flat.forEach(c => {
    if (c == null) return;
    if (typeof c === "string" || typeof c === "number" || typeof c === "boolean") {
      e.appendChild(document.createTextNode(String(c)));
    } else {
      e.appendChild(c);
    }
  });
  return e;
}

function toast(msg, isErr = false) {
  const t = el("div", { class: "toast" + (isErr ? " err" : "") }, msg);
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 2600);
}

/* ---------- Top bar ---------- */
let ALLOWED_APPS = null; // null = all apps allowed
function allowedApps() {
  if (!ALLOWED_APPS || ALLOWED_APPS.all) return APPS;
  const set = new Set(ALLOWED_APPS.apps || []);
  return APPS.filter(a => set.has(a.id));
}

const ICONS = {
  sales: '<path d="M3 17l6-6 4 4 8-8"/><path d="M14 7h7v7"/>',
  purchase: '<path d="M6 6h15l-2 9H8z"/><circle cx="9" cy="20" r="1.6"/><circle cx="18" cy="20" r="1.6"/>',
  inventory: '<path d="M4 7l8-4 8 4v10l-8 4-8-4z"/><path d="M4 7l8 4 8-4"/><path d="M12 11v10"/>',
  accounting: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 10h18"/><path d="M7 15h4"/>',
  hr: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 4-6 8-6s8 2 8 6"/>',
  mrp: '<path d="M12 3l8 5v8l-8 5-8-5V8z"/><path d="M12 8l4 2.5v5L12 18l-4-2.5v-5z"/>',
  crm: '<path d="M3 12h4l3 8 4-16 3 8h4"/>',
  chat: '<path d="M4 5h16v11H9l-5 4z"/>',
};
function appIcon(id) {
  const p = ICONS[id] || ICONS.inventory;
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">' + p + '</svg>';
}

function toggleSidebar() {
  const sb = document.getElementById("sidebar");
  if (!sb) return;
  if (window.innerWidth <= 860) {
    sb.classList.remove("collapsed");
    sb.classList.toggle("open");
    document.body.classList.toggle("nav-open", sb.classList.contains("open"));
  } else {
    sb.classList.remove("open");
    document.body.classList.remove("nav-open");
    sb.classList.toggle("collapsed");
  }
}

function closeMobileNav() {
  if (window.innerWidth > 860) return;
  const sb = document.getElementById("sidebar");
  if (sb) sb.classList.remove("open");
  document.body.classList.remove("nav-open");
}

document.addEventListener("keydown", e => { if (e.key === "Escape") closeMobileNav(); });
window.addEventListener("resize", () => { if (window.innerWidth > 860) closeMobileNav(); });

function renderBottomNav() {
  const nav = document.getElementById("bottom-nav");
  if (!nav) return;
  const items = [
    ["\u1f3e0", "\u0627\u0644\u0631\u0626\u064a\u0633\u064a\u0629", () => showHome()],
    ["\u1f4c8", "\u0627\u0644\u0645\u0628\u064a\u0639\u0627\u062a", () => openApp("sales")],
    ["\u1f4e6", "\u0627\u0644\u0645\u062e\u0632\u0648\u0646", () => openApp("inventory")],
    ["\u1f4b0", "\u0627\u0644\u062d\u0633\u0627\u0628\u0627\u062a", () => openApp("accounting")],
  ];
  nav.innerHTML = "";
  items.forEach(([ic, label, fn]) => {
    nav.appendChild(el("button", { class: "bn-item", onclick: fn }, [el("span", { class: "bn-ic" }, ic), el("span", {}, label)]));
  });
}

function renderTopbar() {
  const bar = document.getElementById("topbar-apps");
  bar.innerHTML = "";
  const home = el("div", { class: "app-tab" + (currentApp === null ? " active" : "") }, "🏠 الرئيسية");
  home.onclick = () => showHome();
  bar.appendChild(home);
  allowedApps().forEach(app => {
    const tab = el("div", { class: "app-tab" + (currentApp === app.id ? " active" : "") },
      [el("span", { class: "app-ico", html: appIcon(app.id) }), app.title]);
    tab.onclick = () => openApp(app.id);
    bar.appendChild(tab);
  });
  initAppsScroll();
  updateAppsScrollUI();
}

/* Topbar app strip scrolling: ‹ › buttons + wheel + mouse drag + edge fades.
   RTL: scrollLeft is 0 at the first modules and goes negative towards the last. */
function _appsScrollState() {
  const bar = document.getElementById("topbar-apps");
  if (!bar) return null;
  const max = bar.scrollWidth - bar.clientWidth;
  const rect = bar.getBoundingClientRect();
  const first = bar.firstElementChild, last = bar.lastElementChild;
  const atStart = !first || first.getBoundingClientRect().right >= rect.right - 4;
  const atEnd = !last || last.getBoundingClientRect().left <= rect.left + 4;
  return { bar, max, atStart, atEnd };
}
function updateAppsScrollUI() {
  const st = _appsScrollState();
  const bStart = document.getElementById("apps-scroll-start");
  const bEnd = document.getElementById("apps-scroll-end");
  if (!st || !bStart || !bEnd) return;
  const overflow = st.max > 4;
  bStart.style.visibility = overflow && !st.atStart ? "visible" : "hidden";
  bEnd.style.visibility = overflow && !st.atEnd ? "visible" : "hidden";
  const fL = st.atEnd ? "black" : "transparent";
  const fR = st.atStart ? "black" : "transparent";
  const mask = overflow
    ? `linear-gradient(90deg, ${fL}, black 26px, black calc(100% - 26px), ${fR})`
    : "none";
  st.bar.style.webkitMaskImage = mask;
  st.bar.style.maskImage = mask;
}
function initAppsScroll() {
  const bar = document.getElementById("topbar-apps");
  const bStart = document.getElementById("apps-scroll-start");
  const bEnd = document.getElementById("apps-scroll-end");
  if (!bar || bar.dataset.scrollWired) return;
  bar.dataset.scrollWired = "1";
  if (bStart) bStart.onclick = () => bar.scrollBy({ left: 260, behavior: "smooth" });
  if (bEnd) bEnd.onclick = () => bar.scrollBy({ left: -260, behavior: "smooth" });
  bar.addEventListener("scroll", updateAppsScrollUI, { passive: true });
  window.addEventListener("resize", updateAppsScrollUI);
  if (window.ResizeObserver) new ResizeObserver(updateAppsScrollUI).observe(bar);
  /* mouse wheel -> horizontal */
  bar.addEventListener("wheel", (e) => {
    if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
      e.preventDefault();
      bar.scrollLeft -= e.deltaY;
    }
  }, { passive: false });
  /* drag to scroll with the mouse (content follows the pointer) */
  let dragging = false, startX = 0, startScroll = 0, moved = 0, suppress = false;
  bar.addEventListener("pointerdown", (e) => {
    if (e.pointerType !== "mouse") return;
    dragging = true; moved = 0;
    startX = e.clientX; startScroll = bar.scrollLeft;
    bar.classList.add("dragging");
  });
  bar.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    const dx = e.clientX - startX;
    moved = Math.max(moved, Math.abs(dx));
    bar.scrollLeft = startScroll + dx;
  });
  const endDrag = () => {
    if (!dragging) return;
    dragging = false;
    bar.classList.remove("dragging");
    if (moved > 6) { suppress = true; setTimeout(() => { suppress = false; }, 50); }
  };
  bar.addEventListener("pointerup", endDrag);
  bar.addEventListener("pointercancel", endDrag);
  bar.addEventListener("click", (e) => {
    if (suppress) { e.stopPropagation(); e.preventDefault(); suppress = false; }
  }, true);
  updateAppsScrollUI();
}

/* ---------- Sidebar ---------- */
function modelTitle(model) {
  try { if (MODEL_AR[model]) return MODEL_AR[model]; } catch (e) {}
  return DESCR[model] || model;
}

function curatedModelSet() {
  const s = new Set();
  APPS.forEach(a => (a.menus || []).forEach(m => { if (m.model) s.add(m.model); }));
  return s;
}

const PREFIX_ORDER = ["sale", "purchase", "stock", "product", "account", "mrp", "hr", "pos", "crm", "contract", "res", "chat", "mail", "payment", "shipping", "integration", "custom", "quality", "maintenance", "cost", "approval", "ir"];
const PREFIX_TITLES = {
  sale: "المبيعات", purchase: "المشتريات", stock: "المخزون", product: "المنتجات",
  account: "الحسابات", mrp: "الإنتاج", hr: "الموارد البشرية", pos: "نقطة البيع",
  crm: "علاقات العملاء", contract: "العقود", res: "جهات الاتصال والمستخدمون",
  chat: "الدردشة", mail: "البريد", payment: "المدفوعات", shipping: "الشحن",
  integration: "التكامل", custom: "تقارير مخصصة", quality: "الجودة", branches: "الفروع",
  maintenance: "الصيانة", cost: "التكاليف", approval: "الموافقات", ir: "النظام",
};

function catalogGroups() {
  const curated = curatedModelSet();
  const groups = {};
  ALL_MODELS.forEach(model => {
    if (curated.has(model)) return;
    const prefix = model.split(".")[0];
    (groups[prefix] = groups[prefix] || []).push(model);
  });
  return Object.keys(groups).sort((a, b) => {
    const ia = PREFIX_ORDER.indexOf(a), ib = PREFIX_ORDER.indexOf(b);
    return ((ia < 0 ? 999 : ia) - (ib < 0 ? 999 : ib)) || a.localeCompare(b);
  }).map(p => [p, groups[p].sort((x, y) => modelTitle(x).localeCompare(modelTitle(y), "ar"))]);
}

function renderSidebar(app) {
  stopPosCamera();
  const sb = document.getElementById("sidebar");
  if (!sb) return;
  sb.innerHTML = "";
  app = app || APPS.find(a => a.id === currentApp) || null;
  const search = el("input", { type: "text", placeholder: "بحث في القوائم…", class: "nav-search" });
  search.oninput = () => {
    const q = search.value.trim();
    const nodes = Array.from(sb.querySelectorAll(".nav-item, .nav-group-title"));
    nodes.forEach(n => {
      if (n.classList.contains("nav-item"))
        n.style.display = (!q || n.textContent.includes(q)) ? "" : "none";
    });
    nodes.forEach((n, i) => {
      if (!n.classList.contains("nav-group-title")) return;
      let visible = false;
      for (let j = i + 1; j < nodes.length; j++) {
        if (nodes[j].classList.contains("nav-group-title")) break;
        if (nodes[j].style.display !== "none") { visible = true; break; }
      }
      n.style.display = visible ? "" : "none";
    });
  };
  sb.appendChild(search);
  if (app) {
    sb.appendChild(el("div", { class: "nav-group-title" }, app.title));
    (app.menus || []).forEach(menu => {
      const item = el("div", { class: "nav-item" +
        (currentMenuKey === menuKey(menu) ? " active" : "") },
        [el("span", { class: "nav-ico" }, menu.icon || "•"), el("span", { class: "nav-label" }, menu.title)]);
      item.onclick = () => { closeMobileNav(); openList(menu); };
      sb.appendChild(item);
    });
  }
  const groups = catalogGroups();
  const total = groups.reduce((n, g) => n + g[1].length, 0);
  if (total) {
    sb.appendChild(el("div", { class: "nav-group-title nav-catalog-title" }, "كل النماذج (" + total + ")"));
    groups.forEach(([prefix, models]) => {
      sb.appendChild(el("div", { class: "nav-group-title nav-sub-title" }, PREFIX_TITLES[prefix] || prefix));
      models.forEach(model => {
        const menu = { title: modelTitle(model), model };
        const item = el("div", { class: "nav-item nav-catalog-item" +
          (currentMenuKey === menuKey(menu) ? " active" : "") },
          [el("span", { class: "nav-ico" }, "•"),
           el("span", { class: "nav-label" }, menu.title),
           el("span", { class: "nav-model" }, model)]);
        item.onclick = () => { closeMobileNav(); openList(menu); };
        sb.appendChild(item);
      });
    });
  }
}

function menuKey(m) { return m.custom ? ("custom:" + m.custom) : (m.report ? ("report:" + m.report) : (m.import ? "import" : (m.plan ? "plan" : (m.model + JSON.stringify(m.domain || []))))); }
let currentMenuKey = null;
let currentMenuObj = null;

/* ---------- Views ---------- */
function openApp(appId) {
  if (ALLOWED_APPS && !ALLOWED_APPS.all && !(ALLOWED_APPS.apps || []).includes(appId)) {
    toast("لا تملك صلاحية لهذا التطبيق", true); return;
  }
  currentApp = appId;
  currentModel = null;
  currentMenuKey = null;
  renderTopbar();
  const app = APPS.find(a => a.id === appId);
  renderSidebar(app);
  showWelcome(app);
}


document.addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    const q = prompt("بحث سريع (model/menu):");
    if (!q) return;
    const term = q.toLowerCase();
    for (const app of APPS) {
      for (const m of app.menus) {
        if ((m.title || "").toLowerCase().includes(term) || (m.model || "").toLowerCase().includes(term)) {
          openApp(app.id); setTimeout(() => openList(m), 50); return;
        }
      }
    }
    toast("لم يُعثر على نتيجة", true);
  }
});

async function showHome() {
  navPush({ v: "page", page: "home" });
  currentApp = null;
  currentModel = null;
  currentMenuKey = null;
  renderTopbar(); renderBottomNav();
  renderSidebar(null);
  const content = document.getElementById("content");
  content.innerHTML = "";

  const hero = el("div", { style:
"background:linear-gradient(135deg,#714b67,#875a7b);color:#fff;border-radius:14px;padding:22px 26px;margin-bottom:18px;box-shadow:0 10px 30px rgba(113,75,103,.28)" }, [
    el("div", { style: "font-size:22px;font-weight:800" }, "لوحة التحكم"),
    el("div", { style: "opacity:.9;margin-top:4px;font-size:13.5px" }, "نظرة شاملة على أداء أعمالك اليوم"),
  ]);
  const QA = [
    ["أمر بيع", "sale.order", null],
    ["أمر شراء", "purchase.order", null],
    ["استلام خامة", "stock.picking", { picking_type: "incoming" }],
    ["شحن", "stock.picking", { picking_type: "outgoing" }],
    ["صرف للإنتاج", "stock.picking", { picking_type: "production" }],
    ["نقل داخلي", "stock.picking", { picking_type: "internal" }],
    ["منتج جديد", "product.product", null],
    ["عميل جديد", "res.partner", { customer: true }],
    ["مورد جديد", "res.partner", { supplier: true }],
    ["جرد جديد", "stock.inventory", null],
    ["فاتورة مبيعات", "account.move", null],
  ];
  const qbar = el("div", { style: "display:flex;flex-wrap:wrap;gap:9px;margin-bottom:16px" });
  QA.forEach(([t, m, d]) => {
    qbar.appendChild(el("button", {
      class: "btn",
      style: "background:var(--card);border:1px solid var(--border);border-radius:10px;padding:10px 14px;font-weight:700;box-shadow:var(--shadow)",
      onclick: () => openForm(m, null, { title: t, defaults: d || {} }),
    }, t));
  });
  content.appendChild(qbar);
  const wrap = el("div");
  content.appendChild(wrap);
  try {
    const d = await rpc("account.report", "home");
    const k = d.kpi, c = d.counts;
    const tiles = [
      ["المبيعات", k.sales, "📈", "#714b67"], ["المشتريات", k.purchases, "🛒", "#875a7b"],
      ["النقدية", k.cash, "💵", "#16a34a"], ["العملاء (مدينون)", k.receivables, "👛", "#2563eb"],
      ["الموردون (دائنون)", k.payables, "📤", "#dc2626"], ["قيمة المخزون", k.stock_value, "📦", "#d97706"],
      ["نواقص المخزون", k.low_stock, "⚠️", "#dc2626"],
    ];
    const grid = el("div", { style: "display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:14px" });
    tiles.forEach(([label, val, ic, col], ti) => {
      const trend = (ti === 0 && d.deltas && d.deltas.sales != null) ? d.deltas.sales : null;
      const badge = trend == null ? null : el("div", {
        style: "font-size:11.5px;font-weight:800;margin-top:6px;color:" + (trend >= 0 ? "#16a34a" : "#dc2626") }, (trend >= 0 ? "\u25b2 " : "\u25bc ") + Math.abs(trend) + "% مقارنة بالشهر السابق");
      grid.appendChild(el("div", { class: "kpi-tile", style: "border-top:3px solid " + col }, [
        el("div", { style: "display:flex;justify-content:space-between;align-items:center" }, [
          el("div", { style: "font-size:22px" }, ic),
          el("div", { class: "kpi-num", style: "font-size:19px;font-weight:800;color:" + col }, Number(val || 0).toLocaleString("en-US")),
        ]),
        el("div", { style: "color:var(--muted);font-size:12.5px;margin-top:8px;font-weight:600" }, label),
        badge,
      ]));
    });
    wrap.appendChild(grid);

    const counts = [
      ["أوامر بيع", c.sale_orders, "🧾"], ["أوامر شراء", c.purchase_orders, "📥"],
      ["أذونات نقل", c.pickings, "🚚"], ["أوامر إنتاج", c.production, "🏭"], ["طلبات POS", c.pos_orders, "🧾"],
    ];
    const crow = el("div", { style: "display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:12px;margin-top:14px" });
    counts.forEach(([label, val, ic]) => {
      crow.appendChild(el("div", { class: "kpi-mini" }, [
        el("div", { style: "font-size:20px" }, ic),
        el("div", { style: "font-size:22px;font-weight:800;margin-top:4px" }, val),
        el("div", { style: "color:var(--muted);font-size:12px;margin-top:2px" }, label),
      ]));
    });
    wrap.appendChild(crow);

    // charts row
    const row = el("div", { style: "display:grid;grid-template-columns:2fr 1fr;gap:16px;margin-top:18px" });
    // sales area chart
    const months = d.sales_by_month || [];
    const W = 520, H = 200, pad = 30;
    const max = Math.max(1, ...months.map(m => m.amount));
    const pts = months.map((m, i) => {
      const x = pad + i * ((W - pad * 2) / Math.max(1, months.length - 1));
      const y = H - pad - (m.amount / max) * (H - pad * 2);
      return [x, y];
    });
    let line = "", area = "";
    pts.forEach((p, i) => { line += (i ? " L" : "M") + p[0] + "," + p[1]; });
    if (pts.length) area = "M" + pts[0][0] + "," + (H - pad) + " " + line.replace(/^M/, "L") + " L" + pts[pts.length - 1][0] + "," + (H - pad) + " Z";
    const dots = pts.map(p => `<circle cx="${p[0]}" cy="${p[1]}" r="4" fill="#714b67"/>`).join("");
    const labels = months.map((m, i) => `<text x="${pts[i][0]}" y="${H - 8}" font-size="10" fill="#6b7280" text-anchor="middle">${m.month}</text>`).join("");
    const svg = `<svg width="100%" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" style="max-height:200px"><path d="${area}" fill="rgba(113,75,103,.12)"/><path d="${line}" fill="none" stroke="#714b67" stroke-width="2.5"/>${dots}${labels}</svg>`;
    row.appendChild(el("div", { class: "glass-card" }, [
      el("div", { style: "font-weight:700;color:var(--primary-dark);margin-bottom:10px" }, "المبيعات آخر 6 أشهر"),
      el("div", { html: svg }),
    ]));

    // donut sales vs purchases
    const s = d.donut.sales, p = d.donut.purchases, tot = s + p || 1;
    const r = 54, circ = 2 * Math.PI * r;
    const sLen = (s / tot) * circ, pLen = (p / tot) * circ;
    const donut = `<svg width="140" height="140" viewBox="0 0 140 140"><circle cx="70" cy="70" r="${r}" fill="none" stroke="#eee" stroke-width="18"/><circle cx="70" cy="70" r="${r}" fill="none" stroke="#714b67" stroke-width="18" stroke-dasharray="${sLen} ${circ - sLen}" transform="rotate(-90 70 70)"/><circle cx="70" cy="70" r="${r}" fill="none" stroke="#d97706" stroke-width="18" stroke-dasharray="${pLen} ${circ - pLen}" stroke-dashoffset="${-sLen}" transform="rotate(-90 70 70)"/><text x="70" y="66" font-size="13" font-weight="700" fill="#1f2937" text-anchor="middle">${tot.toFixed(0)}</text><text x="70" y="84" font-size="9" fill="#6b7280" text-anchor="middle">الإجمالي</text></svg>`;
    row.appendChild(el("div", { class: "glass-card", style: "text-align:center" }, [
      el("div", { style: "font-weight:700;color:var(--primary-dark);margin-bottom:10px" }, "مبيعات / مشتريات"),
      el("div", { html: donut }),
      el("div", { style: "display:flex;justify-content:center;gap:14px;margin-top:10px;font-size:12px" }, [
        el("span", {}, [el("span", { style: "display:inline-block;width:10px;height:10px;background:#714b67;border-radius:2px;margin-inline-end:4px" }), "مبيعات " + s.toFixed(0)]),
        el("span", {}, [el("span", { style: "display:inline-block;width:10px;height:10px;background:#d97706;border-radius:2px;margin-inline-end:4px" }), "مشتريات " + p.toFixed(0)]),
      ]),
    ]));
    wrap.appendChild(row);

    // interactive analytics with period comparison
    const anaCard = el("div", { class: "glass-card", style: "margin-top:18px" });
    const anaHead = el("div", { style: "display:flex;align-items:center;gap:10px;margin-bottom:12px" }, [
      el("div", { style: "font-weight:700;color:var(--primary-dark)" }, "تحليلات المبيعات (مقارنة بالفترة السابقة)"),
      el("div", { class: "spacer" }),
    ]);
    const anaBody = el("div");
    anaCard.appendChild(anaHead);
    anaCard.appendChild(anaBody);
    wrap.appendChild(anaCard);
    drawAnalytics(anaHead, anaBody, 30);

    const brow = el("div", { style: "display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:18px" });
    const top = d.top_products || [];
    brow.appendChild(el("div", { class: "glass-card" }, [
      el("div", { style: "font-weight:700;color:var(--primary-dark);margin-bottom:10px" }, "المنتجات الأكثر مبيعاً"),
      top.length ? el("table", { class: "data" }, [
        el("thead", {}, el("tr", {}, [el("th", {}, "المنتج"), el("th", {}, "الكمية"), el("th", {}, "المبلغ")])),
        el("tbody", {}, top.map(t => el("tr", {}, [el("td", {}, t.product), el("td", {}, t.qty), el("td", {}, t.amount)]))),
      ]) : el("div", { class: "empty" }, "لا توجد مبيعات بعد"),
    ]));
    const low = d.low_stock_list || [];
    const lowHead = el("div", { style: "display:flex;align-items:center;gap:10px;margin-bottom:10px" }, [
      el("div", { style: "font-weight:700;color:var(--danger)" }, "نواقص المخزون"),
      el("div", { class: "spacer" }),
    ]);
    if (low.length) lowHead.appendChild(el("button", { class: "btn sm primary", onclick: async () => {
      try {
        const r = await rpc("stock.reordering.rule", "action_order_all", [null]);
        toast("تم إنشاء " + (r.created || 0) + " طلب شراء مسودة للنواقص ✔");
        showHome();
      } catch (e) { toast(e.message, true); }
    } }, "🛒 إنشاء طلبات الشراء"));
    brow.appendChild(el("div", { class: "glass-card" }, [
      lowHead,
      low.length ? el("table", { class: "data" }, [
        el("thead", {}, el("tr", {}, [el("th", {}, "المنتج"), el("th", {}, "الموقع"), el("th", {}, "المتاح"), el("th", {}, "الحد الأدنى")])),
        el("tbody", {}, low.map(t => el("tr", {}, [el("td", {}, t.product), el("td", {}, t.location || "—"), el("td", {}, t.qty), el("td", {}, t.min)]))),
      ]) : el("div", { class: "empty" }, "لا توجد نواقص"),
    ]));
    wrap.appendChild(brow);

    const row3 = el("div", { style: "display:grid;grid-template-columns:1.4fr 1fr;gap:16px;margin-top:18px" });
    const cf = d.cash_flow || [];
    const CW = 520, CH = 190, cp = 28;
    const cmax = Math.max(1, ...cf.map(x => Math.max(x.in, x.out)));
    const bw = cf.length ? (CW - cp * 2) / cf.length : 0;
    let bars = "";
    cf.forEach((x, i) => {
      const cx = cp + i * bw;
      const hin = (x.in / cmax) * (CH - cp * 2);
      const hout = (x.out / cmax) * (CH - cp * 2);
      bars += `<rect x="${cx + bw * 0.12}" y="${CH - cp - hin}" width="${bw * 0.32}" height="${hin}" fill="#16a34a" rx="2"/>`;
      bars += `<rect x="${cx + bw * 0.52}" y="${CH - cp - hout}" width="${bw * 0.32}" height="${hout}" fill="#dc2626" rx="2"/>`;
      bars += `<text x="${cx + bw / 2}" y="${CH - 8}" font-size="9" fill="#6b7280" text-anchor="middle">${x.month}</text>`;
    });
    const csvg = `<svg width="100%" viewBox="0 0 ${CW} ${CH}" style="max-height:190px">${bars}</svg>`;
    row3.appendChild(el("div", { class: "glass-card" }, [
      el("div", { style: "font-weight:700;color:var(--primary-dark);margin-bottom:10px" }, "\u0627\u0644\u062a\u062f\u0641\u0642 \u0627\u0644\u0646\u0642\u062f\u064a (\u0648\u0627\u0631\u062f / \u0635\u0627\u062f\u0631)"),
      el("div", { html: csvg }),
      el("div", { style: "display:flex;gap:14px;font-size:12px;margin-top:6px" }, [
        el("span", {}, [el("span", { style: "display:inline-block;width:10px;height:10px;background:#16a34a;border-radius:2px;margin-inline-end:4px" }), "\u0648\u0627\u0631\u062f"]),
        el("span", {}, [el("span", { style: "display:inline-block;width:10px;height:10px;background:#dc2626;border-radius:2px;margin-inline-end:4px" }), "\u0635\u0627\u062f\u0631"]),
      ]),
    ]));
    const rc = d.recent || [];
    row3.appendChild(el("div", { class: "glass-card" }, [
      el("div", { style: "font-weight:700;color:var(--primary-dark);margin-bottom:10px" }, "\u0622\u062e\u0631 \u0627\u0644\u0646\u0634\u0627\u0637"),
      rc.length ? el("table", { class: "data" }, [
        el("thead", {}, el("tr", {}, [el("th", {}, "\u0627\u0644\u0639\u0645\u0644\u064a\u0629"), el("th", {}, "\u0627\u0644\u0646\u0645\u0648\u0630\u062c"), el("th", {}, "\u0627\u0644\u062a\u0627\u0631\u064a\u062e")])),
        el("tbody", {}, rc.map(r => el("tr", {}, [el("td", {}, r.action), el("td", {}, r.model), el("td", {}, r.date)]))),
      ]) : el("div", { class: "empty" }, "\u0644\u0627 \u064a\u0648\u062c\u062f \u0646\u0634\u0627\u0637"),
    ]));
    wrap.appendChild(row3);

    const tc = d.top_customers || [];
    if (tc.length) {
      wrap.appendChild(el("div", { class: "glass-card", style: "margin-top:18px" }, [
        el("div", { style: "font-weight:700;color:var(--primary-dark);margin-bottom:10px" }, "\u0623\u0643\u0628\u0631 \u0627\u0644\u0639\u0645\u0644\u0627\u0621"),
        el("table", { class: "data" }, [
          el("thead", {}, el("tr", {}, [el("th", {}, "\u0627\u0644\u0639\u0645\u064a\u0644"), el("th", {}, "\u0627\u0644\u0645\u0628\u0644\u063a")])),
          el("tbody", {}, tc.map(r => el("tr", {}, [el("td", {}, r.name), el("td", {}, r.amount)]))),
        ]),
      ]));
    }
  } catch (e) { wrap.appendChild(el("div", { class: "empty" }, "خطأ: " + e.message)); }
}

async function drawAnalytics(head, body, days) {
  const seg = el("div", { style: "display:flex;gap:4px;background:var(--bg-soft);padding:3px;border-radius:8px;border:1px solid var(--border)" });
  [7, 30, 90].forEach(n => {
    const b = el("button", { class: "btn sm", style: "border:none;background:" + (n === days ? "var(--card)" : "transparent") }, n + " يوم");
    b.onclick = () => { drawAnalytics(head, body, n); };
    seg.appendChild(b);
  });
  head.querySelector(".spacer").after(seg);
  body.innerHTML = "";
  let d;
  try { d = await rpc("account.report", "analytics", [days]); }
  catch (e) { body.appendChild(el("div", { class: "empty" }, "خطأ: " + e.message)); return; }
  const summary = el("div", { style: "display:flex;gap:18px;margin-bottom:10px;font-size:13px" }, [
    el("span", {}, "الفترة الحالية: " + Number(d.current_total).toLocaleString("en-US")),
    el("span", {}, "السابقة: " + Number(d.previous_total).toLocaleString("en-US")),
    el("span", { style: "font-weight:800;color:" + (d.growth >= 0 ? "var(--ok)" : "var(--danger)") },
      (d.growth >= 0 ? "▲ +" : "▼ ") + d.growth + "%"),
  ]);
  body.appendChild(summary);
  const W = 640, H = 200, pad = 30;
  const cur = d.current.map(x => x.amount), prev = d.previous.map(x => x.amount);
  const max = Math.max(1, ...cur, ...prev);
  const n = cur.length;
  const x = i => pad + (W - 2 * pad) * (n <= 1 ? 0 : i / (n - 1));
  const y = v => H - pad - (H - 2 * pad) * (v / max);
  const path = arr => arr.map((v, i) => (i ? "L" : "M") + x(i).toFixed(1) + " " + y(v).toFixed(1)).join(" ");
  const svg = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" style="max-width:100%">
    <line x1="${pad}" y1="${H - pad}" x2="${W - pad}" y2="${H - pad}" stroke="var(--border)"/>
    <line x1="${pad}" y1="${pad}" x2="${pad}" y2="${H - pad}" stroke="var(--border)"/>
    <path d="${path(prev)}" fill="none" stroke="#d97706" stroke-width="2" stroke-dasharray="5 4"/>
    <path d="${path(cur)}" fill="none" stroke="#714b67" stroke-width="2.5"/>
    ${cur.map((v, i) => `<circle class="pt" data-i="${i}" cx="${x(i)}" cy="${y(v)}" r="3.5" fill="#714b67"><title>${d.current[i].date}: ${v}</title></circle>`).join("")}
  </svg>`;
  const chart = el("div", { html: svg, style: "position:relative" });
  const tip = el("div", { style: "position:absolute;display:none;background:var(--primary-dark);color:#fff;padding:4px 8px;border-radius:6px;font-size:12px;pointer-events:none;white-space:nowrap" });
  chart.appendChild(tip);
  chart.querySelectorAll(".pt").forEach(pt => {
    pt.addEventListener("mouseenter", () => {
      const i = +pt.getAttribute("data-i");
      tip.textContent = d.current[i].date + " — " + Number(cur[i]).toLocaleString("en-US");
      tip.style.display = "block";
      tip.style.left = pt.getAttribute("cx") + "px";
      tip.style.top = (pt.getAttribute("cy") - 28) + "px";
    });
    pt.addEventListener("mouseleave", () => tip.style.display = "none");
  });
  body.appendChild(chart);
  body.appendChild(el("div", { style: "display:flex;gap:16px;margin-top:8px;font-size:12px" }, [
    el("span", {}, [el("span", { style: "display:inline-block;width:14px;height:3px;background:#714b67;vertical-align:middle;margin-inline-end:4px" }), "الحالية"]),
    el("span", {}, [el("span", { style: "display:inline-block;width:14px;height:3px;background:#d97706;vertical-align:middle;margin-inline-end:4px" }), "السابقة"]),
  ]));
}

function showWelcome(app) {
  navPush({ v: "page", page: "appHome", appId: app.id });
  const content = document.getElementById("content");
  content.innerHTML = "";
  const cards = el("div", { class: "cards" });
  app.menus.forEach(menu => {
    const card = el("div", { class: "card", onclick: () => openList(menu) }, [
      el("div", { class: "card-icon", html: appIcon(app.id) }),
      el("div", { class: "card-title" }, menu.title),
      el("div", { class: "card-desc" }, menu.desc || "عرض وإدارة السجلات"),
    ]);
    cards.appendChild(card);
  });
  content.appendChild(el("div", { class: "welcome" }, [
    el("h1", {}, app.title),
    el("p", {}, "اختر من البطاقات أو القائمة الجانبية."),
    cards,
  ]));
}

async function openPlan() {
  currentModel = null;
  currentMenuKey = "plan";
  renderSidebar(APPS.find(a => a.id === currentApp));
  const content = document.getElementById("content");
  content.innerHTML = "";
  content.appendChild(el("div", { class: "view-head" }, [el("h2", {}, "التخطيط التلقائي")]));
  const wrap = el("div");
  wrap.appendChild(el("p", { class: "card-desc" },
    "يفحص المنتجات التي انخفضت عن الحد الأدنى لقواعد إعادة الطلب، وينشئ أوامر إنتاج مسودة بالكميات الناقصة."));
  const btn = el("button", { class: "btn primary", style: "margin-top:12px" }, "⚙️ تشغيل التخطيط");
  const res = el("div", { style: "margin-top:14px" });
  btn.onclick = async () => {
    res.innerHTML = "";
    try {
      const ids = await rpc("mrp.production", "plan");
      res.appendChild(el("div", { class: "card-desc" },
        ids.length ? `تم إنشاء ${ids.length} أمر إنتاج: ${ids.join(", ")}` : "لا يوجد نقص في المخزون."));
      toast("تم التخطيط ✔");
    } catch (e) { toast(e.message, true); }
  };
  wrap.appendChild(btn);
  wrap.appendChild(res);
  content.appendChild(wrap);
}

async function openImport() {
  currentModel = null;
  currentMenuKey = "import";
  renderSidebar(APPS.find(a => a.id === currentApp));
  const content = document.getElementById("content");
  content.innerHTML = "";
  content.appendChild(el("div", { class: "view-head" }, [el("h2", {}, "استيراد بيانات CSV")]));
  const wrap = el("div", { style: "max-width:700px" });
  wrap.appendChild(el("p", { class: "card-desc" },
    "اختر الموديول ثم الصق محتوى CSV (السطر الأول = أسماء الحقول)."));
  const modelSel = el("select", { style: "width:100%;padding:10px;border:1px solid var(--border);border-radius:9px;margin-bottom:14px" });
  const importable = ["res.partner","product.product","product.category","res.users"];
  importable.forEach(m => modelSel.appendChild(el("option", { value: m }, m)));
  wrap.appendChild(modelSel);
  const hint = el("div", { class: "card-desc", style: "margin-bottom:10px" });
  wrap.appendChild(hint);
  const ta = el("textarea", { style: "width:100%;min-height:220px;padding:12px;border:1px solid var(--border);border-radius:9px;font-family:monospace" }, "");
  wrap.appendChild(ta);
  const result = el("div", { style: "margin-top:14px" });
  wrap.appendChild(result);
  const btn = el("button", { class: "btn primary", style: "margin-top:12px" }, "استيراد");
  btn.onclick = async () => {
    result.innerHTML = "";
    try {
      const r = await rpcSys("import_csv", { model: modelSel.value, csv: ta.value });
      result.appendChild(el("div", { class: "card-desc" },
        `تم استيراد ${r.created} سجل. ${r.errors.length ? "أخطاء: " + r.errors.join(" | ") : ""}`));
      toast("تم الاستيراد ✔");
    } catch (e) { toast(e.message, true); }
  };
  wrap.appendChild(btn);
  async function updateHint() {
    try {
      const fields = await rpc(modelSel.value, "fields_get");
      const keys = Object.keys(fields).filter(k => !["id","active"].includes(k)).slice(0, 8);
      hint.textContent = "الحقول المقترحة: " + keys.join(", ");
      if (!ta.value) ta.value = keys.join(",") + "\n";
    } catch (e) { toast(e.message || String(e), true); }
  }
  modelSel.onchange = updateHint;
  updateHint();
  content.appendChild(wrap);
}

function stopPosCamera() {
  try { if (window.__posStopCam) window.__posStopCam(); } catch (e) {}
}

async function findProductByBarcode(code, cache) {
  code = String(code || "").trim();
  if (!code) return null;
  if (cache) {
    const hit = cache.find(x => String(x.barcode || "") === code);
    if (hit) return hit;
  }
  const ids = await rpc("product.product", "search", [[["barcode", "=", code]]]);
  if (!ids.length) return null;
  const recs = await rpc("product.product", "read", [ids], { fields: ["id", "name", "list_price", "barcode", "categ_id", "standard_price", "qty_available"] });
  const p = recs && recs[0];
  if (p && cache && !cache.find(x => x.id === p.id)) cache.push(p);
  return p || null;
}

function asIdVal(v) { return Array.isArray(v) ? v[0] : (v || null); }

const SCAN_LINE_MODELS = {
  "stock.picking": { line: "stock.move", link: "picking_id", qty: "product_uom_qty", defaults: (p, rec) => ({ price_unit: Number(p.standard_price || 0) }) },
  "stock.inventory": { line: "stock.inventory.line", link: "inventory_id", qty: "counted_qty", defaults: (p, rec) => ({ location_id: asIdVal(rec.location_id), theoretical_qty: Number(p.qty_available || 0) }) },
  "sale.order": { line: "sale.order.line", link: "order_id", qty: "product_uom_qty", defaults: (p) => ({ price_unit: Number(p.list_price || 0) }) },
  "purchase.order": { line: "purchase.order.line", link: "order_id", qty: "product_qty", defaults: (p) => ({ price_unit: Number(p.standard_price || 0) }) },
  "pos.order": { line: "pos.order.line", link: "order_id", qty: "qty", defaults: (p) => ({ price_unit: Number(p.list_price || 0) }) },
  "stock.requisition": { line: "stock.requisition.line", link: "requisition_id", qty: "qty_needed", defaults: (p) => ({ qty_on_hand: Number(p.qty_available || 0) }) },
};

async function addScannedLine(model, id, rec, code) {
  const cfg = SCAN_LINE_MODELS[model];
  if (!cfg) return null;
  code = String(code || "").trim();
  if (!code) return null;
  const p = await findProductByBarcode(code);
  if (!p) { toast("منتج غير معروف بالباركود: " + code, true); return null; }
  const existing = await rpc(cfg.line, "search", [[[cfg.link, "=", id], ["product_id", "=", p.id]]]);
  if (existing.length) {
    const cur = await rpc(cfg.line, "read", [existing[0]], { fields: [cfg.qty] });
    const newQty = Number(((cur && cur[0] || {})[cfg.qty]) || 0) + 1;
    await rpc(cfg.line, "write", [existing[0], { [cfg.qty]: newQty }]);
  } else {
    const vals = Object.assign({}, cfg.defaults(p, rec || {}), { [cfg.link]: id, product_id: p.id, [cfg.qty]: 1 });
    if (cfg.line === "stock.inventory.line" && !vals.location_id) {
      try {
        const locs = await rpc("stock.location", "search", [[["usage", "=", "internal"]]], { limit: 1 });
        if (locs.length) vals.location_id = locs[0];
      } catch (e) {}
    }
    await rpc(cfg.line, "create", [vals]);
  }
  try { await rpc(model, "recompute", [id]); } catch (e) {}
  return p;
}

async function printBarcodeLabel(model, id) {
  const recs = await rpc(model, "read", [id]);
  const rec = recs && recs[0];
  if (!rec) return;
  let title = "", code = rec.barcode || "", sub = "";
  if (model === "stock.lot") {
    if (!code) code = await rpc("stock.lot", "action_generate_barcode", [id]);
    const prod = Array.isArray(rec.product_id) ? rec.product_id[1] : ("#" + asIdVal(rec.product_id));
    title = prod + " — دفعة: " + (rec.name || "");
    if (rec.expiration_date) sub = "ينتهي في: " + rec.expiration_date;
    if (rec.production_date) sub += (sub ? " · " : "") + "إنتاج: " + rec.production_date;
  } else {
    title = rec.name || "";
    if (rec.default_code) sub = "المرجع: " + rec.default_code;
  }
  if (!code) { toast("لا يوجد باركود — ولّده أولاً من زر توليد الباركود", true); return; }
  const copies = Math.min(50, Math.max(1, parseInt(prompt("عدد الملصقات:", "1")) || 1));
  const esc = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;");
  let labels = "";
  for (let i = 0; i < copies; i++) {
    labels += '<div class="label"><div class="t">' + esc(title) + '</div><svg class="bc"></svg><div class="c">' + esc(code) + '</div>' + (sub ? '<div class="s">' + esc(sub) + '</div>' : "") + '</div>';
  }
  const w = window.open("", "_blank");
  if (!w) { toast("اسمح بالنوافذ المنبثقة لطباعة الملصق", true); return; }
  w.document.write("<!DOCTYPE html><html dir=\"rtl\"><head><meta charset=\"utf-8\"><title>ملصق باركود</title>"
    + "<script src=\"https://cdn.jsdelivr.net/npm/jsbarcode@3.11.6/dist/JsBarcode.all.min.js\"><\/script>"
    + "<style>body{font-family:Arial,sans-serif;text-align:center;margin:8px}.label{border:1px solid #333;border-radius:8px;padding:10px 8px;margin:0 auto 10px;width:300px;page-break-inside:avoid}.t{font-weight:bold;font-size:15px;margin-bottom:4px}.c{font-family:monospace;font-size:16px;letter-spacing:2px}.s{font-size:12px;color:#444}</style></head><body>"
    + labels
    + "<script>document.querySelectorAll('.bc').forEach(function(s){try{JsBarcode(s," + JSON.stringify(code) + ",{format:'CODE128',displayValue:false,height:60,width:2.2});}catch(e){}});setTimeout(function(){window.print();},300);<\/script>"
    + "</body></html>");
  w.document.close();
}

async function openLotTrace() {
  stopPosCamera();
  currentModel = null; currentMenuKey = "lot_trace";
  renderSidebar(APPS.find(a => a.id === "inventory"));
  const content = document.getElementById("content");
  content.innerHTML = "";
  content.appendChild(el("div", { class: "view-head" }, [el("h2", {}, "🔍 تتبع دفعة / تشغيلة")]));
  const codeI = el("input", { type: "text", class: "scan-input", placeholder: "امسح أو اكتب باركود الدفعة أو رقمها…", autocomplete: "off" });
  const out = el("div", { style: "margin-top:14px" }, el("div", { class: "empty" }, "امسح ملصق باركود الدفعة لعرض حركتها من الاستلام حتى البيع"));
  const goBtn = el("button", { class: "btn primary", onclick: () => traceCode(codeI.value) }, "🔍 تتبع");
  content.appendChild(el("div", { class: "scan-bar" }, [codeI, goBtn]));
  const camMsg = el("div", { style: "min-height:22px;font-weight:700;margin-bottom:8px" });
  const camBtn = el("button", { class: "btn primary", style: "width:100%;margin-bottom:10px;padding:13px;font-size:15px" }, "📷 مسح باركود الدفعة بالكاميرا");
  const camVideo = el("video", { class: "pos-cam-video", autoplay: "autoplay", playsinline: "playsinline", muted: "muted" });
  const camWrap = el("div", { class: "pos-cam-wrap", style: "display:none" }, [camVideo]);
  content.appendChild(camMsg);
  content.appendChild(camBtn);
  content.appendChild(camWrap);
  content.appendChild(out);
  codeI.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); traceCode(codeI.value); } };
  setTimeout(() => codeI.focus(), 50);

  /* 📷 camera scan of the lot label (same engine as POS / branch receipt) */
  let camStream = null, camTimer = null, camReader = null, camRunning = false;
  let lastCode = "", lastCodeAt = 0;

  function stopTraceCamera() {
    camRunning = false;
    if (camTimer) { clearInterval(camTimer); camTimer = null; }
    if (camReader) { try { camReader.reset(); } catch (e) {} camReader = null; }
    if (camStream) { camStream.getTracks().forEach(t => { try { t.stop(); } catch (e) {} }); camStream = null; }
    try { camVideo.srcObject = null; } catch (e) {}
    camWrap.style.display = "none";
    camBtn.textContent = "📷 مسح باركود الدفعة بالكاميرا";
  }
  window.__posStopCam = stopTraceCamera;

  function onScannedCode(raw) {
    const code = String(raw || "").trim();
    if (!code) return;
    const now = Date.now();
    if (code === lastCode && now - lastCodeAt < 1500) return;
    lastCode = code; lastCodeAt = now;
    codeI.value = code;
    camMsg.textContent = "✔ تم مسح: " + code;
    camMsg.style.color = "var(--ok)";
    try { if (navigator.vibrate) navigator.vibrate(60); } catch (e) {}
    stopTraceCamera();
    traceCode(code);
  }

  async function startTraceCamera() {
    if (camRunning) { stopTraceCamera(); return; }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      camMsg.textContent = "الكاميرا غير متاحة في هذا المتصفح — اكتب الباركود يدوياً";
      camMsg.style.color = "var(--danger)";
      return;
    }
    try {
      camStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false });
    } catch (e) {
      camMsg.textContent = "تعذر فتح الكاميرا: " + (e.message || String(e)) + " — اكتب الباركود يدوياً (تأكد من فتح النظام عبر HTTPS على الهاتف)";
      camMsg.style.color = "var(--danger)";
      return;
    }
    camVideo.srcObject = camStream;
    camWrap.style.display = "";
    camRunning = true;
    camBtn.textContent = "⏹ إيقاف الكاميرا";
    camMsg.textContent = "وجّه الكاميرا لملصق باركود الدفعة…";
    camMsg.style.color = "var(--muted)";
    try { await camVideo.play(); } catch (e) {}
    if ("BarcodeDetector" in window) {
      let detector = null;
      try { detector = new BarcodeDetector({ formats: ["ean_13", "ean_8", "upc_a", "upc_e", "code_128", "code_39", "qr_code"] }); } catch (e) { detector = null; }
      if (detector) {
        camTimer = setInterval(async () => {
          if (!camRunning) return;
          try {
            const codes = await detector.detect(camVideo);
            if (codes && codes.length) onScannedCode(codes[0].rawValue);
          } catch (e) {}
        }, 200);
      }
    }
    if (!camTimer && window.ZXing && ZXing.BrowserMultiFormatReader) {
      try {
        camReader = new ZXing.BrowserMultiFormatReader();
        const pr = camReader.decodeFromVideoElementContinuously(camVideo, (result, err) => {
          if (result) onScannedCode(result.getText());
        });
        if (pr && pr.catch) pr.catch(() => {});
      } catch (e) {
        camMsg.textContent = "تعذر تشغيل قارئ الباركود — اكتب الباركود يدوياً";
        camMsg.style.color = "var(--danger)";
      }
    }
    if (!camTimer && !camReader) {
      camMsg.textContent = "لا يوجد قارئ باركود متاح في هذا المتصفح — اكتب الباركود يدوياً أو استخدم قارئاً خارجياً";
      camMsg.style.color = "var(--danger)";
    }
  }
  camBtn.onclick = () => { if (camRunning) stopTraceCamera(); else startTraceCamera(); };

  async function traceCode(raw) {
    const code = String(raw || "").trim();
    if (!code) return;
    out.innerHTML = "";
    out.appendChild(el("div", { class: "empty" }, "جاري البحث…"));
    try {
      let lotId = null;
      for (const dom of [[["barcode", "=", code]], [["name", "=", code]], [["name", "ilike", code]]]) {
        const ids = await rpc("stock.lot", "search", [dom]);
        if (ids.length) { lotId = ids[0]; break; }
      }
      if (!lotId) {
        out.innerHTML = "";
        out.appendChild(el("div", { class: "empty" }, "⚠ لم يتم العثور على دفعة بهذا الباركود/الرقم: " + code));
        return;
      }
      const d = await rpc("stock.lot", "traceability", [lotId]);
      renderTrace(d);
    } catch (e) {
      out.innerHTML = "";
      out.appendChild(el("div", { class: "empty" }, "خطأ: " + e.message));
    }
  }
  function kv(k, v) {
    return el("div", {}, [el("div", { class: "k" }, k), el("div", { class: "v" }, String(v === "" || v == null ? "—" : v))]);
  }
  function tableCard(title, headers, rows) {
    const card = el("div", { class: "trace-card" }, [el("h3", { style: "margin:0 0 10px" }, title)]);
    if (!rows.length) { card.appendChild(el("div", { class: "empty" }, "لا توجد سجلات")); return card; }
    const table = el("table", { class: "data" });
    const trh = el("tr");
    headers.forEach(h => trh.appendChild(el("th", {}, h)));
    table.appendChild(el("thead", {}, [trh]));
    const tbody = el("tbody");
    rows.forEach(r => {
      const tr = el("tr");
      r.forEach(c => tr.appendChild(el("td", {}, String(c === "" || c == null ? "—" : c))));
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    card.appendChild(el("div", { class: "table-scroll" }, [table]));
    return card;
  }
  function renderTrace(d) {
    out.innerHTML = "";
    const lot = d.lot;
    const headCard = el("div", { class: "trace-card" });
    headCard.appendChild(el("h3", { style: "margin:0 0 6px" }, "🏷 " + lot.product + " — دفعة: " + lot.name));
    headCard.appendChild(el("div", { class: "trace-grid" }, [
      kv("باركود الدفعة", lot.barcode), kv("باركود المنتج", lot.product_barcode),
      kv("تاريخ الإنتاج", lot.production_date), kv("تاريخ الانتهاء", lot.expiration_date),
      kv("الرصيد الحالي", lot.on_hand),
    ]));
    headCard.appendChild(el("div", { style: "display:flex;gap:8px;flex-wrap:wrap" }, [
      el("button", { class: "btn primary", onclick: () => printBarcodeLabel("stock.lot", lot.id) }, "🖨 طباعة ملصق الدفعة"),
      el("button", { class: "btn", onclick: () => openForm("stock.lot", lot.id, { title: "الدفعة", model: "stock.lot" }) }, "فتح الدفعة"),
    ]));
    out.appendChild(headCard);
    out.appendChild(tableCard("📍 الرصيد حسب الموقع", ["الموقع", "الكمية", "المحجوز"],
      d.quants.map(q => [q.location, q.qty, q.reserved])));
    const typeLbl = { incoming: "استلام", outgoing: "شحن", internal: "نقل داخلي", production: "صرف للإنتاج" };
    out.appendChild(tableCard("🚚 كل حركات الدفعة", ["التاريخ", "الإذن", "النوع", "الأصل", "جهة الاتصال", "من", "إلى", "الكمية", "الحالة"],
      d.moves.map(m => [m.date, m.picking, typeLbl[m.picking_type] || m.picking_type, m.origin, m.partner, m.from_location, m.to_location, m.qty, m.state])));
    d.produced_by.forEach(p => {
      out.appendChild(tableCard("🏭 أُنتجت في أمر: " + p.mo + " (" + p.state + ") — مكوناته المستهلكة", ["المكون", "الكمية", "الدفعة"],
        p.components.map(c => [c.product, c.qty, c.lot_id ? ("#" + c.lot_id) : "—"])));
    });
    if (d.consumed_in.length) {
      out.appendChild(tableCard("♻️ استُهلكت في أوامر إنتاج", ["أمر الإنتاج", "المنتج النهائي", "الحالة", "الكمية"],
        d.consumed_in.map(c => [c.mo, c.finished, c.state, c.qty])));
    }
  }
}

async function openBranchReceipt() {
  navPush({ v: "page", page: "receipt" });
  stopPosCamera();
  currentModel = null; currentMenuKey = "branch_receipt";
  renderSidebar(APPS.find(a => a.id === currentApp) || APPS.find(a => a.id === "pos"));
  const content = document.getElementById("content");
  content.innerHTML = "";
  content.appendChild(el("div", { class: "view-head" }, [el("h2", {}, "📥 استلام توريدة من السائق")]));
  const wrap = el("div");
  content.appendChild(wrap);
  const isAll = !!(ALLOWED_APPS && ALLOWED_APPS.all);
  let myBranch = window.__branch || null;
  try { myBranch = myBranch || (+localStorage.getItem("pyerp_branch") || null); } catch (e) {}

  async function ensureBranch() {
    if (isAll || myBranch || !window.__uid || window.__uid <= 0) return myBranch;
    try {
      const recs = await rpc("res.users", "read", [[window.__uid]], { fields: ["id", "branch_id"] });
      const b = recs && recs[0] ? asIdVal(recs[0].branch_id) : null;
      if (b) {
        myBranch = b; window.__branch = b;
        try { localStorage.setItem("pyerp_branch", String(b)); } catch (e) {}
      }
    } catch (e) {}
    return myBranch;
  }

  async function showList() {
    stopPosCamera();
    wrap.innerHTML = "";
    wrap.appendChild(el("div", { class: "empty" }, "جاري تحميل التوريدات المعلّقة…"));
    await ensureBranch();
    // نوع المستخدم: فرع له رقم فرع غير MAIN → يستلم توريداً إلى فرعه.
    // المخزن الرئيسي / الأدمن (لا فرع أو فرع MAIN) → يستلم وارد موردين (incoming) ومرتجعات فروع (internal من فرع إلى الرئيسي).
    let mainBranchId = null;
    try {
      const mbr = await rpc("res.branch", "search", [[["code", "=", "MAIN"]]], { limit: 1 });
      if (mbr && mbr[0]) mainBranchId = mbr[0];
    } catch (e) {}
    const isBranchUser = !isAll && myBranch != null && myBranch != undefined && mainBranchId != null && Number(myBranch) !== mainBranchId;
    let rows = [];
    try {
      let dom;
      if (isBranchUser) {
        dom = [["picking_type", "=", "internal"], ["state", "not in", ["done", "cancel"]], ["branch_id", "=", myBranch]];
      } else {
        // المخزن الرئيسي: وارد موردين + تحويلات داخلية (تُFiltered أدناه لتبقى المرتجعات من فروع فقط)
        dom = [["state", "not in", ["done", "cancel"]], ["picking_type", "in", ["incoming", "internal"]]];
      }
      const ids = await rpc("stock.picking", "search", [dom], { limit: 80, order: "id desc" });
      let recs = ids.length ? await rpc("stock.picking", "read", [ids], { fields: ["id", "name", "origin", "state", "scheduled_date", "branch_id", "location_dest_id", "picking_type"] }) : [];
      if (!isBranchUser && mainBranchId != null) {
        // احتفظ فقط بالتحويلات الداخلية التي وجهتها المخزن الرئيسي (مرتجع من فرع)، exclude التوصيلات لفروع أخرى
        const filtered = [];
        for (const r of recs) {
          if (r.picking_type === "incoming") { filtered.push(r); continue; }
          if (r.picking_type === "internal") {
            const destBranch = asIdVal(r.branch_id);
            const destLoc = asIdVal(r.location_dest_id);
            let isReturnToMain = false;
            if (destLoc) {
              try {
                const locs = await rpc("stock.location", "read", [[destLoc]], { fields: ["warehouse_id"] });
                if (locs && locs[0] && locs[0].warehouse_id) {
                  const whs = await rpc("stock.warehouse", "read", [[asIdVal(locs[0].warehouse_id)]], { fields: ["branch_id"] });
                  const wb = whs && whs[0] ? asIdVal(whs[0].branch_id) : null;
                  isReturnToMain = (wb == null || Number(wb) === mainBranchId);
                }
              } catch (e) { isReturnToMain = false; }
            }
            if (isReturnToMain) filtered.push(r);
          }
        }
        recs = filtered;
      }
      rows = recs;
    } catch (e) {
      wrap.innerHTML = "";
      wrap.appendChild(el("div", { class: "empty" }, "خطأ: " + e.message));
      return;
    }
    wrap.innerHTML = "";
    const head = el("div", { style: "display:flex;align-items:center;gap:8px;margin-bottom:12px" }, [
      el("div", { class: "card-desc" }, isBranchUser ? "اختر التوريدة الواصلة إلى فرعك ثم امسح منتجاتها واحداً واحداً بالكاميرا — كل مسحة تزود العدد." : "اختر التوريدة (وارد مورد أو مرتجع فرع) ثم امسح منتجاتها واحداً واحداً بالكاميرا — كل مسحة تزود العدد."),
      el("div", { class: "spacer" }),
      el("button", { class: "btn sm", onclick: () => showList() }, "↻ تحديث"),
    ]);
    wrap.appendChild(head);
    if (!rows.length) {
      wrap.appendChild(el("div", { class: "empty" }, isBranchUser ? "لا توجد توريدات معلّقة في انتظار الاستلام إلى فرعك 📭" : "لا توجد توريدات أو مرتجعات معلّقة في انتظار الاستلام 📭"));
      return;
    }
    rows.forEach(r => {
      const typeLabel = r.picking_type === "incoming" ? "📦 وارد من مورد" : (r.picking_type === "internal" ? "🔄 مرتجع من فرع" : "📋 إذن نقل");
      wrap.appendChild(el("div", { class: "rc-list-card" }, [
        el("div", { class: "rc-main" }, [
          el("div", { style: "font-weight:800;font-size:16px" }, r.name || ("إذن #" + r.id)),
          el("div", { class: "card-desc", style: "display:flex;gap:10px;flex-wrap:wrap" }, [
            el("span", { style: "font-weight:700;font-size:12px" }, typeLabel),
            el("span", { style: "font-size:12px;color:var(--muted)" }, (r.origin ? ("المصدر: " + r.origin + " · ") : "")),
            el("span", { style: "font-size:12px;color:var(--muted)" }, (r.scheduled_date || "")),
          ]),
        ]),
        el("button", { class: "btn primary", onclick: () => showScan(r.id) }, "📥 استلام"),
      ]));
    });
  }

  async function showScan(oid) {
    stopPosCamera();
    wrap.innerHTML = "";
    wrap.appendChild(el("div", { class: "empty" }, "جاري تحميل بنود التوريدة…"));
    let picking = null, moves = [], prodCache = [], lotCache = [];
    try {
      const precs = await rpc("stock.picking", "read", [[oid]], { fields: ["id", "name", "origin", "state", "scheduled_date"] });
      picking = precs && precs[0];
      const mids = await rpc("stock.move", "search", [[["picking_id", "=", oid]]], { order: "id" });
      moves = mids.length ? await rpc("stock.move", "read", [mids], { fields: ["id", "product_id", "product_uom_qty", "product_lot_id", "price_unit"] }) : [];
      const pids = [...new Set(moves.map(m => asIdVal(m.product_id)).filter(Boolean))];
      prodCache = pids.length ? await rpc("product.product", "read", [pids], { fields: ["id", "name", "barcode", "tracking"] }) : [];
      const lotIds = [...new Set(moves.map(m => asIdVal(m.product_lot_id)).filter(Boolean))];
      lotCache = lotIds.length ? await rpc("stock.lot", "read", [lotIds], { fields: ["id", "name", "barcode", "product_id"] }) : [];
    } catch (e) {
      wrap.innerHTML = "";
      wrap.appendChild(el("div", { class: "empty" }, "خطأ: " + e.message));
      wrap.appendChild(el("button", { class: "btn", style: "margin-top:10px", onclick: () => showList() }, "← كل التوريدات"));
      return;
    }
    const prodById = new Map(prodCache.map(p => [p.id, p]));
    const lotById = new Map(lotCache.map(l => [l.id, l]));
    const expected = moves.map(m => {
      const pid = asIdVal(m.product_id); const lotId = asIdVal(m.product_lot_id) || 0;
      const p = prodById.get(pid) || {};
      return { move_id: m.id, pid, lot: lotId, name: p.name || ("#" + pid), barcode: p.barcode || "",
        lotName: lotId ? (((lotById.get(lotId) || {}).name) || ("#" + lotId)) : "—",
        expected: Number(m.product_uom_qty || 0) };
    });
    const tally = new Map();
    const keyOf = (pid, lot) => pid + "|" + (lot || 0);
    const fmt = n => (Math.round(Number(n || 0) * 1000) / 1000).toString();
    function countedFor(pid, lot) { const t = tally.get(keyOf(pid, lot)); return t ? t.qty : 0; }
    function setQty(pid, lot, qty, info) {
      const k = keyOf(pid, lot);
      if (!qty || qty <= 0) { tally.delete(k); return; }
      let t = tally.get(k);
      if (!t) {
        t = { pid, lot: lot || 0, qty: 0,
          name: (info && info.name) || (prodById.get(pid) || {}).name || ("#" + pid),
          barcode: (info && info.barcode) || (prodById.get(pid) || {}).barcode || "",
          lotName: (info && info.lotName) || "" };
        tally.set(k, t);
      }
      t.qty = qty;
    }
    function bump(pid, lot, delta, info) { setQty(pid, lot, Math.max(0, countedFor(pid, lot) + delta), info); }
    function bumpProduct(p) {
      if (!prodById.has(p.id)) prodById.set(p.id, p);
      const cands = expected.filter(e => e.pid === p.id);
      if (!cands.length) { bump(p.id, 0, 1, p); return; }
      const target = cands.find(e => countedFor(e.pid, e.lot) < e.expected) || cands[0];
      bump(target.pid, target.lot, 1, { name: target.name, barcode: target.barcode, lotName: target.lotName });
    }
    function bumpLot(lotRec, p) {
      if (!prodById.has(p.id)) prodById.set(p.id, p);
      bump(p.id, lotRec.id, 1, { name: p.name, barcode: p.barcode || "", lotName: lotRec.name || ("#" + lotRec.id) });
    }

    wrap.innerHTML = "";
    const scanI = el("input", { type: "text", class: "pos-scan", placeholder: "📷 امسح باركود المنتج/الدفعة بالكاميرا أو اكتبه ثم Enter…", autocomplete: "off" });
    const scanMsg = el("div", { style: "min-height:22px;font-weight:700;margin-bottom:8px" });
    const camBtn = el("button", { class: "btn primary", style: "width:100%;margin-bottom:10px;padding:13px;font-size:15px" }, "📷 تشغيل كاميرا الباركود");
    const camVideo = el("video", { class: "pos-cam-video", autoplay: "autoplay", playsinline: "playsinline", muted: "muted" });
    const camWrap = el("div", { class: "pos-cam-wrap", style: "display:none" }, [camVideo]);
    const nameSearchI = el("input", { type: "text", placeholder: "🔎 بحث بالاسم عند تلف الباركود…", autocomplete: "off", style: "width:100%;padding:11px 13px;font-size:15px;margin-bottom:8px" });
    const nameResults = el("div");
    const progressBox = el("div");
    const rowsBox = el("div");

    let camStream = null, camTimer = null, camReader = null, camRunning = false;
    let lastCode = "", lastCodeAt = 0;
    const focusScan = () => { if (!camRunning) setTimeout(() => { if (scanI) scanI.focus(); }, 30); };

    function stopCamera() {
      camRunning = false;
      if (camTimer) { clearInterval(camTimer); camTimer = null; }
      if (camReader) { try { camReader.reset(); } catch (e) {} camReader = null; }
      if (camStream) { camStream.getTracks().forEach(t => { try { t.stop(); } catch (e) {} }); camStream = null; }
      try { camVideo.srcObject = null; } catch (e) {}
      camWrap.style.display = "none";
      camBtn.textContent = "📷 تشغيل كاميرا الباركود";
    }
    window.__posStopCam = stopCamera;

    async function handleCode(raw) {
      const code = String(raw || "").trim();
      if (!code) return;
      let p = null;
      try { p = await findProductByBarcode(code, prodCache); } catch (e) {}
      if (p) {
        prodById.set(p.id, p);
        bumpProduct(p);
        scanMsg.textContent = "✔ " + p.name;
        scanMsg.style.color = "var(--ok)";
        try { if (navigator.vibrate) navigator.vibrate(60); } catch (e) {}
        renderRows(); focusScan();
        return;
      }
      try {
        const lids = await rpc("stock.lot", "search", [[["barcode", "=", code]]]);
        if (lids.length) {
          const lrecs = await rpc("stock.lot", "read", [lids], { fields: ["id", "name", "barcode", "product_id"] });
          const lotRec = lrecs && lrecs[0];
          if (lotRec) {
            const pid = asIdVal(lotRec.product_id);
            let prod = prodById.get(pid);
            if (!prod && pid) {
              const pr = await rpc("product.product", "read", [[pid]], { fields: ["id", "name", "barcode"] });
              prod = pr && pr[0];
              if (prod) { prodById.set(pid, prod); prodCache.push(prod); }
            }
            if (prod) {
              lotCache.push(lotRec);
              bumpLot(lotRec, prod);
              scanMsg.textContent = "✔ " + prod.name + " — دفعة: " + (lotRec.name || "");
              scanMsg.style.color = "var(--ok)";
              try { if (navigator.vibrate) navigator.vibrate(60); } catch (e) {}
              renderRows(); focusScan();
              return;
            }
          }
        }
      } catch (e) {}
      scanMsg.textContent = "⚠ منتج غير معروف — الباركود: " + code;
      scanMsg.style.color = "var(--danger)";
      focusScan();
    }

    function onCode(raw) {
      const code = String(raw || "").trim();
      if (!code) return;
      const now = Date.now();
      if (code === lastCode && now - lastCodeAt < 1500) return;
      lastCode = code; lastCodeAt = now;
      handleCode(code);
    }

    async function startCamera() {
      if (camRunning) { stopCamera(); return; }
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        scanMsg.textContent = "الكاميرا غير متاحة في هذا المتصفح — اكتب الباركود يدوياً";
        scanMsg.style.color = "var(--danger)";
        return;
      }
      try {
        camStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false });
      } catch (e) {
        scanMsg.textContent = "تعذر فتح الكاميرا: " + (e.message || String(e)) + " — اكتب الباركود يدوياً";
        scanMsg.style.color = "var(--danger)";
        return;
      }
      camVideo.srcObject = camStream;
      camWrap.style.display = "";
      camRunning = true;
      camBtn.textContent = "⏹ إيقاف الكاميرا";
      try { await camVideo.play(); } catch (e) {}
      if ("BarcodeDetector" in window) {
        let detector = null;
        try { detector = new BarcodeDetector({ formats: ["ean_13", "ean_8", "upc_a", "upc_e", "code_128", "code_39", "qr_code"] }); } catch (e) { detector = null; }
        if (detector) {
          camTimer = setInterval(async () => {
            if (!camRunning) return;
            try {
              const codes = await detector.detect(camVideo);
              if (codes && codes.length) onCode(codes[0].rawValue);
            } catch (e) {}
          }, 200);
        }
      }
      if (!camTimer && window.ZXing && ZXing.BrowserMultiFormatReader) {
        try {
          camReader = new ZXing.BrowserMultiFormatReader();
          const pr = camReader.decodeFromVideoElementContinuously(camVideo, (result, err) => {
            if (result) onCode(result.getText());
          });
          if (pr && pr.catch) pr.catch(() => {});
        } catch (e) {
          scanMsg.textContent = "تعذر تشغيل قارئ الباركود — اكتب الباركود يدوياً";
          scanMsg.style.color = "var(--danger)";
        }
      }
      if (!camTimer && !camReader) {
        scanMsg.textContent = "لا يوجد قارئ باركود متاح في هذا المتصفح — اكتب الباركود يدوياً أو استخدم قارئاً خارجياً";
        scanMsg.style.color = "var(--danger)";
      }
    }
    camBtn.onclick = () => { if (camRunning) stopCamera(); else startCamera(); };
    scanI.onkeydown = e => {
      if (e.key === "Enter") {
        e.preventDefault();
        const code = scanI.value.trim();
        scanI.value = "";
        onCode(code);
      }
    };
    nameSearchI.onkeydown = async e => {
      if (e.key !== "Enter") return;
      e.preventDefault();
      const term = nameSearchI.value.trim();
      nameResults.innerHTML = "";
      if (!term) return;
      try {
        const ids = await rpc("product.product", "search", [[["name", "ilike", term]]], { limit: 8 });
        const recs = ids.length ? await rpc("product.product", "read", [ids], { fields: ["id", "name", "barcode"] }) : [];
        if (!recs.length) { nameResults.appendChild(el("div", { class: "card-desc" }, "لا نتائج — جرّب كلمة أخرى")); return; }
        recs.forEach(p => {
          nameResults.appendChild(el("button", {
            class: "btn sm", style: "margin:0 4px 6px 0",
            onclick: () => { bumpProduct(p); scanMsg.textContent = "✔ " + p.name; scanMsg.style.color = "var(--ok)"; renderRows(); focusScan(); },
          }, "+" + p.name));
        });
      } catch (err) { toast(err.message, true); }
    };

    function qtyControls(pid, lot, info) {
      const c = countedFor(pid, lot);
      return el("div", { class: "rc-qty" }, [
        el("button", { onclick: () => { bump(pid, lot, -1, info); renderRows(); focusScan(); } }, "−"),
        el("input", { type: "number", min: "0", step: "1", class: "rc-qty-input", value: String(c),
          onchange: ev => { const v = parseFloat(ev.target.value || "0") || 0; setQty(pid, lot, v, info); renderRows(); focusScan(); } }),
        el("button", { onclick: () => { bump(pid, lot, 1, info); renderRows(); focusScan(); } }, "+"),
      ]);
    }

    function renderRows() {
      rowsBox.innerHTML = "";
      let totalExpected = 0, totalCounted = 0;
      const expKeys = new Set(expected.map(e => keyOf(e.pid, e.lot)));
      expected.forEach(e => {
        totalExpected += e.expected;
        const c = countedFor(e.pid, e.lot);
        totalCounted += c;
        const badge = c === 0 ? el("span", { class: "rc-badge" }, "لم يُمسح")
          : (c >= e.expected ? el("span", { class: "rc-badge ok" }, "✔ مكتمل") : el("span", { class: "rc-badge bad" }, "⚠ ناقص"));
        rowsBox.appendChild(el("div", { class: "rc-row" }, [
          el("div", { class: "rc-info" }, [
            el("div", { class: "rc-name" }, e.name),
            el("div", { class: "rc-sub" }, "متوقع: " + fmt(e.expected) + " · دفعة: " + e.lotName + (e.barcode ? " · " + e.barcode : "")),
          ]),
          badge,
          qtyControls(e.pid, e.lot, { name: e.name, barcode: e.barcode, lotName: e.lotName }),
        ]));
      });
      tally.forEach(t => {
        if (expKeys.has(keyOf(t.pid, t.lot))) return;
        totalCounted += t.qty;
        rowsBox.appendChild(el("div", { class: "rc-row" }, [
          el("div", { class: "rc-info" }, [
            el("div", { class: "rc-name" }, t.name),
            el("div", { class: "rc-sub" }, "متوقع: 0" + (t.lot ? " · دفعة: " + (t.lotName || t.lot) : "")),
          ]),
          el("span", { class: "rc-badge bad" }, "⚠ غير متوقع"),
          qtyControls(t.pid, t.lot, t),
        ]));
      });
      const pct = totalExpected > 0 ? Math.min(100, Math.round(totalCounted / totalExpected * 100)) : 0;
      progressBox.innerHTML = "";
      progressBox.appendChild(el("div", { class: "card-desc", style: "font-weight:700" },
        "المعدود: " + fmt(totalCounted) + " من متوقع " + fmt(totalExpected) + " (" + pct + "%)"));
      progressBox.appendChild(el("div", { class: "rc-progress" }, [el("i", { style: "width:" + pct + "%" })]));
      const confirmBtn = el("button", { class: "btn primary rc-confirm", onclick: async ev => {
        const counts = [];
        tally.forEach(t => { if (t.qty > 0) counts.push({ product_id: t.pid, lot_id: t.lot || null, qty: t.qty }); });
        if (!counts.length) { toast("لم تُمسح أي منتجات بعد", true); return; }
        const missing = expected.filter(e => countedFor(e.pid, e.lot) < e.expected);
        if (missing.length && !confirm("بعض المنتجات ناقصة عن المتوقع (" + missing.length + " بنود). سيتم الاستلام بالمعدود فقط والباقي يبقى في المخزن الرئيسي. تأكيد؟")) return;
        const btn = ev.currentTarget;
        btn.disabled = true; btn.textContent = "جاري حفظ الكميات…";
        stopCamera();
        try {
          const r = await rpc("stock.picking", "action_receive_confirm", [oid, counts]);
          toast("تم استلام التوريدة وحفظ الكميات في مخزن الفرع ✔ إجمالي " + ((r && r.total_counted) || 0));
          showList();
        } catch (err) {
          toast(err.message, true);
          btn.disabled = false; btn.textContent = "✔ تأكيد الاستلام وحفظ الكميات";
        }
      } }, "✔ تأكيد الاستلام وحفظ الكميات");
      rowsBox.appendChild(confirmBtn);
    }

    wrap.appendChild(el("div", { style: "display:flex;align-items:center;gap:8px;margin-bottom:12px;flex-wrap:wrap" }, [
      el("button", { class: "btn sm", onclick: () => { stopCamera(); showList(); } }, "← كل التوريدات"),
      el("strong", {}, (picking && picking.name ? picking.name : ("إذن #" + oid)) + (picking && picking.origin ? " — " + picking.origin : "")),
    ]));
    wrap.appendChild(el("div", {}, [scanI, camBtn, camWrap, scanMsg, nameSearchI, nameResults]));
    wrap.appendChild(progressBox);
    wrap.appendChild(rowsBox);
    renderRows();
    focusScan();
  }

  showList();
}

async function openPosScreen() {
  navPush({ v: "page", page: "pos" });
  currentModel = null; currentMenuKey = "pos_screen";
  renderSidebar(APPS.find(a => a.id === "pos"));
  const content = document.getElementById("content");
  content.innerHTML = "";
  content.appendChild(el("div", { class: "view-head" }, [el("h2", {}, "🧾 شاشة البيع — كاشير الفرع")]));
  const status = el("div", { class: "card-desc", style: "margin-bottom:10px" }, "جاري تجهيز الجلسة…");
  content.appendChild(status);

  let products = [], sessionId = null, lastOrder = null;
  let camStream = null, camTimer = null, camReader = null, camRunning = false;
  let lastCode = "", lastCodeAt = 0;
  const cart = new Map();
  const money = n => Number(n || 0).toFixed(2);
  const focusScan = () => { if (!camRunning) setTimeout(() => { if (scanI) scanI.focus(); }, 30); };

  const scanI = el("input", { type: "text", class: "pos-scan", placeholder: "📷 امسح باركود المنتج بالكاميرا أو اكتبه هنا ثم Enter…", autocomplete: "off" });
  const scanMsg = el("div", { style: "min-height:22px;color:var(--danger);font-weight:700;margin-bottom:8px" });
  const camBtn = el("button", { class: "btn primary", style: "width:100%;margin-bottom:10px;padding:13px;font-size:15px" }, "📷 تشغيل كاميرا الباركود");
  const camVideo = el("video", { class: "pos-cam-video", autoplay: "autoplay", playsinline: "playsinline", muted: "muted" });
  const camWrap = el("div", { class: "pos-cam-wrap", style: "display:none" }, [camVideo]);
  const todayBox = el("div", { class: "pos-today" });
  const cartBox = el("div", { class: "pos-cart" });
  const screen = el("div", { class: "pos-screen" }, [
    el("div", {}, [scanI, camBtn, camWrap, scanMsg, todayBox]),
    cartBox,
  ]);
  content.appendChild(screen);

  function addToCart(p) {
    const cur = cart.get(p.id);
    if (cur) cur.qty += 1;
    else cart.set(p.id, { id: p.id, name: p.name, price: Number(p.list_price || 0), barcode: p.barcode || "", qty: 1 });
    scanMsg.textContent = "";
    renderCart();
    focusScan();
  }

  function renderCart() {
    try { if (window.__retStopCam) window.__retStopCam(); } catch (e) {}
    cartBox.innerHTML = "";
    cartBox.appendChild(el("h3", { style: "margin:0 0 8px" }, "🛒 الفاتورة"));
    let total = 0;
    if (!cart.size) {
      cartBox.appendChild(el("div", { class: "empty" }, "امسح باركود المنتج بالكاميرا أو اكتبه يدوياً"));
    }
    cart.forEach(it => {
      total += it.qty * it.price;
      const line = el("div", { class: "pos-line" }, [
        el("div", { class: "l-name" }, [it.name, el("small", {}, money(it.price) + " × " + it.qty + " = " + money(it.qty * it.price))]),
        el("div", { class: "pos-qty" }, [
          el("button", { onclick: () => { it.qty--; if (it.qty <= 0) cart.delete(it.id); renderCart(); focusScan(); } }, "−"),
          el("strong", {}, String(it.qty)),
          el("button", { onclick: () => { it.qty++; renderCart(); focusScan(); } }, "+"),
        ]),
        el("button", { class: "btn sm danger", onclick: () => { cart.delete(it.id); renderCart(); focusScan(); } }, "✕"),
      ]);
      cartBox.appendChild(line);
    });
    cartBox.appendChild(el("div", { class: "pos-total" }, [el("span", {}, "الإجمالي"), el("span", {}, money(total))]));
    const payBtn = el("button", { class: "btn primary pos-pay", onclick: async () => {
      if (!cart.size) { toast("الفاتورة فارغة", true); return; }
      payBtn.disabled = true; payBtn.textContent = "جاري الحفظ…";
      try {
        if (!sessionId) throw new Error("لا توجد جلسة بيع مفتوحة");
        const oid = await rpc("pos.order", "create", [{ session_id: sessionId }]);
        for (const it of cart.values()) {
          await rpc("pos.order.line", "create", [{ order_id: oid, product_id: it.id, qty: it.qty, price_unit: it.price }]);
        }
        await rpc("pos.order", "recompute", [oid]);
        await rpc("pos.order", "action_pay", [oid]);
        await rpc("pos.order", "action_done", [oid]);
        lastOrder = oid;
        // print customer receipt automatically after completing the sale
        printDoc("pos.order", oid);
        cart.clear();
        renderCart();
        await loadToday();
        toast("تم البيع ✔ طلب رقم " + oid);
        payBtn.disabled = false; payBtn.textContent = "💰 دفع وإنهاء البيع";
        const rb = cartBox.querySelector(".pos-receipt");
        if (rb) rb.style.display = "";
        focusScan();
      } catch (e) {
        toast(e.message, true);
        payBtn.disabled = false; payBtn.textContent = "💰 دفع وإنهاء البيع";
      }
    } }, "💰 دفع وإنهاء البيع");
    cartBox.appendChild(payBtn);
    cartBox.appendChild(el("button", { class: "btn pos-receipt", style: "width:100%;margin-top:8px" + (lastOrder ? "" : ";display:none"), onclick: () => { if (lastOrder) printDoc("pos.order", lastOrder); } }, "🖨 طباعة إيصال آخر بيع"));
    cartBox.appendChild(el("button", { class: "btn", style: "width:100%;margin-top:8px", onclick: () => { cart.clear(); renderCart(); focusScan(); } }, "مسح الفاتورة"));

  // ---------- Sales Return (مرتجع بيع) ----------
  const retBox = el("div", { class: "pos-card", style: "margin-top:14px;padding:12px;border:1px solid var(--border);border-radius:8px;background:var(--muted)" });
  cartBox.appendChild(retBox);
  retBox.appendChild(el("h3", { style: "margin:0 0 8px;color:var(--danger)" }, "↩️ مرتجع بيع للعميل"));
  const retInput = el("input", { type: "text", class: "pos-scan", placeholder: "اكتب رقم أمر البيع الأصلي أو امسح باركود الإيصال…", autocomplete: "off", style: "width:100%;padding:11px 13px;font-size:15px;margin-bottom:8px" });
  retBox.appendChild(retInput);
  const retBtn = el("button", { class: "btn danger", style: "width:100%;padding:12px;font-size:15px;margin-bottom:8px" }, "إنشاء أمر مرتجع");
  retBox.appendChild(retBtn);
  const retCamBtn = el("button", { class: "btn primary", style: "width:100%;padding:12px;font-size:15px;margin-bottom:8px" }, "📷 مسح باركود الإيصال بالكاميرا");
  retBox.appendChild(retCamBtn);
  const retCamVideo = el("video", { class: "pos-cam-video", autoplay: "autoplay", playsinline: "playsinline", muted: "muted" });
  const retCamWrap = el("div", { class: "pos-cam-wrap", style: "display:none;margin-bottom:8px" }, [retCamVideo]);
  retBox.appendChild(retCamWrap);
  const retMsg = el("div", { style: "min-height:20px;font-weight:700;margin-bottom:8px" });
  retBox.appendChild(retMsg);
  const retList = el("div");
  retBox.appendChild(retList);

  async function loadReturns() {
    retList.innerHTML = "";
    if (!sessionId) return;
    try {
      const ids = await rpc("pos.order", "search", [[["session_id", "=", sessionId], ["refund_id", "!=", null]]], { order: "id desc", limit: 20 });
      if (!ids.length) { retList.appendChild(el("div", { class: "empty" }, "لا توجد مرتجعات بعد")); return; }
      const recs = await rpc("pos.order", "read", [ids], { fields: ["id", "name", "refund_id", "amount_total", "date_order"] });
      recs.forEach(r => {
        const card = el("div", { style: "border-bottom:1px solid var(--border);padding:6px 0;display:flex;justify-content:space-between;align-items:center;font-size:13px" }, [
          el("span", {}, (r.name || ("#" + r.id)) + "  (مرتجع من #" + r.refund_id + ")"),
          el("strong", {}, money(r.amount_total)),
        ]);
        retList.appendChild(card);
      });
    } catch (e) { retMsg.textContent = "خطأ في تحميل المرتجعات: " + e.message; retMsg.style.color = "var(--danger)"; }
  }

  async function createReturn(codeRaw) {
    const code = String(codeRaw || "").trim();
    if (!code) { retMsg.textContent = "أدخل رقم الأمر أو امسح الإيصال"; retMsg.style.color = "var(--danger)"; return; }
    retBtn.disabled = true; retMsg.textContent = "";
    try {
      // find original order by name
      const ids = await rpc("pos.order", "search", [[["name", "=", code], ["state", "=", "done"]]], { limit: 1 });
      if (!ids.length) throw new Error("لم يجد أمر بيع مكتمل بهذا الرقم");
      const oid = ids[0];
      const ref = await rpc("pos.order", "action_refund", [oid]);
      const refRec = await rpc("pos.order", "read", [ref]);
      // refunds have negative total (customer gets money back) - skip cash pay
      if ((refRec.amount_total || 0) > 0) {
        await rpc("pos.order", "action_pay", [ref]);
      }
      await rpc("pos.order", "action_done", [ref]);
      printDoc("pos.order", ref);
      retMsg.textContent = "تم إنشاء المرتجع #" + ref + " وطباعة الإيصال ✔";
      retMsg.style.color = "var(--ok)";
      retInput.value = "";
      loadReturns();
      await loadToday();
    } catch (e) {
      retMsg.textContent = e.message || String(e);
      retMsg.style.color = "var(--danger)";
    } finally {
      retBtn.disabled = false;
    }
  }
  retBtn.onclick = () => createReturn(retInput.value);

  /* 📷 camera scan of the original receipt barcode (branch customer return) */
  let retCamStream = null, retCamTimer = null, retCamReader = null, retCamRunning = false;
  let retLastCode = "", retLastCodeAt = 0;

  function stopReturnCamera() {
    retCamRunning = false;
    if (retCamTimer) { clearInterval(retCamTimer); retCamTimer = null; }
    if (retCamReader) { try { retCamReader.reset(); } catch (e) {} retCamReader = null; }
    if (retCamStream) { retCamStream.getTracks().forEach(t => { try { t.stop(); } catch (e) {} }); retCamStream = null; }
    try { retCamVideo.srcObject = null; } catch (e) {}
    retCamWrap.style.display = "none";
    retCamBtn.textContent = "📷 مسح باركود الإيصال بالكاميرا";
  }
  window.__retStopCam = stopReturnCamera;
  window.__posStopCam = () => { try { stopReturnCamera(); } catch (e) {} try { stopCamera(); } catch (e) {} };

  function onReturnCode(raw) {
    const code = String(raw || "").trim();
    if (!code) return;
    const now = Date.now();
    if (code === retLastCode && now - retLastCodeAt < 1500) return;
    retLastCode = code; retLastCodeAt = now;
    retInput.value = code;
    retMsg.textContent = "✔ تم مسح الإيصال: " + code + " — جاري إنشاء المرتجع…";
    retMsg.style.color = "var(--ok)";
    try { if (navigator.vibrate) navigator.vibrate(60); } catch (e) {}
    stopReturnCamera();
    createReturn(code);
  }

  async function startReturnCamera() {
    if (retCamRunning) { stopReturnCamera(); return; }
    try { stopPosCamera(); } catch (e) {}
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      retMsg.textContent = "الكاميرا غير متاحة في هذا المتصفح — اكتب رقم الإيصال يدوياً";
      retMsg.style.color = "var(--danger)";
      return;
    }
    try {
      retCamStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false });
    } catch (e) {
      retMsg.textContent = "تعذر فتح الكاميرا: " + (e.message || String(e)) + " — اكتب رقم الإيصال يدوياً (تأكد من فتح النظام عبر HTTPS على الهاتف)";
      retMsg.style.color = "var(--danger)";
      return;
    }
    retCamVideo.srcObject = retCamStream;
    retCamWrap.style.display = "";
    retCamRunning = true;
    retCamBtn.textContent = "⏹ إيقاف الكاميرا";
    retMsg.textContent = "وجّه الكاميرا لباركود إيصال البيع الأصلي…";
    retMsg.style.color = "var(--muted)";
    try { await retCamVideo.play(); } catch (e) {}
    if ("BarcodeDetector" in window) {
      let detector = null;
      try { detector = new BarcodeDetector({ formats: ["ean_13", "ean_8", "upc_a", "upc_e", "code_128", "code_39", "qr_code"] }); } catch (e) { detector = null; }
      if (detector) {
        retCamTimer = setInterval(async () => {
          if (!retCamRunning) return;
          try {
            const codes = await detector.detect(retCamVideo);
            if (codes && codes.length) onReturnCode(codes[0].rawValue);
          } catch (e) {}
        }, 200);
      }
    }
    if (!retCamTimer && window.ZXing && ZXing.BrowserMultiFormatReader) {
      try {
        retCamReader = new ZXing.BrowserMultiFormatReader();
        const pr = retCamReader.decodeFromVideoElementContinuously(retCamVideo, (result, err) => {
          if (result) onReturnCode(result.getText());
        });
        if (pr && pr.catch) pr.catch(() => {});
      } catch (e) {
        retMsg.textContent = "تعذر تشغيل قارئ الباركود — اكتب رقم الإيصال يدوياً";
        retMsg.style.color = "var(--danger)";
      }
    }
    if (!retCamTimer && !retCamReader) {
      retMsg.textContent = "لا يوجد قارئ باركود متاح في هذا المتصفح — اكتب رقم الإيصال يدوياً";
      retMsg.style.color = "var(--danger)";
    }
  }
  retCamBtn.onclick = () => { if (retCamRunning) stopReturnCamera(); else startReturnCamera(); };
  retInput.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); createReturn(retInput.value); } };

  loadReturns();

  // ---------- Return to Company (مرتجع إلى الشركة) ----------
  const retCompBox = el("div", { class: "pos-card", style: "margin-top:14px;padding:12px;border:1px solid var(--border);border-radius:8px;background:#fff3f3" });
  cartBox.appendChild(retCompBox);
  retCompBox.appendChild(el("h3", { style: "margin:0 0 8px;color:#b00020" }, "🏢 مرتجع بضاعة إلى الشركة"));
  const rcDesc = el("div", { class: "card-desc", style: "margin-bottom:8px;font-size:13px" }, "اختر إذن الاستلام الواصل من الشركة، امسح المنتجات المراد إرجاعها وحدد سبب الارتجاع.");
  retCompBox.appendChild(rcDesc);
  const rcPickInput = el("input", { type: "text", class: "pos-scan", placeholder: "رقم إذن الاستلام من الشركة (مثل IN/00032)…", autocomplete: "off", style: "width:100%;padding:11px 13px;font-size:15px;margin-bottom:8px" });
  retCompBox.appendChild(rcPickInput);
  const rcReasonInput = el("input", { type: "text", class: "pos-scan", placeholder: "سبب الارتجاع (مثل: تالف، منتهي الصلاحية، غير مطابق للمواصفات)…", autocomplete: "off", style: "width:100%;padding:11px 13px;font-size:15px;margin-bottom:8px" });
  retCompBox.appendChild(rcReasonInput);
  const rcScanI = el("input", { type: "text", class: "pos-scan", placeholder: "📷 امسح باركود المنتج/الدفعة المراد إرجاعه أو اكتب الكود ثم Enter…", autocomplete: "off", style: "width:100%;padding:11px 13px;font-size:15px;margin-bottom:8px" });
  retCompBox.appendChild(rcScanI);
  const rcMsg = el("div", { style: "min-height:20px;font-weight:700;margin-bottom:8px" });
  retCompBox.appendChild(rcMsg);
  const rcBtn = el("button", { class: "btn danger", style: "width:100%;padding:12px;font-size:15px;margin-bottom:8px" }, "تأكيد الإرجاع إلى الشركة");
  retCompBox.appendChild(rcBtn);
  const rcList = el("div");
  retCompBox.appendChild(rcList);

  let rcTally = new Map(); // key pid|lot -> {pid, lot, qty, name, barcode, lotName}
  async function loadCompanyReceipts() {
    rcList.innerHTML = "";
    try {
      const myB = window.__branch || (+localStorage.getItem("pyerp_branch") || null);
      const dom = [["picking_type", "=", "internal"], ["state", "=", "done"]];
      if (myB) dom.push(["branch_id", "=", myB]);
      const ids = await rpc("stock.picking", "search", [dom], { order: "id desc", limit: 50 });
      if (!ids.length) {
        rcList.appendChild(el("div", { class: "empty" }, "لا توجد أذونات استلام من الشركة يمكن إرجاعها"));
        return;
      }
      const recs = await rpc("stock.picking", "read", [ids], { fields: ["id", "name", "origin", "scheduled_date", "branch_id"] });
      recs.forEach(r => {
        const card = el("div", { style: "border:1px solid var(--border);border-radius:6px;padding:8px 10px;margin-bottom:6px;font-size:13px" }, [
          el("div", { style: "font-weight:700" }, r.name || ("إذن #" + r.id)),
          el("div", { style: "font-size:12px;color:var(--muted)" }, [(r.origin ? ("المصدر: " + r.origin + " · ") : ""), (r.scheduled_date || "")]),
          el("button", { class: "btn sm", style: "margin-top:6px", onclick: () => { rcPickInput.value = r.name || ("#" + r.id); rcMsg.textContent = "تم اختيار الإذن: " + (r.name || ("#" + r.id)); rcMsg.style.color = "var(--ok)"; } }, "اختيار هذا الإذن"),
        ]);
        rcList.appendChild(card);
      });
    } catch (e) { rcMsg.textContent = "خطأ في تحميل أذونات الشركة: " + e.message; rcMsg.style.color = "var(--danger)"; }
  }
  loadCompanyReceipts();

  function rcSetQty(pid, lot, qty, info) {
    if (!qty || qty <= 0) { rcTally.delete(pid + "|" + (lot || 0)); rcRender(); return; }
    const k = pid + "|" + (lot || 0);
    let t = rcTally.get(k);
    if (!t) { t = { pid, lot: lot || 0, qty: 0, name: info && info.name, barcode: info && info.barcode, lotName: info && info.lotName }; rcTally.set(k, t); }
    t.qty = qty;
    rcRender();
  }
  function rcRender() {
    // simple inline list under scan input
    let box = document.getElementById("rc-tally-box");
    if (!box) {
      box = el("div", { id: "rc-tally-box", style: "margin-top:8px" });
      rcScanI.parentNode.insertBefore(box, rcScanI.nextSibling);
    }
    box.innerHTML = "";
    if (!rcTally.size) { box.appendChild(el("div", { class: "empty" }, "لم تُحدد أي منتجات للإرجاع بعد")); return; }
    const tbl = el("table", { class: "data", style: "width:100%;font-size:13px" });
    tbl.appendChild(el("thead", {}, el("tr", {}, [
      el("th", {}, "المنتج"), el("th", {}, "الدفعة"), el("th", {}, "الكمية"), el("th", {}, "الإجراء")
    ])));
    const tbody = el("tbody");
    rcTally.forEach(t => {
      tbody.appendChild(el("tr", {}, [
        el("td", {}, t.name || "#" + t.pid),
        el("td", {}, t.lotName || "—"),
        el("td", {}, String(t.qty)),
        el("td", {}, el("button", { class: "btn sm danger", onclick: () => { rcSetQty(t.pid, t.lot, 0, t); } }, "إزالة")),
      ]));
    });
    tbl.appendChild(tbody);
    box.appendChild(tbl);
  }
  async function rcHandleCode(raw) {
    const code = String(raw || "").trim();
    if (!code) return;
    // try product barcode
    let p = null;
    try { p = await findProductByBarcode(code, []); } catch (e) {}
    if (p) {
      rcSetQty(p.id, 0, (rcTally.get(p.id + "|0") ? rcTally.get(p.id + "|0").qty : 0) + 1, { name: p.name, barcode: p.barcode, lotName: "" });
      rcMsg.textContent = "✔ " + p.name;
      rcMsg.style.color = "var(--ok)";
      try { if (navigator.vibrate) navigator.vibrate(60); } catch (e) {}
      rcScanI.value = "";
      rcScanI.focus();
      return;
    }
    // try lot barcode
    try {
      const lids = await rpc("stock.lot", "search", [[["barcode", "=", code]]]);
      if (lids.length) {
        const lrecs = await rpc("stock.lot", "read", [lids], { fields: ["id", "name", "barcode", "product_id"] });
        const lotRec = lrecs && lrecs[0];
        if (lotRec) {
          const pid = lotRec.product_id && lotRec.product_id[0] || lotRec.product_id;
          let prod = null;
          if (pid) {
            const pr = await rpc("product.product", "read", [[pid]], { fields: ["id", "name", "barcode"] });
            prod = pr && pr[0];
          }
          if (prod) {
            rcSetQty(prod.id, lotRec.id, (rcTally.get(prod.id + "|" + lotRec.id) ? rcTally.get(prod.id + "|" + lotRec.id).qty : 0) + 1, { name: prod.name, barcode: prod.barcode, lotName: lotRec.name });
            rcMsg.textContent = "✔ " + prod.name + " — دفعة: " + (lotRec.name || "");
            rcMsg.style.color = "var(--ok)";
            try { if (navigator.vibrate) navigator.vibrate(60); } catch (e) {}
            rcScanI.value = "";
            rcScanI.focus();
            return;
          }
        }
      }
    } catch (e) {}
    rcMsg.textContent = "⚠ منتج/دفعة غير معروف — الكود: " + code;
    rcMsg.style.color = "var(--danger)";
    rcScanI.focus();
  }
  rcScanI.onkeypress = async (e) => { if (e.key === "Enter") { e.preventDefault(); await rcHandleCode(rcScanI.value); } };
  rcBtn.onclick = async () => {
    const pickName = rcPickInput.value.trim();
    const reason = rcReasonInput.value.trim();
    if (!pickName) { rcMsg.textContent = "أدخل رقم إذن الاستلام من الشركة"; rcMsg.style.color = "var(--danger)"; return; }
    if (!reason) { rcMsg.textContent = "أدخل سبب الارتجاع"; rcMsg.style.color = "var(--danger)"; return; }
    if (!rcTally.size) { rcMsg.textContent = "حدد منتجاً واحداً على الأقل للإرجاع"; rcMsg.style.color = "var(--danger)"; return; }
    rcBtn.disabled = true; rcMsg.textContent = "";
    try {
      const ids = await rpc("stock.picking", "search", [[["name", "=", pickName], ["picking_type", "=", "internal"], ["state", "=", "done"]]], { limit: 1 });
      if (!ids.length) throw new Error("لم يجد إذن استلام مكتمل بهذا الرقم من الشركة");
      const oid = ids[0];
      const counts = [];
      rcTally.forEach(t => counts.push({ product_id: t.pid, lot_id: t.lot, qty: t.qty }));
      const res = await rpc("stock.picking", "action_return_to_main", [oid, counts, reason]);
      rcMsg.textContent = "تم الإرجاع إلى الشركة — إذن #" + res.picking + " (سبب: " + reason + ") ✔";
      rcMsg.style.color = "var(--ok)";
      rcPickInput.value = ""; rcReasonInput.value = ""; rcTally.clear(); rcRender();
      loadCompanyReceipts();
    } catch (e) {
      rcMsg.textContent = e.message || String(e);
      rcMsg.style.color = "var(--danger)";
    } finally {
      rcBtn.disabled = false;
    }
  };
}

async function loadToday() {
    todayBox.innerHTML = "";
    todayBox.appendChild(el("h3", { style: "margin:0 0 8px" }, "📅 مبيعات اليوم — الجلسة الحالية"));
    if (!sessionId) {
      todayBox.appendChild(el("div", { class: "empty" }, "لا توجد جلسة مفتوحة"));
      return;
    }
    try {
      const ids = await rpc("pos.order", "search", [[["session_id", "=", sessionId], ["state", "=", "done"]]]);
      if (!ids.length) {
        todayBox.appendChild(el("div", { class: "empty" }, "لا توجد مبيعات بعد في هذه الجلسة"));
        return;
      }
      const recs = await rpc("pos.order", "read", [ids], { fields: ["id", "name", "amount_total", "date_order"] });
      recs.sort((a, b) => String(b.date_order || "").localeCompare(String(a.date_order || "")));
      let sum = 0;
      recs.forEach(r => {
        sum += Number(r.amount_total || 0);
        const time = r.date_order ? String(r.date_order).slice(11, 16) : "";
        todayBox.appendChild(el("div", { class: "pos-today-row" }, [
          el("span", {}, (r.name || ("طلب #" + r.id)) + (time ? " · " + time : "")),
          el("strong", {}, money(r.amount_total)),
        ]));
      });
      todayBox.appendChild(el("div", { class: "pos-total" }, [el("span", {}, "عدد المبيعات: " + recs.length), el("span", {}, money(sum))]));
    } catch (e) {
      todayBox.appendChild(el("div", { class: "empty" }, "تعذر تحميل مبيعات اليوم"));
    }
  }

  async function handleCode(raw) {
    const code = String(raw || "").trim();
    if (!code) return;
    let p = null;
    try { p = await findProductByBarcode(code, products); } catch (e) {}
    if (!p) {
      scanMsg.textContent = "⚠ منتج غير معروف — الباركود: " + code;
      focusScan();
      return;
    }
    addToCart(p);
  }

  function onCode(raw) {
    const code = String(raw || "").trim();
    if (!code) return;
    const now = Date.now();
    if (code === lastCode && now - lastCodeAt < 1500) return;
    lastCode = code; lastCodeAt = now;
    handleCode(code);
  }

  function stopCamera() {
    camRunning = false;
    if (camTimer) { clearInterval(camTimer); camTimer = null; }
    if (camReader) { try { camReader.reset(); } catch (e) {} camReader = null; }
    if (camStream) { camStream.getTracks().forEach(t => { try { t.stop(); } catch (e) {} }); camStream = null; }
    try { camVideo.srcObject = null; } catch (e) {}
    camWrap.style.display = "none";
    camBtn.textContent = "📷 تشغيل كاميرا الباركود";
  }
  window.__posStopCam = stopCamera;

  async function startCamera() {
    if (camRunning) { stopCamera(); return; }
    try { if (window.__retStopCam) window.__retStopCam(); } catch (e) {}
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      scanMsg.textContent = "الكاميرا غير متاحة في هذا المتصفح — اكتب الباركود يدوياً";
      return;
    }
    try {
      camStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false });
    } catch (e) {
      scanMsg.textContent = "تعذر فتح الكاميرا: " + (e.message || String(e)) + " — اكتب الباركود يدوياً";
      return;
    }
    camVideo.srcObject = camStream;
    camWrap.style.display = "";
    camRunning = true;
    camBtn.textContent = "⏹ إيقاف الكاميرا";
    try { await camVideo.play(); } catch (e) {}
    if ("BarcodeDetector" in window) {
      let detector = null;
      try { detector = new BarcodeDetector({ formats: ["ean_13", "ean_8", "upc_a", "upc_e", "code_128", "code_39", "qr_code"] }); } catch (e) { detector = null; }
      if (detector) {
        camTimer = setInterval(async () => {
          if (!camRunning) return;
          try {
            const codes = await detector.detect(camVideo);
            if (codes && codes.length) onCode(codes[0].rawValue);
          } catch (e) {}
        }, 200);
      }
    }
    if (!camTimer && window.ZXing && ZXing.BrowserMultiFormatReader) {
      try {
        camReader = new ZXing.BrowserMultiFormatReader();
        const pr = camReader.decodeFromVideoElementContinuously(camVideo, (result, err) => {
          if (result) onCode(result.getText());
        });
        if (pr && pr.catch) pr.catch(() => {});
      } catch (e) {
        scanMsg.textContent = "تعذر تشغيل قارئ الباركود — اكتب الباركود يدوياً";
      }
    }
    if (!camTimer && !camReader) {
      scanMsg.textContent = "لا يوجد قارئ باركود متاح في هذا المتصفح — اكتب الباركود يدوياً أو استخدم قارئاً خارجياً";
    }
  }
  camBtn.onclick = () => { if (camRunning) stopCamera(); else startCamera(); };

  async function handleScan() {
    const code = scanI.value.trim();
    if (!code) return;
    scanI.value = "";
    onCode(code);
  }
  scanI.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); handleScan(); } };

  try {
    const cfgs = await rpc("pos.config", "search", [[]]);
    const opened = await rpc("pos.session", "search", [[["state", "=", "opened"]]]);
    if (opened.length) sessionId = opened[opened.length - 1];
    else if (cfgs.length) {
      const vals = { config_id: cfgs[0] };
      if (window.__uid && window.__uid > 0) vals.user_id = window.__uid;
      sessionId = await rpc("pos.session", "create", [vals]);
    }
    status.textContent = sessionId ? ("الجلسة المفتوحة: #" + sessionId + " — امسح باركود المنتج بالكاميرا للبيع") : "لا توجد نقطة بيع مُعدّة — أضف إعدادات نقطة بيع أولاً";
    const pids = await rpc("product.product", "search", [[["sale_ok", "=", true], ["active", "=", true]]]);
    if (pids.length) products = await rpc("product.product", "read", [pids], { fields: ["id", "name", "list_price", "barcode", "categ_id", "standard_price", "qty_available"] });
  } catch (e) {
    status.textContent = "خطأ: " + e.message;
  }
  renderCart();
  await loadToday();
  focusScan();
}

async function openFleetDashboard() {
  stopPosCamera();
  currentModel = null; currentMenuKey = "fleet_dash";
  renderSidebar(APPS.find(a => a.id === "fleet"));
  const content = document.getElementById("content");
  content.innerHTML = "";
  const head = el("div", { class: "view-head" }, [
    el("h2", {}, "🚚 لوحة الحركة — النقل والعربيات والسواقين"),
    el("button", { class: "btn primary", onclick: () => openForm("fleet.trip", null, { title: "حركات النقل", model: "fleet.trip" }) }, "➕ رحلة جديدة"),
  ]);
  content.appendChild(head);
  const wrap = el("div", {}, el("div", { class: "empty" }, "جاري التحميل…"));
  content.appendChild(wrap);
  const fmt = n => Number(n || 0).toLocaleString("en-US");
  const STATE_AR = { planned: "مخططة", on_trip: "في الطريق", done: "مكتملة", cancelled: "ملغاة" };
  const TYPE_AR = { delivery: "توصيل لفرع", transfer: "نقل بين الفروع", pickup: "استلام من مورد", customer: "توصيل لعميل", other: "أخرى" };
  function mkTable(title, cols, rows, emptyText) {
    const box = el("div", { style: "margin-top:18px" }, [el("h3", { style: "margin:0 0 8px" }, title)]);
    if (!rows || !rows.length) { box.appendChild(el("div", { class: "empty" }, emptyText || "لا توجد بيانات")); return box; }
    const tw = el("div", { class: "table-scroll" });
    const table = el("table", { class: "data" });
    const thead = el("thead"); const hr = el("tr");
    cols.forEach(c => hr.appendChild(el("th", {}, c[0])));
    thead.appendChild(hr); table.appendChild(thead);
    const tbody = el("tbody");
    rows.forEach(r => {
      const tr = el("tr");
      cols.forEach(c => tr.appendChild(el("td", {}, String(c[1](r)))));
      tbody.appendChild(tr);
    });
    table.appendChild(tbody); tw.appendChild(table); box.appendChild(tw);
    return box;
  }
  try {
    const d = await rpc("fleet.report", "dashboard");
    wrap.innerHTML = "";
    const v = d.vehicles || {}, dr = d.drivers || {}, m = d.month || {};
    const tiles = [
      ["عربيات جاهزة", v.available + " / " + v.total, "🚐", "#16a34a"],
      ["في رحلة الآن", d.trips_active_count, "🛣️", "#2563eb"],
      ["سواقين جاهزين", dr.available + " / " + dr.total, "🧑‍✈️", "#7c3aed"],
      ["رحلات اليوم", d.trips_today, "🧾", "#d97706"],
      ["رحلات الشهر", m.trips, "📅", "#0891b2"],
      ["كيلومترات الشهر", fmt(m.km), "📍", "#db2777"],
      ["وقود الشهر", fmt(m.fuel), "⛽", "#dc2626"],
      ["تكاليف نقل الشهر", fmt(m.costs), "💰", "#714b67"],
    ];
    const grid = el("div", { style: "display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:14px" });
    tiles.forEach(([label, val, ic, col]) => {
      grid.appendChild(el("div", { class: "kpi-tile", style: "border-top:3px solid " + col }, [
        el("div", { style: "display:flex;justify-content:space-between;align-items:center" }, [
          el("div", { style: "font-size:22px" }, ic),
          el("div", { class: "kpi-num", style: "font-size:19px;font-weight:800;color:" + col }, String(val)),
        ]),
        el("div", { style: "color:var(--muted);font-size:12.5px;margin-top:8px;font-weight:600" }, label),
      ]));
    });
    wrap.appendChild(grid);
    wrap.appendChild(mkTable("🛣️ رحلات جارية الآن", [
      ["الرحلة", r => r.ref], ["العربية", r => r.vehicle], ["السائق", r => r.driver],
      ["إلى", r => r.to || r.branch || "—"], ["منذ", r => (r.date_start || "").slice(0, 16).replace("T", " ")],
    ], d.active_trips, "لا توجد رحلات جارية الآن ✔"));
    if (d.alerts && d.alerts.length) {
      wrap.appendChild(mkTable("⚠️ تنبيهات تراخيص (خلال 30 يوماً)", [
        ["النوع", r => r.kind], ["الاسم / اللوحة", r => r.name], ["البند", r => r.field],
        ["ينتهي في", r => r.expiry], ["متبقي بالأيام", r => r.days_left < 0 ? "منتهٍ منذ " + Math.abs(r.days_left) : r.days_left],
      ], d.alerts, ""));
    }
    wrap.appendChild(mkTable("🚐 تكاليف الشهر حسب العربية", [
      ["العربية", r => r.vehicle], ["رحلات", r => r.trips], ["كم", r => fmt(r.km)],
      ["وقود", r => fmt(r.fuel)], ["إجمالي التكاليف", r => fmt(r.costs)],
    ], d.by_vehicle, "لا توجد رحلات مكتملة هذا الشهر بعد"));
    wrap.appendChild(mkTable("🧑‍✈️ تكاليف الشهر حسب السائق", [
      ["السائق", r => r.driver], ["رحلات", r => r.trips], ["كم", r => fmt(r.km)],
      ["بدلات ومصاريف", r => fmt(r.allowance)], ["إجمالي التكاليف", r => fmt(r.costs)],
    ], d.by_driver, "لا توجد رحلات مكتملة هذا الشهر بعد"));
    wrap.appendChild(mkTable("🧾 آخر الرحلات", [
      ["الرحلة", r => r.ref], ["النوع", r => TYPE_AR[r.type] || r.type || ""],
      ["الحالة", r => STATE_AR[r.state] || r.state || ""],
      ["العربية", r => r.vehicle], ["السائق", r => r.driver],
      ["إلى", r => r.to || r.branch || "—"],
      ["المسافة (كم)", r => fmt(r.distance)], ["التكلفة", r => fmt(r.total_cost)],
    ], d.recent_trips, "لا توجد رحلات بعد"));
  } catch (e) {
    wrap.innerHTML = "";
    wrap.appendChild(el("div", { style: "padding:24px;color:#c00" }, "خطأ في تحميل لوحة الحركة: " + (e.message || String(e))));
  }
}

async function openFleetTrack() {
  stopPosCamera();
  currentModel = null; currentMenuKey = "fleet_track";
  renderSidebar(APPS.find(a => a.id === "fleet"));
  const content = document.getElementById("content");
  content.innerHTML = "";
  const wrap = el("div", {}, el("div", { class: "empty" }, "جاري التحميل…"));
  content.appendChild(wrap);
  const STATE_AR = {
    draft: "مسودة", sent: "مُرسل", prepared: "قيد التنفيذ", done: "مكتمل",
    cancel: "ملغي", planned: "مخططة", on_trip: "في الطريق", cancelled: "ملغاة"
  };
  const TYPE_AR = { shortage: "نواقص", finished: "منتج نهائي", raw: "خامات أولية" };
  const STEP_OK = "✔"; const STEP_PEND = "⏳"; const STEP_NONE = "⭕";
  function step(state, doneStates) {
    const s = (state || "").toString();
    if (doneStates.includes(s)) return STEP_OK;
    if (s === "draft" || s === "planned" || s === "sent") return STEP_PEND;
    return STEP_NONE;
  }
  async function load() {
    const raw = document.getElementById("ft-ref").value.trim();
    if (!raw) { wrap.innerHTML = ""; wrap.appendChild(el("div", { class: "empty" }, "أدخل رقم طلب النواقص أو إذن النقل")); return; }
    wrap.innerHTML = "";
    wrap.appendChild(el("h3", { style: "margin:0 0 12px" }, "🔎 مسار المنتج — " + raw));
    let req = null, pick = null, trip = null, mos = [];
    try {
      // Try requisition by ref
      let rres = await rpc("stock.requisition", "search", [[["name", "=", raw]]]);
      if (rres && rres.length) req = (await rpc("stock.requisition", "read", [rres[0]], { load: false }))[0];
      else {
        // Try picking by ref, then find its trip + requisition
        let pres = await rpc("stock.picking", "search", [[["name", "=", raw]]]);
        if (pres && pres.length) {
          pick = (await rpc("stock.picking", "read", [pres[0]], { load: false }))[0];
          let tres = await rpc("fleet.trip", "search", [[["picking_id", "=", pick.id]]]);
          if (tres && tres.length) {
            trip = (await rpc("fleet.trip", "read", [tres[0]], { load: false }))[0];
            if (trip && trip.requisition_id) {
              let r2 = await rpc("stock.requisition", "read", [trip.requisition_id[0]], { load: false });
              if (r2 && r2.length) req = r2[0];
            }
          }
        }
      }
      if (!req) { wrap.appendChild(el("div", { style: "color:#c00;padding:12px" }, "لم يُوجد طلب نواقص أو إذن نقل بالمرجع: " + raw)); return; }
      if (req.production_ids) {
        mos = await rpc("mrp.production", "read", [req.production_ids], { load: false });
      }
      if (!pick && req.picking_id) {
        pick = await rpc("stock.picking", "read", [req.picking_id[0]], { load: false });
        if (!trip) {
          let tres = await rpc("fleet.trip", "search", [[["picking_id", "=", pick.id]]]);
          if (tres && tres.length) trip = (await rpc("fleet.trip", "read", [tres[0]], { load: false }))[0];
        }
      }
    } catch (e) { wrap.appendChild(el("div", { style: "color:#c00;padding:12px" }, "خطأ: " + (e.message || String(e)))); return; }

    // header card: requisition
    const card = el("div", { class: "card", style: "max-width:760px;margin-bottom:14px" });
    card.appendChild(el("div", { style: "display:flex;justify-content:space-between;align-items:center;margin-bottom:8px" }, [
      el("div", { style: "font-size:18px;font-weight:800" }, "📋 طلب النواقص: " + (req.name || "#" + req.id)),
      el("span", { class: "status-badge st-" + (req.state || ""), style: "padding:2px 8px;border-radius:10px;font-size:11.5px;font-weight:700" }, STATE_AR[req.state] || req.state),
    ]));
    card.appendChild(el("div", { style: "color:var(--muted);font-size:13px;margin-bottom:8px" },
      "الفرع: " + (req.branch_id ? ("فرع #" + req.branch_id) : "—") + "  |  النوع: " + (TYPE_AR[req.request_type] || req.request_type) + "  |  الحالة: " + (STATE_AR[req.state] || req.state)));
    wrap.appendChild(card);

    // steps chain
    const steps = [];
    steps.push({ title: "طلب النواقص أُنشئ من الفرع", state: req.state, done: ["sent","prepared","done"], detail: req.name });
    steps.push({ title: "أُرسل الطلب للمخزن الرئيسي", state: req.state, done: ["prepared","done"], detail: req.state === "draft" ? "لم يُرسل بعد" : "مُرسل" });
    let prodState = "—";
    if (mos.length) prodState = mos.every(m => m.state === "done") ? "done" : (mos.some(m => m.state === "done") ? "partial" : mos[0].state);
    steps.push({ title: "الإنتاج يُنفّذ ويسلّم منتج نهائي للمخزن", state: prodState, done: ["done"], detail: mos.length ? mos.map(m => (m.name || "#"+m.id) + "(" + STATE_AR[m.state] + ")").join(", ") : "لا أوامر إنتاج" });
    const pickState = pick ? pick.state : "—";
    steps.push({ title: "المخزن يُسلّم المنتجات عبر إذن نقل للفرع", state: pickState, done: ["done"], detail: pick ? (pick.name || "#"+pick.id) : "لم يُنشأ إذن نقل بعد" });
    const tripState = trip ? trip.state : "—";
    steps.push({ title: "رحلة النقل تحمل المنتجات للفرع (عربية + سائق)", state: tripState, done: ["done"], detail: trip ? ((trip.vehicle_id ? "عربية #"+trip.vehicle_id : "—") + " / " + (trip.driver_id ? "سائق #"+trip.driver_id : "—")) : "لم تُنشأ رحلة نقل بعد" });
    steps.push({ title: "تسلّم الفرع المنتجات وأُكمل الطلب", state: req.state, done: ["done"], detail: req.state === "done" ? "تم التسليم للفرع" : "جاري التنفيذ" });

    const chain = el("div", { style: "margin-bottom:14px" });
    chain.appendChild(el("h4", { style: "margin:0 0 8px" }, "مسار السلعة (النهج):"));
    steps.forEach((s, i) => {
      const row = el("div", { style: "display:flex;align-items:center;gap:10px;padding:8px 0;border-bottom:1px solid var(--border)" });
      row.appendChild(el("div", { style: "font-size:16px;font-weight:700;min-width:24px" }, step(s.state, s.done)));
      const info = el("div", { style: "flex:1" });
      info.appendChild(el("div", { style: "font-weight:700;font-size:14px" }, s.title));
      info.appendChild(el("div", { style: "color:var(--muted);font-size:12.5px" }, s.detail));
      row.appendChild(info);
      const badge = el("div", { style: "font-size:11.5px;font-weight:700;padding:2px 8px;border-radius:10px" + (s.done.includes(s.state) ? ";background:#e7f7ec;color:#16a34a" : "") }, STATE_AR[s.state] || s.state);
      row.appendChild(badge);
      chain.appendChild(row);
    });
    wrap.appendChild(chain);

    // production detail
    if (mos.length) {
      const pt = el("div", { style: "margin-top:14px" });
      pt.appendChild(el("h4", { style: "margin:0 0 6px" }, "أوامر الإنتاج المرتبطة"));
      const t = el("table", { class: "data" });
      const thead = el("thead"); const hr = el("tr");
      ["الأمر", "المنتج", "الكمية", "الحالة", "الدفعة"].forEach(h => hr.appendChild(el("th", {}, h)));
      thead.appendChild(hr); t.appendChild(thead);
      const tb = el("tbody");
      mos.forEach(m => {
        const tr = el("tr", { onclick: () => openForm("mrp.production", m.id, { title: "أمر إنتاج", model: "mrp.production" }) });
        [m.name, m.product_id ? ("منتج #" + m.product_id) : "", m.quantity || 0, STATE_AR[m.state] || m.state, m.lot_id ? ("دفعة #" + m.lot_id) : "—"].forEach(v => tr.appendChild(el("td", {}, String(v))));
        tb.appendChild(tr);
      });
      t.appendChild(tb); pt.appendChild(t); wrap.appendChild(pt);
    }
    // trip detail
    if (trip) {
      const tt = el("div", { style: "margin-top:14px" });
      tt.appendChild(el("h4", { style: "margin:0 0 6px" }, "رحلة النقل المرتبطة"));
      const info = el("div", { style: "color:var(--muted);font-size:13px;line-height:1.7" });
      info.innerHTML = "الرحلة: " + (trip.name || "#" + trip.id) + "<br>الوجهة: " + (trip.dest_name || "—") + " (فرع #" + (trip.dest_branch_id || "—") + ")<br>الحالة: " + (STATE_AR[trip.state] || trip.state) + "<br>المسافة: " + (trip.distance || 0) + " كم | التكلفة: " + (trip.total_cost || 0);
      tt.appendChild(info);
      tt.appendChild(el("button", { class: "btn ok", onclick: () => openForm("fleet.trip", trip.id, { title: "رحلة النقل", model: "fleet.trip" }), style: "margin-top:8px" }, "افتح رحلة النقل"));
      wrap.appendChild(tt);
    }
    wrap.appendChild(el("div", { style: "margin-top:14px" }, el("input", { id: "ft-ref", type: "text", placeholder: "أدخل رقم طلب نواقص (REQ/...) أو إذن نقل", style: "width:100%;padding:10px;border-radius:6px;border:1px solid var(--border)" })));
    wrap.appendChild(el("button", { class: "btn primary", onclick: load, style: "margin-top:8px" }, "🔍 عرض المسار"));
  }
  // initial empty input
  wrap.innerHTML = "";
  wrap.appendChild(el("h3", { style: "margin:0 0 12px" }, "🔎 تتبع المسار السلعي (نهج السيستم)"));
  wrap.appendChild(el("p", { style: "color:var(--muted);font-size:13px;margin-bottom:12px" },
    "أدخل رقم طلب النواقص (مثل REQ/00001) أو رقم إذن النقل لمشاهدة المسار الكامل: طلب → إنتاج → إذن نقل → رحلة نقل → تسليم الفرع."));
  wrap.appendChild(el("input", { id: "ft-ref", type: "text", placeholder: "أدخل رقم طلب نواقص (REQ/...) أو إذن نقل", style: "width:100%;padding:10px;border-radius:6px;border:1px solid var(--border);margin-bottom:8px" }));
  wrap.appendChild(el("button", { class: "btn primary", onclick: load }, "🔍 عرض المسار"));
}

async function openBranchesDashboard() {
  currentModel = null; currentMenuKey = "branches_dash";
  renderSidebar(APPS.find(a => a.id === "branches"));
  const content = document.getElementById("content");
  content.innerHTML = "";
  const head = el("div", { class: "view-head" }, [
    el("h2", {}, "🏢 لوحة الفروع"),
    el("div", { class: "spacer" }),
    el("button", { class: "btn primary", onclick: () => openBranchWizard() }, "➕ إنشاء فرع جديد"),
  ]);
  content.appendChild(head);
  const wrap = el("div", {}, el("div", { class: "empty" }, "جاري التحميل…"));
  content.appendChild(wrap);
  const metric = async (model, accept, branchId) => {
    const ids = await rpc(model, "search", [[["branch_id", "=", branchId]]]);
    if (!ids.length) return { count: 0, sum: 0, recs: [] };
    const recs = await rpc(model, "read", [ids]);
    let sum = 0, count = 0;
    recs.forEach(r => { if (accept(r)) { count++; sum += (r.amount_total || 0); } });
    return { count, sum, recs };
  };
  try {
    const bids = await rpc("res.branch", "search", [[]]);
    const branches = bids.length ? await rpc("res.branch", "read", [bids]) : [];
    const rows = [];
    for (const b of branches) {
      const pos = await metric("pos.order", r => r.state === "paid" || r.state === "done", b.id).catch(() => ({ count: 0, sum: 0, recs: [] }));
      const sale = await metric("sale.order", r => r.state === "sale" || r.state === "done", b.id).catch(() => ({ count: 0, sum: 0, recs: [] }));
      let openReq = 0, waitingProd = 0;
      try {
        const rids = await rpc("stock.requisition", "search", [[["branch_id", "=", b.id]]]);
        if (rids.length) {
          (await rpc("stock.requisition", "read", [rids])).forEach(r => {
            if (r.state !== "done" && r.state !== "cancel") openReq++;
            if (r.request_type === "finished" && r.state === "sent") waitingProd++;
          });
        }
      } catch (e) {}
      rows.push({ b, pos, sale, openReq, waitingProd });
    }
    wrap.innerHTML = "";
    if (!branches.length) {
      wrap.appendChild(el("div", { class: "empty" }, "لا توجد فروع بعد — أنشئ أول فرع من الزر بالأعلى"));
      return;
    }
    const tbody = el("tbody");
    rows.forEach(r => {
      tbody.appendChild(el("tr", {}, [
        el("td", {}, [el("strong", {}, r.b.name), el("div", { class: "card-desc" }, r.b.code || "")]),
        el("td", {}, r.pos.count + " عملية — " + Number(r.pos.sum).toLocaleString("en-US", { maximumFractionDigits: 2 })),
        el("td", {}, r.sale.sum ? Number(r.sale.sum).toLocaleString("en-US", { maximumFractionDigits: 2 }) : "—"),
        el("td", {}, String(r.openReq)),
        el("td", {}, r.waitingProd ? String(r.waitingProd) : "—"),
        el("td", {}, [
          el("button", { class: "btn sm", onclick: () => openList({ title: "طلبات " + r.b.name, model: "stock.requisition", domain: [["branch_id", "=", r.b.id]] }) }, "📦 طلباته"),
          " ",
          el("button", { class: "btn sm", onclick: () => openList({ title: "مبيعات " + r.b.name, model: "pos.order", domain: [["branch_id", "=", r.b.id]] }) }, "🧾 مبيعاته"),
        ]),
      ]));
    });
    wrap.appendChild(el("div", { class: "table-scroll" }, el("table", { class: "data" }, [
      el("thead", {}, el("tr", {}, [el("th", {}, "الفرع"), el("th", {}, "مبيعات نقطة البيع"), el("th", {}, "أوامر بيع"), el("th", {}, "طلبات مفتوحة"), el("th", {}, "بانتظار الإنتاج"), el("th", {}, "")])),
      tbody,
    ])));
  } catch (e) {
    wrap.innerHTML = "";
    wrap.appendChild(el("div", { class: "empty" }, "خطأ: " + e.message));
  }
}

async function openBranchWizard() {
  currentModel = null; currentMenuKey = "branch_wizard";
  renderSidebar(APPS.find(a => a.id === "branches"));
  const content = document.getElementById("content");
  content.innerHTML = "";
  content.appendChild(el("div", { class: "view-head" }, [el("h2", {}, "➕ إنشاء فرع جديد وحساب موظفه")]));
  const nameI = el("input", { type: "text", placeholder: "مثال: فرع مدينة نصر" });
  const codeI = el("input", { type: "text", placeholder: "مثال: NASR" });
  const empI = el("input", { type: "text", placeholder: "اسم الموظف (اختياري)" });
  const loginI = el("input", { type: "text", placeholder: "اسم الدخول للفرع" });
  const passI = el("input", { type: "password", placeholder: "كلمة المرور" });
  loginI.oninput = () => { if (!codeI.dataset.touched) codeI.value = loginI.value.trim().toUpperCase(); };
  codeI.oninput = () => { codeI.dataset.touched = "1"; };
  const fld = (label, input) => el("div", { class: "field" }, [el("label", {}, label), input]);
  const sellCb = el("input", { type: "checkbox" }); sellCb.checked = true;
  const shortCb = el("input", { type: "checkbox" }); shortCb.checked = true;
  const receiveCb = el("input", { type: "checkbox" }); receiveCb.checked = true;
  const stockCb = el("input", { type: "checkbox" });
  const err = el("div", { class: "login-err" });
  const submit = el("button", { class: "btn primary", style: "margin-top:14px", onclick: async () => {
    err.textContent = "";
    if (!nameI.value.trim() || !loginI.value.trim() || !passI.value) { err.textContent = "املأ اسم الفرع واسم الدخول وكلمة المرور"; return; }
    if (!sellCb.checked && !shortCb.checked && !receiveCb.checked) { err.textContent = "اختر صلاحية واحدة على الأقل (بيع أو طلبات أو استلام)"; return; }
    try {
      const r = await rpc("res.branch", "action_create_branch_full", [{
        name: nameI.value.trim(), code: codeI.value.trim(), login: loginI.value.trim(),
        password: passI.value, employee_name: empI.value.trim(),
        can_sell: sellCb.checked, can_shortage: shortCb.checked, can_stock_view: stockCb.checked,
        can_receive: receiveCb.checked,
      }]);
      toast("تم إنشاء الفرع وحساب " + r.login + " ✔");
      openBranchesDashboard();
    } catch (e) { err.textContent = e.message; }
  } }, "إنشاء الفرع والحساب ✔");
  const card = el("div", { class: "card", style: "max-width:760px" }, [
    el("p", { class: "card-desc" }, "سيتم إنشاء الفرع + مجموعة صلاحياته + حساب دخول موظف الفرع (الفرع يشوف مستنداته فقط تلقائياً)."),
    el("div", { class: "form-grid", style: "margin-top:12px" }, [
      fld("اسم الفرع *", nameI),
      fld("رمز الفرع", codeI),
      fld("اسم الموظف", empI),
      fld("اسم الدخول *", loginI),
      fld("كلمة المرور *", passI),
    ]),
    el("h4", { style: "margin:16px 0 8px" }, "صلاحيات الفرع"),
    el("div", { class: "perm-grid" }, [
      el("label", { class: "perm-item" }, [sellCb, "🧾 بيع من نقطة البيع (ويسمع فوراً في النظام)"]),
      el("label", { class: "perm-item" }, [shortCb, "📦 طلبات نواقص وخامات ومنتجات نهائية"]),
      el("label", { class: "perm-item" }, [receiveCb, "📥 استلام التوريدات الواصلة بالهاتف (مسح باركود)"]),
      el("label", { class: "perm-item" }, [stockCb, "📊 رؤية المخزون (اختياري)"]),
    ]),
    err,
    submit,
  ]);
  content.appendChild(card);
}

async function openSessions() {
  currentModel = null; currentMenuKey = "sessions";
  const content = document.getElementById("content");
  content.innerHTML = "";
  content.appendChild(el("div", { class: "view-head" }, [el("h2", {}, "\u0627\u0644\u062c\u0644\u0633\u0627\u062a")]));
  const wrap = el("div");
  content.appendChild(wrap);
  try {
    const rows = await rpc("sessions_list", []);
    renderReportTable(wrap, rows.map(r => ({ login: r.login, user_id: r.user_id, left: r.left, token: r.token })));
    const tbody = wrap.querySelector("tbody");
    if (tbody) {
      rows.forEach((r, i) => {
        const tr = tbody.children[i];
        const td = el("td", {}, el("button", { class: "btn sm danger", onclick: async () => {
          try { await rpc("session_revoke", [r.full]); toast("\u062a\u0645 \u0625\u0646\u0647\u0627\u0621 \u0627\u0644\u062c\u0644\u0633\u0629"); openSessions(); }
          catch (e) { toast(e.message, true); }
        } }, "\u0625\u0646\u0647\u0627\u0621"));
        tr.appendChild(td);
      });
    }
  } catch (e) { wrap.appendChild(el("div", { class: "empty" }, "\u062e\u0637\u0623: " + e.message)); }
}

async function openReport(menu) {
  currentModel = null;
  currentMenuKey = menuKey(menu);
  renderSidebar(APPS.find(a => a.id === currentApp));
  const content = document.getElementById("content");
  content.innerHTML = "";
  const head = el("div", { class: "view-head" }, [el("h2", {}, menu.title)]);
  content.appendChild(head);
  const wrap = el("div");
  content.appendChild(wrap);
  try {
    let rows;
    if (menu.report === "balance") rows = await rpc("stock.report", "balance");
    else if (menu.report === "ledger") rows = await rpc("stock.report", "ledger");
    else if (menu.report === "expiry") rows = await rpc("stock.report", "expiry", [30]);
    else if (menu.report === "valuation") rows = await rpc("stock.report", "valuation");
    else if (menu.report === "rfq_compare") rows = await rpc("purchase.order", "compare");
    else if (menu.report === "trial_balance") rows = await rpc("account.report", "trial_balance");
    else if (menu.report === "profit_loss") rows = await rpc("account.report", "profit_loss");
    else if (menu.report === "balance_sheet") rows = await rpc("account.report", "balance_sheet");
    else if (menu.report === "aging") rows = await rpc("account.report", "aging", [30]);
    else if (menu.report === "aging_payables") rows = await rpc("account.report", "aging_payables", [30]);
    else if (menu.report === "general_ledger") rows = await rpc("account.report", "general_ledger");
    else if (menu.report === "cash_flow") rows = await rpc("account.report", "cash_flow");
    else if (menu.report === "dashboard") return openDashboard();
    else if (menu.report === "cost") rows = await rpc("cost.analysis", "by_order");
    else if (menu.report === "branches") rows = await rpc("account.report", "by_branch");
    renderReportTable(wrap, rows);
  } catch (e) { wrap.appendChild(el("div", { class: "empty" }, "خطأ: " + e.message)); }
}

async function openDashboard() {
  navPush({ v: "page", page: "dashboard" });
  currentModel = null;
  currentMenuKey = "dashboard";
  renderSidebar(APPS.find(a => a.id === currentApp));
  const content = document.getElementById("content");
  content.innerHTML = "";
  content.appendChild(el("div", { class: "view-head" }, [el("h2", {}, "لوحة المؤشرات المالية")]));
  const DQA = [
    ["لوحة المؤشرات", { report: "dashboard" }],
    ["استلام", "stock.picking", { picking_type: "incoming" }],
    ["فاتورة", "account.move", null],
    ["دفعة", "account.payment", null],
    ["تقرير الرصيد", { report: "balance" }],
    ["حركة الصنف", { report: "ledger" }],
  ];
  const dq = el("div", { style: "display:flex;flex-wrap:wrap;gap:9px;margin-bottom:14px" });
  DQA.forEach(([t, m, d]) => {
    dq.appendChild(el("button", {
      class: "btn",
      style: "background:var(--card);border:1px solid var(--border);border-radius:10px;padding:10px 14px;font-weight:700",
      onclick: () => {
        if (typeof m === "string") openForm(m, null, { title: t, defaults: d || {} });
        else openReport(m);
      },
    }, t));
  });
  content.appendChild(dq);
  const wrap = el("div");
  content.appendChild(wrap);
  try {
    const d = await rpc("account.report", "dashboard");
    const labels = { cash:"النقدية", receivables:"العملاء (مدينون)", inventory:"المخزون",
      payables:"الموردون (دائنون)", revenue:"الإيرادات", expense:"المصروفات", profit:"صافي الربح" };
    const grid = el("div", { class: "form-grid" });
    Object.entries(d).forEach(([k, v]) => {
      grid.appendChild(el("div", { class: "field" }, [
        el("label", {}, labels[k] || k),
        el("div", { style: "font-size:20px;font-weight:700" }, Number(v).toFixed(2)),
      ]));
    });
    wrap.appendChild(grid);
  } catch (e) { wrap.appendChild(el("div", { class: "empty" }, "خطأ: " + e.message)); }
}

function renderReportTable(wrap, rows) {
  wrap.innerHTML = "";
  const tableWrap = el("div", { style: "overflow-x:auto" });
  if (!rows || !rows.length) { wrap.appendChild(el("div", { class: "empty" }, "لا توجد بيانات")); return; }
  const cols = Object.keys(rows[0]);
  const table = el("table", { class: "data" });
  const thead = el("tr");
  const labels = { product:"المنتج", code:"الرمز", location:"الموقع", lot:"الدفعة",
    quantity:"الكمية", reference:"المرجع", from:"من", to:"إلى", expiration:"الصلاحية",
    days_left:"الأيام المتبقية", order:"الأمر", material:"المواد", labor:"العمالة",
    overhead:"غير مباشر", total:"الإجمالي", unit_cost:"تكلفة الوحدة", state:"الحالة",
    value:"القيمة", method:"الطريقة", date:"التاريخ",
    vendor:"المورد", order:"الأمر", price:"السعر", discount:"الخصم", date_planned:"المتوقع",
    debit:"مدين", credit:"دائن", balance:"الرصيد", net:"الصافي", type:"النوع",
    bucket:"الفترة", amount:"المبلغ", planned:"المخطط", variance:"الانحراز",
    inflow:"وارد", outflow:"صادر", partner:"الشريك", ref:"المرجع" };
  cols.forEach(c => thead.appendChild(el("th", {}, labels[c] || c)));
  table.appendChild(el("thead", {}, thead));
  const tbody = el("tbody");
  rows.forEach(r => {
    const tr = el("tr");
    cols.forEach(c => {
      let v = r[c];
      if (c === "quantity") v = Number(v).toFixed(2);
      tr.appendChild(el("td", {}, v == null ? "" : String(v)));
    });
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  tableWrap.appendChild(table);
  wrap.appendChild(tableWrap);
  wrap.appendChild(el("div", { class: "card-desc", style: "margin-top:12px" }, `عدد السطور: ${rows.length}`));
}

async function openList(menu) {
  navPush(navForMenu(menu));
  if (menu.custom === "sessions") return openSessions();
  if (menu.custom === "pos_screen") return openPosScreen();
  if (menu.custom === "branches_dash") return openBranchesDashboard();
  if (menu.custom === "branch_wizard") return openBranchWizard();
  if (menu.custom === "lot_trace") return openLotTrace();
  if (menu.custom === "fleet_dash") return openFleetDashboard();
  if (menu.custom === "fleet_track") return openFleetTrack();  if (menu.custom === "branch_receipt") return openBranchReceipt();
  if (menu.report) return openReport(menu);
  if (menu.import) return openImport();
  if (menu.plan) return openPlan();
  currentModel = menu.model;
  currentMenuKey = menuKey(menu);
  currentMenuObj = menu;
  renderSidebar(APPS.find(a => a.id === currentApp));
  const content = document.getElementById("content");
  content.innerHTML = "";
  let fields;
  try {
    fields = await rpc(menu.model, "fields_get");
  } catch (e) {
    content.appendChild(el("div", { style: "padding:24px;color:#c00;background:#fee;border:1px solid #fcc;border-radius:8px" },
      "تعذر تحميل النموذج \"" + menu.model + "\": " + (e.message || String(e))));
    toast("فشل تحميل النموذج: " + (e.message || String(e)), true);
    return;
  }
  modelsCache[menu.model] = fields;
  let domain = menu.domain || [];
  let view = "list";

  const crumb = el("div", { style: "display:flex;align-items:center;gap:8px;color:var(--muted);font-size:13px;margin-bottom:10px" }, [
    el("span", {}, APPS.find(a => a.id === currentApp)?.title || ""),
    el("span", {}, "/"),
    el("span", { style: "color:var(--text);font-weight:600" }, menu.title),
  ]);
  content.appendChild(crumb);

  const head = el("div", { class: "view-head" }, [el("h2", {}, menu.title), el("div", { class: "spacer" })]);
  const switcher = el("div", { style: "display:flex;gap:4px;background:var(--bg-soft);padding:3px;border-radius:8px;border:1px solid var(--border)" });
  [["list","☰ قائمة"],["kanban","▦ كانبان"],["calendar","📅 تقويم"],["pivot","▤ جدول"]].forEach(([v, lbl]) => {
    const b = el("button", { class: "btn sm", style: "border:none;background:transparent" }, lbl);
    if (v === view) b.style.background = "var(--card)", b.style.boxShadow = "var(--shadow)";
    b.onclick = () => { view = v; [...switcher.children].forEach(c => c.style.background = "transparent"); b.style.background = "#fff"; load(); };
    switcher.appendChild(b);
  });
  head.appendChild(switcher);
  head.appendChild(el("button", { class: "btn primary", onclick: () => openForm(menu.model, null, menu) }, "+ إنشاء"));
  content.appendChild(head);

  const toolbar = el("div", { class: "toolbar" });
  const search = el("input", { type: "text", placeholder: "بحث..." });
  toolbar.appendChild(search);

  // Saved filters dropdown
  const filterSelect = el("select", { style: "margin-inline-start:8px;padding:4px 8px;border-radius:6px;border:1px solid var(--border);background:var(--card)" });
  filterSelect.appendChild(el("option", { value: "" }, "📋 فلاتر محفوظة..."));
  toolbar.appendChild(filterSelect);

  // Load saved filters
  loadSavedFilters(menu.model, filterSelect);

  filterSelect.onchange = async () => {
    const fid = filterSelect.value;
    if (!fid) return;
    try {
      const filters = await rpc("ir.filters", "read", [[parseInt(fid)]]);
      if (filters.length) {
        const f = filters[0];
        domain = typeof f.domain === "string" ? JSON.parse(f.domain) : (f.domain || []);
        load();
      }
    } catch (e) { toast(e.message || String(e), true); }
    filterSelect.value = "";
  };

  const saveFilterBtn = el("button", { class: "btn sm", onclick: () => openSaveFilterDialog(menu) }, "💾 حفظ الفلتر");
  toolbar.appendChild(saveFilterBtn);

  const expCsv = el("button", { class: "btn sm" }, "⬇ CSV");
  const expXlsx = el("button", { class: "btn sm" }, "⬇ Excel");
  toolbar.appendChild(expCsv);
  toolbar.appendChild(expXlsx);
  const pager = el("div", { style: "margin-inline-start:auto;display:flex;align-items:center;gap:8px;font-size:13px;color:var(--muted)" });
  toolbar.appendChild(pager);
  content.appendChild(toolbar);

  const viewWrap = el("div");
  content.appendChild(viewWrap);

  const PAGE_SIZE = 50;
  let page = 1;
  let lastDom = domain.slice();

  function downloadBase64(filename, b64, mime) {
    const a = document.createElement("a");
    a.href = "data:" + mime + ";base64," + b64;
    a.download = filename;
    document.body.appendChild(a); a.click(); a.remove();
  }
  function doExportPdf() {
    const r = rpcSys("export_pdf", { model: menu.model, domain: lastDom });
    Promise.resolve(r).then(x => downloadBase64("report.pdf", x, "application/pdf"))
      .catch(e => toast("فشل PDF: " + e.message, true));
  }

  async function doExport(kind) {
    try {
      const r = await rpcSys(kind, { model: menu.model, domain: lastDom });
      const mime = kind === "export_xlsx"
        ? "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" : "text/csv";
      downloadBase64(r.filename, r.content, mime);
    } catch (e) { toast("فشل التصدير: " + e.message, true); }
  }
  expCsv.onclick = () => doExport("export_csv");
  expXlsx.onclick = () => doExport("export_xlsx");

  async function load() { try {
    const term = search.value.trim();
    let dom = domain.slice();
    if (term) {
      const nameField = fields.name ? "name" : Object.keys(fields)[0];
      const arms = [[nameField, "ilike", term]];
      if (fields.ref) arms.push(["ref", "ilike", term]);
      dom = [(arms.length > 1 ? ["|", arms[0], arms[1]] : arms[0])].concat(dom);
    }
    lastDom = dom;
    // Store domain and sort on menu for saving filters
    menu.lastDomain = dom;
    menu.lastSort = [];
    pager.innerHTML = "";
    let ids, total;
    if (view === "list") {
      total = await rpc(menu.model, "search_count", [dom]);
      const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
      if (page > pages) page = pages;
      ids = await rpc(menu.model, "search", [dom], { limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE });
      const prev = el("button", { class: "btn sm", disabled: page <= 1 ? "disabled" : null }, "السابق");
      const next = el("button", { class: "btn sm", disabled: page >= pages ? "disabled" : null }, "التالي");
      prev.onclick = () => { if (page > 1) { page--; load(); } };
      next.onclick = () => { if (page < pages) { page++; load(); } };
      pager.appendChild(prev);
      pager.appendChild(el("span", {}, `صفحة ${page} / ${pages} - ${total} سجل`));
      pager.appendChild(next);
    } else {
      ids = await rpc(menu.model, "search", [dom], { limit: 200 });
    }
    const display = await rpc(menu.model, "display_for", [ids]);
    const recs = ids.length ? await rpc(menu.model, "read", [ids]) : [];
    if (view === "kanban") renderKanban(viewWrap, menu, fields, recs, display);
    else if (view === "calendar") renderCalendar(viewWrap, menu, fields, recs, display);
    else if (view === "pivot") renderPivot(viewWrap, menu, fields, recs, display);
    else renderTable(viewWrap, menu, fields, recs, display);
    } catch (e) { toast(e.message || String(e), true); }
  }
  search.oninput = debounce(() => { page = 1; load(); }, 250);
  load();
}

function listColumns(model, fields) {
  const preferred = ["name", "ref", "partner_id", "product_id", "code", "barcode", "login",
    "date_order", "date", "state", "amount_total", "qty_available", "list_price",
    "quantity", "user_type", "type"];
  const cols = preferred.filter(f => fields[f]);
  const hideByModel = { "ir.qweb": ["arch"] };
  const hiddenFields = hideByModel[model] || [];
  for (const f of Object.keys(fields)) {
    if (cols.length >= 7) break;
    if (!cols.includes(f) && !hiddenFields.includes(f) && !["active","description","notes","datas","model_access","field_access"].includes(f)
        && fields[f].type !== "one2many" && fields[f].type !== "many2many") cols.push(f);
  }
  return cols.slice(0, 7);
}

function renderTable(wrap, menu, fields, recs, display) {
  wrap.innerHTML = "";
  if (!recs.length) { wrap.appendChild(el("div", { class: "empty" }, "لا توجد سجلات")); return; }
  const cols = listColumns(menu.model, fields);
  const table = el("table", { class: "data" });
  const thead = el("tr");
  // Add checkbox column for mass actions
  thead.appendChild(el("th", { style: "width:40px;text-align:center" }, el("input", { type: "checkbox", id: "select-all", style: "width:16px;height:16px" })));
  cols.forEach(c => thead.appendChild(el("th", {}, fields[c].string || c)));
  if (menu.model === "ir.qweb") thead.appendChild(el("th", {}, "معاينة"));
  table.appendChild(el("thead", {}, thead));
  const tbody = el("tbody");
  recs.forEach(rec => {
    const tr = el("tr", { onclick: (e) => { if (e.target.type !== "checkbox") openForm(menu.model, rec.id, menu); } });
    tr.dataset.id = rec.id;
    const cb = el("input", { type: "checkbox", class: "row-select", value: rec.id, style: "width:16px;height:16px;cursor:pointer" });
    cb.onclick = (e) => { e.stopPropagation(); updateBulkToolbar(); };
    tr.appendChild(el("td", { style: "text-align:center" }, cb));
    cols.forEach(c => {
      const t = cellText(rec, c, fields, display);
      const long = typeof t === "string" && !t.includes("<") && t.length > 40;
      tr.appendChild(el("td", long ? { title: t } : {}, long ? t.slice(0, 40) + "…" : t));
    });
    if (menu.model === "ir.qweb") {
      const pb = el("button", { class: "btn sm ok", title: "معاينة القالب" }, "👁");
      pb.onclick = (e) => { e.stopPropagation(); previewQrTemplate(rec.id); };
      tr.appendChild(el("td", {}, pb));
    }
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  wrap.appendChild(el("div", { class: "table-scroll" }, table));

  // Bulk action toolbar (initially hidden)
  const bulkBar = el("div", { id: "bulk-toolbar", class: "toolbar", style: "display:none;margin-top:10px;padding:10px;background:var(--primary-soft);border-radius:8px;border:1px solid var(--primary)" });
  bulkBar.innerHTML = `
    <span id="bulk-count" style="font-weight:600;margin-inline-end:12px">0 سجل محدد</span>
    <button class="btn danger" onclick="bulkDelete('${menu.model}')">🗑 حذف</button>
    <button class="btn" onclick="bulkExport('${menu.model}', 'csv')">⬇ CSV</button>
    <button class="btn" onclick="bulkExport('${menu.model}', 'xlsx')">⬇ Excel</button>
    ${fields.state ? `<button class="btn" onclick="bulkChangeState('${menu.model}')">🔄 تغيير الحالة</button>` : ""}
    <button class="btn" onclick="clearSelection()" style="margin-inline-start:auto">إلغاء التحديد</button>
  `;
  wrap.appendChild(bulkBar);

  // Select all handler
  const selectAll = wrap.querySelector("#select-all");
  if (selectAll) {
    selectAll.onchange = () => {
      wrap.querySelectorAll(".row-select").forEach(cb => { cb.checked = selectAll.checked; });
      updateBulkToolbar();
    };
  }
}

/* ---------- Mass Actions (Bulk Operations) ---------- */
function updateBulkToolbar() {
  const wrap = document.getElementById("content");
  const checked = wrap.querySelectorAll(".row-select:checked");
  const bar = document.getElementById("bulk-toolbar");
  const countEl = document.getElementById("bulk-count");
  if (bar && countEl) {
    if (checked.length > 0) {
      bar.style.display = "flex";
      countEl.textContent = `${checked.length} سجل محدد`;
    } else {
      bar.style.display = "none";
    }
  }
}

function getSelectedIds() {
  return Array.from(document.querySelectorAll(".row-select:checked")).map(cb => parseInt(cb.value));
}

function clearSelection() {
  document.querySelectorAll(".row-select").forEach(cb => { cb.checked = false; });
  const selectAll = document.getElementById("select-all");
  if (selectAll) selectAll.checked = false;
  updateBulkToolbar();
}

async function bulkDelete(model) {
  const ids = getSelectedIds();
  if (!ids.length) return;
  if (!confirm(`حذف ${ids.length} سجل؟ هذا لا يمكن التراجع عنه.`)) return;
  try {
    await rpc(model, "unlink", [ids]);
    toast(`تم حذف ${ids.length} سجل ✔`);
    clearSelection();
    refreshCurrentList(model);
  } catch (e) { toast(e.message, true); }
}

async function bulkExport(model, format) {
  const ids = getSelectedIds();
  if (!ids.length) return;
  try {
    const domain = [["id", "in", ids]];
    const kind = format === "csv" ? "export_csv" : "export_xlsx";
    const r = await rpcSys(kind, { model, domain });
    const mime = format === "xlsx"
      ? "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" : "text/csv";
    const a = document.createElement("a");
    a.href = "data:" + mime + ";base64," + r.content;
    a.download = r.filename;
    document.body.appendChild(a); a.click(); a.remove();
    toast(`تم التصدير ${format.toUpperCase()} ✔`);
  } catch (e) { toast(e.message, true); }
}

async function bulkChangeState(model) {
  const ids = getSelectedIds();
  if (!ids.length) { toast("اختر سجلاً واحداً على الأقل", true); return; }
  try {
    const fields = await rpc(model, "fields_get");
    const stateField = fields.state;
    if (!stateField || !stateField.selection) { toast("لا يوجد حقل حالة", true); return; }
    const states = stateField.selection.map(([v, l]) => ({ value: v, label: l }));
    const selRaw = prompt("اختر الحالة (اكتب الكود أو الاسم):\n" + states.map(s => `${s.value}: ${s.label}`).join("\n"));
    if (selRaw == null) return;
    const sel = String(selRaw).trim();
    if (!sel) return;
    const valid = states.find(s => s.value === sel || s.label === sel);
    if (!valid) { toast("حالة غير صالحة", true); return; }
    await rpc(model, "write", [ids, { state: valid.value }]);
    toast(`تم تحديث الحالة لـ ${ids.length} سجل ✔`);
    clearSelection();
    refreshCurrentList(model);
  } catch (e) { toast(e.message || String(e), true); }
}

function refreshCurrentList(model) {
  if (!currentMenuKey) return;
  const menu = (currentMenuObj && currentMenuObj.model === model)
    ? currentMenuObj
    : (findMenuByModel(model) || { model, title: modelTitle(model) });
  openList(menu);
}

function findMenuByModel(model) {
  for (const app of APPS) {
    for (const m of app.menus || []) {
      if (m.model === model) return m;
    }
  }
  return null;
}

/* ---------- Saved Filters / Views ---------- */
async function loadSavedFilters(model, selectEl) {
  try {
    const res = await rpcSys("filters_list", { model });
    selectEl.innerHTML = '<option value="">📋 فلاتر محفوظة...</option>';
    res.filters.forEach(f => {
      const opt = el("option", { value: f.id }, `${f.is_default ? "⭐ " : ""}${f.name}`);
      selectEl.appendChild(opt);
    });
  } catch (e) {
    console.warn("Could not load saved filters:", e);
  }
}

function openSaveFilterDialog(menu) {
  const currentDomain = menu.lastDomain || [];
  const currentSort = menu.lastSort || [];
  
  const dlg = el("div", { class: "modal-overlay" });
  const box = el("div", { class: "modal-box", style: "max-width:500px" });
  dlg.appendChild(box);
  box.appendChild(el("h3", {}, "حفظ فلتر حالي"));
  
  const form = el("div", { style: "display:flex;flex-direction:column;gap:12px;margin-top:16px" });
  
  form.appendChild(el("label", {}, [
    el("span", {}, "الاسم"), 
    el("input", { id: "sf-name", type: "text", placeholder: "مثال: عملاء متأخرين", style: "width:100%;margin-top:4px;padding:8px;border-radius:6px;border:1px solid var(--border)" })
  ]));
  
  form.appendChild(el("label", {}, [
    el("span", {}, "المجال (Domain) - JSON"),
    el("textarea", { id: "sf-domain", rows: 4, style: "width:100%;margin-top:4px;padding:8px;border-radius:6px;border:1px solid var(--border);font-family:monospace;font-size:12px" }, JSON.stringify(currentDomain, null, 2))
  ]));
  
  form.appendChild(el("label", {}, [
    el("span", {}, "الترتيب (Sort) - JSON"),
    el("textarea", { id: "sf-sort", rows: 2, style: "width:100%;margin-top:4px;padding:8px;border-radius:6px;border:1px solid var(--border);font-family:monospace;font-size:12px" }, JSON.stringify(currentSort, null, 2))
  ]));
  
  form.appendChild(el("label", { style: "display:flex;align-items:center;gap:8px" }, [
    el("input", { id: "sf-default", type: "checkbox" }),
    el("span", {}, "تعيين كافتراضي لهذا النموذج")
  ]));
  
  const actions = el("div", { style: "display:flex;gap:8px;justify-content:flex-end;margin-top:8px" });
  actions.appendChild(el("button", { class: "btn", onclick: () => dlg.remove() }, "إلغاء"));
  actions.appendChild(el("button", { class: "btn primary", onclick: async () => {
    const name = document.getElementById("sf-name").value.trim();
    if (!name) { toast("الاسم مطلوب", true); return; }
    let domain, sort;
    try {
      domain = JSON.parse(document.getElementById("sf-domain").value || "[]");
      sort = JSON.parse(document.getElementById("sf-sort").value || "[]");
    } catch (e) { toast("JSON غير صالح", true); return; }
    const isDefault = document.getElementById("sf-default").checked;
    try {
      await rpcSys("filters_save", { model: menu.model, name, domain: JSON.stringify(domain), context: "{}", sort: JSON.stringify(sort), is_default: isDefault });
      toast("تم حفظ الفلتر ✔");
      dlg.remove();
      // Reload filter dropdown
      const selectEl = document.querySelector("#content .toolbar select");
      if (selectEl) loadSavedFilters(menu.model, selectEl);
    } catch (e) { toast(e.message, true); }
  }}, "حفظ"));
  form.appendChild(actions);
  box.appendChild(form);
  document.getElementById("modal-root").appendChild(dlg);
  document.getElementById("sf-name").focus();
}

function renderKanban(wrap, menu, fields, recs, display) {
  wrap.innerHTML = "";
  if (!recs.length) { wrap.appendChild(el("div", { class: "empty" }, "لا توجد سجلات")); return; }
  const groupField = fields.state ? "state" : (fields.user_type ? "user_type" : null);
  const groups = {};
  if (groupField) (fields[groupField].selection || []).forEach(([v, l]) => groups[v] = { label: l, recs: [] });
  groups.__none = { label: "أخرى", recs: [] };
  recs.forEach(r => {
    const key = groupField ? (r[groupField] || "__none") : "__none";
    if (!groups[key]) groups[key] = { label: key, recs: [] };
    groups[key].recs.push(r);
  });
  const cols = listColumns(menu.model, fields).filter(c => c !== groupField).slice(0, 3);
  const board = el("div", { style: "display:flex;gap:14px;overflow-x:auto;padding-bottom:8px" });
  Object.values(groups).forEach(g => {
    const col = el("div", { style: "min-width:240px;flex:1;background:var(--bg-soft);border:1px solid var(--border);border-radius:12px;padding:10px" }, [
      el("div", { style: "font-weight:700;margin-bottom:8px;color:var(--primary-dark)" }, g.label + " (" + g.recs.length + ")"),
    ]);
    g.recs.forEach(r => {
      const card = el("div", { onclick: () => openForm(menu.model, r.id, menu),
        style: "background:var(--card);border:1px solid var(--border);border-radius:9px;padding:10px;margin-bottom:8px;cursor:pointer;box-shadow:var(--shadow)" });
      cols.forEach(c => card.appendChild(el("div", { style: "font-size:12.5px;margin-bottom:3px" }, [
        el("span", { style: "color:var(--muted)" }, (fields[c].string || c) + ": "),
        cellText(r, c, fields, display),
      ])));
      col.appendChild(card);
    });
    board.appendChild(col);
  });
  wrap.appendChild(board);
}

function renderCalendar(wrap, menu, fields, recs, display) {
  wrap.innerHTML = "";
  const dateField = fields.date_order ? "date_order" : (fields.date ? "date" : null);
  if (!dateField) { wrap.appendChild(el("div", { class: "empty" }, "لا يوجد حقل تاريخ")); return; }
  const today = new Date();
  const year = today.getFullYear(), month = today.getMonth();
  const first = new Date(year, month, 1).getDay();
  const days = new Date(year, month + 1, 0).getDate();
  const byDay = {};
  recs.forEach(r => {
    const d = (r[dateField] || "").slice(0, 10);
    if (d) (byDay[d] = byDay[d] || []).push(r);
  });
  const grid = el("div", { style: "display:grid;grid-template-columns:repeat(7,1fr);gap:6px" });
  ["أحد","اثن","ثلا","أرب","خمي","جم","سبت"].forEach(d => grid.appendChild(el("div", { style: "text-align:center;font-weight:700;color:var(--muted);font-size:12px;padding:6px" }, d)));
  for (let i = 0; i < first; i++) grid.appendChild(el("div"));
  for (let dd = 1; dd <= days; dd++) {
    const key = year + "-" + String(month + 1).padStart(2,"0") + "-" + String(dd).padStart(2,"0");
    const cell = el("div", { style: "border:1px solid var(--border);border-radius:8px;padding:6px;min-height:70px;background:" + (dd === today.getDate() ? "var(--primary-soft)" : "var(--card)") }, [
      el("div", { style: "font-weight:700;font-size:12px;margin-bottom:4px" }, dd),
    ]);
    (byDay[key] || []).slice(0, 3).forEach(r => {
      cell.appendChild(el("div", { onclick: () => openForm(menu.model, r.id, menu),
        style: "background:var(--primary-soft);color:var(--primary-dark);border-radius:5px;padding:2px 5px;font-size:11px;margin-bottom:2px;cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" },
        (r.name || display[r.id] || "#" + r.id)));
    });
    grid.appendChild(cell);
  }
  wrap.appendChild(el("div", { style: "font-size:15px;font-weight:700;color:var(--primary-dark);margin-bottom:10px" }, (month + 1) + "/" + year));
  wrap.appendChild(grid);
}

function renderPivot(wrap, menu, fields, recs, display) {
  wrap.innerHTML = "";
  if (!recs.length) { wrap.appendChild(el("div", { class: "empty" }, "لا توجد سجلات")); return; }
  const rowField = fields.state ? "state" : (fields.partner_id ? "partner_id" : (fields.user_type ? "user_type" : null));
  const valField = fields.amount_total ? "amount_total" : (fields.quantity ? "quantity" : (fields.qty ? "qty" : null));
  if (!rowField || !valField) { renderTable(wrap, menu, fields, recs, display); return; }
  const agg = {};
  recs.forEach(r => {
    const key = rowField === "partner_id" ? cellText(r, "partner_id", fields, display) : (r[rowField] || "—");
    agg[key] = (agg[key] || 0) + (r[valField] || 0);
  });
  const table = el("table", { class: "data" });
  table.appendChild(el("thead", {}, el("tr", {}, [
    el("th", {}, fields[rowField].string || rowField),
    el("th", {}, (fields[valField].string || valField) + " (إجمالي)"),
  ])));
  const tbody = el("tbody");
  Object.entries(agg).sort((a, b) => b[1] - a[1]).forEach(([k, v]) =>
    tbody.appendChild(el("tr", {}, [el("td", {}, k), el("td", {}, Number(v).toFixed(2))])));
  table.appendChild(tbody);
  wrap.appendChild(el("div", { class: "table-scroll" }, table));
}

function cellText(rec, c, fields, display) {
  const f = fields[c];
  let v = rec[c];
  if (f.type === "many2one") return rec[c + "_display"] || (v ? "#" + v : "");
  if (f.type === "selection") {
    const s = (f.selection || []).find(x => x[0] === v);
    return s ? s[1] : v;
  }
  if (f.type === "boolean") return v ? "✔" : "✘";
  if (f.type === "float") return v != null ? Number(v).toFixed(2) : "";
  if (c === "state" && v) return `<span class="badge ${v}">${stateLabel(v)}</span>`;
  if (c === "menu_access" && v) {
    if (v === "all") return "كل الصلاحيات";
    return String(v).split(",").map(x => {
      const a = (typeof APPS !== "undefined") ? APPS.find(ap => ap.id === x.trim()) : null;
      return a ? a.title : x.trim();
    }).join("، ");
  }
  return v == null ? "" : String(v);
}

function stateLabel(s) {
  const map = { draft:"مسودة", sent:"مُرسل", sale:"مؤكد", done:"مكتمل", cancel:"ملغى",
    purchase:"أمر شراء", posted:"مُرحّل", paid:"مدفوع", opened:"مفتوح", open:"مفتوح", closed:"مغلق",
    ready:"جاهز", waiting:"انتظار", confirmed:"مؤكد", confirm:"تأكيد", validate:"اعتماد", refuse:"رفض",
    in_progress:"قيد التنفيذ", pending:"انتظار", to_invoice:"بانتظار الفاتورة", invoiced:"تمت فوترته",
    partial:"جزئي", authorized:"مصرح", failed:"فشل", passed:"ناجح", won:"فائز", lost:"خاسر",
    expired:"منتهي", overdue:"متأخر", active:"نشط", inactive:"غير نشط", new:"جديد" };
  return map[s] || s;
}
async function openRecord(model, id) {
  // Find the menu for this model to get proper context
  let targetMenu = null;
  for (const app of APPS) {
    for (const m of app.menus || []) {
      if (m.model === model) { targetMenu = m; break; }
    }
    if (targetMenu) break;
  }
  if (targetMenu) {
    openList(targetMenu);
    // Wait a bit for list to load, then open form
    setTimeout(() => openForm(model, id, targetMenu), 100);
  } else {
    // Fallback: direct open form
    openForm(model, id, null);
  }
}

/* ---------- Form ---------- */
let editingId = null, editingModel = null, editingMenu = null, editingFields = {};

const STATE_LABELS = { draft: "مسودة", waiting: "انتظار", pending: "انتظار", ready: "جاهز", confirmed: "مؤكد", confirm: "تأكيد", validate: "اعتماد", refuse: "رفض", done: "مكتمل", cancel: "ملغي", open: "مفتوح", opened: "مفتوح", closed: "مغلق", paid: "مدفوع", posted: "مرحل", sale: "مؤكد", purchase: "أمر شراء", sent: "مُرسل", in_progress: "قيد التنفيذ", to_invoice: "بانتظار الفاتورة", invoiced: "تمت فوترته", partial: "جزئي", authorized: "مصرح", failed: "فشل", passed: "ناجح", won: "فائز", lost: "خاسر", expired: "منتهي", overdue: "متأخر", active: "نشط", inactive: "غير نشط", new: "جديد" };

async function openForm(model, id, menu) {
  navPush({ v: "form", model, id: id || 0, menu: menu || null });
  editingModel = model; editingId = id; editingMenu = menu;
  editingFields = modelsCache[model] || await rpc(model, "fields_get");
  const root = document.getElementById("modal-root");
  root.innerHTML = "";

  const modal = el("div", { class: "modal" });
  let rec = {};
  if (id) {
    try {
      const rows = await rpc(model, "read", [id]);
      if (!rows || !rows.length) throw new Error("السجل غير موجود");
      rec = rows[0];
    } catch (e) {
      root.appendChild(el("div", { style: "padding:24px;color:#c00;background:#fee;border:1px solid #fcc;border-radius:8px" },
        "تعذر فتح السجل: " + (e.message || String(e))));
      return;
    }
  } else {
    rec = Object.assign({}, (menu && menu.defaults) || {});
  }
  currentPickingType = rec.picking_type || (menu && menu.defaults && menu.defaults.picking_type) || null;
  const title = (id ? "تعديل: " : "إنشاء: ") + (menu ? menu.title : model);
  const head = el("div", { class: "modal-head" }, [
    el("h3", {}, title),
    (id && rec && rec.state ? el("span", { class: "status-badge st-" + rec.state }, STATE_LABELS[rec.state] || rec.state) : null),
    el("div", { class: "close", onclick: closeModal }, "×"),
  ]);
  
  // Tab navigation
  const tabs = el("div", { style: "display:flex;gap:4px;border-bottom:1px solid var(--border);padding-bottom:4px;margin-bottom:12px" });
  const tabForm = el("button", { class: "tab-btn active", style: "border:none;background:transparent;padding:8px 16px;border-radius:6px 6px 0 0;font-weight:600;cursor:pointer" }, "📝 النموذج");
  const tabChatter = el("button", { class: "tab-btn", style: "border:none;background:transparent;padding:8px 16px;border-radius:6px 6px 0 0;font-weight:600;cursor:pointer;color:var(--muted)" }, "💬 المناقشات");
  const tabActivities = el("button", { class: "tab-btn", style: "border:none;background:transparent;padding:8px 16px;border-radius:6px 6px 0 0;font-weight:600;cursor:pointer;color:var(--muted)" }, "✅ الأنشطة");
  tabs.appendChild(tabForm);
  tabs.appendChild(tabChatter);
  tabs.appendChild(tabActivities);
  
  const body = el("div", { class: "modal-body" });
  
  // Form tab content
  const formWrap = el("div", { id: "tab-form" });
  if (id && SCAN_LINE_MODELS[model]) {
    const scanInput = el("input", { type: "text", class: "scan-input", placeholder: "📷 امسح باركود منتج لإضافته كسطر…", autocomplete: "off" });
    const scanBtn = el("button", { class: "btn primary", onclick: async () => {
      const code = scanInput.value.trim();
      if (!code) return;
      scanBtn.disabled = true;
      try {
        const p = await addScannedLine(model, id, rec, code);
        if (p) {
          toast("تمت إضافة: " + p.name + " ✔");
          closeModal();
          openForm(model, id, menu);
        } else {
          scanInput.value = "";
          scanInput.focus();
        }
      } catch (e) { toast(e.message, true); }
      scanBtn.disabled = false;
    } }, "➕ إضافة بالباركود");
    scanInput.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); scanBtn.click(); } };
    formWrap.appendChild(el("div", { class: "scan-bar" }, [scanInput, scanBtn]));
  }
  const formEl = buildForm(model, rec, menu);
  formWrap.appendChild(formEl);
  body.appendChild(formWrap);
  
  // Chatter tab content
  const chatterWrap = el("div", { id: "tab-chatter", style: "display:none" });
  const chatList = el("div", { style: "max-height:300px;overflow-y:auto;margin-bottom:12px" });
  chatterWrap.appendChild(el("div", { style: "font-weight:700;color:var(--primary-dark);margin-bottom:8px" }, "المناقشات"));
  chatterWrap.appendChild(chatList);
  const chatInput = el("textarea", { placeholder: "أضف تعليقًا...", style: "width:100%;min-height:60px;margin-bottom:8px" });
  const chatBtn = el("button", { class: "btn primary sm" }, "إرسال");
  chatterWrap.appendChild(chatInput);
  chatterWrap.appendChild(chatBtn);
  body.appendChild(chatterWrap);
  
  // Activities tab content
  const activitiesWrap = el("div", { id: "tab-activities", style: "display:none" });
  const actList = el("div", { style: "max-height:300px;overflow-y:auto;margin-bottom:12px" });
  activitiesWrap.appendChild(el("div", { style: "display:flex;justify-content:space-between;align-items:center;margin-bottom:8px" }, [
    el("div", { style: "font-weight:700;color:var(--primary-dark)" }, "الأنشطة"),
    el("button", { class: "btn sm", onclick: () => openActivityDialog(model, id) }, "+ نشاط جديد")
  ]));
  activitiesWrap.appendChild(actList);
  body.appendChild(activitiesWrap);
  
  // Tab switching
  function switchTab(tab) {
    ["tab-form", "tab-chatter", "tab-activities"].forEach(t => {
      document.getElementById(t).style.display = t === tab ? "block" : "none";
    });
    [tabForm, tabChatter, tabActivities].forEach(btn => {
      btn.classList.toggle("active", btn === (tab === "tab-form" ? tabForm : tab === "tab-chatter" ? tabChatter : tabActivities));
      btn.style.color = btn.classList.contains("active") ? "var(--text)" : "var(--muted)";
      btn.style.background = btn.classList.contains("active") ? "var(--primary-soft)" : "transparent";
    });
  }
  tabForm.onclick = () => switchTab("tab-form");
  tabChatter.onclick = () => { switchTab("tab-chatter"); if (id) loadChat(); };
  tabActivities.onclick = () => { switchTab("tab-activities"); if (id) loadActivities(); };
  
  const foot = el("div", { class: "modal-foot" });
  if (id) foot.appendChild(el("button", { class: "btn danger", onclick: () => doUnlink(id, menu) }, "حذف"));
  foot.appendChild(el("button", { class: "btn", onclick: closeModal }, "إغلاق"));
  if (hasMethod(model, "action_confirm")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_confirm", menu) }, "تأكيد"));
  if (hasMethod(model, "action_reserve")) foot.appendChild(el("button", { class: "btn", onclick: () => callAction("action_reserve", menu) }, "حجز")); 
  if (hasMethod(model, "action_start")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_start", menu) }, "بدء الجرد"));
  if (hasMethod(model, "action_validate")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_validate", menu) }, "اعتماد الجرد"));
  if (hasMethod(model, "action_create_receipt")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_create_receipt", menu) }, "إنشاء إذن استلام"));
  if (hasMethod(model, "action_create_invoice")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_create_invoice", menu) }, "إنشاء فاتورة"));
  if (hasMethod(model, "action_create_delivery")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_create_delivery", menu) }, "إنشاء شحن"));
  if (hasMethod(model, "action_create_transport_trip")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_create_transport_trip", menu) }, "🚛 إنشاء رحلة نقل للفرع"));
  if (hasMethod(model, "action_register_payment")) foot.appendChild(el("button", { class: "btn", onclick: () => callAction("action_register_payment", menu) }, "تسجيل دفعة"));
  if (hasMethod(model, "action_create_credit_note")) foot.appendChild(el("button", { class: "btn danger", onclick: () => callAction("action_create_credit_note", menu) }, "إشعار دائن"));
  if (hasMethod(model, "action_reverse")) foot.appendChild(el("button", { class: "btn", onclick: () => callAction("action_reverse", menu) }, "قيد عكسي"));
  if (hasMethod(model, "action_zatca_submit")) foot.appendChild(el("button", { class: "btn", onclick: () => callAction("action_zatca_submit", menu) }, "ZATCA QR"));
  if (hasMethod(model, "action_refund")) foot.appendChild(el("button", { class: "btn danger", onclick: () => callAction("action_refund", menu) }, "مرتجع"));
  if (hasMethod(model, "action_close")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_close", menu) }, "إغلاق الجلسة"));
  if (hasMethod(model, "update_stats")) foot.appendChild(el("button", { class: "btn", onclick: () => callAction("update_stats", menu) }, "تحديث الرصيد"));
  if (hasMethod(model, "evaluate")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("evaluate", menu) }, "تقييم الفحص"));
  if (hasMethod(model, "action_open")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_open", menu) }, "فتح"));
  if (hasMethod(model, "recompute_cost")) foot.appendChild(el("button", { class: "btn", onclick: () => callAction("recompute_cost", menu) }, "تسعير BOM"));
  if (hasMethod(model, "action_create_issue")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_create_issue", menu) }, "صرف للإنتاج"));
  if (hasMethod(model, "action_won")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_won", menu) }, "مكسب"));
  if (hasMethod(model, "action_lost")) foot.appendChild(el("button", { class: "btn danger", onclick: () => callAction("action_lost", menu) }, "خسارة"));
  if (hasMethod(model, "run")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("run", menu) }, "▶ تشغيل"));
  if (hasMethod(model, "action_open")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_open", menu) }, "فتح"));
  if (hasMethod(model, "action_close")) foot.appendChild(el("button", { class: "btn", onclick: () => callAction("action_close", menu) }, "إغلاق"));
  if (hasMethod(model, "action_send") && model !== "stock.requisition") foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_send", menu) }, "إرسال"));
  if (hasMethod(model, "action_authorize")) foot.appendChild(el("button", { class: "btn", onclick: () => callAction("action_authorize", menu) }, "تفويض"));
  if (hasMethod(model, "action_capture")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_capture", menu) }, "تحصيل"));
  if (hasMethod(model, "action_ship")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_ship", menu) }, "شحن"));
  if (hasMethod(model, "action_deliver")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_deliver", menu) }, "تسليم"));
  if (hasMethod(model, "action_post_cost")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_post_cost", menu) }, "ترحيل التكلفة"));
  if (hasMethod(model, "action_create_bill")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_create_bill", menu) }, "إنشاء فاتورة"));
  if (hasMethod(model, "action_done") && model !== "stock.requisition") foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_done", menu) }, "إنهاء"));
  if (hasMethod(model, "action_pay")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_pay", menu) }, "دفع"));
  if (hasMethod(model, "action_order")) foot.appendChild(el("button", { class: "btn ok", onclick: async () => {
    try {
      const po = await rpc("stock.reordering.rule", "action_order", [id]);
      if (po) { toast("تم إنشاء طلب شراء مسودة ✔"); closeModal(); }
      else toast("لا توجد كمية مطلوبة — الرصيد فوق الحد الأدنى");
    } catch (e) { toast(e.message, true); }
  } }, "🛒 إنشاء طلب شراء"));
  if (hasMethod(model, "action_generate")) foot.appendChild(el("button", { class: "btn ok", onclick: async () => {
    try {
      const n = await rpc("stock.requisition", "action_generate", [id]);
      toast("تم توليد " + n + " سطر من النواقص ✔");
      closeModal(); openForm(model, id, menu);
    } catch (e) { toast(e.message, true); }
  } }, "📥 توليد من النواقص"));
  if (hasMethod(model, "action_send")) foot.appendChild(el("button", { class: "btn primary", onclick: async () => {
    try {
      await rpc("stock.requisition", "action_send", [id]);
      toast("تم إرسال الطلب للمخزن ✔");
      closeModal(); openForm(model, id, menu);
    } catch (e) { toast(e.message, true); }
  } }, "📤 إرسال للمخزن"));
  if (hasMethod(model, "action_fulfill")) foot.appendChild(el("button", { class: "btn ok", onclick: async () => {
    try {
      await rpc("stock.requisition", "action_fulfill", [id]);
      toast("تم تجهيز إذن النقل للفرع ✔");
      closeModal(); openForm(model, id, menu);
    } catch (e) { toast(e.message, true); }
  } }, "🚚 تجهيز النقل للفرع"));
  if (hasMethod(model, "action_create_production")) foot.appendChild(el("button", { class: "btn ok", onclick: async () => {
    try {
      const ids = await rpc("stock.requisition", "action_create_production", [id]);
      toast("تم إنشاء " + (ids ? ids.length : 0) + " أمر إنتاج ✔");
      closeModal(); openForm(model, id, menu);
    } catch (e) { toast(e.message, true); }
  } }, "🏭 إنشاء أمر الإنتاج"));
  if (hasMethod(model, "action_create_delivery")) foot.appendChild(el("button", { class: "btn ok", onclick: async () => {
    try {
      const pk = await rpc("stock.requisition", "action_create_delivery", [id]);
      toast("تم إنشاء إذن النقل #" + pk + " للفرع — اعتمده من المخزون ✔");
      closeModal(); openForm(model, id, menu);
    } catch (e) { toast(e.message, true); }
  } }, "🚚 إنشاء نقل للفرع"));
  if (hasMethod(model, "action_cancel")) foot.appendChild(el("button", { class: "btn danger", onclick: async () => {
    try {
      await rpc("stock.requisition", "action_cancel", [id]);
      toast("تم إلغاء الطلب");
      closeModal(); openForm(model, id, menu);
    } catch (e) { toast(e.message, true); }
  } }, "إلغاء الطلب"));
  if (hasMethod(model, "action_setup_branch")) foot.appendChild(el("button", { class: "btn ok", onclick: async () => {
    try {
      const r = await rpc("res.branch", "action_setup_branch", [id]);
      toast((r.created_warehouse || r.created_location) ? "تم تجهيز مستودع وموقع الفرع ✔" : "مستودع الفرع وموقعه جاهزان مسبقاً");
    } catch (e) { toast(e.message, true); }
  } }, "🏭 تجهيز مستودع وموقع الفرع"));
  if (hasMethod(model, "action_generate_barcode")) foot.appendChild(el("button", { class: "btn ok", onclick: async () => {
    try {
      const code = await rpc(model, "action_generate_barcode", [id]);
      toast("باركود: " + code + " ✔");
      closeModal(); openForm(model, id, menu);
    } catch (e) { toast(e.message, true); }
  } }, "🏷 توليد باركود"));
  if (model === "product.product" && id) foot.appendChild(el("button", { class: "btn", onclick: () => printBarcodeLabel("product.product", id) }, "🖨 ملصق باركود المنتج"));
  if (model === "stock.lot" && id) foot.appendChild(el("button", { class: "btn", onclick: () => printBarcodeLabel("stock.lot", id) }, "🖨 ملصق باركود الدفعة"));
  if (model === "mrp.production" && id && asIdVal(rec.lot_id)) foot.appendChild(el("button", { class: "btn", onclick: () => printBarcodeLabel("stock.lot", asIdVal(rec.lot_id)) }, "🖨 ملصق دفعة المنتج"));
  if (hasMethod(model, "action_preview")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_preview", menu) }, "👁 معاينة القالب"));
  if (model === "res.users" && editingId) foot.appendChild(el("button", { class: "btn", onclick: async () => {
    const p = prompt("كلمة المرور الجديدة:");
    if (p) { try { await rpc("res.users", "set_password", [editingId, p]); toast("تم تعيين كلمة المرور"); } catch (e) { toast(e.message, true); } }
  } }, "🔑 تعيين كلمة مرور"));
  if (model === "account.bank.statement" && id) {
    foot.appendChild(el("button", { class: "btn", onclick: () => {
      const txt = prompt("الصق نص MT940:");
      if (txt) rpc("account.bank.statement", "action_parse_mt940", [id, txt]).then(() => toast("تم الاستيراد")).catch(e => toast(e.message || String(e), true));
    } }, "استيراد"));
  }
  if (model && id) {
    foot.appendChild(el("button", { class: "btn", onclick: () => previewPdf(model, id) }, "👁 معاينة PDF"));
  }
  if (model === "account.move" && id) {
    foot.appendChild(el("button", { class: "btn", onclick: () => {
      rpc("account.move", "action_export_csv", []).then(c => downloadBase64("invoices.csv", btoa(unescape(encodeURIComponent(c))), "text/csv")).catch(e => toast(e.message || String(e), true));
    } }, "CSV"));
  }
  if (model === "contract.recurring") {
    foot.appendChild(el("button", { class: "btn", onclick: () => {
      rpc("contract.recurring", "action_run_due", []).then(n => toast("فواتير مستحقة: " + n)).catch(e => toast(e.message || String(e), true));
    } }, "توليد المستحقة"));
  }
  if (model === "account.move" && id) {
    foot.appendChild(el("button", { class: "btn", onclick: () => {
      rpc("account.move", "action_zatca_submit", [id]).then(() => toast("تم توليد واعتماد ZATCA")).catch(e => toast(e.message || String(e), true));
    } }, "ZATCA QR"));
  }
  if (model === "shipping.shipment" && id && rec.tracking) {
    foot.appendChild(el("button", { class: "btn", onclick: () => {
      rpc("shipping.carrier", "read", [rec.carrier_id]).then(rs => {
        const c = rs && rs[0];
        const url = (c && c.tracking_url ? c.tracking_url : "https://www.google.com/search?q=") + rec.tracking;
        window.open(url, "_blank");
      }).catch(e => toast(e.message || String(e), true));
    } }, "🛶 تتبع"));
  }
  if (model === "res.partner" && id) {
    const ph = String(rec.phone || "").replace(/[^0-9]/g, "");
    if (ph) foot.appendChild(el("button", { class: "btn", onclick: async () => {
      const msg = prompt("نص الرسالة:", "مرحباً " + (rec.name || ""));
      if (msg == null) return;
      try { await rpc("mail.mail", "create", [{ partner_id: rec.id, channel: "whatsapp", subject: msg }]); } catch (e) {}
      window.open("https://wa.me/" + ph + "?text=" + encodeURIComponent(msg), "_blank");
    } }, "💬 واتساب"));
    if (rec.email) foot.appendChild(el("button", { class: "btn", onclick: async () => {
      const subj = prompt("الموضوع:", "");
      if (subj == null) return;
      const body = prompt("النص:", "") || "";
      try { await rpc("mail.mail", "create", [{ partner_id: rec.id, channel: "mail", subject: subj, body: body }]); } catch (e) {}
      window.location.href = "mailto:" + rec.email + "?subject=" + encodeURIComponent(subj) + "&body=" + encodeURIComponent(body);
    } }, "✉️ بريد"));
  }
  if (id && PRINTABLE[model]) foot.appendChild(el("button", { class: "btn", onclick: () => printDoc(model, id) }, "🖨 طباعة"));
  
  // QWeb Reports button
  if (id) {
    foot.appendChild(el("button", { class: "btn", onclick: () => openReportDialog(model, id) }, "📄 تقارير"));
  }
  
  foot.appendChild(el("button", { class: "btn primary", onclick: () => doSave(menu) }, "حفظ"));

  modal.appendChild(head);
  modal.appendChild(tabs);
  modal.appendChild(body);
  modal.appendChild(foot);
  const backdrop = el("div", { class: "modal-backdrop", onclick: (e) => { if (e.target.classList.contains("modal-backdrop")) closeModal(); } }, modal);
  root.appendChild(backdrop);
  if (editingId && hasMethod(model, "recompute")) refreshTotals();
  
  // Load chatter
  async function loadChat() {
    chatList.innerHTML = "";
    if (!id) return;
    try {
      const res = await rpc("mail.message", "chatter_fetch", { model, res_id: id });
      (res.messages || []).forEach(m => {
        chatList.appendChild(el("div", { style: "padding:8px 0;border-bottom:1px solid var(--border)" }, [
          el("div", { style: "display:flex;gap:8px;align-items:flex-start" }, [
            el("div", { style: "width:32px;height:32px;border-radius:50%;background:var(--primary-soft);color:var(--primary);display:flex;align-items:center;justify-content:center;font-weight:700;font-size:12px;flex-shrink:0" }, 
              (m.author_name || "ن")[0].toUpperCase()),
            el("div", { style: "flex:1" }, [
              el("div", { style: "display:flex;gap:8px;align-items:center" }, [
                el("span", { style: "font-weight:700;color:var(--primary-dark)" }, m.author_name || "نظام"),
                el("span", { style: "font-size:11px;color:var(--muted)" }, new Date(m.create_date).toLocaleString()),
              ]),
              el("div", { style: "margin-top:4px;white-space:pre-wrap" }, m.body || ""),
            ]),
          ]),
        ]));
      });
    } catch (e) { console.error(e); }
  }
  
  chatBtn.onclick = async () => {
    if (!chatInput.value.trim()) return;
    try {
      await rpc("mail.message", "chatter_post", { model, res_id: id, body: chatInput.value, message_type: "comment" });
      chatInput.value = "";
      loadChat();
    } catch (e) { toast(e.message, true); }
  };
  
  // Load activities
  async function loadActivities() {
    actList.innerHTML = "";
    if (!id) return;
    try {
      const res = await rpc("mail.activity", "activity_fetch", { model, res_id: id });
      (res.activities || []).forEach(a => {
        const isOverdue = a.date_deadline && new Date(a.date_deadline) < new Date() && a.state === "planned";
        const typeIcons = { call: "📞", meeting: "📅", email: "✉️", todo: "📋" };
        const typeLabels = { call: "مكالمة", meeting: "اجتماع", email: "بريد", todo: "مهمة" };
        actList.appendChild(el("div", { style: `padding:10px;border:1px solid ${isOverdue ? "var(--danger)" : "var(--border)"};border-radius:8px;margin-bottom:8px;background:${isOverdue ? "var(--danger-soft)" : "var(--card)"}` }, [
          el("div", { style: "display:flex;gap:10px;align-items:flex-start" }, [
            el("div", { style: "font-size:24px" }, typeIcons[a.activity_type] || "📋"),
            el("div", { style: "flex:1" }, [
              el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap" }, [
                el("span", { style: "font-weight:700" }, a.summary),
                el("span", { style: "font-size:11px;padding:2px 6px;border-radius:4px;background:var(--primary-soft);color:var(--primary)" }, typeLabels[a.activity_type] || a.activity_type),
                el("span", { style: `font-size:11px;padding:2px 6px;border-radius:4px;background:${isOverdue ? "var(--danger-soft)" : "var(--success-soft)"};color:${isOverdue ? "var(--danger)" : "var(--success)"}` }, 
                  a.state === "done" ? "منجز" : (isOverdue ? "متأخر" : "مخطط")),
                el("span", { style: "font-size:11px;color:var(--muted)" }, a.date_deadline ? `📅 ${new Date(a.date_deadline).toLocaleDateString()}` : ""),
                el("span", { style: "font-size:11px;color:var(--muted)" }, a.user_name ? `👤 ${a.user_name}` : ""),
              ]),
              a.note && el("div", { style: "margin-top:6px;font-size:13px;color:var(--muted);white-space:pre-wrap" }, a.note),
              el("div", { style: "margin-top:8px;display:flex;gap:6px" }, [
                a.state !== "done" && el("button", { class: "btn sm ok", onclick: async () => {
                  try { await rpc("mail.activity", "activity_done", { activity_id: a.id }); toast("تم الإنجاز"); loadActivities(); } catch (e) { toast(e.message, true); }
                } }, "✔ إنجاز"),
                el("button", { class: "btn sm", onclick: () => editActivity(a) }, "✏️ تعديل"),
                a.state !== "cancel" && el("button", { class: "btn sm danger", onclick: async () => {
                  if (!confirm("إلغاء هذا النشاط؟")) return;
                  try { await rpc("mail.activity", "write", [[a.id], { state: "cancel" }]); loadActivities(); } catch (e) { toast(e.message, true); }
                } }, "✖ إلغاء"),
              ]),
            ]),
          ]),
        ]));
      });
    } catch (e) { console.error(e); }
  }
  
  function editActivity(a) {
    const summary = prompt("الملخص:", a.summary);
    if (summary === null) return;
    const note = prompt("ملاحظات:", a.note || "");
    if (note === null) return;
    const deadline = prompt("تاريخ الاستحقاق (YYYY-MM-DD):", a.date_deadline);
    if (deadline === null) return;
    rpc("mail.activity", "write", [[a.id], { summary, note, date_deadline: deadline }]).then(() => {
      toast("تم التحديث"); loadActivities();
    }).catch(e => toast(e.message, true));
  }
  
  function openActivityDialog(model, res_id) {
    const dlg = el("div", { class: "modal-overlay" });
    const box = el("div", { class: "modal-box", style: "max-width:500px" });
    dlg.appendChild(box);
    box.appendChild(el("h3", {}, "نشاط جديد"));
    const form = el("div", { style: "display:flex;flex-direction:column;gap:12px;margin-top:16px" });
    form.appendChild(el("label", {}, [el("span", {}, "النوع"), el("select", { id: "act-type", style: "width:100%;margin-top:4px;padding:8px;border-radius:6px;border:1px solid var(--border)" }, [
      el("option", { value: "todo" }, "📋 مهمة"),
      el("option", { value: "call" }, "📞 مكالمة"),
      el("option", { value: "meeting" }, "📅 اجتماع"),
      el("option", { value: "email" }, "✉️ بريد"),
    ])]));
    form.appendChild(el("label", {}, [el("span", {}, "الملخص"), el("input", { id: "act-summary", type: "text", placeholder: "مثال: متابعة العرض", style: "width:100%;margin-top:4px;padding:8px;border-radius:6px;border:1px solid var(--border)" })]));
    form.appendChild(el("label", {}, [el("span", {}, "ملاحظات"), el("textarea", { id: "act-note", rows: 3, style: "width:100%;margin-top:4px;padding:8px;border-radius:6px;border:1px solid var(--border)" })]));
    form.appendChild(el("label", {}, [el("span", {}, "المسؤول"), el("select", { id: "act-user", style: "width:100%;margin-top:4px;padding:8px;border-radius:6px;border:1px solid var(--border)" })]));
    form.appendChild(el("label", {}, [el("span", {}, "تاريخ الاستحقاق"), el("input", { id: "act-deadline", type: "date", style: "width:100%;margin-top:4px;padding:8px;border-radius:6px;border:1px solid var(--border)" })]));
    const actions = el("div", { style: "display:flex;gap:8px;justify-content:flex-end;margin-top:8px" });
    actions.appendChild(el("button", { class: "btn", onclick: () => dlg.remove() }, "إلغاء"));
    actions.appendChild(el("button", { class: "btn primary", onclick: async () => {
      const type = document.getElementById("act-type").value;
      const summary = document.getElementById("act-summary").value.trim();
      const note = document.getElementById("act-note").value;
      const user_id = parseInt(document.getElementById("act-user").value);
      const deadline = document.getElementById("act-deadline").value;
      if (!summary) { toast("الملخص مطلوب", true); return; }
      try {
        await rpc("mail.activity", "activity_create", { model, res_id, activity_type: type, summary, note, date_deadline: deadline, user_id });
        toast("تم إنشاء النشاط ✔");
        dlg.remove();
        loadActivities();
      } catch (e) { toast(e.message, true); }
    }}, "إنشاء"));
    form.appendChild(actions);
    box.appendChild(form);
    document.getElementById("modal-root").appendChild(dlg);
    
    // Load users for assignee dropdown
    rpc("res.users", "search_read", [[["active", "=", true]], ["id", "name"]]).then(users => {
      const sel = document.getElementById("act-user");
      users.forEach(u => sel.appendChild(el("option", { value: u.id }, u.name)));
      // Default to current user
      sel.value = session?.user_id || "";
    });
    
    // Default deadline to tomorrow
    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    document.getElementById("act-deadline").value = tomorrow.toISOString().split("T")[0];
    
    document.getElementById("act-summary").focus();
  }
}

const RELATIONAL = ["many2one","one2many","many2many"];
const O2M_MODELS = { "sale.order":"sale.order.line", "purchase.order":"purchase.order.line", "purchase.pricelist":"purchase.pricelist.line", "product.pricelist":"product.pricelist.item", "account.bank.statement":"account.bank.statement.line", "pos.order":"pos.order.line", "stock.picking":"stock.move", "stock.inventory":"stock.inventory.line", "mrp.production":"mrp.production.line", "mrp.bom":"mrp.bom.line", "stock.requisition":"stock.requisition.line" };
const O2M_INVERSE = { "sale.order.line":"order_id", "purchase.order.line":"order_id", "purchase.pricelist.line":"pricelist_id", "product.pricelist.item":"pricelist_id", "account.bank.statement.line":"statement_id", "pos.order.line":"order_id", "stock.move":"picking_id", "stock.inventory.line":"inventory_id", "mrp.production.line":"production_id", "mrp.bom.line":"bom_id", "stock.requisition.line":"requisition_id" };

function buildForm(model, rec, menu) {
  const grid = el("div", { class: "form-grid" });
  const skip = new Set(["id","active","company_id","currency_id","invoice_id","line_ids","lines","move_ids"]);
  Object.entries(editingFields).forEach(([fname, f]) => {
    if (skip.has(fname)) return;
    if (f.type === "one2many") return;
    grid.appendChild(renderField(model, fname, f, rec));
  });
  // one2many lines editor
  const o2mName = O2M_MODELS[model];
  if (o2mName) grid.appendChild(renderLinesEditor(model, rec));
  if (editingFields.note) grid.appendChild(renderField(model, "note", editingFields.note, rec));
  return grid;
}

const MODEL_AR = {
  "res.users": "المستخدمون", "res.groups": "المجموعات والصلاحيات",
  "res.branch": "الفروع", "res.company": "الشركات", "res.currency": "العملات",
  "res.country": "الدول", "res.partner": "جهات الاتصال",
  "res.partner.category": "تصنيفات جهات الاتصال",
  "product.product": "المنتجات", "product.template": "قوالب المنتجات",
  "product.category": "تصنيفات المنتجات", "product.uom": "وحدات القياس",
  "product.pricelist": "قوائم الأسعار", "product.pricelist.item": "بنود قوائم الأسعار",
  "sale.order": "أوامر البيع", "sale.order.line": "بنود أمر البيع",
  "purchase.order": "أوامر الشراء", "purchase.order.line": "بنود أمر الشراء",
  "purchase.pricelist": "قوائم أسعار الموردين", "purchase.pricelist.line": "بنود أسعار المورد",
  "stock.picking": "أذونات النقل", "stock.move": "حركات المخزون",
  "stock.inventory": "الجرد", "stock.inventory.line": "بنود الجرد",
  "stock.reordering.rule": "قواعد إعادة الطلب", "stock.requisition": "طلبات النواقص", "stock.scrap": "الهدر",
  "stock.putaway.rule": "قواعد الإيداع",
  "mrp.production": "أوامر الإنتاج", "mrp.production.line": "بنود أمر الإنتاج",
  "mrp.workorder": "أوامر التشغيل", "mrp.workcenter": "مراكز العمل",
  "mrp.bom": "قوائم المواد", "mrp.bom.line": "بنود قائمة المواد",
  "mrp.timesheet": "سجل ساعات العمل", "cost.analysis": "تحليل التكلفة",
  "account.move": "القيود المحاسبية", "account.move.line": "بنود القيد",
  "account.payment": "الدفعات", "account.invoice": "الفواتير",
  "account.bank.statement": "كشف البنك", "account.bank.statement.line": "بنود كشف البنك",
  "pos.order": "طلبات نقاط البيع", "pos.order.line": "بنود نقاط البيع",
  "hr.employee": "الموظفون", "hr.department": "الأقسام",
  "chat.message": "الرسائل", "audit.log": "سجل العمليات",
  "ir.attachment": "المرفقات", "ir.model": "النماذج",
};

function renderField(model, fname, f, rec) {
  const full = (f.type === "text") ? " full" : "";
  const wrap = el("div", { class: "field" + full });
  wrap.appendChild(el("label", {}, [f.string + (f.required ? ' <span class="req">*</span>' : "")]));
  let input;
  const val = rec[fname];
  if (model === "res.groups" && fname === "model_access") {
    let cur = {};
    try { cur = JSON.parse(val || "{}"); } catch (e) { cur = {}; }
    const table = el("div", { class: "rights-table" });
    const search = el("input", { type: "text", class: "perm-search", placeholder: "🔍 ابحث عن نموذج… (مثال: فواتير، مخزون)" });
    search.oninput = () => {
      const q = search.value.trim();
      table.querySelectorAll(".rights-row[data-model]").forEach(r => {
        const name = r.querySelector(".rights-model");
        r.style.display = (!q || (name && name.textContent.includes(q)) || r.dataset.model.includes(q)) ? "" : "none";
      });
    };
    const head = el("div", { class: "rights-row rights-head" }, [
      el("div", {}, "النموذج"),
      el("div", {}, "قراءة"), el("div", {}, "كتابة"),
      el("div", {}, "إنشاء"), el("div", {}, "حذف"),
      el("div", {}, "من لديه التعديل"),
    ]);
    table.appendChild(head);
    const hidden = el("input", { type: "hidden" });
    hidden.dataset.field = fname;
    hidden.dataset.type = "text";
    const sync = () => {
      const out = {};
      table.querySelectorAll("input[data-model]").forEach(cb => {
        const m = cb.dataset.model, a = cb.dataset.act;
        if (cb.checked) { out[m] = out[m] || {}; out[m][a] = true; }
      });
      hidden.value = JSON.stringify(out);
    };
    Object.keys(modelsCache).sort().forEach(m => {
      const row = el("div", { class: "rights-row" }, [el("div", { class: "rights-model" }, DESCR[m] || MODEL_AR[m] || m)]);
      row.dataset.model = m;
      [["read", "قراءة"], ["write", "كتابة"], ["create", "إنشاء"], ["unlink", "حذف"]].forEach(([a, actLabel]) => {
        const cb = el("input", { type: "checkbox" });
        cb.dataset.model = m; cb.dataset.act = a;
        cb.checked = !!(cur[m] && cur[m][a]);
        cb.onchange = sync;
        row.appendChild(el("div", { class: "rights-cell" }, [cb, el("span", { class: "rights-act" }, actLabel)]));
      });
      row.appendChild(el("div", { class: "rights-cell rights-groups" }, [el("span", { class: "rights-act" }, "من لديه التعديل"), "—"]));
      table.appendChild(row);
    });
    sync();
    rpc("res.groups", "search", [[]]).then(ids =>
      rpc("res.groups", "read", [ids], { fields: ["id", "name", "model_access"] })).then(gs => {
      table.querySelectorAll(".rights-row[data-model]").forEach(row => {
        const m = row.dataset.model;
        const cell = row.querySelector(".rights-groups");
        if (!cell) return;
        cell.innerHTML = "";
        cell.appendChild(el("span", { class: "rights-act" }, "من لديه التعديل"));
        const sel = el("select", { class: "rights-select" });
        sel.appendChild(el("option", { value: "" }, "—"));
        (gs || []).forEach(g => {
          let can = false;
          try {
            const d = JSON.parse(g.model_access || "{}");
            can = !!(d[m] && (d[m].write || d[m].create || d[m].unlink));
          } catch (e) {}
          const o = el("option", { value: g.id }, g.name + (can ? " ✓" : ""));
          sel.appendChild(o);
        });
        sel.onchange = () => {
          const gid = sel.value;
          if (!gid) return;
          const g = (gs || []).find(x => String(x.id) === String(gid));
          let d = {};
          try { d = JSON.parse(g.model_access || "{}"); } catch (e) { d = {}; }
          d[m] = d[m] || {};
          d[m].write = true; d[m].create = true; d[m].unlink = true;
          rpc("res.groups", "write", [parseInt(gid, 10), { model_access: JSON.stringify(d) }])
            .then(() => { toast("تم منح الصلاحية لـ " + g.name); sel.value = ""; })
            .catch(e => toast(e.message, true));
        };
        cell.appendChild(sel);
      });
    }).catch(() => {});
    wrap.appendChild(search);
    wrap.appendChild(el("div", { class: "table-scroll" }, table));
    wrap.appendChild(hidden);
    return wrap;
  }
  if (model === "res.groups" && fname === "menu_access") {
    const cur = String(val || "");
    let all = cur === "all";
    const box = el("div", { class: "perm-grid" });
    const hidden = el("input", { type: "hidden" });
    hidden.dataset.field = fname;
    hidden.dataset.type = "text";
    const sync = () => {
      hidden.value = all ? "all" :
        Array.from(box.querySelectorAll("input:checked")).map(c => c.dataset.app).join(",");
    };
    APPS.forEach(a => {
      const cb = el("input", { type: "checkbox" });
      cb.dataset.app = a.id;
      cb.checked = all || cur.split(",").includes(a.id);
      cb.onchange = () => { all = false; sync(); };
      box.appendChild(el("label", { class: "perm-item" }, [cb, a.title]));
    });
    sync();
    const menuSearch = el("input", { type: "text", class: "perm-search", placeholder: "🔍 ابحث في التطبيقات…" });
    menuSearch.oninput = () => {
      const q = menuSearch.value.trim();
      box.querySelectorAll(".perm-item").forEach(it => {
        it.style.display = (!q || it.textContent.includes(q)) ? "" : "none";
      });
    };
    wrap.appendChild(menuSearch);
    wrap.appendChild(box);
    wrap.appendChild(hidden);
    return wrap;
  }
  if (model === "ir.qweb" && fname === "arch") {
    const details = el("details", { style: "border:1px solid var(--border);border-radius:8px;padding:8px" });
    details.appendChild(el("summary", { style: "cursor:pointer;font-weight:600" }, "كود القالب (XML) — اضغط للتحرير"));
    const ta = el("textarea", { rows: 10, style: "width:100%;margin-top:8px;font-family:monospace;font-size:11px;direction:ltr;text-align:left" }, val || "");
    ta.dataset.field = fname;
    ta.dataset.type = "text";
    details.appendChild(ta);
    wrap.appendChild(details);
    return wrap;
  }
  if (f.type === "selection") {
    input = el("select");
    input.appendChild(el("option", { value: "" }, "—"));
    (f.selection || []).forEach(([v, l]) => {
      const o = el("option", { value: v }, l);
      if (String(val) === String(v)) o.selected = true;
      input.appendChild(o);
    });
  } else if (f.type === "boolean") {
    input = el("input", { type: "checkbox" });
    input.checked = !!val;
  } else if (f.type === "text") {
    input = el("textarea", {}, val || "");
  } else if (f.type === "many2one") {
    input = el("select");
    input.appendChild(el("option", { value: "" }, "—"));
    if (f.comodel === "product.product") {
      fillProductOptions(input, val);
    } else {
      rpc(f.comodel, "search", [[]], { limit: 500 }).then(ids => {
        const disp = ids.length ? null : {};
        return rpc(f.comodel, "display_for", [ids]).then(d => {
          ids.forEach(i => {
            const o = el("option", { value: i }, d[i] || ("#" + i));
            if (String(val) === String(i)) o.selected = true;
            input.appendChild(o);
          });
        });
      }).catch(() => {});
    }
  } else if (f.type === "many2many" && model === "res.users" && fname === "groups") {
    const box = el("div", { class: "perm-grid" });
    const sel = el("select", { multiple: true });
    sel.style.display = "none";
    const cur = Array.isArray(val) ? val.map(String) : [];
    const grpSearch = el("input", { type: "text", class: "perm-search", placeholder: "🔍 ابحث في المجموعات…" });
    const applyGrpFilter = () => {
      const q = grpSearch.value.trim();
      box.querySelectorAll(".perm-item").forEach(it => {
        it.style.display = (!q || it.textContent.includes(q)) ? "" : "none";
      });
    };
    grpSearch.oninput = applyGrpFilter;
    rpc("res.groups", "search", [[]]).then(ids =>
      rpc("res.groups", "display_for", [ids]).then(d => {
      ids.forEach(i => {
        const o = el("option", { value: i }, d[i] || ("#" + i));
        if (cur.includes(String(i))) o.selected = true;
        sel.appendChild(o);
        const cb = el("input", { type: "checkbox" });
        cb.checked = cur.includes(String(i));
        cb.onchange = () => { o.selected = cb.checked; };
        box.appendChild(el("label", { class: "perm-item" }, [cb, d[i] || ("#" + i)]));
      });
      applyGrpFilter();
    })).catch(() => {});
    wrap.appendChild(grpSearch);
    wrap.appendChild(box);
    wrap.appendChild(sel);
    return wrap;
  } else if (f.type === "many2many") {
    input = el("select", { multiple: true });
    const cur = Array.isArray(val) ? val.map(String) : [];
    rpc(f.comodel, "search", [[]], { limit: 500 }).then(ids =>
      rpc(f.comodel, "display_for", [ids]).then(d => {
        ids.forEach(i => {
          const o = el("option", { value: i }, d[i] || ("#" + i));
          if (cur.includes(String(i))) o.selected = true;
          input.appendChild(o);
        });
      })).catch(() => {});
  } else {
    const type = (f.type === "float" || f.type === "integer") ? "number" :
                 (f.type === "date" ? "date" : (f.type === "datetime" ? "datetime-local" : "text"));
    input = el("input", { type: (fname === "password" ? "password" : type), value: val != null ? val : "" });
    if (f.type === "float") input.step = "0.01";
  }
  input.dataset.field = fname;
  input.dataset.type = f.type;
  if (f.readonly) { input.disabled = true; wrap.classList.add("readonly"); }
  wrap.appendChild(input);
  return wrap;
}

function lineColumns(o2mName) {
  if (o2mName === "account.bank.statement.line")
    return [["partner_id","الشريك"],["name","البيان"],["date","التاريخ"],["amount","المبلغ"]];
  if (o2mName === "product.pricelist.item")
    return [["product_id","المنتج"],["min_quantity","الحد الأدنى"],["price","السعر"]];
  if (o2mName === "purchase.pricelist.line")
    return [["product_id","المنتج"],["price","السعر"],["min_qty","الحد الأدنى"]];
  if (o2mName === "pos.order.line")
    return [["product_id","المنتج"],["qty","الكمية"],["price_unit","السعر"],["discount","خصم %"],["tax_id","الضريبة"]];
  if (o2mName === "purchase.order.line")
    return [["product_id","المنتج"],["lot_id","الدفعة"],["product_qty","الكمية"],["price_unit","السعر"],["tax_id","الضريبة"],["discount","خصم %"]];
  if (o2mName === "stock.move")
    return [["product_id","المنتج"],["product_lot_id","الدفعة"],["uom_id","الوحدة"],["production_date","تاريخ الإنتاج"],["expiration_date","تاريخ الصلاحية"],["product_uom_qty","الكمية"]];
  if (o2mName === "stock.inventory.line")
    return [["product_id","المنتج"],["product_lot_id","الدفعة"],["theoretical_qty","المتوقع"],["counted_qty","المعدود"]];
  if (o2mName === "mrp.production.line")
    return [["product_id","المنتج"],["quantity","الكمية"],["lot_id","الدفعة"]];
  if (o2mName === "mrp.bom.line")
    return [["product_id","المنتج"],["quantity","الكمية"],["scrap_factor","هدر %"],["lot_id","الدفعة"]];
  if (o2mName === "stock.requisition.line")
    return [["product_id","المنتج"],["qty_needed","الكمية المطلوبة"],["qty_on_hand","المتاح عند الفرع"]];
  return [["product_id","المنتج"],["product_uom_qty","الكمية"],["price_unit","السعر"],["tax_id","الضريبة"],["discount","خصم %"]];
}

function renderLinesEditor(model, rec) {
  const o2mName = O2M_MODELS[model];
  const wrap = el("div", { class: "field full" });
  wrap.appendChild(el("label", { class: "section-title" }, o2mName === "stock.inventory.line" ? "سطور الجرد" : (o2mName === "stock.move" ? "العمليات" : "السطور")));
  const tableWrap = el("div", { class: "lines-wrap" });
  const table = el("table", { class: "lines-table" });
  const cols = lineColumns(o2mName);
  const thead = el("tr");
  cols.forEach(c => thead.appendChild(el("th", {}, c[1])));
  thead.appendChild(el("th", {}, ""));
  table.appendChild(el("thead", {}, thead));
  const tbody = el("tbody");
  table.appendChild(tbody);
  wrap.appendChild(el("div", { class: "table-scroll" }, table));
  wrap.appendChild(el("button", { class: "btn sm", style: "margin-top:8px",
    onclick: () => addLine(tbody, cols, o2mName) }, "+ إضافة سطر"));
  // existing lines
  const inv = O2M_INVERSE[o2mName] || "order_id";
  const lineOwner = editingId || rec.id;
  if (lineOwner) {
    rpc(o2mName, "search", [[[inv,"=",lineOwner]]]).then(ids =>
      Promise.all(ids.map(i => rpc(o2mName, "read", [i])))).then(rows => {
        tbody.innerHTML = "";
        rows.forEach(r => addLine(tbody, cols, o2mName, Array.isArray(r) ? (r[0] || {}) : r));
        refreshTotals();
      }).catch(() => {});
  }
  setTimeout(refreshTotals, 300);
  return wrap;
}

function fillProductOptions(inp, selected, after) {
  rpc("product.product", "search", [[]], { limit: 500 }).then(ids =>
    rpc("product.product", "display_for", [ids])).then(d => {
      Object.entries(d).forEach(([i, name]) => {
        const o = el("option", { value: i }, name);
        if (String(selected) === String(i)) o.selected = true;
        inp.appendChild(o);
      });
      const nw = el("option", { value: "__new__" }, "➕ منتج جديد…");
      inp.appendChild(nw);
    }).catch(() => {});
  inp.onchange = async () => { try {
    if (inp.dataset.lineField === "product_lot_id" && inp.value) {
      const lr = (await rpc("stock.lot", "read", [parseInt(inp.value)]))[0];
      const exp = tr._inputs.expiration_date;
      if (exp && lr) exp.value = lr.expiration_date || "";
    }
    if (inp.value === "__new__") {
      const name = prompt("اسم المنتج الجديد:");
      if (name && name.trim()) {
        const uoms = await rpc("product.uom", "search", [[]], { limit: 1 });
        const nid = await rpc("product.product", "create",
          [{ name: name.trim(), type: "consu", uom_id: uoms[0] || null }]);
        const o = el("option", { value: nid }, name.trim());
        inp.insertBefore(o, inp.lastChild);
        inp.value = String(nid);
      } else { inp.value = ""; }
    }
    if (after) after();
  } catch (e) { toast(e.message || String(e), true); } };
}

function addLine(tbody, cols, o2mName, existing) {
  existing = existing || {};
  if (!existing.id) linesDirty = true;
  const tr = el("tr");
  const inputs = {};
  cols.forEach(([fname, label]) => {
    const td = el("td");
    let inp;
    if (fname === "product_id") {
      inp = el("select");
      inp.appendChild(el("option", { value: "" }, "—"));
      fillProductOptions(inp, existing[fname], () => autoPrice(tr, o2mName));
    } else if (fname === "product_lot_id" || fname === "lot_id") {
      inp = el("select");
      inp.appendChild(el("option", { value: "" }, "بدون دفعة"));
      rpc("stock.lot", "search", [[]], { limit: 500 }).then(ids =>
        rpc("stock.lot", "display_for", [ids])).then(d => {
          Object.entries(d).forEach(([i, name]) => {
            const o = el("option", { value: i }, name);
            if (String(existing[fname]) === String(i)) o.selected = true;
            inp.appendChild(o);
          });
        }).catch(() => {});
      inp.onchange = async () => { try {
        const box = inp.closest("tr")._inputs;
        if (inp.value) {
          const lr = (await rpc("stock.lot", "read", [parseInt(inp.value)]))[0];
          if (box.expiration_date) box.expiration_date.value = (lr && lr.expiration_date) || "";
          if (box.production_date) box.production_date.value = (lr && lr.production_date) || "";
        } else {
          if (box.expiration_date) box.expiration_date.value = "";
          if (box.production_date) box.production_date.value = "";
        }
      } catch (e) { toast(e.message || String(e), true); } };
    } else if (fname === "tax_id") {
      inp = el("select");
      inp.appendChild(el("option", { value: "" }, "بدون"));
      rpc("account.tax", "search", [[]], { limit: 100 }).then(ids =>
        rpc("account.tax", "display_for", [ids])).then(d => {
          Object.entries(d).forEach(([i, name]) => {
            const o = el("option", { value: i }, name);
            if (String(existing[fname]) === String(i)) o.selected = true;
            inp.appendChild(o);
          });
        }).catch(() => {});
    } else if (fname === "uom_id") {
      inp = el("select");
      inp.appendChild(el("option", { value: "" }, "—"));
      rpc("product.uom", "search", [[]], { limit: 200 }).then(ids =>
        rpc("product.uom", "display_for", [ids])).then(d => {
          Object.entries(d).forEach(([i, name]) => {
            const o = el("option", { value: i }, name);
            if (String(existing[fname]) === String(i)) o.selected = true;
            inp.appendChild(o);
          });
        }).catch(() => {});
    } else if (fname === "expiration_date" || fname === "production_date") {
      inp = el("input", { type: "date", value: existing[fname] || "" });
    } else {
      const isNum = fname.includes("price") || fname.includes("qty") || fname.includes("quantity") || fname.includes("scrap") || fname === "discount";
      inp = el("input", { type: isNum ? "number" : "text",
        value: existing[fname] != null ? existing[fname] : (fname === "product_uom_qty" || fname === "product_qty" || fname === "qty" || fname === "quantity" ? 1 : "") });
      if (fname === "price_unit" || fname === "discount") inp.step = "0.01";
      inp.oninput = refreshTotals;
    }
    inp.dataset.lineField = fname;
    inputs[fname] = inp;
    td.appendChild(inp);
    tr.appendChild(td);
  });
  const del = el("td", {}, el("button", { class: "btn sm danger", onclick: () => { tr.remove(); linesDirty = true; refreshTotals(); } }, "×"));
  tr.appendChild(del);
  tr._inputs = inputs;
  if (o2mName === "stock.move" && currentPickingType !== "incoming") {
    const st = el("span", { class: "avail", style: "margin-inline-start:6px;font-weight:900;cursor:default" }, "");
    tr._avail = st;
    del.appendChild(st);
    const upd = () => updateAvail(tr);
    tr.querySelectorAll("input,select").forEach(i => {
      i.addEventListener("change", upd);
      i.addEventListener("input", upd);
    });
    setTimeout(upd, 80);
  }
  tbody.appendChild(tr);
  refreshTotals();
}

async function updateAvail(tr) {
  if (!tr._avail) return;
  const pid = tr._inputs.product_id.value;
  const qty = parseFloat((tr._inputs.product_uom_qty && tr._inputs.product_uom_qty.value) || 0);
  if (!pid) { tr._avail.textContent = ""; tr._avail.className = "avail"; return; }
  const lot = tr._inputs.product_lot_id ? tr._inputs.product_lot_id.value : null;
  const loc = tr._inputs.location_id ? tr._inputs.location_id.value : null;
  try {
    const a = await rpc("stock.move", "availability",
      [parseInt(pid), lot ? parseInt(lot) : null, loc ? parseInt(loc) : null]);
    const ok = a >= qty;
    tr._avail.textContent = ok ? "\u2714" : "\u2716";
    tr._avail.className = "avail " + (ok ? "avail-ok" : "avail-bad");
    tr._avail.title = "\u0627\u0644\u0645\u062a\u0627\u062d: " + a;
  } catch (e) { tr._avail.textContent = ""; }
}

async function autoPrice(tr, o2mName) {
  const pid = tr._inputs.product_id.value;
  if (!pid || !tr._inputs.price_unit) return;
  const p = (await rpc("product.product", "read", [parseInt(pid)]))[0];
  if (p && !tr._inputs.price_unit.value) tr._inputs.price_unit.value = p.list_price || 0;
  if (p && tr._inputs.uom_id && !tr._inputs.uom_id.value && p.uom_id) {
    const o = el("option", { value: p.uom_id }, (p.uom_id_display || p.uom_id));
    tr._inputs.uom_id.appendChild(o);
    tr._inputs.uom_id.value = String(p.uom_id);
  }
  refreshTotals();
}

function collectLines() {
  const rows = [];
  document.querySelectorAll(".lines-table tbody tr").forEach(tr => {
    const obj = {};
    Object.entries(tr._inputs).forEach(([k, inp]) => {
      obj[k] = (inp.type === "number") ? (parseFloat(inp.value) || 0) : inp.value;
    });
    if (obj.product_id) rows.push(obj);
  });
  return rows;
}

async function refreshTotals() {
  try {
    const model = editingModel;
    if (!model) return;
    let lines = collectLines();

  // inventory count: show total difference
  if (model === "stock.inventory") {
    let diff = 0;
    lines.forEach(ln => {
      diff += (ln.counted_qty || 0) - (ln.theoretical_qty || 0);
    });
    let box = document.querySelector(".totals");
    if (!box) {
      box = el("div", { class: "totals" });
      const mb = document.querySelector(".modal-body .form-grid");
      if (mb) mb.appendChild(box);
    }
    box.innerHTML = "";
    box.appendChild(totRow("عدد السطور", lines.length));
    box.appendChild(totRow("إجمالي الفروقات", diff, true));
    return;
  }
  // stock picking: just count lines
  if (model === "stock.picking") {
    let box = document.querySelector(".totals");
    if (!box) {
      box = el("div", { class: "totals" });
      const mb = document.querySelector(".modal-body .form-grid");
      if (mb) mb.appendChild(box);
    }
    box.innerHTML = "";
    box.appendChild(totRow("عدد العمليات", lines.length, true));
    return;
  }
  if (!["sale.order", "purchase.order", "pos.order"].includes(model)) return;

  let untaxed = 0, tax = 0;
  for (const ln of lines) {
    const qty = ln.qty != null ? ln.qty : (ln.product_uom_qty || ln.product_qty || 1);
    const price = ln.price_unit || 0;
    let sub = qty * price;
    if (ln.discount) sub -= sub * ln.discount / 100;
    let tx = 0;
    if (ln.tax_id) {
      const t = (await rpc("account.tax", "read", [parseInt(ln.tax_id)]))[0];
      if (t) tx = sub * (t.amount || 0) / 100;
    }
    untaxed += sub; tax += tx;
  }
  // mark dirty so existing-line edits are persisted + recomputed on save
  if (editingId) linesDirty = true;
  // push totals to the server in real time for orders
  if (editingId && ["sale.order", "purchase.order", "pos.order"].includes(model) && hasMethod(model, "recompute")) {
    try { await rpc(model, "recompute", [editingId]); } catch (e) {}
  }
  let box = document.querySelector(".totals");
  if (!box) {
    box = el("div", { class: "totals" });
    const modalBody = document.querySelector(".modal-body .form-grid");
    if (modalBody) modalBody.appendChild(box);
  }
  box.innerHTML = "";
  box.appendChild(totRow("المجموع قبل الضريبة", untaxed));
  box.appendChild(totRow("الضريبة", tax));
  box.appendChild(totRow("الإجمالي", untaxed + tax, true));
  } catch (e) { console.error("refreshTotals error:", e); }
}
function totRow(label, val, big) {
  return el("div", { class: "row" + (big ? " big" : "") },
    [el("span", {}, label), el("span", {}, Number(val).toFixed(2))]);
}

function collectForm() {
  const vals = {};
  document.querySelectorAll(".modal .field input[data-field], .modal .field select[data-field], .modal .field textarea[data-field]").forEach(inp => {
    const fname = inp.dataset.field, type = inp.dataset.type;
    if (type === "boolean") vals[fname] = inp.checked;
    else if (type === "float" || type === "integer") vals[fname] = inp.value === "" ? 0 : parseFloat(inp.value);
    else if (type === "many2one") vals[fname] = inp.value ? parseInt(inp.value) : null;
    else if (type === "many2many") vals[fname] = Array.from(inp.selectedOptions).map(o => parseInt(o.value));
    else vals[fname] = inp.value || null;
  });
  return vals;
}

async function doSave(menu) {
  try {
    const vals = collectForm();
    const lines = collectLines();
    let id = editingId;
    if (id) {
      await rpc(editingModel, "write", [id, vals]);
    } else {
      id = await rpc(editingModel, "create", [vals]);
    }
    // save lines
    const o2mName = O2M_MODELS[editingModel];
    if (o2mName && lines.length && linesDirty) {
      const inv = O2M_INVERSE[o2mName] || "order_id";
      // remove old
      const old = await rpc(o2mName, "search", [[[inv,"=",id]]]);
      if (old.length) await rpc(o2mName, "unlink", [old]);
      for (const ln of lines) { ln[inv] = id; await rpc(o2mName, "create", [ln]); }
      if (hasMethod(editingModel, "recompute")) await rpc(editingModel, "recompute", [id]);
      linesDirty = false;
    }
    toast("تم الحفظ ✔");
    if (o2mName) { await openForm(editingModel, id, editingMenu); }
    else { closeModal(); if (editingMenu) openList(editingMenu); else if (menu) openList(menu); }
  } catch (e) { toast(e.message, true); }
}

async function doUnlink(id, menu) {
  if (!confirm("حذف هذا السجل؟")) return;
  try { await rpc(editingModel, "unlink", [id]); toast("تم الحذف"); closeModal(); openList(menu || editingMenu); }
  catch (e) { toast(e.message, true); }
}

const CUSTOM_METHODS = {
  "sale.order": ["action_confirm","action_create_delivery","action_create_invoice","action_register_payment","action_create_credit_note"],
  "purchase.order": ["action_confirm","action_create_receipt","action_create_bill","action_create_credit_note"],
  "stock.picking": ["action_confirm","action_reserve","action_done","action_create_transport_trip"],
  "stock.inventory": ["action_start","action_validate"],
  "stock.reordering.rule": ["action_order"],
  "stock.requisition": ["action_generate", "action_send", "action_fulfill", "action_create_production", "action_create_delivery", "action_done", "action_cancel"],
  "stock.scrap": ["action_done"],
  "mrp.production": ["action_confirm","action_start","action_done","action_post_cost","action_create_issue"],
  "mrp.bom": ["recompute_cost"],
  "product.product": ["action_generate_barcode"],
  "stock.lot": ["action_generate_barcode"],
  "crm.lead": ["action_won","action_lost"],
  "contract.contract": ["action_open","action_close"],
  "custom.report": ["run"],
  "mail.mail": ["action_send"],
  "payment.transaction": ["action_authorize","action_capture"],
  "shipping.shipment": ["action_ship","action_deliver"],
  "fleet.trip": ["action_start","action_finish","action_cancel"],
  "quality.inspection": ["evaluate"],
  "maintenance.request": ["action_open","action_done"],
  "hr.leave": ["action_confirm","action_done"],
  "hr.payslip": ["action_done"],
  "pos.order": ["action_pay","action_done","action_refund"],
  "pos.session": ["action_close"],
  "account.move": ["action_post","action_reverse","action_create_credit_note","action_zatca","action_zatca_submit"],
  "account.bank.statement": ["action_open","action_done"],
  "res.partner": ["update_stats"],
  "res.branch": ["action_setup_branch"],
  "ir.qweb": ["action_preview"],
};
const PRINTABLE = { "sale.order":1, "account.move":1, "purchase.order":1, "stock.picking":1, "stock.inventory":1, "pos.order":1 };
function printDoc(model, id) {
  const tok = (AUTH_TOKEN || localStorage.getItem("pyerp_token") || "");
  window.open("/print/" + model + "/" + id + "?autoprint=1&token=" + encodeURIComponent(tok), "_blank");
}

function previewPdf(model, id) {
  const tok = (AUTH_TOKEN || localStorage.getItem("pyerp_token") || "");
  const src = "/pdf?model=" + encodeURIComponent(model) + "&id=" + id + "&preview=1&token=" + encodeURIComponent(tok);
  const dlg = el("div", { class: "modal-overlay" });
  const box = el("div", { class: "modal-box", style: "max-width:900px;width:94vw" });
  dlg.appendChild(box);
  const head = el("div", { style: "display:flex;align-items:center;gap:8px;margin-bottom:12px" }, [
    el("h3", { style: "margin:0" }, "معاينة PDF"),
    el("div", { class: "spacer" }),
    el("button", { class: "btn sm", onclick: () => window.open(src.replace("&preview=1", ""), "_blank") }, "⬇ تنزيل"),
    el("button", { class: "btn sm", onclick: () => printDoc(model, id) }, "🖨 طباعة"),
    el("button", { class: "btn sm danger", onclick: () => dlg.remove() }, "×"),
  ]);
  box.appendChild(head);
  const frame = el("iframe", { src, style: "width:100%;height:72vh;border:1px solid var(--border);border-radius:8px;background:#fff" });
  box.appendChild(frame);
  dlg.onclick = (e) => { if (e.target === dlg) dlg.remove(); };
  document.getElementById("modal-root").appendChild(dlg);
}

async function openReportDialog(model, res_id) {
  // Fetch available reports for this model
  try {
    const res = await rpcSys("report_templates", { model });
    const templates = res.templates || [];
    if (!templates.length) {
      toast("لا توجد تقارير معرفة لهذا النموذج", true);
      return;
    }
    
    const dlg = el("div", { class: "modal-overlay" });
    const box = el("div", { class: "modal-box", style: "max-width:500px" });
    dlg.appendChild(box);
    box.appendChild(el("h3", {}, "اختر التقرير"));
    
    const list = el("div", { style: "display:flex;flex-direction:column;gap:8px;margin-top:16px" });
    templates.forEach(t => {
      const btn = el("button", { class: "btn", style: "text-align:right;padding:12px", onclick: async () => {
        dlg.remove();
        try {
          const result = await rpcSys("report_render", { report_name: t.key, ids: [res_id] });
          if (result.content && result.content_type === "application/pdf") {
            // Download PDF
            const blob = new Blob([Uint8Array.from(atob(result.content), c => c.charCodeAt(0))], { type: "application/pdf" });
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = result.filename || "report.pdf";
            document.body.appendChild(a); a.click(); a.remove();
            URL.revokeObjectURL(url);
            toast("تم تحميل التقرير ✔");
          } else if (result.html) {
            // Open HTML in new window
            const w = window.open("", "_blank");
            w.document.write(result.html);
            w.document.close();
          }
        } catch (e) { toast(e.message, true); }
      }}, t.name);
      list.appendChild(btn);
    });
    
    box.appendChild(list);
    box.appendChild(el("div", { style: "margin-top:16px;text-align:left" }, 
      el("button", { class: "btn", onclick: () => dlg.remove() }, "إلغاء")));
    document.getElementById("modal-root").appendChild(dlg);
  } catch (e) { toast(e.message, true); }
}

function hasMethod(model, m) { return (CUSTOM_METHODS[model] || []).includes(m); }

function showHtmlPreview(html) {
  const root = document.getElementById("modal-root");
  const modal = el("div", { class: "modal" });
  const head = el("div", { class: "modal-head" }, [
    el("h3", {}, "\u0645\u0639\u0627\u064a\u0646\u0629 \u0627\u0644\u0642\u0627\u0644\u0628"),
    el("div", { class: "close", onclick: closeModal }, "\u00d7")]);
  const body = el("div", { class: "modal-body" });
  const frame = el("iframe", { srcdoc: html, style: "width:100%;height:70vh;border:1px solid var(--border);border-radius:8px;background:#fff" });
  body.appendChild(frame);
  modal.appendChild(head); modal.appendChild(body);
  root.appendChild(el("div", { class: "modal-backdrop", onclick: (e) => { if (e.target.classList.contains("modal-backdrop")) closeModal(); } }, modal));
}

async function previewQrTemplate(rid) {
  try {
    const html = await rpc("ir.qweb", "action_preview", [rid]);
    if (typeof html === "string") showHtmlPreview(html);
    else toast("تعذرت المعاينة", true);
  } catch (e) { toast(e.message, true); }
}

async function callAction(method, menu) {
  try {
    if (!editingId) return toast("احفظ السجل أولاً", true);
    let res = await rpc(editingModel, method, [editingId]);
    if (method === "run" && Array.isArray(res)) {
      const root = document.getElementById("modal-root");
      const modal = el("div", { class: "modal" });
      const head = el("div", { class: "modal-head" }, [
        el("h3", {}, "\u0646تيجة \u0627لتقرير"),
        el("div", { class: "close", onclick: closeModal }, "\u00d7")]);
      const body = el("div", { class: "modal-body" });
      const wrap = el("div");
      renderReportTable(wrap, res);
      body.appendChild(wrap);
      modal.appendChild(head); modal.appendChild(body);
      root.appendChild(el("div", { class: "modal-backdrop", onclick: (e) => { if (e.target.classList.contains("modal-backdrop")) closeModal(); } }, modal));
      return;
    }
    if (method === "action_preview" && typeof res === "string") { showHtmlPreview(res); return; }
    toast("تم التنفيذ ✔");
    closeModal();
    openList(menu || editingMenu);
  } catch (e) { toast(e.message, true); }
}

function closeModal() { document.getElementById("modal-root").innerHTML = ""; }

function debounce(fn, ms) {
  let t; return function (...a) { clearTimeout(t); t = setTimeout(() => fn.apply(this, a), ms); };
}

/* ---------- internal chat ---------- */
let chatOpen = false, chatChannel = null, chatLastId = 0, chatTimer = null;
const chatChannels = [];

function ensureChatButton() {
  if (document.getElementById("chat-fab")) return;
  const fab = el("button", { id: "chat-fab", title: "الدردشة",
    style: "position:fixed;bottom:20px;inset-inline-start:20px;width:54px;height:54px;border-radius:50%;border:none;background:var(--primary);color:#fff;font-size:22px;cursor:pointer;box-shadow:0 6px 20px rgba(113,75,103,.45);z-index:250" }, "💬");
  fab.onclick = toggleChat;
  document.body.appendChild(fab);
}

function toggleChat() {
  chatOpen = !chatOpen;
  let panel = document.getElementById("chat-panel");
  if (!chatOpen) { if (panel) panel.remove(); clearInterval(chatTimer); return; }
  if (!panel) {
    panel = el("div", { id: "chat-panel", style: "position:fixed;bottom:84px;inset-inline-start:20px;width:340px;height:460px;background:var(--card);border:1px solid var(--border);border-radius:14px;box-shadow:0 20px 60px rgba(0,0,0,.35);display:flex;flex-direction:column;z-index:251;overflow:hidden" });
    document.body.appendChild(panel);
    buildChatPanel(panel);
  }
  chatTimer = setInterval(pollChat, 3000);
  pollChat();
}

async function buildChatPanel(panel) {
  panel.innerHTML = "";
  const head = el("div", { style: "background:var(--primary);color:#fff;padding:10px 14px;font-weight:700;display:flex;align-items:center;gap:8px" }, [
    el("span", {}, "الدردشة الداخلية"),
    el("span", { class: "spacer" }),
    el("span", { onclick: toggleChat, style: "cursor:pointer;font-size:18px" }, "✕"),
  ]);
  const chans = el("div", { style: "display:flex;gap:6px;padding:8px;overflow-x:auto;border-bottom:1px solid var(--border)" });
  const msgs = el("div", { id: "chat-msgs", style: "flex:1;overflow-y:auto;padding:10px;display:flex;flex-direction:column;gap:8px" });
  const inp = el("input", { placeholder: "اكتب رسالة...", style: "flex:1;padding:9px 11px;border:1px solid var(--border);border-radius:8px;font-size:13px" });
  const send = el("button", { class: "btn primary sm" }, "إرسال");
  const bar = el("div", { style: "display:flex;gap:6px;padding:8px;border-top:1px solid var(--border)" }, [inp, send]);
  panel.appendChild(head); panel.appendChild(chans); panel.appendChild(msgs); panel.appendChild(bar);

  try {
    const list = await rpcSys("chat_channels");
    chatChannels.length = 0; list.forEach(c => chatChannels.push(c));
    chans.innerHTML = "";
    list.forEach(c => {
      const b = el("button", { class: "btn sm", style: "background:" + (c.id === chatChannel ? "var(--primary-soft)" : "transparent") }, c.name);
      b.onclick = () => { chatChannel = c.id; chatLastId = 0; msgs.innerHTML = ""; buildChatPanel(panel); pollChat(); };
      chans.appendChild(b);
    });
    if (!chatChannel && list.length) { chatChannel = list[0].id; }
  } catch (e) {}
  send.onclick = async () => {
    const v = inp.value.trim();
    if (!v || !chatChannel) return;
    inp.value = "";
    try { await rpcSys("chat_send", { channel_id: chatChannel, body: v }); pollChat(); }
    catch (e) { toast(e.message, true); }
  };
  inp.onkeydown = (e) => { if (e.key === "Enter") send.onclick(); };
}

async function pollChat() {
  if (!chatOpen || !chatChannel) return;
  const panel = document.getElementById("chat-panel");
  if (!panel) return;
  const msgs = document.getElementById("chat-msgs");
  if (!msgs) return;
  try {
    const list = await rpcSys("chat_messages", { channel_id: chatChannel, after: chatLastId });
    if (!list.length) return;
    chatLastId = list[list.length - 1].id;
    list.forEach(m => {
      const mine = m.user_id === (window.__uid || -1);
      msgs.appendChild(el("div", { style: "align-self:" + (mine ? "flex-end" : "flex-start") + ";max-width:80%" }, [
        el("div", { style: "font-size:11px;color:var(--muted);margin-bottom:2px" }, (m.user || "") + " " + (m.date || "")),
        el("div", { style: "background:" + (mine ? "var(--primary)" : "var(--bg-soft)") + ";color:" + (mine ? "#fff" : "var(--text)") + ";padding:7px 10px;border-radius:10px;font-size:13px" }, m.body),
      ]));
    });
    msgs.scrollTop = msgs.scrollHeight;
  } catch (e) {}
}

/* ---------- boot ---------- */
function showLogin() {
  const root = document.getElementById("modal-root") || document.body;
  root.innerHTML = "";
  const wrap = el("div", { class: "login-wrap" });
  const card = el("div", { class: "login-card" }, [
    el("div", { class: "login-logo" }, "P"),
    el("div", { class: "login-brand" }, "PyERP"),
    el("div", { class: "login-tag" }, "نظام إدارة أعمالك المتكامل"),
    el("h2", {}, "تسجيل الدخول"),
  ]);
  const SVG_USER = '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>';
  const SVG_LOCK = '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>';
  const SVG_SHIELD = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>';
  const userField = el("div", { class: "login-field" }, [
    el("span", { class: "login-ico", html: SVG_USER }),
    el("input", { type: "text", placeholder: "اسم المستخدم", autocomplete: "username" }),
  ]);
  const passField = el("div", { class: "login-field" }, [
    el("span", { class: "login-ico", html: SVG_LOCK }),
    el("input", { type: "password", placeholder: "كلمة المرور", autocomplete: "current-password" }),
  ]);
  const user = userField.querySelector("input");
  const pass = passField.querySelector("input");
  const err = el("div", { class: "login-err" });
  const btn = el("button", { class: "btn primary login-btn" }, "دخول");
  const meta = el("div", { class: "login-meta" }, [
    el("span", { html: SVG_SHIELD }),
    el("span", {}, "اتصال آمن"),
    el("span", { class: "login-dot" }),
    el("span", {}, "PyERP v14.0"),
  ]);
  async function submit() {
    err.textContent = "";
    try {
      const r = await rpcSys("login", { login: user.value.trim(), password: pass.value });
      saveToken(r.token);
      try { localStorage.setItem("pyerp_uid", r.user.id); } catch (e) {}
      try {
        if (r.user.branch_id) localStorage.setItem("pyerp_branch", String(asIdVal(r.user.branch_id)));
        else localStorage.removeItem("pyerp_branch");
      } catch (e) {}
      location.reload();
    } catch (e) {
      err.textContent = e.message;
      card.classList.remove("shake");
      void card.offsetWidth;
      card.classList.add("shake");
    }
  }
  btn.onclick = submit;
  pass.onkeydown = (e) => { if (e.key === "Enter") submit(); };
  card.appendChild(userField); card.appendChild(passField); card.appendChild(err); card.appendChild(btn); card.appendChild(meta);
  wrap.appendChild(card); root.appendChild(wrap);
}

(async function init() {
  if (!AUTH_TOKEN) { showLogin(); return; }
  try {
    const models = await rpcSys("list_models");
    ALL_MODELS = models.map(m => m.model);
    models.forEach(m => { modelsCache[m.model] = null; DESCR[m.model] = m.description || m.model; });
    try { ALLOWED_APPS = await rpcSys("my_menu"); } catch (e) { ALLOWED_APPS = null; }
    try { window.__uid = +localStorage.getItem("pyerp_uid") || -1; } catch (e) {}
    try { window.__branch = +localStorage.getItem("pyerp_branch") || null; } catch (e) {}
    ensureChatButton();
    if (ALLOWED_APPS && !ALLOWED_APPS.all && (ALLOWED_APPS.apps || []).length === 1) {
      openApp(ALLOWED_APPS.apps[0]);
    } else {
      showHome();
    }
  } catch (e) {
    document.getElementById("content").innerHTML =
      `<div class="empty">تعذر الاتصال بالخادم: ${e.message}</div>`;
  }
})();

document.addEventListener("keydown", function (e) {
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "p") {
    if (editingId && PRINTABLE[editingModel]) { e.preventDefault(); printDoc(editingModel, editingId); }
  }
});

function openPalette() {
  const root = document.getElementById("modal-root");
  const modal = el("div", { class: "modal palette" });
  const head = el("div", { class: "modal-head" }, [
    el("h3", {}, "🔍 بحث شامل (Ctrl+K)"),
    el("div", { class: "close", onclick: closeModal }, "×"),
  ]);
  const body = el("div", { class: "modal-body" });
  const inp = el("input", { type: "text", placeholder: "ابحث في القوائم والسجلات…", style: "width:100%;padding:11px 13px;font-size:14px;border:1px solid var(--border);border-radius:8px" });
  const tabs = el("div", { style: "display:flex;gap:6px;margin:10px 0;border-bottom:1px solid var(--border)" });
  const tabMenu = el("button", { class: "btn sm", style: "flex:1;background:var(--primary);color:#fff;border:none" }, "📋 القوائم");
  const tabGlobal = el("button", { class: "btn sm", style: "flex:1;background:transparent;color:var(--text);border:none" }, "🌐 السجلات");
  tabs.appendChild(tabMenu); tabs.appendChild(tabGlobal);
  const panelMenu = el("div");
  const panelGlobal = el("div", { style: "display:none" });
  body.appendChild(inp); body.appendChild(tabs); body.appendChild(panelMenu); body.appendChild(panelGlobal);

  // Menu search (existing)
  const all = [];
  APPS.forEach(a => (a.menus || []).forEach(m => all.push([a.title + " / " + m.title, m])));
  const drawMenu = (q) => {
    panelMenu.innerHTML = "";
    all.filter(([t]) => !q || t.indexOf(q) >= 0).slice(0, 30).forEach(([t, m]) => {
      panelMenu.appendChild(el("button", {
        class: "btn", style: "display:block;width:100%;text-align:right;margin-bottom:6px;padding:10px 12px",
        onclick: () => { closeModal(); openMenu(m); },
      }, t));
    });
  };

  // Global search (records)
  let searchTimer = null;
  const drawGlobal = async (q) => {
    panelGlobal.innerHTML = el("div", { style: "text-align:center;padding:20px;color:var(--muted)" }, "جاري البحث…");
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(async () => {
      if (!q || q.length < 2) { panelGlobal.innerHTML = el("div", { style: "text-align:center;padding:20px;color:var(--muted)" }, "اكتب حرفين على الأقل للبحث في السجلات"); return; }
      try {
        const res = await rpcSys("global_search", { query: q, limit: 5 });
        panelGlobal.innerHTML = "";
        if (!res.models || !res.models.length) {
          panelGlobal.appendChild(el("div", { style: "text-align:center;padding:20px;color:var(--muted)" }, "لا توجد نتائج"));
          return;
        }
        res.models.forEach(g => {
          const grp = el("div", { style: "margin-bottom:14px" });
          grp.appendChild(el("div", { style: "font-weight:700;color:var(--primary-dark);margin-bottom:6px;font-size:13px" }, `${g.label} (${g.count})`));
          g.items.forEach(item => {
            grp.appendChild(el("button", {
              class: "btn", style: "display:flex;align-items:center;gap:10px;width:100%;text-align:right;padding:8px 12px;margin-bottom:4px;background:transparent;border:none;color:var(--text)",
              onclick: () => { closeModal(); openRecord(g.model, item.id); },
            }, [
              el("span", { style: "font-size:16px" }, "📄"),
              el("span", { style: "flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" }, item.display),
            ]));
          });
          panelGlobal.appendChild(grp);
        });
      } catch (e) {
        panelGlobal.innerHTML = el("div", { style: "text-align:center;padding:20px;color:var(--danger)" }, "خطأ: " + e.message);
      }
    }, 200);
  };

  inp.oninput = () => {
    const q = inp.value.trim();
    drawMenu(q);
    drawGlobal(q);
  };

  tabMenu.onclick = () => {
    tabMenu.style.background = "var(--primary)"; tabMenu.style.color = "#fff";
    tabGlobal.style.background = "transparent"; tabGlobal.style.color = "var(--text)";
    panelMenu.style.display = "block"; panelGlobal.style.display = "none";
  };
  tabGlobal.onclick = () => {
    tabGlobal.style.background = "var(--primary)"; tabGlobal.style.color = "#fff";
    tabMenu.style.background = "transparent"; tabMenu.style.color = "var(--text)";
    panelGlobal.style.display = "block"; panelMenu.style.display = "none";
  };

  drawMenu("");
  modal.appendChild(head); modal.appendChild(body);
  const back = el("div", { class: "modal-backdrop", onclick: (e) => { if (e.target.classList.contains("modal-backdrop")) closeModal(); } }, modal);
  root.appendChild(back);
  setTimeout(() => inp.focus(), 60);
}

document.addEventListener("keydown", function (e) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); }
  if (e.key === "Escape") closeModal();
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
    const b = document.querySelector(".modal-foot .btn.primary");
    if (b) { e.preventDefault(); b.click(); }
  }
});

window.addEventListener("load", function () {
  setTimeout(function () {
    const sp = document.getElementById("splash");
    if (sp) { sp.style.opacity = "0"; sp.style.transition = "opacity .35s ease"; setTimeout(() => sp.remove(), 400); }
  }, 500);
});

// ---- Global error handlers: never let the UI freeze ----
window.addEventListener("unhandledrejection", function (e) {
  console.error("Unhandled promise rejection:", e.reason);
  toast("خطأ غير متوقع: " + (e.reason && e.reason.message ? e.reason.message : String(e.reason)), true);
});
window.onerror = function (msg, url, line, col, error) {
  console.error("JS error:", msg, "at", url, ":", line, ":", col);
  toast("خطأ في الصفحة: " + msg, true);
  return true; // prevent default console error
};
