# Despliegue en Azure Container Apps (módulo final M12)

Observación 3 del docente (ES3). La aplicación corre como **contenedor en Azure Container Apps** (plan de consumo,
Canada Central), usa la base **Azure Database for PostgreSQL** que ya existe desde la ES3 (misma región) y se
publica sola desde GitHub Actions cada vez que el CI de `main` termina en verde.

```
GitHub (main) ──CI en verde──► workflow «Despliegue» ──docker build/push──► ghcr.io (imagen privada)
                                     │ OpenID Connect (sin contraseñas)              │
                                     └──► az containerapp update ──► Container Apps ◄┘ descarga la imagen
                                                                       │  bash startup.sh: migrate + gunicorn
                                                                       ▼
                                                  Azure Database for PostgreSQL (TLS, sslmode=require)
```

Las credenciales **nunca** se escriben en el repositorio ni en el chat: van como *secretos* de Container Apps.
GitHub no guarda ninguna clave de Azure (inicia sesión con OpenID Connect).

## Por qué Container Apps y no App Service

La ES2 proponía App Service. Al crearlo (10-12-2026) Azure respondió `SubscriptionIsOverQuotaForSku` con
**límite 0** en todos los intentos: B1 en Canada Central, B1 en North Central US y hasta el plan gratuito F1 en
Canada Central. La suscripción **Azure for Students** no admite pedir aumento de cuota, y su política solo permite
cinco regiones (Canada Central, North Central US, Chile Central, South Africa North y New Zealand North).
Container Apps sí está disponible y la ES2 ya preveía una «imagen de aplicación para nube» (Docker), así que el
cambio es de plataforma, no de diseño: la misma imagen, el mismo `startup.sh`, la misma base.

| | App Service B1 (ES2) | Container Apps, consumo (ES4) |
|---|---|---|
| Disponible en Azure for Students | No (cuota 0) | Sí |
| Costo | ~USD 13/mes fijo | Concesión gratuita mensual; sin tráfico escala a 0 y no cobra |
| HTTPS y certificado | Sí | Sí, automático |
| Qué se publica | Código (Azure instala) | Imagen Docker (`Dockerfile`), probada en el CI |
| Primera visita tras un rato sin uso | Inmediata («Siempre activo») | Unos segundos si estaba en 0 réplicas |

## 1. Entorno y aplicación (hecho el 10-12-2026)

| Recurso | Valor |
|---|---|
| Entorno de Container Apps | `cae-aceros-aza` · Canada Central · solo perfil de consumo · registros: «No guardar» (el *Log stream* igual funciona) |
| Aplicación | `aceros-aza` · ingreso externo HTTPS |
| Dirección | `https://aceros-aza.happyglacier-710db161.canadacentral.azurecontainerapps.io` |

`ALLOWED_HOSTS` y `CSRF_TRUSTED_ORIGINS` **no** hacen falta: `settings.py` arma el nombre del sitio con
`CONTAINER_APP_NAME` y `CONTAINER_APP_ENV_DNS_SUFFIX`, que Azure define solas (y activa `IP_DESDE_PROXY`).

## 2. Permitir que la aplicación llegue a la base (hecho)

La base `aceros_aza` se creó vacía en el servidor `acerosaza` (PostgreSQL 17, nivel B1ms, `azure.extensions` con `BTREE_GIST`);
las tablas las crea `migrate` al primer arranque.

1. Abrir el **servidor flexible de PostgreSQL** → **Redes**.
2. Marcar **«Permitir el acceso público desde cualquier servicio de Azure dentro de Azure a este servidor»**.
3. **Guardar**. Las reglas de IP de cada integrante se mantienen.

## 3. Permiso para descargar la imagen privada (ghcr.io)

La imagen queda privada en GitHub Container Registry. Container Apps necesita un token de **solo lectura**:

1. GitHub → foto de perfil → **Settings → Developer settings → Personal access tokens → Tokens (classic) →
   Generate new token (classic)**. Nombre `aceros-aza-ghcr`, vencimiento 90 días, permiso **solo** `read:packages`.
2. En Azure → aplicación `aceros-aza` → **Aplicación → Contenedores → Editar e implementar** → marcar el
   único contenedor (el de la imagen de ejemplo «hello world»; **no** usar «+ Agregar») → **Editar** y, si aparece,
   desmarcar «Usar imagen de inicio rápido». Origen de imagen **Docker Hub u otros registros**, tipo **Privado**, servidor `ghcr.io`,
   usuario `Feather-aux`, contraseña = el token, imagen `feather-aux/proyecto_aceros_aza_es3:primera`.
   **Guardar → Crear**. Esa revisión falla («image not found») porque la imagen aún no existe; lo que importa es
   que el registro queda guardado. El primer despliegue (paso 6) sube la imagen real. El token no se copia en
   ninguna otra parte.

   Ojo: «Supervisión → Registros» es la traducción de *Logs* (Azure Monitor), no el registro de imágenes.

## 4. Inicio de sesión de GitHub en Azure sin contraseñas (OpenID Connect)

1. **Crear un recurso → Identidad administrada asignada por el usuario**: `id-aceros-aza-github`, grupo
   `rg-aceros-aza`, Canada Central.
2. En la identidad → **Credenciales federadas → + Agregar**: escenario *GitHub Actions*, organización
   `Feather-aux`, repositorio `Proyecto_Aceros_AZA_ES3`, entidad **Entorno** `produccion`. Solo el workflow que
   corre en ese entorno puede usar la identidad.
3. En el grupo `rg-aceros-aza` → **Control de acceso (IAM) → Agregar asignación de roles**: rol
   *Container Apps Contributor* (solo puede administrar Container Apps, no la base ni otros recursos), miembro = la
   identidad `id-aceros-aza-github`.

   La credencial federada usa el formato **inmutable** que GitHub emite para repositorios creados después del
   15-07-2026: `repo:Feather-aux@218331292/Proyecto_Aceros_AZA_ES3@1442346094:environment:produccion`.
4. En GitHub → **Settings → Secrets and variables → Actions → Variables** (ninguna es secreta):

   | Variable | Valor |
   |---|---|
   | `AZURE_CONTAINERAPP_NAME` | `aceros-aza` |
   | `AZURE_RESOURCE_GROUP` | `rg-aceros-aza` |
   | `AZURE_CLIENT_ID` | «Id. de cliente» de la identidad |
   | `AZURE_TENANT_ID` | Id. del inquilino (directorio) |
   | `AZURE_SUBSCRIPTION_ID` | Id. de la suscripción |

## 5. Secretos, variables y escala

Las variables de la aplicación están **en el workflow** (`despliegue.yml`, paso «Publicar la revisión nueva»), así
quedan versionadas y cada despliegue las vuelve a aplicar. Lo sensible no está ahí: la variable dice
`secretref:<nombre>` y el valor vive solo en Container Apps.

1. En la aplicación → **Seguridad → Secretos**, cada secreto con su valor real (lo escribe quien lo conoce; los
   valores iniciales «CAMBIAR» son marcadores):

   | Secreto | Valor | Variable que lo usa |
   |---|---|---|
   | `secret-key` | Una **nueva**: `python -c "import secrets; print(secrets.token_urlsafe(50))"` | `SECRET_KEY` |
   | `db-user` | `aza_admin` (administrador del servidor) | `DB_USER` |
   | `db-password` | La contraseña de `aza_admin` | `DB_PASSWORD` |
   | `email-user` | La cuenta de Gmail que envía | `EMAIL_HOST_USER` |
   | `email-password` | La **contraseña de aplicación** de Gmail (16 letras, sin la contraseña normal) | `EMAIL_HOST_PASSWORD` |
   | `email-from` | `Aceros AZA <la cuenta>` con la cuenta real | `DEFAULT_FROM_EMAIL` |

   Cambiar un secreto no reinicia la aplicación: después, **Aplicación → Revisiones → Reiniciar** (o desplegar).
2. Sin secreto (en el workflow): `DEBUG=False`, `HTTPS=True`, `DB_HOST=acerosaza.postgres.database.azure.com`,
   `DB_NAME=aceros_aza`, `DB_PORT=5432`, `DB_SSLMODE=require`, `DB_CONN_MAX_AGE=60`, `EMAIL_HOST=smtp.gmail.com`,
   `EMAIL_PORT=587`, `SESION_MINUTOS=30`; recursos 0,5 vCPU y 1 GiB.
3. **Ingreso → Puerto de destino**: `8000` (Gunicorn). Tráfico: desde cualquier lugar. Conexiones no seguras: **no**.
4. **Aplicación → Escalar**: mínimo **0**, máximo **1**. Con 0 réplicas no hay costo cuando nadie la usa. Antes de
   la presentación o de las pruebas de carga se sube el mínimo a 1 (y el máximo a 3 para la carga), y después se
   vuelve a 0. El workflow no toca la escala.

## 6. Primer despliegue

1. GitHub → **Actions → Despliegue → Run workflow** (rama `main`).
2. El workflow construye la imagen, la sube a ghcr.io, crea una revisión nueva y prueba `/salud/` hasta 5 minutos.
3. Mientras tanto, en Azure: **Supervisión → Secuencia de registro** muestra las migraciones y el arranque de Gunicorn.

Desde ahí, cada integración a `main` con el CI en verde se despliega sola. El CI ya construye y arranca la misma
imagen (trabajo `imagen`), así que un `Dockerfile` roto se detecta antes de publicar.

## 7. Verificación (evidencia para el informe)

| # | Qué comprobar | Resultado esperado |
|---|---|---|
| 1 | `https://<sitio>/salud/` | `{"estado": "ok", "base_de_datos": "ok"}`, código 200 |
| 2 | `http://<sitio>/` | Redirige a `https://` |
| 3 | Iniciar sesión con el Administrador de la base en la nube | Entra al inicio |
| 4 | Recuperar contraseña desde el login | Llega el correo con un enlace `https://<sitio>...` y funciona |
| 5 | `python -m simulador` apuntando a la URL de Azure | El monitoreo muestra las inspecciones en menos de 3 s |
| 6 | Pruebas de carga (`docs/carga.md`) contra la URL de Azure | Criterios de aceptación cumplidos |
| 7 | Pie de página y «Acerca de» | Muestran la versión y el commit desplegado |
| 8 | Actions → Despliegue | Último despliegue en verde |

## 8. Acceso del equipo

La aplicación se despliega una sola vez (suscripción de Gustavo) y sirve para todo el equipo; nadie repite esta guía.

| Para qué | Qué necesita | Quién lo entrega |
|---|---|---|
| Usar la aplicación | La URL y una **cuenta propia** (Administrador, Supervisor u Operador) | Un Administrador, desde Usuarios |
| Cambiar el código | Nada nuevo: rama → PR → CI → integración. Integrar a `main` es publicar en producción | — |
| Ver u operar Azure | Rol en `rg-aceros-aza` → **Control de acceso (IAM) → Agregar asignación de roles**: **Lector** (solo ver) o **Colaborador** (administrar, incluido detener o borrar) | Gustavo |
| Simulador contra la nube | Un token de ingesta por persona: `python manage.py crear_token_ingesta "Simulador <nombre>"` | Quien tenga acceso a la consola |
| Base desde el PC | IP en el firewall de `acerosaza` y la contraseña de `aza_admin` por gestor de contraseñas (solo respaldo y restauración) | Gustavo |

Una cuenta y un token por persona: las acciones quedan auditadas a nombre de quien las hizo y un token filtrado se
revoca sin cortar a los demás. Todo lo encendido se cobra del crédito de la suscripción: Colaborador solo para quien
opere la nube; Lector para el resto.

## Si algo falla

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| Al crear App Service: `SubscriptionIsOverQuotaForSku`, «Current Limit (B1/F1 …): 0» | Azure for Students no tiene cuota de App Service | Usar Container Apps (este documento) |
| Al crear el entorno: «Azure Monitor log destination is not supported … express environments» | El portal propone Azure Monitor | Elegir «No guardar registros» en Supervisión |
| La revisión no arranca: `unauthorized` al descargar la imagen | Falta el registro `ghcr.io` o venció el token | Paso 3 |
| Registro con `could not connect to server` | La base no acepta a Azure | Paso 2 |
| `ImproperlyConfigured` en el registro | Variable mal escrita o fuera de rango (p. ej. `SESION_MINUTOS`) | El mensaje dice cuál; corregirla en `despliegue.yml` o en el secreto |
| `password authentication failed` en el registro | Un secreto sigue en «CAMBIAR» o tiene un error | Paso 5.1 y reiniciar la revisión |
| 400 Bad Request | Se entra por un dominio propio | Agregarlo a `ALLOWED_HOSTS` y `CSRF_TRUSTED_ORIGINS` |
| La página tarda unos segundos la primera vez | La aplicación estaba en 0 réplicas | Normal; subir el mínimo a 1 durante la presentación |
| `azure/login`: «No matching federated identity record» | La credencial federada no calza con el repositorio o el entorno | Paso 4.2 (entorno `produccion`, nombre exacto del repositorio) |
| El workflow «Despliegue» se salta | Falta la variable `AZURE_CONTAINERAPP_NAME` | Paso 4.4 |
