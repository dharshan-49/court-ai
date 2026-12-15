const localHost = ["localhost", "127.0.0.1"].includes(window.location.hostname);
const API = window.NYAYAAI_API || (localHost ? `http://${window.location.hostname}:8000/api` : "/api");
const DISCLAIMER = "IL (Indian Law) AI provides legal information for educational and assistance purposes only. The recommended case type, applicable laws, legal sections, court recommendations, and complaint draft are generated based on the information provided by the user and should not be considered legal advice. Please consult a qualified Advocate before filing any legal case or taking legal action.";
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const state = { user: null, cases: [], currentCase: null, busy: false, authMode: "login", toastTimer: null };

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body && !(options.body instanceof FormData)) headers["Content-Type"] = "application/json";
  const response = await fetch(`${API}${path}`, { credentials: "include", ...options, headers });
  if (response.status === 204) return null;
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && path !== "/auth/me" && !path.startsWith("/auth/login") && !path.startsWith("/auth/register")) {
      state.user = null;
      state.cases = [];
      state.currentCase = null;
      $("#appView").hidden = true;
      $("#publicView").hidden = false;
      showAuth("login");
      toast("Your sign-in session has expired.");
    }
    throw new Error(payload.detail || "Something went wrong. Please try again.");
  }
  return payload;
}
function toast(message) {
  const node = $("#toast"); node.textContent = message; node.classList.add("show");
  clearTimeout(state.toastTimer); state.toastTimer = setTimeout(() => node.classList.remove("show"), 3200);
}
function setAuthMode(mode) {
  state.authMode = mode;
  const register = mode === "register", forgot = mode === "forgot";
  $("#authTitle").textContent = forgot ? "Reset your password." : register ? "Create your account." : "Welcome back.";
  $("#authDescription").textContent = forgot ? "We'll send password reset instructions if the account exists." : register ? "A private space to organize your legal matter." : "Sign in to continue to your workspace.";
  $("#nameField").hidden = !register; $("#authName").required = register;
  $("#passwordLabel").hidden = forgot; $("#authPassword").required = !forgot;
  $("#forgotButton").hidden = register || forgot; $("#authSubmit").innerHTML = forgot ? "Send reset instructions <span>↗</span>" : register ? "Create account <span>↗</span>" : "Log in <span>↗</span>";
  $$(".auth-tab").forEach(tab => tab.classList.toggle("active", tab.dataset.authTab === mode));
  $(".auth-tabs").hidden = forgot; $("#authMessage").textContent = "";
  $("#authPassword").autocomplete = register ? "new-password" : "current-password";
}
function showAuth(mode = "login") {
  setAuthMode(mode); $("#authModal").classList.add("open"); $("#authModal").setAttribute("aria-hidden", "false");
  setTimeout(() => $(mode === "register" ? "#authName" : "#authEmail").focus(), 30);
}
function hideAuth() { $("#authModal").classList.remove("open"); $("#authModal").setAttribute("aria-hidden", "true"); }
function enterWorkspace(user) {
  state.user = user; hideAuth(); $("#publicView").hidden = true; $("#appView").hidden = false;
  const name = user.full_name || user.name || user.email.split("@")[0];
  $("#userName").textContent = name; $("#welcomeName").textContent = `, ${name.split(" ")[0]}`;
  $("#userInitial").textContent = name.charAt(0).toUpperCase(); $("#profileAvatar").textContent = name.charAt(0).toUpperCase();
  $("#profileName").textContent = name; $("#profileEmail").textContent = user.email;
  loadCases();
}
async function restoreSession() {
  try { const user = await api("/auth/me"); enterWorkspace(user); } catch { /* No active session is expected on a first visit. */ }
}
function switchPanel(name) {
  $$(".panel").forEach(panel => panel.classList.toggle("active", panel.id === `panel-${name}`));
  $$(".side-link[data-panel]").forEach(link => link.classList.toggle("active", link.dataset.panel === name));
  const labels = { home: "OVERVIEW", chat: "CONSULTATION", cases: "MY CASES", documents: "DOCUMENTS", drafts: "COMPLAINT DRAFTS", notifications: "NOTIFICATIONS", profile: "PROFILE" };
  $("#currentBreadcrumb").textContent = labels[name] || "OVERVIEW";
  $("#sidebar").classList.remove("open");
  if (name === "chat" && !state.currentCase) resetChat();
  if (name === "documents") renderDocuments();
  if (name === "drafts") renderDrafts();
  if (name === "notifications") renderNotifications();
  window.scrollTo({ top: 0, behavior: "smooth" });
}
function addMessage(text, who = "ai", stamp = "Just now") {
  const row = document.createElement("div"); row.className = `message ${who === "user" ? "user-message" : "ai-message"}`;
  if (who === "ai") { const avatar = document.createElement("span"); avatar.className = "ai-avatar"; avatar.textContent = "IL"; row.append(avatar); }
  const content = document.createElement("div"); content.className = "message-body";
  const p = document.createElement("p"); p.textContent = text; content.append(p);
  const small = document.createElement("small"); small.textContent = who === "user" ? "You · " + stamp : "IL (Indian Law) AI · " + stamp; content.append(small);
  row.append(content); $("#chatMessages").append(row); $("#chatMessages").scrollTop = $("#chatMessages").scrollHeight; return row;
}
function resetChat() {
  state.currentCase = null; $("#chatMessages").replaceChildren();
  addMessage("To begin, please describe your legal issue in as much detail as you feel comfortable sharing. What happened, and what outcome are you hoping for?", "ai", "Start of consultation");
}
function esc(value) { const el = document.createElement("span"); el.textContent = value == null ? "" : String(value); return el.innerHTML; }
function formatDate(value) { return value ? new Date(value).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "Date unavailable"; }
async function loadCases() {
  try { state.cases = await api("/cases"); renderCases(); } catch (error) { toast(error.message); }
}
function renderCases() {
  const cases = state.cases || [], active = cases.filter(c => !["Closed", "Rejected"].includes(c.status)).length;
  $("#caseCount").textContent = cases.length; $("#statCases").textContent = cases.length; $("#statActive").textContent = active;
  $("#statDrafts").textContent = cases.filter(c => c.analysis?.complaint_draft).length;
  const caseMarkup = c => `<article class="case-card"><div><h3>${esc(c.title || c.category || "New legal matter")}</h3><p>${esc(c.category || "Category being assessed")} · ${esc(c.case_number || "Case ID pending")} · Created ${formatDate(c.created_at)} · ${c.documents?.length || 0} document(s)</p><div class="case-actions"><button class="text-button" data-open-case="${esc(c.id)}">Open consultation →</button>${c.analysis?.complaint_draft ? `<button class="text-button" data-pdf-case="${esc(c.id)}">Download complaint PDF ↓</button>` : ""}</div>${c.timeline?.length ? `<details class="timeline"><summary>Case timeline (${c.timeline.length})</summary><ul>${c.timeline.map(item => `<li>${esc(item.message)} · ${formatDate(item.created_at)}</li>`).join("")}</ul></details>` : ""}</div><div class="case-meta"><span class="status-pill">${esc(c.status || "Draft")}</span></div></article>`;
  $("#casesList").innerHTML = cases.length ? cases.map(caseMarkup).join("") : `<div class="empty-state">No cases yet. Start a consultation to create your first case.</div>`;
  $("#recentCases").innerHTML = cases.length ? cases.slice(0, 3).map(c => `<div class="recent-row"><div><b>${esc(c.title || c.category || "New legal matter")}</b><small>${formatDate(c.created_at)} · ${esc(c.case_number || "")}</small></div><span class="status-pill">${esc(c.status || "Draft")}</span></div>`).join("") : `<div class="empty-state">Your case list will appear here when you start a consultation.</div>`;
  const select = $("#uploadCase");
  select.innerHTML = cases.length ? `<option value="">Choose a case</option>${cases.map(c => `<option value="${esc(c.id)}">${esc(c.title || c.category || "New legal matter")} — ${formatDate(c.created_at)}</option>`).join("")}` : `<option value="">Start a consultation first</option>`;
}
function renderNotifications() {
  api("/notifications").then(items => {
    $("#notificationsList").innerHTML = items.length ? items.map(item => `<article class="case-card notification-row"><div><span class="feature-index">${esc(item.kind.replaceAll("_", " ").toUpperCase())}</span><p>${esc(item.message)}</p><small>${formatDate(item.created_at)}</small></div>${item.case_id ? `<button class="text-button" data-open-case="${esc(item.case_id)}">Open case →</button>` : ""}</article>`).join("") : `<div class="empty-state notification-empty">You're all caught up. Case and document updates will appear here.</div>`;
  }).catch(error => toast(error.message));
}
function renderDocuments() {
  const current = state.cases.find(c => c.id === $("#uploadCase").value);
  $("#documentList").innerHTML = current?.documents?.length ? current.documents.map(doc => `<div class="document-row"><span>${esc(doc.filename)}</span><small>${(doc.size / 1024).toFixed(0)} KB · ${formatDate(doc.created_at)}</small></div>`).join("") : "";
}
function renderDrafts() {
  const drafts = state.cases.filter(c => c.analysis?.complaint_draft);
  $("#draftsList").innerHTML = drafts.length ? drafts.map(c => `<article class="case-card"><div><h3>${esc(c.title || c.category || "Complaint draft")}</h3><p>Generated ${formatDate(c.updated_at)} · Review with an Advocate before filing.</p><div class="case-actions"><button class="text-button" data-preview-case="${esc(c.id)}">Preview draft →</button><button class="text-button" data-pdf-case="${esc(c.id)}">Download PDF ↓</button></div></div><span class="status-pill">Needs your review</span></article>`).join("") : `<div class="empty-state">Complaint drafts from completed consultations will appear here.</div>`;
}
function analysisMarkup(data) {
  const list = (items, fallback) => (Array.isArray(items) && items.length) ? `<ul>${items.map(item => `<li>${esc(typeof item === "string" ? item : item.name ? `${item.name}${item.explanation ? ` — ${item.explanation}` : ""}` : JSON.stringify(item))}</li>`).join("")}</ul>` : `<p>${fallback}</p>`;
  const options = Array.isArray(data.recommended_cases) && data.recommended_cases.length ? data.recommended_cases.map((item, index) => `<li><b>${esc(item.rank || ["Best option", "Second option", "Alternative option"][index] || "Option")} — ${esc(item.name || "Case type to discuss")}</b>${item.reason ? `: ${esc(item.reason)}` : ""}</li>`).join("") : `<li>${esc(data.recommended_case_to_file || "Discuss the appropriate filing with a qualified Indian Advocate.")}${data.recommendation_reason ? `: ${esc(data.recommendation_reason)}` : ""}</li>`;
  return `<section class="analysis-report"><h2>Preliminary legal information report</h2><div class="report-section"><h3>Case summary</h3><p>${esc(data.case_summary || "Summary based on information provided.")}</p><p><b>Category:</b> ${esc(data.category || "To be confirmed")}</p></div><div class="report-section"><h3>Recommended case to file</h3><ul>${options}</ul></div><div class="report-section"><h3>Potential Indian laws & provisions</h3>${list(data.applicable_laws, "No specific Act could be responsibly identified from the information shared.")}${list(data.possible_sections, "No specific section is suggested without more supporting facts.")}</div><div class="report-section"><h3>Potential authority or court</h3><p>${esc(data.recommended_authority || "Confirm the competent authority for your location with an Advocate.")}</p></div><div class="report-section"><h3>Documents to consider</h3>${list(data.required_documents, "Ask an Advocate which records are relevant.")}</div><div class="report-section"><h3>Missing evidence or details</h3>${list(data.missing_evidence, "No specific missing item was identified.")}</div><div class="report-section"><h3>Complaint draft · review before use</h3><textarea class="draft-editor" data-draft-editor>${esc(data.complaint_draft || "A draft could not be generated from the information available.")}</textarea><div class="case-actions"><button class="btn btn-outline" data-save-draft="${esc(state.currentCase || "")}">Save edits</button><button class="btn btn-outline" data-print-draft>Print / save as PDF</button></div></div><div class="report-section"><h3>Recommended next steps</h3>${list(data.next_steps, "Consult a qualified Indian Advocate before taking action.")}</div><div class="report-section"><p class="disclaimer">${esc(data.disclaimer || DISCLAIMER)}</p></div></section>`;
}
async function sendChat(event) {
  event.preventDefault(); const input = $("#chatInput"), text = input.value.trim();
  if (!text || state.busy) return;
  state.busy = true; input.value = ""; addMessage(text, "user");
  const send = $("#chatForm button[type=submit]"); send.disabled = true; send.textContent = "Thinking…";
  const pending = addMessage("Reviewing what you've shared…", "ai", "Please wait");
  try {
    if (!state.currentCase) {
      const created = await api("/cases", { method: "POST" });
      state.currentCase = created.id; state.cases.unshift(created);
      await loadCases();
    }
    const result = await api(`/cases/${encodeURIComponent(state.currentCase)}/messages`, { method: "POST", body: JSON.stringify({ content: text }) });
    pending.remove(); addMessage(result.reply, "ai");
    if (result.analysis) {
      const container = document.createElement("div"); container.innerHTML = analysisMarkup(result.analysis);
      $("#chatMessages").append(container.firstElementChild); $("#chatMessages").scrollTop = $("#chatMessages").scrollHeight;
      toast("Your preliminary report is ready to review.");
    }
    await loadCases();
  } catch (error) { pending.remove(); addMessage(`I couldn't complete that request: ${error.message} Please try again.`, "ai"); input.value = text; }
  finally { state.busy = false; send.disabled = false; send.innerHTML = "Send <span>↑</span>"; input.focus(); }
}
async function uploadFiles(files) {
  const caseId = $("#uploadCase").value, status = $("#uploadStatus");
  if (!caseId) { status.textContent = "Please choose a case before uploading."; return; }
  const maximum = 15 * 1024 * 1024;
  for (const file of files) {
    if (file.size > maximum) { status.textContent = `${file.name} exceeds the 15 MB limit.`; continue; }
    const form = new FormData(); form.append("file", file);
    status.textContent = `Uploading ${file.name}…`;
    const progress = $("#uploadProgress"); progress.hidden = false; progress.value = 0;
    try { await uploadWithProgress(`/cases/${encodeURIComponent(caseId)}/documents`, form, progress); status.textContent = `${file.name} uploaded.`; }
    catch (error) { status.textContent = `Could not upload ${file.name}: ${error.message}`; }
  }
  $("#uploadProgress").hidden = true;
  await loadCases(); renderDocuments();
}
function uploadWithProgress(path, form, progress) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", `${API}${path}`); request.withCredentials = true;
    request.upload.onprogress = event => { if (event.lengthComputable) progress.value = Math.round(event.loaded / event.total * 100); };
    request.onload = () => {
      let payload = {}; try { payload = JSON.parse(request.responseText); } catch { /* Response may be empty. */ }
      if (request.status >= 200 && request.status < 300) resolve(payload);
      else reject(new Error(payload.detail || "Upload failed. Please try again."));
    };
    request.onerror = () => reject(new Error("Network error while uploading."));
    request.send(form);
  });
}
async function downloadPdf(caseId) {
  try {
    const response = await fetch(`${API}/cases/${encodeURIComponent(caseId)}/complaint.pdf`, { credentials: "include" });
    if (!response.ok) { const data = await response.json().catch(() => ({})); throw new Error(data.detail || "Could not generate the PDF."); }
    const blob = await response.blob(), url = URL.createObjectURL(blob), link = document.createElement("a");
    link.href = url; link.download = `il-ai-complaint-${caseId.slice(0, 8)}.pdf`; link.click(); URL.revokeObjectURL(url);
  } catch (error) { toast(error.message); }
}
async function openCase(id) {
  try {
    const c = await api(`/cases/${encodeURIComponent(id)}`); state.currentCase = c.id; $("#chatMessages").replaceChildren();
    (c.messages || []).forEach(msg => addMessage(msg.content, msg.role === "user" ? "user" : "ai", formatDate(msg.created_at)));
    if (c.analysis) { const wrap = document.createElement("div"); wrap.innerHTML = analysisMarkup(c.analysis); $("#chatMessages").append(wrap.firstElementChild); }
    switchPanel("chat");
  } catch (error) { toast(error.message); }
}
$("#authForm").addEventListener("submit", async event => {
  event.preventDefault(); const form = new FormData(event.currentTarget);
  const payload = { email: String(form.get("email")).trim().toLowerCase(), password: String(form.get("password") || "") };
  if (state.authMode === "register") payload.full_name = String(form.get("name") || "").trim();
  const message = $("#authMessage"); message.textContent = "Please wait…";
  try {
    if (state.authMode === "forgot") { await api("/auth/forgot-password", { method: "POST", body: JSON.stringify({ email: payload.email }) }); message.textContent = "If an account exists, password reset instructions will be sent."; return; }
    const user = await api(`/auth/${state.authMode}`, { method: "POST", body: JSON.stringify(payload) }); enterWorkspace(user); toast(`Welcome${user.full_name ? `, ${user.full_name.split(" ")[0]}` : ""}.`);
  } catch (error) { message.textContent = error.message; }
});
$$("[data-auth]").forEach(button => button.addEventListener("click", () => showAuth(button.dataset.auth)));
$$("[data-auth-tab]").forEach(button => button.addEventListener("click", () => setAuthMode(button.dataset.authTab)));
$("#forgotButton").addEventListener("click", () => setAuthMode("forgot"));
$$("[data-close-modal]").forEach(button => button.addEventListener("click", hideAuth));
document.addEventListener("keydown", event => { if (event.key === "Escape") hideAuth(); });
$("#logoutButton").addEventListener("click", async () => { try { await api("/auth/logout", { method: "POST" }); } catch { /* Clear the local view even if the session has expired. */ } state.user = null; state.cases = []; state.currentCase = null; $("#appView").hidden = true; $("#publicView").hidden = false; resetChat(); toast("You are signed out."); });
$$("[data-panel]").forEach(button => button.addEventListener("click", () => switchPanel(button.dataset.panel)));
$("#chatForm").addEventListener("submit", sendChat);
$("#newCaseButton").addEventListener("click", resetChat);
$("#fileUpload").addEventListener("change", event => uploadFiles([...event.target.files]));
$("#uploadCase").addEventListener("change", renderDocuments);
$("#workspaceMenu").addEventListener("click", () => $("#sidebar").classList.toggle("open"));
$("#mobileMenuButton").addEventListener("click", () => { if (state.user) $("#sidebar").classList.toggle("open"); else showAuth("register"); });
document.addEventListener("click", event => {
  const open = event.target.closest("[data-open-case]"); if (open) openCase(open.dataset.openCase);
  const pdf = event.target.closest("[data-pdf-case]"); if (pdf) downloadPdf(pdf.dataset.pdfCase);
  const preview = event.target.closest("[data-preview-case]"); if (preview) openCase(preview.dataset.previewCase);
  const save = event.target.closest("[data-save-draft]");
  if (save) {
    const draft = $("[data-draft-editor]")?.value;
    if (draft) api(`/cases/${encodeURIComponent(save.dataset.saveDraft)}/complaint`, { method: "PATCH", body: JSON.stringify({ complaint_draft: draft }) })
      .then(async () => { toast("Complaint edits saved."); await loadCases(); })
      .catch(error => toast(error.message));
  }
  if (event.target.closest("[data-print-draft]")) window.print();
});
restoreSession();
