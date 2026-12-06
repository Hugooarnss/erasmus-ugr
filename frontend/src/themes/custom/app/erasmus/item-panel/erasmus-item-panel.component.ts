import {
  ChangeDetectionStrategy,
  Component,
  Input,
  OnChanges,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import { Item } from '../../../../../app/core/shared/item.model';
import {
  ASPECTOS,
  ErasmusDataService,
  fmtNota,
  nota,
} from '../erasmus-data.service';
import { ErasmusStarsComponent } from '../stars/erasmus-stars.component';

interface Aspecto {
  label: string;
  valor: number;
  texto: string;
  ayuda: string;
}

/** Resumen Erasmus en la ficha de una experiencia. */
@Component({
  selector: 'ds-erasmus-item-panel',
  templateUrl: './erasmus-item-panel.component.html',
  styleUrls: ['./erasmus-item-panel.component.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [
    ErasmusStarsComponent,
    RouterLink,
  ],
})
export class ErasmusItemPanelComponent implements OnChanges {

  @Input() item: Item;

  readonly fmtNota = fmtNota;

  destino = '';
  autores: string[] = [];
  universidad = '';
  curso = '';
  duracion = '';
  idiomas: string[] = [];
  titulacion = '';
  area = '';
  global: number | null = null;
  globalTexto = '';
  aspectos: Aspecto[] = [];
  recomienda = '';
  gasto = '';
  consejos = '';
  temas: string[] = [];

  /** Indica si el ítem es una experiencia Erasmus (para mostrar u ocultar el panel). */
  static esErasmus(item: Item): boolean {
    return !!item?.hasMetadata(['dc.coverage.spatial', 'erasmus.universidad', 'erasmus.valoracion']);
  }

  ngOnChanges(): void {
    const it = this.item;
    if (!it) {
      return;
    }
    const v = (key: string) => it.firstMetadataValue(key) ?? '';
    this.destino = v('dc.coverage.spatial');
    this.autores = it.allMetadataValues('dc.contributor.author');
    this.universidad = v('erasmus.universidad');
    this.curso = v('dc.coverage.temporal');
    this.duracion = v('erasmus.duracion');
    this.idiomas = it.allMetadataValues('erasmus.idioma');
    this.titulacion = v('erasmus.titulacion');
    this.area = v('dc.subject.classification');
    this.global = nota(v('erasmus.valoracion'));
    this.globalTexto = etiqueta(v('erasmus.valoracion'));
    this.aspectos = ASPECTOS
      .map((a) => {
        const raw = v(`erasmus.valoracion.${a.key}`);
        return { label: a.label, valor: nota(raw), texto: etiqueta(raw), ayuda: `1 = ${a.low} · 5 = ${a.high}` };
      })
      .filter((a): a is Aspecto => a.valor !== null);
    this.recomienda = v('erasmus.recomendaria');
    this.gasto = v('erasmus.costemensual');
    this.consejos = v('dc.description');
    this.temas = it.allMetadataValues('dc.subject');
  }

  get queryDestino(): Record<string, string> {
    return ErasmusDataService.queryDestino(this.destino);
  }

  queryTema(t: string): Record<string, string> {
    return { 'f.subject': `${t},equals` };
  }
}

/** "4 · Muy buena" → "Muy buena" */
function etiqueta(valor: string): string {
  const i = valor.indexOf('·');
  return i >= 0 ? valor.substring(i + 1).trim() : '';
}
