"use strict";
const $ = (id) => document.getElementById(id);
const escapeHTML = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
let config = {},
  current = "",
  watch = 0;
function error(message = "") {
  $("error").hidden = !message;
  $("error").textContent = message;
  if (message) $("error").scrollIntoView({ block: "nearest" });
}
async function send(url, body = null, authorization = false) {
  const headers = {};
  if (authorization)
    headers.Authorization = "Bearer " + (config.live ? $("key").value : $("team").value);
  if (body) headers["Content-Type"] = "application/json";
  const r = await fetch(url, {
    headers,
    method: body ? "POST" : "GET",
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    throw Error(d.detail || "Request failed (" + r.status + ")");
  }
  return r;
}
async function api(...args) {
  return (await send(...args)).json();
}
function bind(form, fn) {
  $(form).onsubmit = async (e) => {
    e.preventDefault();
    error();
    const btn = e.target.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      await fn();
    } catch (ex) {
      error(ex.message);
    } finally {
      btn.disabled = false;
    }
  };
}
for (const row of document.querySelectorAll(".choices")) {
  row.onclick = (e) => {
    if (e.target.tagName === "BUTTON") {
      $(row.dataset.target).value = e.target.textContent;
      $(row.dataset.target).focus();
    }
  };
}
async function stats() {
  if (config.live && !$("key").value) {
    $("usage").textContent = "Enter team key";
    return;
  }
  const data = await api("/gateway/stats", null, true);
  $("usage").textContent = data.used.toLocaleString() + " / " + data.budget.toLocaleString();
  $("meter").max = data.budget;
  $("meter").value = data.used;
  $("traces").innerHTML =
    data.recent
      .map(
        (r) =>
          '<div class="trace"><div class="line"><strong>' +
          escapeHTML(r.provider) +
          "</strong><small>" +
          r.ms +
          " ms</small></div><small>" +
          escapeHTML(r.status) +
          (r.fallback ? " · fallback" : "") +
          " · " +
          r.tokens +
          " tokens · " +
          escapeHTML(r.trace.slice(0, 8)) +
          "</small></div>",
      )
      .join("") || '<p class="hint">No calls from this team yet.</p>';
}
$("refresh").onclick = $("team").onchange = () => stats().catch((e) => error(e.message));
bind("chatForm", async () => {
  $("provider").textContent = "Routing";
  $("reply").textContent = "";
  $("routeNote").textContent = "";
  try {
    const r = await send(
      "/v1/chat/completions",
      {
        messages: [{ role: "user", content: $("prompt").value }],
        model: $("route").value,
        stream: true,
        cache: $("cache").checked,
        fault: $("fault").value,
      },
      true,
    );
    $("provider").textContent = r.headers.get("X-Provider");
    $("routeNote").textContent =
      (r.headers.get("X-Cache") === "1"
        ? "Cache hit"
        : r.headers.get("X-Fallback") === "1"
          ? "Fallback succeeded"
          : "First provider answered") + (config.live ? " · Live model" : " · Simulated model");
    const reader = r.body.getReader(),
      decoder = new TextDecoder();
    let pending = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      pending += decoder.decode(value, { stream: true });
      const events = pending.split("\n\n");
      pending = events.pop();
      for (const chunk of events) {
        if (!chunk.startsWith("data: ") || chunk === "data: [DONE]") continue;
        const data = JSON.parse(chunk.slice(6));
        if (data.error) throw Error(data.error.message);
        $("reply").textContent += data.choices[0].delta.content || "";
      }
    }
  } catch (e) {
    $("provider").textContent = "Stopped";
    $("routeNote").textContent = e.message;
  } finally {
    await stats();
  }
});
async function init() {
  config = await api("/info");
  $("environment").textContent = config.live ? "Live providers" : "Local demo";
  document.querySelectorAll(".live").forEach((el) => (el.hidden = !config.live));
  $("teamLabel").hidden = $("failureLabel").hidden = config.live;
  $("routeNote").textContent = "Providers · " + config.providers.join(" / ");
  await stats();
}
init().catch((e) => error(e.message));
