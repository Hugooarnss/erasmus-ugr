import {
  ChangeDetectionStrategy,
  ChangeDetectorRef,
  Component,
  OnDestroy,
  OnInit,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import {
  from,
  Subscription,
} from 'rxjs';
import {
  concatMap,
  defaultIfEmpty,
  filter,
  take,
} from 'rxjs/operators';

import {
  Destino,
  ERASMUS_VACIO,
  ErasmusData,
  ErasmusDataService,
  fmtNota,
} from '../erasmus-data.service';
import { ErasmusStarsComponent } from '../stars/erasmus-stars.component';

const COSTE = ['Muy barato', 'Barato', 'Medio', 'Caro', 'Muy caro'];
const EXIGENCIA = ['Muy baja', 'Baja', 'Media', 'Alta', 'Muy alta'];

/** Destinos destacados de la portada: más populares o mejor valorados. */
@Component({
  selector: 'ds-erasmus-destinos',
  templateUrl: './erasmus-destinos.component.html',
  styleUrls: ['./erasmus-destinos.component.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [
    ErasmusStarsComponent,
    RouterLink,
  ],
})
export class ErasmusDestinosComponent implements OnInit, OnDestroy {

  data: ErasmusData = ERASMUS_VACIO;
  modo: 'populares' | 'valorados' = 'populares';
  fotos: Record<string, string | null> = {};
  readonly fmtNota = fmtNota;
  readonly huecos = [1, 2, 3];

  private subs: Subscription[] = [];
  private pedidas = new Set<string>();

  constructor(private erasmus: ErasmusDataService, private cdr: ChangeDetectorRef) {
  }

  ngOnInit(): void {
    this.subs.push(this.erasmus.data$.subscribe((d) => {
      this.data = d;
      if (d.estado === 'ok') {
        [...this.ordenar('populares'), ...this.ordenar('valorados')].forEach((x) => this.cargarFoto(x));
      }
      this.cdr.markForCheck();
    }));
  }

  ngOnDestroy(): void {
    this.subs.forEach((s) => s.unsubscribe());
  }

  get lista(): Destino[] {
    return this.ordenar(this.modo);
  }

  /** Sin valoraciones (testimonios antiguos sin encuesta) no tiene sentido la pestaña «Mejor valorados». */
  get hayValoraciones(): boolean {
    return this.data.destinos.some((d) => d.media.global !== null);
  }

  cambiar(modo: 'populares' | 'valorados'): void {
    this.modo = modo;
    this.cdr.markForCheck();
  }

  query(d: Destino): Record<string, string> {
    return ErasmusDataService.queryDestino(d.place);
  }

  coste(d: Destino): string {
    return d.media.coste === null ? '' : COSTE[Math.round(d.media.coste) - 1];
  }

  exigencia(d: Destino): string {
    return d.media.dificultad === null ? '' : EXIGENCIA[Math.round(d.media.dificultad) - 1];
  }

  private ordenar(modo: 'populares' | 'valorados'): Destino[] {
    const ds = [...(this.data.destinos)];
    const nota = (d: Destino) => d.media.global ?? 0;
    ds.sort(modo === 'populares'
      ? (a, b) => b.testimonios.length - a.testimonios.length || nota(b) - nota(a)
      : (a, b) => nota(b) - nota(a) || b.testimonios.length - a.testimonios.length);
    return ds.slice(0, 6);
  }

  /** Foto de portada del destino: la primera miniatura disponible de sus testimonios. */
  private cargarFoto(d: Destino): void {
    if (this.pedidas.has(d.key)) {
      return;
    }
    this.pedidas.add(d.key);
    this.subs.push(from(d.testimonios.slice(0, 3)).pipe(
      concatMap((t) => this.erasmus.miniatura(t.uuid)),
      filter((url) => !!url),
      take(1),
      defaultIfEmpty(null),
    ).subscribe((url) => {
      this.fotos = { ...this.fotos, [d.key]: url };
      this.cdr.markForCheck();
    }));
  }
}
