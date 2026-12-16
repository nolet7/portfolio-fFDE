"use strict";
const byId = (id) => document.getElementById(id);
let authMode = "demo";

function text(tag, value, className) {
  const node = document.createElement(tag);
  node.textContent = value;
  if (className) node.className = className;
  return node;
}

async function loadConfig() {
  try {
    const response = await fetch("/v1/config", { credentials: "same-origin" });
    const config = await response.json();
    authMode = config.auth_mode;
    byId("version").textContent = "v" + config.version;
    if (authMode === "oidc") {
      // In OIDC deployments an authenticating proxy injects the bearer token.
      byId("token-label").hidden = true;
      byId("sso-note").hidden = false;
    } else {
      byId("token").required = true;
    }
  } catch {
    byId("answer").textContent = "Could not load service configuration.";
  }
}

function render(result, ok, status) {
  const badge = byId("badge");
  badge.hidden = !ok;
  if (ok) {
    badge.textContent = result.status;
    badge.className = "badge " + result.status;
  }
  byId("answer").textContent = ok ? result.answer : (result.detail || "Request failed") + " (" + status + ")";
  for (const part of (ok && result.status === "partial") ? result.parts : []) {
    const label = part.status === "answered" ? "Answered: " : "Not answered: ";
    byId("parts").append(text("li", label + part.item, part.status));
  }
  for (const source of result.sources || []) {
    const item = document.createElement("li");
    item.append(text("span", source.text));
    const page = source.printed_page ? " (printed p. " + source.printed_page + ")" : "";
    item.append(text("div", source.source + " rev " + source.revision + " · PDF p. " + source.page + page, "meta"));
    byId("sources").append(item);
  }
  if (result.model_suggestion) {
    byId("suggestion").hidden = false;
    byId("suggestion").querySelector("span").textContent = result.model_suggestion;
  }
  if (result.request_id) byId("request").textContent = "Request " + result.request_id;
}

byId("query").addEventListener("submit", async (event) => {
  event.preventDefault();
  byId("answer").textContent = "Searching reports…";
  for (const id of ["parts", "sources"]) byId(id).replaceChildren();
  byId("suggestion").hidden = true;
  byId("badge").hidden = true;
  byId("request").textContent = "";
  const headers = { "Content-Type": "application/json" };
  if (authMode === "demo") headers.Authorization = "Bearer " + byId("token").value;
  try {
    const response = await fetch("/v1/ask", {
      method: "POST",
      credentials: "same-origin",
      headers,
      body: JSON.stringify({ question: byId("question").value }),
    });
    render(await response.json(), response.ok, response.status);
  } catch {
    byId("answer").textContent = "Could not reach the report service.";
  }
});

loadConfig();
