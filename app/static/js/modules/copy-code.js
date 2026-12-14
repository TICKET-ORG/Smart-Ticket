// app/static/js/modules/copy-code.js
//
// "Copy" buttons for the pass codes shown in the admin panel. The code is the
// same value the holder's QR encodes, so it is safe to read out or paste into
// the gate's manual entry field. Nothing is fetched: the value lives in the
// button's data attribute.

async function writeToClipboard(value) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(value);
    return;
  }

  // Older browsers (and non-secure origins) still need a manual selection.
  const field = document.createElement("textarea");
  field.value = value;
  field.setAttribute("readonly", "");
  field.style.position = "fixed";
  field.style.top = "-1000px";
  field.style.opacity = "0";
  document.body.append(field);
  field.select();
  const copied = document.execCommand("copy");
  field.remove();

  if (!copied) {
    throw new Error("copy-rejected");
  }
}

export function initCopyCode() {
  const buttons = document.querySelectorAll("[data-copy-code]");
  if (!buttons.length) {
    return;
  }

  buttons.forEach((button) => {
    button.addEventListener("click", async () => {
      const label = button.dataset.copyLabel || button.textContent;
      button.dataset.copyLabel = label;

      try {
        await writeToClipboard(button.dataset.copyCode || "");
        button.textContent = "Copied";
        button.dataset.copyState = "done";
      } catch {
        button.textContent = "Copy failed";
        button.dataset.copyState = "failed";
      }

      window.setTimeout(() => {
        button.textContent = label;
        delete button.dataset.copyState;
      }, 1600);
    });
  });
}
