# Repositorio de Experiencias Erasmus · UGR

Práctica final: repositorio de experiencias Erasmus sobre **DSpace 9.4** (backend Spring Boot + frontend Angular).
Este repositorio solo guarda lo que hemos cambiado respecto a un DSpace 9.4 recién instalado.

| Carpeta | Qué contiene |
|---|---|
| `frontend/` | Tema `custom` (`src/themes/custom`) y bloques de configuración (`config/config.erasmus.yml`) |
| `backend-erasmus/` | Configuración del backend, instalador y scripts (acceso restringido, ETL). Detalles en su `LEEME.md` |
| `datos-demo/` | Carpeta de ejemplo del Drive (`Públicas` + encuesta) para probar el ETL |

## Puesta en marcha en un DSpace 9.4 limpio

Requisitos: DSpace 9.4 instalado en `/dspace`, Solr y PostgreSQL funcionando, y

```bash
sudo apt install libreoffice-writer poppler-utils python3-pil
```

### 1. Backend

```bash
cd backend-erasmus
bash instalar-backend.sh
# reiniciar el backend y, cuando responda en http://localhost:8080/server/api:
python3 scripts/configurar_acceso.py --admin TU_EMAIL_ADMIN
python3 scripts/etl_erasmus.py --origen "../datos-demo/Drive Erasmus" --admin TU_EMAIL_ADMIN
/dspace/bin/dspace index-discovery -b
```

### 2. Frontend

Sustituye `RUTA_FRONTEND` por la carpeta de tu `dspace-angular`:

```bash
cp -r frontend/src/themes/custom RUTA_FRONTEND/src/themes/
cd RUTA_FRONTEND
```

Activa el módulo del tema (en DSpace viene comentado). Sin esto, la ficha de cada experiencia
sale con la plantilla original de DSpace y las fotos no se ven:

```bash
sed -i -E 's#^// *(import \{ EagerThemeModule as CustomEagerThemeModule \})#\1#; s#^( *)// *(CustomEagerThemeModule,)#\1\2#' src/themes/eager-themes.module.ts
grep -n Custom src/themes/eager-themes.module.ts   # las 2 líneas deben salir SIN // delante
```

Copia en `config/config.prod.yml` los bloques de `frontend/config/config.erasmus.yml`.
Si una clave ya existe (por ejemplo `themes:` o `languages:`), **sustitúyela**: no la dupliques,
porque una clave repetida provoca un error 500 al arrancar.

```bash
sed -i "s/vocabulary: 'srsc'/vocabulary: 'temaserasmus'/" config/config.prod.yml
yarn merge-i18n -s src/themes/custom/assets/i18n
rm -rf dist && yarn build:prod && yarn serve:ssr
```

### Usuarios de demostración

El repositorio es de acceso restringido. Contraseña de todos: `ErasmusDemo2026`

- `estudiante.demo@erasmus-ugr.es` y `personal.demo@erasmus-ugr.es` — consultan y envían experiencias
- `coordinacion.demo@erasmus-ugr.es` — además revisa y aprueba los envíos

## Actualizar tras un cambio

```bash
git pull
bash backend-erasmus/instalar-backend.sh                  # si cambió algo del backend
cp -r frontend/src/themes/custom RUTA_FRONTEND/src/themes/  # si cambió el tema; luego recompilar
```
