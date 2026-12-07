# Despliegue en Azure App Service (módulo final M12)

Observación 3 del docente (ES3). La aplicación corre en **Azure App Service (Linux, Python 3.13)**, usa la base
**Azure Database for PostgreSQL** que ya existe desde la ES3, y se publica sola desde GitHub Actions cada vez que
el CI de `main` termina en verde.

```
GitHub (main) ──CI en verde──► workflow «Despliegue» ──zip──► App Service (Oryx instala requirements.txt)
                                                                  │  bash startup.sh: migrate + gunicorn
                                                                  ▼
                                             Azure Database for PostgreSQL (TLS, sslmode=require)
```

Las credenciales **nunca** se escriben en el repositorio ni en el chat: van en la configuración de App Service
y en los secretos de GitHub.

## 0. Antes de empezar

- Integrar en `main` los PR #37 a #41 (este documento llega con el #41).
- Tener a mano el `.env.nube` (datos de la base) y el `.env` (datos del correo).
- Saber la región de la base de datos: App Service va en **la misma región** (menos latencia, sin costo de
  tráfico entre regiones). Si la suscripción Azure for Students restringe regiones, ver *Policy → Allowed locations*.

## 1. Crear la aplicación web

1. En <https://portal.azure.com>: **Crear un recurso → Aplicación web**.
2. Pestaña **Datos básicos**:

   | Campo | Valor |
   |---|---|
   | Suscripción | Azure for Students |
   | Grupo de recursos | `rg-aceros-aza` (el de la base) |
   | Nombre | por ejemplo `aceros-aza` (será `https://aceros-aza.azurewebsites.net`; si está ocupado, agregar un sufijo) |
   | Publicar | Código |
   | Pila del entorno en tiempo de ejecución | Python 3.13 |
   | Sistema operativo | Linux |
   | Región | la misma de la base de datos |
   | Plan de Linux | Crear nuevo: `plan-aceros-aza` |
   | Plan de precios | **Básico B1** |

   B1 cuesta aproximadamente USD 13 al mes y se descuenta del crédito de Azure for Students. El plan gratuito
   F1 no sirve: limita la CPU a 60 minutos al día y no permite «Siempre activo», así que no aguanta las
   pruebas de carga.
3. Pestaña **Base de datos**: no crear ninguna (ya existe).
4. Pestaña **Implementación**: dejar la implementación continua **deshabilitada** (la hace nuestro workflow).
5. Pestaña **Supervisión**: Application Insights **No** (no hace falta y evita costos).
6. **Revisar y crear → Crear**. Esperar a que termine e **Ir al recurso**.

## 2. Permitir que la aplicación llegue a la base

1. Abrir el **servidor flexible de PostgreSQL** → **Redes**.
2. Marcar **«Permitir el acceso público desde cualquier servicio de Azure dentro de Azure a este servidor»**.
3. **Guardar**. Las reglas de IP de cada integrante se mantienen.

## 3. Variables de la aplicación

En la aplicación web → **Configuración → Variables de entorno → Configuración de la aplicación** →
**+ Agregar** una por una y al final **Aplicar** (la aplicación se reinicia).

| Nombre | Valor |
|---|---|
| `SECRET_KEY` | Una **nueva**: `python -c "import secrets; print(secrets.token_urlsafe(50))"`. Nunca una del historial. |
| `DEBUG` | `False` |
| `HTTPS` | `True` |
| `DB_HOST`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Los de `.env.nube` |
| `DB_PORT` | `5432` |
| `DB_SSLMODE` | `require` |
| `DB_CONN_MAX_AGE` | `60` |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` | Los del `.env` (correo de recuperación) |
| `SESION_MINUTOS` | `30` (o el valor que acuerden) |
| `SCM_DO_BUILD_DURING_DEPLOYMENT` | `true` (Azure instala `requirements.txt` y ejecuta `collectstatic` al publicar) |

`ALLOWED_HOSTS` y `CSRF_TRUSTED_ORIGINS` **no** hacen falta: `settings.py` toma el nombre del sitio de la
variable `WEBSITE_HOSTNAME`, que Azure define sola.

## 4. Configuración general

En **Configuración → Configuración general**:

| Opción | Valor |
|---|---|
| Comando de inicio | `bash startup.sh` |
| Siempre activo | Activado |
| Solo HTTPS | Activado |
| Versión mínima de TLS | 1.2 |
| Credenciales de publicación de autenticación básica de SCM | Activado (las necesita el perfil de publicación del paso 6) |

**Guardar**.

## 5. Comprobación de estado

**Supervisión → Comprobación de estado** → Habilitar, ruta `/salud/` → **Guardar**. Si la aplicación o la base
dejan de responder, Azure lo detecta (la ruta responde 503 sin detalles internos).

## 6. Conectar GitHub

1. En la aplicación web → **Información general → Descargar perfil de publicación**. Se descarga un archivo
   `.PublishSettings`: **contiene credenciales**, no se sube a ninguna parte.
2. En GitHub → repositorio → **Settings → Secrets and variables → Actions**:
   - Pestaña **Secrets** → **New repository secret**: nombre `AZURE_WEBAPP_PUBLISH_PROFILE`, valor: todo el
     contenido del archivo (abrirlo con el Bloc de notas, copiar y pegar).
   - Pestaña **Variables** → **New repository variable**: nombre `AZURE_WEBAPP_NAME`, valor: el nombre de la
     aplicación (por ejemplo `aceros-aza`).
3. **Borrar** el archivo `.PublishSettings` del PC.

## 7. Primer despliegue

1. GitHub → **Actions → Despliegue → Run workflow** (rama `main`).
2. El workflow empaqueta el código, lo publica, espera a que Azure lo compile y prueba `/salud/` hasta 5 minutos.
3. Mientras tanto, en Azure: **Supervisión → Secuencia de registro** muestra la instalación, las migraciones y
   el arranque de Gunicorn.

Desde ahí, cada integración a `main` con el CI en verde se despliega sola.

## 8. Verificación (evidencia para el informe)

| # | Qué comprobar | Resultado esperado |
|---|---|---|
| 1 | `https://<app>.azurewebsites.net/salud/` | `{"estado": "ok", "base_de_datos": "ok"}`, código 200 |
| 2 | `http://<app>.azurewebsites.net/` | Redirige a `https://` |
| 3 | Iniciar sesión con el Administrador de la base en la nube | Entra al inicio |
| 4 | Recuperar contraseña desde el login | Llega el correo con un enlace `https://<app>...` y funciona |
| 5 | `python -m simulador` apuntando a la URL de Azure | El monitoreo muestra las inspecciones en menos de 3 s |
| 6 | Pruebas de carga (`docs/carga.md`) contra la URL de Azure | Criterios de aceptación cumplidos |
| 7 | Actions → Despliegue | Último despliegue en verde |

## Si algo falla

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| «Application Error» y en el registro `could not connect to server` | La base no acepta a Azure | Paso 2 |
| Error 400 Bad Request | Falta `WEBSITE_HOSTNAME` o se usa un dominio propio | Agregarlo a `ALLOWED_HOSTS` y `CSRF_TRUSTED_ORIGINS` |
| 403 al enviar formularios (CSRF) | Se entra por un dominio distinto del sitio | Igual que el anterior |
| Página sin estilos | `collectstatic` no corrió | Revisar `SCM_DO_BUILD_DURING_DEPLOYMENT=true` y volver a desplegar |
| `ImproperlyConfigured` en el registro | Variable mal escrita o fuera de rango (p. ej. `SESION_MINUTOS`) | El mensaje dice cuál; corregirla en el paso 3 |
| El workflow «Despliegue» se salta | Falta la variable `AZURE_WEBAPP_NAME` | Paso 6 |
