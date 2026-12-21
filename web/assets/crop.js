"use strict";

// FormFit's Shelled prototype, adapted from React to the existing dialog and controls.
// Images stay in the browser until Fit my file is selected.
(() => {
  let original, draft, history, settings;
  const widthField = $("cropWidth"), heightField = $("cropHeight");
  const source = $("previewImg"), canvas = $("cropOutput");

  function validDimensions(width, height) {
    if (!Number.isInteger(width) || !Number.isInteger(height) || width < 1 || height < 1 ||
        width > 6000 || height > 6000) return "Enter whole dimensions from 1 to 6,000 pixels.";
    if (width * height > 24000000) return "Output is limited to 24 million pixels.";
    return "";
  }

  function drawPreview(image, width, height, mode) {
    const ctx = canvas.getContext("2d");
    // Limit display resolution while preserving the selected crop rectangle.
    const scale = Math.min(1, 720 / Math.max(width, height));
    canvas.width = Math.max(1, Math.round(width * scale));
    canvas.height = Math.max(1, Math.round(height * scale));
    ctx.scale(canvas.width / width, canvas.height / height);
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, width, height);
    const sourceWidth = image.naturalWidth, sourceHeight = image.naturalHeight;
    const sourceRatio = sourceWidth / sourceHeight, targetRatio = width / height;
    const frame = $("originalFrame");
    frame.style.aspectRatio = sourceWidth + " / " + sourceHeight;
    frame.style.width = Math.min(100, 100 * sourceRatio) + "%";
    $("cropBox").hidden = mode === "pad";
    if (mode === "crop") {
      let sw = sourceWidth, sh = sourceHeight, sx = 0, sy = 0;
      if (sourceRatio > targetRatio) {
        sw = sourceHeight * targetRatio;
        sx = (sourceWidth - sw) / 2;
      } else {
        sh = sourceWidth / targetRatio;
        sy = (sourceHeight - sh) / 2;
      }
      $("cropBox").style.width = 100 * sw / sourceWidth + "%";
      $("cropBox").style.height = 100 * sh / sourceHeight + "%";
      ctx.drawImage(image, sx, sy, sw, sh, 0, 0, width, height);
      return "The outlined area stays in your photo.";
    }
    const fit = Math.min(width / sourceWidth, height / sourceHeight);
    const dw = Math.max(1, Math.round(sourceWidth * fit)), dh = Math.max(1, Math.round(sourceHeight * fit));
    ctx.drawImage(image, Math.round((width - dw) / 2), Math.round((height - dh) / 2), dw, dh);
    if (dw === width && dh === height) return "The whole photo fits without padding.";
    return (width - dw || height - dh) + " px of white padding across the " +
      (width !== dw ? "left and right sides." : "top and bottom.");
  }

  function render(restore = false) {
    if (restore) {
      widthField.value = draft.width;
      heightField.value = draft.height;
    }
    const error = validDimensions(draft.width, draft.height);
    $("applyCrop").disabled = Boolean(error);
    $("undoCrop").disabled = !history.length;
    $("centerCrop").setAttribute("aria-pressed", String(draft.resize === "crop"));
    $("padPhoto").setAttribute("aria-pressed", String(draft.resize === "pad"));
    $("cropNote").classList.toggle("error", Boolean(error));
    if (error) {
      $("cropNote").textContent = error;
      return;
    }
    $("outputSize").textContent = draft.width + " × " + draft.height;
    $("cropNote").textContent = drawPreview(source, draft.width, draft.height, draft.resize);
  }

  function changeSetting(key, value) {
    if (value === draft[key]) return;
    history.push(draft);
    if (history.length > 20) history.shift();
    draft = {...draft, [key]:value};
    render();
  }

  $("previewCrop").onclick = async () => {
    const file = selected;
    if (!file || busy || !source.naturalWidth) return;
    note();
    loading("Reading settings…");
    try {
      settings = {};
      if (activeTab === "manual") settings = getSettings();
      else if (activeTab === "describe" && $("instructions").value.trim()) {
        settings = await (await request("/api/rules", {method:"POST",body:$("instructions").value.trim()})).json();
      }
      if (settings.format === "PDF") throw new Error("Select an image format to preview a crop.");
      const ratio = source.naturalWidth / source.naturalHeight;
      const width = settings.width || (settings.height ? Math.round(settings.height * ratio) : 200);
      const height = settings.height || (settings.width ? Math.round(settings.width / ratio) : 230);
      original = {width, height, resize:settings.resize || "crop"};
      draft = original;
      history = [];
      $("cropSource").src = source.src;
      $("sourceSize").textContent = source.naturalWidth + " × " + source.naturalHeight;
      canvas.width = 0;
      $("cropBox").hidden = true;
      $("outputSize").textContent = "";
      render(true);
      $("framing").showModal();
    } catch (error) { note(error.message, true); }
    finally { loading(); }
  };
  widthField.oninput = () => changeSetting("width", Number(widthField.value));
  heightField.oninput = () => changeSetting("height", Number(heightField.value));
  $("centerCrop").onclick = () => changeSetting("resize", "crop");
  $("padPhoto").onclick = () => changeSetting("resize", "pad");
  $("undoCrop").onclick = () => {
    if (history.length) draft = history.pop();
    render(true);
  };
  $("resetCrop").onclick = () => {
    history = [];
    draft = original;
    render(true);
  };
  $("framing").onclose = () => {
    $("cropSource").removeAttribute("src");
    canvas.width = 0;
  };
  $("applyCrop").onclick = () => {
    if (validDimensions(draft.width, draft.height)) return;
    fillManual({...settings, ...draft});
    switchTab("manual");
    $("framing").close();
    $("submit").focus();
  };
})();
