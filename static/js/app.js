import { apiRequest, esc, formatDateTime, formatMoney, setAuthTokenProvider, toast } from "./api.js";
import {
  cleanupRealtimeListeners,
  firebaseGetIdToken,
  firebaseSignIn,
  firebaseSignOut,
  firebaseSignUp,
  initFirebaseClient,
  isFirebaseAuthReady,
  subscribeRetailerRealtime,
} from "./firebase-client.js";
import { icon } from "./icons.js";
import {
  renderAiAssistantView,
  renderAnalyticsView,
  renderCustomersView,
  renderHomeView,
  renderMessagesView,
  renderOrdersView,
  renderProductsView,
  renderSettingsView,
  statusChip,
} from "./views.js";

const NAV_ITEMS = [
  { id: "home", label: "Home", subtitle: "Business overview", icon: "home" },
  { id: "messages", label: "Messages", subtitle: "Unified social inbox", icon: "messages" },
  { id: "products", label: "Products", subtitle: "Catalog & inventory", icon: "products" },
  { id: "orders", label: "Orders", subtitle: "Approval & tracking", icon: "orders" },
  { id: "ai", label: "AI Assistant", subtitle: "Gemini settings & knowledge", icon: "ai" },
  { id: "customers", label: "Customers", subtitle: "Customer directory", icon: "customers" },
  { id: "analytics", label: "Analytics", subtitle: "Sales & performance", icon: "analytics" },
  { id: "settings", label: "Settings", subtitle: "Social accounts & workspace", icon: "settings" },
];

const state = {
  publicConfig: null,
  route: "home",
  authMode: "login",
  devToken: sessionStorage.getItem("rf_dev_token") || "",
  retailerId: "",
  profile: null,
  summary: null,
  conversations: [],
  activeConversation: null,
  activeMessages: [],
  activeCustomer: null,
  activeCustomerOrders: [],
  inboxPlatform: "all",
  inboxQuery: "",
  products: [],
  categories: [],
  productQuery: "",
  productCategory: "all",
  productStatus: "active",
  orders: [],
  orderStatus: "all",
  orderPlatform: "all",
  orderQuery: "",
  aiTab: "settings",
  aiSettings: null,
  aiInstructions: null,
  knowledge: null,
  sandboxHistory: [],
  customers: [],
  customerQuery: "",
  customerPlatform: "all",
  analytics: null,
  analyticsFrom: "",
  analyticsTo: "",
  social: null,
  pollTimer: null,
  realtimeActive: false,
};

setAuthTokenProvider(async () => {
  if (isFirebaseAuthReady()) {
    const t = await firebaseGetIdToken();
    if (t) return t;
  }
  return state.devToken || "";
});

// ---- DOM Helpers ----
const $ = (id) => document.getElementById(id);

function showModal(title, html) {
  $("modalTitle").textContent = title;
  $("modalBody").innerHTML = html;
  $("modalBackdrop").classList.remove("hidden");
}

function hideModal() {
  $("modalBackdrop").classList.add("hidden");
  $("modalBody").innerHTML = "";
}

function openMoreDrawer() {
  $("moreDrawerBackdrop").classList.remove("hidden");
  $("moreDrawer").classList.remove("hidden");
}

function closeMoreDrawer() {
  $("moreDrawerBackdrop").classList.add("hidden");
  $("moreDrawer").classList.add("hidden");
}

function updateNetworkBanner() {
  const banner = $("networkBanner");
  const dot = $("sidebarSyncDot");
  const lbl = $("sidebarSyncLabel");
  if (!navigator.onLine) {
    banner.classList.remove("hidden");
    $("networkBannerText").textContent = "You are offline. Changes cannot sync until you reconnect.";
    dot?.classList.add("offline");
    if (lbl) lbl.textContent = "Offline";
  } else {
    banner.classList.add("hidden");
    dot?.classList.remove("offline");
    if (lbl) lbl.textContent = state.realtimeActive ? "Firebase Live" : "Synced";
  }
}

// ---- Navigation Rendering ----
function renderNavChrome() {
  const unread = state.summary?.unreadConversations || 0;
  const pending = state.summary?.pendingOrders || 0;

  $("sidebarNav").innerHTML = NAV_ITEMS.map((item) => {
    const badge = item.id === "messages" && unread > 0 ? unread : item.id === "orders" && pending > 0 ? pending : 0;
    return `
      <button class="nav-item ${state.route === item.id ? "active" : ""}" data-nav="${item.id}" type="button">
        ${icon(item.icon, 18)}
        <span>${esc(item.label)}</span>
        ${badge ? `<span class="nav-badge">${badge}</span>` : ""}
      </button>`;
  }).join("");

  const mobileTabs = NAV_ITEMS.slice(0, 4);
  const moreActive = !mobileTabs.some((t) => t.id === state.route);
  $("bottomNav").innerHTML =
    mobileTabs
      .map((item) => {
        const badge = item.id === "messages" && unread > 0 ? unread : item.id === "orders" && pending > 0 ? pending : 0;
        return `
          <button class="bottom-tab ${state.route === item.id ? "active" : ""}" data-nav="${item.id}" type="button">
            ${badge ? `<span class="bottom-badge">${badge}</span>` : ""}
            ${icon(item.icon, 20)}
            <span>${esc(item.label)}</span>
          </button>`;
      })
      .join("") +
    `<button class="bottom-tab ${moreActive ? "active" : ""}" id="bottomMoreBtn" type="button">
      ${icon("more", 20)}
      <span>More</span>
    </button>`;

  $("drawerNavList").innerHTML = NAV_ITEMS.map(
    (item) => `
      <button class="nav-item ${state.route === item.id ? "active" : ""}" data-nav="${item.id}" type="button">
        ${icon(item.icon, 18)}
        <span>${esc(item.label)}</span>
      </button>`
  ).join("");

  const meta = NAV_ITEMS.find((i) => i.id === state.route) || NAV_ITEMS[0];
  $("pageTitle").textContent = meta.label;
  $("pageSubtitle").textContent = meta.subtitle;

  const storeName = state.profile?.businessName || "My Store";
  $("sidebarStoreName").textContent = storeName;
  $("drawerStoreName").textContent = storeName;
  $("sidebarRetailerId").textContent = state.retailerId || "Workspace";
  $("drawerRetailerId").textContent = state.retailerId || "";

  const aiBadge = $("aiHeaderBadge");
  const aiOn = state.aiSettings?.ai?.enabled !== false;
  const aiConf = state.publicConfig?.aiConfigured;
  aiBadge.textContent = !aiConf ? "AI Key Needed" : aiOn ? "AI Active" : "AI Paused";
  aiBadge.className = `status-chip ${!aiConf ? "chip-warning" : aiOn ? "chip-success" : "chip-muted"}`;

  $("bottomMoreBtn")?.addEventListener("click", openMoreDrawer);
}

// ---- Data Loading ----
async function loadRouteData(route = state.route) {
  try {
    if (route === "home") {
      state.summary = await apiRequest("/api/dashboard/summary");
    } else if (route === "messages") {
      const qs = new URLSearchParams();
      if (state.inboxPlatform !== "all") qs.set("platform", state.inboxPlatform);
      if (state.inboxQuery) qs.set("q", state.inboxQuery);
      const res = await apiRequest(`/api/conversations?${qs}`);
      state.conversations = res.conversations || [];
      if (state.activeConversation) {
        const detail = await apiRequest(`/api/conversations/${state.activeConversation.id}`);
        state.activeConversation = detail.conversation;
        state.activeMessages = detail.messages || [];
        state.activeCustomer = detail.customer;
        state.activeCustomerOrders = detail.orders || [];
      }
    } else if (route === "products") {
      const qs = new URLSearchParams({ status: state.productStatus });
      if (state.productQuery) qs.set("q", state.productQuery);
      if (state.productCategory !== "all") qs.set("category", state.productCategory);
      const [prodRes, catRes] = await Promise.all([
        apiRequest(`/api/products?${qs}`),
        apiRequest("/api/categories"),
      ]);
      state.products = prodRes.products || [];
      state.categories = catRes.categories || [];
    } else if (route === "orders") {
      const qs = new URLSearchParams();
      if (state.orderStatus !== "all") qs.set("status", state.orderStatus);
      if (state.orderPlatform !== "all") qs.set("platform", state.orderPlatform);
      if (state.orderQuery) qs.set("q", state.orderQuery);
      const res = await apiRequest(`/api/orders?${qs}`);
      state.orders = res.orders || [];
    } else if (route === "ai") {
      const [sRes, iRes, kRes] = await Promise.all([
        apiRequest("/api/ai-settings"),
        apiRequest("/api/ai-instructions"),
        apiRequest("/api/business-knowledge"),
      ]);
      state.aiSettings = sRes;
      state.aiInstructions = iRes.instructions;
      state.knowledge = kRes.knowledge;
    } else if (route === "customers") {
      const qs = new URLSearchParams();
      if (state.customerQuery) qs.set("q", state.customerQuery);
      if (state.customerPlatform !== "all") qs.set("platform", state.customerPlatform);
      const res = await apiRequest(`/api/customers?${qs}`);
      state.customers = res.customers || [];
    } else if (route === "analytics") {
      const qs = new URLSearchParams();
      if (state.analyticsFrom) qs.set("from", state.analyticsFrom);
      if (state.analyticsTo) qs.set("to", state.analyticsTo);
      state.analytics = await apiRequest(`/api/analytics?${qs}`);
    } else if (route === "settings") {
      const [profRes, socRes] = await Promise.all([
        apiRequest("/api/profile"),
        apiRequest("/api/social/accounts"),
      ]);
      state.profile = profRes.profile;
      state.social = socRes;
    }
  } catch (err) {
    if (err.status === 401) {
      showAuth();
      return;
    }
    toast(err.message || "Failed to load data", "error");
  }
  renderActiveView();
}

function renderActiveView() {
  renderNavChrome();
  const main = $("mainContent");
  switch (state.route) {
    case "home":
      main.innerHTML = renderHomeView(state);
      break;
    case "messages":
      main.innerHTML = renderMessagesView(state);
      bindMessagesEvents();
      const scroll = $("chatMessagesScroll");
      if (scroll) scroll.scrollTop = scroll.scrollHeight;
      break;
    case "products":
      main.innerHTML = renderProductsView(state);
      bindProductsEvents();
      break;
    case "orders":
      main.innerHTML = renderOrdersView(state);
      bindOrdersEvents();
      break;
    case "ai":
      main.innerHTML = renderAiAssistantView(state);
      bindAiEvents();
      break;
    case "customers":
      main.innerHTML = renderCustomersView(state);
      bindCustomersEvents();
      break;
    case "analytics":
      main.innerHTML = renderAnalyticsView(state);
      bindAnalyticsEvents();
      break;
    case "settings":
      main.innerHTML = renderSettingsView(state);
      bindSettingsEvents();
      break;
    default:
      main.innerHTML = renderHomeView(state);
  }
}

async function navigate(route, skipHash = false) {
  if (!NAV_ITEMS.some((i) => i.id === route)) route = "home";
  state.route = route;
  closeMoreDrawer();
  if (!skipHash) window.location.hash = route;
  await loadRouteData(route);
}

// ---- Modals & CRUD Workflows ----
function openProductModal(product = null) {
  const isEdit = Boolean(product);
  const variantsJson = product?.variants || [];
  showModal(
    isEdit ? "Edit product" : "Add product",
    `<form id="productModalForm" class="stack-md">
      <div class="field"><label>Product name *</label><input name="name" required value="${esc(product?.name || "")}" placeholder="e.g. Nike Air Running Shoes"/></div>
      <div class="field"><label>Description</label><textarea name="description" rows="2">${esc(product?.description || "")}</textarea></div>
      <div class="grid-form">
        <div class="field"><label>Regular price (${esc(state.profile?.currency || "NPR")}) *</label><input name="price" type="number" step="0.01" min="0.01" required value="${esc(product?.price ?? "")}"/></div>
        <div class="field"><label>Discount price (optional)</label><input name="discountPrice" type="number" step="0.01" min="0" value="${esc(product?.discountPrice ?? "")}"/></div>
        <div class="field"><label>Category</label><input name="category" list="catSuggestions" value="${esc(product?.category || "General")}"/>
          <datalist id="catSuggestions">${(state.categories || []).map((c) => `<option value="${esc(c.name)}">`).join("")}</datalist>
        </div>
        <div class="field"><label>SKU</label><input name="sku" value="${esc(product?.sku || "")}"/></div>
        <div class="field"><label>Stock quantity (if no variants)</label><input name="stockQuantity" type="number" min="0" value="${esc(product?.stockQuantity ?? 10)}"/></div>
        <div class="field"><label>Low-stock alert threshold</label><input name="lowStockThreshold" type="number" min="0" value="${esc(product?.lowStockThreshold ?? 5)}"/></div>
        <div class="field"><label>Sizes (comma-separated)</label><input name="sizes" placeholder="e.g. 7, 8, 9, 10" value="${esc((product?.sizes || []).join(", "))}"/></div>
        <div class="field"><label>Colors (comma-separated)</label><input name="colors" placeholder="e.g. Black, White" value="${esc((product?.colors || []).join(", "))}"/></div>
      </div>
      <div class="field"><label>Image URLs (one per line, or upload after saving)</label><textarea name="images" rows="2" placeholder="https://...">${esc((product?.images || []).join("\n"))}</textarea></div>
      <div class="field">
        <div class="row-between">
          <label>Variants (optional per-size/color stock)</label>
          <button class="btn btn-secondary btn-sm" id="addVariantRowBtn" type="button">${icon("plus", 13)} Add variant</button>
        </div>
        <div id="variantRows" class="stack-xs">
          ${variantsJson
            .map(
              (v) => `
            <div class="row variant-row">
              <input class="search-input v-size" placeholder="Size" value="${esc(v.size || "")}" />
              <input class="search-input v-color" placeholder="Color" value="${esc(v.color || "")}" />
              <input class="search-input v-stock" type="number" min="0" placeholder="Stock" value="${esc(v.stockQuantity ?? 0)}" />
              <input class="search-input v-price" type="number" step="0.01" placeholder="Price" value="${esc(v.price ?? "")}" />
              <button class="icon-btn remove-var-btn" type="button">${icon("close", 14)}</button>
            </div>`
            )
            .join("")}
        </div>
      </div>
      <div class="toggle-row" style="border:0;">
        <div><div class="fw-600">Available for sale & AI replies</div></div>
        <label class="switch"><input name="available" type="checkbox" ${product?.available !== false ? "checked" : ""}/><span class="slider"></span></label>
      </div>
      <div class="row-between">
        <button class="btn btn-secondary" type="button" id="cancelModalBtn">Cancel</button>
        <button class="btn btn-primary" type="submit">${isEdit ? "Save changes" : "Create product"}</button>
      </div>
    </form>`
  );

  $("cancelModalBtn")?.addEventListener("click", hideModal);
  const attachRemove = () => {
    document.querySelectorAll(".remove-var-btn").forEach((btn) => {
      btn.onclick = () => btn.closest(".variant-row")?.remove();
    });
  };
  attachRemove();
  $("addVariantRowBtn")?.addEventListener("click", () => {
    const row = document.createElement("div");
    row.className = "row variant-row";
    row.innerHTML = `
      <input class="search-input v-size" placeholder="Size" />
      <input class="search-input v-color" placeholder="Color" />
      <input class="search-input v-stock" type="number" min="0" value="0" placeholder="Stock" />
      <input class="search-input v-price" type="number" step="0.01" placeholder="Price" />
      <button class="icon-btn remove-var-btn" type="button">${icon("close", 14)}</button>`;
    $("variantRows").appendChild(row);
    attachRemove();
  });

  $("productModalForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const variants = [...document.querySelectorAll(".variant-row")]
      .map((row) => ({
        size: row.querySelector(".v-size").value.trim(),
        color: row.querySelector(".v-color").value.trim(),
        stockQuantity: Number(row.querySelector(".v-stock").value || 0),
        price: row.querySelector(".v-price").value ? Number(row.querySelector(".v-price").value) : null,
      }))
      .filter((v) => v.size || v.color);

    const payload = {
      name: fd.get("name"),
      description: fd.get("description"),
      price: Number(fd.get("price")),
      discountPrice: fd.get("discountPrice") ? Number(fd.get("discountPrice")) : null,
      category: fd.get("category") || "General",
      sku: fd.get("sku"),
      stockQuantity: Number(fd.get("stockQuantity") || 0),
      lowStockThreshold: Number(fd.get("lowStockThreshold") || 5),
      sizes: fd.get("sizes"),
      colors: fd.get("colors"),
      images: String(fd.get("images") || "").split("\n").map((s) => s.trim()).filter(Boolean),
      variants,
      available: fd.get("available") === "on",
    };

    try {
      if (isEdit) {
        await apiRequest(`/api/products/${product.id}`, { method: "PUT", body: payload });
        toast("Product updated", "success");
      } else {
        await apiRequest("/api/products", { method: "POST", body: payload });
        toast("Product added", "success");
      }
      hideModal();
      await loadRouteData(state.route);
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

function openCategoriesModal() {
  showModal(
    "Manage categories",
    `<div class="stack-md">
      <form id="newCategoryForm" class="row">
        <input class="search-input flex-1" name="name" placeholder="New category name" required />
        <button class="btn btn-primary btn-sm" type="submit">Add</button>
      </form>
      <div class="stack-xs">
        ${(state.categories || []).length
          ? state.categories
              .map(
                (c) => `
              <div class="row-between" style="padding:8px 10px;border:1px solid var(--border);border-radius:8px;">
                <span class="fw-600">${esc(c.name)}</span>
                <button class="btn btn-danger-soft btn-sm" data-del-cat="${esc(c.id)}" type="button">Delete</button>
              </div>`
              )
              .join("")
          : '<p class="muted text-sm">No categories added yet.</p>'}
      </div>
    </div>`
  );
  $("newCategoryForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await apiRequest("/api/categories", { method: "POST", body: { name: fd.get("name") } });
      const res = await apiRequest("/api/categories");
      state.categories = res.categories || [];
      toast("Category created", "success");
      openCategoriesModal();
      if (state.route === "products") renderActiveView();
    } catch (err) {
      toast(err.message, "error");
    }
  });
  document.querySelectorAll("[data-del-cat]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await apiRequest(`/api/categories/${btn.dataset.delCat}`, { method: "DELETE" });
        const res = await apiRequest("/api/categories");
        state.categories = res.categories || [];
        openCategoriesModal();
        if (state.route === "products") renderActiveView();
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
}

function openUploadImageModal(productId) {
  showModal(
    "Upload product image",
    `<form id="imgUploadForm" class="stack-md">
      <div class="field">
        <label>Select image (JPEG, PNG, WebP, GIF · max 5 MB)</label>
        <input type="file" name="image" accept="image/jpeg,image/png,image/webp,image/gif" required />
      </div>
      <div class="row-between">
        <button class="btn btn-secondary" type="button" id="cancelUploadBtn">Cancel</button>
        <button class="btn btn-primary" type="submit">Upload image</button>
      </div>
    </form>`
  );
  $("cancelUploadBtn").onclick = hideModal;
  $("imgUploadForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await apiRequest(`/api/products/${productId}/images`, { method: "POST", body: fd });
      toast("Image uploaded", "success");
      hideModal();
      await loadRouteData("products");
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

async function openOrderModal(orderId) {
  try {
    const { order, history, notifications } = await apiRequest(`/api/orders/${orderId}`);
    const cur = order.currency || state.profile?.currency || "NPR";
    const itemsHtml = (order.items || [])
      .map(
        (i) => `<tr><td>${esc(i.productName)} ${i.size ? `(${esc(i.size)})` : ""} ${i.color ? esc(i.color) : ""}</td><td>${i.quantity}</td><td>${esc(formatMoney(i.unitPrice, cur))}</td><td class="fw-600">${esc(formatMoney(i.lineTotal, cur))}</td></tr>`
      )
      .join("");
    const histHtml = (history || [])
      .map((h) => `<div class="text-xs" style="padding:6px 0;border-bottom:1px solid var(--border);"><strong>${esc(h.toStatusLabel)}</strong> · ${esc(h.note)} <span class="muted">(${esc(formatDateTime(h.timestamp))})</span></div>`)
      .join("");
    const notifHtml = (notifications || [])
      .map((n) => `<div class="text-xs" style="padding:4px 0;"><span class="status-chip ${n.status === "sent" ? "chip-success" : n.status === "failed" ? "chip-danger" : "chip-muted"}">${esc(n.status)}</span> ${esc(n.platform)} — ${esc(n.error || n.message)}</div>`)
      .join("");

    const nextBtns = (order.allowedNextStatuses || [])
      .map((st) => {
        if (st === "rejected") {
          return `<button class="btn btn-danger-soft btn-sm" data-modal-reject="${esc(order.id)}">Reject order</button>`;
        }
        return `<button class="btn ${st === "accepted" || st === "delivered" ? "btn-primary" : "btn-secondary"} btn-sm" data-modal-status="${st}" data-order="${esc(order.id)}">Mark ${esc(st.replace(/_/g, " "))}</button>`;
      })
      .join("");

    showModal(
      `Order ${order.orderNumber}`,
      `<div class="stack-md">
        <div class="row-between">
          ${statusChip(order.status, order.statusLabel)}
          <span class="text-xs muted">Placed ${esc(formatDateTime(order.createdAt))}</span>
        </div>
        <div class="grid-form text-sm">
          <div><div class="muted text-xs">Customer</div><div class="fw-600">${esc(order.customerName)}</div><div>${esc(order.customerPhone || "—")}</div></div>
          <div><div class="muted text-xs">Delivery address</div><div>${esc(order.deliveryAddress)}</div><div class="text-xs muted">Payment: ${esc(order.paymentMethod)}</div></div>
        </div>
        ${order.rejectionReason ? `<div class="form-error">Reason: ${esc(order.rejectionReason)}</div>` : ""}
        <div class="table-wrap"><table><thead><tr><th>Item</th><th>Qty</th><th>Price</th><th>Total</th></tr></thead><tbody>${itemsHtml}</tbody></table></div>
        <div class="stack-xs text-sm" style="text-align:right;">
          <div>Subtotal: <strong>${esc(formatMoney(order.subtotal, cur))}</strong></div>
          <div>Delivery: <strong>${esc(formatMoney(order.deliveryCharge, cur))}</strong></div>
          <div style="font-size:16px;">Total: <strong>${esc(formatMoney(order.totalAmount, cur))}</strong></div>
        </div>
        ${nextBtns ? `<div class="row-wrap">${nextBtns}</div>` : ""}
        <div>
          <div class="fw-600 text-xs muted" style="margin-bottom:4px;">Status history</div>
          ${histHtml || '<p class="muted text-xs">No history.</p>'}
        </div>
        ${notifHtml ? `<div><div class="fw-600 text-xs muted" style="margin-bottom:4px;">Notification log</div>${notifHtml}</div>` : ""}
      </div>`
    );

    document.querySelectorAll("[data-modal-status]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          const res = await apiRequest(`/api/orders/${btn.dataset.order}/status`, {
            method: "POST",
            body: { status: btn.dataset.modalStatus },
          });
          toast(`Order updated to ${res.order.statusLabel}`, "success");
          openOrderModal(order.id);
          await loadRouteData(state.route);
        } catch (err) {
          toast(err.message, "error");
        }
      };
    });
    document.querySelectorAll("[data-modal-reject]").forEach((btn) => {
      btn.onclick = () => openRejectModal(btn.dataset.modalReject);
    });
  } catch (err) {
    toast(err.message, "error");
  }
}

function openRejectModal(orderId) {
  showModal(
    "Reject order",
    `<form id="rejectOrderForm" class="stack-md">
      <div class="field">
        <label>Rejection reason (sent to customer)</label>
        <textarea name="reason" required placeholder="e.g. Size 9 is temporarily out of stock."></textarea>
      </div>
      <div class="row-between">
        <button class="btn btn-secondary" type="button" id="cancelRejectBtn">Cancel</button>
        <button class="btn btn-danger" type="submit">Reject & restore stock</button>
      </div>
    </form>`
  );
  $("cancelRejectBtn").onclick = hideModal;
  $("rejectOrderForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await apiRequest(`/api/orders/${orderId}/reject`, { method: "POST", body: { reason: fd.get("reason") } });
      toast("Order rejected & inventory restored", "success");
      hideModal();
      await loadRouteData(state.route);
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

async function openNewOrderModal() {
  if (!state.products.length) {
    const res = await apiRequest("/api/products?status=active");
    state.products = res.products || [];
  }
  const prodOpts = state.products
    .filter((p) => p.available && p.stockQuantity > 0)
    .map((p) => `<option value="${esc(p.id)}">${esc(p.name)} — ${esc(formatMoney(p.effectivePrice, state.profile?.currency || "NPR"))} (${p.stockQuantity} left)</option>`)
    .join("");
  showModal(
    "Create manual order",
    prodOpts
      ? `<form id="newOrderForm" class="stack-md">
          <div class="field"><label>Product *</label><select name="productId" required>${prodOpts}</select></div>
          <div class="grid-form">
            <div class="field"><label>Quantity *</label><input name="quantity" type="number" min="1" value="1" required/></div>
            <div class="field"><label>Payment method</label><input name="paymentMethod" value="Cash on Delivery"/></div>
            <div class="field"><label>Size (if applicable)</label><input name="size" placeholder="e.g. 9"/></div>
            <div class="field"><label>Color (if applicable)</label><input name="color" placeholder="e.g. Black"/></div>
            <div class="field"><label>Customer name *</label><input name="customerName" required/></div>
            <div class="field"><label>Phone</label><input name="customerPhone"/></div>
          </div>
          <div class="field"><label>Delivery address *</label><input name="deliveryAddress" required/></div>
          <div class="field"><label>Notes</label><input name="notes"/></div>
          <div class="row-between">
            <button class="btn btn-secondary" type="button" id="cancelOrderBtn">Cancel</button>
            <button class="btn btn-primary" type="submit">Submit order</button>
          </div>
        </form>`
      : `<div class="empty-state"><h4>No available products</h4><p>Add an in-stock product before creating an order.</p></div>`
  );
  $("cancelOrderBtn")?.addEventListener("click", hideModal);
  $("newOrderForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const res = await apiRequest("/api/orders", {
        method: "POST",
        body: {
          customerName: fd.get("customerName"),
          customerPhone: fd.get("customerPhone"),
          deliveryAddress: fd.get("deliveryAddress"),
          paymentMethod: fd.get("paymentMethod"),
          notes: fd.get("notes"),
          platform: "manual",
          items: [{ productId: fd.get("productId"), quantity: Number(fd.get("quantity")), size: fd.get("size"), color: fd.get("color") }],
        },
      });
      toast(`Order ${res.order.orderNumber} created`, "success");
      hideModal();
      await loadRouteData(state.route);
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

async function openCustomerModal(customerId) {
  try {
    const { customer, orders } = await apiRequest(`/api/customers/${customerId}`);
    showModal(
      customer.name,
      `<form id="customerEditForm" class="stack-md">
        <div class="grid-form">
          <div class="field"><label>Name</label><input name="name" value="${esc(customer.name)}"/></div>
          <div class="field"><label>Phone</label><input name="phone" value="${esc(customer.phone || "")}"/></div>
          <div class="field"><label>Email</label><input name="email" type="email" value="${esc(customer.email || "")}"/></div>
          <div class="field"><label>Platform ID</label><input disabled value="${esc(customer.externalId)}"/></div>
        </div>
        <div class="field"><label>Customer notes</label><textarea name="notes" rows="3">${esc(customer.notes || "")}</textarea></div>
        <div class="text-sm"><strong>Total orders:</strong> ${customer.totalOrders || 0} · <strong>Total spent:</strong> ${esc(formatMoney(customer.totalSpent || 0, state.profile?.currency || "NPR"))}</div>
        ${orders.length ? `<div class="stack-xs"><div class="fw-600 text-xs muted">Order history</div>${orders.map((o) => `<div class="row-between text-xs"><span>${esc(o.orderNumber)} — ${esc(o.statusLabel)}</span><strong>${esc(formatMoney(o.totalAmount, o.currency))}</strong></div>`).join("")}</div>` : ""}
        <div class="row-between">
          <button class="btn btn-secondary" type="button" id="cancelCustBtn">Close</button>
          <button class="btn btn-primary" type="submit">Save customer</button>
        </div>
      </form>`
    );
    $("cancelCustBtn").onclick = hideModal;
    $("customerEditForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      await apiRequest(`/api/customers/${customerId}`, {
        method: "PUT",
        body: { name: fd.get("name"), phone: fd.get("phone"), email: fd.get("email"), notes: fd.get("notes") },
      });
      toast("Customer updated", "success");
      hideModal();
      await loadRouteData("customers");
    });
  } catch (err) {
    toast(err.message, "error");
  }
}

function openSocialConnectModal(platform) {
  const idLabel = platform === "whatsapp" ? "Phone Number ID" : platform === "instagram" ? "Instagram Account ID" : "Facebook Page ID";
  showModal(
    `Connect ${platform.charAt(0).toUpperCase() + platform.slice(1)}`,
    `<form id="socialConnectForm" class="stack-md">
      <div class="field"><label>${idLabel} *</label><input name="accountId" required placeholder="Official Meta account/page ID"/></div>
      <div class="field"><label>Account display name</label><input name="accountName" placeholder="e.g. Janakpur Fashion Store"/></div>
      <div class="field"><label>Long-lived access token *</label><input name="accessToken" type="password" required placeholder="Encrypted securely on backend"/></div>
      ${platform === "whatsapp" ? `<div class="field"><label>WhatsApp Business Account ID</label><input name="businessAccountId"/></div><div class="field"><label>Display phone number</label><input name="displayPhoneNumber" placeholder="+977 ..."/></div>` : ""}
      ${platform === "instagram" ? `<div class="field"><label>Instagram username</label><input name="username" placeholder="@yourstore"/></div>` : ""}
      <div class="row-between">
        <button class="btn btn-secondary" type="button" id="cancelSocialBtn">Cancel</button>
        <button class="btn btn-primary" type="submit">Save & connect</button>
      </div>
    </form>`
  );
  $("cancelSocialBtn").onclick = hideModal;
  $("socialConnectForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await apiRequest(`/api/social/accounts/${platform}/connect`, {
        method: "POST",
        body: Object.fromEntries(fd.entries()),
      });
      toast(`${platform} connected securely`, "success");
      hideModal();
      await loadRouteData("settings");
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

// ---- View-Specific Event Binders ----
function bindMessagesEvents() {
  $("inboxSearch")?.addEventListener("input", (e) => {
    state.inboxQuery = e.target.value;
    clearTimeout(window._inboxSearchT);
    window._inboxSearchT = setTimeout(() => loadRouteData("messages"), 250);
  });
  document.querySelectorAll("[data-action='filter-inbox-platform']").forEach((b) => {
    b.onclick = () => {
      state.inboxPlatform = b.dataset.platform;
      loadRouteData("messages");
    };
  });
  document.querySelectorAll("[data-action='select-conv']").forEach((b) => {
    b.onclick = async () => {
      try {
        const res = await apiRequest(`/api/conversations/${b.dataset.id}?markRead=true`);
        state.activeConversation = res.conversation;
        state.activeMessages = res.messages || [];
        state.activeCustomer = res.customer;
        state.activeCustomerOrders = res.orders || [];
        renderActiveView();
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
  document.querySelector("[data-action='close-conv']")?.addEventListener("click", () => {
    state.activeConversation = null;
    renderActiveView();
  });
  document.querySelector("[data-action='toggle-conv-ai']")?.addEventListener("click", async (e) => {
    const id = e.currentTarget.dataset.id;
    const enabled = e.currentTarget.dataset.enabled === "true";
    const res = await apiRequest(`/api/conversations/${id}/ai-toggle`, { method: "POST", body: { enabled } });
    state.activeConversation = res.conversation;
    toast(enabled ? "AI re-enabled for this chat" : "AI paused for this chat", "success");
    await loadRouteData("messages");
  });
  document.querySelector("[data-action='takeover-conv']")?.addEventListener("click", async (e) => {
    const id = e.currentTarget.dataset.id;
    const res = await apiRequest(`/api/conversations/${id}/takeover`, { method: "POST", body: { takeover: true } });
    state.activeConversation = res.conversation;
    toast("You took over this conversation. AI is paused.", "success");
    await loadRouteData("messages");
  });
  document.querySelector("[data-action='open-conv-image']")?.addEventListener("click", (e) => {
    const id = e.currentTarget.dataset.id;
    showModal(
      "Send image URL",
      `<form id="sendImgForm" class="stack-md">
        <div class="field"><label>HTTPS Image URL</label><input name="imageUrl" type="url" required placeholder="https://..."/></div>
        <div class="field"><label>Caption (optional)</label><input name="text"/></div>
        <button class="btn btn-primary" type="submit">Send image</button>
      </form>`
    );
    $("sendImgForm").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      try {
        await apiRequest(`/api/conversations/${id}/messages`, {
          method: "POST",
          body: { imageUrl: fd.get("imageUrl"), text: fd.get("text"), pauseAi: true },
        });
        hideModal();
        toast("Image sent", "success");
        await loadRouteData("messages");
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
  $("manualReplyForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = e.target.dataset.id;
    const input = $("manualReplyInput");
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    try {
      const res = await apiRequest(`/api/conversations/${id}/messages`, {
        method: "POST",
        body: { text, pauseAi: true },
      });
      if (res.deliveryStatus === "failed") {
        toast(`Saved locally; delivery failed: ${res.error}`, "error");
      }
      await loadRouteData("messages");
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

function bindProductsEvents() {
  $("productSearch")?.addEventListener("input", (e) => {
    state.productQuery = e.target.value;
    clearTimeout(window._prodSearchT);
    window._prodSearchT = setTimeout(() => loadRouteData("products"), 250);
  });
  $("productCategoryFilter")?.addEventListener("change", (e) => {
    state.productCategory = e.target.value;
    loadRouteData("products");
  });
  $("productStatusFilter")?.addEventListener("change", (e) => {
    state.productStatus = e.target.value;
    loadRouteData("products");
  });
  document.querySelectorAll("[data-action='new-product']").forEach((b) => (b.onclick = () => openProductModal(null)));
  document.querySelector("[data-action='manage-categories']")?.addEventListener("click", openCategoriesModal);
  document.querySelectorAll("[data-action='edit-product']").forEach((b) => {
    b.onclick = () => openProductModal(state.products.find((p) => p.id === b.dataset.id));
  });
  document.querySelectorAll("[data-action='upload-product-img']").forEach((b) => {
    b.onclick = () => openUploadImageModal(b.dataset.id);
  });
  document.querySelectorAll("[data-action='delete-product']").forEach((b) => {
    b.onclick = async () => {
      if (!confirm("Archive this product? (It will be hidden from customers & AI.)")) return;
      try {
        await apiRequest(`/api/products/${b.dataset.id}`, { method: "DELETE" });
        toast("Product archived", "success");
        await loadRouteData("products");
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
}

function bindOrdersEvents() {
  $("orderSearch")?.addEventListener("input", (e) => {
    state.orderQuery = e.target.value;
    clearTimeout(window._ordSearchT);
    window._ordSearchT = setTimeout(() => loadRouteData("orders"), 250);
  });
  $("orderPlatformFilter")?.addEventListener("change", (e) => {
    state.orderPlatform = e.target.value;
    loadRouteData("orders");
  });
  document.querySelectorAll("[data-action='filter-order-status']").forEach((b) => {
    b.onclick = () => {
      state.orderStatus = b.dataset.status;
      loadRouteData("orders");
    };
  });
  document.querySelector("[data-action='new-order']")?.addEventListener("click", openNewOrderModal);
  document.querySelectorAll("[data-action='accept-order']").forEach((b) => {
    b.onclick = async () => {
      try {
        await apiRequest(`/api/orders/${b.dataset.id}/accept`, { method: "POST", body: {} });
        toast("Order accepted", "success");
        await loadRouteData("orders");
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
  document.querySelectorAll("[data-action='reject-order']").forEach((b) => {
    b.onclick = () => openRejectModal(b.dataset.id);
  });
}

function bindAiEvents() {
  document.querySelectorAll("[data-action='ai-tab']").forEach((b) => {
    b.onclick = () => {
      state.aiTab = b.dataset.tab;
      renderActiveView();
    };
  });
  $("aiSettingsForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const res = await apiRequest("/api/ai-settings", {
        method: "PUT",
        body: {
          enabled: fd.get("enabled") === "on",
          mode: fd.get("mode"),
          preferredLanguage: fd.get("preferredLanguage"),
          humanHandoffMessage: fd.get("humanHandoffMessage"),
          enableRecommendations: fd.get("enableRecommendations") === "on",
          enableOrderTaking: fd.get("enableOrderTaking") === "on",
          enableCustomerSupport: fd.get("enableCustomerSupport") === "on",
          notifyOnStatusChange: fd.get("notifyOnStatusChange") === "on",
          channels: {
            whatsapp: fd.get("ch_whatsapp") === "on",
            instagram: fd.get("ch_instagram") === "on",
            facebook: fd.get("ch_facebook") === "on",
          },
        },
      });
      state.aiSettings = { ...state.aiSettings, settings: res.settings, ai: res.ai };
      toast("AI settings saved", "success");
      renderActiveView();
    } catch (err) {
      toast(err.message, "error");
    }
  });
  $("aiInstructionsForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const res = await apiRequest("/api/ai-instructions", { method: "PUT", body: { text: fd.get("text") } });
      state.aiInstructions = res.instructions;
      toast("AI instructions updated immediately", "success");
      renderActiveView();
    } catch (err) {
      toast(err.message, "error");
    }
  });
  $("addFaqBtn")?.addEventListener("click", () => {
    state.knowledge = state.knowledge || { faqs: [] };
    state.knowledge.faqs = [...(state.knowledge.faqs || []), { question: "", answer: "" }];
    renderActiveView();
  });
  document.querySelectorAll("[data-action='remove-faq']").forEach((btn) => {
    btn.onclick = () => {
      const idx = Number(btn.dataset.idx);
      state.knowledge.faqs.splice(idx, 1);
      renderActiveView();
    };
  });
  $("businessKnowledgeForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const faqs = [...document.querySelectorAll(".faq-row")].map((row) => ({
      question: row.querySelector(".faq-q").value.trim(),
      answer: row.querySelector(".faq-a").value.trim(),
    }));
    const payload = Object.fromEntries(fd.entries());
    payload.faqs = faqs;
    try {
      const res = await apiRequest("/api/business-knowledge", { method: "PUT", body: payload });
      state.knowledge = res.knowledge;
      toast("Business knowledge saved", "success");
      renderActiveView();
    } catch (err) {
      toast(err.message, "error");
    }
  });
  document.querySelector("[data-action='clear-sandbox']")?.addEventListener("click", () => {
    state.sandboxHistory = [];
    renderActiveView();
  });
  $("sandboxForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const inp = $("sandboxInput");
    const msg = inp.value.trim();
    if (!msg) return;
    inp.value = "";
    state.sandboxHistory.push({ direction: "inbound", text: msg });
    renderActiveView();
    try {
      const res = await apiRequest("/api/ai/test", {
        method: "POST",
        body: { message: msg, history: state.sandboxHistory.slice(-12) },
      });
      state.sandboxHistory.push({
        direction: "outbound",
        text: res.reply,
        tools: (res.toolCalls || []).map((t) => t.name),
      });
      renderActiveView();
      const box = $("sandboxMessages");
      if (box) box.scrollTop = box.scrollHeight;
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

function bindCustomersEvents() {
  $("customerSearch")?.addEventListener("input", (e) => {
    state.customerQuery = e.target.value;
    clearTimeout(window._custSearchT);
    window._custSearchT = setTimeout(() => loadRouteData("customers"), 250);
  });
  $("customerPlatformFilter")?.addEventListener("change", (e) => {
    state.customerPlatform = e.target.value;
    loadRouteData("customers");
  });
  document.querySelectorAll("[data-action='open-customer']").forEach((b) => {
    b.onclick = () => openCustomerModal(b.dataset.id);
  });
}

function bindAnalyticsEvents() {
  $("analyticsFilterForm")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    state.analyticsFrom = fd.get("from");
    state.analyticsTo = fd.get("to");
    loadRouteData("analytics");
  });
  $("analyticsResetBtn")?.addEventListener("click", () => {
    state.analyticsFrom = "";
    state.analyticsTo = "";
    loadRouteData("analytics");
  });
}

function bindSettingsEvents() {
  document.querySelectorAll("[data-action='connect-social']").forEach((b) => {
    b.onclick = () => openSocialConnectModal(b.dataset.platform);
  });
  document.querySelectorAll("[data-action='disconnect-social']").forEach((b) => {
    b.onclick = async () => {
      if (!confirm(`Disconnect ${b.dataset.platform}?`)) return;
      try {
        await apiRequest(`/api/social/accounts/${b.dataset.platform}`, { method: "DELETE" });
        toast("Account disconnected", "success");
        await loadRouteData("settings");
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
  document.querySelector("[data-action='start-meta-oauth']")?.addEventListener("click", async () => {
    try {
      const res = await apiRequest("/api/social/oauth/start");
      window.location.href = res.url;
    } catch (err) {
      toast(err.message, "error");
    }
  });
  $("profileSettingsForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const res = await apiRequest("/api/profile", { method: "PUT", body: Object.fromEntries(fd.entries()) });
      state.profile = res.profile;
      toast("Store profile updated", "success");
      renderNavChrome();
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

// ---- Global Delegated Clicks ----
document.addEventListener("click", (e) => {
  const navBtn = e.target.closest("[data-nav]");
  if (navBtn) {
    navigate(navBtn.dataset.nav);
    return;
  }
  const openOrderBtn = e.target.closest("[data-action='open-order']");
  if (openOrderBtn) {
    openOrderModal(openOrderBtn.dataset.id);
    return;
  }
  const gotoConvBtn = e.target.closest("[data-action='goto-conversation']");
  if (gotoConvBtn) {
    state.route = "messages";
    apiRequest(`/api/conversations/${gotoConvBtn.dataset.id}?markRead=true`)
      .then((res) => {
        state.activeConversation = res.conversation;
        state.activeMessages = res.messages || [];
        state.activeCustomer = res.customer;
        state.activeCustomerOrders = res.orders || [];
        loadRouteData("messages");
      })
      .catch((err) => toast(err.message, "error"));
    return;
  }
  if (e.target.closest("[data-action='quick-new-product']")) {
    openProductModal(null);
    return;
  }
  if (e.target.closest("[data-action='quick-new-order']")) {
    openNewOrderModal();
  }
});

// ---- Auth & Boot ----
function setAuthMode(mode) {
  state.authMode = mode;
  const isReg = mode === "register";
  $("authTabLogin").classList.toggle("active", !isReg);
  $("authTabRegister").classList.toggle("active", isReg);
  $("authBusinessGroup").classList.toggle("hidden", !isReg);
  $("authPhoneGroup").classList.toggle("hidden", !isReg);
  $("authSubmitBtn").textContent = isReg ? "Create store workspace" : "Sign in";
  $("authError").classList.add("hidden");
}

function showAuth() {
  cleanupRealtimeListeners();
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
  $("appShell").classList.add("hidden");
  $("authView").classList.remove("hidden");
  const cfg = state.publicConfig;
  $("authNotice").textContent = cfg?.firebase?.enabled
    ? "Secured by Firebase Authentication & per-retailer database isolation."
    : cfg?.allowDevAuth
    ? "Local development authentication mode active (ALLOW_DEV_AUTH=true)."
    : "Configure Firebase Web Auth credentials in .env to enable browser sign-in.";
}

async function enterApp(userPayload) {
  state.retailerId = userPayload.retailerId;
  state.profile = userPayload.profile;
  $("authView").classList.add("hidden");
  $("appShell").classList.remove("hidden");

  try {
    state.aiSettings = await apiRequest("/api/ai-settings");
  } catch {
    // ignore
  }

  // Try Firebase RTDB live listeners; fall back to light polling
  const refreshDebounced = () => {
    clearTimeout(window._rtRefreshT);
    window._rtRefreshT = setTimeout(() => {
      if (navigator.onLine && !document.hidden) loadRouteData(state.route);
    }, 400);
  };
  state.realtimeActive = subscribeRetailerRealtime(state.retailerId, {
    onOrders: refreshDebounced,
    onConversations: refreshDebounced,
    onProducts: refreshDebounced,
    onInventory: refreshDebounced,
    onCustomers: refreshDebounced,
    onSocialStatus: refreshDebounced,
  });
  updateNetworkBanner();

  if (state.pollTimer) clearInterval(state.pollTimer);
  if (!state.realtimeActive) {
    state.pollTimer = setInterval(() => {
      if (navigator.onLine && !document.hidden && ["home", "messages", "orders"].includes(state.route)) {
        loadRouteData(state.route);
      }
    }, 15000);
  }

  const hashRoute = window.location.hash.replace("#", "").split("?")[0] || "home";
  await navigate(hashRoute, true);
}

async function handleLogout() {
  try {
    await apiRequest("/api/auth/logout", { method: "POST" });
  } catch {
    // ignore
  }
  await firebaseSignOut();
  state.devToken = "";
  sessionStorage.removeItem("rf_dev_token");
  showAuth();
}

async function boot() {
  // Static icons
  $("mobileMenuBtn").innerHTML = icon("menu");
  $("refreshBtn").innerHTML = icon("refresh");
  $("closeMoreDrawerBtn").innerHTML = icon("close");
  $("modalCloseBtn").innerHTML = icon("close");

  $("mobileMenuBtn").onclick = openMoreDrawer;
  $("closeMoreDrawerBtn").onclick = closeMoreDrawer;
  $("moreDrawerBackdrop").onclick = closeMoreDrawer;
  $("modalCloseBtn").onclick = hideModal;
  $("modalBackdrop").addEventListener("click", (e) => {
    if (e.target === $("modalBackdrop")) hideModal();
  });
  $("refreshBtn").onclick = () => loadRouteData(state.route);
  $("sidebarLogoutBtn").onclick = handleLogout;
  $("drawerLogoutBtn").onclick = handleLogout;
  $("authTabLogin").onclick = () => setAuthMode("login");
  $("authTabRegister").onclick = () => setAuthMode("register");

  window.addEventListener("online", updateNetworkBanner);
  window.addEventListener("offline", updateNetworkBanner);
  window.addEventListener("hashchange", () => {
    const r = window.location.hash.replace("#", "").split("?")[0];
    if (r && r !== state.route && state.retailerId) navigate(r, true);
  });

  $("authForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = $("authError");
    errBox.classList.add("hidden");
    const email = $("authEmail").value.trim();
    const password = $("authPassword").value;
    const businessName = $("authBusinessName").value.trim();
    const phone = $("authPhone").value.trim();

    try {
      if (isFirebaseAuthReady()) {
        const idToken =
          state.authMode === "register"
            ? await firebaseSignUp(email, password)
            : await firebaseSignIn(email, password);
        const sess = await apiRequest("/api/auth/session", {
          method: "POST",
          body: { idToken, businessName: businessName || "My Store", phone },
        });
        if (sess.needsOnboarding) {
          const onboarded = await apiRequest("/api/auth/onboard", {
            method: "POST",
            body: { businessName: businessName || "My Store", phone },
          });
          await enterApp(onboarded);
        } else {
          await enterApp(sess);
        }
      } else if (state.publicConfig?.allowDevAuth) {
        const endpoint = state.authMode === "register" ? "/api/auth/dev/register" : "/api/auth/dev/login";
        const res = await apiRequest(endpoint, {
          method: "POST",
          body: { email, password, businessName, phone },
        });
        state.devToken = res.token;
        sessionStorage.setItem("rf_dev_token", res.token);
        await enterApp(res);
      } else {
        throw new Error("Authentication backend is not configured yet.");
      }
    } catch (err) {
      errBox.textContent = err.message || "Authentication failed.";
      errBox.classList.remove("hidden");
    }
  });

  try {
    state.publicConfig = await apiRequest("/api/config/public");
    if (state.publicConfig?.firebase?.enabled) {
      await initFirebaseClient(state.publicConfig.firebase);
    }
  } catch (err) {
    console.warn("Could not load public config:", err);
  }

  try {
    const me = await apiRequest("/api/auth/me");
    await enterApp(me);
  } catch {
    showAuth();
  }
}

boot();
