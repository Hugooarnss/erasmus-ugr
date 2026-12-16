import { isPlatformBrowser } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import {
  Inject,
  Injectable,
  PLATFORM_ID,
} from '@angular/core';
import {
  combineLatest,
  Observable,
  of,
} from 'rxjs';
import {
  catchError,
  distinctUntilChanged,
  filter,
  map,
  shareReplay,
  startWith,
  switchMap,
  take,
} from 'rxjs/operators';
import {
  APP_CONFIG,
  AppConfig,
} from 'src/config/app-config.interface';

import { AuthService } from '../../../../app/core/auth/auth.service';

/** Valoraciones de 1 a 5 (null si no hay dato). */
export interface Valoraciones {
  global: number | null;
  calidadvida: number | null;
  ambiente: number | null;
  coste: number | null;
  dificultad: number | null;
}

export interface Testimonio {
  uuid: string;
  title: string;
  author: string;
  place: string;
  city: string;
  country: string;
  university: string;
  course: string;
  abstract: string;
  accessioned: string;
  lat: number | null;
  lng: number | null;
  val: Valoraciones;
}

export interface Destino {
  key: string;
  place: string;
  city: string;
  country: string;
  lat: number | null;
  lng: number | null;
  testimonios: Testimonio[];
  media: Valoraciones;
  universidades: string[];
}

export interface ErasmusData {
  /** cargando: aún no hay datos · anonimo: hace falta iniciar sesión · ok · error */
  estado: 'cargando' | 'anonimo' | 'ok' | 'error';
  testimonios: Testimonio[];
  destinos: Destino[];
  /** scope: UUID de la colección del país (las colecciones del repositorio son por país) */
  paises: { name: string; count: number; scope?: string }[];
  totales: { testimonios: number; destinos: number; paises: number; universidades: number; media: number | null };
}

export const ERASMUS_VACIO: ErasmusData = {
  estado: 'cargando', testimonios: [], destinos: [], paises: [],
  totales: { testimonios: 0, destinos: 0, paises: 0, universidades: 0, media: null },
};

export const ASPECTOS: { key: keyof Valoraciones; label: string; low: string; high: string }[] = [
  { key: 'calidadvida', label: 'Calidad de vida', low: 'Mala', high: 'Excelente' },
  { key: 'ambiente', label: 'Ambiente estudiantil', low: 'Malo', high: 'Excelente' },
  { key: 'coste', label: 'Coste de vida', low: 'Muy barato', high: 'Muy caro' },
  { key: 'dificultad', label: 'Exigencia académica', low: 'Muy baja', high: 'Muy alta' },
];

/**
 * Datos del repositorio Erasmus para la portada (mapa, cifras, destinos y últimos testimonios).
 * Se leen una sola vez de la API REST de DSpace (con la sesión del usuario, porque el acceso
 * es restringido) y se vuelven a leer al iniciar o cerrar sesión.
 */
@Injectable({ providedIn: 'root' })
export class ErasmusDataService {

  /** Número máximo de ítems que se leen (suficiente para la práctica). */
  static readonly MAX_ITEMS = 100;

  readonly data$: Observable<ErasmusData>;

  /** Enlace (sin firmar) a la miniatura de cada ítem. */
  private thumbs = new Map<string, Observable<string | null>>();
  private readonly browser: boolean;

  constructor(
    @Inject(APP_CONFIG) private appConfig: AppConfig,
    @Inject(PLATFORM_ID) platformId: object,
    private http: HttpClient,
    private auth: AuthService,
  ) {
    this.browser = isPlatformBrowser(platformId);
    if (!this.browser) {
      // En el renderizado en servidor no se cargan datos: los componentes muestran su estado "cargando"
      this.data$ = of(ERASMUS_VACIO);
      return;
    }
    this.data$ = combineLatest([this.auth.isAuthenticationLoaded(), this.auth.isAuthenticated()]).pipe(
      filter(([loaded]) => loaded),
      map(([, authenticated]) => authenticated),
      distinctUntilChanged(),
      switchMap((authenticated) => this.cargar().pipe(
        map((d) => (!authenticated && d.testimonios.length === 0 ? { ...d, estado: 'anonimo' as const } : d)),
        startWith(ERASMUS_VACIO),
      )),
      shareReplay({ bufferSize: 1, refCount: false }),
    );
  }

  /**
   * URL de la miniatura de un ítem, ya cargada en el navegador (o null si no tiene).
   * Se puede usar directamente en [src] o en background-image.
   */
  miniatura(uuid: string): Observable<string | null> {
    if (!this.browser) {
      return of(null);
    }
    if (!this.thumbs.has(uuid)) {
      const base = this.appConfig.rest.baseUrl;
      this.thumbs.set(uuid, this.http.get<any>(`${base}/api/core/items/${uuid}/thumbnail`).pipe(
        map((b) => b?._links?.content?.href ?? null),
        catchError(() => of(null)),
        // Sin miniatura generada (filter-media aún no ha pasado): se usa la primera foto original
        switchMap((href) => href ? of(href) : this.primeraFoto(uuid)),
        shareReplay(1),
      ));
    }
    return this.thumbs.get(uuid).pipe(switchMap((href) => href ? this.imagen(href) : of(null)));
  }

  /** Enlace a la primera imagen del paquete ORIGINAL de un ítem, o null. */
  private primeraFoto(uuid: string): Observable<string | null> {
    const base = this.appConfig.rest.baseUrl;
    return this.http.get<any>(`${base}/api/core/items/${uuid}/bundles`).pipe(
      map((r) => (r?._embedded?.bundles ?? []).find((b: any) => b?.name === 'ORIGINAL')),
      switchMap((b: any) => b?._links?.bitstreams?.href
        ? this.http.get<any>(b._links.bitstreams.href, { params: { size: '20', embed: 'format' } })
        : of(null)),
      map((r: any) => {
        const foto = (r?._embedded?.bitstreams ?? []).find((f: any) =>
          (f?._embedded?.format?.mimetype ?? '').startsWith('image/') || /\.(jpe?g|png|gif|webp)$/i.test(f?.name ?? ''));
        return foto?._links?.content?.href ?? null;
      }),
      catchError(() => of(null)),
    );
  }

  /**
   * Añade a la URL de un fichero un token de corta duración (?authentication-token=…).
   *
   * El repositorio es de acceso restringido y el navegador pide las imágenes y vídeos
   * (<img>, <video>, background-image) sin la sesión del usuario. DSpace resuelve esto
   * igual en sus miniaturas: pide un token de un solo uso a /api/authn/shortlivedtokens
   * y lo añade a la URL. El token caduca en segundos, así que hay que usar la URL enseguida.
   */
  firmar(href: string): Observable<string> {
    return this.auth.getShortlivedToken().pipe(
      take(1),
      map((token) => token ? `${href}${href.includes('?') ? '&' : '?'}authentication-token=${token}` : href),
      catchError(() => of(href)),
    );
  }

  /**
   * Firma y precarga una imagen. Emite la URL cuando la imagen ya está en el navegador
   * (así, al mostrarla, sale de la caché y no vuelve a pedirse con el token caducado),
   * o null si no se ha podido cargar. Si falla, lo reintenta una vez con un token nuevo.
   */
  imagen(href: string): Observable<string | null> {
    if (!this.browser || !href) {
      return of(null);
    }
    const intento = () => this.firmar(href).pipe(switchMap((url) => precargar(url)));
    return intento().pipe(switchMap((url) => url ? of(url) : intento()));
  }

  /** Enlace de búsqueda filtrada por destino. */
  static queryDestino(place: string): Record<string, string> {
    return { 'f.destino': `${place},equals` };
  }

  // ---------------------------------------------------------------------------

  private cargar(): Observable<ErasmusData> {
    const url = `${this.appConfig.rest.baseUrl}/api/discover/search/objects`;
    const items$ = this.http.get<any>(url, {
      params: { dsoType: 'ITEM', size: String(ErasmusDataService.MAX_ITEMS), embed: 'thumbnail' },
    });
    // Colecciones (una por país) para que «Explora por país» abra la colección y no una búsqueda de texto
    const colecciones$ = this.http.get<any>(url, {
      params: { dsoType: 'COLLECTION', size: '100' },
    }).pipe(catchError(() => of(null)));
    return combineLatest([items$, colecciones$]).pipe(
      map(([res, cols]) => this.procesar(res, cols)),
      catchError(() => of({ ...ERASMUS_VACIO, estado: 'error' as const })),
    );
  }

  private procesar(res: any, cols: any): ErasmusData {
    const objects: any[] = res?._embedded?.searchResult?._embedded?.objects ?? [];
    const items = objects.map((o) => o?._embedded?.indexableObject).filter((i) => i?.metadata);
    // La búsqueda ya trae el enlace a la miniatura de cada ítem: se guarda para no pedirlo otra vez
    items.forEach((i) => {
      const href = i._embedded?.thumbnail?._links?.content?.href;
      if (href && !this.thumbs.has(i.uuid)) {
        this.thumbs.set(i.uuid, of(href));
      }
    });
    const colecciones = new Map<string, string>();
    (cols?._embedded?.searchResult?._embedded?.objects ?? [])
      .map((o: any) => o?._embedded?.indexableObject)
      .filter((c: any) => c?.uuid && c?.name)
      .forEach((c: any) => colecciones.set(norm(c.name), c.uuid));

    const testimonios = items
      .map((i) => this.testimonio(i))
      .filter((t) => t.place || t.lat !== null)
      .sort((a, b) => b.accessioned.localeCompare(a.accessioned));

    const grupos = new Map<string, Testimonio[]>();
    testimonios.forEach((t) => {
      const key = t.place ? norm(t.place) : `${t.lat?.toFixed(2)},${t.lng?.toFixed(2)}`;
      grupos.set(key, [...(grupos.get(key) ?? []), t]);
    });
    const destinos: Destino[] = Array.from(grupos.entries()).map(([key, ts]) => {
      const conCoords = ts.filter((t) => t.lat !== null);
      return {
        key,
        place: ts[0].place || 'Destino sin nombre',
        city: ts[0].city,
        country: ts[0].country,
        lat: conCoords.length ? avg(conCoords.map((t) => t.lat)) : null,
        lng: conCoords.length ? avg(conCoords.map((t) => t.lng)) : null,
        testimonios: ts,
        media: {
          global: avg(ts.map((t) => t.val.global)),
          calidadvida: avg(ts.map((t) => t.val.calidadvida)),
          ambiente: avg(ts.map((t) => t.val.ambiente)),
          coste: avg(ts.map((t) => t.val.coste)),
          dificultad: avg(ts.map((t) => t.val.dificultad)),
        },
        universidades: Array.from(new Set(ts.map((t) => t.university).filter(Boolean))),
      };
    });

    const porPais = new Map<string, number>();
    testimonios.forEach((t) => t.country && porPais.set(t.country, (porPais.get(t.country) ?? 0) + 1));
    const paises = Array.from(porPais.entries())
      .map(([name, count]) => ({ name, count, scope: colecciones.get(norm(name)) }))
      .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));

    return {
      estado: 'ok',
      testimonios,
      destinos,
      paises,
      totales: {
        testimonios: testimonios.length,
        destinos: destinos.length,
        paises: paises.length,
        universidades: new Set(testimonios.map((t) => norm(t.university)).filter(Boolean)).size,
        media: avg(testimonios.map((t) => t.val.global)),
      },
    };
  }

  private testimonio(item: any): Testimonio {
    const md = item.metadata;
    const place = first(md, 'dc.coverage.spatial');
    // «Ciudad, País»; si el ETL solo conocía el país, el destino es «País»
    const [city, country] = place.includes(',')
      ? [place.substring(0, place.lastIndexOf(',')).trim(), place.substring(place.lastIndexOf(',') + 1).trim()]
      : [place, place];
    const coords = coordsOf(md);
    return {
      uuid: item.uuid,
      title: first(md, 'dc.title') || 'Testimonio sin título',
      author: first(md, 'dc.contributor.author'),
      place, city, country,
      university: first(md, 'erasmus.universidad'),
      course: first(md, 'dc.coverage.temporal') || first(md, 'dc.date.issued'),
      abstract: first(md, 'dc.description.abstract'),
      accessioned: first(md, 'dc.date.accessioned'),
      lat: coords ? coords[0] : null,
      lng: coords ? coords[1] : null,
      val: {
        global: nota(first(md, 'erasmus.valoracion')),
        calidadvida: nota(first(md, 'erasmus.valoracion.calidadvida')),
        ambiente: nota(first(md, 'erasmus.valoracion.ambiente')),
        coste: nota(first(md, 'erasmus.valoracion.coste')),
        dificultad: nota(first(md, 'erasmus.valoracion.dificultad')),
      },
    };
  }
}

// -----------------------------------------------------------------------------
//  Utilidades compartidas por los componentes Erasmus
// -----------------------------------------------------------------------------

export function first(md: any, key: string): string {
  const values = md?.[key];
  return Array.isArray(values) && values.length > 0 ? String(values[0].value ?? '').trim() : '';
}

/** "4 · Muy buena" / "4/5" / "4" → 4 */
export function nota(valor: string): number | null {
  const m = /^\D*([1-5])/.exec(valor || '');
  return m ? parseInt(m[1], 10) : null;
}

/** Media de los valores no nulos (null si no hay ninguno). */
export function avg(values: (number | null)[]): number | null {
  const ok = values.filter((v): v is number => typeof v === 'number' && !isNaN(v));
  return ok.length ? ok.reduce((a, b) => a + b, 0) / ok.length : null;
}

/** 4.5 → "4,5" */
export function fmtNota(v: number | null): string {
  return v === null ? '–' : v.toLocaleString('es-ES', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
}

/** Carga una imagen en segundo plano: emite la URL si se carga y null si falla. */
function precargar(url: string): Observable<string | null> {
  return new Observable<string | null>((sub) => {
    const img = new Image();
    img.onload = () => {
      sub.next(url);
      sub.complete();
    };
    img.onerror = () => {
      sub.next(null);
      sub.complete();
    };
    img.src = url;
    return () => {
      img.onload = null;
      img.onerror = null;
    };
  });
}

function norm(s: string): string {
  return s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim();
}

/** dcterms.spatial en WKT, POINT(longitud latitud) → [lat, lng] */
function coordsOf(md: any): [number, number] | null {
  for (const v of md?.['dcterms.spatial'] ?? []) {
    const m = /POINT\s*\(\s*(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s*\)/i.exec(String(v?.value ?? ''));
    if (m) {
      return [parseFloat(m[2]), parseFloat(m[1])];
    }
  }
  return null;
}
