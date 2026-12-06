#!/usr/bin/env python3
"""
ETL del Repositorio de Experiencias Erasmus (UGR)
=================================================

Lleva las experiencias de la carpeta compartida (Drive) a DSpace sin trabajo manual.

ORIGEN (lo que se descarga del Drive)
  Drive Erasmus/
  ├── Públicas/                     ← solo se importa esta carpeta
  │   ├── Encuesta de satisfacción.csv   (respuestas del formulario, descargadas como CSV)
  │   ├── García López, Ana - Bolonia/
  │   │   ├── Testimonio.docx | .odt | .pdf | .txt
  │   │   └── *.jpg / *.png / *.mp4
  │   └── ...
  └── Nuevas/                       ← se ignora (pendiente de revisión)

EXTRACCIÓN
  - Lee la encuesta (cabeceras flexibles) y la cruza con cada carpeta (columna «Carpeta» o nombre).
  - Extrae el texto del testimonio (docx, odt, pdf o txt).

TRANSFORMACIÓN
  - Anonimiza: solo se publica el nombre del estudiante. Se descartan el correo y la marca
    temporal de la encuesta, se borran correos y teléfonos del texto y se eliminan los
    metadatos EXIF de las fotos (incluida la ubicación GPS).
  - Convierte el testimonio a PDF (LibreOffice), para leerlo en la web sin descargarlo.
  - Normaliza: país y ciudad en español, curso «AAAA-AAAA», duración, idiomas, valoraciones
    «N · Etiqueta», área ISCED-F 2013 a partir de la titulación, temas del tesauro.
  - Geolocaliza cada destino (tabla interna de ciudades; opcionalmente OpenStreetMap).

CARGA
  - Crea (si no existe) la colección de cada país dentro de «Experiencias Erasmus»,
    con acceso restringido, envío para la comunidad y paso de revisión.
  - Genera paquetes Simple Archive Format y los importa con «dspace import».
  - Genera miniaturas (filter-media) y deja un informe CSV.
  - Recuerda lo ya importado: si se vuelve a ejecutar, solo carga lo nuevo.

Uso:
  python3 etl_erasmus.py --origen "~/Descargas/Drive Erasmus" --admin TU_EMAIL_ADMIN
  python3 etl_erasmus.py --origen "..." --solo-preparar      (prueba en seco: no toca DSpace)
"""
import argparse
import csv
import getpass
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from xml.etree import ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

DOC_EXT = {'.docx', '.odt', '.doc', '.rtf', '.pdf', '.txt'}
IMG_EXT = {'.jpg', '.jpeg', '.png', '.webp', '.heic', '.tif', '.tiff'}
VID_EXT = {'.mp4', '.webm', '.mov', '.m4v'}

COMUNIDAD = 'Experiencias Erasmus'


# =============================================================================
#  Tablas de normalización
# =============================================================================
def norm(s):
    """minúsculas, sin tildes ni espacios sobrantes (para comparar)."""
    s = unicodedata.normalize('NFKD', str(s or '')).encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', s).strip().lower()


PAISES = {
    'italia': 'Italia', 'italy': 'Italia', 'portugal': 'Portugal', 'alemania': 'Alemania', 'germany': 'Alemania',
    'deutschland': 'Alemania', 'chequia': 'Chequia', 'republica checa': 'Chequia', 'czech republic': 'Chequia',
    'czechia': 'Chequia', 'francia': 'Francia', 'france': 'Francia', 'polonia': 'Polonia', 'poland': 'Polonia',
    'belgica': 'Bélgica', 'belgium': 'Bélgica', 'austria': 'Austria', 'paises bajos': 'Países Bajos',
    'holanda': 'Países Bajos', 'netherlands': 'Países Bajos', 'the netherlands': 'Países Bajos',
    'dinamarca': 'Dinamarca', 'denmark': 'Dinamarca', 'suecia': 'Suecia', 'sweden': 'Suecia',
    'finlandia': 'Finlandia', 'finland': 'Finlandia', 'noruega': 'Noruega', 'norway': 'Noruega',
    'irlanda': 'Irlanda', 'ireland': 'Irlanda', 'hungria': 'Hungría', 'hungary': 'Hungría',
    'eslovaquia': 'Eslovaquia', 'slovakia': 'Eslovaquia', 'eslovenia': 'Eslovenia', 'slovenia': 'Eslovenia',
    'croacia': 'Croacia', 'croatia': 'Croacia', 'grecia': 'Grecia', 'greece': 'Grecia', 'estonia': 'Estonia',
    'letonia': 'Letonia', 'latvia': 'Letonia', 'lituania': 'Lituania', 'lithuania': 'Lituania',
    'rumania': 'Rumanía', 'romania': 'Rumanía', 'bulgaria': 'Bulgaria', 'turquia': 'Turquía', 'turkey': 'Turquía',
    'turkiye': 'Turquía', 'malta': 'Malta', 'islandia': 'Islandia', 'iceland': 'Islandia',
    'luxemburgo': 'Luxemburgo', 'luxembourg': 'Luxemburgo', 'suiza': 'Suiza', 'switzerland': 'Suiza',
    'chipre': 'Chipre', 'cyprus': 'Chipre', 'reino unido': 'Reino Unido', 'united kingdom': 'Reino Unido',
}

# Ciudad → (nombre en español, país, latitud, longitud)
CIUDADES = {}
for _nombre, _alias, _pais, _lat, _lon in [
    ('Bolonia', 'bologna', 'Italia', 44.4949, 11.3426), ('Roma', 'rome', 'Italia', 41.9028, 12.4964),
    ('Milán', 'milano milan', 'Italia', 45.4642, 9.19), ('Florencia', 'firenze florence', 'Italia', 43.7696, 11.2558),
    ('Turín', 'torino turin', 'Italia', 45.0703, 7.6869), ('Padua', 'padova', 'Italia', 45.4064, 11.8768),
    ('Pisa', '', 'Italia', 43.7228, 10.4017), ('Venecia', 'venezia venice', 'Italia', 45.4408, 12.3155),
    ('Nápoles', 'napoli naples', 'Italia', 40.8518, 14.2681), ('Génova', 'genova genoa', 'Italia', 44.4056, 8.9463),
    ('Lisboa', 'lisbon', 'Portugal', 38.7223, -9.1393), ('Oporto', 'porto', 'Portugal', 41.1579, -8.6291),
    ('Coímbra', 'coimbra', 'Portugal', 40.2033, -8.4103), ('Braga', '', 'Portugal', 41.5454, -8.4265),
    ('Berlín', 'berlin', 'Alemania', 52.52, 13.405), ('Múnich', 'munchen munich', 'Alemania', 48.1351, 11.582),
    ('Hamburgo', 'hamburg', 'Alemania', 53.5511, 9.9937), ('Colonia', 'koln cologne', 'Alemania', 50.9375, 6.9603),
    ('Fráncfort', 'frankfurt', 'Alemania', 50.1109, 8.6821), ('Heidelberg', '', 'Alemania', 49.3988, 8.6724),
    ('Leipzig', '', 'Alemania', 51.3397, 12.3731), ('Dresde', 'dresden', 'Alemania', 51.0504, 13.7373),
    ('Friburgo', 'freiburg', 'Alemania', 47.999, 7.8421), ('Gotinga', 'gottingen', 'Alemania', 51.5413, 9.9158),
    ('Praga', 'praha prague', 'Chequia', 50.0755, 14.4378), ('Brno', '', 'Chequia', 49.1951, 16.6068),
    ('Lyon', 'lyons', 'Francia', 45.764, 4.8357), ('París', 'paris', 'Francia', 48.8566, 2.3522),
    ('Toulouse', 'tolosa', 'Francia', 43.6047, 1.4442), ('Burdeos', 'bordeaux', 'Francia', 44.8378, -0.5792),
    ('Marsella', 'marseille', 'Francia', 43.2965, 5.3698), ('Montpellier', '', 'Francia', 43.6108, 3.8767),
    ('Lille', '', 'Francia', 50.6292, 3.0573), ('Estrasburgo', 'strasbourg', 'Francia', 48.5734, 7.7521),
    ('Grenoble', '', 'Francia', 45.1885, 5.7245), ('Nantes', '', 'Francia', 47.2184, -1.5536),
    ('Cracovia', 'krakow cracow', 'Polonia', 50.0647, 19.945), ('Varsovia', 'warszawa warsaw', 'Polonia', 52.2297, 21.0122),
    ('Breslavia', 'wroclaw', 'Polonia', 51.1079, 17.0385), ('Gdansk', 'gdańsk', 'Polonia', 54.352, 18.6466),
    ('Poznan', 'poznań', 'Polonia', 52.4064, 16.9252), ('Gante', 'gent ghent', 'Bélgica', 51.0543, 3.7174),
    ('Bruselas', 'brussels bruxelles', 'Bélgica', 50.8503, 4.3517), ('Lovaina', 'leuven louvain', 'Bélgica', 50.8798, 4.7005),
    ('Amberes', 'antwerpen antwerp', 'Bélgica', 51.2194, 4.4025), ('Lieja', 'liege', 'Bélgica', 50.6326, 5.5797),
    ('Viena', 'wien vienna', 'Austria', 48.2082, 16.3738), ('Graz', '', 'Austria', 47.0707, 15.4395),
    ('Innsbruck', '', 'Austria', 47.2692, 11.4041), ('Salzburgo', 'salzburg', 'Austria', 47.8095, 13.055),
    ('Groninga', 'groningen', 'Países Bajos', 53.2194, 6.5665), ('Ámsterdam', 'amsterdam', 'Países Bajos', 52.3676, 4.9041),
    ('Utrecht', '', 'Países Bajos', 52.0907, 5.1214), ('Róterdam', 'rotterdam', 'Países Bajos', 51.9244, 4.4777),
    ('Leiden', '', 'Países Bajos', 52.1601, 4.497), ('Eindhoven', '', 'Países Bajos', 51.4416, 5.4697),
    ('Maastricht', '', 'Países Bajos', 50.8514, 5.691), ('Delft', '', 'Países Bajos', 52.0116, 4.3571),
    ('Copenhague', 'kobenhavn copenhagen', 'Dinamarca', 55.6761, 12.5683), ('Aarhus', 'arhus', 'Dinamarca', 56.1629, 10.2039),
    ('Estocolmo', 'stockholm', 'Suecia', 59.3293, 18.0686), ('Uppsala', '', 'Suecia', 59.8586, 17.6389),
    ('Lund', '', 'Suecia', 55.7047, 13.191), ('Gotemburgo', 'goteborg gothenburg', 'Suecia', 57.7089, 11.9746),
    ('Helsinki', '', 'Finlandia', 60.1699, 24.9384), ('Oslo', '', 'Noruega', 59.9139, 10.7522),
    ('Bergen', '', 'Noruega', 60.3913, 5.3221), ('Dublín', 'dublin', 'Irlanda', 53.3498, -6.2603),
    ('Galway', '', 'Irlanda', 53.2707, -9.0568), ('Cork', '', 'Irlanda', 51.8985, -8.4756),
    ('Budapest', '', 'Hungría', 47.4979, 19.0402), ('Bratislava', '', 'Eslovaquia', 48.1486, 17.1077),
    ('Liubliana', 'ljubljana', 'Eslovenia', 46.0569, 14.5058), ('Zagreb', '', 'Croacia', 45.815, 15.9819),
    ('Atenas', 'athens athina', 'Grecia', 37.9838, 23.7275), ('Salónica', 'thessaloniki', 'Grecia', 40.6401, 22.9444),
    ('Tallin', 'tallinn', 'Estonia', 59.437, 24.7536), ('Riga', '', 'Letonia', 56.9496, 24.1052),
    ('Vilna', 'vilnius', 'Lituania', 54.6872, 25.2797), ('Bucarest', 'bucuresti bucharest', 'Rumanía', 44.4268, 26.1025),
    ('Cluj-Napoca', 'cluj', 'Rumanía', 46.7712, 23.6236), ('Sofía', 'sofia', 'Bulgaria', 42.6977, 23.3219),
    ('Estambul', 'istanbul', 'Turquía', 41.0082, 28.9784), ('Ankara', '', 'Turquía', 39.9334, 32.8597),
    ('La Valeta', 'valletta msida malta', 'Malta', 35.8989, 14.5146), ('Reikiavik', 'reykjavik', 'Islandia', 64.1466, -21.9426),
    ('Luxemburgo', 'luxembourg', 'Luxemburgo', 49.6116, 6.1319),
]:
    for _k in [_nombre] + _alias.split():
        CIUDADES[norm(_k)] = (_nombre, _pais, _lat, _lon)

IDIOMAS = {
    'ingles': 'Inglés', 'english': 'Inglés', 'italiano': 'Italiano', 'italian': 'Italiano', 'frances': 'Francés',
    'french': 'Francés', 'aleman': 'Alemán', 'german': 'Alemán', 'portugues': 'Portugués', 'portuguese': 'Portugués',
    'neerlandes': 'Neerlandés', 'holandes': 'Neerlandés', 'dutch': 'Neerlandés', 'polaco': 'Polaco', 'polish': 'Polaco',
    'checo': 'Checo', 'czech': 'Checo', 'eslovaco': 'Eslovaco', 'hungaro': 'Húngaro', 'rumano': 'Rumano',
    'bulgaro': 'Búlgaro', 'griego': 'Griego', 'croata': 'Croata', 'esloveno': 'Esloveno', 'sueco': 'Sueco',
    'danes': 'Danés', 'noruego': 'Noruego', 'fines': 'Finés', 'estonio': 'Estonio', 'leton': 'Letón',
    'lituano': 'Lituano', 'turco': 'Turco', 'espanol': 'Español', 'castellano': 'Español', 'spanish': 'Español',
}

VALORACION = {5: '5 · Excelente', 4: '4 · Muy buena', 3: '3 · Buena', 2: '2 · Regular', 1: '1 · Mala'}
COSTE = {1: '1 · Muy barato', 2: '2 · Barato', 3: '3 · Medio', 4: '4 · Caro', 5: '5 · Muy caro'}
DIFICULTAD = {1: '1 · Muy baja', 2: '2 · Baja', 3: '3 · Media', 4: '4 · Alta', 5: '5 · Muy alta'}

# Titulación → campo ISCED-F 2013 (etiqueta del vocabulario isced.xml)
ISCED = [
    (r'informatic|telecomunic|datos|software|computer', 'Tecnologías de la información y las comunicaciones (TIC)'),
    (r'arquitect|edificacion|construccion', 'Arquitectura y construcción'),
    (r'derecho|criminolog', 'Derecho'),
    (r'bellas artes|musica|diseno|conservacion', 'Artes'),
    (r'fisica|quimica|geologia', 'Ciencias químicas, físicas y geológicas'),
    (r'biolog|bioquim|biotecnolog|genetica', 'Ciencias de la vida'),
    (r'ambiental', 'Medio ambiente'),
    (r'matematic|estadistic', 'Matemáticas y estadística'),
    (r'administracion|empresa|marketing|finanzas|contabilidad|comercio', 'Educación comercial y administración'),
    (r'periodismo|comunicacion audiovisual|informacion y documentacion|publicidad', 'Periodismo y documentación'),
    (r'economia|psicolog|sociolog|ciencias politicas|antropolog|geografia', 'Ciencias sociales y del comportamiento'),
    (r'medicina|enfermeria|farmacia|odontolog|fisioterapia|nutricion|optica|logopedia', 'Salud'),
    (r'trabajo social|educacion social', 'Servicios sociales'),
    (r'educacion|magisterio|pedagog|maestro', 'Educación'),
    (r'filolog|traduccion|lenguas|estudios ingleses|estudios franceses|linguistica', 'Idiomas'),
    (r'historia|filosofia|humanidades|arqueolog', 'Humanidades (excepto idiomas)'),
    (r'ingenieria|industrial|mecanic|electric|civil|caminos|quimica industrial', 'Ingeniería y profesiones afines'),
    (r'turismo', 'Servicios personales'),
    (r'veterinari', 'Veterinaria'),
    (r'agronom|agricola|forestal', 'Agricultura y ganadería'),
    (r'deporte|actividad fisica', 'Servicios personales'),
]


def cargar_temas():
    """Etiquetas válidas del tesauro de temas (las hojas del vocabulario)."""
    for ruta in [os.path.join(HERE, '..', 'config', 'controlled-vocabularies', 'temaserasmus.xml'),
                 '/dspace/config/controlled-vocabularies/temaserasmus.xml']:
        if os.path.exists(ruta):
            raiz = ET.parse(ruta).getroot()
            return {norm(n.get('label')): n.get('label') for n in raiz.iter('node') if n.find('isComposedBy') is None}
    return {}


TEMAS = cargar_temas()


# =============================================================================
#  Utilidades
# =============================================================================
class Aviso(list):
    def add(self, msg):
        self.append(msg)


def leer_csv(ruta):
    """Lee la encuesta exportada (Google Forms, Excel...). El separador se deduce de la cabecera."""
    with open(ruta, encoding='utf-8-sig', newline='') as f:
        cabecera = f.readline()
        f.seek(0)
        sep = max([',', ';', '\t'], key=cabecera.count)
        return list(csv.DictReader(f, delimiter=sep))


def campo(fila, *claves):
    """Busca en la fila de la encuesta la primera columna cuya cabecera contenga alguna de las claves."""
    for clave in claves:
        for col, valor in fila.items():
            if col and norm(clave) in norm(col):
                return (valor or '').strip()
    return ''


EMAIL_RE = re.compile(r'[\w.+-]+@[\w-]+(\.[\w-]+)+')
TEL_RE = re.compile(r'(?<![\w])(?:\+\d{2}[\s.-]?)?(?:\d[\s.-]?){8}\d(?!\d)')
URL_PERSONAL_RE = re.compile(r'(?:instagram|facebook|tiktok|twitter|x)\.com/[\w.]+|@[\w.]{3,}', re.I)


def anonimizar(texto):
    n = 0
    for rx, sust in ((EMAIL_RE, '[correo eliminado]'), (TEL_RE, '[teléfono eliminado]'),
                     (URL_PERSONAL_RE, '[perfil eliminado]')):
        texto, k = rx.subn(sust, texto)
        n += k
    return texto, n


def formato_nombre(nombre):
    """«Ana García López» → «García López, Ana» (formato de autor de DSpace)."""
    nombre = re.sub(r'\s+', ' ', nombre or '').strip()
    if not nombre or ',' in nombre:
        return nombre
    partes = nombre.split(' ')
    if len(partes) == 1:
        return nombre
    n_nombre = 2 if len(partes) >= 4 else 1
    return ' '.join(partes[n_nombre:]) + ', ' + ' '.join(partes[:n_nombre])


def normalizar_curso(valor, aviso):
    m = re.search(r'(\d{2,4})\s*[/\-–]\s*(\d{2,4})', valor or '')
    if not m:
        if valor:
            aviso.add(f'curso no reconocido: «{valor}»')
        return ''
    a, b = int(m.group(1)), int(m.group(2))
    a += 2000 if a < 100 else 0
    b += 2000 if b < 100 else 0
    return f'{a}-{b}'


def normalizar_duracion(valor):
    v = norm(valor)
    if 'practic' in v:
        return 'Erasmus+ Prácticas'
    if 'complet' in v or 'anual' in v or 'curso' in v and 'cuatri' not in v:
        return 'Curso completo'
    if 'segund' in v or '2' in v or 'primavera' in v:
        return 'Segundo cuatrimestre'
    if 'primer' in v or '1' in v or 'otono' in v:
        return 'Primer cuatrimestre'
    return valor.strip()


def normalizar_idiomas(valor, aviso):
    out = []
    for parte in re.split(r'[,;/]| y ', valor or ''):
        k = norm(parte)
        if not k:
            continue
        if k in IDIOMAS:
            if IDIOMAS[k] not in out:
                out.append(IDIOMAS[k])
        else:
            aviso.add(f'idioma no reconocido: «{parte.strip()}»')
    return out


def nota(valor, tabla, nombre, aviso):
    m = re.search(r'[1-5]', valor or '')
    if not m:
        if valor:
            aviso.add(f'{nombre} no válida: «{valor}»')
        return ''
    return tabla[int(m.group(0))]


def normalizar_si_no(valor):
    v = norm(valor)
    if v.startswith('s') or v.startswith('y'):
        return 'Sí'
    if v.startswith('n'):
        return 'No'
    return 'Depende' if v else ''


def area_isced(titulacion):
    t = norm(titulacion)
    for rx, etiqueta in ISCED:
        if re.search(rx, t):
            return etiqueta
    return ''


def normalizar_temas(valor, aviso):
    out = []
    for parte in re.split(r'[;\n]|,(?![^()]*\))', valor or ''):
        k = norm(parte)
        if not k:
            continue
        if k in TEMAS:
            out.append(TEMAS[k])
        else:
            parecido = [v for kk, v in TEMAS.items() if k in kk or kk in k]
            if parecido:
                out.append(parecido[0])
            else:
                aviso.add(f'tema fuera del tesauro (descartado): «{parte.strip()}»')
    return list(dict.fromkeys(out))


_cache_geo = {}


def geolocalizar(ciudad, pais, online, cache_path, aviso):
    k = norm(ciudad)
    if k in CIUDADES:
        return CIUDADES[k]
    clave = f'{k}|{norm(pais)}'
    if not _cache_geo and cache_path and os.path.exists(cache_path):
        _cache_geo.update(json.load(open(cache_path, encoding='utf-8')))
    if clave in _cache_geo:
        lat, lon = _cache_geo[clave]
        return ciudad, pais, lat, lon
    if online:
        q = urllib.parse.urlencode({'city': ciudad, 'country': pais, 'format': 'json', 'limit': 1})
        req = urllib.request.Request('https://nominatim.openstreetmap.org/search?' + q,
                                     headers={'User-Agent': 'ETL-Repositorio-Erasmus-UGR/1.0 (practica universitaria)'})
        try:
            time.sleep(1.1)  # normas de uso de Nominatim: máximo 1 petición por segundo
            res = json.load(urllib.request.urlopen(req, timeout=20))
            if res:
                lat, lon = float(res[0]['lat']), float(res[0]['lon'])
                _cache_geo[clave] = [lat, lon]
                if cache_path:
                    json.dump(_cache_geo, open(cache_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                return ciudad, pais, lat, lon
        except Exception as e:  # noqa: BLE001
            aviso.add(f'geolocalización online fallida para {ciudad}: {e}')
    aviso.add(f'sin coordenadas para «{ciudad}» (añádelas a mano o usa --geocodificar)')
    return ciudad, pais, None, None


# ---------------------------------------------------------------- documentos
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
TXT = '{urn:oasis:names:tc:opendocument:xmlns:text:1.0}'


def texto_docx(ruta):
    with zipfile.ZipFile(ruta) as z:
        raiz = ET.fromstring(z.read('word/document.xml'))
    return [''.join(t.text or '' for t in p.iter(W + 't')) for p in raiz.iter(W + 'p')]


def texto_odt(ruta):
    with zipfile.ZipFile(ruta) as z:
        raiz = ET.fromstring(z.read('content.xml'))
    out = []
    for el in raiz.iter():
        if el.tag in (TXT + 'p', TXT + 'h'):
            out.append(''.join(el.itertext()))
    return out


def texto_pdf(ruta):
    """Párrafos de un PDF. Usa los bloques de pdftotext -bbox-layout (un bloque = un párrafo);
    si falla, recurre a la extracción simple separando por líneas en blanco."""
    try:
        res = subprocess.run(['pdftotext', '-bbox-layout', '-enc', 'UTF-8', ruta, '-'],
                             capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        raise RuntimeError('falta pdftotext (sudo apt install poppler-utils)')
    try:
        xhtml = re.sub(r'<!DOCTYPE[^>]*>', '', res.stdout)
        ns = '{http://www.w3.org/1999/xhtml}'
        bloques = []
        for b in ET.fromstring(xhtml).iter(ns + 'block'):
            palabras = list(b.iter(ns + 'word'))
            if palabras:
                bloques.append(' '.join(w.text or '' for w in palabras))
        if bloques:
            return bloques
    except ET.ParseError:
        pass
    res = subprocess.run(['pdftotext', '-enc', 'UTF-8', ruta, '-'], capture_output=True, text=True, timeout=60)
    return [re.sub(r'\s*\n\s*', ' ', b).strip() for b in re.split(r'\n\s*\n', res.stdout)]


def extraer_texto(ruta):
    ext = os.path.splitext(ruta)[1].lower()
    if ext == '.docx':
        pars = texto_docx(ruta)
    elif ext == '.odt':
        pars = texto_odt(ruta)
    elif ext == '.pdf':
        pars = texto_pdf(ruta)
    elif ext == '.txt':
        pars = re.split(r'\n\s*\n', open(ruta, encoding='utf-8', errors='replace').read())
    else:  # .doc / .rtf: se pasa antes a PDF y se lee de ahí
        with tempfile.TemporaryDirectory() as tmp:
            pdf = a_pdf(ruta, tmp)
            pars = texto_pdf(pdf)
    return [re.sub(r'\s+', ' ', p).strip() for p in pars if p and p.strip()]


def soffice():
    for exe in ('soffice', 'libreoffice'):
        if shutil.which(exe):
            return exe
    raise RuntimeError('falta LibreOffice para convertir a PDF (sudo apt install libreoffice-writer)')


def a_pdf(ruta, destino):
    """Convierte un documento a PDF con LibreOffice en modo servidor."""
    perfil = tempfile.mkdtemp(prefix='lo-etl-')
    try:
        subprocess.run([soffice(), f'-env:UserInstallation=file://{perfil}', '--headless', '--convert-to', 'pdf',
                        '--outdir', destino, ruta], capture_output=True, timeout=180, check=True)
    finally:
        shutil.rmtree(perfil, ignore_errors=True)
    pdf = os.path.join(destino, os.path.splitext(os.path.basename(ruta))[0] + '.pdf')
    if not os.path.exists(pdf):
        raise RuntimeError(f'LibreOffice no ha generado el PDF de {os.path.basename(ruta)}')
    return pdf


def pdf_anonimizado(meta, parrafos, destino, nombre_fichero):
    """PDF limpio generado desde el texto ya anonimizado (cuando el original contenía datos personales)."""
    cuerpo = ''.join(f'<p>{html.escape(p)}</p>\n' for p in parrafos)
    doc = f'''<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><title>{html.escape(meta["titulo"])}</title>
<style>body{{font-family:"DejaVu Sans",sans-serif;font-size:11pt;line-height:1.5}} h1{{font-size:18pt;color:#12307a}}
.meta{{color:#555;font-size:9.5pt;border-bottom:2px solid #ffcc1f;padding-bottom:6pt;margin-bottom:12pt}}</style></head>
<body><h1>{html.escape(meta["titulo"])}</h1>
<p class="meta">{html.escape(meta["autor"])} · {html.escape(meta["destino"])} · {html.escape(meta["universidad"])} · {html.escape(meta["curso"])}</p>
{cuerpo}</body></html>'''
    tmp = tempfile.mkdtemp(prefix='etl-html-')
    try:
        fuente = os.path.join(tmp, os.path.splitext(nombre_fichero)[0] + '.html')
        open(fuente, 'w', encoding='utf-8').write(doc)
        perfil = tempfile.mkdtemp(prefix='lo-etl-')
        try:
            subprocess.run([soffice(), f'-env:UserInstallation=file://{perfil}', '--headless', '--convert-to',
                            'pdf:writer_web_pdf_Export', '--outdir', destino, fuente],
                           capture_output=True, timeout=180, check=True)
        finally:
            shutil.rmtree(perfil, ignore_errors=True)
        pdf = os.path.join(destino, os.path.splitext(nombre_fichero)[0] + '.pdf')
        if not os.path.exists(pdf):
            raise RuntimeError('LibreOffice no ha generado el PDF anonimizado')
        return pdf
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def limpiar_foto(origen, destino, aviso):
    """Quita EXIF (cámara, fecha, GPS...), corrige la orientación y limita el tamaño."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        shutil.copy2(origen, destino)
        aviso.add('Pillow no instalado: foto copiada SIN limpiar los metadatos EXIF (sudo apt install python3-pil)')
        return destino
    try:
        with Image.open(origen) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode not in ('RGB', 'L'):
                im = im.convert('RGB')
            im.thumbnail((2000, 2000))
            destino = os.path.splitext(destino)[0] + '.jpg'
            im.save(destino, 'JPEG', quality=85, optimize=True)  # sin exif=... → sin metadatos
        return destino
    except Exception as e:  # noqa: BLE001
        aviso.add(f'no se pudo procesar la foto {os.path.basename(origen)}: {e}')
        return None


def nombre_seguro(s):
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode()
    return re.sub(r'[^A-Za-z0-9._-]+', '_', s).strip('_')[:80] or 'fichero'


# =============================================================================
#  EXTRACCIÓN
# =============================================================================
def localizar_publicas(origen):
    origen = os.path.expanduser(origen)
    if not os.path.isdir(origen):
        raise SystemExit(f'No existe la carpeta {origen}')
    for nombre in os.listdir(origen):
        if norm(nombre) in ('publicas', 'publica', 'public'):
            ignoradas = [n for n in os.listdir(origen) if norm(n) in ('nuevas', 'nueva', 'new', 'pendientes')]
            for n in ignoradas:
                print(f'  Se ignora la carpeta «{n}» (pendiente de revisión por la coordinación)')
            return os.path.join(origen, nombre)
    return origen


def extraer(publicas):
    encuestas = [os.path.join(publicas, f) for f in os.listdir(publicas)
                 if f.lower().endswith('.csv') and os.path.isfile(os.path.join(publicas, f))]
    filas = []
    for e in encuestas:
        filas += leer_csv(e)
    carpetas = sorted(d for d in os.listdir(publicas) if os.path.isdir(os.path.join(publicas, d)))
    usadas = set()
    registros = []
    for carpeta in carpetas:
        fila = None
        for i, f in enumerate(filas):
            c = campo(f, 'carpeta')
            if c and norm(c) == norm(carpeta):
                fila = f
                usadas.add(i)
                break
        if fila is None:  # por nombre del estudiante
            for i, f in enumerate(filas):
                n = campo(f, 'nombre')
                if n and i not in usadas and all(p in norm(carpeta) for p in norm(n).split()[:2]):
                    fila = f
                    usadas.add(i)
                    break
        registros.append({'carpeta': carpeta, 'ruta': os.path.join(publicas, carpeta), 'encuesta': fila or {}})
    for i, f in enumerate(filas):  # encuestas sin carpeta: se importan como «Encuesta de satisfacción»
        if i not in usadas:
            registros.append({'carpeta': None, 'ruta': None, 'encuesta': f})
    return registros, len(filas)


# =============================================================================
#  TRANSFORMACIÓN
# =============================================================================
def transformar(reg, trabajo, args):
    aviso = Aviso()
    enc = reg['encuesta']
    ficheros = []
    if reg['ruta']:
        for f in sorted(os.listdir(reg['ruta'])):
            p = os.path.join(reg['ruta'], f)
            if os.path.isfile(p) and not f.startswith('.') and not f.startswith('~$'):
                ficheros.append(p)
    docs = [f for f in ficheros if os.path.splitext(f)[1].lower() in DOC_EXT]
    fotos = [f for f in ficheros if os.path.splitext(f)[1].lower() in IMG_EXT]
    videos = [f for f in ficheros if os.path.splitext(f)[1].lower() in VID_EXT]
    testimonio = None
    if docs:
        testimonio = sorted(docs, key=lambda d: ('testimonio' not in norm(os.path.basename(d)), -os.path.getsize(d)))[0]

    # --- Nombre (lo único personal que se publica)
    nombre = campo(enc, 'nombre y apellidos', 'nombre')
    if not nombre and reg['carpeta']:
        nombre = reg['carpeta'].split(' - ')[0]
    autor = formato_nombre(nombre)

    # --- Destino
    ciudad = campo(enc, 'ciudad')
    pais = campo(enc, 'pais', 'país')
    if not ciudad and reg['carpeta'] and ' - ' in reg['carpeta']:
        ciudad = reg['carpeta'].rsplit(' - ', 1)[1]
    ciudad_es, pais_tabla, lat, lon = geolocalizar(ciudad, pais, args.geocodificar, args.cache_geo, aviso)
    pais_es = PAISES.get(norm(pais), pais.strip()) if pais else pais_tabla
    if pais and norm(pais) not in PAISES:
        aviso.add(f'país no reconocido: «{pais}»')
    if pais_tabla and pais_es and norm(pais_tabla) != norm(pais_es):
        aviso.add(f'la ciudad {ciudad_es} está en {pais_tabla}, no en {pais_es}: se usa {pais_tabla}')
        pais_es = pais_tabla
    if not ciudad_es or not pais_es:
        return None, aviso + ['FALTA el destino (ciudad y país): no se puede importar']

    curso = normalizar_curso(campo(enc, 'curso'), aviso)
    titulacion = campo(enc, 'titulacion', 'titulación', 'grado')
    universidad = campo(enc, 'universidad')

    # --- Testimonio
    parrafos = []
    if testimonio:
        try:
            parrafos = extraer_texto(testimonio)
        except Exception as e:  # noqa: BLE001
            aviso.add(f'no se pudo leer {os.path.basename(testimonio)}: {e}')
    titulo = ''
    if parrafos and len(parrafos[0]) <= 140 and not parrafos[0].endswith('.'):
        titulo, parrafos = parrafos[0], parrafos[1:]
    texto_limpio, n_datos = [], 0
    for p in parrafos:
        p2, n = anonimizar(p)
        n_datos += n
        texto_limpio.append(p2)
    if n_datos:
        aviso.add(f'anonimizado: {n_datos} dato(s) personal(es) eliminados del testimonio')
    consejos, n2 = anonimizar(campo(enc, 'consejo'))
    if not titulo:
        tipo = 'Mi Erasmus en' if testimonio else 'Encuesta de satisfacción:'
        titulo = f'{tipo} {ciudad_es}' + (f' ({curso})' if curso else '')

    tipos = []
    if testimonio:
        tipos.append('Testimonio')
    if enc:
        tipos.append('Encuesta de satisfacción')
    if fotos:
        tipos.append('Fotografía')
    if videos:
        tipos.append('Vídeo')

    md = {
        'dc': [
            ('title', None, titulo),
            ('contributor', 'author', autor),
            ('coverage', 'spatial', f'{ciudad_es}, {pais_es}'),
            ('coverage', 'temporal', curso),
            ('date', 'issued', curso[-4:] if curso else str(datetime.now().year)),
            ('description', 'abstract', '\n\n'.join(texto_limpio)),
            ('description', None, consejos),
            ('subject', 'classification', campo(enc, 'area de estudios') or area_isced(titulacion)),
            ('language', 'iso', 'es'),
            ('rights', None, 'Acceso restringido a estudiantes y personal del centro. '
                             'Publicado con el consentimiento del estudiante.'),
        ] + [('type', None, t) for t in tipos]
          + [('subject', None, t) for t in normalizar_temas(campo(enc, 'temas'), aviso)],
        'dcterms': [('spatial', None, f'POINT({lon} {lat})')] if lat is not None else [],
        'erasmus': [
            ('universidad', None, universidad),
            ('codigo', None, campo(enc, 'codigo erasmus', 'código')),
            ('titulacion', None, titulacion),
            ('duracion', None, normalizar_duracion(campo(enc, 'duracion', 'duración'))),
            ('valoracion', None, nota(campo(enc, 'valoracion global', 'global'), VALORACION, 'valoración global', aviso)),
            ('valoracion', 'calidadvida', nota(campo(enc, 'calidad de vida'), VALORACION, 'calidad de vida', aviso)),
            ('valoracion', 'ambiente', nota(campo(enc, 'ambiente'), VALORACION, 'ambiente', aviso)),
            ('valoracion', 'coste', nota(campo(enc, 'coste de vida'), COSTE, 'coste de vida', aviso)),
            ('valoracion', 'dificultad', nota(campo(enc, 'exigencia', 'dificultad'), DIFICULTAD, 'dificultad', aviso)),
            ('recomendaria', None, normalizar_si_no(campo(enc, 'recomendar'))),
            ('costemensual', None, re.sub(r'\D', '', campo(enc, 'gasto'))[:5]),
        ] + [('idioma', None, i) for i in normalizar_idiomas(campo(enc, 'idioma'), aviso)],
    }
    for schema in md:
        md[schema] = [(e, q, v) for e, q, v in md[schema] if v]

    # --- Ficheros: fotos primero (la primera da la miniatura), luego testimonio y vídeos
    carpeta_trabajo = os.path.join(trabajo, nombre_seguro(reg['carpeta'] or f'encuesta_{ciudad_es}_{curso}'))
    os.makedirs(carpeta_trabajo, exist_ok=True)
    contenidos = []
    for i, f in enumerate(fotos, 1):
        destino = os.path.join(carpeta_trabajo, f'foto_{i:02d}_{nombre_seguro(ciudad_es)}.jpg')
        limpia = limpiar_foto(f, destino, aviso)
        if limpia:
            contenidos.append((limpia, f'Fotografía {i} de la estancia en {ciudad_es}', i == 1))
    if testimonio:
        nombre_pdf = f'Testimonio_{nombre_seguro(ciudad_es)}_{nombre_seguro(autor.split(",")[0])}.pdf'
        meta_pdf = {'titulo': titulo, 'autor': autor, 'destino': f'{ciudad_es}, {pais_es}',
                    'universidad': universidad, 'curso': curso}
        try:
            if n_datos:
                pdf = pdf_anonimizado(meta_pdf, texto_limpio, carpeta_trabajo, nombre_pdf)
            elif testimonio.lower().endswith('.pdf'):
                pdf = os.path.join(carpeta_trabajo, nombre_pdf)
                shutil.copy2(testimonio, pdf)
            else:
                pdf_tmp = a_pdf(testimonio, carpeta_trabajo)
                pdf = os.path.join(carpeta_trabajo, nombre_pdf)
                os.replace(pdf_tmp, pdf)
            contenidos.append((pdf, 'Testimonio completo (PDF)', not fotos))
        except Exception as e:  # noqa: BLE001
            aviso.add(f'no se pudo generar el PDF del testimonio: {e}')
    for f in videos:
        destino = os.path.join(carpeta_trabajo, nombre_seguro(os.path.basename(f)))
        shutil.copy2(f, destino)
        contenidos.append((destino, f'Vídeo de la estancia en {ciudad_es}', False))
    for d in docs:
        if d != testimonio:
            aviso.add(f'documento adicional no importado: {os.path.basename(d)}')

    return {
        'clave': norm(reg['carpeta'] or f'encuesta|{nombre}|{ciudad}|{curso}'),
        'carpeta': reg['carpeta'] or '(solo encuesta)',
        'titulo': titulo, 'autor': autor, 'pais': pais_es, 'destino': f'{ciudad_es}, {pais_es}',
        'metadatos': md, 'ficheros': contenidos,
    }, aviso


# =============================================================================
#  CARGA
# =============================================================================
def escribir_saf(exp, dir_item, handle_coleccion):
    os.makedirs(dir_item, exist_ok=True)
    for schema, valores in exp['metadatos'].items():
        raiz = ET.Element('dublin_core', {'schema': schema})
        for elemento, calificador, valor in valores:
            attrs = {'element': elemento, 'qualifier': calificador or 'none'}
            if schema == 'dc' and elemento in ('title', 'description'):
                attrs['language'] = 'es'
            ET.SubElement(raiz, 'dcvalue', attrs).text = valor
        nombre = 'dublin_core.xml' if schema == 'dc' else f'metadata_{schema}.xml'
        ET.ElementTree(raiz).write(os.path.join(dir_item, nombre), encoding='utf-8', xml_declaration=True)
    with open(os.path.join(dir_item, 'contents'), 'w', encoding='utf-8') as f:
        for ruta, descripcion, primario in exp['ficheros']:
            nombre = os.path.basename(ruta)
            shutil.copy2(ruta, os.path.join(dir_item, nombre))
            linea = f'{nombre}\tbundle:ORIGINAL\tdescription:{descripcion}'
            if primario:
                linea += '\tprimary:true'
            f.write(linea + '\n')
    if handle_coleccion:
        with open(os.path.join(dir_item, 'collections'), 'w', encoding='utf-8') as f:
            f.write(handle_coleccion + '\n')


def dspace_cmd(args, *params):
    exe = os.path.join(args.dspace, 'bin', 'dspace')
    print('  $ dspace ' + ' '.join(params))
    return subprocess.run([exe, *params], check=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--origen', required=True, help='carpeta descargada del Drive (o directamente «Públicas»)')
    ap.add_argument('--admin', help='correo del administrador de DSpace (no hace falta con --solo-preparar)')
    ap.add_argument('--servidor', default='http://localhost:8080/server')
    ap.add_argument('--dspace', default='/dspace', help='carpeta de instalación de DSpace')
    ap.add_argument('--salida', default=os.path.expanduser('~/erasmus-etl'), help='carpeta de trabajo del ETL')
    ap.add_argument('--solo-preparar', action='store_true', help='prueba en seco: prepara los paquetes sin tocar DSpace')
    ap.add_argument('--geocodificar', action='store_true', help='buscar en OpenStreetMap las ciudades que no estén en la tabla')
    ap.add_argument('--sin-revision', action='store_true', help='colecciones nuevas sin paso de revisión')
    ap.add_argument('--reimportar', action='store_true', help='volver a importar experiencias ya cargadas')
    ap.add_argument('-v', '--verbose', action='store_true')
    args = ap.parse_args()

    os.makedirs(args.salida, exist_ok=True)
    args.cache_geo = os.path.join(args.salida, 'cache_geocodificacion.json')
    estado_path = os.path.join(args.salida, 'estado_etl.json')
    estado = json.load(open(estado_path, encoding='utf-8')) if os.path.exists(estado_path) else {}
    marca = datetime.now().strftime('%Y%m%d-%H%M%S')
    trabajo = os.path.join(args.salida, 'trabajo-' + marca)
    saf_dir = os.path.join(args.salida, 'saf-' + marca)

    print('== EXTRACCIÓN')
    publicas = localizar_publicas(args.origen)
    registros, n_encuestas = extraer(publicas)
    print(f'  {len([r for r in registros if r["carpeta"]])} carpetas y {n_encuestas} respuestas de encuesta en «{publicas}»')

    print('\n== TRANSFORMACIÓN')
    experiencias, informe = [], []
    for reg in registros:
        exp, aviso = transformar(reg, trabajo, args)
        etiqueta = reg['carpeta'] or '(encuesta sin carpeta)'
        if exp is None:
            print(f'  ✗ {etiqueta}: ' + '; '.join(aviso))
            informe.append({'carpeta': etiqueta, 'estado': 'ERROR', 'avisos': ' | '.join(aviso)})
            continue
        if exp['clave'] in estado and not args.reimportar:
            print(f'  = {etiqueta}: ya importada ({estado[exp["clave"]]}), se omite')
            continue
        n_fotos = sum(1 for f in exp['ficheros'] if f[0].endswith('.jpg'))
        print(f'  ✓ {etiqueta} → {exp["destino"]} · {n_fotos} foto(s) · {len(exp["ficheros"]) - n_fotos} otro(s)'
              + (f'\n      avisos: ' + '; '.join(aviso) if aviso else ''))
        exp['avisos'] = aviso
        experiencias.append(exp)

    if not experiencias:
        print('\nNo hay experiencias nuevas que importar.')
        return

    handles = {}
    api = None
    if not args.solo_preparar:
        if not args.admin:
            raise SystemExit('Falta --admin (o usa --solo-preparar para una prueba en seco)')
        from configurar_acceso import (COMUNIDAD_DESC, GRUPO_LECTORES, GRUPO_LECTORES_DESC,
                                       preparar_grupos, proteger_coleccion)
        from dspace_rest import DSpaceREST
        password = os.environ.get('DSPACE_ADMIN_PASSWORD') or getpass.getpass(f'Contraseña de {args.admin}: ')
        api = DSpaceREST(args.servidor, verbose=args.verbose)
        api.login(args.admin, password)
        print(f'\n== CARGA (sesión iniciada como {args.admin})')
        lectores_id, revisores_id = preparar_grupos(api)
        comunidad, nueva = api.ensure_community(COMUNIDAD, COMUNIDAD_DESC)
        if nueva:
            api.restrict(comunidad['id'], lectores_id, ['READ'])
            print(f'  Creada la comunidad «{COMUNIDAD}» (acceso solo para «{GRUPO_LECTORES}»)')
        for pais in sorted({e['pais'] for e in experiencias}):
            col, nueva = api.ensure_collection(comunidad['id'], pais, f'Experiencias Erasmus en {pais}.')
            if nueva:
                print(f'  Creada la colección «{pais}»')
                proteger_coleccion(api, col, lectores_id, revisores_id, revision=not args.sin_revision)
            handles[pais] = col['handle']
    else:
        print('\n== CARGA (prueba en seco: no se contacta con DSpace)')

    for i, exp in enumerate(experiencias, 1):
        escribir_saf(exp, os.path.join(saf_dir, f'item_{i:03d}'), handles.get(exp['pais']))
    print(f'  Paquetes SAF en {saf_dir}')

    importado = False
    if not args.solo_preparar:
        mapfile = os.path.join(args.salida, f'mapfile-{marca}')
        r = dspace_cmd(args, 'import', '--add', f'--eperson={args.admin}', f'--source={saf_dir}', f'--mapfile={mapfile}')
        importado = r.returncode == 0 and os.path.exists(mapfile)
        if importado:
            mapa = dict(l.strip().split(' ', 1) for l in open(mapfile, encoding='utf-8') if ' ' in l)
            for i, exp in enumerate(experiencias, 1):
                h = mapa.get(f'item_{i:03d}')
                if h:
                    estado[exp['clave']] = h
                    exp['handle'] = h
            json.dump(estado, open(estado_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            print('\n  Generando miniaturas de fotos y PDF...')
            dspace_cmd(args, 'filter-media', '-i', comunidad['handle'])
        else:
            print('\n  ✗ La importación ha fallado: revisa los mensajes de arriba. No se ha marcado nada como importado.')

    ruta_informe = os.path.join(args.salida, f'informe-{marca}.csv')
    with open(ruta_informe, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=['carpeta', 'titulo', 'autor', 'destino', 'ficheros', 'handle', 'estado', 'avisos'])
        w.writeheader()
        for fila in informe:
            w.writerow(fila)
        for exp in experiencias:
            w.writerow({'carpeta': exp['carpeta'], 'titulo': exp['titulo'], 'autor': exp['autor'],
                        'destino': exp['destino'], 'ficheros': len(exp['ficheros']), 'handle': exp.get('handle', ''),
                        'estado': 'importada' if exp.get('handle') else ('preparada' if args.solo_preparar else 'pendiente'),
                        'avisos': ' | '.join(exp['avisos'])})
    shutil.rmtree(trabajo, ignore_errors=True)
    print(f'\nInforme: {ruta_informe}')
    if importado:
        print(f'Importadas {sum(1 for e in experiencias if e.get("handle"))} experiencias.')


if __name__ == '__main__':
    main()
