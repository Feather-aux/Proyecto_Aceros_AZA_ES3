// Evolución en el tiempo del ángulo medio y de la tasa de aprobación (HU06 · observación 12 del docente).
// Lee los datos con json_script (sin JavaScript en línea). Dos gráficos separados, cada uno con un solo eje:
// grados y porcentaje no se mezclan en el mismo eje. Con 2 o más series, las curvas se superponen con leyenda.
(function () {
  "use strict";
  var nodo = document.getElementById("datos-evolucion");
  if (!nodo || typeof Chart === "undefined") { return; }
  var d = JSON.parse(nodo.textContent);

  // Paleta categórica validada para daltonismo (orden fijo; cada receta conserva su color por posición).
  var COLORES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"];
  var variasSeries = d.series.length > 1;

  function grafico(idCanvas, campo, unidad, ejeY) {
    var lienzo = document.getElementById(idCanvas);
    if (!lienzo) { return; }
    new Chart(lienzo, {
      type: "line",
      data: {
        labels: d.etiquetas,
        datasets: d.series.map(function (serie, i) {
          return {
            label: serie.nombre,
            data: serie[campo],
            borderColor: COLORES[i % COLORES.length],
            backgroundColor: COLORES[i % COLORES.length],
            borderWidth: 2,
            pointRadius: 3,
            pointHoverRadius: 5,
            spanGaps: false,     // un tramo sin inspecciones corta la línea: no se inventan datos
            tension: 0
          };
        })
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: variasSeries, position: "bottom" },
          tooltip: {
            callbacks: {
              label: function (c) {
                if (c.parsed.y === null) { return c.dataset.label + ": sin datos"; }
                var n = d.series[c.datasetIndex].inspecciones[c.dataIndex];
                return c.dataset.label + ": " + c.parsed.y.toLocaleString("es-CL") + unidad + " (" + n + " insp.)";
              }
            }
          }
        },
        scales: {
          x: { grid: { display: false }, ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: 12 },
               title: { display: true, text: "Un punto por " + d.granularidad } },
          y: ejeY
        }
      }
    });
  }

  grafico("grafico-evolucion-angulo", "angulos", "°", { title: { display: true, text: "Ángulo medio (°)" } });
  grafico("grafico-evolucion-tasa", "tasas", " %", { min: 0, max: 100, title: { display: true, text: "Tasa de aprobación (%)" } });
})();
