import {
  AsyncPipe,
  DOCUMENT,
} from '@angular/common';
import {
  Component,
  Inject,
  inject,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import { Observable } from 'rxjs';

import { AuthService } from '../../../../../app/core/auth/auth.service';
import { HomeNewsComponent as BaseComponent } from '../../../../../app/home-page/home-news/home-news.component';

/**
 * Cabecera principal (hero) de la portada del repositorio de experiencias Erasmus.
 */
@Component({
  selector: 'ds-themed-home-news',
  styleUrls: ['./home-news.component.scss'],
  templateUrl: './home-news.component.html',
  imports: [
    AsyncPipe,
    RouterLink,
  ],
})
export class HomeNewsComponent extends BaseComponent {

  /** El repositorio es de acceso restringido: sin sesión se invita a iniciarla */
  readonly autenticado$: Observable<boolean> = inject(AuthService).isAuthenticated();

  constructor(@Inject(DOCUMENT) private document: Document) {
    super();
  }

  /**
   * Desplaza la página suavemente hasta una sección de la portada (p. ej. el mapa)
   * sin cambiar de ruta.
   */
  scrollToSection(id: string, event?: Event): void {
    event?.preventDefault();
    this.document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
}
