// Confirmación antes de modificar, desactivar, cerrar o eliminar (SC-01).
//
// Uso en una plantilla: <form method="post" data-confirmar="¿Cerrar el lote L-001?" ...>
//   data-confirmar-boton="Cerrar lote"   texto del botón que confirma (opcional, por defecto «Confirmar»)
//   data-confirmar-peligro                el botón que confirma se muestra en rojo (acciones destructivas)
//
// Sin JavaScript en línea: el diálogo vive en base.html y este archivo se carga una sola vez.
// El mensaje se escribe con textContent, nunca como HTML: un nombre como «<b>Ana</b>» se muestra tal cual.
// La regla de negocio sigue en el servidor; la confirmación solo evita un clic por error.
(function () {
  "use strict";
  var dialogo = document.getElementById("dialogo-confirmacion");
  var texto = document.getElementById("dialogo-confirmacion-mensaje");
  var aceptar = document.getElementById("dialogo-confirmacion-aceptar");
  var hayDialogo = dialogo && texto && aceptar && typeof dialogo.showModal === "function";
  var pendiente = null;  // { formulario, boton } que espera la respuesta del diálogo

  function enviar(formulario, boton) {
    formulario.dataset.confirmado = "1";  // el próximo «submit» pasa sin volver a preguntar
    if (typeof formulario.requestSubmit === "function") {
      formulario.requestSubmit(boton && boton.form === formulario ? boton : undefined);
    } else {
      formulario.submit();
    }
  }

  if (hayDialogo) {
    dialogo.addEventListener("close", function () {
      var datos = pendiente;
      pendiente = null;
      if (datos && dialogo.returnValue === "confirmar") { enviar(datos.formulario, datos.boton); }
    });
  }

  document.addEventListener("submit", function (evento) {
    var formulario = evento.target;
    if (!(formulario instanceof HTMLFormElement) || !formulario.hasAttribute("data-confirmar")) { return; }
    if (formulario.dataset.confirmado === "1") { return; }
    evento.preventDefault();

    var mensaje = formulario.getAttribute("data-confirmar");
    var boton = evento.submitter || null;
    if (!hayDialogo) {  // navegador sin <dialog>: confirmación nativa
      if (window.confirm(mensaje)) { enviar(formulario, boton); }
      return;
    }
    texto.textContent = mensaje;
    aceptar.textContent = formulario.getAttribute("data-confirmar-boton") || "Confirmar";
    aceptar.className = "btn " + (formulario.hasAttribute("data-confirmar-peligro") ? "btn-danger" : "btn-primary");
    pendiente = { formulario: formulario, boton: boton };
    dialogo.returnValue = "";
    dialogo.showModal();
  });
})();
