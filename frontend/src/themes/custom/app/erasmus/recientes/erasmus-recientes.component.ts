import {
  ChangeDetectionStrategy,
  ChangeDetectorRef,
  Component,
  OnDestroy,
  OnInit,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import { Subscription } from 'rxjs';

import {
  ERASMUS_VACIO,
  ErasmusData,
  ErasmusDataService,
  fmtNota,
  Testimonio,
} from '../erasmus-data.service';
import { ErasmusStarsComponent } from '../stars/erasmus-stars.component';

/** Últimos testimonios añadidos al repositorio. */
@Component({
  selector: 'ds-erasmus-recientes',
  templateUrl: './erasmus-recientes.component.html',
  styleUrls: ['./erasmus-recientes.component.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [
    ErasmusStarsComponent,
    RouterLink,
  ],
})
export class ErasmusRecientesComponent implements OnInit, OnDestroy {

  data: ErasmusData = ERASMUS_VACIO;
  fotos: Record<string, string | null> = {};
  readonly fmtNota = fmtNota;
  readonly huecos = [1, 2, 3];
  /** Orden por fecha de llegada al repositorio, para el enlace "Ver todos". */
  readonly ordenReciente = { 'spc.sf': 'dc.date.accessioned', 'spc.sd': 'DESC' };

  private subs: Subscription[] = [];

  constructor(private erasmus: ErasmusDataService, private cdr: ChangeDetectorRef) {
  }

  get lista(): Testimonio[] {
    return this.data.testimonios.slice(0, 3);
  }

  ngOnInit(): void {
    this.subs.push(this.erasmus.data$.subscribe((d) => {
      this.data = d;
      this.lista.forEach((t) => {
        if (!(t.uuid in this.fotos)) {
          this.fotos[t.uuid] = null;
          this.subs.push(this.erasmus.miniatura(t.uuid).subscribe((url) => {
            this.fotos = { ...this.fotos, [t.uuid]: url };
            this.cdr.markForCheck();
          }));
        }
      });
      this.cdr.markForCheck();
    }));
  }

  ngOnDestroy(): void {
    this.subs.forEach((s) => s.unsubscribe());
  }

  extracto(t: Testimonio): string {
    const txt = t.abstract.replace(/\s+/g, ' ').trim();
    return txt.length > 170 ? txt.slice(0, txt.lastIndexOf(' ', 170)) + '…' : txt;
  }
}
