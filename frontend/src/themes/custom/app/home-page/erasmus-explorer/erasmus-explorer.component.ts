import {
  DecimalPipe,
  isPlatformBrowser,
} from '@angular/common';
import {
  AfterViewInit,
  ChangeDetectionStrategy,
  ChangeDetectorRef,
  Component,
  ElementRef,
  Inject,
  NgZone,
  OnDestroy,
  PLATFORM_ID,
  ViewChild,
} from '@angular/core';
import {
  Router,
  RouterLink,
} from '@angular/router';
import { Subscription } from 'rxjs';

import {
  ASPECTOS,
  Destino,
  ERASMUS_VACIO,
  ErasmusData,
  ErasmusDataService,
  fmtNota,
} from '../../erasmus/erasmus-data.service';

/**
 * Mapa de destinos de la portada.
 * Un marcador por destino; al pulsarlo se abre una tarjeta con fotos destacadas,
 * valoración media (global y por aspectos) y acceso a sus testimonios.
 * Coordenadas: dcterms.spatial en WKT, POINT(longitud latitud).
 */
@Component({
  selector: 'ds-erasmus-explorer',
  templateUrl: './erasmus-explorer.component.html',
  styleUrls: ['./erasmus-explorer.component.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [
    DecimalPipe,
    RouterLink,
  ],
})
export class ErasmusExplorerComponent implements AfterViewInit, OnDestroy {

  @ViewChild('mapEl', { static: true }) mapEl: ElementRef<HTMLDivElement>;

  data: ErasmusData = ERASMUS_VACIO;
  readonly fmtNota = fmtNota;

  /** Valores que se muestran en las cifras (animados al entrar en pantalla) */
  shown = { testimonios: 0, destinos: 0, paises: 0, universidades: 0 };

  private L: any;
  private map: any;
  private cluster: any;
  private destinos = new Map<string, Destino>();
  private subs: Subscription[] = [];
  private observer: IntersectionObserver;
  private visible = false;
  private animated = false;
  private rafId: number;

  constructor(
    @Inject(PLATFORM_ID) private platformId: object,
    private erasmus: ErasmusDataService,
    private router: Router,
    private zone: NgZone,
    private cdr: ChangeDetectorRef,
    private elRef: ElementRef<HTMLElement>,
  ) {
  }

  get estado(): string {
    return this.data.estado;
  }

  get conMapa(): number {
    return this.data.destinos.filter((d) => d.lat !== null).length;
  }

  ngAfterViewInit(): void {
    if (!isPlatformBrowser(this.platformId)) {
      return; // Leaflet solo funciona en el navegador
    }
    this.zone.runOutsideAngular(() => this.initMap());
    this.watchVisibility();
    this.subs.push(this.erasmus.data$.subscribe((d) => {
      this.data = d;
      this.animated = false;
      this.cdr.detectChanges();
      if (d.estado === 'ok') {
        this.zone.runOutsideAngular(() => this.drawMarkers(d.destinos));
        this.maybeAnimateCounters();
      } else {
        this.zone.runOutsideAngular(() => this.cluster?.clearLayers());
      }
    }));
  }

  ngOnDestroy(): void {
    this.subs.forEach((s) => s.unsubscribe());
    this.observer?.disconnect();
    if (this.rafId) {
      cancelAnimationFrame(this.rafId);
    }
    this.map?.remove();
  }

  // ---------------------------------------------------------------------------
  //  Mapa (Leaflet, igual que el mapa nativo de DSpace)
  // ---------------------------------------------------------------------------

  private initMap(): void {
    /* eslint-disable @typescript-eslint/no-require-imports */
    this.L = require('leaflet');
    require('leaflet.markercluster');
    /* eslint-enable @typescript-eslint/no-require-imports */
    const L = this.L;

    this.map = L.map(this.mapEl.nativeElement, {
      center: [48.5, 10],
      zoom: 4,
      minZoom: 2,
      maxZoom: 16,
      worldCopyJump: true,
      scrollWheelZoom: false,
    });
    // Mosaicos de OpenStreetMap (los mismos que usa el mapa completo de DSpace; no necesitan clave)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      maxZoom: 19,
    }).addTo(this.map);

    // La rueda del ratón solo hace zoom después de hacer clic en el mapa
    this.map.on('click focus', () => this.map.scrollWheelZoom.enable());
    this.map.on('mouseout blur', () => this.map.scrollWheelZoom.disable());
    this.map.on('popupopen', (e: any) => this.onPopupOpen(e.popup));

    this.cluster = L.markerClusterGroup({
      showCoverageOnHover: false,
      maxClusterRadius: 45,
      iconCreateFunction: (c: any) => {
        const n = c.getAllChildMarkers().reduce((s: number, m: any) => s + (m.options.exCount || 1), 0);
        const size = n < 10 ? 40 : n < 50 ? 48 : 56;
        return L.divIcon({
          className: 'ex-pin-wrap',
          html: `<div class="ex-cluster" style="width:${size}px;height:${size}px" title="${n} testimonios">${n}</div>`,
          iconSize: L.point(size, size),
        });
      },
    });
    this.map.addLayer(this.cluster);
  }

  private drawMarkers(destinos: Destino[]): void {
    const L = this.L;
    if (!L || !this.map) {
      return;
    }
    this.cluster.clearLayers();
    this.destinos.clear();
    destinos.filter((d) => d.lat !== null).forEach((d) => {
      this.destinos.set(d.key, d);
      const n = d.testimonios.length;
      const icon = L.divIcon({
        className: 'ex-pin-wrap',
        html: '<div class="ex-pin"><span class="ex-pin__pulse"></span><span class="ex-pin__body"></span>'
          + '<span class="ex-pin__star">&#9733;</span>'
          + (n > 1 ? `<span class="ex-pin__count">${n}</span>` : '') + '</div>',
        iconSize: [34, 40],
        iconAnchor: [17, 34],
        popupAnchor: [0, -32],
      });
      const marker = L.marker([d.lat, d.lng], { icon, title: `${d.place} (${n})`, riseOnHover: true, exCount: n });
      marker.bindPopup(this.popupHtml(d), { className: 'ex-popup', minWidth: 280, maxWidth: 290 });
      this.cluster.addLayer(marker);
    });
    if (this.cluster.getLayers().length) {
      setTimeout(() => {
        this.map.invalidateSize();
        this.map.flyToBounds(this.cluster.getBounds(), { padding: [50, 50], maxZoom: 6, duration: 1.2 });
      }, 300);
    }
  }

  private popupHtml(d: Destino): string {
    const n = d.testimonios.length;
    const g = d.media.global;
    const fotos = d.testimonios.slice(0, 3).map(() => '<span class="ex-pop__ph"></span>').join('');
    const barras = ASPECTOS.filter((a) => d.media[a.key] !== null).map((a) => {
      const v = d.media[a.key] as number;
      return `<li><span>${a.label}</span><i style="--p:${(v / 5) * 100}%"></i><b title="1 = ${a.low} · 5 = ${a.high}">${fmtNota(v)}</b></li>`;
    }).join('');
    const unis = d.universidades.slice(0, 2).map((u) => this.escape(u)).join(' · ');
    const accion = n === 1
      ? `<a class="ex-pop__link" href="items/${d.testimonios[0].uuid}" data-item="${d.testimonios[0].uuid}">Leer el testimonio &rarr;</a>`
      : `<a class="ex-pop__link" href="search" data-dest="${this.escape(d.key)}">Ver los ${n} testimonios &rarr;</a>`;
    return `
      <div class="ex-pop__photos" data-dest="${this.escape(d.key)}">${fotos}</div>
      <div class="ex-pop__body">
        <p class="ex-pop__place">&#128205; ${this.escape(d.place)}</p>
        ${unis ? `<p class="ex-pop__unis">${unis}</p>` : ''}
        <div class="ex-pop__score">
          ${g !== null ? `<span class="ex-stars" style="--v:${g}" role="img" aria-label="Valoración media ${fmtNota(g)} de 5"></span>
          <strong>${fmtNota(g)}</strong><span>/5 · </span>` : ''}<span>${n} ${n === 1 ? 'testimonio' : 'testimonios'}</span>
        </div>
        ${barras ? `<ul class="ex-pop__bars">${barras}</ul>` : ''}
        ${accion}
      </div>`;
  }

  private onPopupOpen(popup: any): void {
    const el: HTMLElement = popup.getElement();
    if (!el) {
      return;
    }
    const link = el.querySelector<HTMLAnchorElement>('a.ex-pop__link');
    if (link && !link.dataset.bound) {
      link.dataset.bound = 'true';
      link.addEventListener('click', (ev) => {
        ev.preventDefault();
        const d = this.destinos.get(link.dataset.dest || '');
        this.zone.run(() => link.dataset.item
          ? this.router.navigate(['/items', link.dataset.item])
          : this.router.navigate(['/search'], { queryParams: ErasmusDataService.queryDestino(d?.place ?? '') }));
      });
    }
    // Fotos destacadas: miniaturas de los testimonios del destino
    const strip = el.querySelector<HTMLElement>('.ex-pop__photos');
    const d = this.destinos.get(strip?.dataset.dest || '');
    if (!strip || !d || strip.dataset.loaded) {
      return;
    }
    strip.dataset.loaded = 'true';
    const huecos = Array.from(strip.querySelectorAll<HTMLElement>('.ex-pop__ph'));
    let conFoto = 0;
    let pendientes = huecos.length;
    d.testimonios.slice(0, huecos.length).forEach((t, i) => {
      this.subs.push(this.erasmus.miniatura(t.uuid).subscribe((url) => {
        pendientes--;
        if (url) {
          huecos[i].style.backgroundImage = `url("${url}")`;
          huecos[i].classList.add('has-image');
          conFoto++;
        } else {
          huecos[i].remove();
        }
        if (pendientes === 0) {
          strip.classList.toggle('is-empty', conFoto === 0);
          this.recolocar(popup);
        }
      }));
    });
  }

  /**
   * Recoloca la ventana tras cambiar su tamaño. No se usa popup.update(): Leaflet vuelve a pintar
   * el contenido desde el HTML original y borraría las fotos que se acaban de cargar.
   */
  private recolocar(popup: any): void {
    if (!popup.isOpen?.()) {
      return;
    }
    popup._updateLayout?.();
    popup._updatePosition?.();
    popup._adjustPan?.();
  }

  private escape(s: string): string {
    return String(s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  // ---------------------------------------------------------------------------
  //  Cifras animadas
  // ---------------------------------------------------------------------------

  private watchVisibility(): void {
    if (typeof IntersectionObserver === 'undefined') {
      this.visible = true;
      return;
    }
    this.observer = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) {
        this.visible = true;
        this.observer.disconnect();
        this.maybeAnimateCounters();
      }
    }, { threshold: 0.25 });
    this.observer.observe(this.elRef.nativeElement);
  }

  private maybeAnimateCounters(): void {
    if (!this.visible || this.data.estado !== 'ok' || this.animated) {
      return;
    }
    this.animated = true;
    const target = { ...this.data.totales };
    const start = performance.now();
    this.zone.runOutsideAngular(() => {
      const step = (now: number) => {
        const p = Math.min(1, (now - start) / 1400);
        const ease = 1 - Math.pow(1 - p, 3);
        this.shown = {
          testimonios: Math.round(target.testimonios * ease),
          destinos: Math.round(target.destinos * ease),
          paises: Math.round(target.paises * ease),
          universidades: Math.round(target.universidades * ease),
        };
        this.cdr.detectChanges();
        if (p < 1) {
          this.rafId = requestAnimationFrame(step);
        }
      };
      this.rafId = requestAnimationFrame(step);
    });
  }
}
