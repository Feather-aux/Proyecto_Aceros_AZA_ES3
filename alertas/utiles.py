from django.utils.http import url_has_allowed_host_and_scheme


def destino_seguro(request, defecto):
    """Devuelve el parámetro `next`/`volver` solo si apunta a este mismo sitio.

    Evita redirecciones abiertas (mismo criterio que el login de usuarios).
    """
    destino = request.POST.get("next") or request.GET.get("volver") or request.GET.get("next")
    if destino and url_has_allowed_host_and_scheme(
        destino, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return destino
    return defecto
