import { isPlatformBrowser } from '@angular/common';
import {
  AfterViewInit,
  Component,
  inject,
  OnDestroy,
  PLATFORM_ID,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import { Subscription } from 'rxjs';

import { HomeCoarComponent } from '../../../../app/home-page/home-coar/home-coar.component';
import { ThemedHomeNewsComponent } from '../../../../app/home-page/home-news/themed-home-news.component';
import { HomePageComponent as BaseComponent } from '../../../../app/home-page/home-page.component';
import { SuggestionsPopupComponent } from '../../../../app/notifications/suggestions/popup/suggestions-popup.component';
import { ThemedSearchFormComponent } from '../../../../app/shared/search-form/themed-search-form.component';
import { ErasmusDestinosComponent } from '../erasmus/destinos/erasmus-destinos.component';
import { ErasmusFaqComponent } from '../erasmus/faq/erasmus-faq.component';
import { ErasmusRecientesComponent } from '../erasmus/recientes/erasmus-recientes.component';
import { ErasmusExplorerComponent } from './erasmus-explorer/erasmus-explorer.component';

/**
 * Portada del repositorio de experiencias Erasmus:
 * hero animado, buscador, accesos rápidos, mapa de destinos, destinos destacados,
 * últimos testimonios, tutorial y preguntas frecuentes.
 */
@Component({
  selector: 'ds-themed-home-page',
  styleUrls: ['./home-page.component.scss'],
  templateUrl: './home-page.component.html',
  imports: [
    ErasmusDestinosComponent,
    ErasmusExplorerComponent,
    ErasmusFaqComponent,
    ErasmusRecientesComponent,
    HomeCoarComponent,
    RouterLink,
    SuggestionsPopupComponent,
    ThemedHomeNewsComponent,
    ThemedSearchFormComponent,
  ],
})
export class HomePageComponent extends BaseComponent implements AfterViewInit, OnDestroy {

  private readonly platformId = inject(PLATFORM_ID);
  private fragmentSub: Subscription;

  /** Permite enlazar a secciones de la portada desde otras páginas, p. ej. /home#faq */
  ngAfterViewInit(): void {
    if (!isPlatformBrowser(this.platformId)) {
      return;
    }
    this.fragmentSub = this.route.fragment.subscribe((fragment) => {
      if (fragment) {
        setTimeout(() => document.getElementById(fragment)?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 300);
      }
    });
  }

  ngOnDestroy(): void {
    this.fragmentSub?.unsubscribe();
  }
}
