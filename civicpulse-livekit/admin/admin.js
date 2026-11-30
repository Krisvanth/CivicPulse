"use strict";

const apiKeyInput = document.querySelector("#api-key");
const authForm = document.querySelector("#auth-form");
const banner = document.querySelector("#banner");
const refreshBtn = document.querySelector("#refresh-btn");
const searchInput = document.querySelector("#search-input");
const filterDept = document.querySelector("#filter-dept");
const filterPriority = document.querySelector("#filter-priority");
const filterStatus = document.querySelector("#filter-status");
const complaintsBody = document.querySelector("#complaints-body");

const detailPanel = document.querySelector("#detail-panel");
const detailTitle = document.querySelector("#detail-title");
const detailMeta = document.querySelector("#detail-meta");
const closeDetailBtn = document.querySelector("#close-detail");
const statusForm = document.querySelector("#status-form");
const newStatusSelect = document.querySelector("#new-status");
const statusRemarksInput = document.querySelector("#status-remarks");
const reopenForm = document.querySelector("#reopen-form");
const reopenRemarksInput = document.querySelector("#reopen-remarks");
const retryEmailWrap = document.querySelector("#retry-email-wrap");
const retryEmailBtn = document.querySelector("#retry-email-btn");
const historyList = document.querySelector("#history-list");
const emailList = document.querySelector("#email-list");

let apiKey = sessionStorage.getItem("civicpulse_admin_key") || "";
let selectedComplaintId = null;

if (apiKey) {
  apiKeyInput.value = apiKey;
}

function setBanner(text, isError = false) {
  banner.textContent = text;
  banner.classList.toggle("error", isError);
}

async function apiFetch(url, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (apiKey) headers["X-Admin-API-Key"] = apiKey;
  if (options.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";

  const resp = await fetch(url, { ...options, headers });
  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const err = await resp.json();
      if (err.detail) detail = err.detail;
    } catch { /* ignore */ }
    throw new Error(detail);
  }
  return resp.json();
}

function renderBars(container, data) {
  container.replaceChildren();
  const entries = Object.entries(data || {});
  if (!entries.length) {
    container.textContent = "No data yet.";
    return;
  }
  const maxVal = Math.max(...entries.map(([, v]) => v), 1);
  for (const [label, count] of entries.sort((a, b) => b[1] - a[1])) {
    const row = document.createElement("div");
    row.className = "bar-row";
    const nameEl = document.createElement("span");
    nameEl.textContent = label;
    const track = document.createElement("div");
    track.className = "bar-track";
    const fill = document.createElement("div");
    fill.className = "bar-fill";
    fill.style.width = `${Math.round((count / maxVal) * 100)}%`;
    track.append(fill);
    const valEl = document.createElement("strong");
    valEl.textContent = String(count);
    row.append(nameEl, track, valEl);
    container.append(row);
  }
}

async function loadDepartments() {
  try {
    const depts = await apiFetch("/api/departments");
    const current = filterDept.value;
    filterDept.replaceChildren(new Option("All Departments", ""));
    for (const d of depts) {
      filterDept.append(new Option(d.department_name, d.department_name));
    }
    filterDept.value = current;
  } catch (err) {
    setBanner(err.message, true);
  }
}

async function loadDashboard() {
  if (!apiKey) {
    setBanner("Enter your Admin API Key above to load grievance operations data.");
    return;
  }
  try {
    const summary = await apiFetch("/api/complaints/dashboard/summary");
    document.querySelector("#kpi-total").textContent = summary.total_complaints;
    document.querySelector("#kpi-pending").textContent = summary.pending_complaints;
    document.querySelector("#kpi-progress").textContent = summary.in_progress_complaints;
    document.querySelector("#kpi-resolved").textContent = summary.resolved_complaints;
    renderBars(document.querySelector("#dept-bars"), summary.by_department);
    renderBars(document.querySelector("#priority-bars"), summary.by_priority);

    const params = new URLSearchParams();
    if (searchInput.value.trim()) params.set("search", searchInput.value.trim());
    if (filterDept.value) params.set("department", filterDept.value);
    if (filterPriority.value) params.set("priority", filterPriority.value);
    if (filterStatus.value) params.set("status", filterStatus.value);

    const complaints = await apiFetch(`/api/complaints?${params.toString()}`);
    renderTable(complaints);
    setBanner(`Loaded ${complaints.length} complaint(s).`);
  } catch (err) {
    setBanner(err.message, true);
  }
}

function makeBadge(text) {
  const span = document.createElement("span");
  span.className = `badge ${text}`;
  span.textContent = text;
  return span;
}

function renderTable(complaints) {
  complaintsBody.replaceChildren();
  if (!complaints.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 8;
    td.textContent = "No complaints match the current filters.";
    tr.append(td);
    complaintsBody.append(tr);
    return;
  }
  for (const c of complaints) {
    const tr = document.createElement("tr");
    const latestEmail = c.email_logs?.length ? c.email_logs[c.email_logs.length - 1].delivery_status : "NONE";
    const cells = [
      c.complaint_id,
      c.department,
      c.category,
      c.citizen_name,
      makeBadge(c.priority),
      makeBadge(c.status),
      makeBadge(latestEmail),
      new Date(c.created_at).toLocaleString(),
    ];
    for (const cell of cells) {
      const td = document.createElement("td");
      if (cell instanceof Node) td.append(cell);
      else td.textContent = cell;
      tr.append(td);
    }
    tr.addEventListener("click", () => void openDetail(c.complaint_id));
    complaintsBody.append(tr);
  }
}

async function openDetail(complaintId) {
  try {
    const c = await apiFetch(`/api/complaints/${encodeURIComponent(complaintId)}`);
    selectedComplaintId = c.complaint_id;
    detailTitle.textContent = `${c.complaint_id} — ${c.category}`;
    detailMeta.replaceChildren();

    const metaEntries = [
      ["Department", c.department],
      ["Status", c.status],
      ["Priority", c.priority],
      ["Citizen", `${c.citizen_name} (${c.contact_number})`],
      ["Location", c.complaint_data?.location || "N/A"],
      ["Duration", c.complaint_data?.duration || "N/A"],
      ["Description", c.complaint_data?.description || "N/A"],
      ["Created", new Date(c.created_at).toLocaleString()],
    ];
    for (const [label, val] of metaEntries) {
      const div = document.createElement("div");
      div.className = "meta-item";
      const sp = document.createElement("span");
      sp.textContent = label;
      const st = document.createElement("strong");
      st.textContent = String(val);
      div.append(sp, st);
      detailMeta.append(div);
    }

    reopenForm.hidden = !["RESOLVED", "CLOSED"].includes(c.status);
    retryEmailWrap.hidden = !["EMAIL_FAILED", "PENDING_EMAIL"].includes(c.status);

    historyList.replaceChildren();
    for (const h of c.history || []) {
      const li = document.createElement("li");
      li.textContent = `${new Date(h.timestamp).toLocaleString()} — ${h.previous_status || "START"} → ${h.new_status} (${h.updated_by})${h.remarks ? `: ${h.remarks}` : ""}`;
      historyList.append(li);
    }

    emailList.replaceChildren();
    if (!c.email_logs?.length) {
      const li = document.createElement("li");
      li.textContent = "No email dispatch records yet.";
      emailList.append(li);
    } else {
      for (const e of c.email_logs) {
        const li = document.createElement("li");
        li.textContent = `${e.delivery_status} → ${e.recipient} | "${e.subject}" (retries: ${e.retry_count})${e.error_message ? ` | Error: ${e.error_message}` : ""}`;
        emailList.append(li);
      }
    }

    detailPanel.hidden = false;
    detailPanel.scrollIntoView({ behavior: "smooth" });
  } catch (err) {
    setBanner(err.message, true);
  }
}

authForm.addEventListener("submit", (e) => {
  e.preventDefault();
  apiKey = apiKeyInput.value.trim();
  sessionStorage.setItem("civicpulse_admin_key", apiKey);
  void loadDashboard();
});

refreshBtn.addEventListener("click", () => void loadDashboard());
for (const el of [searchInput, filterDept, filterPriority, filterStatus]) {
  el.addEventListener("change", () => void loadDashboard());
}
closeDetailBtn.addEventListener("click", () => {
  detailPanel.hidden = true;
  selectedComplaintId = null;
});

statusForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!selectedComplaintId) return;
  try {
    await apiFetch(`/api/complaints/${encodeURIComponent(selectedComplaintId)}/status`, {
      method: "PATCH",
      body: JSON.stringify({
        status: newStatusSelect.value,
        remarks: statusRemarksInput.value.trim(),
        updated_by: "admin",
      }),
    });
    statusRemarksInput.value = "";
    await openDetail(selectedComplaintId);
    await loadDashboard();
  } catch (err) {
    setBanner(err.message, true);
  }
});

reopenForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!selectedComplaintId) return;
  try {
    await apiFetch(`/api/complaints/${encodeURIComponent(selectedComplaintId)}/reopen`, {
      method: "POST",
      body: JSON.stringify({
        remarks: reopenRemarksInput.value.trim(),
        updated_by: "admin",
      }),
    });
    reopenRemarksInput.value = "";
    await openDetail(selectedComplaintId);
    await loadDashboard();
  } catch (err) {
    setBanner(err.message, true);
  }
});

retryEmailBtn.addEventListener("click", async () => {
  if (!selectedComplaintId) return;
  try {
    await apiFetch(`/api/complaints/${encodeURIComponent(selectedComplaintId)}/retry-email`, {
      method: "POST",
    });
    await openDetail(selectedComplaintId);
    await loadDashboard();
  } catch (err) {
    setBanner(err.message, true);
  }
});

void loadDepartments();
void loadDashboard();
