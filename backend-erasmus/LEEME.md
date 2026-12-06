# Repositorio de Experiencias Erasmus (UGR) · backend

Configuración de DSpace 9.4 y scripts de administración del repositorio.

## Contenido

| Ruta | Qué es |
|---|---|
| `instalar-backend.sh` | Instala o actualiza la configuración en `/dspace` (repetible, hace copia de seguridad) |
| `config/` | Formularios de envío, filtros y ordenaciones, vocabularios (ISCED-F 2013 y temas), esquema `erasmus`, licencia |
| `scripts/configurar_acceso.py` | Acceso restringido, grupos, usuarios de demostración y revisión de envíos |
| `scripts/etl_erasmus.py` | ETL: carpeta del Drive + encuesta → DSpace |
| `scripts/usuarios_demo.csv` | Usuarios de demostración (edítalo si quieres otros) |

## Requisitos (una vez)

```bash
sudo apt install libreoffice-writer poppler-utils python3-pil
```

LibreOffice convierte los testimonios a PDF, `poppler-utils` lee el texto de los PDF y `python3-pil`
limpia los metadatos EXIF de las fotos (incluida la ubicación GPS). Los scripts no necesitan nada más.

## Orden de instalación

```bash
# 1) Configuración del backend (luego reinicia el backend)
bash instalar-backend.sh
pkill -f server-boot.jar; ~/start-dspace.sh

# 2) Acceso restringido + usuarios de demostración (pide la contraseña del administrador)
python3 scripts/configurar_acceso.py --admin TU_EMAIL_ADMIN

# 3) Prueba en seco del ETL (no toca DSpace) y revisa el informe que genera
python3 scripts/etl_erasmus.py --origen "~/Descargas/Drive Erasmus" --solo-preparar

# 4) Carga real
python3 scripts/etl_erasmus.py --origen "~/Descargas/Drive Erasmus" --admin TU_EMAIL_ADMIN
```

Tanto `configurar_acceso.py` como `etl_erasmus.py` se pueden ejecutar varias veces: no duplican
grupos, usuarios, colecciones ni experiencias (el ETL recuerda lo importado en `~/erasmus-etl/estado_etl.json`).

## Usuarios de demostración

| Correo | Contraseña | Rol |
|---|---|---|
| estudiante.demo@erasmus-ugr.es | ErasmusDemo2026 | Estudiante: consulta y envía experiencias |
| personal.demo@erasmus-ugr.es | ErasmusDemo2026 | Personal del centro: consulta y envía |
| coordinacion.demo@erasmus-ugr.es | ErasmusDemo2026 | Coordinación: revisa y publica los envíos |

## Formato de entrada del ETL

```
Drive Erasmus/
├── Públicas/                          ← solo se importa esta carpeta
│   ├── Encuesta de satisfacción.csv   (Google Forms → Descargar respuestas (.csv))
│   ├── García López, Ana - Bolonia/
│   │   ├── Testimonio.docx | .odt | .pdf | .txt
│   │   └── fotos .jpg/.png y vídeos .mp4
│   └── ...
└── Nuevas/                            ← se ignora
```

La encuesta se cruza con cada carpeta por la columna «Carpeta» (o por el nombre del estudiante).
Las cabeceras se reconocen aunque cambien un poco: «Ciudad», «País», «Universidad», «Curso»,
«Duración», «Titulación», «Idioma», «Calidad de vida», «Ambiente», «Coste de vida», «Exigencia»,
«Valoración global», «Recomendarías», «Gasto», «Temas», «Consejos». El correo y la marca temporal
de la encuesta se descartan (no se publican).

Si una ciudad no está en la tabla interna de coordenadas, añade `--geocodificar` para buscarla en
OpenStreetMap.
