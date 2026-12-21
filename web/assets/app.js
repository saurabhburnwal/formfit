"use strict";

const $ = id => document.getElementById(id);
const all = selector => [...document.querySelectorAll(selector)];
const types = { JPEG: "jpg", PDF: "pdf", WEBP: "webp", PNG: "png" };
const samplePath = "/assets/portrait.png";
const sampleRule = "JPG, 200 × 230 px, 20–50 KB";
let maxFile = 15000000;
let selected, sourceUrl, resultUrl, activeTab = "describe", busy = false;

function note(text = "", isError = false) {
  $("feedback").hidden = !text;
  $("feedback").textContent = text;
  $("feedback").classList.toggle("error", isError);
}

function size(bytes) {
  if (bytes < 1000) return bytes + " B";
  if (bytes >= 1e6) return +(bytes / 1e6).toFixed(2) + " MB";
  return +(bytes / 1000).toFixed(2) + " KB";
}

async function request(path, options) {
  let res;
  try {
    res = await fetch(path, options);
  } catch {
    throw new Error("Couldn’t connect to FormFit. Check your connection and try again.");
  }
  if (!res.ok) {
    const json = await res.json().catch(() => ({}));
    throw new Error(json.detail || "Processing failed. Try a smaller file.");
  }
  return res;
}

async function convert(file, settings) {
  const response = await request("/api/fit", {
    method: "POST", body: file,
    headers: {"X-FormFit": encodeURIComponent(JSON.stringify(settings))}
  });
  const meta = JSON.parse(response.headers.get("X-FormFit-Result"));
  const blob = await response.blob();
  if (blob.size !== meta.bytes) throw new Error("Download incomplete. Try again.");
  return {meta, url: URL.createObjectURL(blob)};
}

function loading(label) {
  busy = Boolean(label);
  for (const control of all(".workspace button,.workspace input,.workspace textarea,.workspace select")) {
    control.disabled = busy;
  }
  $("submit").classList.toggle("busy", busy);
  $("submit").querySelector("span").textContent = label ||
    (activeTab === "screen" ? "Read screenshot" : "Fit my file");
}

let readerProof;
function showProof(value) {
  readerProof = value;
  $("readerProof").hidden = !value;
  $("readerProof").textContent = value ? "Nebius · " + value.model + " · " + value.latencyMs + " ms" +
    (value.tokensPerSec !== undefined ? " · " + value.tokensPerSec + " tokens/s" : "") +
    (value.total_tokens !== undefined ? " · " + value.total_tokens + " tokens" : "") : "";
}

function switchTab(id) {
  if (id !== "manual") showProof(null);
  activeTab = id;
  for (const tab of all("[role=tab]")) {
    const match = tab.getAttribute("aria-controls") === id;
    tab.setAttribute("aria-selected", String(match));
    tab.tabIndex = match ? 0 : -1;
    $(tab.getAttribute("aria-controls")).hidden = !match;
  }
  note();
  loading();
}
const tabs = all("[role=tab]");
tabs.forEach((tab, i) => {
  tab.onclick = () => switchTab(tab.getAttribute("aria-controls"));
  tab.onkeydown = event => {
    const delta = {ArrowLeft: -1, ArrowRight: 1}[event.key];
    if (delta) {
      event.preventDefault();
      const next = tabs[(i + tabs.length + delta) % tabs.length];
      next.click();
      next.focus();
    }
  };
});

function updateDescription() {
  const value = $("instructions").value;
  $("characterCount").textContent = value.length + " / 500";
  for (const chip of all("[data-rule]")) chip.classList.toggle("active", value === chip.dataset.rule);
  note();
}

$("instructions").oninput = updateDescription;
for (const chip of all("[data-rule]")) {
  chip.onclick = () => {
    $("instructions").value = chip.dataset.rule;
    updateDescription();
  };
}

function choose(file) {
  if (busy) return;
  if (file && (!file.size || file.size > maxFile || !/\.(?:jpe?g|png|heic|heif|webp|pdf)$/i.test(file.name))) {
    note("Choose a supported file up to " + size(maxFile) + ".", true);
    return;
  }
  note();
  if (sourceUrl) URL.revokeObjectURL(sourceUrl);
  selected = file;
  const pdf = file && /\.pdf$/i.test(file.name);
  $("pdfNote").hidden = !pdf;
  $("preview").hidden = $("changeRow").hidden = !file;
  $("drop").hidden = $("sampleRow").hidden = !!file;
  const img = $("previewImg");
  $("previewCrop").hidden = true;
  img.hidden = true;
  $("previewIcon").hidden = false;
  img.removeAttribute("src");
  if (!file) return;
  $("fileName").textContent = file.name;
  $("properties").textContent = size(file.size);
  if (!pdf) {
    sourceUrl = URL.createObjectURL(file);
    img.onload = () => {
      if (selected !== file) return;
      img.hidden = false;
      $("previewCrop").hidden = false;
      $("previewIcon").hidden = true;
      $("properties").textContent = img.naturalWidth + " × " + img.naturalHeight + " px · " + size(file.size);
    };
    img.src = sourceUrl;
  }
}

function fileInput(button, input, select, warn = text => note(text, true)) {
  $(button).onclick = () => $(input).click();
  $(input).onchange = () => {
    const file = $(input).files[0];
    if (file) select(file);
    $(input).value = "";
  };
  const box = $(button);
  box.ondragover = e => { e.preventDefault(); box.classList.add("drag"); };
  box.ondragleave = () => box.classList.remove("drag");
  box.ondrop = e => {
    e.preventDefault();
    box.classList.remove("drag");
    if (box.disabled || !e.dataTransfer.files.length) return;
    if (e.dataTransfer.files.length > 1) return warn("Drop one file at a time.");
    select(e.dataTransfer.files[0]);
  };
}

fileInput("drop", "file", choose);
fileInput("screenDrop", "screenshot", readScreenshot);
$("change").onclick = () => $("file").click();
$("remove").onclick = () => choose(null);
document.addEventListener("paste", event => {
  const file = event.clipboardData?.files[0];
  if (!file) return;
  if ($("messages").open && !$("tester").hidden && !$("chatAttach").disabled) {
    event.preventDefault();
    return attachFile(file);
  }
  if (busy || document.querySelector("dialog[open]")) return;
  event.preventDefault();
  if (activeTab === "screen") readScreenshot(file);
  else choose(file);
});

async function sampleFile() {
  const response = await request(samplePath);
  return new File([await response.blob()], "portrait.png", {type: "image/png"});
}
$("sample").onclick = async () => {
  loading("Loading sample…");
  try {
    const sample = await sampleFile();
    loading();
    choose(sample);
    if (activeTab === "describe" && !$("instructions").value.trim()) {
      $("instructions").value = sampleRule;
      updateDescription();
    }
  } catch (e) { note(e.message, true); }
  finally { loading(); }
};

const keys = ["format", "width", "height", "min_bytes", "max_bytes", "resize"];
function fillManual(options = {}) {
  for (const key of keys) {
    if (key === "resize") $(key).value = options[key] || "crop";
    else if (key.endsWith("_bytes")) $(key).value = options[key] / 1000 || "";
    else $(key).value = options[key] || "";
  }
}

function getSettings() {
  if (activeTab === "describe") {
    const text = $("instructions").value.trim();
    if (!text) throw new Error("Describe your requirements or choose a quick preset.");
    return {text};
  }
  const options = {};
  for (const key of keys) {
    const field = $(key);
    if (!field.checkValidity()) throw new Error("Check the " + field.parentNode.firstChild.textContent.toLowerCase() + " field.");
    if (!field.value) continue;
    options[key] = field.type === "number" ? Math.round(+field.value * (key.endsWith("_bytes") ? 1000 : 1)) : field.value;
  }
  return options;
}

async function readScreenshot(file) {
  if (file.size > maxFile) return note("Use a screenshot up to " + size(maxFile) + ".", true);
  loading("Reading screenshot…");
  note();
  try {
    const response = await request("/api/requirements", {method: "POST", body: file});
    const {rules, nebius, reader} = await response.json();
    fillManual(rules);
    switchTab("manual");
    showProof(nebius);
    note(reader && !nebius
      ? reader + " read the screenshot. Check the values before continuing."
      : "Check the values read from your screenshot before continuing.");
  } catch (e) {
    note(e.message, true);
  } finally { loading(); }
}
$("readExample").onclick = async () => {
  try {
    const response = await request("/assets/requirements.png");
    await readScreenshot(await response.blob());
  } catch (e) { note(e.message, true); }
};

function showResult({meta, url}) {
  if (resultUrl) URL.revokeObjectURL(resultUrl);
  resultUrl = url;
  const pdf = meta.format === "PDF";
  const preview = document.createElement(pdf ? "a" : "img");
  if (pdf) {
    preview.textContent = "Preview PDF ↗";
    preview.target = "_blank";
    preview.rel = "noopener";
    preview.href = url;
  } else {
    preview.alt = "Processed file preview";
    preview.src = url;
  }
  $("outputPreview").replaceChildren(preview);
  $("stats").replaceChildren();
  function row(label, value) {
    const stat = document.createElement("div");
    stat.className = "stat";
    stat.append(label);
    const strong = document.createElement("strong");
    strong.textContent = value;
    stat.append(strong);
    $("stats").append(stat);
  }
  row("Format", meta.format);
  if (pdf) row("Pages", meta.pages);
  else row("Dimensions", meta.width + " × " + meta.height + " px");
  row("File size", size(selected.size) + " → " + size(meta.bytes));
  if (readerProof) {
    row("Read by Nebius", readerProof.model);
    row("Response time", readerProof.latencyMs + " ms");
    if (readerProof.total_tokens !== undefined) row("Tokens used", readerProof.total_tokens);
  }
  if (meta.worker === "Luxor") row("Processed by", "Luxor Agent Cloud");
  $("download").href = url;
  $("download").download = "formfit." + types[meta.format];
  $("result").showModal();
}
$("submit").onclick = async () => {
  if (activeTab === "screen") return $("screenshot").click();
  if (!selected) {
    $("drop").focus();
    return note("Upload a file or try the sample first.", true);
  }
  note();
  try {
    const settings = getSettings();
    loading("Fitting your file…");
    showResult(await convert(selected, settings));
  } catch (e) { note(e.message, true); }
  finally { loading(); }
};
$("reset").onclick = () => {
  $("result").close();
  choose(null);
  $("instructions").value = "";
  fillManual();
  updateDescription();
  switchTab("describe");
  $("drop").focus();
};

for (const button of all("[data-modal]")) button.onclick = () => $(button.dataset.modal).showModal();
for (const button of all(".close")) button.onclick = () => button.closest("dialog").close();
for (const dialog of all("dialog")) {
  dialog.onclick = e => {
    const {left, top, right, bottom} = dialog.getBoundingClientRect();
    if (e.target === dialog && (e.clientX < left || e.clientX > right || e.clientY < top || e.clientY > bottom)) dialog.close();
  };
}
$("result").onclose = () => {
  URL.revokeObjectURL(resultUrl);
  $("outputPreview").replaceChildren();
  $("download").removeAttribute("href");
};

// Only settings and a boolean go to /api/brain. The browser holds the file until YES.
let chatState, chatUrl, attachment, attachmentUrl, turnsTimer, turnRequest;
function bubble(text, mine = false) {
  const line = document.createElement("div");
  line.textContent = text;
  if (mine) line.className = "mine";
  $("chat").append(line);
  $("chat").scrollTop = $("chat").scrollHeight;
  return line;
}
function chatActions(started) {
  $("chatStart").hidden = started;
  $("chatReset").hidden = !started;
  $("chatSample").hidden = Boolean(attachment || chatState.sample);
  $("chatAttach").querySelector("span").textContent = attachment ? "Replace file" : "Attach file";
}
function clearAttachment() {
  if (attachmentUrl) URL.revokeObjectURL(attachmentUrl);
  attachment = attachmentUrl = null;
  $("attachmentPreview").removeAttribute("src");
  $("attachmentName").textContent = $("attachmentSize").textContent = "";
  $("attachment").hidden = true;
}
function attachFile(file) {
  const extension = file.name.split(".").pop().toLowerCase();
  const accepted = $("chatFile").accept.split(",");
  if (!file.size || file.size > maxFile || !accepted.includes("." + extension)) {
    if (attachment) $("chatRemove").click();
    bubble("Choose a file up to " + size(maxFile) + " (" + $("formats").textContent + ").");
    return;
  }
  const message = $("message");
  if (attachment || chatState.sample) {
    message.value = "";
    chatState = {sample:false, rules:null};
  }
  clearAttachment();
  attachment = file;
  chatState.attached = true;
  const preview = $("attachmentPreview");
  preview.hidden = true;
  $("attachmentIcon").removeAttribute("hidden");
  if (["jpg", "jpeg", "png", "webp"].includes(extension)) {
    attachmentUrl = URL.createObjectURL(file);
    preview.onload = () => {
      if (attachment !== file) return;
      preview.hidden = false;
      $("attachmentIcon").setAttribute("hidden", "");
    };
    preview.src = attachmentUrl;
  }
  $("attachmentName").textContent = file.name;
  $("attachmentSize").textContent = size(file.size) + " · Uploads after YES";
  $("attachment").hidden = false;
  chatActions(true);
  if (chatState.rules && !message.value.trim()) {
    return sendMessage("");
  }
  if (!message.value.trim()) message.value = extension === "pdf" ? "PDF under 1 MB" : "JPG 200 × 230 under 50 KB";
  bubble("Edit the settings below or send them to review.");
}
fileInput("chatAttach", "chatFile", attachFile, text => bubble(text));
$("chatRemove").onclick = () => {
  clearAttachment();
  chatState = {sample:false, rules:null};
  $("message").value = "";
  chatActions(true);
  bubble("Removed the attachment and its settings.");
};
function resetChat() {
  clearAttachment();
  if (chatUrl) URL.revokeObjectURL(chatUrl);
  chatUrl = null;
  chatState = {sample: false, rules: null};
  $("message").value = "";
  $("chat").replaceChildren();
  bubble("Attach a photo or PDF, or try a sample. Send START for help.");
  chatActions(false);
}
$("chatReset").onclick = resetChat;
$("chatStart").onclick = () => sendMessage("START");
$("chatSample").onclick = () => {
  const img = document.createElement("img");
  img.src = samplePath;
  img.alt = "Sample portrait";
  $("chat").append(img);
  chatState.sample = true;
  chatActions(true);
  if (!$("message").value.trim()) $("message").value = chatState.rules ? "Yes" : sampleRule;
  $("chat").scrollTop = $("chat").scrollHeight;
  if (window.matchMedia?.("(pointer: fine)").matches) $("message").focus();
};
$("compose").onsubmit = e => {
  e.preventDefault();
  return sendMessage($("message").value.trim());
};
function chatDownload(url, format) {
  if (chatUrl) URL.revokeObjectURL(chatUrl);
  chatUrl = url;
  const link = document.createElement("a");
  link.href = url;
  link.download = "formfit." + types[format];
  link.textContent = "Download " + link.download;
  $("chat").querySelector("a")?.remove();
  $("chat").append(link);
}
async function sendMessage(message) {
  if ($("message").disabled || (!message && !attachment)) return;
  if (message) bubble(message, true);
  $("message").value = "";
  const progress = bubble("Working…");
  const controls = all("#tester button, #tester input");
  controls.forEach(c => c.disabled = true);
  try {
    const response = await request("/api/brain", {
      method: "POST", headers: {"Content-Type":"application/json"},
      body: JSON.stringify({message, state: chatState})
    });
    const {reply, state, file, action, settings} = await response.json();
    if (action === "fit") {
      if (!attachment || !chatState.rules) throw new Error("Attach a file and confirm its settings.");
      progress.textContent = "Fitting your file…";
      const {meta, url} = await convert(attachment, settings);
      const details = meta.format === "PDF" ? meta.pages + " page(s)" : meta.width + " × " + meta.height + " px";
      progress.textContent = "Ready! " + meta.format + " · " + details + " · " + size(meta.bytes);
      chatDownload(url, meta.format);
      clearAttachment();
      chatState = {sample:false, rules:null};
      chatActions(true);
      return;
    }
    chatState = state;
    if (!state.attached) clearAttachment();
    progress.textContent = reply;
    chatActions(true);
    if ((state.attached || state.sample) && state.rules) $("message").value = "Yes";
    if (file) {
      const bytes = Uint8Array.from(atob(file.data), c => c.charCodeAt(0));
      if (bytes.length !== file.meta.bytes) throw new Error("Download incomplete. Try again.");
      const mime = file.meta.format === "PDF" ? "application/pdf" : "image/" + file.meta.format.toLowerCase();
      chatDownload(URL.createObjectURL(new Blob([bytes], {type:mime})), file.meta.format);
    }
  } catch (e) {
    progress.textContent = e.message;
    $("message").value = message;
  } finally {
    controls.forEach(c => c.disabled = false);
    $("chat").scrollTop = $("chat").scrollHeight;
    if (window.matchMedia?.("(pointer: fine)").matches) $("message").focus();
  }
}

async function refreshTurns() {
  const controller = new AbortController();
  turnRequest = controller;
  try {
    const res = await request("/api/turns", {cache:"no-store", signal:controller.signal});
    const {turns} = await res.json();
    if (controller.signal.aborted) return;
    const items = turns.map(turn => {
      const item = document.createElement("li");
      const label = document.createElement("b");
      label.textContent = turn.direction === "inbound" ? "Sender" : "FormFit";
      const time = document.createElement("time");
      time.dateTime = turn.timestamp;
      time.textContent = new Date(turn.timestamp).toLocaleTimeString([], {hour:"2-digit", minute:"2-digit"});
      const summary = document.createElement("span");
      summary.textContent = turn.text;
      item.append(label, time, summary);
      return item;
    });
    $("turns").replaceChildren(...items);
    $("turnStatus").textContent = items.length ? "Updates every 5 seconds" : "No recent messages. Browser tests stay private.";
  } catch {
    if (!controller.signal.aborted) $("turnStatus").textContent = "Couldn’t load activity. Retrying…";
  } finally {
    if (!controller.signal.aborted) turnsTimer = setTimeout(refreshTurns, 5000);
  }
}
function showActivity(active) {
  turnRequest?.abort();
  clearTimeout(turnsTimer);
  $("tryView").setAttribute("aria-pressed", String(!active));
  $("liveView").setAttribute("aria-pressed", String(active));
  $("tester").hidden = active;
  $("activity").hidden = !active;
  if (active) {
    $("turnStatus").textContent = "Checking for messages…";
    refreshTurns();
  }
}
$("liveView").onclick = () => showActivity(true);
$("tryView").onclick = () => showActivity(false);
$("messages").onclose = () => showActivity(false);

function configure({reader, worker, number, webProject, maxUpload, heic}) {
  if (maxUpload) {
    maxFile = maxUpload;
    for (const label of all(".uploadLimit")) label.textContent = size(maxFile);
  }
  if (heic === false) {
    $("formats").textContent = "JPG, PNG, WebP, PDF";
    for (const input of [$("file"), $("screenshot"), $("chatFile")]) input.accept = input.accept.replace(/,\.hei[cf]/g, "");
  }
  const external = worker === "Luxor";
  $("filePrivacy").textContent = external ?
    "Files are processed in a temporary Luxor sandbox. FormFit closes the session after each job." :
    "FormFit processes files on this server. It does not keep a copy after returning your result. Your browser holds a preview until you remove it or leave.";
  $("screenPrivacy").textContent = reader === "Nebius" ?
    "Screenshots are sent to Nebius for AI extraction. Crop away personal information first." :
    "Typed rules and manual settings are interpreted on the FormFit server.";
  $("readerNote").textContent = reader === "Basic OCR"
    ? "Basic OCR works best with a close crop of clear, printed text. Check the numbers before fitting."
    : "Crop to one file’s requirements. " + (reader || "FormFit") + " will read the rules for you to review.";
  if (external) $("trustText").textContent = "Files are processed in a temporary Luxor sandbox.";
  else if (reader === "Nebius") $("trustText").textContent = "FormFit keeps no files. Screenshots are read by Nebius.";
  if (/^\+\d{7,15}$/.test(number)) {
    $("messageHelp").textContent = "Use this chat or text START on iPhone or Android.";
    for (const link of [$("sms"), $("smsDialog")]) {
      link.hidden = false;
      link.href = "sms:" + number + "?&body=START";
    }
    $("smsDialog").textContent = "Text START to " + number;
  }
  if (webProject && location.protocol === "https:" &&
      !["localhost", "127.0.0.1", "[::1]"].includes(location.hostname) && !navigator.webdriver) {
    const script = document.createElement("script");
    script.src = "https://app.merryshipmas.com/u.js";
    script.dataset.project = webProject;
    script.async = true;
    document.head.append(script);
  }
}
resetChat();
switchTab("describe");
configure({});
request("/api/status").then(r => r.json()).then(configure).catch(() => note("The FormFit server is unavailable.", true));
