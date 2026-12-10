/* Refresco automático del monitoreo en curso (RF-11, RNF-05).
 * Consulta el último resultado cada N ms. Si falla, conserva el último dato
 * mostrado y avisa "Sin conexión" (flujo de excepción de CU-03).
 * Usa textContent (no innerHTML): los datos nunca se interpretan como HTML.
 */
(function () {
  "use strict";
  var panel = document.getElementById("panel-monitoreo");
  if (!panel) { return; }

  var url = panel.dataset.url;
  var cada = Number(panel.dataset.cada) || 2000;
  var estadoConexion = document.getElementById("estado-conexion");
  var bloqueDatos = document.getElementById("bloque-datos");
  var bloqueVacio = document.getElementById("bloque-vacio");
  var banner = document.getElementById("alerta-banner");

  // ---- Visualización dual (Robotic Systems): foto de la captura y gráfico del ángulo en vivo ----
  var imagen = document.getElementById("captura-imagen");
  var sinImagen = document.getElementById("captura-vacia");
  var COLOR_ESTADO = { "Aprobado": "#256a37", "Rechazado": "#ac2630", "Sin receta": "#586373" };
  var grafico = null;

  function lineaFija(etiqueta, valor, cantidad, color, guiones) {
    return {
      label: etiqueta, data: valor === null ? [] : new Array(cantidad).fill(valor),
      borderColor: color, borderWidth: 1.5, borderDash: guiones, pointRadius: 0, pointHoverRadius: 0, fill: false
    };
  }

  function datosDelGrafico(g) {
    var n = g.angulos.length;
    return {
      labels: g.horas,
      datasets: [
        {
          label: "Ángulo de salida (°)", data: g.angulos, borderColor: "#164a35", borderWidth: 2, tension: 0,
          pointRadius: 4, pointHoverRadius: 6,
          pointBackgroundColor: g.estados.map(function (e) { return COLOR_ESTADO[e] || "#586373"; }),
          pointBorderColor: "#ffffff", pointBorderWidth: 1
        },
        lineaFija("Límite mínimo", g.minimo, n, "#ac2630", [6, 4]),
        lineaFija("Límite máximo", g.maximo, n, "#ac2630", [6, 4]),
        lineaFija("Ángulo ideal", g.ideal, n, "#2a78d6", [2, 3])
      ]
    };
  }

  function actualizarGrafico(g) {
    var lienzo = document.getElementById("grafico-en-vivo");
    if (!g || !lienzo || typeof Chart === "undefined") { return; }
    if (grafico) {
      grafico.data = datosDelGrafico(g);
      grafico.update("none");  // sin animación: el operador ve el punto nuevo de inmediato
      return;
    }
    grafico = new Chart(lienzo, {
      type: "line",
      data: datosDelGrafico(g),
      options: {
        responsive: true, maintainAspectRatio: false, animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 14 } },
          tooltip: { callbacks: { label: function (c) {
            return c.dataset.label + ": " + c.parsed.y.toLocaleString("es-CL") + "°";
          } } }
        },
        scales: {
          x: { grid: { display: false }, ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: 6 } },
          y: { title: { display: true, text: "Grados (°)" } }
        }
      }
    });
  }

  function actualizarImagen(url) {
    if (!imagen) { return; }
    if (url) {
      if (imagen.getAttribute("src") !== url) { imagen.setAttribute("src", url); }
      imagen.hidden = false;
      sinImagen.hidden = true;
    } else {
      imagen.hidden = true;
      sinImagen.hidden = false;
    }
  }

  var inicial = document.getElementById("datos-grafico-en-vivo");
  if (inicial) { actualizarGrafico(JSON.parse(inicial.textContent)); }

  function campo(nombre) { return panel.querySelector('[data-campo="' + nombre + '"]'); }
  function texto(nombre, valor) { var el = campo(nombre); if (el) { el.textContent = valor; } }

  function dibujar(d) {
    if (!d.hay_datos) {
      bloqueDatos.hidden = true;
      bloqueVacio.hidden = false;
      banner.hidden = true;
      return;
    }
    bloqueVacio.hidden = true;
    bloqueDatos.hidden = false;
    texto("angulo", d.angulo);
    texto("estado", d.estado_texto);
    campo("estado").className = "badge fs-6 text-bg-" + d.clase_estado;
    texto("fecha", d.fecha);
    texto("hora", d.hora);
    texto("lote", d.lote);
    texto("batch", d.batch);
    texto("codigo_batch", d.codigo_batch);
    texto("receta", d.receta);
    texto("operador", d.operador);
    texto("limites", d.limites);
    actualizarImagen(d.captura_url);
    if (imagen) { imagen.alt = "Foto de la salida de la cabeza del alambrón en el batch " + d.batch; }
    actualizarGrafico(d.grafico);
    // D-16: sin url_detalle (inspección de otro operador), el enlace se oculta.
    campo("detalle").hidden = !d.url_detalle;
    if (d.url_detalle) {
      campo("detalle").setAttribute("href", d.url_detalle);
    }
    if (d.alerta) {
      banner.className = "alert alert-" + d.alerta.clase;
      texto("alerta_titulo", d.alerta.titulo + ". ");
      texto("alerta_mensaje", d.alerta.mensaje);
      banner.hidden = false;
    } else {
      banner.hidden = true;
    }
  }

  function aviso(mensaje, clase) {
    estadoConexion.textContent = mensaje;
    estadoConexion.className = "d-block small mt-2 mb-0 " + clase;
  }

  function ciclo() {
    var control = new AbortController();
    var limite = setTimeout(function () { control.abort(); }, cada);
    fetch(url, {
      headers: { "Accept": "application/json" },
      cache: "no-store",
      credentials: "same-origin",
      signal: control.signal
    }).then(function (respuesta) {
      clearTimeout(limite);
      if (respuesta.redirected || respuesta.status === 401 || respuesta.status === 403) {
        aviso("La sesión expiró. Vuelve a iniciar sesión para seguir actualizando.", "text-danger");
        return null;  // se detiene el refresco
      }
      if (!respuesta.ok) { throw new Error("HTTP " + respuesta.status); }
      return respuesta.json().then(function (datos) {
        dibujar(datos);
        aviso("Actualizado a las " + new Date().toLocaleTimeString("es-CL") + ".", "text-muted");
        return true;
      });
    }).catch(function () {
      clearTimeout(limite);
      aviso("Sin conexión: se muestra el último dato recibido.", "text-danger");
      return true;
    }).then(function (seguir) {
      if (seguir) { setTimeout(ciclo, cada); }
    });
  }

  setTimeout(ciclo, cada);
})();
