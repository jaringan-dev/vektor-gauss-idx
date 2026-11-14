(function () {   /* WCAG 2.2.2: anything that moves for more than 5 s can be paused */
  var tape = document.querySelector(".tape"), btn = tape && tape.querySelector(".tape-pause");
  if (!btn) return;
  btn.addEventListener("click", function () {
    var paused = tape.classList.toggle("paused");
    btn.setAttribute("aria-pressed", paused ? "true" : "false");
    btn.textContent = paused ? "▶ Play" : "❚❚ Pause";
    btn.setAttribute("aria-label", paused ? "Resume the moving ticker tape" : "Pause the moving ticker tape");
  });
})();
