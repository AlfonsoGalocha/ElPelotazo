# Ganadores del Coliseo

Entrada local en `/bot-center`. Los accesos previos a Arena, Supervisor, Senado, Centro de Conclusiones, Coliseo y las herramientas de catálogo permanecen accesibles. El servicio `GET /bot-center/winners` presenta resultados virtuales de liquidaciones y decisiones persistidas del Centro de Bots.

## Periodos y patrimonio

| Periodo | Ventana de inicio del partido en Europe/Madrid |
|---|---|
| Último fin de semana | Desde las 00:00 del viernes hasta las 00:00 del lunes siguiente, extremo derecho excluido |
| Esta semana | Desde las 00:00 del lunes en curso hasta el instante de evaluación |
| Última semana completa | Entre los dos últimos lunes a las 00:00, extremo derecho excluido |
| Histórico | Primer partido liquidado válido disponible hasta el instante de evaluación |

El P&L de los partidos se asigna por su fecha de inicio. Se exigen decisiones prospectivas registradas antes de comenzar el partido y liquidaciones disponibles al evaluar. Los nulos figuran en el recuento de liquidaciones y quedan fuera de ROI, acierto y muestra efectiva, igual que en Arena. Las liquidaciones tardías se imputan al periodo de su partido y se cuentan por separado. El estado patrimonial usa el reloj del ledger y se obtiene reconstruyendo únicamente los compromisos y asientos registrados. Por ejemplo, el cierre del fin de semana puede conservar un importe abierto cuyo P&L se conozca el lunes y sí aparezca en el resultado atribuido. Se muestran ambos importes y se puede consultar el efectivo, las operaciones pendientes y la reserva. El ledger actual inicia la reserva en cero y la conserva sin mutaciones durante el seguimiento.

El ámbito y método que muestra una fila corresponden a su última operación liquidada en el periodo. Si hubo varias versiones, la ficha indica cuántas. El periodo histórico puede reflejar bots pausados o archivados con seguimiento registrado. El corte excluye abstenciones y operaciones simuladas por replay. No hay un mínimo de partidos para listar liquidaciones válidas.

## Puntuación descriptiva

El Supervisor conserva su árbol científico, sus umbrales de 50/100/300/500, ajustes por huella de selección, puertas de calibración y dependencia, y prueba posterior al hito para Élite. Ganadores muestra su último estado existente con fecha. Solo se llama validado al bot cuyo estado persistido es Élite con contraste fuera de muestra. Ese estado corresponde al seguimiento del Supervisor y no certifica por sí solo el liderazgo del periodo.

Ganadores reutiliza `adaptive_capital.performance_curve`, `bot_center_capital_metrics.drawdown_series/effective_sample_size`, `capital_quality.growth_score/observation_quality`, `bot_center_supervisor.edge_z_score` y la política `coliseum.category`. No ejecuta `evaluate_bot` ni un bootstrap. El Supervisor no publica un escalar comparable para ordenar ventanas cortas y universos distintos. La capa de presentación documenta sus pesos y acepta una configuración de cinco enteros no negativos que sumen 100, en URL y desde la pantalla.

| Componente | Peso | Normalización de 0 a 100 |
|---|---:|---|
| Crecimiento | 30 | `capital_quality.growth_score` sobre banca de inicio, P&L atribuido y dispersión por fecha local de partido |
| Eficiencia | 20 | `50 + 50*tanh(ROI)` sobre volumen liquidado |
| Protección | 25 | `100*(1-media(Dmáx, Dactual, Epico))`. Los drawdowns se dividen por banca de inicio y cada razón se acota superiormente a 1 |
| Robustez | 15 | El mismo cálculo de crecimiento tras deducir el P&L positivo de la mejor fecha de partido, disponible con más de una fecha |
| Consistencia | 10 | Fracción de días de liquidación positivos en la curva de Arena, disponible con más de una fecha de partido |

Se renormalizan los pesos de los componentes disponibles. La puntuación publicada es `50 + n/(n+50) * (media_ponderada - 50)`, redondeada a dos decimales. `n` cuenta partidos distintos, no apuestas ni copias de un bot. El 50 reutiliza el primer umbral observacional del Supervisor como escala de contracción para resultados extremos. Los partidos diferentes pueden seguir correlacionados. Una liquidación da posición provisional y nunca acredita superioridad. Las puntuaciones sin componentes calculables quedan sin posición de liderazgo.

La caída máxima y la actual se calculan sobre la trayectoria del resultado atribuido ordenada por liquidación. El pico y la media de exposición usan compromisos simultáneos reales dentro del intervalo, incluida la exposición heredada. La categoría reutiliza los umbrales y progresiones del Coliseo sobre esa exposición media, ponderada por tiempo en el periodo. La ventana y el denominador temporal pueden diferir del Coliseo acumulado. El rango de pérdida de Arena y el bootstrap materializado de ruina/caída se muestran como estimaciones únicamente para el histórico y cuando su muestra coincide con el seguimiento disponible. No se imputan estimaciones faltantes ni se usan para la comparación global entre cohortes diferentes.

En cada vista, el valor de ordenación se muestra junto a muestra y universo. Beneficio usa céntimos observados, eficiencia usa ROI y defensivo usa el componente de protección. Riesgo y estrategia permiten acotar el universo, con líderes de grupo. Los empates comparten posición. La muestra y el ID solo fijan el orden visual. Se marcan valores próximos a 0,25 puntos o 0,25 puntos porcentuales de ROI. Estas diferencias no constituyen una prueba de indistinguibilidad estadística.

Se agrupan trayectorias con los mismos partidos, mercados, cuotas, importes, resultados y P&L, incluyendo pendientes del periodo. El detalle conserva los IDs. Se identifican también configuraciones idénticas con trayectorias distintas y grupos descriptivos por correlación de Pearson del P&L por partido y mercado sobre un universo idéntico, con al menos cinco partidos y `r ≥ 0,98`. La correlación por sí sola no colapsa filas.

## Actualización y verificación

El scheduler existente escribe las liquidaciones. Ganadores detecta nuevos asientos, nuevas decisiones, cambios de catálogo e informes desde su caché local, sin contactar con fuentes externas. El caché se invalida también en un cambio de semana, y se reconstruye como máximo a los 120 segundos aunque no cambien los datos, para avanzar el límite «hasta ahora». La UI revalida cada 30 segundos mientras está visible y al recuperar foco. La API calcula los universos mediante lecturas en bloque y devuelve la página solicitada. No crea ni actualiza balances, bots, promociones ni resultados.

La prueba `backend/tests/unit/test_bot_center_winners.py` cubre el cambio de semana con horario de verano, el cierre con abiertas, atribución tardía, una sola liquidación, pérdidas, empates, equivalencias, categorías y concordancia con Arena y Supervisor. La verificación de navegador `frontend/scripts/check-winners.mjs` prueba 375, 390, 430 y 1920 píxeles, navegación, filtros y paginación. Usa Chromium con CDP en el puerto 9334 y el frontend local en 3001. Las variables `CDP_ORIGIN`, `APP_ORIGIN` y `SCREENSHOT_DIR` permiten sustituirlos.
