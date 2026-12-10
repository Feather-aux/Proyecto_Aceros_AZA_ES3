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
| Dirección | `https://aceros-aza.blackbeach-0c5f7d78.canadacentral.azurecontainerapps.io` |

`ALLOWED_HOSTS` y `CSRF_TRUSTED_ORIGINS` **no** hacen falta: `settings.py` arma el nombre del sitio con
`CONTAINER_APP_NAME` y `CONTAINER_APP_ENV_DNS_SUFFIX`, que Azure define solas (y activa `IP_DESDE_PROXY`).

## 2. Permitir que la aplicación llegue a la base

1. Abrir el **servidor flexible de PostgreSQL** → **Redes**.
2. Marcar **«Permitir el acceso público desde cualquier servicio de Azure dentro de Azure a este servidor»**.
3. **Guardar**. Las reglas de IP de cada integrante se mantienen.

## 3. Permiso para descargar la imagen privada (ghcr.io)

La imagen queda privada en GitHub Container Registry. Container Apps necesita un token de **solo lectura**:

1. GitHub → foto de perfil → **Settings → Developer settings → Personal access tokens → Tokens (classic) →
   Generate new token (classic)**. Nombre `aceros-aza-ghcr`, vencimiento 90 días, permiso **solo** `read:packages`.
2. En Azure → aplicación `aceros-aza` → **Configuración → Registros → + Agregar**: servidor `ghcr.io`,
   usuario = el de GitHub, contraseña = el token. **Guardar**. El token no se copia en ninguna otra parte.

## 4. Inicio de sesión de GitHub en Azure sin contraseñas (OpenID Connect)

1. **Crear un recurso → Identidad administrada asignada por el usuario**: `id-aceros-aza-github`, grupo
   `rg-aceros-aza`, Canada Central.
2. En la identidad → **Credenciales federadas → + Agregar**: escenario *GitHub Actions*, organización
   `Feather-aux`, repositorio `Proyecto_Aceros_AZA_ES3`, entidad **Entorno** `produccion`. Solo el workflow que
   corre en ese entorno puede usar la identidad.
3. En el grupo `rg-aceros-aza` → **Control de acceso (IAM) → Agregar asignación de roles**: rol *Colaborador*,
   miembro = la identidad `id-aceros-aza-github`.
4. En GitHub → **Settings → Secrets and variables → Actions → Variables** (ninguna es secreta):

   | Variable | Valor |
   |---|---|
   | `AZURE_CONTAINERAPP_NAME` | `aceros-aza` |
   | `AZURE_RESOURCE_GROUP` | `rg-aceros-aza` |
   | `AZURE_CLIENT_ID` | «Id. de cliente» de la identidad |
   | `AZURE_TENANT_ID` | Id. del inquilino (directorio) |
   | `AZURE_SUBSCRIPTION_ID` | Id. de la suscripción |

## 5. Contenedor, variables y escala

En la aplicación → **Aplicación → Contenedores → Editar e implementar**:

1. **Secretos** (Configuración → Secretos): `secret-key`, `db-password`, `email-password`. Los escribe la persona
   que los conoce. `SECRET_KEY` debe ser **nueva**: `python -c "import secrets; print(secrets.token_urlsafe(50))"`.
2. **Variables de entorno** del contenedor:

   | Nombre | Origen | Valor |
   |---|---|---|
   | `SECRET_KEY` | Referencia a secreto | `secret-key` |
   | `DB_PASSWORD` | Referencia a secreto | `db-password` |
   | `EMAIL_HOST_PASSWORD` | Referencia a secreto | `email-password` |
   | `DEBUG` | Manual | `False` |
   | `HTTPS` | Manual | `True` |
   | `DB_HOST`, `DB_NAME`, `DB_USER` | Manual | Los de `.env.nube` |
   | `DB_PORT` / `DB_SSLMODE` / `DB_CONN_MAX_AGE` | Manual | `5432` / `require` / `60` |
   | `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `DEFAULT_FROM_EMAIL` | Manual | Los del `.env` |
   | `SESION_MINUTOS` | Manual | `30` (o el valor que acuerden) |

3. **Recursos**: 0,5 vCPU y 1 GiB.
4. **Ingreso → Puerto de destino**: `8000` (Gunicorn). Tráfico: desde cualquier lugar. HTTP inseguro: **no**.
5. **Escala**: mínimo **0**, máximo **1**. Con 0 réplicas no hay costo cuando nadie la usa. Antes de la
   presentación o de las pruebas de carga se sube el mínimo a 1 (y el máximo a 3 para la carga), y después se
   vuelve a 0.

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

## Si algo falla

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| Al crear App Service: `SubscriptionIsOverQuotaForSku`, «Current Limit (B1/F1 …): 0» | Azure for Students no tiene cuota de App Service | Usar Container Apps (este documento) |
| Al crear el entorno: «Azure Monitor log destination is not supported … express environments» | El portal propone Azure Monitor | Elegir «No guardar registros» en Supervisión |
| La revisión no arranca: `unauthorized` al descargar la imagen | Falta el registro `ghcr.io` o venció el token | Paso 3 |
| Registro con `could not connect to server` | La base no acepta a Azure | Paso 2 |
| `ImproperlyConfigured` en el registro | Variable mal escrita o fuera de rango (p. ej. `SESION_MINUTOS`) | El mensaje dice cuál; corregirla en el paso 5 |
| 400 Bad Request | Se entra por un dominio propio | Agregarlo a `ALLOWED_HOSTS` y `CSRF_TRUSTED_ORIGINS` |
| La página tarda unos segundos la primera vez | La aplicación estaba en 0 réplicas | Normal; subir el mínimo a 1 durante la presentación |
| `azure/login`: «No matching federated identity record» | La credencial federada no calza con el repositorio o el entorno | Paso 4.2 (entorno `produccion`, nombre exacto del repositorio) |
| El workflow «Despliegue» se salta | Falta la variable `AZURE_CONTAINERAPP_NAME` | Paso 4.4 |
