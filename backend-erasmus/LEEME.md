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
sudo apt install libreoffice-writer poppler-utils python3-pil ffmpeg p7zip-full unrar libheif-examples
```

LibreOffice convierte los testimonios a PDF, `poppler-utils` lee el texto de los PDF y `python3-pil`
limpia los metadatos EXIF de las fotos (incluida la ubicación GPS). `ffmpeg` quita los metadatos de los
vídeos y convierte a MP4 los que el navegador no reproduce (sin él, los vídeos se copian tal cual).
`p7zip-full` y `unrar` abren las fotos que vengan dentro de un .rar o .7z (los .zip no necesitan nada), y
`libheif-examples` convierte las fotos HEIC de iPhone. Si `unrar` no se instala, quita esa palabra del comando.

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

## Cargar el contenido real del Drive

**1. Descargar la carpeta «Públicas».** En Google Drive, botón derecho sobre «Públicas» → *Descargar*.
Si hay mucho contenido, Google lo divide en varios zip (`Públicas-…-001.zip`, `-002.zip`…):
descomprímelos todos en la misma carpeta.

```bash
mkdir -p ~/drive-erasmus && cd ~/drive-erasmus
for z in ~/Downloads/Públicas-*.zip; do unzip -o -q "$z"; done
ls ~/drive-erasmus/Públicas | head      # deben salir las carpetas «Braga - …», «Polonia - …»…
```

**2. Quitar las experiencias de prueba** (las importadas antes con el ETL; lo enviado con el
formulario no se toca). Pide escribir `BORRAR` para confirmar y borra también las colecciones
de país que se queden vacías:

```bash
python3 scripts/etl_erasmus.py --deshacer --admin TU_EMAIL_ADMIN
```

**3. Prueba en seco y revisión del informe.** No toca DSpace:

```bash
python3 scripts/etl_erasmus.py --origen ~/drive-erasmus/Públicas --solo-preparar --geocodificar
```

Abre el `informe-….csv` que indica al final (en `~/erasmus-etl/`). La columna «avisos» dice qué se
ha deducido y conviene revisar (ciudad o universidad sacadas del texto, curso deducido de la fecha
de las fotos, temas asignados por palabras clave…) y qué carpetas no se pueden importar.

**4. Carga real**:

```bash
python3 scripts/etl_erasmus.py --origen ~/drive-erasmus/Públicas --geocodificar --admin TU_EMAIL_ADMIN
/dspace/bin/dspace index-discovery -b
```

Lo que el informe marque para revisar se corrige después en DSpace (ficha de la experiencia →
menú ⋮ → *Editar ítem* → *Metadatos*).

## Formato de entrada del ETL

```
Públicas/
├── Encuesta de satisfacción.csv   (opcional: Google Forms → Descargar respuestas (.csv))
├── Braga - Hamza …/               «Destino - Nombre» o «Nombre - Destino»
│   ├── ERASMUS.docx               uno o varios documentos: .docx .odt .rtf .doc .pdf .txt
│   ├── IMG_20171027_….jpg         fotos (también en subcarpetas); las copias repetidas se descartan
│   └── vídeos .mp4 .mov .avi …
├── Polonia - Hallar/              si solo se indica el país, la ciudad se busca en el testimonio
└── …
(la carpeta «Nuevas», si está al lado de «Públicas», se ignora)
```

Qué hace con cada carpeta:

- **Destino y estudiante**: del nombre de la carpeta (reconoce cuál de las dos partes es la ciudad o el
  país). Si solo pone el país, busca en el texto la ciudad más mencionada; si no la encuentra, sitúa
  la experiencia en el centro del país y lo avisa.
- **Testimonio**: el documento con más texto. Los demás documentos se publican como «Documento
  complementario». Todos se convierten a PDF.
- **Documentos tipo formulario** («Universidad: …», «Curso: …», «Valoración global: 8/10»): esos datos
  se pasan a metadatos y se quitan del texto. Las líneas con datos personales (DNI, correo, teléfono,
  dirección, fecha de nacimiento, cuenta bancaria…) no se publican: en ese caso el PDF se genera desde
  el texto ya limpio.
- **Si no hay encuesta**: el curso sale del texto («2017/2018») o de la fecha de las fotos; la universidad
  y el idioma de las clases, del texto; los temas del tesauro, de palabras clave del testimonio.
  Las valoraciones de 1 a 5 solo se rellenan si vienen en la encuesta o en el documento.
- **Fotos**: se reducen a 2000 px como máximo y se les quitan los metadatos (incluido el GPS).
- **Vídeos**: se les quitan los metadatos y, si el navegador no los reproduce o pasan de 80 MB,
  se convierten a MP4.

La encuesta, si existe, se cruza con cada carpeta por la columna «Carpeta» (o por el nombre del
estudiante) y manda sobre lo deducido. Las cabeceras se reconocen aunque cambien un poco: «Ciudad»,
«País», «Universidad», «Curso», «Duración», «Titulación», «Idioma», «Calidad de vida», «Ambiente»,
«Coste de vida», «Exigencia», «Valoración global», «Recomendarías», «Gasto», «Temas», «Consejos».
El correo y la marca temporal de la encuesta se descartan.

Las ciudades que no están en la tabla interna se buscan en OpenStreetMap con `--geocodificar`.
