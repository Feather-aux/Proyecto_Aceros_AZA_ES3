# Sistema de Monitoreo y Trazabilidad del Trefilado — Aceros AZA

Aplicación web en Django que recibe por API los resultados de la inspección angular de la planta, calcula su estado contra la receta del lote, los guarda con su trazabilidad completa y los muestra según el rol de cada persona: Operador, Supervisor o Administrador.

Proyecto Integrado · INACAP Sede Santiago Centro · Desafío API2 «Aceros AZA».
Equipo: Gustavo Quezada, Tomás Zúñiga y Miguel Celis.

## Contenido

- [Qué hace](#qué-hace)
- [Requisitos](#requisitos)
- [Instalación local](#instalación-local)
- [Variables de entorno](#variables-de-entorno)
- [Sistema de captura (simulador)](#sistema-de-captura-simulador)
- [Pruebas y calidad](#pruebas-y-calidad)
- [Base de datos en Azure](#base-de-datos-en-azure)
- [Despliegue en Azure Container Apps](#despliegue-en-azure-container-apps)
- [Estructura del proyecto](#estructura-del-proyecto)
- [Documentación](#documentación)
- [Flujo de trabajo con Git](#flujo-de-trabajo-con-git)

## Qué hace

| Rol | Puede |
|---|---|
| **Operador** | Ver el monitoreo en curso de su lote (se actualiza cada 2 s), su historial y sus alertas. Tomar y entregar su turno. |
| **Supervisor** | Todo lo anterior para todos los lotes, más trazabilidad, indicadores, comparación de recetas y operadores, exportación CSV/PDF, turnos y umbral de alerta. |
| **Administrador** | Todo lo anterior, más usuarios, política de acceso, recetas, lotes y bitácora de auditoría. |

Seguridad: sesión con CSRF, contraseñas con hash, bloqueo por intentos fallidos configurable (global y por cuenta), expiración de sesión por inactividad, permisos por rol verificados en cada ruta, bitácora de auditoría inmutable y token con hash para la API de ingesta.

## Requisitos

- Python 3.13
- PostgreSQL 17 (o 16), con permiso para crear la extensión `btree_gist`
- Git

## Instalación local

Comandos para PowerShell en Windows.

```powershell
git clone https://github.com/Feather-aux/Proyecto_Aceros_AZA_ES3.git
cd Proyecto_Aceros_AZA_ES3
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt   # la aplicación + herramientas de desarrollo y pruebas
```

1. En PostgreSQL, crea la base (por ejemplo `aceros_aza`) y un usuario dueño de ella.
2. Copia `.env.example` como `.env` y completa al menos `SECRET_KEY` y las `DB_*`.
   Para generar una `SECRET_KEY`: `python -c "import secrets; print(secrets.token_urlsafe(50))"`.
3. Crea las tablas y el primer Administrador:

```powershell
python manage.py migrate
python manage.py createsuperuser
python manage.py generar_datos_demo   # opcional: recetas, lotes e inspecciones de demostración (DEMOSIM-)
python manage.py runserver
```

Abre <http://127.0.0.1:8000/> e inicia sesión con el Administrador. `/salud/` responde 200 si la aplicación y la base están bien.

## Variables de entorno

El detalle está en [`.env.example`](.env.example). El archivo `.env` **nunca** se sube al repositorio (lo excluye `.gitignore` y lo vigila gitleaks en el CI).

| Variable | Obligatoria | Uso |
|---|---|---|
| `SECRET_KEY` | Sí | Clave de Django. Una distinta por entorno; nunca la del historial. |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Sí | Conexión a PostgreSQL. |
| `DB_HOST`, `DB_PORT` | No | Por defecto `localhost` y `5432`. |
| `DB_SSLMODE`, `DB_CONN_MAX_AGE` | No | En Azure: `require` y `60`. En local: `prefer` y `0`. |
| `DEBUG`, `ALLOWED_HOSTS` | No | `DEBUG=True` solo en desarrollo. |
| `HTTPS` | No | `True` en producción: redirección a HTTPS, HSTS y cookies seguras. |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` | No | Correo de recuperación de contraseña. Sin `EMAIL_HOST`, el correo se muestra en la consola. |
| `SESION_MINUTOS` | No | Minutos de inactividad antes de cerrar la sesión (30; rango 5–480). |
| `ACCESO_MAX_INTENTOS`, `ACCESO_MINUTOS_BLOQUEO` | No | Valores **iniciales** de la política de bloqueo (5 y 15). Después los cambia el Administrador en «Política de acceso». |

Para trabajar contra otra base **solo en una terminal**: `$env:ARCHIVO_ENV = ".env.nube"`. Para volver: `Remove-Item Env:ARCHIVO_ENV`.

## Sistema de captura (simulador)

El simulador reemplaza a la cámara de la planta: genera resultados y los envía a la API de ingesta con un token.

```powershell
python manage.py crear_token_ingesta "Simulador planta"   # muestra el token UNA sola vez
$env:SIMULADOR_TOKEN = "<token>"
python -m simulador --lote L-001 --limite-min 170 --limite-max 190 --pausa 3
```

Contrato de la API: [`docs/api_ingesta.md`](docs/api_ingesta.md) · Manual del simulador: [`docs/simulador.md`](docs/simulador.md).

## Pruebas y calidad

```powershell
python -m pytest -q        # nunca en una terminal con ARCHIVO_ENV activo
ruff check .
bandit -c pyproject.toml -r . -q
pip-audit -r requirements-dev.txt
python manage.py makemigrations --check --dry-run
```

Pruebas de punta a punta (un Chromium real recorre la interfaz de cada perfil):

```powershell
pip install -r requirements-e2e.txt
python -m playwright install chromium
python -m pytest -m e2e tests/e2e
```

En cada push, GitHub Actions ejecuta tres trabajos:

- **secretos**: gitleaks revisa todo el historial con las reglas de [`.gitleaks.toml`](.gitleaks.toml).
- **calidad**: ruff, bandit, pip-audit, `check --deploy`, migraciones y pytest contra PostgreSQL 17.
- **e2e**: pruebas de punta a punta con Playwright (acceso, administración, monitoreo, trazabilidad y gestión).

## Base de datos en Azure

Azure Database for PostgreSQL – servidor flexible (B1ms), con `BTREE_GIST` en `azure.extensions`, acceso solo desde las IP del equipo y conexión cifrada (`DB_SSLMODE=require`). Las credenciales van en `.env.nube`, que Git ignora; compruébalo con `git check-ignore .env.nube`.

```powershell
$env:ARCHIVO_ENV = ".env.nube"
python manage.py migrate
```

## Despliegue en Azure Container Apps

La aplicación se publica sola como contenedor en Azure Container Apps (plan de consumo, Canada Central) cada vez
que el CI de `main` termina en verde (workflow [`despliegue.yml`](.github/workflows/despliegue.yml)): construye la
imagen del [`Dockerfile`](Dockerfile), la sube a ghcr.io y crea una revisión nueva. Al arrancar,
[`startup.sh`](startup.sh) aplica las migraciones e inicia Gunicorn; WhiteNoise entrega los archivos estáticos.
App Service (propuesto en la ES2) no está disponible: Azure for Students tiene cuota 0. La puesta en marcha paso a
paso y el porqué están en [`docs/despliegue_azure.md`](docs/despliegue_azure.md).

| Archivo | Para qué |
|---|---|
| `requirements.txt` | Lo que lleva la imagen de producción: solo la aplicación |
| `Dockerfile`, `.dockerignore` | Imagen de producción (sin pruebas, documentos ni secretos; usuario sin privilegios) |
| `requirements-dev.txt` | Desarrollo y CI: la aplicación más pytest, ruff, bandit y pip-audit |
| `requirements-e2e.txt` | Pruebas de punta a punta (Playwright) |
| `requirements-carga.txt` | Pruebas de carga (Locust, ver [`docs/carga.md`](docs/carga.md)) |

## Estructura del proyecto

| Carpeta | Contenido |
|---|---|
| `aceros_aza/` | Configuración del proyecto y ruta `/salud/` |
| `usuarios/` | Acceso, permisos por rol, recuperación de contraseña, gestión de cuentas y política de acceso |
| `auditoria/` | Bitácora de auditoría inmutable |
| `recetas/` | Recetas y límites de tolerancia |
| `produccion/` | Lotes, batches, eventos y turnos de operador |
| `inspecciones/` | API de ingesta, trazabilidad, indicadores y exportación |
| `alertas/` | Alertas por rechazo y por cercanía al límite, umbral |
| `monitoreo/` | Monitoreo en curso e historial |
| `simulador/` | Cliente externo que reemplaza a la cámara |
| `templates/`, `static/` | Interfaz (Bootstrap 5) |
| `docs/` | API, simulador, matriz de permisos, interfaz y cambios SC-01 |
| `tests/` | Pruebas automatizadas (pytest) |

## Documentación

- [`docs/matriz_rbac.md`](docs/matriz_rbac.md): qué rol usa cada ruta (la verifica `tests/test_matriz_rbac.py`).
- [`docs/api_ingesta.md`](docs/api_ingesta.md): contrato de la API para el sistema de captura.
- [`docs/simulador.md`](docs/simulador.md): opciones del simulador y prueba manual CP-36.
- [`docs/interfaz.md`](docs/interfaz.md): criterios de la interfaz.
- [`docs/cambios_sc01.md`](docs/cambios_sc01.md): cambios de la solicitud de cambio SC-01.

## Flujo de trabajo con Git

1. Cada cambio se hace en una rama propia (`feat/...`, `fix/...`, `docs/...`, `ci/...`).
2. Se sube la rama y se abre un Pull Request hacia `main`.
3. Se integra solo con el CI en verde. No se hacen commits directos a `main`.
4. Nunca se suben `.env`, `.env.nube` ni ninguna credencial.
