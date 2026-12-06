import {
  AsyncPipe,
  KeyValuePipe,
} from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import { TranslateModule } from '@ngx-translate/core';

import { ThemedItemAlertsComponent } from '../../../../../app/item-page/alerts/themed-item-alerts.component';
import { CollectionsComponent } from '../../../../../app/item-page/field-components/collections/collections.component';
import { ThemedFullFileSectionComponent } from '../../../../../app/item-page/full/field-components/file-section/themed-full-file-section.component';
import { FullItemPageComponent as BaseComponent } from '../../../../../app/item-page/full/full-item-page.component';
import { ThemedItemPageTitleFieldComponent } from '../../../../../app/item-page/simple/field-components/specific-field/title/themed-item-page-field.component';
import { ItemVersionsComponent } from '../../../../../app/item-page/versions/item-versions.component';
import { ItemVersionsNoticeComponent } from '../../../../../app/item-page/versions/notice/item-versions-notice.component';
import { fadeInOut } from '../../../../../app/shared/animations/fade';
import { DsoEditMenuComponent } from '../../../../../app/shared/dso-page/dso-edit-menu/dso-edit-menu.component';
import { ErrorComponent } from '../../../../../app/shared/error/error.component';
import { ThemedLoadingComponent } from '../../../../../app/shared/loading/themed-loading.component';
import { VarDirective } from '../../../../../app/shared/utils/var.directive';

@Component({
  selector: 'ds-themed-full-item-page',
  styleUrls: ['./full-item-page.component.scss'],
  templateUrl: './full-item-page.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  animations: [fadeInOut],
  imports: [
    AsyncPipe,
    CollectionsComponent,
    DsoEditMenuComponent,
    ErrorComponent,
    ItemVersionsComponent,
    ItemVersionsNoticeComponent,
    KeyValuePipe,
    RouterLink,
    ThemedFullFileSectionComponent,
    ThemedItemAlertsComponent,
    ThemedItemPageTitleFieldComponent,
    ThemedLoadingComponent,
    TranslateModule,
    VarDirective,
  ],
})
export class FullItemPageComponent extends BaseComponent {

  /** Nombre legible de cada campo (se muestra junto a la clave estándar). */
  static readonly ETIQUETAS: Record<string, string> = {
    'dc.title': 'Título',
    'dc.contributor.author': 'Estudiante',
    'dc.coverage.spatial': 'Destino',
    'dc.coverage.temporal': 'Curso académico',
    'dc.date.issued': 'Año',
    'dc.date.accessioned': 'Fecha de incorporación',
    'dc.date.available': 'Fecha de publicación',
    'dc.description.abstract': 'Testimonio',
    'dc.description': 'Consejos para futuros estudiantes',
    'dc.description.provenance': 'Procedencia',
    'dc.identifier.uri': 'Identificador permanente',
    'dc.language.iso': 'Idioma del testimonio',
    'dc.rights': 'Derechos',
    'dc.subject': 'Temas',
    'dc.subject.classification': 'Área de estudios (ISCED-F 2013)',
    'dc.type': 'Tipo de recurso',
    'dc.relation.uri': 'Enlace relacionado',
    'dcterms.spatial': 'Coordenadas del destino',
    'erasmus.universidad': 'Universidad de destino',
    'erasmus.codigo': 'Código Erasmus de la institución',
    'erasmus.titulacion': 'Titulación en la UGR',
    'erasmus.duracion': 'Duración de la estancia',
    'erasmus.idioma': 'Idioma de las clases',
    'erasmus.valoracion': 'Valoración global',
    'erasmus.valoracion.calidadvida': 'Calidad de vida',
    'erasmus.valoracion.ambiente': 'Ambiente estudiantil',
    'erasmus.valoracion.coste': 'Coste de vida',
    'erasmus.valoracion.dificultad': 'Exigencia académica',
    'erasmus.recomendaria': '¿Recomendaría el destino?',
    'erasmus.costemensual': 'Gasto mensual aproximado (€)',
  };

  /** Orden de los campos: primero los de la experiencia, en el orden de ETIQUETAS; el resto, al final. */
  ordenCampos = (a: { key: string }, b: { key: string }): number => {
    const orden = Object.keys(FullItemPageComponent.ETIQUETAS);
    const ia = orden.indexOf(a.key);
    const ib = orden.indexOf(b.key);
    return (ia < 0 ? 999 : ia) - (ib < 0 ? 999 : ib) || a.key.localeCompare(b.key);
  };

  etiqueta(key: string): string {
    return FullItemPageComponent.ETIQUETAS[key] ?? key;
  }
}
