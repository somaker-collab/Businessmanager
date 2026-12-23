import { esc, formatDateTime, formatMoney, formatTime } from "./api.js";
import { renderBarChart, renderHorizontalBars } from "./charts.js";
import { icon } from "./icons.js";

const PLATFORM_LABELS = {
  whatsapp: "WhatsApp",
  instagram: "Instagram",
  facebook: "Facebook",
  manual: "Manual",
  sandbox: "Sandbox",
};

const STATUS_CHIP_MAP = {
  pending_confirmation: "chip-warning",
  accepted: "chip-info",
  processing: "chip-primary",
  ready_for_dispatch: "chip-info",
  shipped: "chip-info",
  out_for_delivery: "chip-primary",
  delivered: "chip-success",
  rejected: "chip-danger",
  cancelled: "chip-muted",
};

export function statusChip(status, label) {
  const cls = STATUS_CHIP_MAP[status] || "chip-muted";
  return `<span class="status-chip ${cls}">${esc(label || status)}</span>`;
}

export function platformChip(platform) {
  const map = {
    whatsapp: "chip-success",
    instagram: "chip-warning",
    facebook: "chip-info",
  };
  return `<span class="status-chip ${map[platform] || "chip-muted"}">${esc(PLATFORM_LABELS[platform] || platform)}</span>`;
}

export function renderHomeView(state) {
  const s = state.summary || {};
  const cur = s.currency || state.profile?.currency || "NPR";
  const kpis = [
    ["Total sales", formatMoney(s.totalSales || 0, cur), "Confirmed & active"],
    ["Today's sales", formatMoney(s.todaySales || 0, cur), "UTC daily total"],
    ["Total orders", String(s.totalOrders || 0), `${s.pendingOrders || 0} pending`],
    ["Pending orders", String(s.pendingOrders || 0), "Awaiting approval"],
    ["Accepted orders", String(s.acceptedOrders || 0), "Ready to prepare"],
    ["Delivered orders", String(s.deliveredOrders || 0), "Completed"],
    ["Total products", String(s.totalProducts || 0), "Active catalog"],
    ["Low-stock", String(s.lowStockProducts || 0), "Needs restock"],
    ["Unread chats", String(s.unreadConversations || 0), "Across channels"],
    ["AI-handled", String(s.aiHandledConversations || 0), "Conversations"],
  ];

  const recentOrders = (s.recentOrders || []).length
    ? (s.recentOrders || [])
        .map(
          (o) => `
        <tr>
          <td><button class="btn btn-ghost btn-sm mono" data-action="open-order" data-id="${esc(o.id)}">${esc(o.orderNumber)}</button></td>
          <td>${esc(o.customerName || "Customer")}</td>
          <td>${platformChip(o.platform)}</td>
          <td>${statusChip(o.status, o.statusLabel)}</td>
          <td class="fw-600">${esc(formatMoney(o.totalAmount, o.currency || cur))}</td>
        </tr>`
        )
        .join("")
    : `<tr><td colspan="5" class="muted">No orders yet. Orders placed via WhatsApp, Instagram, Facebook, or manually will appear here.</td></tr>`;

  const lowStockHtml = (s.lowStockItems || []).length
    ? (s.lowStockItems || [])
        .map(
          (p) => `
        <div class="row-between" style="padding:8px 0;border-bottom:1px solid var(--border);">
          <div>
            <div class="fw-600">${esc(p.name)}</div>
            <div class="text-xs muted">${esc(p.category)} · Threshold: ${esc(p.lowStockThreshold)}</div>
          </div>
          <span class="status-chip ${p.stockQuantity <= 0 ? "chip-danger" : "chip-warning"}">${p.stockQuantity <= 0 ? "Out of stock" : `${p.stockQuantity} left`}</span>
        </div>`
        )
        .join("")
    : `<p class="muted text-sm">All active products are adequately stocked.</p>`;

  const attnHtml = (s.needsAttentionConversations || []).length
    ? (s.needsAttentionConversations || [])
        .map(
          (c) => `
        <div class="row-between" style="padding:8px 0;border-bottom:1px solid var(--border);">
          <div class="flex-1">
            <div class="fw-600">${esc(c.customerName || c.externalCustomerId)}</div>
            <div class="text-xs muted">${esc(c.lastMessage || "Requested human support")}</div>
          </div>
          <button class="btn btn-secondary btn-sm" data-action="goto-conversation" data-id="${esc(c.id)}">Reply</button>
        </div>`
        )
        .join("")
    : `<p class="muted text-sm">No conversations currently waiting for human takeover.</p>`;

  return `
    <div class="stack-lg">
      <div class="row-between">
        <div>
          <h3 class="card-title">Welcome back, ${esc(state.profile?.businessName || "Retailer")}</h3>
          <p class="muted text-sm" style="margin:2px 0 0;">Live metrics computed directly from your store records.</p>
        </div>
        <div class="row-wrap">
          <button class="btn btn-secondary btn-sm" data-action="quick-new-order">${icon("plus", 14)} New order</button>
          <button class="btn btn-primary btn-sm" data-action="quick-new-product">${icon("plus", 14)} Add product</button>
        </div>
      </div>

      <section class="kpi-grid" aria-label="Store statistics">
        ${kpis
          .map(
            ([label, value, meta]) => `
          <div class="kpi-card">
            <span class="kpi-label">${esc(label)}</span>
            <span class="kpi-value">${esc(value)}</span>
            <span class="kpi-meta">${esc(meta)}</span>
          </div>`
          )
          .join("")}
      </section>

      <div class="grid-2">
        <section class="card stack-sm">
          <div class="row-between">
            <h3 class="card-title">Recent orders</h3>
            <button class="btn btn-ghost btn-sm" data-nav="orders">View all</button>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Order</th><th>Customer</th><th>Channel</th><th>Status</th><th>Total</th></tr></thead>
              <tbody>${recentOrders}</tbody>
            </table>
          </div>
        </section>

        <div class="stack-md">
          <section class="card stack-sm">
            <div class="row-between">
              <h3 class="card-title">Low-stock alerts</h3>
              <button class="btn btn-ghost btn-sm" data-nav="products">Manage</button>
            </div>
            <div>${lowStockHtml}</div>
          </section>
          <section class="card stack-sm">
            <div class="row-between">
              <h3 class="card-title">Human handoff queue</h3>
              <button class="btn btn-ghost btn-sm" data-nav="messages">Open inbox</button>
            </div>
            <div>${attnHtml}</div>
          </section>
        </div>
      </div>
    </div>`;
}

export function renderMessagesView(state) {
  const convs = state.conversations || [];
  const active = state.activeConversation;
  const msgs = state.activeMessages || [];
  const customer = state.activeCustomer;
  const custOrders = state.activeCustomerOrders || [];
  const pf = state.inboxPlatform || "all";

  const listHtml = convs.length
    ? convs
        .map((c) => {
          const isActive = active && active.id === c.id;
          return `
            <button class="conv-item ${isActive ? "active" : ""}" data-action="select-conv" data-id="${esc(c.id)}" type="button">
              <div class="row-between">
                <strong class="text-sm">${esc(c.customerName || c.externalCustomerId)}</strong>
                <span class="text-xs muted">${esc(formatTime(c.lastMessageAt))}</span>
              </div>
              <div class="text-xs muted" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
                ${esc(c.lastMessage || "No messages yet")}
              </div>
              <div class="row-wrap" style="margin-top:2px;">
                ${platformChip(c.platform)}
                ${c.humanTakeover ? '<span class="status-chip chip-warning">Human</span>' : c.aiEnabled ? '<span class="status-chip chip-primary">AI On</span>' : '<span class="status-chip chip-muted">AI Off</span>'}
                ${c.unreadCount > 0 ? `<span class="status-chip chip-danger">${c.unreadCount} new</span>` : ""}
              </div>
            </button>`;
        })
        .join("")
    : `<div class="empty-state"><h4>No conversations yet</h4><p>Connect WhatsApp, Instagram, or Facebook in Settings to receive customer messages here.</p></div>`;

  let chatHtml = `<div class="empty-state" style="margin:auto;"><h4>Select a conversation</h4><p>Choose any customer thread to view history, reply manually, or toggle AI handling.</p></div>`;
  if (active) {
    const bubbles = msgs.length
      ? msgs
          .map((m) => {
            const cls =
              m.senderType === "system"
                ? "bubble bubble-system"
                : m.direction === "inbound"
                ? "bubble bubble-in"
                : m.senderType === "ai"
                ? "bubble bubble-ai"
                : "bubble bubble-out";
            const img = m.mediaUrl && m.mediaType === "image" && /^https?:\/\/|^\//.test(m.mediaUrl)
              ? `<img src="${esc(m.mediaUrl)}" alt="attachment" style="max-width:220px;border-radius:8px;display:block;margin-bottom:6px;"/>`
              : "";
            const meta =
              m.senderType === "system"
                ? ""
                : `<div class="bubble-meta">${esc(m.senderType === "ai" ? "Gemini AI" : m.senderType === "human" ? "You" : "Customer")} · ${esc(formatTime(m.timestamp))}${m.deliveryStatus === "failed" ? " · failed" : ""}</div>`;
            return `<div class="${cls}">${img}${esc(m.text)}${meta}</div>`;
          })
          .join("")
      : `<div class="empty-state"><p>No messages in this thread yet.</p></div>`;

    const orderMini = custOrders.length
      ? `<div class="row-wrap" style="padding:6px 14px;border-bottom:1px solid var(--border);background:#fff;font-size:12px;">
          <span class="muted fw-600">Orders:</span>
          ${custOrders.slice(0, 4).map((o) => `<button class="btn btn-ghost btn-sm mono" data-action="open-order" data-id="${esc(o.id)}">${esc(o.orderNumber)} (${esc(o.statusLabel)})</button>`).join("")}
        </div>`
      : "";

    chatHtml = `
      <div class="chat-head">
        <div class="row">
          <button class="icon-btn mobile-only" data-action="close-conv" type="button" aria-label="Back">${icon("back")}</button>
          <div>
            <div class="fw-700">${esc(active.customerName || active.externalCustomerId)}</div>
            <div class="text-xs muted">${esc(customer?.phone || active.externalCustomerId)} · ${esc(PLATFORM_LABELS[active.platform] || active.platform)}</div>
          </div>
        </div>
        <div class="row-wrap">
          <button class="btn ${active.aiEnabled ? "btn-primary" : "btn-secondary"} btn-sm" data-action="toggle-conv-ai" data-id="${esc(active.id)}" data-enabled="${active.aiEnabled ? "false" : "true"}" type="button">
            ${active.aiEnabled ? "AI Enabled (Pause)" : "Enable AI"}
          </button>
          <button class="btn btn-secondary btn-sm" data-action="takeover-conv" data-id="${esc(active.id)}" type="button">
            ${active.humanTakeover ? "Human Active" : "Take over"}
          </button>
          <button class="btn btn-ghost btn-sm" data-action="open-conv-image" data-id="${esc(active.id)}" type="button">${icon("image", 15)}</button>
        </div>
      </div>
      ${orderMini}
      <div id="chatMessagesScroll" class="chat-messages">${bubbles}</div>
      <form id="manualReplyForm" class="chat-composer" data-id="${esc(active.id)}">
        <input id="manualReplyInput" type="text" placeholder="Type a manual reply (pauses AI automatically)..." autocomplete="off" />
        <button class="btn btn-primary" type="submit">${icon("send", 15)} Send</button>
      </form>`;
  }

  return `
    <div class="inbox-layout ${active ? "has-active" : ""}">
      <div class="inbox-list">
        <div class="inbox-list-head">
          <input id="inboxSearch" class="search-input" type="search" placeholder="Search conversations..." value="${esc(state.inboxQuery || "")}" />
          <div class="row-wrap">
            ${["all", "whatsapp", "instagram", "facebook"]
              .map(
                (p) =>
                  `<button class="btn ${pf === p ? "btn-primary" : "btn-secondary"} btn-sm" data-action="filter-inbox-platform" data-platform="${p}" type="button">${p === "all" ? "All" : PLATFORM_LABELS[p]}</button>`
              )
              .join("")}
          </div>
        </div>
        <div class="conv-scroll">${listHtml}</div>
      </div>
      <div class="chat-panel">${chatHtml}</div>
    </div>`;
}

export function renderProductsView(state) {
  const cur = state.profile?.currency || "NPR";
  const products = state.products || [];
  const categories = state.categories || [];
  const statusFilter = state.productStatus || "active";

  const cards = products.length
    ? products
        .map((p) => {
          const thumb = (p.images || [])[0]
            ? `<img class="product-thumb" src="${esc(p.images[0])}" alt="${esc(p.name)}" />`
            : `<div class="product-thumb">${icon("image", 24)}</div>`;
          const priceHtml = p.discountPrice
            ? `<span class="product-price">${esc(formatMoney(p.effectivePrice, cur))}</span><span class="price-strike">${esc(formatMoney(p.price, cur))}</span>`
            : `<span class="product-price">${esc(formatMoney(p.price, cur))}</span>`;
          const stockBadge =
            p.status === "archived"
              ? '<span class="status-chip chip-muted">Archived</span>'
              : p.stockQuantity <= 0
              ? '<span class="status-chip chip-danger">Out of stock</span>'
              : p.isLowStock
              ? `<span class="status-chip chip-warning">Low: ${p.stockQuantity}</span>`
              : `<span class="status-chip chip-success">${p.stockQuantity} in stock</span>`;
          return `
            <article class="product-card">
              ${thumb}
              <div class="product-body">
                <div class="row-between">
                  <span class="text-xs muted fw-600">${esc(p.category)}</span>
                  ${stockBadge}
                </div>
                <div class="fw-700">${esc(p.name)}</div>
                <div>${priceHtml}</div>
                <div class="text-xs muted">
                  ${p.sku ? `SKU: ${esc(p.sku)} · ` : ""}
                  ${(p.sizes || []).length ? `Sizes: ${esc(p.sizes.join(", "))}` : ""}
                  ${!p.available && p.status === "active" ? " · Hidden from AI" : ""}
                </div>
                <div class="row-wrap" style="margin-top:auto;padding-top:6px;">
                  <button class="btn btn-secondary btn-sm flex-1" data-action="edit-product" data-id="${esc(p.id)}" type="button">${icon("edit", 13)} Edit</button>
                  <button class="btn btn-ghost btn-sm" data-action="upload-product-img" data-id="${esc(p.id)}" title="Upload image" type="button">${icon("image", 14)}</button>
                  <button class="btn btn-danger-soft btn-sm" data-action="delete-product" data-id="${esc(p.id)}" title="Archive/delete" type="button">${icon("trash", 14)}</button>
                </div>
              </div>
            </article>`;
        })
        .join("")
    : `<div class="card empty-state"><h4>No products found</h4><p>Add your products with real prices, sizes, colors, and stock so Gemini AI gives accurate answers.</p><button class="btn btn-primary" data-action="new-product" type="button">${icon("plus", 15)} Add first product</button></div>`;

  return `
    <div class="stack-md">
      <div class="toolbar">
        <input id="productSearch" class="search-input" type="search" placeholder="Search name, SKU, size, color..." value="${esc(state.productQuery || "")}" />
        <select id="productCategoryFilter" class="search-input" style="max-width:170px;">
          <option value="all">All categories</option>
          ${categories.map((c) => `<option value="${esc(c.name)}" ${state.productCategory === c.name ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
        </select>
        <select id="productStatusFilter" class="search-input" style="max-width:140px;">
          <option value="active" ${statusFilter === "active" ? "selected" : ""}>Active</option>
          <option value="archived" ${statusFilter === "archived" ? "selected" : ""}>Archived</option>
          <option value="all" ${statusFilter === "all" ? "selected" : ""}>All</option>
        </select>
        <button class="btn btn-secondary btn-sm" data-action="manage-categories" type="button">Categories</button>
        <button class="btn btn-primary btn-sm" data-action="new-product" type="button">${icon("plus", 15)} Add product</button>
      </div>
      <div class="product-grid">${cards}</div>
    </div>`;
}

export function renderOrdersView(state) {
  const cur = state.profile?.currency || "NPR";
  const orders = state.orders || [];
  const statuses = [
    ["all", "All"],
    ["pending_confirmation", "Pending"],
    ["accepted", "Accepted"],
    ["processing", "Processing"],
    ["ready_for_dispatch", "Ready"],
    ["shipped", "Shipped"],
    ["out_for_delivery", "Out for delivery"],
    ["delivered", "Delivered"],
    ["rejected", "Rejected"],
    ["cancelled", "Cancelled"],
  ];

  const rows = orders.length
    ? orders
        .map(
          (o) => `
        <tr>
          <td><button class="btn btn-ghost btn-sm mono fw-700" data-action="open-order" data-id="${esc(o.id)}">${esc(o.orderNumber)}</button></td>
          <td>
            <div class="fw-600">${esc(o.customerName)}</div>
            <div class="text-xs muted">${esc(o.deliveryAddress)}</div>
          </td>
          <td>${platformChip(o.platform)}</td>
          <td class="text-xs">${(o.items || []).map((i) => `${esc(i.productName)} ×${i.quantity}`).join("<br/>")}</td>
          <td class="fw-700">${esc(formatMoney(o.totalAmount, o.currency || cur))}</td>
          <td>${statusChip(o.status, o.statusLabel)}</td>
          <td class="text-xs muted">${esc(formatDateTime(o.createdAt))}</td>
          <td>
            <div class="row-wrap">
              ${o.status === "pending_confirmation"
                ? `<button class="btn btn-primary btn-sm" data-action="accept-order" data-id="${esc(o.id)}">Accept</button>
                   <button class="btn btn-danger-soft btn-sm" data-action="reject-order" data-id="${esc(o.id)}">Reject</button>`
                : `<button class="btn btn-secondary btn-sm" data-action="open-order" data-id="${esc(o.id)}">Manage</button>`}
            </div>
          </td>
        </tr>`
        )
        .join("")
    : `<tr><td colspan="8"><div class="empty-state"><h4>No orders match this filter</h4><p>Orders submitted by customers through AI chat or created manually will appear here.</p></div></td></tr>`;

  return `
    <div class="stack-md">
      <div class="toolbar">
        <input id="orderSearch" class="search-input" type="search" placeholder="Search order ID, customer, address..." value="${esc(state.orderQuery || "")}" />
        <select id="orderPlatformFilter" class="search-input" style="max-width:150px;">
          <option value="all">All channels</option>
          <option value="whatsapp" ${state.orderPlatform === "whatsapp" ? "selected" : ""}>WhatsApp</option>
          <option value="instagram" ${state.orderPlatform === "instagram" ? "selected" : ""}>Instagram</option>
          <option value="facebook" ${state.orderPlatform === "facebook" ? "selected" : ""}>Facebook</option>
          <option value="manual" ${state.orderPlatform === "manual" ? "selected" : ""}>Manual</option>
        </select>
        <button class="btn btn-primary btn-sm" data-action="new-order" type="button">${icon("plus", 15)} Create order</button>
      </div>
      <div class="subtabs">
        ${statuses
          .map(
            ([k, lbl]) =>
              `<button class="subtab ${(state.orderStatus || "all") === k ? "active" : ""}" data-action="filter-order-status" data-status="${k}" type="button">${esc(lbl)}</button>`
          )
          .join("")}
      </div>
      <div class="card" style="padding:0;overflow:hidden;">
        <div class="table-wrap">
          <table>
            <thead><tr><th>Order</th><th>Customer</th><th>Channel</th><th>Items</th><th>Total</th><th>Status</th><th>Placed</th><th>Actions</th></tr></thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      </div>
    </div>`;
}

export function renderAiAssistantView(state) {
  const ai = state.aiSettings?.ai || {};
  const channels = ai.channels || {};
  const k = state.knowledge || {};
  const instructions = state.aiInstructions?.text || "";
  const tab = state.aiTab || "settings";
  const faqs = Array.isArray(k.faqs) ? k.faqs : [];

  let body = "";
  if (tab === "settings") {
    body = `
      <form id="aiSettingsForm" class="card stack-md">
        <div class="row-between">
          <div>
            <h3 class="card-title">Gemini AI Engine</h3>
            <p class="muted text-xs" style="margin:2px 0 0;">Platform-managed key (${state.aiSettings?.platformAiConfigured ? "configured" : "not configured yet"}) · Model: <span class="mono">${esc(state.aiSettings?.model || "gemini-2.5-flash")}</span></p>
          </div>
          <span class="status-chip ${ai.enabled ? "chip-success" : "chip-muted"}">${ai.enabled ? "AI Active" : "AI Disabled"}</span>
        </div>

        <div>
          <div class="toggle-row">
            <div><div class="fw-600">Enable AI assistant</div><div class="text-xs muted">Master switch for automatic customer replies</div></div>
            <label class="switch"><input name="enabled" type="checkbox" ${ai.enabled ? "checked" : ""} /><span class="slider"></span></label>
          </div>
          <div class="toggle-row">
            <div><div class="fw-600">WhatsApp Business AI</div><div class="text-xs muted">Auto-reply to incoming WhatsApp messages</div></div>
            <label class="switch"><input name="ch_whatsapp" type="checkbox" ${channels.whatsapp !== false ? "checked" : ""} /><span class="slider"></span></label>
          </div>
          <div class="toggle-row">
            <div><div class="fw-600">Instagram Messaging AI</div><div class="text-xs muted">Auto-reply to Instagram DMs</div></div>
            <label class="switch"><input name="ch_instagram" type="checkbox" ${channels.instagram !== false ? "checked" : ""} /><span class="slider"></span></label>
          </div>
          <div class="toggle-row">
            <div><div class="fw-600">Facebook Messenger AI</div><div class="text-xs muted">Auto-reply to Facebook Page messages</div></div>
            <label class="switch"><input name="ch_facebook" type="checkbox" ${channels.facebook !== false ? "checked" : ""} /><span class="slider"></span></label>
          </div>
          <div class="toggle-row">
            <div><div class="fw-600">Product recommendations</div><div class="text-xs muted">Allow AI to suggest matching products from catalog</div></div>
            <label class="switch"><input name="enableRecommendations" type="checkbox" ${ai.enableRecommendations !== false ? "checked" : ""} /><span class="slider"></span></label>
          </div>
          <div class="toggle-row">
            <div><div class="fw-600">AI order taking</div><div class="text-xs muted">Collect confirmed orders with backend stock & price checks</div></div>
            <label class="switch"><input name="enableOrderTaking" type="checkbox" ${ai.enableOrderTaking !== false ? "checked" : ""} /><span class="slider"></span></label>
          </div>
          <div class="toggle-row">
            <div><div class="fw-600">Customer support & order tracking</div><div class="text-xs muted">Answer policies and real order status queries</div></div>
            <label class="switch"><input name="enableCustomerSupport" type="checkbox" ${ai.enableCustomerSupport !== false ? "checked" : ""} /><span class="slider"></span></label>
          </div>
          <div class="toggle-row">
            <div><div class="fw-600">Order status customer notifications</div><div class="text-xs muted">Auto-notify customers when you change order status</div></div>
            <label class="switch"><input name="notifyOnStatusChange" type="checkbox" ${state.aiSettings?.settings?.notifyOnStatusChange !== false ? "checked" : ""} /><span class="slider"></span></label>
          </div>
        </div>

        <div class="grid-form">
          <div class="field">
            <label for="aiModeSelect">Reply mode</label>
            <select id="aiModeSelect" name="mode">
              <option value="auto" ${ai.mode !== "manual" ? "selected" : ""}>Automatic reply mode</option>
              <option value="manual" ${ai.mode === "manual" ? "selected" : ""}>Manual reply mode (AI paused)</option>
            </select>
          </div>
          <div class="field">
            <label for="aiLangSelect">Preferred language</label>
            <select id="aiLangSelect" name="preferredLanguage">
              <option value="auto" ${ai.preferredLanguage === "auto" ? "selected" : ""}>Auto-match (English / Nepali / Mixed)</option>
              <option value="en" ${ai.preferredLanguage === "en" ? "selected" : ""}>English</option>
              <option value="ne" ${ai.preferredLanguage === "ne" ? "selected" : ""}>Nepali (नेपाली)</option>
              <option value="mixed" ${ai.preferredLanguage === "mixed" ? "selected" : ""}>Mixed Nepali-English</option>
            </select>
          </div>
        </div>

        <div class="field">
          <label for="aiHandoffMsg">Human handoff message</label>
          <input id="aiHandoffMsg" name="humanHandoffMessage" type="text" value="${esc(ai.humanHandoffMessage || "")}" />
        </div>

        <div class="row-between">
          <span class="text-xs muted">Changes take effect immediately without redeployment.</span>
          <button class="btn btn-primary" type="submit">Save AI settings</button>
        </div>
      </form>`;
  } else if (tab === "instructions") {
    body = `
      <form id="aiInstructionsForm" class="card stack-md">
        <div>
          <h3 class="card-title">Custom AI Instructions</h3>
          <p class="muted text-xs" style="margin:2px 0 0;">Tell the assistant how to represent your store. Global security and anti-hallucination rules are always enforced.</p>
        </div>
        <div class="field">
          <label for="aiInstructionsText">Store assistant behavior</label>
          <textarea id="aiInstructionsText" name="text" rows="10" placeholder="You are the customer assistant for my clothing store...">${esc(instructions)}</textarea>
        </div>
        <div class="row-between">
          <span class="text-xs muted">${state.aiInstructions?.updatedAt ? `Last updated ${formatDateTime(state.aiInstructions.updatedAt)}` : "Using default store instructions"}</span>
          <button class="btn btn-primary" type="submit">Save instructions</button>
        </div>
      </form>`;
  } else if (tab === "knowledge") {
    body = `
      <form id="businessKnowledgeForm" class="card stack-md">
        <div>
          <h3 class="card-title">Business Information & Policies</h3>
          <p class="muted text-xs" style="margin:2px 0 0;">Gemini reads this live knowledge before answering customer questions about delivery, payments, and policies.</p>
        </div>
        <div class="grid-form">
          <div class="field"><label>Business name</label><input name="businessName" value="${esc(k.businessName || "")}" /></div>
          <div class="field"><label>Phone number</label><input name="phone" value="${esc(k.phone || "")}" /></div>
          <div class="field"><label>Location</label><input name="location" value="${esc(k.location || "")}" placeholder="e.g. Station Road, Janakpur" /></div>
          <div class="field"><label>Opening hours</label><input name="openingHours" value="${esc(k.openingHours || "")}" placeholder="Sun-Fri: 10 AM - 7 PM" /></div>
          <div class="field"><label>Default delivery charge (${esc(k.currency || "NPR")})</label><input name="defaultDeliveryCharge" type="number" step="0.01" min="0" value="${esc(k.defaultDeliveryCharge ?? 0)}" /></div>
          <div class="field"><label>Free delivery minimum (0 = disabled)</label><input name="freeDeliveryMinimum" type="number" step="0.01" min="0" value="${esc(k.freeDeliveryMinimum ?? 0)}" /></div>
          <div class="field"><label>Delivery estimate</label><input name="deliveryEstimate" value="${esc(k.deliveryEstimate || "")}" placeholder="e.g. Same day in city, 2-3 days outside" /></div>
          <div class="field"><label>Payment methods</label><input name="paymentMethods" value="${esc(k.paymentMethods || "")}" placeholder="COD, eSewa, Khalti, Fonepay" /></div>
        </div>
        <div class="field"><label>Delivery areas</label><input name="deliveryAreas" value="${esc(k.deliveryAreas || "")}" placeholder="Kathmandu Valley, Janakpur, Birgunj..." /></div>
        <div class="field"><label>Business description</label><textarea name="businessDescription" rows="3">${esc(k.businessDescription || "")}</textarea></div>
        <div class="grid-form">
          <div class="field"><label>Return policy</label><textarea name="returnPolicy" rows="2">${esc(k.returnPolicy || "")}</textarea></div>
          <div class="field"><label>Exchange policy</label><textarea name="exchangePolicy" rows="2">${esc(k.exchangePolicy || "")}</textarea></div>
        </div>
        <div class="grid-form">
          <div class="field"><label>Refund policy</label><textarea name="refundPolicy" rows="2">${esc(k.refundPolicy || "")}</textarea></div>
          <div class="field"><label>Special offers</label><textarea name="specialOffers" rows="2">${esc(k.specialOffers || "")}</textarea></div>
        </div>
        <div class="field"><label>Other business information</label><textarea name="otherInfo" rows="2">${esc(k.otherInfo || "")}</textarea></div>

        <div class="stack-sm">
          <div class="row-between">
            <label class="fw-600 text-sm">Frequently Asked Questions (${faqs.length})</label>
            <button class="btn btn-secondary btn-sm" id="addFaqBtn" type="button">${icon("plus", 14)} Add FAQ</button>
          </div>
          <div id="faqListContainer" class="stack-sm">
            ${faqs
              .map(
                (f, idx) => `
              <div class="card faq-row" style="padding:12px;background:var(--surface-subtle);">
                <div class="stack-xs">
                  <input class="search-input faq-q" type="text" placeholder="Question" value="${esc(f.question || "")}" data-idx="${idx}" />
                  <textarea class="search-input faq-a" rows="2" placeholder="Answer" data-idx="${idx}">${esc(f.answer || "")}</textarea>
                  <div style="text-align:right;"><button class="btn btn-ghost btn-sm" data-action="remove-faq" data-idx="${idx}" type="button">Remove</button></div>
                </div>
              </div>`
              )
              .join("")}
          </div>
        </div>

        <div style="text-align:right;">
          <button class="btn btn-primary" type="submit">Save business knowledge</button>
        </div>
      </form>`;
  } else {
    const history = state.sandboxHistory || [];
    body = `
      <div class="card stack-md">
        <div class="row-between">
          <div>
            <h3 class="card-title">Live AI Sandbox</h3>
            <p class="muted text-xs" style="margin:2px 0 0;">Test how Gemini responds using your live products, prices, instructions, and policies (in English or Nepali).</p>
          </div>
          <button class="btn btn-ghost btn-sm" data-action="clear-sandbox" type="button">Clear</button>
        </div>
        <div id="sandboxMessages" class="sandbox-messages">
          ${history.length
            ? history
                .map(
                  (m) => `
                <div class="bubble ${m.direction === "inbound" ? "bubble-in" : "bubble-ai"}">
                  ${esc(m.text)}
                  ${m.tools?.length ? `<div class="bubble-meta">Tools: ${esc(m.tools.join(", "))}</div>` : ""}
                </div>`
                )
                .join("")
            : `<div class="empty-state"><p>Try asking: <em>"Do you have shoes?"</em> or <em>"जूताको मूल्य कति हो?"</em> or <em>"Delivery charge kati ho?"</em></p></div>`}
        </div>
        <form id="sandboxForm" class="row">
          <input id="sandboxInput" class="search-input flex-1" type="text" placeholder="Ask your store assistant anything..." required />
          <button class="btn btn-primary" type="submit">${icon("send", 15)} Test</button>
        </form>
      </div>`;
  }

  return `
    <div class="stack-md">
      <div class="subtabs">
        <button class="subtab ${tab === "settings" ? "active" : ""}" data-action="ai-tab" data-tab="settings" type="button">AI Settings</button>
        <button class="subtab ${tab === "instructions" ? "active" : ""}" data-action="ai-tab" data-tab="instructions" type="button">Instructions</button>
        <button class="subtab ${tab === "knowledge" ? "active" : ""}" data-action="ai-tab" data-tab="knowledge" type="button">Business Knowledge</button>
        <button class="subtab ${tab === "sandbox" ? "active" : ""}" data-action="ai-tab" data-tab="sandbox" type="button">Test Sandbox</button>
      </div>
      ${body}
    </div>`;
}

export function renderCustomersView(state) {
  const cur = state.profile?.currency || "NPR";
  const customers = state.customers || [];
  const rows = customers.length
    ? customers
        .map(
          (c) => `
        <tr>
          <td>
            <div class="fw-600">${esc(c.name)}</div>
            <div class="text-xs muted mono">${esc(c.externalId)}</div>
          </td>
          <td>${platformChip(c.platform)}</td>
          <td class="text-xs">${esc(c.phone || "—")}</td>
          <td class="text-xs">${esc((c.addresses || [])[0] || "—")}</td>
          <td>${esc(c.totalOrders || 0)}</td>
          <td class="fw-600">${esc(formatMoney(c.totalSpent || 0, cur))}</td>
          <td class="text-xs muted">${esc(formatTime(c.lastMessageAt))}</td>
          <td><button class="btn btn-secondary btn-sm" data-action="open-customer" data-id="${esc(c.id)}">Details</button></td>
        </tr>`
        )
        .join("")
    : `<tr><td colspan="8"><div class="empty-state"><h4>No customers yet</h4><p>Customers are automatically created when they message your store or place an order.</p></div></td></tr>`;

  return `
    <div class="stack-md">
      <div class="toolbar">
        <input id="customerSearch" class="search-input" type="search" placeholder="Search customer name, phone, ID..." value="${esc(state.customerQuery || "")}" />
        <select id="customerPlatformFilter" class="search-input" style="max-width:160px;">
          <option value="all">All platforms</option>
          <option value="whatsapp" ${state.customerPlatform === "whatsapp" ? "selected" : ""}>WhatsApp</option>
          <option value="instagram" ${state.customerPlatform === "instagram" ? "selected" : ""}>Instagram</option>
          <option value="facebook" ${state.customerPlatform === "facebook" ? "selected" : ""}>Facebook</option>
          <option value="manual" ${state.customerPlatform === "manual" ? "selected" : ""}>Manual</option>
        </select>
      </div>
      <div class="card" style="padding:0;overflow:hidden;">
        <div class="table-wrap">
          <table>
            <thead><tr><th>Customer</th><th>Platform</th><th>Phone</th><th>Address</th><th>Orders</th><th>Spent</th><th>Last chat</th><th></th></tr></thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      </div>
    </div>`;
}

export function renderAnalyticsView(state) {
  const a = state.analytics || {};
  const cur = a.currency || state.profile?.currency || "NPR";
  const statusEntries = Object.entries(a.ordersByStatus || {})
    .filter(([, count]) => count > 0)
    .map(([k, v]) => ({ label: k.replace(/_/g, " "), value: v, color: k === "delivered" ? "#067647" : k === "rejected" ? "#b42318" : "#0d7a64" }));
  const platformEntries = Object.entries(a.salesByPlatform || {}).map(([k, v]) => ({
    label: PLATFORM_LABELS[k] || k,
    value: v,
    color: k === "whatsapp" ? "#067647" : k === "instagram" ? "#b54708" : "#175cd3",
  }));

  const topProdRows = (a.topProducts || []).length
    ? (a.topProducts || [])
        .map(
          (p) => `<tr><td class="fw-600">${esc(p.productName)}</td><td>${esc(p.quantitySold)}</td><td class="fw-600">${esc(formatMoney(p.revenue, cur))}</td></tr>`
        )
        .join("")
    : `<tr><td colspan="3" class="muted">No product sales recorded in this range.</td></tr>`;

  return `
    <div class="stack-lg">
      <form id="analyticsFilterForm" class="card row-wrap">
        <div class="field" style="min-width:150px;"><label>From</label><input type="date" name="from" value="${esc(state.analyticsFrom || "")}" /></div>
        <div class="field" style="min-width:150px;"><label>To</label><input type="date" name="to" value="${esc(state.analyticsTo || "")}" /></div>
        <div style="align-self:flex-end;" class="row">
          <button class="btn btn-primary btn-sm" type="submit">Apply filter</button>
          <button class="btn btn-ghost btn-sm" id="analyticsResetBtn" type="button">Reset</button>
        </div>
      </form>

      <div class="kpi-grid">
        <div class="kpi-card"><span class="kpi-label">Total revenue</span><span class="kpi-value">${esc(formatMoney(a.totalRevenue || 0, cur))}</span></div>
        <div class="kpi-card"><span class="kpi-label">Daily revenue</span><span class="kpi-value">${esc(formatMoney(a.dailyRevenue || 0, cur))}</span></div>
        <div class="kpi-card"><span class="kpi-label">Monthly revenue</span><span class="kpi-value">${esc(formatMoney(a.monthlyRevenue || 0, cur))}</span></div>
        <div class="kpi-card"><span class="kpi-label">Conversion rate</span><span class="kpi-value">${esc(a.conversionRate || 0)}%</span><span class="kpi-meta">${a.totalOrders || 0} orders</span></div>
        <div class="kpi-card"><span class="kpi-label">Avg response</span><span class="kpi-value">${esc(a.avgResponseSeconds || 0)}s</span><span class="kpi-meta">AI: ${a.aiHandledConversations || 0} · Human: ${a.humanHandledConversations || 0}</span></div>
      </div>

      <div class="grid-2">
        <section class="card stack-sm">
          <h3 class="card-title">Daily revenue trend</h3>
          ${renderBarChart(a.dailySeries || [], "revenue", "date", cur)}
        </section>
        <section class="card stack-sm">
          <h3 class="card-title">Monthly revenue</h3>
          ${renderBarChart(a.monthlySeries || [], "revenue", "month", cur)}
        </section>
      </div>

      <div class="grid-2">
        <section class="card stack-sm">
          <h3 class="card-title">Sales by social platform</h3>
          ${renderHorizontalBars(platformEntries, cur, true)}
        </section>
        <section class="card stack-sm">
          <h3 class="card-title">Orders by status</h3>
          ${renderHorizontalBars(statusEntries, cur, false)}
        </section>
      </div>

      <section class="card stack-sm">
        <div class="row-between">
          <h3 class="card-title">Most popular products</h3>
          <span class="text-xs muted">Total customers: ${a.totalCustomers || 0} (${a.newCustomers || 0} new in range)</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Product</th><th>Units sold</th><th>Revenue</th></tr></thead>
            <tbody>${topProdRows}</tbody>
          </table>
        </div>
      </section>
    </div>`;
}

export function renderSettingsView(state) {
  const p = state.profile || {};
  const social = state.social?.accounts || {};
  const hooks = state.social?.webhookUrls || {};
  const oauthReady = Boolean(state.social?.oauthConfigured);

  const platformCards = ["whatsapp", "instagram", "facebook"]
    .map((plat) => {
      const acc = social[plat] || {};
      const connected = Boolean(acc.connected);
      const idLabel = plat === "whatsapp" ? "Phone Number ID" : plat === "instagram" ? "Instagram Account ID" : "Facebook Page ID";
      return `
        <div class="card stack-sm">
          <div class="row-between">
            <div>
              <div class="fw-700">${PLATFORM_LABELS[plat]}</div>
              <div class="text-xs muted">${connected ? esc(acc.accountName || acc.accountId) : "Not connected"}</div>
            </div>
            <span class="status-chip ${connected ? "chip-success" : "chip-muted"}">${connected ? "Connected" : "Disconnected"}</span>
          </div>
          ${connected
            ? `<div class="text-xs stack-xs">
                <div><span class="muted">${idLabel}:</span> <span class="mono">${esc(acc.accountId)}</span></div>
                <div><span class="muted">Token:</span> <span class="mono">${esc(acc.tokenPreview)}</span></div>
                <div><span class="muted">Last event:</span> ${esc(formatDateTime(acc.lastEventAt))}</div>
                ${acc.lastError ? `<div class="form-error">${esc(acc.lastError)}</div>` : ""}
              </div>`
            : `<p class="text-xs muted" style="margin:0;">Connect your official ${PLATFORM_LABELS[plat]} API credentials so the AI replies using your own account.</p>`}
          <div class="row-wrap">
            <button class="btn ${connected ? "btn-secondary" : "btn-primary"} btn-sm" data-action="connect-social" data-platform="${plat}" type="button">${connected ? "Update credentials" : "Connect manually"}</button>
            ${connected ? `<button class="btn btn-danger-soft btn-sm" data-action="disconnect-social" data-platform="${plat}" type="button">Disconnect</button>` : ""}
          </div>
        </div>`;
    })
    .join("");

  return `
    <div class="stack-lg">
      <section class="card stack-md">
        <div class="row-between">
          <div>
            <h3 class="card-title">Connected Social Accounts</h3>
            <p class="muted text-xs" style="margin:2px 0 0;">Tokens are encrypted at rest and never exposed to browsers or Android clients.</p>
          </div>
          ${oauthReady ? `<button class="btn btn-primary btn-sm" data-action="start-meta-oauth" type="button">Connect with Meta OAuth</button>` : `<span class="status-chip chip-muted">Manual mode (OAuth env not set)</span>`}
        </div>
        <div class="grid-3">${platformCards}</div>
        <div class="card" style="background:var(--surface-subtle);padding:12px;">
          <div class="fw-600 text-xs" style="margin-bottom:6px;">Webhook Callback URLs (configure in Meta Developer Dashboard)</div>
          <div class="stack-xs text-xs mono">
            <div>WhatsApp: ${esc(hooks.whatsapp || "/api/webhooks/whatsapp")}</div>
            <div>Instagram: ${esc(hooks.instagram || "/api/webhooks/instagram")}</div>
            <div>Facebook: ${esc(hooks.facebook || "/api/webhooks/facebook")}</div>
          </div>
        </div>
      </section>

      <form id="profileSettingsForm" class="card stack-md">
        <h3 class="card-title">Store Profile & Workspace</h3>
        <div class="grid-form">
          <div class="field"><label>Business name</label><input name="businessName" value="${esc(p.businessName || "")}" required /></div>
          <div class="field"><label>Phone number</label><input name="phone" value="${esc(p.phone || "")}" /></div>
          <div class="field"><label>Currency</label><input name="currency" value="${esc(p.currency || "NPR")}" maxlength="8" /></div>
          <div class="field"><label>Timezone</label><input name="timezone" value="${esc(p.timezone || "Asia/Kathmandu")}" /></div>
        </div>
        <div class="text-xs muted">Retailer Workspace ID: <span class="mono fw-600">${esc(p.retailerId || state.retailerId)}</span></div>
        <div style="text-align:right;"><button class="btn btn-primary" type="submit">Save profile</button></div>
      </form>
    </div>`;
}
