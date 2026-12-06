import {
  ChangeDetectionStrategy,
  Component,
} from '@angular/core';
import { RouterLink } from '@angular/router';

/** Preguntas frecuentes de la portada (id="faq"). */
@Component({
  selector: 'ds-erasmus-faq',
  templateUrl: './erasmus-faq.component.html',
  styleUrls: ['./erasmus-faq.component.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [
    RouterLink,
  ],
})
export class ErasmusFaqComponent {
}
