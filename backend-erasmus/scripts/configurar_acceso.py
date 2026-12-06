#!/usr/bin/env python3
"""
Acceso restringido del Repositorio de Experiencias Erasmus (UGR).

Lo que hace (se puede ejecutar tantas veces como se quiera):
  1. Crea los grupos:
       - "Comunidad Erasmus UGR": estudiantes y personal del centro. Pueden consultar
         el repositorio y enviar su experiencia con el formulario.
       - "Revisores Erasmus": revisan los envíos antes de publicarlos.
  2. Crea los usuarios de demostración de usuarios_demo.csv y los mete en su grupo.
  3. Crea la comunidad "Experiencias Erasmus" si no existe.
  4. En la comunidad y en todas sus colecciones (una por país):
       - quita el acceso anónimo y da lectura solo a "Comunidad Erasmus UGR",
       - hace que los ítems y ficheros nuevos hereden esa lectura restringida,
       - permite enviar experiencias a "Comunidad Erasmus UGR",
       - añade un paso de revisión con el grupo "Revisores Erasmus".
  5. Aplica la misma lectura restringida a los ítems que ya existan.
  6. Reindexa la búsqueda para que los permisos nuevos se apliquen ya.

Uso:
  python3 configurar_acceso.py --admin TU_EMAIL_ADMIN
  (pide la contraseña; también puede ir en la variable DSPACE_ADMIN_PASSWORD)
"""
import argparse
import csv
import getpass
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dspace_rest import DSpaceREST  # noqa: E402

COMUNIDAD = 'Experiencias Erasmus'
COMUNIDAD_DESC = ('Experiencias Erasmus de estudiantes egresados del centro: testimonios, encuestas de '
                  'satisfacción, fotografías y vídeos, organizados por país de destino.')
GRUPO_LECTORES = 'Comunidad Erasmus UGR'
GRUPO_LECTORES_DESC = 'Estudiantes y personal del centro con acceso al repositorio de experiencias Erasmus.'
GRUPO_REVISORES = 'Revisores Erasmus'
GRUPO_REVISORES_DESC = 'Coordinación Erasmus: revisa y publica las experiencias enviadas por los estudiantes.'

LECTURA_COLECCION = ['READ', 'DEFAULT_ITEM_READ', 'DEFAULT_BITSTREAM_READ']


def preparar_grupos(api):
    lectores, nuevo = api.ensure_group(GRUPO_LECTORES, GRUPO_LECTORES_DESC)
    print(f'  {"Creado" if nuevo else "Ya existe"} el grupo «{GRUPO_LECTORES}»')
    revisores, nuevo = api.ensure_group(GRUPO_REVISORES, GRUPO_REVISORES_DESC)
    print(f'  {"Creado" if nuevo else "Ya existe"} el grupo «{GRUPO_REVISORES}»')
    # Los revisores también tienen que poder leer el repositorio
    api.add_subgroup(lectores['id'], revisores['id'])
    return lectores['id'], revisores['id']


def proteger_coleccion(api, coleccion, lectores_id, revisores_id, revision=True):
    """Lectura restringida + envío para la comunidad + paso de revisión. Lo usa también el ETL."""
    quitadas, creadas = api.restrict(coleccion['id'], lectores_id, LECTURA_COLECCION + ['ADD'])
    linea = f'  · {coleccion["name"]}: {quitadas} permisos anónimos quitados, {creadas} permisos añadidos'
    if revision:
        grupo = api.ensure_workflow_group(coleccion['id'], 'reviewer')
        if api.add_subgroup(grupo['id'], revisores_id):
            linea += ', revisión activada'
    print(linea)


def proteger_items(api, coleccion, lectores_id):
    n = 0
    for item in api.items_in(coleccion['id']):
        api.restrict(item['id'], lectores_id, ['READ'])
        for bundle in api.bundles_of(item['id']):
            api.restrict(bundle['id'], lectores_id, ['READ'])
            for bs in api.bitstreams_of(bundle['id']):
                api.restrict(bs['id'], lectores_id, ['READ'])
        n += 1
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--admin', required=True, help='correo del administrador de DSpace')
    ap.add_argument('--servidor', default='http://localhost:8080/server', help='URL del backend (dspace.server.url)')
    ap.add_argument('--usuarios', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'usuarios_demo.csv'),
                    help='CSV con los usuarios de demostración')
    ap.add_argument('--sin-revision', action='store_true', help='publicar los envíos sin paso de revisión')
    ap.add_argument('--dspace', default='/dspace', help='carpeta de instalación de DSpace (para reindexar)')
    ap.add_argument('--no-reindexar', action='store_true')
    ap.add_argument('-v', '--verbose', action='store_true')
    args = ap.parse_args()

    password = os.environ.get('DSPACE_ADMIN_PASSWORD') or getpass.getpass(f'Contraseña de {args.admin}: ')
    api = DSpaceREST(args.servidor, verbose=args.verbose)
    api.login(args.admin, password)
    print(f'Sesión iniciada en {args.servidor} como {args.admin}\n')

    print('1) Grupos')
    lectores_id, revisores_id = preparar_grupos(api)

    print('\n2) Usuarios de demostración')
    admin = api.find_eperson(args.admin)
    if admin:
        api.add_member(revisores_id, admin['id'])  # el administrador también revisa
    with open(args.usuarios, encoding='utf-8') as f:
        for row in csv.DictReader(f):
            persona, nuevo = api.ensure_eperson(row['email'].strip(), row['nombre'].strip(),
                                                row['apellidos'].strip(), row['contrasena'].strip())
            grupo = revisores_id if row.get('rol', '').strip() == 'revisor' else lectores_id
            api.add_member(grupo, persona['id'])
            print(f'  {"Creado " if nuevo else "Ya existe"} {row["email"]:<36} ({row.get("rol", "estudiante")})')

    print(f'\n3) Comunidad «{COMUNIDAD}»')
    comunidad, nuevo = api.ensure_community(COMUNIDAD, COMUNIDAD_DESC)
    print(f'  {"Creada" if nuevo else "Ya existe"} (handle {comunidad.get("handle")})')
    quitadas, _ = api.restrict(comunidad['id'], lectores_id, ['READ'])
    print(f'  Lectura restringida a «{GRUPO_LECTORES}» ({quitadas} permisos anónimos quitados)')

    print('\n4) Colecciones')
    colecciones = api.collections_of(comunidad['id'])
    if not colecciones:
        print('  (todavía no hay colecciones: el ETL las crea, una por país, ya protegidas)')
    total_items = 0
    for col in colecciones:
        proteger_coleccion(api, col, lectores_id, revisores_id, revision=not args.sin_revision)
        total_items += proteger_items(api, col, lectores_id)
    if total_items:
        print(f'  Lectura restringida aplicada también a {total_items} ítems existentes')

    if not args.no_reindexar and os.path.exists(os.path.join(args.dspace, 'bin', 'dspace')):
        print('\n5) Reindexando la búsqueda (puede tardar un minuto)...')
        subprocess.run([os.path.join(args.dspace, 'bin', 'dspace'), 'index-discovery', '-b'], check=False)

    print('\nListo. Sin iniciar sesión el repositorio no muestra ninguna experiencia.')
    print('Usuarios de demostración: ver', args.usuarios)


if __name__ == '__main__':
    main()
