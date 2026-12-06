import {
  ChangeDetectionStrategy,
  Component,
  Input,
} from '@angular/core';

import { fmtNota } from '../erasmus-data.service';

/** Estrellas de valoración (admite medias con decimales, p. ej. 4,5). */
@Component({
  selector: 'ds-erasmus-stars',
  template: `<span class="ex-stars" [style.--v]="value ?? 0" [style.--size]="size + 'px'"
    role="img" [attr.aria-label]="'Valoración ' + texto + ' de 5'" [attr.title]="texto + ' / 5'"></span>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ErasmusStarsComponent {
  @Input() value: number | null = null;
  @Input() size = 16;

  get texto(): string {
    return fmtNota(this.value);
  }
}
