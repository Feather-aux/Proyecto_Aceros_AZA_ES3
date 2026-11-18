// Interfaz (solo presentación): abre y cierra la barra lateral en pantallas angostas.
(function () {
  "use strict";
  var lateral = document.getElementById("aza-lateral");
  var boton = document.querySelector("[data-aza-menu]");
  if (!lateral || !boton) { return; }

  function cambiar(abrir) {
    lateral.classList.toggle("abierta", abrir);
    boton.setAttribute("aria-expanded", abrir ? "true" : "false");
  }
  boton.addEventListener("click", function () { cambiar(!lateral.classList.contains("abierta")); });
  document.addEventListener("keydown", function (evento) { if (evento.key === "Escape") { cambiar(false); } });
  document.addEventListener("click", function (evento) {
    if (lateral.classList.contains("abierta") && !lateral.contains(evento.target) && !boton.contains(evento.target)) {
      cambiar(false);
    }
  });
})();
