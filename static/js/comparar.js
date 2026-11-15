// Gráficos de la comparación de recetas (CU-07). Los datos llegan con json_script, sin JavaScript en línea.
(function () {
  "use strict";
  var nodo = document.getElementById("datos-comparacion");
  if (!nodo || typeof Chart === "undefined") { return; }
  var d = JSON.parse(nodo.textContent);

  new Chart(document.getElementById("grafico-tasa"), {
    type: "bar",
    data: { labels: d.etiquetas, datasets: [{ label: "Tasa de aprobación (%)", data: d.tasas, backgroundColor: "#0d6efd" }] },
    options: {
      responsive: true,
      plugins: { legend: { display: false }, title: { display: true, text: "Tasa de aprobación (%)" } },
      scales: { y: { min: 0, max: 100, title: { display: true, text: "%" } } }
    }
  });

  new Chart(document.getElementById("grafico-conteos"), {
    type: "bar",
    data: {
      labels: d.etiquetas,
      datasets: [
        { label: "Aprobadas", data: d.aprobadas, backgroundColor: "#198754" },
        { label: "Rechazadas", data: d.rechazadas, backgroundColor: "#dc3545" },
        { label: "Sin receta", data: d.sin_receta, backgroundColor: "#6c757d" }
      ]
    },
    options: {
      responsive: true,
      plugins: { title: { display: true, text: "Inspecciones por estado" } },
      scales: { x: { stacked: true }, y: { stacked: true, beginAtZero: true, ticks: { precision: 0 } } }
    }
  });
})();
