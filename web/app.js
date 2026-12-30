import { I18N, STAGE_ORDER } from "./i18n.js";

const state = {
  lang: localStorage.getItem("export_crm_lang") || "zh",
  view: "radar",
  meta: null,
  radar: null,
  products: [],
  bucketFilter: "",
  stageFilter: "",
  searchQuery: "",
  showAllLeads: false,
  activeLead: null,
  draftChannel: "email",
  draftLang: "en",
  draftUseAi: false,
  remindDays: 3,
  lastParsedMissing: [],
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function t(key, vars = {}) {
  const dict = I18N[state.lang] || I18N.en;
  let str = dict[key] !== undefined ? dict[key] : (I18N.en[key] ?? key);
  if (typeof str === "string") {
    for (const [k, v] of Object.entries(vars)) {
      str = str.replaceAll(`{${k}}`, String(v));
    }
  }
  return str;
}

function stageLabel(stage) {
  return (I18N[state.lang]?.stages?.[stage]) || stage;
}

function missingLabel(code) {
  const map = state.meta?.missing_spec_labels || {};
  const entry = map[code];
  if (!entry) return code;
  return entry[state.lang] || entry.en || code;
}

function esc(val) {
  return String(val ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatSilence(lead) {
  if (lead.silence_hours < 48) {
    return `${Math.round(lead.silence_hours)}h`;
  }
  return `${Number(lead.silence_days).toFixed(1)}d`;
}

function formatQuote(lead) {
  if (lead.quote_amount === null || lead.quote_amount === undefined || lead.quote_amount === "") {
    return "-";
  }
  const num = Number(lead.quote_amount);
  return `${lead.quote_currency || "USD"} ${num.toLocaleString("en-US", { maximumFractionDigits: 2 })}`;
}

function formatShortDate(iso) {
  if (!iso) return "";
  return iso.replace("T", " ").replace("Z", " UTC");
}

function showToast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), 2800);
}

async function api(path, options = {}) {
  const resp = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || `HTTP ${resp.status}`);
  }
  return data;
}

function applyTranslations() {
  document.documentElement.lang = state.lang === "zh" ? "zh-CN" : "en";
  $$("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    el.textContent = t(key);
  });
  $$("[data-i18n-placeholder]").forEach((el) => {
    const key = el.getAttribute("data-i18n-placeholder");
    el.setAttribute("placeholder", t(key));
  });
  $("#btn-lang-toggle").textContent = state.lang === "zh" ? "English" : "中文";
  $("#demo-banner-zh").textContent = t("demoSub");
  $("#btn-toggle-all-leads").textContent = state.showAllLeads ? t("showRescueOnly") : t("showAllLeads");

  // Populate stage filter dropdown
  const stageFilter = $("#radar-stage-filter");
  const curStage = stageFilter.value;
  stageFilter.innerHTML = `<option value="">${esc(t("allStages"))}</option>` +
    STAGE_ORDER.map((s) => `<option value="${s}">${esc(stageLabel(s))}</option>`).join("");
  stageFilter.value = curStage;

  // Populate drawer stage selector
  const drawerStage = $("#drawer-stage-select");
  const curDrawerStage = drawerStage.value;
  drawerStage.innerHTML = STAGE_ORDER.map((s) => `<option value="${s}">${esc(stageLabel(s))}</option>`).join("");
  if (curDrawerStage) drawerStage.value = curDrawerStage;
}

async function refreshAll() {
  const [meta, radar, prodRes] = await Promise.all([
    api("/api/meta"),
    api("/api/radar"),
    api("/api/products"),
  ]);
  state.meta = meta;
  state.radar = radar;
  state.products = prodRes.products || [];

  renderMeta();
  renderRadar();
  renderPipeline();
  renderProducts();
  populateSkuSelects();
}

function renderMeta() {
  const meta = state.meta;
  if (!meta) return;
  const banner = $("#demo-banner");
  if (meta.is_demo) {
    banner.classList.remove("hidden");
    $("#demo-banner-text").textContent = meta.demo_disclaimer;
    $("#demo-banner-zh").textContent = t("demoSub");
  } else {
    banner.classList.add("hidden");
  }

  const s = meta.settings || {};
  $("#set-company").value = s.company_name || "";
  $("#set-sender").value = s.sender_name || "";
  $("#set-currency").value = s.default_currency || "USD";
  $("#webhook-token-val").textContent = s.webhook_token || "";

  const origin = window.location.origin;
  const curlCmd =
    `curl -X POST ${origin}/api/webhook/inquiry \\\n` +
    `  -H "Content-Type: application/json" \\\n` +
    `  -H "X-Webhook-Token: ${s.webhook_token || "YOUR_TOKEN"}" \\\n` +
    `  -d '{"name":"Sofia Lind","company":"Baltic Patio AB","email":"sofia@balticpatio.example.com","country":"Sweden","message":"Need 15 sets ALU-PERG-400 CIF Gothenburg by May, 230V RAL 7016"}'`;
  $("#webhook-curl-code").textContent = curlCmd;

  const aiBox = $("#ai-status-box");
  if (meta.ai?.configured) {
    aiBox.textContent = t("aiReady", { model: meta.ai.model });
    aiBox.style.color = "#059669";
  } else {
    aiBox.textContent = t("aiOfflineOnly");
    aiBox.style.color = "#475569";
  }
}

function populateSkuSelects() {
  const opts = `<option value="">${esc(t("noSkuLinked"))}</option>` +
    state.products.map((p) => `<option value="${esc(p.sku)}">${esc(p.sku)} — ${esc(p.name)}</option>`).join("");
  $("#drawer-sku-select").innerHTML = opts;
  $("#paste-sku-select").innerHTML = opts;
  if (state.activeLead) {
    $("#drawer-sku-select").value = state.activeLead.product_sku || "";
  }
}

function renderRadar() {
  const radar = state.radar;
  if (!radar) return;

  $("#radar-subtitle").textContent = t("radarSummary", {
    rescue: radar.rescue_count,
    total: radar.total_leads,
  });

  const c = radar.bucket_counts || {};
  $("#kpi-overdue").textContent = c.overdue_first_reply || 0;
  $("#kpi-day3").textContent = c.day3_quote_check || 0;
  $("#kpi-day7").textContent = c.day7_value_followup || 0;
  $("#kpi-day14").textContent = c.day14_keep_warm || 0;

  $$(".kpi-card").forEach((card) => {
    card.classList.toggle("active", card.dataset.bucket === state.bucketFilter);
  });

  const filterBar = $("#filter-pill-bar");
  if (state.bucketFilter) {
    filterBar.classList.remove("hidden");
    const sample = radar.leads.find((l) => l.radar_bucket === state.bucketFilter);
    const label = sample
      ? (state.lang === "zh" ? sample.radar_label_zh : sample.radar_label_en)
      : state.bucketFilter;
    $("#filter-pill-text").textContent = label;
  } else {
    filterBar.classList.add("hidden");
  }

  let items = state.showAllLeads || state.bucketFilter || state.stageFilter || state.searchQuery
    ? radar.leads
    : radar.rescue_leads;

  if (state.bucketFilter) {
    items = items.filter((l) => l.radar_bucket === state.bucketFilter);
  }
  if (state.stageFilter) {
    items = items.filter((l) => l.stage === state.stageFilter);
  }
  if (state.searchQuery) {
    const q = state.searchQuery.toLowerCase();
    items = items.filter((l) =>
      [l.buyer_name, l.company, l.country, l.email, l.product_sku, l.product_interest, l.destination_port]
        .join(" ")
        .toLowerCase()
        .includes(q)
    );
  }

  const listEl = $("#radar-list");
  if (!items.length) {
    listEl.innerHTML = `<div class="empty-state">${esc(t("emptyLeads"))}</div>`;
    return;
  }

  listEl.innerHTML = items.map((lead) => {
    const badgeClass = `badge-${lead.radar_color || "gray"}`;
    const bucketText = state.lang === "zh" ? lead.radar_label_zh : lead.radar_label_en;
    const actionText = state.lang === "zh" ? lead.radar_action_zh : lead.radar_action_en;
    const dur = formatSilence(lead);
    const sevTag = lead.radar_severity === "critical" ? " · >24h" : "";
    const lc = lead.local_clock || {};
    const clockClass = lc.ok_to_ping ? "clock-ok" : "clock-night";
    const clockText = `${lc.local_time || "--:--"} ${lc.tz_abbr || ""}`.trim();
    const clockIcon = lc.ok_to_ping ? "☀" : "☾";
    const missingHtml = (lead.missing_specs || []).slice(0, 3).map(
      (code) => `<span class="missing-pill">${esc(missingLabel(code))}</span>`
    ).join("");
    const quoteHtml = lead.quote_amount ? `<span class="quote-pill">${esc(formatQuote(lead))}</span>` : "";

    return `
      <article class="lead-card bucket-${esc(lead.radar_bucket)}" data-lead-id="${lead.id}">
        <div>
          <div class="lead-top-row">
            <span class="badge ${esc(badgeClass)}">${esc(bucketText)}${sevTag}</span>
            <span class="stage-pill">${esc(stageLabel(lead.stage))}</span>
            <span class="small muted">${esc(t("silentLabel", { dur }))}</span>
          </div>
          <div class="lead-top-row" style="margin-top:4px;">
            <span class="lead-name">${esc(lead.buyer_name)}</span>
            ${lead.company ? `<span class="lead-company">· ${esc(lead.company)}</span>` : ""}
          </div>
          <div class="lead-meta">
            <span>${esc(lead.country || "Unknown")}</span>
            <span class="clock-pill ${clockClass}" title="${esc(lc.ok_to_ping ? t("clockGood") : t("clockNight"))}">${clockIcon} ${esc(clockText)}</span>
            <span>${esc(lead.channel)}</span>
          </div>
        </div>

        <div class="lead-mid">
          <div class="lead-product">${esc(lead.product_interest || lead.product_sku || "-")}</div>
          <div class="lead-deal-line">
            ${lead.quantity ? `<span>Qty: <strong>${esc(lead.quantity)}</strong></span>` : ""}
            ${(lead.incoterm || lead.destination_port) ? `<span>${esc([lead.incoterm, lead.destination_port].filter(Boolean).join(" "))}</span>` : ""}
            ${quoteHtml}
          </div>
          <div class="lead-action-hint">${esc(actionText)}</div>
          ${missingHtml ? `<div class="pill-wrap">${missingHtml}</div>` : ""}
        </div>

        <div class="lead-right">
          <button class="btn btn-secondary btn-sm btn-open-lead" data-lead-id="${lead.id}">${esc(t("btnDraftOpen"))}</button>
        </div>
      </article>
    `;
  }).join("");
}

function renderPipeline() {
  const radar = state.radar;
  if (!radar) return;
  const board = $("#pipeline-board");
  board.innerHTML = STAGE_ORDER.map((stage) => {
    const colLeads = radar.leads.filter((l) => l.stage === stage);
    const cardsHtml = colLeads.map((l) => {
      const badgeClass = `badge-${l.radar_color || "gray"}`;
      return `
        <div class="pipe-card" data-lead-id="${l.id}">
          <div class="pipe-card-title">${esc(l.buyer_name)}</div>
          <div class="pipe-card-sub">${esc(l.company || l.country || "-")}</div>
          <div class="small" style="margin-bottom:6px;">${esc(l.product_sku || l.product_interest || "-")}</div>
          <div class="pill-wrap">
            <span class="badge ${esc(badgeClass)}">${esc(formatSilence(l))}</span>
            ${l.quote_amount ? `<span class="quote-pill">${esc(formatQuote(l))}</span>` : ""}
          </div>
        </div>
      `;
    }).join("");
    return `
      <div class="pipe-col">
        <div class="pipe-col-head">
          <span>${esc(stageLabel(stage))}</span>
          <span class="pipe-count">${colLeads.length}</span>
        </div>
        ${cardsHtml || `<div class="small muted" style="padding:8px 4px;">—</div>`}
      </div>
    `;
  }).join("");
}

function renderProducts() {
  const grid = $("#products-grid");
  if (!state.products.length) {
    grid.innerHTML = `<div class="empty-state">No Product Fact Sheets yet.</div>`;
    return;
  }
  grid.innerHTML = state.products.map((p) => `
    <article class="product-card">
      <div class="product-card-head">
        <div>
          <span class="sku-tag">${esc(p.sku)}</span>
          <div class="product-name">${esc(p.name)}</div>
          <div class="small muted">${esc(p.category)}</div>
        </div>
        <button class="btn btn-secondary btn-xs btn-edit-product" data-sku="${esc(p.sku)}">${esc(t("btnEdit"))}</button>
      </div>
      <dl class="fact-dl">
        <dt>MOQ</dt><dd>${esc(p.moq || "-")}</dd>
        <dt>Lead Time</dt><dd>${esc(p.lead_time_days || "-")}</dd>
        <dt>Sample</dt><dd>${esc(p.sample_lead_time_days || "-")}</dd>
        <dt>Incoterms</dt><dd>${esc(p.incoterms_supported || "-")}</dd>
        <dt>Certs</dt><dd>${esc(p.certifications || "-")}</dd>
        <dt>Specs</dt><dd>${esc(p.key_specs || "-")}</dd>
      </dl>
      ${p.notes ? `<div class="small muted">${esc(p.notes)}</div>` : ""}
    </article>
  `).join("");
}

async function openLeadDrawer(leadId) {
  const res = await api(`/api/leads/${leadId}`);
  state.activeLead = res.lead;
  renderDrawer();
  $("#drawer-backdrop").classList.remove("hidden");
  $("#lead-drawer").classList.remove("hidden");
  await fetchDraft();
}

function closeLeadDrawer() {
  $("#drawer-backdrop").classList.add("hidden");
  $("#lead-drawer").classList.add("hidden");
  state.activeLead = null;
}

function renderDrawer() {
  const lead = state.activeLead;
  if (!lead) return;

  $("#drawer-buyer-name").textContent = lead.buyer_name;
  $("#drawer-subtitle").textContent = [lead.company, lead.country, lead.channel].filter(Boolean).join(" · ");

  const badge = $("#drawer-bucket-badge");
  badge.className = `badge badge-${lead.radar_color || "gray"}`;
  const bucketText = state.lang === "zh" ? lead.radar_label_zh : lead.radar_label_en;
  badge.textContent = `${bucketText} (${formatSilence(lead)})`;

  const lc = lead.local_clock || {};
  const clockEl = $("#drawer-clock-badge");
  clockEl.className = `clock-pill ${lc.ok_to_ping ? "clock-ok" : "clock-night"}`;
  clockEl.textContent = `${lc.ok_to_ping ? "☀" : "☾"} ${lc.local_time || ""} ${lc.tz_abbr || ""} · ${lc.ok_to_ping ? t("clockGood") : t("clockNight")}`;

  $("#drawer-stage-select").value = lead.stage;
  $("#drawer-sku-select").value = lead.product_sku || "";
  $("#drawer-qty").textContent = lead.quantity || "-";
  $("#drawer-term-port").textContent = [lead.incoterm, lead.destination_port].filter(Boolean).join(" · ") || "-";
  $("#drawer-quote").textContent = formatQuote(lead);
  $("#drawer-contact").textContent = [lead.email, lead.whatsapp].filter(Boolean).join(" / ") || "-";

  const missingBar = $("#drawer-missing-bar");
  const missing = lead.missing_specs || [];
  if (missing.length) {
    missingBar.classList.remove("hidden");
    $("#drawer-missing-pills").innerHTML = missing
      .map((code) => `<span class="missing-pill">${esc(missingLabel(code))}</span>`)
      .join("");
  } else {
    missingBar.classList.add("hidden");
  }

  $("#drawer-raw-inquiry").textContent = lead.raw_inquiry || "(No raw inquiry text stored)";

  const events = lead.timeline || [];
  $("#timeline-count").textContent = `${events.length}`;
  $("#drawer-timeline").innerHTML = events.map((ev) => `
    <div class="timeline-item">
      <div class="timeline-meta">
        <span><strong>${esc(ev.event_type)}</strong>${ev.channel ? ` · ${esc(ev.channel)}` : ""}</span>
        <span>${esc(formatShortDate(ev.created_at))}</span>
      </div>
      <div class="timeline-summary">${esc(ev.summary)} ${ev.quote_amount ? `<span class="quote-pill">${esc(ev.quote_currency)} ${Number(ev.quote_amount).toLocaleString()}</span>` : ""}</div>
      ${ev.body ? `<div class="timeline-body">${esc(ev.body)}</div>` : ""}
    </div>
  `).join("");
}

async function fetchDraft() {
  if (!state.activeLead) return;
  const lead = state.activeLead;
  const res = await api(`/api/leads/${lead.id}/draft`, {
    method: "POST",
    body: JSON.stringify({
      channel: state.draftChannel,
      language: state.draftLang,
      use_ai: state.draftUseAi,
      product_sku: $("#drawer-sku-select").value || lead.product_sku,
    }),
  });
  const d = res.draft;
  $("#draft-engine-badge").textContent = d.engine;
  $("#draft-subject-wrap").classList.toggle("hidden", d.channel === "whatsapp");
  $("#draft-subject").value = d.subject || "";
  $("#draft-body").value = d.body || "";

  const facts = d.grounded_facts || [];
  $("#draft-grounded-list").innerHTML = facts.length
    ? facts.map((f) => `<li>${esc(f)}</li>`).join("")
    : `<li class="muted">${esc(t("noSkuLinked"))}</li>`;

  const warnings = d.warnings || [];
  const warnWrap = $("#draft-warnings-wrap");
  if (warnings.length) {
    warnWrap.classList.remove("hidden");
    $("#draft-warnings-list").innerHTML = warnings.map((w) => `<li>${esc(w)}</li>`).join("");
  } else {
    warnWrap.classList.add("hidden");
  }
}

function switchView(viewName) {
  state.view = viewName;
  $$(".nav-tab").forEach((btn) => btn.classList.toggle("active", btn.dataset.view === viewName));
  $$(".view").forEach((sec) => sec.classList.toggle("active", sec.id === `view-${viewName}`));
}

function openPasteModal() {
  $("#paste-lead-form").reset();
  $("#paste-raw-text").value = "";
  $("#paste-missing-pills").innerHTML = "";
  $("#paste-missing-summary").textContent = "";
  state.lastParsedMissing = [];
  $("#modal-backdrop").classList.remove("hidden");
  $("#paste-modal").classList.remove("hidden");
}

function closeModals() {
  $("#modal-backdrop").classList.add("hidden");
  $("#paste-modal").classList.add("hidden");
  $("#product-modal").classList.add("hidden");
}

function openProductModal(sku = null) {
  const form = $("#product-form");
  form.reset();
  if (sku) {
    const prod = state.products.find((p) => p.sku === sku);
    if (prod) {
      for (const [k, v] of Object.entries(prod)) {
        const input = form.elements.namedItem(k);
        if (input) input.value = v || "";
      }
    }
  }
  $("#modal-backdrop").classList.remove("hidden");
  $("#product-modal").classList.remove("hidden");
}

async function runPasteParse() {
  const rawText = $("#paste-raw-text").value.trim();
  if (!rawText) return;
  const res = await api("/api/parse", {
    method: "POST",
    body: JSON.stringify({ raw_text: rawText }),
  });
  const p = res.parsed;
  const form = $("#paste-lead-form");
  const fields = [
    "buyer_name", "company", "email", "whatsapp", "country", "timezone",
    "product_sku", "product_interest", "quantity", "incoterm",
    "destination_port", "target_delivery", "specs_summary",
  ];
  fields.forEach((f) => {
    const el = form.elements.namedItem(f);
    if (el) el.value = p[f] || "";
  });
  state.lastParsedMissing = p.missing_specs || [];
  $("#paste-missing-summary").textContent = state.lastParsedMissing.length
    ? `${t("missingSpecsTitle")} ${state.lastParsedMissing.length}`
    : "All core quote specs detected";
  $("#paste-missing-pills").innerHTML = state.lastParsedMissing
    .map((code) => `<span class="missing-pill">${esc(missingLabel(code))}</span>`)
    .join("");
}

function bindEvents() {
  $$(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  $("#btn-lang-toggle").addEventListener("click", () => {
    state.lang = state.lang === "zh" ? "en" : "zh";
    localStorage.setItem("export_crm_lang", state.lang);
    applyTranslations();
    renderMeta();
    renderRadar();
    renderPipeline();
    renderProducts();
    if (state.activeLead) renderDrawer();
  });

  // KPI filter clicks
  $$(".kpi-card").forEach((card) => {
    card.addEventListener("click", () => {
      const b = card.dataset.bucket;
      state.bucketFilter = state.bucketFilter === b ? "" : b;
      renderRadar();
    });
  });

  $("#btn-clear-bucket").addEventListener("click", () => {
    state.bucketFilter = "";
    renderRadar();
  });

  $("#radar-search").addEventListener("input", (e) => {
    state.searchQuery = e.target.value.trim();
    renderRadar();
  });

  $("#radar-stage-filter").addEventListener("change", (e) => {
    state.stageFilter = e.target.value;
    renderRadar();
  });

  $("#btn-toggle-all-leads").addEventListener("click", () => {
    state.showAllLeads = !state.showAllLeads;
    $("#btn-toggle-all-leads").textContent = state.showAllLeads ? t("showRescueOnly") : t("showAllLeads");
    renderRadar();
  });

  // Open lead drawer from radar list or pipeline board
  $("#radar-list").addEventListener("click", (e) => {
    const target = e.target.closest("[data-lead-id]");
    if (target) openLeadDrawer(Number(target.dataset.leadId));
  });
  $("#pipeline-board").addEventListener("click", (e) => {
    const target = e.target.closest("[data-lead-id]");
    if (target) openLeadDrawer(Number(target.dataset.leadId));
  });

  $("#btn-close-drawer").addEventListener("click", closeLeadDrawer);
  $("#drawer-backdrop").addEventListener("click", closeLeadDrawer);

  // Drawer stage & SKU changes
  $("#drawer-stage-select").addEventListener("change", async (e) => {
    if (!state.activeLead) return;
    const res = await api(`/api/leads/${state.activeLead.id}`, {
      method: "PATCH",
      body: JSON.stringify({ stage: e.target.value }),
    });
    state.activeLead = res.lead;
    renderDrawer();
    await refreshAll();
    await fetchDraft();
    showToast(t("toastSaved"));
  });

  $("#drawer-sku-select").addEventListener("change", async (e) => {
    if (!state.activeLead) return;
    const res = await api(`/api/leads/${state.activeLead.id}`, {
      method: "PATCH",
      body: JSON.stringify({ product_sku: e.target.value }),
    });
    state.activeLead = res.lead;
    renderDrawer();
    await refreshAll();
    await fetchDraft();
  });

  // Drafter controls
  $("#draft-channel-group").addEventListener("click", (e) => {
    const btn = e.target.closest(".seg-btn");
    if (!btn) return;
    state.draftChannel = btn.dataset.channel;
    $$("#draft-channel-group .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
    fetchDraft();
  });

  $("#draft-lang-group").addEventListener("click", (e) => {
    const btn = e.target.closest(".seg-btn");
    if (!btn) return;
    state.draftLang = btn.dataset.lang;
    $$("#draft-lang-group .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
    fetchDraft();
  });

  $("#draft-use-ai").addEventListener("change", (e) => {
    state.draftUseAi = e.target.checked;
    fetchDraft();
  });

  $("#btn-regenerate-draft").addEventListener("click", fetchDraft);

  $("#btn-copy-draft").addEventListener("click", async () => {
    const subj = $("#draft-subject").value.trim();
    const body = $("#draft-body").value.trim();
    const full = state.draftChannel === "email" && subj ? `Subject: ${subj}\n\n${body}` : body;
    try {
      await navigator.clipboard.writeText(full);
    } catch (_) {
      const ta = $("#draft-body");
      ta.select();
      document.execCommand("copy");
    }
    showToast(t("toastCopied"));
  });

  $("#btn-mark-followed").addEventListener("click", async () => {
    if (!state.activeLead) return;
    const body = $("#draft-body").value.trim();
    const subj = $("#draft-subject").value.trim();
    const summary = state.draftChannel === "email" && subj
      ? `Email sent: ${subj}`
      : `WhatsApp follow-up sent`;
    const res = await api(`/api/leads/${state.activeLead.id}/mark-followed-up`, {
      method: "POST",
      body: JSON.stringify({
        channel: state.draftChannel,
        summary,
        body,
        remind_in_days: 3,
      }),
    });
    state.activeLead = res.lead;
    renderDrawer();
    await refreshAll();
    showToast(t("toastFollowed"));
  });

  // Quick log
  $("#remind-chips").addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip) return;
    state.remindDays = Number(chip.dataset.days);
    $$("#remind-chips .chip").forEach((c) => c.classList.toggle("active", c === chip));
  });

  $("#quick-log-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.activeLead) return;
    const summary = $("#log-summary").value.trim();
    if (!summary) return;
    const quoteAmt = $("#log-quote-amount").value;
    const res = await api(`/api/leads/${state.activeLead.id}/events`, {
      method: "POST",
      body: JSON.stringify({
        event_type: $("#log-event-type").value,
        summary,
        quote_amount: quoteAmt ? Number(quoteAmt) : null,
        quote_currency: $("#log-quote-currency").value || "USD",
        remind_in_days: state.remindDays > 0 ? state.remindDays : null,
      }),
    });
    state.activeLead = res.lead;
    $("#log-summary").value = "";
    $("#log-quote-amount").value = "";
    renderDrawer();
    await refreshAll();
    showToast(t("toastSaved"));
  });

  // Paste-to-Lead Modal
  $("#btn-open-paste").addEventListener("click", openPasteModal);
  $("#btn-close-paste").addEventListener("click", closeModals);
  $("#btn-cancel-paste").addEventListener("click", closeModals);
  $("#modal-backdrop").addEventListener("click", closeModals);

  $("#btn-load-sample-paste").addEventListener("click", async () => {
    $("#paste-raw-text").value =
      "From: Daniel Novak <d.novak@alpinemodular.example.com>\n" +
      "Subject: Inquiry for 25 sets Aluminum Louvered Pergola 4x3m\n" +
      "WhatsApp: +49 555-0148\n\n" +
      "Hi,\n" +
      "We are preparing a Q2 commercial terrace project in Hamburg, Germany. " +
      "Could you quote 25 sets of ALU-PERG-400 in RAL 7016 with 230V CE motors? " +
      "Please advise MOQ and lead time.\n\n" +
      "Best regards,\nDaniel Novak\nAlpine Modular GmbH";
    await runPasteParse();
  });

  $("#btn-run-parse").addEventListener("click", runPasteParse);

  $("#btn-save-paste").addEventListener("click", async () => {
    const form = $("#paste-lead-form");
    if (!form.reportValidity()) return;
    const data = Object.fromEntries(new FormData(form).entries());
    data.raw_inquiry = $("#paste-raw-text").value.trim();
    const res = await api("/api/leads", {
      method: "POST",
      body: JSON.stringify(data),
    });
    closeModals();
    await refreshAll();
    await openLeadDrawer(res.lead.id);
    showToast(t("toastSaved"));
  });

  // Product Fact Sheet Modal
  $("#btn-new-product").addEventListener("click", () => openProductModal(null));
  $("#btn-close-product").addEventListener("click", closeModals);
  $("#btn-cancel-product").addEventListener("click", closeModals);
  $("#products-grid").addEventListener("click", (e) => {
    const btn = e.target.closest(".btn-edit-product");
    if (btn) openProductModal(btn.dataset.sku);
  });
  $("#btn-save-product").addEventListener("click", async () => {
    const form = $("#product-form");
    if (!form.reportValidity()) return;
    const data = Object.fromEntries(new FormData(form).entries());
    await api("/api/products", {
      method: "POST",
      body: JSON.stringify(data),
    });
    closeModals();
    await refreshAll();
    showToast(t("toastSaved"));
  });

  // Integrations: Webhook & CSV & Settings
  $("#btn-copy-token").addEventListener("click", async () => {
    await navigator.clipboard.writeText($("#webhook-token-val").textContent).catch(() => {});
    showToast(t("toastCopied"));
  });
  $("#btn-copy-curl").addEventListener("click", async () => {
    await navigator.clipboard.writeText($("#webhook-curl-code").textContent).catch(() => {});
    showToast(t("toastCopied"));
  });
  $("#btn-test-webhook").addEventListener("click", async () => {
    const token = state.meta?.settings?.webhook_token || "";
    const res = await api("/api/webhook/inquiry", {
      method: "POST",
      headers: { "X-Webhook-Token": token },
      body: JSON.stringify({
        name: "Sofia Lind",
        company: "Baltic Patio AB",
        email: "sofia@balticpatio.example.com",
        country: "Sweden",
        message: "Need 15 sets ALU-PERG-400 CIF Gothenburg by May, 230V RAL 7016",
      }),
    });
    await refreshAll();
    showToast(res.deduplicated ? t("toastWebhookDup") : t("toastWebhookOk"));
  });

  $("#csv-file-input").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    $("#csv-paste-input").value = await file.text();
  });

  $("#btn-import-csv").addEventListener("click", async () => {
    const csvText = $("#csv-paste-input").value.trim();
    if (!csvText) return;
    const res = await api("/api/import/csv", {
      method: "POST",
      body: JSON.stringify({ csv_text: csvText }),
    });
    $("#csv-import-status").textContent = `Created: ${res.created_count}, Duplicates skipped: ${res.skipped_duplicates}, Errors: ${res.error_count}`;
    await refreshAll();
    showToast(t("toastSaved"));
  });

  $("#btn-save-settings").addEventListener("click", async () => {
    await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        company_name: $("#set-company").value,
        sender_name: $("#set-sender").value,
        default_currency: $("#set-currency").value,
      }),
    });
    await refreshAll();
    showToast(t("toastSaved"));
  });
}

async function boot() {
  applyTranslations();
  bindEvents();
  await refreshAll();
}

boot().catch((err) => {
  console.error(err);
  showToast(err.message);
});
