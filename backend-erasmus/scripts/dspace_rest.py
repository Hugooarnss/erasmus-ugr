"""
Cliente mínimo de la API REST de DSpace 9 (solo biblioteca estándar de Python).

Lo usan configurar_acceso.py y etl_erasmus.py. Se encarga de:
  - el token CSRF (cabecera DSPACE-XSRF-TOKEN + cookie DSPACE-XSRF-COOKIE),
  - el inicio de sesión (Authorization: Bearer ...),
  - las operaciones que necesita el repositorio Erasmus: grupos, usuarios,
    comunidades, colecciones y políticas de acceso.
"""
import json
import urllib.error
import urllib.parse
import urllib.request

ANONYMOUS = 'Anonymous'


class DSpaceError(Exception):
    def __init__(self, method, url, status, body):
        self.status = status
        try:
            detail = json.loads(body).get('message', '')
        except Exception:
            detail = (body or b'')[:300].decode('utf-8', 'replace') if isinstance(body, bytes) else str(body)[:300]
        super().__init__(f'{method} {url} -> HTTP {status}: {detail}')


class DSpaceREST:
    def __init__(self, server_url='http://localhost:8080/server', verbose=False):
        self.server = server_url.rstrip('/')
        self.api = self.server + '/api'
        self.verbose = verbose
        self.csrf = None
        self.auth = None
        self.cookies = {}

    # ------------------------------------------------------------------ HTTP
    def request(self, method, path, data=None, content_type=None, params=None):
        url = path if path.startswith('http') else self.api + path
        if params:
            url += ('&' if '?' in url else '?') + urllib.parse.urlencode(params)
        headers = {'Accept': 'application/json'}
        if self.csrf:
            headers['X-XSRF-TOKEN'] = self.csrf
        if self.auth:
            headers['Authorization'] = self.auth
        if self.cookies:
            headers['Cookie'] = '; '.join(f'{k}={v}' for k, v in self.cookies.items())
        body = None
        if data is not None:
            if isinstance(data, (dict, list)):
                body = json.dumps(data).encode('utf-8')
                content_type = content_type or 'application/json'
            elif isinstance(data, str):
                body = data.encode('utf-8')
            else:
                body = data
            headers['Content-Type'] = content_type or 'application/json'
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        if self.verbose:
            print(f'      {method} {url}')
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                status, raw, hdrs = resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as e:
            status, raw, hdrs = e.code, e.read(), e.headers
        except urllib.error.URLError as e:
            raise SystemExit(f'No puedo conectar con {self.server} ({e.reason}). ¿Está arrancado el backend?')

        # DSpace renueva el token CSRF en cualquier respuesta
        token = hdrs.get('DSPACE-XSRF-TOKEN')
        if token:
            self.csrf = token
        for cookie in hdrs.get_all('Set-Cookie') or []:
            name, _, rest = cookie.partition('=')
            self.cookies[name.strip()] = rest.split(';', 1)[0]
        if hdrs.get('Authorization'):
            self.auth = hdrs.get('Authorization')

        if status >= 400:
            raise DSpaceError(method, url, status, raw)
        if raw and 'json' in (hdrs.get('Content-Type') or ''):
            return status, json.loads(raw)
        return status, None

    def get(self, path, **params):
        return self.request('GET', path, params=params or None)[1]

    def post(self, path, data=None, content_type=None, **params):
        return self.request('POST', path, data=data, content_type=content_type, params=params or None)[1]

    def delete(self, path):
        return self.request('DELETE', path)[1]

    def all_pages(self, path, embedded_key, **params):
        """Recorre todas las páginas de un listado y devuelve los elementos."""
        page, out = 0, []
        while True:
            res = self.get(path, page=page, size=100, **params) or {}
            out.extend(res.get('_embedded', {}).get(embedded_key, []))
            info = res.get('page', {})
            if page + 1 >= info.get('totalPages', 1):
                return out
            page += 1

    # ----------------------------------------------------------------- Sesión
    def login(self, email, password):
        try:
            self.request('GET', '/authn/status')  # obtiene el token CSRF
        except DSpaceError as e:
            raise SystemExit(
                f'En {self.server} no está respondiendo DSpace (HTTP {e.status}).\n'
                f'Comprueba quién ocupa el puerto (sudo ss -lptn "sport = :8080"), arranca el backend\n'
                f'y verifica que curl {self.api} devuelve el JSON de DSpace antes de repetir.')
        self.request('POST', '/authn/login',
                     data=urllib.parse.urlencode({'user': email, 'password': password}),
                     content_type='application/x-www-form-urlencoded')
        status = self.get('/authn/status')
        if not status or not status.get('authenticated'):
            raise SystemExit('No se ha podido iniciar sesión. Revisa el correo y la contraseña del administrador.')
        return status

    # ------------------------------------------------------ Usuarios y grupos
    def find_group(self, name):
        for g in self.all_pages('/eperson/groups/search/byMetadata', 'groups', query=name):
            if g.get('name') == name:
                return g
        return None

    def ensure_group(self, name, description=''):
        g = self.find_group(name)
        if g:
            return g, False
        body = {'name': name, 'metadata': {}}
        if description:
            body['metadata']['dc.description'] = [{'value': description}]
        return self.post('/eperson/groups', body), True

    def find_eperson(self, email):
        try:
            return self.get('/eperson/epersons/search/byEmail', email=email)
        except DSpaceError as e:
            if e.status == 404:
                return None
            raise

    def ensure_eperson(self, email, firstname, lastname, password):
        p = self.find_eperson(email)
        if p:
            return p, False
        body = {
            'email': email,
            'canLogIn': True,
            'requireCertificate': False,
            'password': password,
            'metadata': {
                'eperson.firstname': [{'value': firstname}],
                'eperson.lastname': [{'value': lastname}],
                'eperson.language': [{'value': 'es'}],
            },
        }
        return self.post('/eperson/epersons', body), True

    def group_member_ids(self, group_uuid):
        return {p['id'] for p in self.all_pages(f'/eperson/groups/{group_uuid}/epersons', 'epersons')}

    def subgroup_ids(self, group_uuid):
        return {g['id'] for g in self.all_pages(f'/eperson/groups/{group_uuid}/subgroups', 'subgroups')}

    def add_member(self, group_uuid, eperson_uuid):
        if eperson_uuid in self.group_member_ids(group_uuid):
            return False
        self.post(f'/eperson/groups/{group_uuid}/epersons',
                  f'{self.api}/eperson/epersons/{eperson_uuid}', content_type='text/uri-list')
        return True

    def add_subgroup(self, parent_uuid, child_uuid):
        if child_uuid in self.subgroup_ids(parent_uuid):
            return False
        self.post(f'/eperson/groups/{parent_uuid}/subgroups',
                  f'{self.api}/eperson/groups/{child_uuid}', content_type='text/uri-list')
        return True

    # ------------------------------------------------- Comunidades y colecciones
    def top_communities(self):
        return self.all_pages('/core/communities/search/top', 'communities')

    def find_top_community(self, name):
        for c in self.top_communities():
            if c.get('name') == name:
                return c
        return None

    def ensure_community(self, name, description=''):
        c = self.find_top_community(name)
        if c:
            return c, False
        md = {'dc.title': [{'value': name}]}
        if description:
            md['dc.description.abstract'] = [{'value': description}]
        return self.post('/core/communities', {'metadata': md}), True

    def collections_of(self, community_uuid):
        return self.all_pages(f'/core/communities/{community_uuid}/collections', 'collections')

    def ensure_collection(self, community_uuid, name, description=''):
        for c in self.collections_of(community_uuid):
            if c.get('name') == name:
                return c, False
        md = {'dc.title': [{'value': name}]}
        if description:
            md['dc.description.abstract'] = [{'value': description}]
        return self.post('/core/collections', {'metadata': md}, parent=community_uuid), True

    def ensure_workflow_group(self, collection_uuid, role='reviewer'):
        """Devuelve el grupo del paso de revisión de la colección (lo crea si no existe)."""
        try:
            g = self.get(f'/core/collections/{collection_uuid}/workflowGroups/{role}')
        except DSpaceError as e:
            if e.status != 404:
                raise
            g = None
        if g:
            return g
        return self.post(f'/core/collections/{collection_uuid}/workflowGroups/{role}',
                         {'metadata': {'dc.description': [{'value': 'Revisión de experiencias Erasmus'}]}})

    # ------------------------------------------------------ Políticas de acceso
    def policies(self, resource_uuid, action=None):
        params = {'uuid': resource_uuid, 'embed': 'group'}
        if action:
            params['action'] = action
        out = []
        for p in self.all_pages('/authz/resourcepolicies/search/resource', 'resourcepolicies', **params):
            group = (p.get('_embedded') or {}).get('group')
            if group is None and p.get('_links', {}).get('group'):
                try:
                    group = self.get(p['_links']['group']['href'])
                except DSpaceError:
                    group = None
            p['_group'] = group or {}
            out.append(p)
        return out

    def restrict(self, resource_uuid, group_uuid, actions):
        """Para cada acción: quita la política del grupo Anonymous y garantiza una para group_uuid.
        Devuelve (políticas anónimas quitadas, políticas creadas)."""
        removed = created = 0
        for action in actions:
            pols = self.policies(resource_uuid, action)
            for p in pols:
                if p['_group'].get('name') == ANONYMOUS:
                    self.delete(f'/authz/resourcepolicies/{p["id"]}')
                    removed += 1
            if not any(p['_group'].get('id') == group_uuid for p in pols):
                self.post('/authz/resourcepolicies',
                          {'action': action, 'policyType': 'TYPE_CUSTOM', 'name': None, 'description': None,
                           'startDate': None, 'endDate': None, 'type': 'resourcepolicy'},
                          resource=resource_uuid, group=group_uuid)
                created += 1
        return removed, created

    def items_in(self, scope_uuid):
        res = self.all_pages('/discover/search/objects', 'objects', scope=scope_uuid, dsoType='ITEM')
        return [o['_embedded']['indexableObject'] for o in res
                if o.get('_embedded', {}).get('indexableObject')]

    def bundles_of(self, item_uuid):
        return self.all_pages(f'/core/items/{item_uuid}/bundles', 'bundles')

    def bitstreams_of(self, bundle_uuid):
        return self.all_pages(f'/core/bundles/{bundle_uuid}/bitstreams', 'bitstreams')
