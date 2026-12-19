/* PixelVault front end: plain JavaScript, no frameworks.
   It talks to the Flask API with fetch():
     image -> multipart FormData (fields: image, password)
     text  -> JSON ({text, password})                                      */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const MAX_BYTES = 10 * 1024 * 1024;
  const MAX_TEXT = 100000;
  const ALLOWED = [".png", ".jpg", ".jpeg", ".bmp", ".webp"];

  const state = { mode: "image", action: "encrypt", file: null, previewUrl: null };

  const el = {
    modeBtns: document.querySelectorAll("#modeSeg button"),
    actionBtns: document.querySelectorAll("#actionSeg button"),
    imagePane: $("imagePane"), textPane: $("textPane"),
    dropzone: $("dropzone"), fileInput: $("fileInput"),
    dzEmpty: $("dzEmpty"), dzPreview: $("dzPreview"), previewImg: $("previewImg"), fileName: $("fileName"),
    dzTitle: $("dzTitle"), textInput: $("textInput"), textLabel: $("textLabel"), counter: $("counter"),
    password: $("password"), showBtn: $("showBtn"), processBtn: $("processBtn"), processLabel: $("processLabel"),
    status: $("status"), result: $("result"), imageResult: $("imageResult"), textResult: $("textResult"),
    origImg: $("origImg"), procImg: $("procImg"), origCap: $("origCap"), procCap: $("procCap"),
    downloadBtn: $("downloadBtn"), againBtn: $("againBtn"),
    textOutput: $("textOutput"), outLabel: $("outLabel"),
    copyBtn: $("copyBtn"), textDownloadBtn: $("textDownloadBtn"), clearBtn: $("clearBtn"),
  };

  /* ---------- status line ---------- */
  function showStatus(kind, message) {
    el.status.hidden = false;
    el.status.className = "status " + kind;
    el.status.textContent = "";
    if (kind === "loading") {
      const s = document.createElement("span");
      s.className = "spinner";
      el.status.appendChild(s);
    }
    el.status.appendChild(document.createTextNode(message));
  }
  function hideStatus() { el.status.hidden = true; }

  /* ---------- mode and action ---------- */
  function render() {
    const isImage = state.mode === "image", enc = state.action === "encrypt";
    el.modeBtns.forEach((b) => { const on = b.dataset.mode === state.mode; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); });
    el.actionBtns.forEach((b) => { const on = b.dataset.action === state.action; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); });
    el.imagePane.hidden = !isImage;
    el.textPane.hidden = isImage;
    el.dzTitle.textContent = enc ? "Upload your image" : "Upload your encrypted image";
    el.textLabel.textContent = enc ? "Text to encrypt" : "Encrypted text (Base64) to decrypt";
    el.textInput.placeholder = enc
      ? "Type or paste text. Urdu, Arabic, emoji and other Unicode work."
      : "Paste the Base64 text that PixelVault gave you.";
    el.processLabel.textContent = isImage ? "Process Image" : (enc ? "Encrypt Text" : "Decrypt Text");
    el.outLabel.textContent = enc ? "Encrypted text (Base64)" : "Decrypted text";
    el.origCap.textContent = enc ? "Original Image" : "Encrypted Image";
    el.procCap.textContent = enc ? "Encrypted Image" : "Decrypted Image";
    el.result.hidden = true;
    hideStatus();
  }
  el.modeBtns.forEach((b) => b.addEventListener("click", () => { state.mode = b.dataset.mode; render(); }));
  el.actionBtns.forEach((b) => b.addEventListener("click", () => { state.action = b.dataset.action; render(); }));

  /* ---------- image selection ---------- */
  function setFile(file) {
    hideStatus();
    if (!file) return;
    const ext = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
    if (!ALLOWED.includes(ext)) return showStatus("error", "Unsupported file type. Use PNG, JPG, BMP or WebP.");
    if (file.size > MAX_BYTES) return showStatus("error", "The image is larger than 10 MB.");
    if (state.previewUrl) URL.revokeObjectURL(state.previewUrl);
    state.file = file;
    state.previewUrl = URL.createObjectURL(file);
    el.previewImg.src = state.previewUrl;
    el.fileName.textContent = file.name;
    el.dzEmpty.hidden = true;
    el.dzPreview.hidden = false;
  }
  function resetFile() {
    if (state.previewUrl) URL.revokeObjectURL(state.previewUrl);
    state.file = null; state.previewUrl = null;
    el.fileInput.value = "";
    el.dzEmpty.hidden = false; el.dzPreview.hidden = true;
  }
  el.dropzone.addEventListener("click", () => el.fileInput.click());
  el.dropzone.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); el.fileInput.click(); } });
  el.fileInput.addEventListener("change", () => setFile(el.fileInput.files[0]));
  ["dragenter", "dragover"].forEach((t) => el.dropzone.addEventListener(t, (e) => { e.preventDefault(); el.dropzone.classList.add("drag"); }));
  ["dragleave", "drop"].forEach((t) => el.dropzone.addEventListener(t, (e) => { e.preventDefault(); el.dropzone.classList.remove("drag"); }));
  el.dropzone.addEventListener("drop", (e) => setFile(e.dataTransfer.files[0]));

  /* ---------- text counter and password ---------- */
  el.textInput.addEventListener("input", () => {
    el.counter.textContent = [...el.textInput.value].length.toLocaleString() + " / " + MAX_TEXT.toLocaleString();
  });
  el.showBtn.addEventListener("click", () => {
    const show = el.password.type === "password";
    el.password.type = show ? "text" : "password";
    el.showBtn.textContent = show ? "Hide" : "Show";
    el.showBtn.setAttribute("aria-pressed", show);
    el.showBtn.setAttribute("aria-label", show ? "Hide password" : "Show password");
  });
  function validPassword() {
    const v = el.password.value;
    if (!/^[0-9]{1,10}$/.test(v) || Number(v) > 4294967295) {
      showStatus("error", "Password must be a whole number from 0 to 4294967295 (digits only).");
      el.password.focus();
      return false;
    }
    return true;
  }

  /* ---------- talking to Flask ---------- */
  async function callApi(url, options) {
    let response;
    try { response = await fetch(url, options); }
    catch (_) { throw new Error("Could not reach the PixelVault server. Is it still running?"); }
    let data = null;
    try { data = await response.json(); } catch (_) { /* not JSON */ }
    if (!response.ok || !data || !data.ok) throw new Error((data && data.error) || "Request failed (" + response.status + ").");
    return data;
  }

  async function process() {
    hideStatus();
    if (state.mode === "image" && !state.file) return showStatus("error", "Choose an image file first.");
    if (state.mode === "text") {
      const text = el.textInput.value;
      if (text === "") return showStatus("error", "Enter some text first.");
      if ([...text].length > MAX_TEXT) return showStatus("error", "Text is too long. The maximum is 100,000 characters.");
    }
    if (!validPassword()) return;

    el.processBtn.disabled = true;
    showStatus("loading", state.mode === "image" ? "Processing image…" : "Processing text…");
    try {
      if (state.mode === "image") {
        const form = new FormData();
        form.append("image", state.file);
        form.append("password", el.password.value);
        const data = await callApi("/api/image/" + state.action, { method: "POST", body: form });
        el.origImg.src = state.previewUrl;
        el.procImg.src = data.url + "?t=" + Date.now();
        el.downloadBtn.href = data.download_url;
        el.imageResult.hidden = false; el.textResult.hidden = true;
      } else {
        const data = await callApi("/api/text/" + state.action, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: el.textInput.value, password: el.password.value }),
        });
        el.textOutput.value = data.result;
        el.imageResult.hidden = true; el.textResult.hidden = false;
      }
      el.result.hidden = false;
      showStatus("ok", state.action === "encrypt" ? "Encrypted successfully." : "Decrypted successfully. A wrong password would give garbage, not an error.");
      el.result.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) {
      el.result.hidden = true;
      showStatus("error", err.message);
    } finally {
      el.processBtn.disabled = false;
    }
  }
  el.processBtn.addEventListener("click", process);
  el.password.addEventListener("keydown", (e) => { if (e.key === "Enter") process(); });

  /* ---------- result buttons ---------- */
  el.againBtn.addEventListener("click", () => {
    resetFile(); el.result.hidden = true; hideStatus();
    $("tool").scrollIntoView({ behavior: "smooth" });
  });
  el.copyBtn.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(el.textOutput.value); }
    catch (_) { el.textOutput.select(); document.execCommand("copy"); }
    showStatus("ok", "Copied to clipboard.");
  });
  el.textDownloadBtn.addEventListener("click", () => {
    const blob = new Blob([el.textOutput.value], { type: "text/plain;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = state.action === "encrypt" ? "pixelvault_encrypted.txt" : "pixelvault_decrypted.txt";
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });
  el.clearBtn.addEventListener("click", () => {
    el.textInput.value = ""; el.textOutput.value = "";
    el.counter.textContent = "0 / " + MAX_TEXT.toLocaleString();
    el.result.hidden = true; hideStatus(); el.textInput.focus();
  });

  /* ---------- theme ---------- */
  const root = document.documentElement, themeBtn = $("themeBtn");
  function applyTheme(t) {
    root.dataset.theme = t;
    themeBtn.setAttribute("aria-label", t === "dark" ? "Switch to light theme" : "Switch to dark theme");
  }
  let saved = null;
  try { saved = localStorage.getItem("pv-theme"); } catch (_) { /* storage blocked */ }
  applyTheme(saved || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  themeBtn.addEventListener("click", () => {
    const next = root.dataset.theme === "dark" ? "light" : "dark";
    applyTheme(next);
    try { localStorage.setItem("pv-theme", next); } catch (_) { /* ignore */ }
  });

  /* ---------- nav highlight ---------- */
  const links = [...document.querySelectorAll("nav a")];
  const sections = links.map((a) => document.querySelector(a.getAttribute("href")));
  const io = new IntersectionObserver((entries) => {
    entries.forEach((en) => {
      if (en.isIntersecting) links.forEach((a, i) => a.classList.toggle("active", sections[i] === en.target));
    });
  }, { rootMargin: "-35% 0px -55% 0px" });
  sections.forEach((s) => s && io.observe(s));

  render();
})();
