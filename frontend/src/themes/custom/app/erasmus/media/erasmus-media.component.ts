import { isPlatformBrowser } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import {
  ChangeDetectionStrategy,
  ChangeDetectorRef,
  Component,
  HostListener,
  Inject,
  Input,
  OnChanges,
  OnDestroy,
  PLATFORM_ID,
} from '@angular/core';
import {
  DomSanitizer,
  SafeResourceUrl,
} from '@angular/platform-browser';
import { RouterLink } from '@angular/router';
import {
  of,
  Subscription,
} from 'rxjs';
import {
  catchError,
  map,
  switchMap,
} from 'rxjs/operators';
import {
  APP_CONFIG,
  AppConfig,
} from 'src/config/app-config.interface';

import { Item } from '../../../../../app/core/shared/item.model';
import { ErasmusDataService } from '../erasmus-data.service';

interface Medio {
  uuid: string;
  titulo: string;
  descripcion: string;
  href: string;
  /** URL con token de corta duración, ya cargada en el navegador */
  url: string | null;
  cargando: boolean;
  fallida?: boolean;
  intentos?: number;
}

interface Documento {
  uuid: string;
  titulo: string;
  tipo: string;
  icono: string;
  tamano: string;
}

/** Enlace externo de la experiencia (dc.relation.uri). Los de YouTube y Vimeo se incrustan. */
interface Externo {
  url: string;
  dominio: string;
  embed: SafeResourceUrl | null;
}

const YOUTUBE = /(?:youtube\.com\/(?:watch\?(?:.*&)?v=|embed\/|shorts\/|live\/)|youtu\.be\/)([\w-]{11})/i;
const VIMEO = /vimeo\.com\/(?:video\/)?(\d+)/i;

const IMG = /\.(jpe?g|png|gif|webp|bmp)$/i;
const VID = /\.(mp4|webm|mov|m4v|ogv)$/i;

/**
 * Fotos, vídeos y documentos de una experiencia.
 *
 * El visor multimedia de DSpace usa la URL directa de cada fichero, que el navegador pide
 * sin la sesión del usuario: con el acceso restringido las fotos se quedan cargando. Aquí
 * cada fichero se pide con un token de corta duración, como hace DSpace con las miniaturas
 * (ver ErasmusDataService.firmar).
 */
@Component({
  selector: 'ds-erasmus-media',
  templateUrl: './erasmus-media.component.html',
  styleUrls: ['./erasmus-media.component.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [
    RouterLink,
  ],
})
export class ErasmusMediaComponent implements OnChanges, OnDestroy {

  @Input() item: Item;

  estado: 'cargando' | 'ok' | 'error' = 'cargando';
  fotos: Medio[] = [];
  videos: Medio[] = [];
  documentos: Documento[] = [];
  externos: Externo[] = [];
  activa = 0;
  visor = false;

  private subs: Subscription[] = [];
  private readonly browser: boolean;

  constructor(
    @Inject(APP_CONFIG) private appConfig: AppConfig,
    @Inject(PLATFORM_ID) platformId: object,
    private http: HttpClient,
    private erasmus: ErasmusDataService,
    private sanitizer: DomSanitizer,
    private cdr: ChangeDetectorRef,
  ) {
    this.browser = isPlatformBrowser(platformId);
  }

  ngOnChanges(): void {
    if (!this.browser || !this.item?.uuid) {
      return;
    }
    this.limpiar();
    this.externos = this.enlacesExternos();
    const api = `${this.appConfig.rest.baseUrl}/api/core`;
    this.subs.push(this.http.get<any>(`${api}/items/${this.item.uuid}/bundles`, { params: { size: '20' } }).pipe(
      map((res) => (res?._embedded?.bundles ?? []).find((b: any) => b.name === 'ORIGINAL')),
      switchMap((bundle) => bundle
        ? this.http.get<any>(`${api}/bundles/${bundle.uuid}/bitstreams`, { params: { size: '100', embed: 'format' } })
        : of(null)),
      catchError(() => of('error')),
    ).subscribe((res) => {
      if (res === 'error') {
        this.estado = 'error';
      } else {
        this.clasificar(res?._embedded?.bitstreams ?? []);
        this.estado = 'ok';
      }
      this.cdr.markForCheck();
    }));
  }

  ngOnDestroy(): void {
    this.limpiar();
  }

  /** Enlaces externos que no son vídeos incrustables. */
  get enlaces(): Externo[] {
    return this.externos.filter((e) => !e.embed);
  }

  // ---------------------------------------------------------------- visor
  ver(i: number): void {
    this.activa = i;
    this.cdr.markForCheck();
  }

  abrir(i: number): void {
    this.activa = i;
    this.visor = true;
    this.cdr.markForCheck();
  }

  cerrar(): void {
    this.visor = false;
    this.cdr.markForCheck();
  }

  mover(paso: number, event?: Event): void {
    event?.stopPropagation();
    const n = this.fotos.length;
    this.activa = (this.activa + paso + n) % n;
    this.cdr.markForCheck();
  }

  @HostListener('document:keydown', ['$event'])
  teclado(e: KeyboardEvent): void {
    if (!this.visor) {
      return;
    }
    if (e.key === 'Escape') {
      this.cerrar();
    } else if (e.key === 'ArrowRight') {
      this.mover(1);
    } else if (e.key === 'ArrowLeft') {
      this.mover(-1);
    }
  }

  /** Los vídeos se piden solo cuando el usuario pulsa «Reproducir» (el token caduca enseguida). */
  reproducir(v: Medio): void {
    if (v.url || v.cargando) {
      return;
    }
    v.cargando = true;
    this.cdr.markForCheck();
    this.subs.push(this.erasmus.firmar(v.href).subscribe((url) => {
      v.url = url;
      v.cargando = false;
      this.cdr.markForCheck();
    }));
  }

  /** Si una foto ya mostrada deja de cargarse (p. ej. caché vaciada), se vuelve a pedir con un token nuevo. */
  reintentar(f: Medio): void {
    if (f.cargando || (f.intentos ?? 0) >= 2) {
      f.url = null;
      f.fallida = true;
      this.cdr.markForCheck();
      return;
    }
    f.intentos = (f.intentos ?? 0) + 1;
    f.url = null;
    f.cargando = true;
    this.cdr.markForCheck();
    this.cargar(f);
  }

  // ------------------------------------------------------------- interno
  private enlacesExternos(): Externo[] {
    return (this.item.allMetadataValues('dc.relation.uri') ?? [])
      .map((v) => (v || '').trim())
      .filter((url) => /^https?:\/\//i.test(url))
      .map((url) => {
        const yt = YOUTUBE.exec(url);
        const vm = VIMEO.exec(url);
        // Solo se construyen URL de inserción a partir del identificador del vídeo (nunca la URL tal cual)
        const embed = yt ? `https://www.youtube-nocookie.com/embed/${yt[1]}`
          : vm ? `https://player.vimeo.com/video/${vm[1]}` : null;
        let dominio = url;
        try {
          dominio = new URL(url).hostname.replace(/^www\./, '');
        } catch {
          // URL no válida: se muestra tal cual
        }
        return { url, dominio, embed: embed ? this.sanitizer.bypassSecurityTrustResourceUrl(embed) : null };
      });
  }

  private clasificar(bitstreams: any[]): void {
    for (const b of bitstreams) {
      const nombre: string = b.name ?? '';
      const mime: string = b._embedded?.format?.mimetype ?? '';
      const descripcion = b.metadata?.['dc.description']?.[0]?.value ?? '';
      const href = b._links?.content?.href;
      if (!href) {
        continue;
      }
      if (mime.startsWith('image/') || IMG.test(nombre)) {
        const foto: Medio = { uuid: b.uuid, titulo: nombre, descripcion, href, url: null, cargando: true };
        this.fotos.push(foto);
        this.cargar(foto);
      } else if (mime.startsWith('video/') || VID.test(nombre)) {
        this.videos.push({ uuid: b.uuid, titulo: nombre, descripcion, href, url: null, cargando: false });
      } else {
        const pdf = mime === 'application/pdf' || /\.pdf$/i.test(nombre);
        this.documentos.push({
          uuid: b.uuid,
          titulo: descripcion || nombre,
          tipo: pdf ? 'PDF' : (nombre.split('.').pop() || 'Fichero').toUpperCase(),
          icono: pdf ? 'fa-file-pdf' : 'fa-file-lines',
          tamano: tamano(b.sizeBytes),
        });
      }
    }
  }

  private cargar(m: Medio): void {
    this.subs.push(this.erasmus.imagen(m.href).subscribe((url) => {
      m.cargando = false;
      m.url = url;
      m.fallida = !url;
      this.cdr.markForCheck();
    }));
  }

  private limpiar(): void {
    this.subs.forEach((s) => s.unsubscribe());
    this.subs = [];
    this.fotos = [];
    this.videos = [];
    this.documentos = [];
    this.externos = [];
    this.activa = 0;
    this.visor = false;
    this.estado = 'cargando';
  }
}

function tamano(bytes: number): string {
  if (!bytes) {
    return '';
  }
  const kb = bytes / 1024;
  return kb < 1024
    ? `${Math.round(kb).toLocaleString('es-ES')} KB`
    : `${(kb / 1024).toLocaleString('es-ES', { maximumFractionDigits: 1 })} MB`;
}
