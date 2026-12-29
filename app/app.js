// Buttons, search, expandable rows, and recovering from a lost connection.
(() => {
  // ---- Buttons in lists all report through the `clicked` input.
  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-click]");
    if (!button) return;
    if (button.dataset.confirm && !window.confirm(button.dataset.confirm)) return;
    Shiny.setInputValue(
      "clicked",
      { name: button.dataset.click, target: button.dataset.targetId ? Number(button.dataset.targetId) : null },
      { priority: "event" },
    );
  });

  // ---- Expandable plants. What is open is remembered here, because the server
  // redraws the whole list after every change.
  const open = new Set();
  const search = () => document.getElementById("plant_search")?.value.trim().toLowerCase() ?? "";

  function setExpanded(body, expanded) {
    body.querySelector(".expand").setAttribute("aria-expanded", expanded);
    body.rows[1].hidden = !expanded;
  }

  function arrange() {
    const words = search().split(/\s+/).filter(Boolean);
    let matches = 0;
    for (const place of document.querySelectorAll("details.location")) {
      const bodies = [...place.querySelectorAll("tbody[data-search]")];
      let shown = 0;
      for (const body of bodies) {
        body.hidden = !words.every((word) => body.dataset.search.includes(word));
        if (!body.hidden) shown += 1;
        setExpanded(body, open.has(body.dataset.key));
      }
      matches += shown;
      place.hidden = words.length > 0 && shown === 0;
      place.open = words.length > 0 ? shown > 0 : open.has(place.dataset.key);
    }
    const none = document.querySelector(".no-match");
    if (none) none.hidden = words.length === 0 || matches > 0;
  }

  document.addEventListener("input", (event) => {
    if (event.target.id === "plant_search") arrange();
  });

  document.addEventListener("click", (event) => {
    const summary = event.target.closest("details.location > summary");
    const row = event.target.closest(".summary-row");
    if (summary && !search()) {
      const place = summary.parentElement;
      place.open ? open.delete(place.dataset.key) : open.add(place.dataset.key);
    } else if (row) {
      const body = row.parentElement;
      open.has(body.dataset.key) ? open.delete(body.dataset.key) : open.add(body.dataset.key);
      setExpanded(body, open.has(body.dataset.key));
    }
  });

  // ---- Lost connections. Phones drop the connection when they sleep, and updates restart
  // the app. Shiny can't resume, so the page reloads itself as soon as the app answers.
  const ANSWER_MS = 6000; // Longest a working connection should take to react to a tap.
  let waiting = null;
  let reloading = false;
  let hiddenAt = 0;

  async function reload(lostTap) {
    if (reloading) return;
    reloading = true;
    const banner = document.createElement("div");
    banner.className = "reconnecting";
    banner.setAttribute("role", "status");
    banner.textContent = "Reconnecting...";
    document.body.append(banner);
    if (lostTap) sessionStorage.setItem("lostTap", "1");
    const tab = document.querySelector("#tab .nav-link.active")?.dataset.value;
    if (tab) sessionStorage.setItem("tab", tab);
    for (;;) {
      if (!document.hidden) {
        try {
          if ((await fetch("/login", { cache: "no-store", signal: AbortSignal.timeout(4000) })).ok) break;
        } catch {
          // Still unreachable.
        }
      }
      await new Promise((resolve) => setTimeout(resolve, 1500));
    }
    location.reload();
  }

  function expectAnswer(ms, isTap) {
    if (waiting) return;
    waiting = setTimeout(() => reload(isTap), ms);
  }

  // The server sends something back after every input, so silence means the connection is dead.
  document.addEventListener(
    "click",
    (event) => {
      const button = event.target.closest("[data-click], .modal .action-button");
      if (button && !button.dataset.confirm) expectAnswer(ANSWER_MS, true);
    },
    true,
  );

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      hiddenAt = Date.now();
    } else if (Date.now() - hiddenAt > 15000 && window.Shiny?.setInputValue) {
      Shiny.setInputValue("awake", Date.now(), { priority: "event" });
      expectAnswer(3000, false);
    }
  });

  function start() {
    $(document).on("shiny:message", () => {
      clearTimeout(waiting);
      waiting = null;
    });
    $(document).on("shiny:disconnected", () => reload(waiting !== null));
    $(document).on("shiny:value", (event) => {
      if (event.name === "plants_view") setTimeout(arrange);
    });
    $(document).one("shiny:connected", () => {
      const tab = sessionStorage.getItem("tab");
      sessionStorage.removeItem("tab");
      if (tab) document.querySelector(`#tab [data-value="${CSS.escape(tab)}"]`)?.click();
      if (sessionStorage.getItem("lostTap")) {
        sessionStorage.removeItem("lostTap");
        const note = document.createElement("div");
        note.className = "reconnecting";
        note.setAttribute("role", "status");
        note.textContent = "The connection had dropped. Check that your last tap was saved.";
        document.body.append(note);
        setTimeout(() => note.remove(), 6000);
      }
    });
  }
  document.addEventListener("DOMContentLoaded", start);
})();
