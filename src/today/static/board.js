// Project board: drag cards, pick tags, and keep drafts, scroll and focus when htmx replaces #board or #drawer.
// Loaded by base.html because hx-boost swaps only the body: scripts in a page's own head would be missed.
(() => {
  const FIELDS = "textarea, input[type=text]";
  const byId = (id) => document.getElementById(id);
  // data-draft: refused by the server, which sent it back as the field's own value.
  const isDirty = (field) => field.value !== field.defaultValue || ("draft" in field.dataset && field.value !== "");
  const hasDrafts = (...ids) => ids.some((id) => [...(byId(id)?.querySelectorAll(FIELDS) ?? [])].some(isDirty));
  const isOurs = (target) => target?.id === "board" || target?.id === "drawer";

  // --- swaps
  let kept = null;

  // Opening or closing a card replaces the drawer; a tab, a filter or ABOUT replaces the whole page.
  document.addEventListener("htmx:beforeRequest", (event) => {
    const { target } = event.detail;
    const loses = target === document.body ? hasDrafts("board", "drawer") : target?.id === "drawer" && hasDrafts("drawer");
    if (loses && !confirm(byId("drawer").dataset.confirm)) event.preventDefault();
  });
  window.addEventListener("beforeunload", (event) => hasDrafts("board", "drawer") && event.preventDefault());

  document.addEventListener("htmx:beforeSwap", (event) => {
    // A late answer (an evaluation takes a minute) to a form of a page that is not open any more.
    if (event.detail.target === document.body && !event.detail.requestConfig.elt.isConnected) event.detail.shouldSwap = false;
    const { target, shouldSwap, requestConfig } = event.detail;
    if (!isOurs(target) || !shouldSwap) return;
    const source = requestConfig.elt;
    kept = {
      // From the document, not the target: a form in the drawer also replaces the board.
      scrolls: [...document.querySelectorAll("[data-scroll]")].map((el) => [el.id, el.scrollLeft, el.scrollTop]),
      // Dates not applied yet are worth keeping, but not worth a question when leaving.
      drafts: [...target.querySelectorAll(`${FIELDS}, input[type=date]`)]
        .filter((field) => field.form !== source && isDirty(field))
        .map((field) => [field.id, field.value]),
      card: source.closest("[data-card]")?.dataset.card,
    };
  });

  const restoreScroll = () => {
    for (const [id, left, top] of kept?.scrolls ?? []) byId(id)?.scrollTo({ left, top, behavior: "instant" });
  };
  document.addEventListener("htmx:afterSwap", restoreScroll);

  document.addEventListener("htmx:afterSettle", () => {
    if (!kept) return;
    restoreScroll();
    const { drafts, card } = kept;
    kept = null;
    for (const [id, value] of drafts) {
      const field = byId(id);
      if (!field) continue;
      field.value = value;
      const form = field.closest("details");
      if (form) form.open = true;
    }
    if (byId("drawer-title") && !byId("drawer").contains(document.activeElement)) byId("drawer-title").focus();
    else if (document.activeElement === document.body) byId(`card-${card}-open`)?.focus({ preventScroll: true });
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") byId("drawer-close")?.click();
  });

  // --- tags: a click on an existing tag adds it to the field or takes it out
  document.addEventListener("click", (event) => {
    const pick = event.target.closest("[data-pick]");
    if (!pick) return;
    const field = byId(pick.dataset.field);
    const tags = field.value.split(",").map((tag) => tag.trim()).filter(Boolean);
    const rest = tags.filter((tag) => tag.toLowerCase() !== pick.dataset.pick);
    field.value = (rest.length < tags.length ? rest : [...tags, pick.dataset.pick]).join(", ");
  });

  // --- the open project's tab may be off to the side
  const showTab = () => document.querySelector(".project-tabs [aria-current]")?.scrollIntoView({ block: "nearest", inline: "center" });
  document.addEventListener("DOMContentLoaded", showTab);
  document.addEventListener("htmx:afterSwap", (event) => isOurs(event.detail.target) || showTab());

  // --- drag and drop (mouse; on the phone the open card has a button per column)
  let dragged = null;
  let home = null; // where it was: [list, next card]
  let sending = false;

  const goHome = () => home && home[0].insertBefore(dragged, home[1]);

  document.addEventListener("dragstart", (event) => {
    const card = event.target.closest?.(".card");
    if (!card) return;
    if (sending) return event.preventDefault(); // the answer is about to replace this card
    dragged = card;
    home = [card.parentElement, card.nextElementSibling];
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", card.id);
    requestAnimationFrame(() => card.classList.add("is-dragged"));
  });

  document.addEventListener("dragover", (event) => {
    const list = dragged && event.target.closest?.(".column")?.querySelector(".cards");
    if (!list) return;
    event.preventDefault();
    const next = [...list.children].find((card) => {
      const box = card.getBoundingClientRect();
      return card !== dragged && event.clientY < box.top + box.height / 2;
    });
    if (dragged.parentElement !== list || dragged.nextElementSibling !== (next ?? null)) list.insertBefore(dragged, next ?? null);
  });

  document.addEventListener("drop", (event) => {
    if (!dragged || !event.target.closest?.(".column")) return;
    event.preventDefault();
    const [list, next] = home;
    if (dragged.parentElement === list && dragged.nextElementSibling === next) return;
    sending = true;
    htmx.ajax("POST", dragged.dataset.move, {
      source: "#board",
      target: "#board",
      select: "#board",
      swap: "outerHTML show:none",
      values: { stage: dragged.parentElement.dataset.stage, after: dragged.previousElementSibling?.dataset.card ?? 0 },
    });
  });

  document.addEventListener("dragend", () => {
    if (!dragged) return;
    dragged.classList.remove("is-dragged");
    if (sending) return;
    goHome(); // dropped outside the board, or cancelled
    dragged = home = null;
  });

  document.addEventListener("htmx:afterRequest", (event) => {
    if (!sending || !event.detail.requestConfig.path.includes("/move")) return;
    if (!event.detail.successful) goHome();
    sending = false;
    dragged = home = null;
  });
})();
