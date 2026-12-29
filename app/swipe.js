// Swipe a plant card: right to water, left to skip. The buttons below it do the same.
(() => {
  const DISTANCE = 90; // Pixels before letting go counts as a swipe.
  let card = null;
  let startX = 0;
  let moved = 0;

  function place(x) {
    card.style.transform = `translateX(${x}px) rotate(${x / 30}deg)`;
    card.querySelector(".hint-right").style.opacity = Math.min(1, Math.max(0, x / DISTANCE));
    card.querySelector(".hint-left").style.opacity = Math.min(1, Math.max(0, -x / DISTANCE));
  }

  document.addEventListener("pointerdown", (event) => {
    const target = event.target.closest(".swipe:not(.gone)");
    if (!target || card?.isConnected || !event.isPrimary || event.button !== 0) return;
    card = target;
    startX = event.clientX;
    moved = 0;
    card.classList.remove("settling");
    card.setPointerCapture(event.pointerId);
  });

  document.addEventListener("pointermove", (event) => {
    if (!card || !event.isPrimary) return;
    moved = event.clientX - startX;
    place(moved);
  });

  function release(event, cancelled) {
    if (!card || !event.isPrimary) return;
    const swiped = !cancelled && Math.abs(moved) >= DISTANCE;
    card.classList.add("settling");
    if (swiped) card.classList.add("gone");
    place(swiped ? Math.sign(moved) * window.innerWidth : 0);
    if (swiped) {
      const target = Number(card.dataset.plantId);
      Shiny.setInputValue("clicked", { name: moved > 0 ? "water" : "skip", target }, { priority: "event" });
    }
    card = null;
  }

  document.addEventListener("pointerup", (event) => release(event, false));
  document.addEventListener("pointercancel", (event) => release(event, true));
})();
