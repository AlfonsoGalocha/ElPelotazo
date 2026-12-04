# Administración técnica y Capital v3.3

## Mapa de compatibilidad

| Vista anterior | Funcionalidad conservada | Acceso |
|---|---|---|
| Rendimiento del modelo | Corpus, cobertura, validación por competición, publicaciones prepartido, curvas/calibración y versiones. Los resultados de las ocho estrategias se consultan en su Laboratorio. | Investigación por competición, Calidad y cobertura, /model compatible |
| Aprendizaje continuo | Versiones, candidatos, comparación pareada, bloqueos de promoción, procedencia temporal, evidencia experimental por versión. | Modelos y aprendizaje, ruta anterior compatible |
| Mejores predicciones | Selector oficial, embudo, alta confianza, candidatos/descartes, categorías y diagnóstico de cuotas. | Diagnóstico de oportunidades, /top-signals compatible |

El selector oficial conserva sus consumidores en publicación, auditorías y banca. Los endpoints, las condiciones de promoción y el motor de Capital siguen disponibles. Administración muestra los timestamps de los eventos registrados y el estado del último escaneo, que no certifica por sí solo todos los subprocesos.

## Diagnóstico de cuotas

El script del scheduler era un bloque YAML plegado. El comentario antes del bucle auxiliar compartía una línea con su apertura en el comando final. El intérprete consumía esa apertura como comentario y fallaba al encontrar el cierre. La comprobación con el comando real del contenedor anterior reproduce el error de sintaxis en la línea 32. Los bucles lanzados anteriormente explican la actividad parcial. La corrección usa un bloque literal y mantiene horarios, comandos y límites existentes.

En la muestra del 2 de diciembre, antes de reparar el scheduler, 9.605 de 9.784 cuotas prepartido de partidos futuros llevaban más de seis horas sin confirmarse. Todas las antiguas estaban fuera de la ventana intensiva de cinco horas. Dentro de ella, el único partido con cuotas tenía 179 y las 179 seguían confirmadas. La cuenta de claves duplicadas de partido/casa/mercado/línea/lado fue cero en ese universo. La mediana de persistencia desde la descarga fue 0,0 s dentro de 5 h, 14,3 s entre 5 y 48 h y 5,2 s más allá de 48 h. El embudo de ejecución independiente encontró 71 descartes por cuota antigua, 6 por calibración y 1 por EV dentro de una banda de 78 candidatas. Es otra consulta y otro instante que el 319 de 326 original.

El origen es la última actualización indicada por el proveedor. La descarga confirma que la oferta se volvió a recibir. La persistencia registra cuándo se archivó. Selector de ejecución y Laboratorio verifican los tres timestamps y la referencia archivada, y aplican el límite ordinario a la descarga. Alta confianza tiene una ventana más exigente. El selector escoge el mejor precio ejecutable compatible, con recencia como desempate. El refresco intensivo utiliza cinco horas y omite partidos con una descarga reciente. El ciclo general estaba configurado a una hora, con siete días por defecto para búsqueda de cuotas. El proveedor indica unas tres horas de actualización de su feed prepartido. Restaurar el ciclo recupera confirmaciones, sin asumir que cada descarga implique un cambio de precio.

La última lectura de cuota antes de reparar el scheduler registró 96 de 7.500 peticiones diarias. En 24 horas aparecían archivadas 328 respuestas de API-Football, de las que 10 correspondían a cuotas. El archivo interno no es un contador completo de facturación y sus 24 horas no coinciden con el día de cuota del proveedor.

## Capital

El contrato daba la curva a Evolución, mientras Resumen intentaba leerla de una respuesta sin serie. El informe ahora devuelve una proyección contable de visualización también en Resumen. Para el histórico conserva las fechas hipotéticas que realmente usa el simulador y las declara expresamente. En prospectivo usa los timestamps de liquidación persistidos, agrupando liquidaciones simultáneas. Las decisiones, fórmulas, cálculos de métricas y liquidaciones permanecen en sus motores existentes.

En la comprobación previa había 1.473 escenarios prospectivos persistidos de 8 estrategias, 6 bandas y 9 configuraciones de método. 640 tenían una decisión registrada. Las 640 operaciones correspondían al mismo partido, todavía programado, y había 0 liquidaciones. Cada escenario mantiene contabilidad independiente. Se distingue «persistido», «con operaciones» y «liquidado» para dar contexto a ese inventario.

## Comprobaciones tras activar el scheduler

El ciclo general volvió a descargar cuotas y regeneró las previsiones de los partidos con cuotas nuevas. El flujo de aprendizaje existente registró los candidatos AFC 308 y Champions 309 durante el funcionamiento normal del scheduler. La consulta de modelos confirmó que ambos quedaron inactivos. Las seis configuraciones de Capital y las ocho estrategias comparadas conservan las métricas de referencia para el mismo conjunto de capturas.
