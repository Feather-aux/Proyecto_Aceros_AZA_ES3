"""Modelos del módulo de usuarios.

Tablas (DER físico): rol, estado_usuario, usuario y token_recuperacion.
Cubre: RF-01 a RF-05 · RNF-01 · CU-01, CU-02 y CU-11.
"""

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models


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

    # Protección contra fuerza bruta (RNF-01): 5 intentos fallidos -> bloqueo de 15 min.
    intentos_fallidos = models.PositiveSmallIntegerField(default=0)
    bloqueado_hasta = models.DateTimeField(null=True, blank=True)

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
