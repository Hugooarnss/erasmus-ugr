#!/bin/bash
# =============================================================================
#  Instala (o actualiza) la configuración del Repositorio de Experiencias
#  Erasmus en DSpace 9.4. Se puede ejecutar tantas veces como haga falta.
#
#  Uso:   bash instalar-backend.sh            (DSpace instalado en /dspace)
#         DSPACE=/otra/ruta bash instalar-backend.sh
#
#  Hace copia de seguridad de todo lo que sustituye en
#  /dspace/config/backup-erasmus-FECHA
# =============================================================================
set -e

DSPACE="${DSPACE:-/dspace}"
SRC="$(cd "$(dirname "$0")" && pwd)/config"
BK="$DSPACE/config/backup-erasmus-$(date +%Y%m%d-%H%M%S)"

if [ ! -x "$DSPACE/bin/dspace" ]; then
  echo "No encuentro $DSPACE/bin/dspace. Indica la ruta con: DSPACE=/ruta bash $0"
  exit 1
fi

echo "==> Copia de seguridad en $BK"
mkdir -p "$BK/spring/api"
cp "$DSPACE/config/submission-forms.xml" "$DSPACE/config/item-submission.xml" \
   "$DSPACE/config/default.license" "$DSPACE/config/local.cfg" "$BK/"
cp "$DSPACE/config/spring/api/discovery.xml" "$BK/spring/api/"

echo "==> Formularios de envío, proceso de envío, licencia, filtros y ordenaciones"
cp "$SRC/submission-forms.xml" "$SRC/item-submission.xml" "$SRC/default.license" "$DSPACE/config/"
cp "$SRC/spring/api/discovery.xml" "$DSPACE/config/spring/api/"

echo "==> Vocabularios controlados (ISCED-F 2013 y temas)"
cp "$SRC/controlled-vocabularies/isced.xml" "$SRC/controlled-vocabularies/temaserasmus.xml" \
   "$DSPACE/config/controlled-vocabularies/"

echo "==> Ajustes en local.cfg"
python3 - "$DSPACE/config/local.cfg" "$SRC/local.cfg.erasmus" << 'PYEOF'
import re, sys
cfg_path, block_path = sys.argv[1], sys.argv[2]
cfg = open(cfg_path, encoding='utf-8').read()
block = open(block_path, encoding='utf-8').read()

# 1) Quitar el bloque Erasmus de una instalación anterior (con o sin marcas de fin)
cfg = re.sub(r'\n?# >>> ERASMUS-UGR INICIO.*?# <<< ERASMUS-UGR FIN\n?', '\n', cfg, flags=re.S)
cfg = re.sub(r'\n?#-+#\n#  REPOSITORIO DE EXPERIENCIAS ERASMUS \(UGR\).*?webui\.browse\.vocabularies\.disabled = srsc\n?', '\n', cfg, flags=re.S)

# 2) Comentar valores previos de las mismas propiedades para que no queden duplicadas
props = set(re.findall(r'^([\w.]+)\s*=', block, flags=re.M))
def comment(m):
    return '# (sustituido por la config Erasmus) ' + m.group(0)
for p in props:
    cfg = re.sub(r'^' + re.escape(p) + r'\s*=.*$', comment, cfg, flags=re.M)

# 3) Añadir el bloque actual al final
cfg = cfg.rstrip('\n') + '\n' + block
open(cfg_path, 'w', encoding='utf-8').write(cfg)
print('    local.cfg actualizado (' + str(len(props)) + ' propiedades)')
PYEOF

echo "==> Esquema de metadatos 'erasmus' (los campos que ya existen se respetan)"
cp "$SRC/registries/erasmus-types.xml" "$DSPACE/config/registries/"
"$DSPACE/bin/dspace" registry-loader -metadata "$DSPACE/config/registries/erasmus-types.xml"

echo
echo "Listo. Ahora:"
echo "  1) Reinicia el backend (pkill -f server-boot.jar y vuelve a lanzarlo)."
echo "  2) Cuando responda la API, reindexa:  $DSPACE/bin/dspace index-discovery -b"
echo
echo "Si algo falla, restaura la copia:  cp -r $BK/* $DSPACE/config/"
