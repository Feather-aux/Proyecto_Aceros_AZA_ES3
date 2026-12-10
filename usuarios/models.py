"""Modelos del módulo de usuarios.

Tablas (DER físico): rol, estado_usuario, usuario, token_recuperacion y politica_acceso.
Cubre: RF-01 a RF-05 · RNF-01 · CU-01, CU-02 y CU-11.
"""

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models import F, Q

from .limites import (
    CAPTCHA_MAX,
    CAPTCHA_MIN,
    INTENTOS_MAX,
    INTENTOS_MIN,
    IP_INTENTOS_MAX,
    IP_INTENTOS_MIN,
    MINUTOS_MAX,
    MINUTOS_MIN,
    VENTANA_MAX,
    VENTANA_MIN,
)


class Rol(models.Model):
    """Catálogo de roles del sistema (RF-04). Son 3 registros fijos."""

    # Constantes para no escribir el texto "a mano" en el resto del código.
    OPERADOR = "Operador"
    SUPERVISOR = "Supervisor"
    ADMINISTRADOR = "Administrador"

    id = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(max_length=20, unique=True)
    descripcion = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = "rol"
        verbose_name_plural = "roles"
        ordering = ["id"]

    def __str__(self):
        return self.nombre


class EstadoUsuario(models.Model):
    """Catálogo de estados de una cuenta (RF-05): Activo e Inactivo."""

    ACTIVO = "Activo"
    INACTIVO = "Inactivo"

    id = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(max_length=20, unique=True)

    class Meta:
        db_table = "estado_usuario"
        verbose_name_plural = "estados"
        ordering = ["id"]

    def __str__(self):
        return self.nombre


class UsuarioManager(BaseUserManager):
    """Fabrica usuarios. Django exige los nombres create_user y create_superuser."""

    def get_queryset(self):
        # Trae rol y estado en la misma consulta SQL (un JOIN). Sin esto, cada vez
        # que se lea usuario.rol o usuario.estado se haría una consulta extra.
        return super().get_queryset().select_related("rol", "estado")

    def get_by_natural_key(self, email):
        """Busca por email sin distinguir mayúsculas. Lo usa el login."""
        return self.get(email=email.strip().lower())

    def create_user(self, email, password=None, **campos):
        """Crea un usuario. Por defecto: rol Operador y estado Activo."""
        if not email or not email.strip():
            raise ValueError("El email es obligatorio.")
        if "rol" not in campos:
            campos["rol"] = Rol.objects.get(nombre=Rol.OPERADOR)
        if "estado" not in campos:
            campos["estado"] = EstadoUsuario.objects.get(nombre=EstadoUsuario.ACTIVO)

        usuario = self.model(email=email, **campos)
        usuario.set_password(password)  # guarda el HASH, nunca la contraseña real
        usuario.save(using=self._db)
        return usuario

    def create_superuser(self, email, password=None, **campos):
        """Crea el primer administrador desde la consola (manage.py createsuperuser)."""
        campos["rol"] = Rol.objects.get(nombre=Rol.ADMINISTRADOR)
        return self.create_user(email, password, **campos)


class Usuario(AbstractBaseUser):
    """Persona con acceso al sistema. Se identifica por su email institucional.

    AbstractBaseUser aporta set_password() y check_password(). Sus campos
    `password` y `last_login` se redefinen abajo solo para que las columnas
    se llamen como en el DER (hash_password y ultimo_acceso).
    """

    id = models.BigAutoField(primary_key=True)
    nombre_completo = models.CharField(max_length=150)
    email = models.EmailField(max_length=254, unique=True)
    password = models.CharField("hash de contraseña", max_length=128, db_column="hash_password")
    last_login = models.DateTimeField("último acceso", null=True, blank=True, db_column="ultimo_acceso")

    # PROTECT: la base de datos impide borrar un rol o estado que esté en uso.
    rol = models.ForeignKey(Rol, on_delete=models.PROTECT, related_name="usuarios")
    estado = models.ForeignKey(EstadoUsuario, on_delete=models.PROTECT, related_name="usuarios")

    # Protección contra fuerza bruta (RNF-01): al llegar al máximo de intentos fallidos, la cuenta
    # se bloquea por unos minutos. Los valores salen de la política de acceso (PoliticaAcceso).
    intentos_fallidos = models.PositiveSmallIntegerField(default=0)
    bloqueado_hasta = models.DateTimeField(null=True, blank=True)

    # Excepción individual a la política global, fijada por el Administrador. Vacío = usa la global.
    max_intentos_propio = models.PositiveSmallIntegerField("intentos fallidos permitidos", null=True, blank=True)
    minutos_bloqueo_propio = models.PositiveSmallIntegerField("minutos de bloqueo", null=True, blank=True)

    # SC-01: True cuando la contraseña la definió el Administrador. La persona debe cambiarla
    # antes de usar el sistema (así nadie más conoce su clave). Lo exige usuarios/middleware.py.
    debe_cambiar_contrasena = models.BooleanField("debe cambiar la contraseña", default=False)

    creado_en = models.DateTimeField(auto_now_add=True)

    USERNAME_FIELD = "email"  # el login usa el email, no un "username"
    REQUIRED_FIELDS = ["nombre_completo"]  # además del email, createsuperuser pide el nombre

    objects = UsuarioManager()

    class Meta:
        db_table = "usuario"
        verbose_name_plural = "usuarios"
        ordering = ["nombre_completo"]
        constraints = [
            # Los rangos se cumplen en la base aunque alguien escriba sin pasar por Django.
            models.CheckConstraint(
                condition=Q(max_intentos_propio__isnull=True)
                | Q(max_intentos_propio__range=(INTENTOS_MIN, INTENTOS_MAX)),
                name="ck_usuario_intentos_propio",
            ),
            models.CheckConstraint(
                condition=Q(minutos_bloqueo_propio__isnull=True)
                | Q(minutos_bloqueo_propio__range=(MINUTOS_MIN, MINUTOS_MAX)),
                name="ck_usuario_minutos_propio",
            ),
        ]

    def __str__(self):
        return self.email

    @property
    def is_active(self):
        """Django consulta este atributo para impedir el login de cuentas inactivas."""
        return self.estado.nombre == EstadoUsuario.ACTIVO

    def save(self, *args, **kwargs):
        # Un único lugar de normalización: "Ana@AZA.cl " y "ana@aza.cl" son la misma cuenta.
        self.email = self.email.strip().lower()
        super().save(*args, **kwargs)


class TokenRecuperacion(models.Model):
    """Enlace de recuperación de contraseña (RF-03): un solo uso, vence a las 24 h.

    Se guarda el HASH del token, no el token: si alguien filtrara la base de datos,
    no podría usar los enlaces pendientes. El token real solo viaja por correo.
    """

    id = models.BigAutoField(primary_key=True)
    # CASCADE: si se borra el usuario, sus tokens no tienen sentido y se borran.
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name="tokens_recuperacion")
    hash_token = models.CharField(max_length=64, unique=True)  # SHA-256 en hexadecimal (64 caracteres)
    creado_en = models.DateTimeField(auto_now_add=True)
    expira_en = models.DateTimeField()
    usado_en = models.DateTimeField(null=True, blank=True) # vacío = aún no usado

    class Meta:
        db_table = "token_recuperacion"

    def __str__(self):
        return f"Token de {self.usuario} (expira {self.expira_en:%d-%m-%Y %H:%M})"


class PoliticaAcceso(models.Model):
    """Política GLOBAL de bloqueo por intentos fallidos (RNF-01), editable por el Administrador.

    Es una tabla de una sola fila (id = 1, lo garantiza un CHECK). La primera vez que se necesita,
    se crea con los valores de las variables de entorno ACCESO_MAX_INTENTOS y ACCESO_MINUTOS_BLOQUEO.
    Cada usuario puede tener además una excepción propia (Usuario.max_intentos_propio, etc.).
    """

    FILA_UNICA = 1

    id = models.PositiveSmallIntegerField(primary_key=True, default=FILA_UNICA, editable=False)
    max_intentos_fallidos = models.PositiveSmallIntegerField("intentos fallidos permitidos")
    minutos_bloqueo = models.PositiveSmallIntegerField("minutos de bloqueo")
    # Protección por conexión (Robotic Systems): intentos fallidos desde una misma IP, sin importar la cuenta.
    max_intentos_ip = models.PositiveSmallIntegerField("intentos fallidos por IP", default=20)
    ventana_ip_minutos = models.PositiveSmallIntegerField("ventana de conteo por IP (min)", default=15)
    captcha_tras = models.PositiveSmallIntegerField("CAPTCHA desde el intento fallido n.º", default=5)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "politica_acceso"
        verbose_name = "política de acceso"
        verbose_name_plural = "política de acceso"
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="ck_politica_acceso_fila_unica"),
            models.CheckConstraint(
                condition=Q(max_intentos_fallidos__range=(INTENTOS_MIN, INTENTOS_MAX)),
                name="ck_politica_acceso_intentos",
            ),
            models.CheckConstraint(
                condition=Q(minutos_bloqueo__range=(MINUTOS_MIN, MINUTOS_MAX)),
                name="ck_politica_acceso_minutos",
            ),
            models.CheckConstraint(
                condition=Q(max_intentos_ip__range=(IP_INTENTOS_MIN, IP_INTENTOS_MAX),
                            ventana_ip_minutos__range=(VENTANA_MIN, VENTANA_MAX),
                            captcha_tras__range=(CAPTCHA_MIN, CAPTCHA_MAX)),
                name="ck_politica_acceso_ip",
            ),
            models.CheckConstraint(
                condition=Q(captcha_tras__lt=F("max_intentos_ip")),
                name="ck_politica_acceso_captcha_antes",
                violation_error_message="El CAPTCHA debe pedirse antes de frenar la IP.",
            ),
        ]

    def __str__(self):
        return f"{self.max_intentos_fallidos} intentos · {self.minutos_bloqueo} min de bloqueo"

    @classmethod
    def vigente(cls):
        """Devuelve la política global; si aún no existe, la crea con los valores del entorno."""
        politica, _ = cls.objects.get_or_create(
            pk=cls.FILA_UNICA,
            defaults={
                "max_intentos_fallidos": settings.ACCESO_MAX_INTENTOS,
                "minutos_bloqueo": settings.ACCESO_MINUTOS_BLOQUEO,
            },
        )
        return politica


class EventoAcceso(models.Model):
    """Intentos fallidos y bloqueos de cuentas (retroalimentación escrita de Robotic Systems).

    Se guardan aparte de la bitácora de auditoría porque muchos no tienen autor conocido: un intento con un
    correo que no existe no corresponde a ninguna cuenta. Solo se agregan filas; nunca se editan.
    Alimentan la pantalla «Seguridad de acceso» del Supervisor y los avisos por correo.
    """

    FALLIDO = "Intento fallido"
    BLOQUEO = "Cuenta bloqueada"
    IP_FRENADA = "IP frenada"
    TIPOS = [(FALLIDO, FALLIDO), (BLOQUEO, BLOQUEO), (IP_FRENADA, IP_FRENADA)]

    id = models.BigAutoField(primary_key=True)
    tipo = models.CharField(max_length=20, choices=TIPOS)
    usuario = models.ForeignKey(Usuario, on_delete=models.PROTECT, null=True, blank=True,
                                related_name="eventos_acceso")  # None: correo que no existe
    correo = models.CharField("correo escrito", max_length=254)
    ip = models.GenericIPAddressField(null=True, blank=True)
    detalle = models.CharField(max_length=120, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "evento_acceso"
        ordering = ["-creado_en"]
        indexes = [models.Index(fields=["ip", "creado_en"], name="ix_evento_acceso_ip_fecha")]
        verbose_name = "evento de acceso"
        verbose_name_plural = "eventos de acceso"

    def __str__(self):
        return f"{self.tipo} · {self.correo} · {self.creado_en:%d-%m-%Y %H:%M}"
