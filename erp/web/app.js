/* PyERP SPA */
const API = "/api/rpc";
let currentApp = null;
let currentModel = null;
let modelsCache = {};

let AUTH_TOKEN = null;
try { AUTH_TOKEN = localStorage.getItem("pyerp_token"); } catch (e) {}

function saveToken(t) { AUTH_TOKEN = t; try { t ? localStorage.setItem("pyerp_token", t) : localStorage.removeItem("pyerp_token"); } catch (e) {} }

async function _post(payload) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 25000);
  try {
    const res = await fetch(API, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: ctrl.signal,
    });
    return await res.json();
  } finally {
    clearTimeout(timer);
  }
}

async function rpc(model, method, args = [], kwargs = {}) {
  const payload = { jsonrpc: "2.0", id: Date.now(), method: "call_kw",
    params: { model, method, args, kwargs, token: AUTH_TOKEN } };
  let data;
  try {
    data = await _post(payload);
  } catch (e) {
    data = await _post(payload);
  }
  if (data.error) {
    if (data.error.code === 401) { saveToken(null); showLogin(); }
    throw new Error(data.error.message || data.error);
  }
  return data.result;
}
async function rpcSys(method, params = {}) {
  const payload = { jsonrpc: "2.0", id: Date.now(), method,
    params: Object.assign({ token: AUTH_TOKEN }, params) };
  let data;
  try {
    data = await _post(payload);
  } catch (e) {
    data = await _post(payload);
  }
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
    { title: "أذونات الاستلام/الشحن", model: "stock.picking", desc: "استلام من الموردين وإرسال للعملاء" },
    { title: "الجرد الفعلي", model: "stock.inventory", desc: "جرد المخزون وتسوية الفروقات" },
    { title: "قواعد إعادة الطلب", model: "stock.reordering.rule", desc: "حدود الشراء التلقائي" },
    { title: "الإتلاف", model: "stock.scrap", desc: "المنتجات التالفة" },
    { title: "قواعد الإيداع", model: "stock.putaway.rule", desc: "أماكن الإيداع التلقائي" },
    { title: "الدفعات (Lots)", model: "stock.lot", desc: "تتبّع الدفعات والصلاحية" },
    { title: "المسارات (Routes)", model: "stock.route", desc: "مسارات الدفع/السحب" },
    { title: "قواعد المسارات", model: "stock.rule", desc: "قواعد push/pull" },
    { title: "المواقع", model: "stock.location" },
    { title: "المستودعات", model: "stock.warehouse" },
    { title: "📊 تقرير الرصيد", report: "balance" },
    { title: "📊 حركة الصنف", report: "ledger" },
    { title: "📊 الصلاحيات القادمة", report: "expiry" },
    { title: "📊 تقييم المخزون", report: "valuation" },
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
    { title: "🏢 أداء الفروع", report: "branches" },
  ]},
  { id: "pos", title: "نقطة البيع", icon: "🧾", menus: [
    { title: "طلبات نقطة البيع", model: "pos.order", desc: "مبيعات الكاشير" },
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
  ]},
  { id: "mrp", title: "الإنتاج", icon: "🏭", menus: [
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
    { title: "العملات", model: "res.currency" },
    { title: "الدول", model: "res.country" },
  ]},
];

function toggleTheme() {
  const dark = document.documentElement.classList.toggle("dark");
  const btn = document.getElementById("theme-toggle");
  if (btn) btn.textContent = dark ? "☀️" : "🌙";
  try { localStorage.setItem("pyerp_theme", dark ? "dark" : "light"); } catch (e) {}
}
(function initTheme() {
  try {
    if (localStorage.getItem("pyerp_theme") === "dark") {
      document.documentElement.classList.add("dark");
      document.addEventListener("DOMContentLoaded", () => {
        const b = document.getElementById("theme-toggle");
        if (b) b.textContent = "☀️";
      });
    }
  } catch (e) {}
})();

function el(tag, attrs = {}, children = []) {
  const e = document.createElement(tag);
  for (const k in attrs) {
    if (k === "class") e.className = attrs[k];
    else if (k === "html") e.innerHTML = attrs[k];
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), attrs[k]);
    else if (attrs[k] !== null && attrs[k] !== undefined) e.setAttribute(k, attrs[k]);
  }
  (Array.isArray(children) ? children : [children]).forEach(c => {
    if (c == null) return;
    e.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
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

function renderTopbar() {
  const bar = document.getElementById("topbar-apps");
  bar.innerHTML = "";
  const home = el("div", { class: "app-tab" + (currentApp === null ? " active" : "") }, "🏠 الرئيسية");
  home.onclick = () => showHome();
  bar.appendChild(home);
  allowedApps().forEach(app => {
    const tab = el("div", { class: "app-tab" + (currentApp === app.id ? " active" : "") },
      app.title);
    tab.onclick = () => openApp(app.id);
    bar.appendChild(tab);
  });
}

/* ---------- Sidebar ---------- */
function renderSidebar(app) {
  const sb = document.getElementById("sidebar");
  sb.innerHTML = "";
  sb.appendChild(el("div", { class: "nav-group-title" }, app.title));
  app.menus.forEach(menu => {
    const item = el("div", { class: "nav-item" +
      (currentMenuKey === menuKey(menu) ? " active" : "") },
      [el("span", { class: "dot" }), menu.title]);
    item.onclick = () => openList(menu);
    sb.appendChild(item);
  });
}

function menuKey(m) { return m.report ? ("report:" + m.report) : (m.import ? "import" : (m.plan ? "plan" : (m.model + JSON.stringify(m.domain || [])))); }
let currentMenuKey = null;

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

async function showHome() {
  currentApp = null;
  currentModel = null;
  currentMenuKey = null;
  renderTopbar();
  document.getElementById("sidebar").innerHTML = "";
  const content = document.getElementById("content");
  content.innerHTML = "";

  const hero = el("div", { style: "background:linear-gradient(135deg,#714b67,#875a7b);color:#fff;border-radius:14px;padding:22px 26px;margin-bottom:18px;box-shadow:0 10px 30px rgba(113,75,103,.28)" }, [
    el("div", { style: "font-size:22px;font-weight:800" }, "لوحة التحكم"),
    el("div", { style: "opacity:.9;margin-top:4px;font-size:13.5px" }, "نظرة شاملة على أداء أعمالك اليوم"),
  ]);
  content.appendChild(hero);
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
    tiles.forEach(([label, val, ic, col]) => {
      grid.appendChild(el("div", { style: "background:#fff;border:1px solid var(--border);border-radius:12px;padding:16px;box-shadow:var(--shadow);border-top:3px solid " + col }, [
        el("div", { style: "display:flex;justify-content:space-between;align-items:center" }, [
          el("div", { style: "font-size:22px" }, ic),
          el("div", { style: "font-size:19px;font-weight:800;color:" + col }, Number(val || 0).toLocaleString("en-US")),
        ]),
        el("div", { style: "color:var(--muted);font-size:12.5px;margin-top:8px;font-weight:600" }, label),
      ]));
    });
    wrap.appendChild(grid);

    const counts = [
      ["أوامر بيع", c.sale_orders, "🧾"], ["أوامر شراء", c.purchase_orders, "📥"],
      ["أذونات نقل", c.pickings, "🚚"], ["أوامر إنتاج", c.production, "🏭"], ["طلبات POS", c.pos_orders, "🧾"],
    ];
    const crow = el("div", { style: "display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:12px;margin-top:14px" });
    counts.forEach(([label, val, ic]) => {
      crow.appendChild(el("div", { style: "background:var(--bg-soft);border:1px solid var(--border);border-radius:10px;padding:14px;text-align:center" }, [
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
    row.appendChild(el("div", { style: "background:#fff;border:1px solid var(--border);border-radius:12px;padding:16px;box-shadow:var(--shadow)" }, [
      el("div", { style: "font-weight:700;color:var(--primary-dark);margin-bottom:10px" }, "المبيعات آخر 6 أشهر"),
      el("div", { html: svg }),
    ]));

    // donut sales vs purchases
    const s = d.donut.sales, p = d.donut.purchases, tot = s + p || 1;
    const r = 54, circ = 2 * Math.PI * r;
    const sLen = (s / tot) * circ, pLen = (p / tot) * circ;
    const donut = `<svg width="140" height="140" viewBox="0 0 140 140"><circle cx="70" cy="70" r="${r}" fill="none" stroke="#eee" stroke-width="18"/><circle cx="70" cy="70" r="${r}" fill="none" stroke="#714b67" stroke-width="18" stroke-dasharray="${sLen} ${circ - sLen}" transform="rotate(-90 70 70)"/><circle cx="70" cy="70" r="${r}" fill="none" stroke="#d97706" stroke-width="18" stroke-dasharray="${pLen} ${circ - pLen}" stroke-dashoffset="${-sLen}" transform="rotate(-90 70 70)"/><text x="70" y="66" font-size="13" font-weight="700" fill="#1f2937" text-anchor="middle">${tot.toFixed(0)}</text><text x="70" y="84" font-size="9" fill="#6b7280" text-anchor="middle">الإجمالي</text></svg>`;
    row.appendChild(el("div", { style: "background:#fff;border:1px solid var(--border);border-radius:12px;padding:16px;box-shadow:var(--shadow);text-align:center" }, [
      el("div", { style: "font-weight:700;color:var(--primary-dark);margin-bottom:10px" }, "مبيعات / مشتريات"),
      el("div", { html: donut }),
      el("div", { style: "display:flex;justify-content:center;gap:14px;margin-top:10px;font-size:12px" }, [
        el("span", {}, [el("span", { style: "display:inline-block;width:10px;height:10px;background:#714b67;border-radius:2px;margin-inline-end:4px" }), "مبيعات " + s.toFixed(0)]),
        el("span", {}, [el("span", { style: "display:inline-block;width:10px;height:10px;background:#d97706;border-radius:2px;margin-inline-end:4px" }), "مشتريات " + p.toFixed(0)]),
      ]),
    ]));
    wrap.appendChild(row);

    // interactive analytics with period comparison
    const anaCard = el("div", { style: "background:var(--card);border:1px solid var(--border);border-radius:12px;padding:16px;box-shadow:var(--shadow);margin-top:18px" });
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
    brow.appendChild(el("div", { style: "background:var(--card);border:1px solid var(--border);border-radius:12px;padding:16px;box-shadow:var(--shadow)" }, [
      el("div", { style: "font-weight:700;color:var(--primary-dark);margin-bottom:10px" }, "المنتجات الأكثر مبيعاً"),
      top.length ? el("table", { class: "data" }, [
        el("thead", {}, el("tr", {}, [el("th", {}, "المنتج"), el("th", {}, "الكمية"), el("th", {}, "المبلغ")])),
        el("tbody", {}, top.map(t => el("tr", {}, [el("td", {}, t.product), el("td", {}, t.qty), el("td", {}, t.amount)]))),
      ]) : el("div", { class: "empty" }, "لا توجد مبيعات بعد"),
    ]));
    const low = d.low_stock_list || [];
    brow.appendChild(el("div", { style: "background:var(--card);border:1px solid var(--border);border-radius:12px;padding:16px;box-shadow:var(--shadow)" }, [
      el("div", { style: "font-weight:700;color:var(--danger);margin-bottom:10px" }, "نواقص المخزون"),
      low.length ? el("table", { class: "data" }, [
        el("thead", {}, el("tr", {}, [el("th", {}, "المنتج"), el("th", {}, "المتاح"), el("th", {}, "الحد الأدنى")])),
        el("tbody", {}, low.map(t => el("tr", {}, [el("td", {}, t.product), el("td", {}, t.qty), el("td", {}, t.min)]))),
      ]) : el("div", { class: "empty" }, "لا توجد نواقص"),
    ]));
    wrap.appendChild(brow);
  } catch (e) { wrap.appendChild(el("div", { class: "empty" }, "خطأ: " + e.message)); }
}

async function drawAnalytics(head, body, days) {
  const seg = el("div", { style: "display:flex;gap:4px;background:var(--bg-soft);padding:3px;border-radius:8px;border:1px solid var(--border)" });
  [7, 30, 90].forEach(n => {
    const b = el("button", { class: "btn sm", style: "border:none;background:" + (n === days ? "#fff" : "transparent") }, n + " يوم");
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
  const content = document.getElementById("content");
  content.innerHTML = "";
  const cards = el("div", { class: "cards" });
  app.menus.forEach(menu => {
    const card = el("div", { class: "card", onclick: () => openList(menu) }, [
      el("div", { class: "card-icon", html: app.icon }),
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
    const fields = await rpc(modelSel.value, "fields_get");
    const keys = Object.keys(fields).filter(k => !["id","active"].includes(k)).slice(0, 8);
    hint.textContent = "الحقول المقترحة: " + keys.join(", ");
    if (!ta.value) ta.value = keys.join(",") + "\n";
  }
  modelSel.onchange = updateHint;
  updateHint();
  content.appendChild(wrap);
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
    else if (menu.report === "general_ledger") rows = await rpc("account.report", "general_ledger");
    else if (menu.report === "cash_flow") rows = await rpc("account.report", "cash_flow");
    else if (menu.report === "dashboard") return openDashboard();
    else if (menu.report === "cost") rows = await rpc("cost.analysis", "by_order");
    else if (menu.report === "branches") rows = await rpc("account.report", "by_branch");
    renderReportTable(wrap, rows);
  } catch (e) { wrap.appendChild(el("div", { class: "empty" }, "خطأ: " + e.message)); }
}

async function openDashboard() {
  currentModel = null;
  currentMenuKey = "dashboard";
  renderSidebar(APPS.find(a => a.id === currentApp));
  const content = document.getElementById("content");
  content.innerHTML = "";
  content.appendChild(el("div", { class: "view-head" }, [el("h2", {}, "لوحة المؤشرات المالية")]));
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
  wrap.appendChild(table);
  wrap.appendChild(el("div", { class: "card-desc", style: "margin-top:12px" }, `عدد السطور: ${rows.length}`));
}

async function openList(menu) {
  if (menu.report) return openReport(menu);
  if (menu.import) return openImport();
  if (menu.plan) return openPlan();
  currentModel = menu.model;
  currentMenuKey = menuKey(menu);
  renderSidebar(APPS.find(a => a.id === currentApp));
  const content = document.getElementById("content");
  content.innerHTML = "";
  const fields = await rpc(menu.model, "fields_get");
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
    if (v === view) b.style.background = "#fff", b.style.boxShadow = "var(--shadow)";
    b.onclick = () => { view = v; [...switcher.children].forEach(c => c.style.background = "transparent"); b.style.background = "#fff"; load(); };
    switcher.appendChild(b);
  });
  head.appendChild(switcher);
  head.appendChild(el("button", { class: "btn primary", onclick: () => openForm(menu.model, null, menu) }, "+ إنشاء"));
  content.appendChild(head);

  const toolbar = el("div", { class: "toolbar" });
  const search = el("input", { type: "text", placeholder: "بحث..." });
  toolbar.appendChild(search);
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

  async function load() {
    const term = search.value.trim();
    let dom = domain.slice();
    if (term) {
      const nameField = fields.name ? "name" : Object.keys(fields)[0];
      dom = [["|", [nameField, "ilike", term], ["ref", "ilike", term]]].concat(dom);
    }
    lastDom = dom;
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
      pager.appendChild(el("span", {}, `صفحة ${page} / ${pages} — ${total} سجل`));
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
  }
  search.oninput = debounce(() => { page = 1; load(); }, 250);
  load();
}

function listColumns(model, fields) {
  const preferred = ["name", "ref", "partner_id", "product_id", "code", "login",
    "date_order", "date", "state", "amount_total", "qty_available", "list_price",
    "quantity", "user_type", "type"];
  const cols = preferred.filter(f => fields[f]);
  for (const f of Object.keys(fields)) {
    if (cols.length >= 7) break;
    if (!cols.includes(f) && !["active","description","notes","datas"].includes(f)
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
  cols.forEach(c => thead.appendChild(el("th", {}, fields[c].string || c)));
  table.appendChild(el("thead", {}, thead));
  const tbody = el("tbody");
  recs.forEach(rec => {
    const tr = el("tr", { onclick: () => openForm(menu.model, rec.id, menu) });
    cols.forEach(c => tr.appendChild(el("td", {}, cellText(rec, c, fields, display))));
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  wrap.appendChild(table);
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
  wrap.appendChild(table);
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
  return v == null ? "" : String(v);
}

function stateLabel(s) {
  const map = { draft:"مسودة", sent:"مُرسل", sale:"مؤكد", done:"مكتمل", cancel:"ملغى",
    purchase:"أمر شراء", posted:"مُرحّل", paid:"مدفوع", opened:"مفتوح", closed:"مغلق",
    ready:"جاهز", waiting:"انتظار", confirmed:"مؤكد" };
  return map[s] || s;
}

/* ---------- Form ---------- */
let editingId = null, editingModel = null, editingMenu = null, editingFields = {};

async function openForm(model, id, menu) {
  editingModel = model; editingId = id; editingMenu = menu;
  editingFields = modelsCache[model] || await rpc(model, "fields_get");
  const rec = id ? (await rpc(model, "read", [id]))[0] : {};
  const root = document.getElementById("modal-root");
  root.innerHTML = "";

  const modal = el("div", { class: "modal" });
  const title = (id ? "تعديل: " : "إنشاء: ") + (menu ? menu.title : model);
  const head = el("div", { class: "modal-head" }, [
    el("h3", {}, title),
    el("div", { class: "close", onclick: closeModal }, "×"),
  ]);
  const body = el("div", { class: "modal-body" });
  const formEl = buildForm(model, rec, menu);
  body.appendChild(formEl);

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
  if (hasMethod(model, "action_register_payment")) foot.appendChild(el("button", { class: "btn", onclick: () => callAction("action_register_payment", menu) }, "تسجيل دفعة"));
  if (hasMethod(model, "action_refund")) foot.appendChild(el("button", { class: "btn danger", onclick: () => callAction("action_refund", menu) }, "مرتجع"));
  if (hasMethod(model, "action_close")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_close", menu) }, "إغلاق الجلسة"));
  if (hasMethod(model, "update_stats")) foot.appendChild(el("button", { class: "btn", onclick: () => callAction("update_stats", menu) }, "تحديث الرصيد"));
  if (hasMethod(model, "evaluate")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("evaluate", menu) }, "تقييم الفحص"));
  if (hasMethod(model, "action_open")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_open", menu) }, "فتح"));
  if (hasMethod(model, "recompute_cost")) foot.appendChild(el("button", { class: "btn", onclick: () => callAction("recompute_cost", menu) }, "تسعير BOM"));
  if (hasMethod(model, "action_post_cost")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_post_cost", menu) }, "ترحيل التكلفة"));
  if (hasMethod(model, "action_create_bill")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_create_bill", menu) }, "إنشاء فاتورة"));
  if (hasMethod(model, "action_done")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_done", menu) }, "إنهاء"));
  if (hasMethod(model, "action_pay")) foot.appendChild(el("button", { class: "btn ok", onclick: () => callAction("action_pay", menu) }, "دفع"));
 if (model === "res.users" && editingId) foot.appendChild(el("button", { class: "btn", onclick: async () => {
   const p = prompt("كلمة المرور الجديدة:");
   if (p) { try { await rpc("res.users", "set_password", [editingId, p]); toast("تم تعيين كلمة المرور"); } catch (e) { toast(e.message, true); } }
 } }, "🔑 تعيين كلمة مرور"));
  if (id && PRINTABLE[model]) foot.appendChild(el("button", { class: "btn", onclick: () => printDoc(model, id) }, "🖨 طباعة"));
  foot.appendChild(el("button", { class: "btn primary", onclick: () => doSave(menu) }, "حفظ"));

  modal.appendChild(head); modal.appendChild(body); modal.appendChild(foot);
  const backdrop = el("div", { class: "modal-backdrop", onclick: (e) => { if (e.target.classList.contains("modal-backdrop")) closeModal(); } }, modal);
  root.appendChild(backdrop);
  if (editingId && hasMethod(model, "recompute")) refreshTotals();
}

const RELATIONAL = ["many2one","one2many","many2many"];
const O2M_MODELS = { "sale.order":"sale.order.line", "purchase.order":"purchase.order.line", "purchase.pricelist":"purchase.pricelist.line", "product.pricelist":"product.pricelist.item", "account.bank.statement":"account.bank.statement.line", "pos.order":"pos.order.line", "stock.picking":"stock.move", "stock.inventory":"stock.inventory.line", "mrp.production":"mrp.production.line", "mrp.bom":"mrp.bom.line" };
const O2M_INVERSE = { "sale.order.line":"order_id", "purchase.order.line":"order_id", "purchase.pricelist.line":"pricelist_id", "product.pricelist.item":"pricelist_id", "account.bank.statement.line":"statement_id", "pos.order.line":"order_id", "stock.move":"picking_id", "stock.inventory.line":"inventory_id", "mrp.production.line":"production_id", "mrp.bom.line":"bom_id" };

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

function renderField(model, fname, f, rec) {
  const full = (f.type === "text") ? " full" : "";
  const wrap = el("div", { class: "field" + full });
  wrap.appendChild(el("label", {}, [f.string + (f.required ? ' <span class="req">*</span>' : "")]));
  let input;
  const val = rec[fname];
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
      });
    }
  } else if (f.type === "many2many") {
    input = el("select", { multiple: true });
    const cur = Array.isArray(val) ? val.map(String) : [];
    rpc(f.comodel, "search", [[]], { limit: 500 }).then(ids =>
      rpc(f.comodel, "display_for", [ids])).then(d => {
        ids.forEach(i => {
          const o = el("option", { value: i }, d[i] || ("#" + i));
          if (cur.includes(String(i))) o.selected = true;
          input.appendChild(o);
        });
      });
  } else {
    const type = (f.type === "float" || f.type === "integer") ? "number" :
                 (f.type === "date" ? "date" : (f.type === "datetime" ? "datetime-local" : "text"));
    input = el("input", { type, value: val != null ? val : "" });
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
  if (o2mName === "stock.move")
    return [["product_id","المنتج"],["product_lot_id","الدفعة"],["product_uom_qty","الكمية"]];
  if (o2mName === "stock.inventory.line")
    return [["product_id","المنتج"],["product_lot_id","الدفعة"],["theoretical_qty","المتوقع"],["counted_qty","المعدود"]];
  if (o2mName === "mrp.production.line")
    return [["product_id","المنتج"],["quantity","الكمية"],["lot_id","الدفعة"]];
  if (o2mName === "mrp.bom.line")
    return [["product_id","المنتج"],["quantity","الكمية"],["scrap_factor","هدر %"],["lot_id","الدفعة"]];
  return [["product_id","المنتج"],["product_uom_qty","الكمية"],["price_unit","السعر"],["tax_id","الضريبة"],["discount","خصم %"]];
}

function renderLinesEditor(model, rec) {
  const o2mName = O2M_MODELS[model];
  const wrap = el("div", { class: "field full" });
  wrap.appendChild(el("label", {}, o2mName === "stock.inventory.line" ? "سطور الجرد" : "السطور"));
  const table = el("table", { class: "lines-table" });
  const cols = lineColumns(o2mName);
  const thead = el("tr");
  cols.forEach(c => thead.appendChild(el("th", {}, c[1])));
  thead.appendChild(el("th", {}, ""));
  table.appendChild(el("thead", {}, thead));
  const tbody = el("tbody");
  table.appendChild(tbody);
  wrap.appendChild(table);
  wrap.appendChild(el("button", { class: "btn sm", style: "margin-top:8px",
    onclick: () => addLine(tbody, cols, o2mName) }, "+ إضافة سطر"));
  // existing lines
  const inv = O2M_INVERSE[o2mName] || "order_id";
  if (editingId) {
    rpc(o2mName, "search", [[[inv,"=",editingId]]]).then(ids =>
      Promise.all(ids.map(i => rpc(o2mName, "read", [i])))).then(rows => {
        tbody.innerHTML = "";
        rows.forEach(r => addLine(tbody, cols, o2mName, r));
      });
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
    });
  inp.onchange = async () => {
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
  };
}

function addLine(tbody, cols, o2mName, existing) {
  existing = existing || {};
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
        });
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
        });
    } else {
      const isNum = fname.includes("price") || fname.includes("qty") || fname.includes("quantity") || fname.includes("scrap") || fname === "discount";
      inp = el("input", { type: isNum ? "number" : "text",
        value: existing[fname] != null ? existing[fname] : (fname === "product_uom_qty" || fname === "qty" || fname === "quantity" ? 1 : "") });
      if (fname === "price_unit" || fname === "discount") inp.step = "0.01";
      inp.oninput = refreshTotals;
    }
    inp.dataset.lineField = fname;
    inputs[fname] = inp;
    td.appendChild(inp);
    tr.appendChild(td);
  });
  const del = el("td", {}, el("button", { class: "btn sm danger", onclick: () => { tr.remove(); refreshTotals(); } }, "×"));
  tr.appendChild(del);
  tr._inputs = inputs;
  tbody.appendChild(tr);
  refreshTotals();
}

async function autoPrice(tr, o2mName) {
  const pid = tr._inputs.product_id.value;
  if (!pid || !tr._inputs.price_unit) return;
  const p = (await rpc("product.product", "read", [parseInt(pid)]))[0];
  if (p && !tr._inputs.price_unit.value) tr._inputs.price_unit.value = p.list_price || 0;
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

  let untaxed = 0, tax = 0;
  for (const ln of lines) {
    const qty = ln.qty != null ? ln.qty : (ln.product_uom_qty || 1);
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
    if (o2mName && lines.length) {
      const inv = O2M_INVERSE[o2mName] || "order_id";
      // remove old
      const old = await rpc(o2mName, "search", [[[inv,"=",id]]]);
      if (old.length) await rpc(o2mName, "unlink", [old]);
      for (const ln of lines) { ln[inv] = id; await rpc(o2mName, "create", [ln]); }
      if (hasMethod(editingModel, "recompute")) await rpc(editingModel, "recompute", [id]);
    }
    toast("تم الحفظ ✔");
    closeModal();
    if (editingMenu) openList(editingMenu); else if (menu) openList(menu);
  } catch (e) { toast(e.message, true); }
}

async function doUnlink(id, menu) {
  if (!confirm("حذف هذا السجل؟")) return;
  try { await rpc(editingModel, "unlink", [id]); toast("تم الحذف"); closeModal(); openList(menu || editingMenu); }
  catch (e) { toast(e.message, true); }
}

const CUSTOM_METHODS = {
  "sale.order": ["action_confirm","action_create_delivery","action_create_invoice","action_register_payment"],
  "purchase.order": ["action_confirm","action_create_receipt","action_create_bill"],
  "stock.picking": ["action_confirm","action_reserve","action_done"],
  "stock.inventory": ["action_start","action_validate"],
  "stock.reordering.rule": ["action_order"],
  "stock.scrap": ["action_done"],
  "mrp.production": ["action_confirm","action_start","action_done","action_post_cost"],
  "mrp.bom": ["recompute_cost"],
  "quality.inspection": ["evaluate"],
  "maintenance.request": ["action_open","action_done"],
  "hr.leave": ["action_confirm","action_done"],
  "hr.payslip": ["action_done"],
  "pos.order": ["action_pay","action_done","action_refund"],
  "pos.session": ["action_close"],
  "account.move": ["action_post"],
  "account.bank.statement": ["action_open","action_done"],
  "res.partner": ["update_stats"],
};
const PRINTABLE = { "sale.order":1, "account.move":1, "purchase.order":1, "stock.picking":1, "stock.inventory":1, "pos.order":1 };
function printDoc(model, id) {
  window.open("/print/" + model + "/" + id, "_blank");
}
function hasMethod(model, m) { return (CUSTOM_METHODS[model] || []).includes(m); }

async function callAction(method, menu) {
  try {
    if (!editingId) return toast("احفظ السجل أولاً", true);
    let res = await rpc(editingModel, method, [editingId]);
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
  const wrap = el("div", { style: "position:fixed;inset:0;background:rgba(20,10,18,.55);display:grid;place-items:center;z-index:300" });
  const card = el("div", { style: "background:var(--card);border-radius:14px;padding:28px 26px;width:340px;box-shadow:0 20px 60px rgba(0,0,0,.4);text-align:center" }, [
    el("div", { style: "font-size:34px;font-weight:800;color:var(--primary);margin-bottom:4px" }, "P"),
    el("h2", { style: "margin:0 0 18px;color:var(--primary-dark)" }, "تسجيل الدخول"),
  ]);
  const user = el("input", { type: "text", placeholder: "اسم المستخدم",
    style: "width:100%;padding:10px 12px;margin-bottom:10px;border:1px solid var(--border);border-radius:8px;font-size:14px" });
  const pass = el("input", { type: "password", placeholder: "كلمة المرور",
    style: "width:100%;padding:10px 12px;margin-bottom:14px;border:1px solid var(--border);border-radius:8px;font-size:14px" });
  const err = el("div", { style: "color:var(--danger);font-size:13px;min-height:18px;margin-bottom:8px" });
  const btn = el("button", { class: "btn primary", style: "width:100%;padding:11px" }, "دخول");
  async function submit() {
    err.textContent = "";
    try {
      const r = await rpcSys("login", { login: user.value.trim(), password: pass.value });
      saveToken(r.token);
      try { localStorage.setItem("pyerp_uid", r.user.id); } catch (e) {}
      location.reload();
    } catch (e) { err.textContent = e.message; }
  }
  btn.onclick = submit;
  pass.onkeydown = (e) => { if (e.key === "Enter") submit(); };
  card.appendChild(user); card.appendChild(pass); card.appendChild(err); card.appendChild(btn);
  wrap.appendChild(card); root.appendChild(wrap);
}

(async function init() {
  if (!AUTH_TOKEN) { showLogin(); return; }
  try {
    const models = await rpcSys("list_models");
    models.forEach(m => modelsCache[m.model] = true);
    try { ALLOWED_APPS = await rpcSys("my_menu"); } catch (e) { ALLOWED_APPS = null; }
    try { window.__uid = +localStorage.getItem("pyerp_uid") || -1; } catch (e) {}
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
