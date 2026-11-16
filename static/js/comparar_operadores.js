// Gráfico de la comparación de operadores (SC-01, RF-25). Datos por json_script, sin JavaScript en línea.
// Barras: tasa de aprobación (oscura) y tasa esperada según sus recetas (clara). El rango probable se
// dibuja como una línea vertical sobre cada barra de tasa. Muestra insuficiente = barra de tasa en gris.
(function () {
  "use strict";
  var nodo = document.getElementById("datos-operadores");
  if (!nodo || typeof Chart === "undefined") { return; }
  var d = JSON.parse(nodo.textContent);

  var rango = {
    id: "rangoProbable",
    afterDatasetsDraw: function (grafico) {
      var meta = grafico.getDatasetMeta(0);
      var y = grafico.scales.y;
      var ctx = grafico.ctx;
      ctx.save();
      ctx.strokeStyle = "#212529";
      ctx.lineWidth = 1.5;
      meta.data.forEach(function (barra, i) {
        if (d.minimos[i] === null) { return; }
        var x = barra.x, arriba = y.getPixelForValue(d.maximos[i]), abajo = y.getPixelForValue(d.minimos[i]);
        ctx.beginPath();
        ctx.moveTo(x, arriba); ctx.lineTo(x, abajo);
        ctx.moveTo(x - 5, arriba); ctx.lineTo(x + 5, arriba);
        ctx.moveTo(x - 5, abajo); ctx.lineTo(x + 5, abajo);
        ctx.stroke();
      });
      ctx.restore();
    }
  };

  new Chart(document.getElementById("grafico-operadores"), {
    type: "bar",
    data: {
      labels: d.etiquetas,
      datasets: [
        {
          label: "Tasa de aprobación (%)", data: d.tasas,
          backgroundColor: d.suficientes.map(function (s) { return s ? "#276749" : "#adb5bd"; })
        },
        { label: "Esperada según sus recetas (%)", data: d.esperadas, backgroundColor: "#a9d3b6" }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,  // el alto lo fija el contenedor (22rem)
      plugins: { title: { display: true, text: "Tasa de aprobación vs. esperada (%)" } },
      scales: { y: { min: 0, max: 100, title: { display: true, text: "%" } } }
    },
    plugins: [rango]
  });
})();
