#!/usr/bin/env python3
"""
ETL del Repositorio de Experiencias Erasmus (UGR)
=================================================

Lleva las experiencias de la carpeta compartida (Drive) a DSpace sin trabajo manual.

ORIGEN (lo que se descarga del Drive)
  Outgoing/
  ├── Públicas/                     ← solo se importa esta carpeta
  │   ├── Encuesta de satisfacción.csv   (opcional: respuestas del formulario en CSV)
  │   ├── Braga - Hamza .../             «Destino - Nombre» (también vale «Nombre - Destino»)
  │   │   ├── ERASMUS.docx | .odt | .rtf | .doc | .pdf | .txt   (uno o varios)
  │   │   └── *.jpg / *.png / *.mp4 ...  (también dentro de subcarpetas)
  │   ├── Polonia - Hallar/              si el destino es solo el país, la ciudad se busca en el texto
  │   └── ...
  └── Nuevas/                       ← se ignora (pendiente de revisión)

EXTRACCIÓN
  - Recorre cada carpeta de experiencia (con sus subcarpetas) y descarta fotos duplicadas.
  - Lee la encuesta si existe (cabeceras flexibles) y la cruza con cada carpeta.
  - Extrae el texto de todos los documentos (docx, odt, rtf, doc, pdf o txt). El testimonio es
    el documento con más texto; los demás se publican como documentos complementarios.
  - Si un documento es tipo formulario («Universidad: ...», «Curso: ...»), aprovecha esos datos.

TRANSFORMACIÓN
  - Anonimiza: solo se publica el nombre del estudiante. Se descartan el correo y la marca
    temporal de la encuesta; del texto se borran correos, teléfonos, DNI/NIE, cuentas bancarias,
    perfiles de redes y las líneas de formulario con datos personales (dirección, nacimiento...);
    de las fotos y vídeos se eliminan los metadatos (incluida la ubicación GPS).
  - Completa lo que falte sin encuesta: curso (del texto o de la fecha de las fotos), universidad
    e idioma de las clases (del texto) y temas del tesauro (palabras clave del testimonio).
    Todo lo deducido se indica en el informe para poder revisarlo.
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
  python3 etl_erasmus.py --origen "~/Downloads/Públicas" --admin TU_EMAIL_ADMIN
  python3 etl_erasmus.py --origen "..." --solo-preparar      (prueba en seco: no toca DSpace)
  python3 etl_erasmus.py --deshacer --admin TU_EMAIL_ADMIN   (borra lo importado por el ETL)
"""
import argparse
import csv
import getpass
import hashlib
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
VID_EXT = {'.mp4', '.webm', '.mov', '.m4v', '.avi', '.3gp', '.mkv', '.wmv', '.mpg', '.mpeg', '.flv'}
VID_WEB = {'.mp4', '.webm', '.m4v'}          # se reproducen en el navegador tal cual
IGNORAR = {'desktop.ini', 'thumbs.db', '.ds_store'}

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

# Centro aproximado de cada país: se usa cuando no se sabe la ciudad (el informe lo avisa)
PAIS_COORDS = {
    'Italia': (42.8, 12.6), 'Portugal': (39.6, -8.0), 'Alemania': (51.1, 10.4), 'Chequia': (49.8, 15.5),
    'Francia': (46.6, 2.4), 'Polonia': (52.1, 19.4), 'Bélgica': (50.6, 4.6), 'Austria': (47.6, 14.1),
    'Países Bajos': (52.2, 5.5), 'Dinamarca': (55.9, 10.0), 'Suecia': (62.0, 15.0), 'Finlandia': (64.0, 26.0),
    'Noruega': (61.5, 9.0), 'Irlanda': (53.2, -8.0), 'Hungría': (47.1, 19.4), 'Eslovaquia': (48.7, 19.5),
    'Eslovenia': (46.1, 14.8), 'Croacia': (45.1, 15.2), 'Grecia': (39.1, 22.0), 'Estonia': (58.6, 25.0),
    'Letonia': (56.9, 24.6), 'Lituania': (55.3, 23.9), 'Rumanía': (45.9, 24.9), 'Bulgaria': (42.7, 25.3),
    'Turquía': (39.0, 35.2), 'Malta': (35.9, 14.4), 'Islandia': (64.9, -18.6), 'Luxemburgo': (49.8, 6.1),
    'Suiza': (46.8, 8.2), 'Chipre': (35.1, 33.2), 'Reino Unido': (54.0, -2.5),
}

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


# Palabras clave del testimonio → tema del tesauro (solo cuando la encuesta no trae temas)
TEMAS_CLAVE = [
    ('Asignaturas y convalidaciones', r'convalid|asignatura'),
    ('Profesorado y docencia', r'profesor'),
    ('Exámenes y evaluación', r'examen|evaluacion continua'),
    ('Instalaciones y biblioteca', r'biblioteca|laboratorio|instalaciones'),
    ('Prácticas en empresa', r'practicas en (una |la )?empresa'),
    ('Residencia universitaria', r'residencia'),
    ('Piso compartido', r'piso compartido|compart\w+ (un |el )?piso|companer[oa]s de piso'),
    ('Búsqueda de alojamiento', r'(buscar|busque|encontrar|encontre|busqueda de) (un |una )?(piso|alojamiento|habitacion|casa)'),
    ('Coste de vida', r'\bcaro\b|\bcara\b|\bbarat[oa]\b|precios?\b|coste de vida|al mes\b'),
    ('Transporte', r'autobus|tranvia|\bmetro\b|bicicleta|transporte'),
    ('Comida y gastronomía', r'comida|gastronom|cocina|restaurante'),
    ('Clima', r'\bclima|lluvi|llueve|\bfrio\b|nieve|\bcalor\b'),
    ('Seguridad', r'seguridad|\bsegura\b|insegur'),
    ('Viajes y excursiones', r'\bviaj|excursion'),
    ('Vida nocturna', r'fiesta|vida nocturna|discoteca|\bbares\b'),
    ('Cultura y museos', r'museo|cultura'),
    ('Deporte', r'deporte|gimnasio|futbol|baloncesto'),
    ('Naturaleza', r'naturaleza|montana|\blagos?\b|playa|senderismo'),
    ('ESN y asociaciones de estudiantes', r'\besn\b|erasmus student network|asociacion de estudiantes'),
    ('Aprendizaje del idioma local', r'(aprend\w*|curso de|clases de) (el |un poco de )?(idioma|polaco|portugues|italiano|aleman|frances|bulgaro|checo|neerlandes|holandes|sueco|danes|finlandes|griego|turco|hungaro|rumano|croata)'),
    ('Compañeros internacionales', r'internacional|de todo el mundo|otros paises|muchos paises'),
    ('Relación con estudiantes locales', r'estudiantes locales|gente local|gente de alli'),
    ('Beca y financiación', r'\bbeca|financiacion'),
    ('Acuerdo de aprendizaje (Learning Agreement)', r'learning agreement|acuerdo de aprendizaje'),
    ('Seguro médico', r'seguro medico|tarjeta sanitaria'),
    ('Documentación y empadronamiento', r'empadron|papeleo|tramites'),
]

# Claves de formulario con datos personales: esas líneas no se publican
CLAVES_SENSIBLES = ('dni', 'nie', 'pasaporte', 'correo', 'email', 'e mail', 'telefono', 'movil', 'direccion',
                    'domicilio', 'nacimiento', 'iban', 'cuenta bancaria', 'firma', 'nif', 'codigo postal')

# Palabras de un título genérico («EXPERIENCIA ERASMUS», «Experiencia Hallar (Polonia)»...)
TITULO_GENERICO = {'experiencia', 'experiencias', 'erasmus', 'testimonio', 'mi', 'de', 'del', 'la', 'el', 'en',
                   'outgoing', 'outcoming', 'informe', 'estancia', 'relato', 'y', 'plus', 'curso', 'final', 'resumen'}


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


IBAN_RE = re.compile(r'\b[A-Z]{2}\d{2}(?:[\s-]?[\dA-Z]{4}){3,7}\b')
DNI_RE = re.compile(r'\b(?:\d{8}|[XYZ]\d{7})[\s-]?[A-Z]\b')
EMAIL_RE = re.compile(r'[\w.+-]+@[\w-]+(\.[\w-]+)+')
TEL_RE = re.compile(r'(?<![\w])(?:\+\d{2}[\s.-]?)?(?:\d[\s.-]?){8}\d(?!\d)')
URL_PERSONAL_RE = re.compile(r'(?:instagram|facebook|tiktok|twitter|x)\.com/[\w.]+|@[\w.]{3,}', re.I)


def anonimizar(texto):
    n = 0
    for rx, sust in ((IBAN_RE, '[cuenta eliminada]'), (DNI_RE, '[documento eliminado]'),
                     (EMAIL_RE, '[correo eliminado]'), (TEL_RE, '[teléfono eliminado]'),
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
    """«4», «4 · Muy buena», «4/5», «8/10» u «8» (sobre 10) → etiqueta de 1 a 5."""
    m = re.search(r'(\d+(?:[.,]\d+)?)\s*(?:/\s*(10|5))?', valor or '')
    if not m:
        if valor:
            aviso.add(f'{nombre} no válida: «{valor}»')
        return ''
    x = float(m.group(1).replace(',', '.'))
    escala = int(m.group(2) or (10 if x > 5 else 5))
    n = round(x / 2) if escala == 10 else round(x)
    return tabla[min(5, max(1, n))]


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


# ---------------------------------------------------------------- análisis de carpetas y textos
def ficheros_de(ruta):
    """Todos los ficheros de la carpeta de una experiencia, también en subcarpetas."""
    out = []
    for raiz, dirs, fs in os.walk(ruta):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and not d.startswith('__MACOSX'))
        for f in sorted(fs):
            if f.startswith('.') or f.startswith('~$') or f.lower() in IGNORAR:
                continue
            out.append(os.path.join(raiz, f))
    return out


def huella(ruta):
    h = hashlib.md5()
    with open(ruta, 'rb') as f:
        for bloque in iter(lambda: f.read(1 << 20), b''):
            h.update(bloque)
    return h.hexdigest()


def tipo_lugar(texto):
    """'ciudad', 'pais' o None. Acepta «Braga (Portugal)»."""
    k = norm(re.sub(r'\(.*?\)', '', texto or ''))
    if k in CIUDADES:
        return 'ciudad'
    if k in PAISES:
        return 'pais'
    return None


def partes_carpeta(carpeta, aviso):
    """«Braga - Hamza Harrouch» / «García López, Ana - Bolonia» / «Polonia - Hallar» → (destino, nombre)."""
    partes = [p.strip() for p in re.split(r'\s+[-–—]\s+', carpeta) if p.strip()]
    if len(partes) == 1:
        partes = [p.strip() for p in re.split(r'\s*[-–—_]\s*', carpeta) if p.strip()]
    lugar = next((p for p in partes if tipo_lugar(p)), None)
    if lugar is None:
        lugar = partes[0] if len(partes) > 1 else ''
        if lugar:
            aviso.add(f'destino «{lugar}» tomado del nombre de la carpeta (no está en la tabla de ciudades)')
    nombre = ' '.join(p for p in partes if p is not lugar)
    return lugar, nombre


PAR_RE = re.compile(r'^\s*([A-Za-zÁÉÍÓÚÜÑáéíóúüñ][^:]{1,48}?)\s*:\s*(.+)$')


def analizar_doc(ruta, aviso):
    """Texto de un documento, sus pares «Clave: valor» (si es tipo formulario) y sus líneas con datos personales."""
    try:
        parrafos = extraer_texto(ruta)
    except Exception as e:  # noqa: BLE001
        aviso.add(f'no se pudo leer {os.path.basename(ruta)}: {e}')
        parrafos = []
    pares, sensibles = [], set()
    for i, p in enumerate(parrafos):
        m = PAR_RE.match(p)
        # Solo etiquetas cortas tipo formulario («Universidad de destino: ...»), no frases con dos puntos
        if not m or len(m.group(2)) > 200 or len(m.group(1).split()) > 5:
            continue
        clave = norm(m.group(1))
        if any(re.search(r'\b' + s + r'\b', clave) for s in CLAVES_SENSIBLES):
            sensibles.add(i)
        else:
            pares.append([i, m.group(1).strip(), m.group(2).strip()])
    return {'ruta': ruta, 'parrafos': parrafos, 'pares': pares, 'sensibles': sensibles,
            'palabras': sum(len(p.split()) for p in parrafos)}


class Datos:
    """Dato de la encuesta y, si no está, de los documentos tipo formulario."""

    def __init__(self, encuesta, docs):
        self.enc = encuesta
        self.docs = docs
        self.usados = set()  # (ruta, índice de párrafo) ya convertidos en metadatos

    def get(self, *claves, exacta=False):
        v = campo(self.enc, *claves)
        if v:
            return v
        for clave in claves:
            for d in self.docs:
                for i, k, valor in d['pares']:
                    nk = norm(k)
                    if (nk == norm(clave)) if exacta else (norm(clave) in nk):
                        self.usados.add((d['ruta'], i))
                        return valor
        return ''


def ciudad_en_texto(texto, pais):
    """Ciudad (de la tabla) más mencionada en el texto, del país indicado si se conoce."""
    t = ' ' + norm(texto) + ' '
    cuenta = {}
    for k, (nombre, p, _lat, _lon) in CIUDADES.items():
        if pais and norm(p) != norm(pais):
            continue
        n = len(re.findall(r'(?<![a-z])' + re.escape(k) + r'(?![a-z])', t))
        if n:
            cuenta[nombre] = cuenta.get(nombre, 0) + n
    return max(cuenta, key=cuenta.get) if cuenta else None


CURSO_TXT_RE = re.compile(r'(?<!\d)(20[0-3]\d)\s*[/\-–]\s*(20[0-3]\d|[0-3]\d)(?!\d)')
FECHA_NOMBRE_RE = re.compile(r'(?<!\d)(20[0-3]\d)[-_]?(0[1-9]|1[0-2])[-_]?([0-2]\d|3[01])(?!\d)')


def curso_en_texto(texto):
    for m in CURSO_TXT_RE.finditer(texto or ''):
        a, b = int(m.group(1)), int(m.group(2))
        b += 2000 if b < 100 else 0
        if b == a + 1:
            return f'{a}-{b}'
    return ''


def fecha_foto(ruta):
    """(año, mes) de una foto: EXIF (antes de borrarlo) o nombre tipo IMG_20171027_...."""
    try:
        from PIL import Image
        with Image.open(ruta) as im:
            exif = im.getexif()
            v = exif.get_ifd(0x8769).get(36867) or exif.get(306)
            m = re.match(r'(\d{4}):(\d{2})', str(v or ''))
            if m and 2000 < int(m.group(1)) < 2100:
                return int(m.group(1)), int(m.group(2))
    except Exception:  # noqa: BLE001
        pass
    m = FECHA_NOMBRE_RE.search(os.path.basename(ruta))
    return (int(m.group(1)), int(m.group(2))) if m else None


def curso_por_fotos(fotos):
    cursos = []
    for f in fotos:
        fecha = fecha_foto(f)
        if fecha:
            a, mes = fecha
            cursos.append(f'{a}-{a + 1}' if mes >= 8 else f'{a - 1}-{a}')
    return max(set(cursos), key=cursos.count) if cursos else ''


UNI_RE = re.compile(
    r"\b((?:Universi(?:dad|dade|ty|tà|ta|tat|tät|té|te|teit|tet|tatea|tas)|Uniwersytet|Univerzita|Politecnico|"
    r"Politechnika|Hochschule|Haute [EÉ]cole)"
    r"(?:\s+(?:[A-ZÁÉÍÓÚÀ-Ý][\w'’.\-]*|de|del|do|da|dos|das|di|degli|della|delle|of|du|des|der|zu|in|im|e|i|w|we|y|and)){1,7})")


def universidad_en_texto(texto):
    for m in UNI_RE.finditer(texto or ''):
        u = re.sub(r'(\s+(de|del|do|da|di|of|du|des|der|y|and|e|i|w|in|im|zu))+$', '', m.group(1)).strip(' .,')
        if 'granada' not in norm(u) and len(u.split()) >= 2:
            return u
    return ''


IDIOMA_CLASES_RE = re.compile(r'(?:clases|asignaturas|docencia|cursos|lecciones)\W+(?:\w+\W+){0,5}?en '
                              r'(ingles|frances|aleman|italiano|portugues|polaco|checo|neerlandes|holandes|'
                              r'bulgaro|griego|turco|sueco|danes|hungaro|rumano|croata|espanol|castellano)')


def idiomas_en_texto(texto):
    return list(dict.fromkeys(IDIOMAS[m] for m in IDIOMA_CLASES_RE.findall(norm(texto)) if m in IDIOMAS))


def temas_en_texto(texto, maximo=6):
    t = norm(texto)
    cuentas = [(len(re.findall(rx, t)), tema) for tema, rx in TEMAS_CLAVE]
    elegidos = [tema for n, tema in sorted(cuentas, key=lambda x: -x[0]) if n > 0][:maximo]
    return [TEMAS[norm(e)] for e in elegidos if norm(e) in TEMAS]


def titulo_de(parrafos, nombre, ciudad, pais):
    """(título, resto). Descarta títulos genéricos como «EXPERIENCIA ERASMUS» o el propio nombre."""
    if not parrafos:
        return '', parrafos
    t = parrafos[0]
    if len(t) > 140 or t.rstrip().endswith('.') or PAR_RE.match(t):
        return '', parrafos
    palabras = set(re.findall(r'\w+', norm(t)))
    conocidas = TITULO_GENERICO | set(norm(nombre).split()) | set(norm(ciudad).split()) | set(norm(pais).split())
    if palabras <= conocidas or re.fullmatch(r'[\d\W]*', t):
        return '', parrafos[1:]
    if t.isupper():
        t = t[0] + t[1:].lower()
        for lugar in (ciudad, pais):
            if lugar:
                t = re.sub(re.escape(norm(lugar)), lugar, t, flags=re.I) if norm(lugar) == lugar.lower() else \
                    re.sub(re.escape(lugar.lower()), lugar, t)
    return t, parrafos[1:]


def ffmpeg():
    return shutil.which('ffmpeg')


def preparar_video(origen, carpeta, aviso):
    """Vídeo listo para el navegador y sin metadatos (la ubicación GPS va en los metadatos del vídeo).
    Los formatos que el navegador no reproduce o los vídeos muy grandes se convierten a MP4 (H.264)."""
    base = nombre_seguro(os.path.splitext(os.path.basename(origen))[0])
    ext = os.path.splitext(origen)[1].lower()
    if not ffmpeg():
        destino = os.path.join(carpeta, base + ext)
        shutil.copy2(origen, destino)
        aviso.add('ffmpeg no instalado: vídeo copiado sin quitar sus metadatos (sudo apt install ffmpeg)')
        if ext not in VID_WEB:
            aviso.add(f'el vídeo {os.path.basename(origen)} puede no reproducirse en el navegador ({ext})')
        return destino
    destino = os.path.join(carpeta, base + '.mp4')
    grande = os.path.getsize(origen) > 80 * 1024 * 1024
    if ext in VID_WEB and not grande:
        cmd = ['ffmpeg', '-y', '-v', 'error', '-i', origen, '-map_metadata', '-1', '-c', 'copy',
               '-movflags', '+faststart', destino]
    else:
        cmd = ['ffmpeg', '-y', '-v', 'error', '-i', origen, '-map_metadata', '-1', '-c:v', 'libx264',
               '-preset', 'veryfast', '-crf', '26', '-vf', "scale='min(1280,iw)':-2", '-pix_fmt', 'yuv420p',
               '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', destino]
        aviso.add(f'vídeo {os.path.basename(origen)} convertido a MP4 para el navegador')
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if r.returncode != 0 or not os.path.exists(destino):
        aviso.add(f'no se pudo procesar el vídeo {os.path.basename(origen)}: {r.stderr.strip()[:200]}')
        return None
    return destino


def documento_pdf(info, meta, carpeta, nombre_pdf, aviso):
    """PDF publicable de un documento. Si tenía datos personales, se genera desde el texto ya limpio."""
    limpios, n = [], len(info['sensibles'])
    for i, p in enumerate(info['parrafos']):
        if i in info['sensibles']:
            continue
        p2, k = anonimizar(p)
        n += k
        limpios.append(p2)
    ruta = info['ruta']
    if n or ruta.lower().endswith('.txt'):
        return pdf_anonimizado(meta, limpios, carpeta, nombre_pdf), n
    pdf = os.path.join(carpeta, nombre_pdf)
    if ruta.lower().endswith('.pdf'):
        shutil.copy2(ruta, pdf)
    else:
        os.replace(a_pdf(ruta, carpeta), pdf)
    return pdf, 0


# =============================================================================
#  TRANSFORMACIÓN
# =============================================================================
def transformar(reg, trabajo, args):
    aviso = Aviso()
    enc = reg['encuesta']
    ficheros = ficheros_de(reg['ruta']) if reg['ruta'] else []

    # --- Ficheros: documentos, fotos (sin duplicados) y vídeos
    docs = [f for f in ficheros if os.path.splitext(f)[1].lower() in DOC_EXT]
    fotos, vistas = [], set()
    # Los originales antes que sus copias («foto - copia.jpg», «foto (1).jpg»), para descartar las copias
    candidatas = sorted((f for f in ficheros if os.path.splitext(f)[1].lower() in IMG_EXT),
                        key=lambda f: (bool(re.search(r'copia|copy|\(\d+\)', os.path.basename(f), re.I)), f))
    for f in candidatas:
        h = huella(f)
        if h in vistas:
            aviso.add(f'foto duplicada descartada: {os.path.basename(f)}')
            continue
        vistas.add(h)
        fotos.append(f)
    videos = [f for f in ficheros if os.path.splitext(f)[1].lower() in VID_EXT]
    otros = [f for f in ficheros if f not in docs and f not in videos
             and os.path.splitext(f)[1].lower() not in IMG_EXT]
    for f in otros:
        aviso.add(f'fichero no importado (formato no admitido): {os.path.basename(f)}')

    # --- Documentos: el testimonio es el que tiene más texto (mejor si su nombre lo indica)
    infos = [analizar_doc(d, aviso) for d in docs]
    infos = [i for i in infos if i['palabras'] > 0] + [i for i in infos if i['palabras'] == 0]
    testimonio = None
    if infos:
        testimonio = max(infos, key=lambda i: i['palabras'] * (
            1.5 if re.search(r'experien|testimon|relato|erasmus', norm(os.path.basename(i['ruta']))) else 1))
        if testimonio['palabras'] == 0:
            testimonio = None
    datos = Datos(enc, infos)
    texto_total = '\n'.join(p for i in infos for p in i['parrafos'])

    # --- Nombre (lo único personal que se publica)
    lugar_carpeta, nombre_carpeta = partes_carpeta(reg['carpeta'], aviso) if reg['carpeta'] else ('', '')
    nombre = datos.get('nombre y apellidos', 'nombre completo') or \
        datos.get('nombre', 'alumno', 'alumna', 'estudiante', 'nombre del alumno', 'nombre del estudiante',
                  exacta=True) or nombre_carpeta
    autor = formato_nombre(nombre)
    if not autor:
        aviso.add('sin nombre del estudiante')

    # --- Destino: encuesta / formulario → carpeta → texto del testimonio
    ciudad = datos.get('ciudad')
    pais = datos.get('pais', 'país')
    if not ciudad and lugar_carpeta:
        m = re.search(r'\((.*?)\)', lugar_carpeta)
        if m and not pais:
            pais = m.group(1)
        lugar = re.sub(r'\s*\(.*?\)', '', lugar_carpeta).strip()
        if tipo_lugar(lugar) == 'pais':
            pais = pais or lugar
        else:
            ciudad = lugar
    pais_norm = PAISES.get(norm(pais), pais.strip()) if pais else ''
    if not ciudad:
        ciudad = ciudad_en_texto(texto_total, pais_norm) or ''
        if ciudad:
            aviso.add(f'ciudad deducida del texto: {ciudad} (revísala)')
    if ciudad:
        ciudad_es, pais_tabla, lat, lon = geolocalizar(ciudad, pais_norm, args.geocodificar, args.cache_geo, aviso)
    else:
        ciudad_es, pais_tabla, lat, lon = '', '', None, None
    pais_es = pais_norm or pais_tabla
    if pais and norm(pais) not in PAISES:
        aviso.add(f'país no reconocido: «{pais}»')
    if pais_tabla and pais_es and norm(pais_tabla) != norm(pais_es):
        aviso.add(f'la ciudad {ciudad_es} está en {pais_tabla}, no en {pais_es}: se usa {pais_tabla}')
        pais_es = pais_tabla
    if not pais_es:
        return None, aviso + ['FALTA el destino (ciudad o país): no se puede importar']
    if not ciudad_es:
        aviso.add(f'ciudad desconocida: la experiencia se sitúa en el centro de {pais_es} (corrígelo en DSpace)')
        if pais_es in PAIS_COORDS:
            lat, lon = PAIS_COORDS[pais_es]
    destino = f'{ciudad_es}, {pais_es}' if ciudad_es else pais_es
    lugar_txt = ciudad_es or pais_es

    # --- Curso, universidad, titulación e idioma (encuesta/formulario, si no del texto o de las fotos)
    curso = normalizar_curso(datos.get('curso', 'año académico', 'ano academico'), aviso)
    if not curso:
        curso = curso_en_texto(texto_total)
        if not curso:
            curso = curso_por_fotos(fotos)
            if curso:
                aviso.add(f'curso deducido de la fecha de las fotos: {curso}')
    universidad = datos.get('universidad de destino', 'universidad', 'university', 'institucion de destino')
    if not universidad:
        universidad = universidad_en_texto(texto_total)
        if universidad:
            aviso.add(f'universidad deducida del texto: «{universidad}» (revísala)')
    titulacion = datos.get('titulacion', 'titulación', 'estudios', 'grado en')
    idiomas = normalizar_idiomas(datos.get('idioma'), aviso)
    if not idiomas:
        idiomas = idiomas_en_texto(texto_total)
        if idiomas:
            aviso.add(f'idioma de las clases deducido del texto: {", ".join(idiomas)}')

    # Resto de campos (se leen ya para quitar sus líneas de formulario del texto del testimonio)
    campos = {
        'codigo': datos.get('codigo erasmus', 'código erasmus'),
        'duracion': normalizar_duracion(datos.get('duracion', 'duración', 'periodo', 'cuatrimestre')),
        'global': nota(datos.get('valoracion global', 'global'), VALORACION, 'valoración global', aviso),
        'calidadvida': nota(datos.get('calidad de vida'), VALORACION, 'calidad de vida', aviso),
        'ambiente': nota(datos.get('ambiente'), VALORACION, 'ambiente', aviso),
        'coste': nota(datos.get('coste de vida'), COSTE, 'coste de vida', aviso),
        'dificultad': nota(datos.get('exigencia', 'dificultad'), DIFICULTAD, 'dificultad', aviso),
        'recomendaria': normalizar_si_no(datos.get('recomendar', 'recomendarias', 'recomiendas')),
        'gasto': re.sub(r'\D', '', datos.get('gasto'))[:5],
        'area': datos.get('area de estudios'),
        'consejos': anonimizar(datos.get('consejo'))[0],
        'temas': datos.get('temas'),
    }

    # --- Testimonio: título, cuerpo sin líneas de formulario ni datos personales
    parrafos = []
    n_datos = 0
    if testimonio:
        for i, p in enumerate(testimonio['parrafos']):
            if i in testimonio['sensibles']:
                n_datos += 1
            elif (testimonio['ruta'], i) not in datos.usados:
                parrafos.append(p)
    titulo, parrafos = titulo_de(parrafos, nombre, lugar_txt, pais_es)
    texto_limpio = []
    for p in parrafos:
        p2, n = anonimizar(p)
        n_datos += n
        texto_limpio.append(p2)
    if n_datos:
        aviso.add(f'anonimizado: {n_datos} dato(s) personal(es) eliminados del testimonio')
    consejos = campos['consejos']
    if not titulo:
        tipo = 'Mi Erasmus en' if testimonio else 'Encuesta de satisfacción:'
        titulo = f'{tipo} {lugar_txt}' + (f' ({curso})' if curso else '')

    temas = normalizar_temas(campos['temas'], aviso)
    if not temas and texto_limpio:
        temas = temas_en_texto('\n'.join(texto_limpio))
        if temas:
            aviso.add('temas asignados a partir del texto: ' + ', '.join(temas))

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
            ('coverage', 'spatial', destino),
            ('coverage', 'temporal', curso),
            ('date', 'issued', curso[-4:] if curso else str(datetime.now().year)),
            ('description', 'abstract', '\n\n'.join(texto_limpio)),
            ('description', None, consejos),
            ('subject', 'classification', campos['area'] or area_isced(titulacion)),
            ('language', 'iso', 'es'),
            ('rights', None, 'Acceso restringido a estudiantes y personal del centro. '
                             'Publicado con el consentimiento del estudiante.'),
        ] + [('type', None, t) for t in tipos]
          + [('subject', None, t) for t in temas],
        'dcterms': [('spatial', None, f'POINT({lon} {lat})')] if lat is not None else [],
        'erasmus': [
            ('universidad', None, universidad),
            ('codigo', None, campos['codigo']),
            ('titulacion', None, titulacion),
            ('duracion', None, campos['duracion']),
            ('valoracion', None, campos['global']),
            ('valoracion', 'calidadvida', campos['calidadvida']),
            ('valoracion', 'ambiente', campos['ambiente']),
            ('valoracion', 'coste', campos['coste']),
            ('valoracion', 'dificultad', campos['dificultad']),
            ('recomendaria', None, campos['recomendaria']),
            ('costemensual', None, campos['gasto']),
        ] + [('idioma', None, i) for i in idiomas],
    }
    for schema in md:
        md[schema] = [(e, q, v) for e, q, v in md[schema] if v]

    # --- Ficheros: fotos primero (la primera da la miniatura), luego testimonio, documentos y vídeos
    carpeta_trabajo = os.path.join(trabajo, nombre_seguro(reg['carpeta'] or f'encuesta_{lugar_txt}_{curso}'))
    os.makedirs(carpeta_trabajo, exist_ok=True)
    contenidos = []
    for i, f in enumerate(fotos, 1):
        destino_foto = os.path.join(carpeta_trabajo, f'foto_{i:02d}_{nombre_seguro(lugar_txt)}.jpg')
        limpia = limpiar_foto(f, destino_foto, aviso)
        if limpia:
            contenidos.append((limpia, f'Fotografía {i} de la estancia en {lugar_txt}', not contenidos))
    meta_pdf = {'titulo': titulo, 'autor': autor, 'destino': destino, 'universidad': universidad, 'curso': curso}
    apellido = nombre_seguro(autor.split(',')[0]) if autor else 'estudiante'
    if testimonio:
        nombre_pdf = f'Testimonio_{nombre_seguro(lugar_txt)}_{apellido}.pdf'
        try:
            if n_datos:
                pdf = pdf_anonimizado(meta_pdf, texto_limpio, carpeta_trabajo, nombre_pdf)
            else:
                pdf, _ = documento_pdf(testimonio, meta_pdf, carpeta_trabajo, nombre_pdf, aviso)
            contenidos.append((pdf, 'Testimonio completo (PDF)', not contenidos))
        except Exception as e:  # noqa: BLE001
            aviso.add(f'no se pudo generar el PDF del testimonio: {e}')
    for k, info in enumerate([i for i in infos if i is not testimonio], 1):
        base = os.path.splitext(os.path.basename(info['ruta']))[0]
        nombre_pdf = f'Documento_{k}_{nombre_seguro(lugar_txt)}_{apellido}.pdf'
        try:
            pdf, n = documento_pdf(info, {**meta_pdf, 'titulo': f'{titulo} · documento complementario'},
                                   carpeta_trabajo, nombre_pdf, aviso)
            contenidos.append((pdf, f'Documento complementario ({base})', False))
            if n:
                aviso.add(f'anonimizado: {n} dato(s) personal(es) eliminados de {os.path.basename(info["ruta"])}')
        except Exception as e:  # noqa: BLE001
            aviso.add(f'no se pudo convertir {os.path.basename(info["ruta"])}: {e}')
    for f in videos:
        v = preparar_video(f, carpeta_trabajo, aviso)
        if v:
            contenidos.append((v, f'Vídeo de la estancia en {lugar_txt}', False))

    return {
        'clave': norm(reg['carpeta'] or f'encuesta|{nombre}|{ciudad}|{curso}'),
        'carpeta': reg['carpeta'] or '(solo encuesta)',
        'titulo': titulo, 'autor': autor, 'pais': pais_es, 'destino': destino,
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


def deshacer(args, estado_path):
    """Borra de DSpace todas las experiencias que importó el ETL (según sus mapfiles) y las
    colecciones de país que se queden vacías. Útil para quitar los datos de prueba."""
    import glob
    mapfiles = sorted(glob.glob(os.path.join(args.salida, 'mapfile-*')))
    mapfiles = [m for m in mapfiles if not m.endswith('.deshecho')]
    if not mapfiles:
        raise SystemExit(f'No hay importaciones que deshacer en {args.salida} (no hay ficheros mapfile-*).')
    if not args.admin:
        raise SystemExit('Falta --admin')
    n = sum(1 for m in mapfiles for linea in open(m, encoding='utf-8') if linea.strip())
    print(f'Se van a BORRAR de DSpace {n} experiencias importadas por el ETL ({len(mapfiles)} importación/es),')
    print('y después las colecciones de país que se queden sin experiencias.')
    print('Las experiencias enviadas con el formulario no se tocan.')
    if input('Escribe BORRAR para continuar: ').strip() != 'BORRAR':
        raise SystemExit('Cancelado: no se ha borrado nada.')
    password = os.environ.get('DSPACE_ADMIN_PASSWORD') or getpass.getpass(f'Contraseña de {args.admin}: ')
    from dspace_rest import DSpaceREST
    api = DSpaceREST(args.servidor, verbose=args.verbose)
    api.login(args.admin, password)
    for m in mapfiles:
        r = dspace_cmd(args, 'import', '--delete', f'--eperson={args.admin}', f'--mapfile={m}')
        if r.returncode != 0:
            raise SystemExit(f'Ha fallado el borrado de {m}: revisa los mensajes de arriba.')
        os.replace(m, m + '.deshecho')
    if os.path.exists(estado_path):
        os.replace(estado_path, estado_path + '.deshecho')
    comunidad = api.find_top_community(COMUNIDAD)
    if comunidad:
        for col in api.collections_of(comunidad['id']):
            if not api.items_in(col['id']):
                api.delete(f'/core/collections/{col["id"]}')
                print(f'  Borrada la colección vacía «{col.get("name")}»')
    print(f'\nListo: borradas {n} experiencias. Ya puedes cargar las reales con el ETL.')


def dspace_cmd(args, *params):
    exe = os.path.join(args.dspace, 'bin', 'dspace')
    print('  $ dspace ' + ' '.join(params))
    return subprocess.run([exe, *params], check=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--origen', help='carpeta descargada del Drive (o directamente «Públicas»)')
    ap.add_argument('--admin', help='correo del administrador de DSpace (no hace falta con --solo-preparar)')
    ap.add_argument('--servidor', default='http://localhost:8080/server')
    ap.add_argument('--dspace', default='/dspace', help='carpeta de instalación de DSpace')
    ap.add_argument('--salida', default=os.path.expanduser('~/erasmus-etl'), help='carpeta de trabajo del ETL')
    ap.add_argument('--solo-preparar', action='store_true', help='prueba en seco: prepara los paquetes sin tocar DSpace')
    ap.add_argument('--geocodificar', action='store_true', help='buscar en OpenStreetMap las ciudades que no estén en la tabla')
    ap.add_argument('--sin-revision', action='store_true', help='colecciones nuevas sin paso de revisión')
    ap.add_argument('--reimportar', action='store_true', help='volver a importar experiencias ya cargadas')
    ap.add_argument('--deshacer', action='store_true',
                    help='borra de DSpace todo lo importado por el ETL (p. ej. los datos de prueba)')
    ap.add_argument('-v', '--verbose', action='store_true')
    args = ap.parse_args()

    os.makedirs(args.salida, exist_ok=True)
    args.cache_geo = os.path.join(args.salida, 'cache_geocodificacion.json')
    estado_path = os.path.join(args.salida, 'estado_etl.json')
    if args.deshacer:
        deshacer(args, estado_path)
        return
    if not args.origen:
        ap.error('falta --origen (la carpeta «Públicas» descargada del Drive)')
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
