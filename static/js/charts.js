import { esc, formatMoney } from "./api.js";

export function renderBarChart(series, valueKey, labelKey, currency = "NPR") {
  if (!series || !series.length) {
    return `<div class="empty-state"><p>No revenue records in this period yet.</p></div>`;
  }
  const maxVal = Math.max(...series.map((d) => Number(d[valueKey] || 0)), 1);
  const w = 640;
  const h = 210;
  const padL = 16;
  const padR = 16;
  const padT = 22;
  const padB = 34;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;
  const step = plotW / series.length;
  const barW = Math.min(36, Math.max(8, step * 0.62));

  const bars = series
    .map((item, idx) => {
      const val = Number(item[valueKey] || 0);
      const bh = Math.max(2, (val / maxVal) * plotH);
      const x = padL + idx * step + (step - barW) / 2;
      const y = padT + plotH - bh;
      const lbl = String(item[labelKey] || "").slice(-5);
      return `
        <g>
          <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="4" fill="#0d7a64" opacity="0.9">
            <title>${esc(item[labelKey])}: ${esc(formatMoney(val, currency))}</title>
          </rect>
          ${series.length <= 12 || idx % Math.ceil(series.length / 8) === 0 ? `<text x="${(x + barW / 2).toFixed(1)}" y="${h - 12}" text-anchor="middle" font-size="10" fill="#6b7772">${esc(lbl)}</text>` : ""}
        </g>`;
    })
    .join("");

  return `
    <svg class="chart-svg" viewBox="0 0 ${w} ${h}" role="img" aria-label="Revenue chart">
      <line x1="${padL}" y1="${padT + plotH}" x2="${w - padR}" y2="${padT + plotH}" stroke="#e3e7e4" stroke-width="1"/>
      <text x="${padL}" y="14" font-size="10" fill="#7b8681">Max: ${esc(formatMoney(maxVal, currency))}</text>
      ${bars}
    </svg>`;
}

export function renderHorizontalBars(entries, currency = "NPR", isMoney = true) {
  if (!entries || !entries.length) {
    return `<p class="muted text-sm">No data recorded yet.</p>`;
  }
  const maxVal = Math.max(...entries.map((e) => Number(e.value || 0)), 1);
  return `
    <div class="stack-sm">
      ${entries
        .map((e) => {
          const pct = Math.max(2, Math.round((Number(e.value || 0) / maxVal) * 100));
          const display = isMoney ? formatMoney(e.value, currency) : String(e.value);
          return `
            <div class="stack-xs">
              <div class="row-between text-sm">
                <span class="fw-600">${esc(e.label)}</span>
                <span class="muted">${esc(display)}</span>
              </div>
              <div style="height:8px;background:#eef1ef;border-radius:999px;overflow:hidden;">
                <div style="height:100%;width:${pct}%;background:${esc(e.color || "#0d7a64")};border-radius:999px;"></div>
              </div>
            </div>`;
        })
        .join("")}
    </div>`;
}
