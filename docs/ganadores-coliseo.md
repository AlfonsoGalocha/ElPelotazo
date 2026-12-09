# Ganadores del Coliseo

Entrada en `/bot-center`. El ranking observado consulta decisiones y liquidaciones persistidas del Centro de Bots. El histórico reconstruido se consulta aparte con `source=replay` y muestra exclusivamente una simulación con el motor de Capital Lab. Ambos resultados conservan su propio universo y cobertura.

## Periodos y conciliación

| Periodo | Intervalo de inicio del partido en Europe/Madrid |
|---|---|
| Último fin de semana | Desde las 00:00 del viernes hasta las 00:00 del martes siguiente |
| Última semana | Desde las 00:00 del martes hasta las 00:00 del martes siguiente |
| Histórico | Primera operación liquidada válida de la fuente elegida hasta el instante de evaluación |

El fin de semana y la semana terminan en el último martes ya alcanzado. Los intervalos son inclusivos al inicio y exclusivos al cierre. El 9 de diciembre de 2026 corresponden al 4–7 y al 1–7 de diciembre. La URL anterior `period=last_week` sigue resolviendo la última semana futbolística.

Se atribuye el resultado al inicio del partido, con liquidaciones conocidas al evaluar. La banca de cierre cuenta los asientos por la hora en que se registraron. En céntimos:

```text
patrimonio de cierre − patrimonio inicial
  = beneficio atribuido al partido
  − beneficio de partidos del periodo liquidados después de su cierre
  + beneficio de partidos fuera del periodo liquidado dentro de él
```

Por tanto, el crecimiento atribuido y el crecimiento de caja al cierre pueden diferir. El detalle muestra ambos, las partidas de conciliación, los compromisos de apertura y cierre y la reserva. Cada liquidación se atribuye a un único partido y entra una sola vez en la curva de caja. El fin de semana está dentro de la semana futbolística, por lo que ambos rankings se presentan como comparaciones independientes.

## Procedencia histórica

- **Partidos y liquidaciones generales.** La base contiene partidos terminados desde el 7 de junio de 2008 y registros en `prediction_results` liquidados desde el 29 de septiembre de 2026. Estos conjuntos tienen usos deportivos y de calibración. Por sí solos carecen de la selección congelada, cuota y estado de caja del bot.
- **Strategy Lab.** La primera captura de `strategy_captures` se escribió el 23 de noviembre de 2026 a las 19:24 de Madrid. Su primer partido empieza ese día a las 20:00. El catálogo fijo de Strategy Lab tiene una colección distinta que comienza el 30 de noviembre. La reconstrucción usa la selección para estrategia, rango y córners de `HistoricalInputs.history` y `_historical_pick`. Consulta el archivo completo, sin filtro de temporada.
- **Capital Lab.** `capital_lab._replay` calcula importes, lotes, compromisos, frenos y capitalización. Se elige liquidación tradicional para comparar con el resultado deportivo de Bot Center. Se exigen identificadores archivados de predicción y cuota, y que sus fechas de disponibilidad precedan o coincidan con el sello de captura, anterior al partido. Se usa el reloj real archivado que devuelve `_observed_history_times`. Cuando este reloj solo ofrece una estimación, se mantiene el importe pendiente en la reconstrucción y se excluye su P&L de los resultados conocidos.
- **Bot Center y versiones.** El primer bot se creó el 3 de diciembre a las 10:41 de Madrid. La primera decisión financiada registrada es del 3 de diciembre a las 16:01 para un partido de las 21:00, y la primera liquidación del mismo día a las 23:06. El primer evento etiquetado `active` disponible en el registro parcial de transiciones data del 4 de diciembre a las 14:24. Se conserva la fecha de decisión como evidencia de actividad cuando falta el evento anterior. La vista observada de Ganadores solo leía `BotCenterDecision.sequence_label=real_time` con `BotSettlement`, de ahí su comienzo el 3 de diciembre.
- **Versiones de método.** Cada configuración archivada se evalúa por separado usando sus parámetros, incluida su versión declarada de CAI cuando existe. La serie reconstruida aplica la versión del código de replay en ejecución a cada configuración. Para una fracción óptima congelada se conserva su embargo temporal. Se excluyen opciones sin equivalente directo en el replay, como políticas personalizadas o reglas de exposición ajenas a Capital Lab. La reconstrucción es contrafactual aunque anteceda a la creación del bot y queda separada de su ledger.

La evidencia disponible son las referencias y los sellos archivados en las capturas. Las filas históricas más antiguas de resultados generales carecen de un archivo suficiente para recrear una operación de ese bot con el mismo rigor. Los asientos observados después de activación siguen siendo la evidencia principal de seguimiento.

## Puntuación ajustada al riesgo

| Componente | Peso predeterminado | Normalización de 0 a 100 |
|---|---:|---|
| Beneficio | 15 | `50 + 50 × tanh(5 × beneficio / max(banca inicial original, banca de inicio del periodo))` |
| Crecimiento | 20 | Crecimiento logarítmico y dispersión por fecha mediante `capital_quality.growth_score` |
| ROI | 10 | `50 + 50 × tanh(ROI)` sobre volumen liquidado |
| Protección | 35 | `100 × (1 − 0,35×DDmáx − 0,15×DDactual − 0,50×exposiciónPico)`. Cocientes acotados a 1 |
| Robustez | 15 | Crecimiento tras restar el P&L positivo de la mejor fecha de partido |
| Consistencia | 5 | Fracción de días de liquidación positivos en la curva de Arena |

Cada señal económica se centra en 50. Protección se centra en 100, así que **solo deduce puntos por el riesgo asumido**. Los aportes positivos de ROI y consistencia se multiplican por `min(1, volumen liquidado / banca de apertura)` y requieren beneficio positivo. Con ello, el volumen insignificante y un drawdown pequeño aportan poco o nada, mientras que la exposición alta y la dependencia de un día extraordinario reducen la puntuación. El desglose de cada bot parte de 50 puntos y muestra las contribuciones tras aplicar los pesos y el factor de muestra.

Los pesos disponibles se renormalizan y la suma se contrae hacia 50 con `partidos distintos / (partidos distintos + 50)`. No hay un mínimo para visualizar una fila. Los porcentajes de confianza y la equivalencia financiera son descriptivos. Se conserva el estado científico emitido por el Supervisor, incluidos sus umbrales, calibración y contraste fuera de muestra. Las estimaciones materializadas de Arena y Supervisor se muestran aparte cuando existe compatibilidad con el histórico observado.

Los empates comparten posición. Se agrupan operaciones equivalentes por partidos, mercados, cuotas, importes, resultado y P&L, incluyendo pendientes del intervalo. Los bots del grupo siguen accesibles. Se identifican también configuraciones equivalentes con distintas trayectorias y correlaciones de al menos 0,98 sobre un universo común de cinco o más partidos. Banca, mercado, fechas y competiciones se muestran para interpretar las diferencias entre universos. La API y la interfaz aceptan seis pesos enteros no negativos cuya suma sea 100.

## Operación local

El scheduler existente actualiza los registros que Ganadores lee. La pantalla revalida mientras está visible. La reconstrucción usa un caché separado del ranking observado y se ejecuta al solicitar su pestaña. En ningún caso se escriben bots, balances ni resultados históricos desde este servicio.

### Interruptor Sin córners

`no_corners=true` retira los mercados cuyo identificador empieza por `corners_` antes de calcular tarjetas, métricas, agrupaciones y posiciones. Se conservan las operaciones de otros mercados de los bots mixtos. En seguimiento observado se usan sus importes registrados y se reconstruye el saldo y la exposición del subconjunto. En el replay se dimensionan las selecciones archivadas restantes con Capital Lab. El filtro no sustituye una selección de córners por otro mercado. Las estimaciones materializadas de Arena y Supervisor sobre la muestra completa quedan fuera de la vista filtrada.

La tarjeta semanal muestra el número de partidos y liquidaciones del martes al jueves y la participación del líder en esos días. Para el ciclo del 1 al 7 de diciembre de 2026, Strategy Lab conserva capturas de 17 partidos del martes, 30 del miércoles y 17 del jueves. El Centro de Bots solo registró liquidaciones de ese tramo para Tottenham–Fulham, el jueves 3. Sus 182 operaciones explican la diferencia de cobertura entre los dos periodos. El bot #2524 no participó, de modo que sus importes y su puntuación coinciden en ambas ventanas.

### Mínimo de clasificación

Cada periodo exige diez liquidaciones válidas por defecto. La pantalla permite cambiar el mínimo para la consulta actual mediante `winner_min` y la API usa `min_settlements`. Se cuentan resultados ganados o perdidos de operaciones únicas por partido y mercado. Los nulos y pendientes quedan fuera del recuento. El filtro **Sin córners** se aplica antes de contar. El seguimiento observado y la simulación histórica comprueban su propia muestra de forma independiente.

El corte se aplica antes de puntuar, ordenar, agrupar equivalencias o asignar ganadores por categoría y estrategia. Las cifras de elegibles y excluidos cuentan bots antes de agrupar. La sección paginada **Muestra insuficiente** deja consultar los bots excluidos sin asignarles posiciones. En el seguimiento se incluyen también bots con evidencia de actividad durante la ventana y cero liquidaciones. Si el periodo carece de elegibles, la pantalla mantiene el mínimo indicado y muestra que todavía no hay ganador. Este filtro de presentación no cambia los umbrales científicos del Supervisor.

Verificación local del 9 de diciembre de 2026 a las 09:25, Europe/Madrid, con el mínimo predeterminado:

| Filtro | Periodo | Ganador | Liquidaciones válidas | Elegibles | Muestra insuficiente |
|---|---|---:|---:|---:|---:|
| Todos | Último fin de semana | #2524 | 13 | 681 | 1.841 |
| Todos | Última semana | #2524 | 13 | 681 | 1.841 |
| Todos | Histórico observado | #2524 | 17 | 759 | 1.763 |
| Sin córners | Último fin de semana | #997 | 11 | 525 | 1.157 |
| Sin córners | Última semana | #1555 | 20 | 525 | 1.157 |
| Sin córners | Histórico observado | #997 | 11 | 560 | 1.122 |
