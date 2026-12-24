// Keeps what is being written in a step's note on this device until it is saved: on the phone the app is often
// closed while the book is open. Text the server already has always wins over the kept copy.
(() => {
  for (const field of document.querySelectorAll("textarea[name=note]")) {
    const key = `draft:${field.id}`;
    if (field.dataset.saved) localStorage.removeItem(key);
    else if (!field.value) field.value = localStorage.getItem(key) ?? "";
    field.addEventListener("input", () => localStorage.setItem(key, field.value));
  }
})();
