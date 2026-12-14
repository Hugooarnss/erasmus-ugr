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
import glob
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
ARCHIVOS = {'.zip', '.rar', '.7z'}             # se descomprimen y se usa lo que tengan dentro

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
    'rep checa': 'Chequia', 'rep. checa': 'Chequia', 'republica checa.': 'Chequia', 'czech': 'Chequia',
    'eslovaquia.': 'Eslovaquia', 'rumanía': 'Rumanía', 'turquía': 'Turquía', 'bulgary': 'Bulgaria',
    # códigos de país que aparecen en los nombres de carpeta («IT - Aitana», «Sofia - BG»)
    'it': 'Italia', 'pt': 'Portugal', 'bg': 'Bulgaria', 'ro': 'Rumanía', 'cz': 'Chequia', 'sk': 'Eslovaquia',
    'pl': 'Polonia', 'gr': 'Grecia', 'tr': 'Turquía', 'lv': 'Letonia', 'lt': 'Lituania', 'fi': 'Finlandia',
    'hu': 'Hungría', 'nl': 'Países Bajos', 'fr': 'Francia', 'ee': 'Estonia', 'hr': 'Croacia', 'dk': 'Dinamarca',
    'ie': 'Irlanda', 'mt': 'Malta',
}

# Ciudades de origen de los estudiantes: nunca son el destino
NO_DESTINO = {'ceuta', 'granada', 'melilla', 'espana', 'spain'}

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
    ('Atenas', 'athens athina', 'Grecia', 37.9838, 23.7275), ('Tesalónica', 'salonica thessaloniki thessalonike', 'Grecia', 40.6401, 22.9444),
    ('Tallin', 'tallinn', 'Estonia', 59.437, 24.7536), ('Riga', '', 'Letonia', 56.9496, 24.1052),
    ('Vilna', 'vilnius', 'Lituania', 54.6872, 25.2797), ('Bucarest', 'bucuresti bucharest', 'Rumanía', 44.4268, 26.1025),
    ('Cluj-Napoca', 'cluj', 'Rumanía', 46.7712, 23.6236), ('Sofía', 'sofia', 'Bulgaria', 42.6977, 23.3219),
    ('Estambul', 'istanbul', 'Turquía', 41.0082, 28.9784), ('Ankara', '', 'Turquía', 39.9334, 32.8597),
    ('La Valeta', 'valletta msida malta', 'Malta', 35.8989, 14.5146), ('Reikiavik', 'reykjavik', 'Islandia', 64.1466, -21.9426),
    ('Luxemburgo', 'luxembourg', 'Luxemburgo', 49.6116, 6.1319),
    # Destinos que aparecen en el Drive del centro y otros habituales de Erasmus
    ('Adana', '', 'Turquía', 37.0, 35.3213), ('Esmirna', 'izmir', 'Turquía', 38.4237, 27.1428),
    ('Antalya', '', 'Turquía', 36.8969, 30.7133), ('Bursa', '', 'Turquía', 40.1885, 29.061),
    ('Eskisehir', 'eskişehir', 'Turquía', 39.7767, 30.5206), ('Konya', '', 'Turquía', 37.8746, 32.4932),
    ('Edirne', '', 'Turquía', 41.6771, 26.5557), ('Trebisonda', 'trabzon', 'Turquía', 41.0027, 39.7168),
    ('Aveiro', '', 'Portugal', 40.6405, -8.6538), ('Évora', 'evora', 'Portugal', 38.5714, -7.9135),
    ('Castelo Branco', '', 'Portugal', 39.8222, -7.4909),
    ('Leiria', '', 'Portugal', 39.7436, -8.8071), ('Viseu', '', 'Portugal', 40.661, -7.9097),
    ('Setúbal', 'setubal', 'Portugal', 38.5244, -8.8882), ('Braganza', 'braganca bragança', 'Portugal', 41.8061, -6.7567),
    ('Vila Real', '', 'Portugal', 41.3006, -7.7441),
    ('Covilhã', 'covilha', 'Portugal', 40.2829, -7.5042), ('Santarém', 'santarem', 'Portugal', 39.2369, -8.685),
    ('Portalegre', '', 'Portugal', 39.2967, -7.4285), ('Beja', '', 'Portugal', 38.0151, -7.8632),
    ('Viana do Castelo', '', 'Portugal', 41.6932, -8.8329), ('Guimarães', 'guimaraes', 'Portugal', 41.4425, -8.2918),
    ('Bari', '', 'Italia', 41.1171, 16.8719), ('Cagliari', '', 'Italia', 39.2238, 9.1217),
    ('Cassino', 'casino', 'Italia', 41.4875, 13.8317), ('Foggia', '', 'Italia', 41.4622, 15.5446),
    ('Palermo', '', 'Italia', 38.1157, 13.3615), ('Catania', '', 'Italia', 37.5079, 15.083),
    ('Mesina', 'messina', 'Italia', 38.1938, 15.554), ('Salerno', '', 'Italia', 40.6824, 14.7681),
    ('Perugia', 'perusa', 'Italia', 43.1107, 12.3908), ('Siena', '', 'Italia', 43.3188, 11.3308),
    ('Parma', '', 'Italia', 44.8015, 10.3279), ('Módena', 'modena', 'Italia', 44.6471, 10.9252),
    ('Ferrara', '', 'Italia', 44.8381, 11.6198), ('Verona', '', 'Italia', 45.4384, 10.9916),
    ('Trento', '', 'Italia', 46.0748, 11.1217), ('Trieste', '', 'Italia', 45.6495, 13.7768),
    ('Urbino', '', 'Italia', 43.7262, 12.6366), ('Macerata', '', 'Italia', 43.3007, 13.4533),
    ('Lecce', '', 'Italia', 40.3515, 18.175), ('Sassari', '', 'Italia', 40.7259, 8.5557),
    ('Cluj-Napoca', 'clujna cluj-napoca clujnapoca', 'Rumanía', 46.7712, 23.6236),
    ('Iasi', 'iași jassy', 'Rumanía', 47.1585, 27.6014), ('Timisoara', 'timișoara timisoara', 'Rumanía', 45.7489, 21.2087),
    ('Brasov', 'brașov', 'Rumanía', 45.6427, 25.5887), ('Constanza', 'constanta constanța', 'Rumanía', 44.1598, 28.6348),
    ('Craiova', '', 'Rumanía', 44.3302, 23.7949), ('Oradea', '', 'Rumanía', 47.0465, 21.9189),
    ('Sibiu', '', 'Rumanía', 45.7983, 24.1256),
    ('Veliko Tarnovo', 'veliko tarnovo turnovo velikotarnovo', 'Bulgaria', 43.0757, 25.6172),
    ('Plovdiv', '', 'Bulgaria', 42.1354, 24.7453), ('Varna', '', 'Bulgaria', 43.2141, 27.9147),
    ('Olomouc', '', 'Chequia', 49.5938, 17.2509), ('Ostrava', '', 'Chequia', 49.8209, 18.2625),
    ('Pilsen', 'plzen plzeň', 'Chequia', 49.7384, 13.3736),
    ('Lodz', 'łódź odz', 'Polonia', 51.7592, 19.456), ('Józefów', 'jozefow', 'Polonia', 52.1366, 21.2353),
    ('Lublin', '', 'Polonia', 51.2465, 22.5684), ('Katowice', '', 'Polonia', 50.2649, 19.0238),
    ('Rzeszów', 'rzeszow', 'Polonia', 50.0412, 21.9991), ('Szczecin', '', 'Polonia', 53.4285, 14.5528),
    ('Bialystok', 'białystok biaystok', 'Polonia', 53.1325, 23.1688), ('Opole', '', 'Polonia', 50.6751, 17.9213),
    ('Torun', 'toruń', 'Polonia', 53.0138, 18.5984),
    ('Seinäjoki', 'seinajoki', 'Finlandia', 62.7903, 22.8403), ('Laponia', 'lapland lappi', 'Finlandia', 66.5039, 25.7294),
    ('Rovaniemi', '', 'Finlandia', 66.5039, 25.7294), ('Turku', '', 'Finlandia', 60.4518, 22.2666),
    ('Tampere', '', 'Finlandia', 61.4978, 23.761), ('Oulu', '', 'Finlandia', 65.0121, 25.4651),
    ('Jyväskylä', 'jyvaskyla', 'Finlandia', 62.2426, 25.7473), ('Kuopio', '', 'Finlandia', 62.8924, 27.677),
    ('Kaunas', '', 'Lituania', 54.8985, 23.9036), ('Klaipeda', 'klaipėda', 'Lituania', 55.7033, 21.1443),
    ('Tartu', '', 'Estonia', 58.378, 26.729), ('Jelgava', '', 'Letonia', 56.6511, 23.7128),
    ('Košice', 'kosice', 'Eslovaquia', 48.7164, 21.2611), ('Nitra', '', 'Eslovaquia', 48.3069, 18.0864),
    ('Debrecen', '', 'Hungría', 47.5316, 21.6273), ('Szeged', '', 'Hungría', 46.253, 20.1414),
    ('Pécs', 'pecs', 'Hungría', 46.0727, 18.2323), ('Maribor', '', 'Eslovenia', 46.5547, 15.6459),
    ('Patras', 'patra', 'Grecia', 38.2466, 21.7346), ('Heraclión', 'heraklion iraklio', 'Grecia', 35.3387, 25.1442),
    ('Ioánina', 'ioannina', 'Grecia', 39.665, 20.8537), ('Volos', '', 'Grecia', 39.361, 22.9425),
    ('Rijeka', '', 'Croacia', 45.3271, 14.4422), ('Osijek', '', 'Croacia', 45.555, 18.6955),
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


PARTICULAS = {'de', 'del', 'la', 'las', 'los', 'y', 'da', 'do', 'dos', 'van', 'von'}
# Primeras partes y segundas partes habituales de nombres compuestos
NOMBRES_1 = {'juan', 'jose', 'maria', 'ma', 'ana', 'luis', 'miguel', 'jesus', 'francisco', 'antonio', 'carlos',
             'pedro', 'jorge', 'angel', 'rosa', 'carmen', 'mari', 'pilar', 'eva', 'jose maria', 'juana', 'manuel'}
NOMBRES_2 = {'francisco', 'carlos', 'jose', 'maria', 'antonio', 'manuel', 'luis', 'angel', 'pablo', 'ignacio',
             'javier', 'isabel', 'pilar', 'carmen', 'teresa', 'dolores', 'jesus', 'alberto', 'andres', 'miguel',
             'ramon', 'david', 'belen', 'elena', 'eugenia', 'rosa', 'jose', 'victoria', 'lourdes', 'cristina'}


def formato_nombre(nombre):
    """«Ana García López» → «García López, Ana»; «David González del Valle» → «González del Valle, David»;
    «MohamedMohamedKaddur» → «Mohamed Kaddur, Mohamed» (formato de autor de DSpace)."""
    nombre = re.sub(r'(?<=[a-záéíóúñ])(?=[A-ZÁÉÍÓÚÑ])', ' ', nombre or '') if ' ' not in (nombre or '').strip() else nombre
    nombre = re.sub(r'\s+', ' ', nombre or '').strip(' .-_')
    if not nombre or ',' in nombre:
        return nombre
    if nombre.isupper() or nombre.islower():
        nombre = ' '.join(w.capitalize() if w.lower() not in PARTICULAS else w.lower() for w in nombre.split())
    # Grupos: las partículas van con la palabra siguiente («del Valle»)
    grupos, pendiente = [], ''
    for w in nombre.split(' '):
        if w.lower() in PARTICULAS:
            pendiente += w + ' '
        else:
            grupos.append(pendiente + w)
            pendiente = ''
    if pendiente and grupos:
        grupos[-1] += ' ' + pendiente.strip()
    if len(grupos) == 1:
        return grupos[0]
    compuesto = len(grupos) >= 2 and norm(grupos[0]) in NOMBRES_1 and norm(grupos[1]) in NOMBRES_2
    if compuesto and len(grupos) == 2:
        return nombre                                   # «Jose Carlos»: solo nombre, sin apellidos
    n_nombre = 2 if len(grupos) >= 4 or compuesto else 1
    return ' '.join(grupos[n_nombre:]) + ', ' + ' '.join(grupos[:n_nombre])


def normalizar_curso(valor, aviso):
    """«2017/2018», «17-18», «2019 2020» → «2017-2018». «3º» o «tercero» (curso de la carrera) → ''."""
    for m in re.finditer(r'(\d{2,4})\s*(?:[/\-–]|\s)\s*(\d{2,4})', valor or ''):
        a, b = int(m.group(1)), int(m.group(2))
        a += 2000 if a < 100 else 0
        b += 2000 if b < 100 else 0
        if b == a + 1 and 2000 < a <= datetime.now().year:
            return f'{a}-{b}'
    if re.search(r'20\d\d', valor or ''):
        aviso.add(f'curso no reconocido: «{valor}»')
    return ''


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
    """(ciudad en español, país, lat, lon). Tabla interna; si no está, OpenStreetMap (con --geocodificar),
    que también dice el país. Los resultados de OpenStreetMap se guardan en caché."""
    k = norm(ciudad)
    if k in CIUDADES:
        return CIUDADES[k]
    if ciudad.isupper() or ciudad.islower():
        ciudad = ' '.join(w.capitalize() for w in ciudad.split())
    clave = f'{k}|{norm(pais)}'
    if not _cache_geo and cache_path and os.path.exists(cache_path):
        _cache_geo.update(json.load(open(cache_path, encoding='utf-8')))
    guardado = _cache_geo.get(clave)
    if guardado and (len(guardado) > 2 or pais or not online):
        return ciudad, (guardado[2] if len(guardado) > 2 else '') or pais, guardado[0], guardado[1]
    if online:
        q = urllib.parse.urlencode({'q': f'{ciudad}, {pais}' if pais else ciudad, 'format': 'json', 'limit': 1,
                                    'addressdetails': 1, 'accept-language': 'es'})
        req = urllib.request.Request('https://nominatim.openstreetmap.org/search?' + q,
                                     headers={'User-Agent': 'ETL-Repositorio-Erasmus-UGR/1.0 (practica universitaria)'})
        try:
            time.sleep(1.1)  # normas de uso de Nominatim: máximo 1 petición por segundo
            res = json.load(urllib.request.urlopen(req, timeout=20))
            if res:
                lat, lon = float(res[0]['lat']), float(res[0]['lon'])
                pais_osm = (res[0].get('address') or {}).get('country', '')
                pais_osm = PAISES.get(norm(pais_osm), pais_osm)
                _cache_geo[clave] = [lat, lon, pais_osm]
                if cache_path:
                    json.dump(_cache_geo, open(cache_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                aviso.add(f'«{ciudad}» situada con OpenStreetMap en {pais_osm or "?"} (revísalo)')
                return ciudad, pais or pais_osm, lat, lon
            aviso.add(f'OpenStreetMap no encuentra «{ciudad}»')
        except Exception as e:  # noqa: BLE001
            aviso.add(f'geolocalización online fallida para {ciudad}: {e}')
    else:
        aviso.add(f'sin coordenadas para «{ciudad}» (añádelas a mano o usa --geocodificar)')
    return ciudad, pais, None, None


# ---------------------------------------------------------------- documentos
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
TXT = '{urn:oasis:names:tc:opendocument:xmlns:text:1.0}'


def texto_docx(ruta):
    """Párrafos de un .docx. Los saltos de línea dentro de un párrafo (habituales en los formularios:
    «Ciudad: Bari↵Universidad: ...») separan líneas distintas."""
    with zipfile.ZipFile(ruta) as z:
        raiz = ET.fromstring(z.read('word/document.xml'))
    out = []
    for p in raiz.iter(W + 'p'):
        trozos = []
        for el in p.iter():
            if el.tag == W + 't':
                trozos.append(el.text or '')
            elif el.tag in (W + 'br', W + 'cr'):
                trozos.append('\n')
            elif el.tag == W + 'tab':
                trozos.append(' ')
        out.append(''.join(trozos))
    return out


def texto_odt(ruta):
    with zipfile.ZipFile(ruta) as z:
        raiz = ET.fromstring(z.read('content.xml'))

    def plano(el):
        partes = [el.text or '']
        for hijo in el:
            if hijo.tag == TXT + 'line-break':
                partes.append('\n')
            elif hijo.tag in (TXT + 'tab', TXT + 's'):
                partes.append(' ')
            else:
                partes.append(plano(hijo))
            partes.append(hijo.tail or '')
        return ''.join(partes)

    out = []
    for el in raiz.iter():
        if el.tag in (TXT + 'p', TXT + 'h'):
            out.append(plano(el))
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
    try:
        if ext == '.docx':
            pars = texto_docx(ruta)
        elif ext == '.odt':
            pars = texto_odt(ruta)
        elif ext == '.pdf':
            pars = texto_pdf(ruta)
        elif ext == '.txt':
            pars = re.split(r'\n\s*\n', open(ruta, encoding='utf-8', errors='replace').read())
        else:
            raise ValueError('se lee a través de PDF')
    except Exception:  # noqa: BLE001
        # .doc, .rtf o un fichero con la extensión equivocada (p. ej. un .doc renombrado a .docx):
        # LibreOffice lo pasa a PDF y se lee de ahí
        with tempfile.TemporaryDirectory() as tmp:
            pdf = a_pdf(ruta, tmp)
            pars = texto_pdf(pdf)
    out = []
    for p in pars:
        lineas = [l for l in (p or '').split('\n') if l.strip()]
        # Un salto de línea dentro de un párrafo separa campos de formulario («Ciudad: Bari↵Universidad: ...»);
        # en un texto normal es solo un salto visual y el párrafo se mantiene entero
        if len(lineas) > 1 and sum(1 for l in lineas if PAR_RE.match(l)) * 2 >= len(lineas):
            out += lineas
        else:
            out.append(' '.join(lineas))
    return [re.sub(r'\s+', ' ', p).strip() for p in out if p and p.strip()]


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
    leer, temporal = origen, None
    if os.path.splitext(origen)[1].lower() in ('.heic', '.heif'):   # fotos de iPhone
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
        except ImportError:
            if not shutil.which('heif-convert'):
                aviso.add(f'foto {os.path.basename(origen)} en HEIC (iPhone) no importada: '
                          'instala libheif-examples (sudo apt install libheif-examples)')
                return None
            temporal = destino + '.heic.jpg'
            subprocess.run(['heif-convert', origen, temporal], capture_output=True, timeout=180)
            candidatos = sorted(glob.glob(destino + '.heic*.jpg'))
            if not candidatos:
                aviso.add(f'no se pudo convertir la foto HEIC {os.path.basename(origen)}')
                return None
            leer = candidatos[0]
    try:
        with Image.open(leer) as im:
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
    finally:
        if temporal:
            for t in glob.glob(destino + '.heic*.jpg'):
                os.remove(t)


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


def descomprimir(ruta, destino, aviso):
    """Extrae un .zip (sin salir de la carpeta de destino) o un .rar/.7z (con 7z o unrar)."""
    nombre = os.path.basename(ruta)
    os.makedirs(destino, exist_ok=True)
    raiz = os.path.realpath(destino) + os.sep
    try:
        if ruta.lower().endswith('.zip'):
            with zipfile.ZipFile(ruta) as z:
                for info in z.infolist():
                    salida = os.path.realpath(os.path.join(destino, info.filename))
                    if info.is_dir() or not salida.startswith(raiz):
                        continue
                    os.makedirs(os.path.dirname(salida), exist_ok=True)
                    with z.open(info) as origen, open(salida, 'wb') as fin:
                        shutil.copyfileobj(origen, fin)
            return True
        comandos = []
        if ruta.lower().endswith('.rar'):
            comandos += [[exe, 'x', '-o+', '-y', ruta, destino + os.sep] for exe in ('unrar', 'unrar-free', 'unar')
                         if shutil.which(exe)][:1]
        comandos += [[exe, 'x', '-y', f'-o{destino}', ruta] for exe in ('7z', '7zz', '7za') if shutil.which(exe)][:1]
        for cmd in comandos:
            if cmd[0] == 'unar':
                cmd = ['unar', '-f', '-o', destino, ruta]
            if subprocess.run(cmd, capture_output=True, timeout=900).returncode == 0:
                return True
        aviso.add(f'no se puede abrir {nombre}: instala unrar (sudo apt install unrar) o descomprímelo a mano')
    except Exception as e:  # noqa: BLE001
        aviso.add(f'no se pudo descomprimir {nombre}: {e}')
    return False


def huella(ruta):
    h = hashlib.md5()
    with open(ruta, 'rb') as f:
        for bloque in iter(lambda: f.read(1 << 20), b''):
            h.update(bloque)
    return h.hexdigest()


def tipo_lugar(texto):
    """'ciudad', 'pais' o None. Acepta «Braga (Portugal)»."""
    k = norm(re.sub(r'\(.*?\)', '', texto or '')).strip(' .,')
    if k in CIUDADES:
        return 'ciudad'
    if k in PAISES:
        return 'pais'
    return None


def partes_carpeta(carpeta, aviso):
    """Nombre de la carpeta → (ciudad, país, nombre). Formatos vistos en el Drive:
    «Braga - Hamza», «Polonia - Hallar», «Jesus Vega - Sofia - BG», «Guillermo (Sofia - Bulgaria)»,
    «Hanna Bulgaria», «Veliko . Alvaro Illana», «Laura Perez» (solo el nombre)."""
    texto = re.sub(r'\s+', ' ', carpeta).strip()
    partes = []
    m = re.match(r'^(.*?)\((.*)\)\s*$', texto)
    if m and any(tipo_lugar(x) for x in re.split(r'\s*[-,/]\s*', m.group(2))):
        partes = [m.group(1).strip()] + [x.strip() for x in re.split(r'\s*[-,/]\s*', m.group(2)) if x.strip()]
    else:
        texto = re.sub(r'\s*\((?:[^)]*)\)\s*', ' ', texto).strip()   # «(2º erasmus)»
        partes = [p.strip() for p in re.split(r'\s+[-–—.]\s+|\s*_\s*-\s*', texto) if p.strip()]
    if len(partes) == 1:
        # «Hanna Bulgaria», «Miguel Finlandia»: un lugar pegado al principio o al final del nombre
        palabras = partes[0].split(' ')
        if len(palabras) > 1 and len(palabras[-1]) > 3 and tipo_lugar(palabras[-1]):
            partes = [' '.join(palabras[:-1]), palabras[-1]]
        elif len(palabras) > 1 and len(palabras[0]) > 3 and tipo_lugar(palabras[0]):
            partes = [palabras[0], ' '.join(palabras[1:])]
    ciudad = next((p for p in partes if tipo_lugar(p) == 'ciudad'), '')
    pais = next((p for p in partes if tipo_lugar(p) == 'pais'), '')
    nombre = ' '.join(p for p in partes if not tipo_lugar(p))
    if not ciudad and not pais and len(partes) > 1:
        # Convención del Drive: «Destino - Nombre»
        ciudad, nombre = partes[0], ' '.join(partes[1:])
        aviso.add(f'destino «{ciudad}» tomado del nombre de la carpeta (no está en la tabla de ciudades)')
    return ciudad, pais, nombre


def separar_destino(valor):
    """«Olomouc, República Checa» / «Bari (Italia)» / «Bulgaria (Sofia)» / «Estambul, Turquía.» → (ciudad, país).
    Una ciudad que no está en la tabla se devuelve igualmente (se buscará en OpenStreetMap)."""
    v = re.sub(r'\s+', ' ', valor or '').strip(' .;')
    m = re.match(r'^(.*?)\s*\((.*?)\)', v)
    partes = [m.group(1), m.group(2)] if m else (v.rsplit(',', 1) if ',' in v else [v])
    partes = [x.strip(' .') for x in partes if x.strip(' .')]
    ciudad = next((x for x in partes if tipo_lugar(x) == 'ciudad'), '')
    pais = next((x for x in partes if tipo_lugar(x) == 'pais'), '')
    if not ciudad and partes and not tipo_lugar(partes[0]) and norm(partes[0]) not in NO_DESTINO \
            and len(partes[0].split()) <= 4:
        ciudad = partes[0]
    return ciudad, pais


PAR_RE = re.compile(r'^\s*([A-Za-zÁÉÍÓÚÜÑáéíóúüñ][^:]{1,48}?)\s*:\s*(.+)$')
# Corte antes de una etiqueta de formulario en mitad de un párrafo: « Universidad de destino: »
SEGMENTO_RE = re.compile(r'\s+(?=[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?: (?:[a-záéíóúñ/]+|[A-Z]{2,})){0,4}:\s)')


def analizar_doc(ruta, aviso):
    """Texto de un documento, sus pares «Clave: valor» (si es tipo formulario) y sus líneas con datos personales."""
    try:
        parrafos = extraer_texto(ruta)
    except Exception as e:  # noqa: BLE001
        aviso.add(f'no se pudo leer {os.path.basename(ruta)}: {e}')
        parrafos = []
    pares, sensibles, formulario = [], set(), set()
    for i, p in enumerate(parrafos):
        # Un párrafo puede llevar varios campos seguidos («Ciudad: Bari Universidad de destino: ...»)
        trozos = SEGMENTO_RE.split(p)
        if all(PAR_RE.match(t) and len(PAR_RE.match(t).group(1).split()) <= 5 for t in trozos):
            formulario.add(i)   # párrafo solo de campos: se quita del texto si se usa como metadato
        for trozo in trozos:
            m = PAR_RE.match(trozo)
            # Solo etiquetas cortas tipo formulario («Universidad de destino: ...»), no frases con dos puntos
            if not m or len(m.group(2)) > 200 or len(m.group(1).split()) > 5:
                continue
            clave = norm(m.group(1))
            if any(re.search(r'\b' + s + r'\b', clave) for s in CLAVES_SENSIBLES):
                sensibles.add(i)
            else:
                pares.append([i, m.group(1).strip(), m.group(2).strip(' .;')])
    return {'ruta': ruta, 'parrafos': parrafos, 'pares': pares, 'sensibles': sensibles, 'formulario': formulario,
            'palabras': sum(len(p.split()) for p in parrafos)}


class Datos:
    """Dato de la encuesta y, si no está, de los documentos tipo formulario."""

    def __init__(self, encuesta, docs):
        self.enc = encuesta
        self.docs = docs
        self.usados = set()  # (ruta, índice de párrafo) ya convertidos en metadatos

    EXCLUIR = ('origen', 'nacimiento', 'nacionalidad', 'residencia', 'procedencia', 'domicilio', 'casa')

    def get(self, *claves, exacta=False):
        v = campo(self.enc, *claves)
        if v:
            return v
        for clave in claves:
            for d in self.docs:
                for i, k, valor in d['pares']:
                    nk = norm(k)
                    if any(x in nk for x in self.EXCLUIR):
                        continue
                    if (nk == norm(clave)) if exacta else (norm(clave) in nk):
                        if i in d['formulario']:
                            self.usados.add((d['ruta'], i))
                        return valor
        return ''


def ciudad_en_texto(texto, pais):
    """Ciudad (de la tabla) del título del testimonio o, si no, la más mencionada en el texto
    (del país indicado si se conoce). Los viajes a otras ciudades no deben ganar al destino."""
    def candidatas(k_pais):
        return [(k, v) for k, v in CIUDADES.items() if not k_pais or norm(v[1]) == norm(k_pais)]
    for linea in [l for l in (texto or '').split('\n') if l.strip()][:2]:
        lt = ' ' + norm(linea) + ' '
        en_titulo = {v[0] for k, v in candidatas(pais) if re.search(r'(?<![a-z])' + re.escape(k) + r'(?![a-z])', lt)}
        if len(en_titulo) == 1:
            return en_titulo.pop()
    t = ' ' + norm(texto) + ' '
    inicio = t[:300]
    cuenta = {}
    for k, (nombre, p, _lat, _lon) in CIUDADES.items():
        if pais and norm(p) != norm(pais):
            continue
        patron = r'(?<![a-z])' + re.escape(k) + r'(?![a-z])'
        n = len(re.findall(patron, t)) + 5 * len(re.findall(patron, inicio))
        if n:
            cuenta[nombre] = cuenta.get(nombre, 0) + n
    return max(cuenta, key=cuenta.get) if cuenta else None


CURSO_TXT_RE = re.compile(r'(?<!\d)(20[0-3]\d)\s*[/\-–]\s*(20[0-3]\d|[0-3]\d)(?!\d)')
FECHA_NOMBRE_RE = re.compile(r'(?<!\d)(20[0-3]\d)[-_]?(0[1-9]|1[0-2])[-_]?([0-2]\d|3[01])(?!\d)')


CURSO_CORTO_RE = re.compile(r'(?:curso|erasmus|ano)\W+(?:\w+\W+){0,3}?(\d{2})\s*[/\-–]\s*(\d{2})(?!\d)')


def curso_en_texto(texto):
    for m in CURSO_TXT_RE.finditer(texto or ''):
        a, b = int(m.group(1)), int(m.group(2))
        b += 2000 if b < 100 else 0
        if b == a + 1:
            return f'{a}-{b}'
    for m in CURSO_CORTO_RE.finditer(norm(texto)):   # «Erasmus en Sofía 18/19»
        a, b = int(m.group(1)), int(m.group(2))
        if b == a + 1 and 5 <= a <= 40:
            return f'20{a:02d}-20{b:02d}'
    return ''


def fecha_foto(ruta):
    """(año, mes) de una foto: EXIF (antes de borrarlo) o nombre tipo IMG_20171027_...."""
    try:
        from PIL import Image
        with Image.open(ruta) as im:
            exif = im.getexif()
            v = exif.get_ifd(0x8769).get(36867) or exif.get(306)
            m = re.match(r'(\d{4}):(\d{2})', str(v or ''))
            if m and 2008 <= int(m.group(1)) <= datetime.now().year:   # fuera de eso: cámara sin fecha bien puesta
                return int(m.group(1)), int(m.group(2))
    except Exception:  # noqa: BLE001
        pass
    m = FECHA_NOMBRE_RE.search(os.path.basename(ruta))
    return (int(m.group(1)), int(m.group(2))) if m and 2008 <= int(m.group(1)) <= datetime.now().year else None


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
    r"(?:[ \t]+(?:[A-ZÁÉÍÓÚÀ-Ý][\w'’.\-]*|de|del|do|da|dos|das|di|degli|della|delle|of|du|des|der|zu|in|im|e|i|w|we|y|and)){1,7})")


FIN_UNI = {'de', 'del', 'do', 'da', 'di', 'of', 'du', 'des', 'der', 'y', 'and', 'e', 'i', 'w', 'in', 'im', 'zu',
           'sobre', 'antes', 'el', 'la', 'no', 'como', 'que', 'en', 'students', 'student', 'erasmus', 'pero'}


def universidad_en_texto(texto):
    for m in UNI_RE.finditer(texto or ''):
        palabras = m.group(1).split()
        while palabras and (norm(palabras[-1]) in FIN_UNI or len(palabras[-1]) == 1):
            palabras.pop()
        u = ' '.join(palabras).strip(' .,')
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


def es_nombre_completo(t, nombre):
    """«Guillermo Rodríguez Sánchez» como primera línea cuando la carpeta solo dice «Guillermo»."""
    palabras = t.replace(',', ' ').split()
    tokens = set(norm(nombre).split())
    return 2 <= len(palabras) <= 5 and all(w[:1].isupper() for w in palabras if norm(w) not in PARTICULAS) \
        and tokens and tokens <= {norm(w) for w in palabras} and len(palabras) > len(tokens)


def titulo_de(parrafos, nombre, ciudad, pais):
    """(título, resto). Descarta títulos genéricos como «EXPERIENCIA ERASMUS» o el propio nombre."""
    if not parrafos:
        return '', parrafos
    t = parrafos[0]
    if len(t) > 140 or len(t.split()) > 14 or t.rstrip().endswith('.') or PAR_RE.match(t) or UNI_RE.match(t):
        return '', parrafos
    palabras = {w for w in re.findall(r'\w+', norm(t)) if not w.isdigit() and not re.fullmatch(r'\d+[ao]', w)}
    tokens_nombre = set(norm(formato_nombre(nombre).replace(',', ' ')).split())
    lugar = set(norm(ciudad).split()) | set(norm(pais).split()) | \
        {k for k, v in CIUDADES.items() if v[0] == ciudad}            # «Bologna» = «Bolonia»
    resto = palabras - TITULO_GENERICO - tokens_nombre - lugar
    # Genérico: «EXPERIENCIA ERASMUS», «Experiencia erasmus bologna, Italia» o el propio nombre del estudiante
    if not resto or (len(palabras & tokens_nombre) >= 2 and len(resto) <= 1) or re.fullmatch(r'[\d\W]*', t):
        return '', parrafos[1:]
    t = t.rstrip(' :')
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
    # Fotos o documentos dentro de un .zip/.rar: se descomprimen aparte y se usan como el resto
    for f in [f for f in ficheros if os.path.splitext(f)[1].lower() in ARCHIVOS]:
        destino_zip = os.path.join(trabajo, '_extraido', nombre_seguro(reg['carpeta'] or 'encuesta'),
                                   nombre_seguro(os.path.basename(f)))
        if descomprimir(f, destino_zip, aviso):
            ficheros.remove(f)
            ficheros += ficheros_de(destino_zip)
            aviso.add(f'descomprimido {os.path.basename(f)}')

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
    if not docs and not fotos and not videos:
        return None, aviso + ['carpeta sin documentos, fotos ni vídeos: se omite']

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
    # El testimonio primero: su título y su primera frase cuentan más para saber la ciudad
    texto_total = '\n'.join(p for i in ([testimonio] if testimonio else []) + [i for i in infos if i is not testimonio]
                            for p in i['parrafos'])

    # --- Nombre (lo único personal que se publica)
    ciudad_carpeta, pais_carpeta, nombre_carpeta = partes_carpeta(reg['carpeta'], aviso) if reg['carpeta'] \
        else ('', '', '')
    nombre_form = datos.get('nombre y apellidos', 'nombre completo') or \
        datos.get('nombre', 'alumno', 'alumna', 'estudiante', 'nombre del alumno', 'nombre del estudiante',
                  exacta=True)
    nombre = nombre_form or nombre_carpeta
    autor = formato_nombre(nombre)
    if not autor:
        aviso.add('sin nombre del estudiante')

    # --- Destino: formulario y carpeta (mejor lo que está en la tabla de ciudades); si no, el texto
    ciudad_form, pais_form = separar_destino(
        datos.get('ciudad de destino', 'ciudad destino', 'ciudad') or
        datos.get('destino', 'lugar de destino', 'localidad', exacta=True))
    _, pais_valor = separar_destino(datos.get('pais de destino', 'país de destino', 'pais', 'país'))
    conocidas = [c for c in (ciudad_form, ciudad_carpeta) if c and tipo_lugar(c) == 'ciudad']
    ciudad = conocidas[0] if conocidas else (ciudad_carpeta or ciudad_form)
    pais = pais_form or pais_valor or pais_carpeta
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
    if parrafos and not nombre_form and es_nombre_completo(parrafos[0], nombre):
        nombre = parrafos[0].replace(',', ' ').strip()     # la carpeta solo traía el nombre de pila
        autor = formato_nombre(nombre)
        parrafos = parrafos[1:]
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
        titulo = f'Mi Erasmus en {lugar_txt}' + (f' ({curso})' if curso else '')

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
        'huella': hashlib.md5(norm(' '.join(texto_limpio)).encode()).hexdigest()
        if sum(len(p.split()) for p in texto_limpio) >= 60 else None,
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

    # El mismo testimonio en dos carpetas (estudiante subido dos veces): se importa la carpeta más completa
    por_huella = {}
    for exp in experiencias:
        if exp.get('huella'):
            por_huella.setdefault(exp['huella'], []).append(exp)
    for grupo in por_huella.values():
        if len(grupo) > 1:
            grupo.sort(key=lambda e: -len(e['ficheros']))
            for e in grupo[1:]:
                experiencias.remove(e)
                motivo = f'mismo testimonio que la carpeta «{grupo[0]["carpeta"]}» (se importa esa, que está más completa)'
                print(f'  = {e["carpeta"]}: {motivo}')
                informe.append({'carpeta': e['carpeta'], 'titulo': e['titulo'], 'autor': e['autor'],
                                'destino': e['destino'], 'ficheros': len(e['ficheros']), 'estado': 'OMITIDA',
                                'avisos': motivo})

    # Mismo estudiante y mismo destino en dos carpetas con textos distintos: se avisa para revisarlo
    vistos = {}
    for exp in experiencias:
        clave = (norm(exp['autor']), norm(exp['destino']))
        if exp['autor'] and clave in vistos:
            exp['avisos'].add(f'¿duplicada? mismo estudiante y destino que la carpeta «{vistos[clave]}»')
        vistos.setdefault(clave, exp['carpeta'])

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
