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
  SafeUrl,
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

interface Medio {
  uuid: string;
  titulo: string;
  descripcion: string;
  href: string;
  url: SafeUrl | null;
  cargando: boolean;
}

interface Documento {
  uuid: string;
  titulo: string;
  tipo: string;
  icono: string;
  tamano: string;
}

const IMG = /\.(jpe?g|png|gif|webp|bmp)$/i;
const VID = /\.(mp4|webm|mov|m4v|ogv)$/i;

/**
 * Fotos, vídeos y documentos de una experiencia.
 *
 * El visor multimedia de DSpace usa la URL directa de cada fichero, que el navegador pide
 * sin la sesión del usuario: con el acceso restringido las fotos no se cargarían. Aquí se
 * descargan con HttpClient (que añade el token de sesión) y se muestran como blob.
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
  activa = 0;
  visor = false;

  private blobs: string[] = [];
  private subs: Subscription[] = [];
  private readonly browser: boolean;

  constructor(
    @Inject(APP_CONFIG) private appConfig: AppConfig,
    @Inject(PLATFORM_ID) platformId: object,
    private http: HttpClient,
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

  /** Los vídeos se descargan solo cuando el usuario pulsa «Reproducir». */
  reproducir(v: Medio): void {
    if (v.url || v.cargando) {
      return;
    }
    v.cargando = true;
    this.cdr.markForCheck();
    this.cargar(v);
  }

  // ------------------------------------------------------------- interno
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
    this.subs.push(this.http.get(m.href, { responseType: 'blob' }).pipe(
      catchError(() => of(null)),
    ).subscribe((blob) => {
      m.cargando = false;
      if (blob) {
        const url = URL.createObjectURL(blob);
        this.blobs.push(url);
        m.url = this.sanitizer.bypassSecurityTrustUrl(url);
      }
      this.cdr.markForCheck();
    }));
  }

  private limpiar(): void {
    this.subs.forEach((s) => s.unsubscribe());
    this.subs = [];
    this.blobs.forEach((u) => URL.revokeObjectURL(u));
    this.blobs = [];
    this.fotos = [];
    this.videos = [];
    this.documentos = [];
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
