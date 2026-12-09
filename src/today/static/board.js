// Project board: every form answer replaces #board. Put back what was typed elsewhere in it, and the focus.
// Loaded by base.html because hx-boost swaps only the body: scripts in a page's own head would be missed.
(() => {
  let kept = null;

  document.addEventListener("htmx:beforeSwap", (event) => {
    const { target, shouldSwap, requestConfig } = event.detail;
    if (target.id !== "board" || !shouldSwap) return;
    const form = requestConfig.elt;
    kept = {
      drafts: [...target.querySelectorAll("textarea")]
        .filter((area) => area.form !== form && area.value !== area.defaultValue)
        .map((area) => [area.id, area.value]),
      button: requestConfig.triggeringEvent?.submitter?.id,
      card: form.closest(".card")?.id,
    };
  });

  document.addEventListener("htmx:afterSettle", () => {
    if (!kept) return;
    const { drafts, button, card } = kept;
    kept = null;
    for (const [id, value] of drafts) {
      const area = document.getElementById(id);
      if (!area) continue;
      area.value = value;
      const editor = area.closest("details");
      if (editor) editor.open = true;
    }
    if (document.activeElement !== document.body) return;
    // The button may be gone (first card, other stage, deleted): then the card, then the add button.
    const candidates = [`[id="${button}"]`, `[id="${card}"] button`, "#cards-add"];
    for (const selector of candidates) {
      document.querySelector(selector)?.focus({ preventScroll: true }); // a hidden button does not take it
      if (document.activeElement !== document.body) return;
    }
  });
})();
