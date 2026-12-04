# Selección prepartido

Hoy y el Laboratorio muestran una sola selección por partido, estrategia, rango y cohorte. El reloj ámbar identifica la evaluación provisional. El check verde identifica la selección confirmada. El consenso de Hoy cuenta una vez cada una de las ocho estrategias y usa el mismo agrupador de mercados que el diseño anterior.

| Configuración | Valor inicial |
| --- | ---: |
| `PREMATCH_OPEN_MINUTES` | 720 |
| `PREMATCH_CLOSE_MINUTES` | 300 |
| `PREMATCH_CLOSE_FRESH_MINUTES` | 15 |
| `PREMATCH_SWITCH_MARGIN` | 0,015 |
| `PREMATCH_SWITCH_COOLDOWN_MINUTES` | 20 |

El scheduler reutiliza cuotas y predicciones existentes y evalúa cada partido en el primer ciclo disponible de la ventana. Mantiene una selección elegible mientras la alternativa no supere el margen de puntuación. El margen se duplica durante el enfriamiento posterior a un cambio. Una selección que pierde elegibilidad puede sustituirse en la siguiente evaluación.

La cuota vigente, con su casa y procedencia, es el precio de la selección. La mejor cuota observada de la misma línea queda como referencia en el registro. Al llegar al corte, el scheduler evalúa de nuevo con datos verificables disponibles hasta ese instante y escribe una captura inmutable en `strategy_captures`. La confirmación conserva su hora real de escritura. Si el primer ciclo disponible rebasa 15 minutos de retraso con la configuración inicial, la captura queda sin registrar. La aplicación conserva las observaciones realizadas y carece de relleno retrospectivo.

Capital Lab y los bots consumen el mismo registro de capturas definitivas de siempre. Las provisionales se leen exclusivamente para Hoy y Próximas selecciones. La versión de la política queda en la captura y las decisiones financiadas. Las migraciones anteriores y su evidencia se conservan; los tres pilotos permanecen en borrador y la activación está deshabilitada.
