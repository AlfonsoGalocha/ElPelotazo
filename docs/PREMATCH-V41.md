# Selección prepartido dinámica

La selección de control sigue leyendo el corte inmutable de `strategy_captures` a partir de cinco horas antes del inicio. En v4.1, una evaluación compartida por partido alimenta las ocho estrategias, los seis rangos y las tres cohortes. Cada combinación elige entre sus mercados elegibles utilizando la probabilidad mínima, la banda de cuota, el valor esperado positivo y la puntuación que ya aplica el Laboratorio.

## Tiempo, precios y estabilidad

| Variable de entorno | Valor inicial | Función |
| --- | ---: | --- |
| `PREMATCH_OPEN_MINUTES` | 720 | Abre la observación doce horas antes |
| `PREMATCH_CLOSE_MINUTES` | 210 | Termina la evaluación tres horas y media antes |
| `PREMATCH_ORIGIN_MINUTES` | 180 | Antigüedad máxima de la actualización declarada por el proveedor |
| `PREMATCH_CLOSE_FRESH_MINUTES` | 15 | Antigüedad máxima de la observación al cierre y margen máximo de escritura |
| `PREMATCH_SWITCH_MARGIN` | 0,015 | Mejora mínima en la escala 0–1 del selector existente |
| `PREMATCH_SWITCH_COOLDOWN_MINUTES` | 20 | Duplica el margen después de una sustitución |

El valor esperado por unidad es `probabilidad × cuota − 1`. Se compara la puntuación de la mejor alternativa vigente con la puntuación vigente de la selección anterior. Se conserva la selección válida cuando la diferencia es igual o inferior a 0,015. Durante los 20 minutos posteriores a un cambio, la diferencia debe superar 0,030. Si la selección deja de ser válida se permite una sustitución o descarte inmediato. Estos valores son configurables y constituyen valores iniciales para la observación prospectiva.

Cada ventana se identifica por partido, hora programada y versión de política. Se guardan los candidatos una sola vez por evento. El historial conserva cada combinación, la línea exacta, proveedores, timestamps, precios, motivos, fecha de preferencia y cambios. Un aplazamiento o cambio de hora desvincula la ventana del horario anterior. Los registros previos permanecen accesibles.

## Protocolos y evidencia

- **Control de cinco horas.** Conserva las estadísticas y el seguimiento existente.
- **Captura anticipada.** Congela la primera selección válida con su precio confirmado. Las evaluaciones posteriores conservan una copia de esta decisión.
- **Selección dinámica.** Congela la selección que seguía siendo válida al cierre. El recolector consulta cada cinco minutos y registra sus timestamps efectivos por separado. Para ejecutar requiere una observación anterior al plazo de 15 minutos o menos y que la cuota siga identificable en el snapshot vigente. Si la ejecución se registra más de 15 minutos tarde, o falta evidencia de precio, queda sin selección. No se rellena retrospectivamente una ventana perdida.
- **Mejor cuota histórica.** Aplica la mejor cuota observada de la línea finalmente elegida sobre el protocolo dinámico. Es una simulación teórica excluida del Top 3 y de la ejecución por bots. Sus precios se separan de los ejecutados.

En **Hoy** el modo Consenso muestra la selección dinámica Mixta 80/20 como referencia. Las pestañas de estrategia consultan su propia combinación. **Evolución y protocolos prepartido** muestra cada captura, las alternativas y las métricas por protocolo. La comparación cubre los datos realmente registrados. Selecciona un intervalo común para interpretar diferencias con el control histórico. El CLV usa la misma casa, selección y línea con origen verificable durante los últimos 30 minutos antes del inicio. Cuando falta evidencia, el informe indica un valor no evaluable.

Capital Lab ofrece el replay temporal con el catálogo existente y la clasificación de oportunidades reales por protocolo. Los escenarios optimizados cuya configuración depende del universo histórico mantienen su alcance original. El Top 3 nuevo usa el motor multicriterio existente, modo independiente y pesos predeterminados. Los periodos anteriores se conservan en su clasificación de control. La validación prospectiva acumula evidencia tras activar bots experimentales.

## Operación

El scheduler lee las cuotas y las predicciones ya almacenadas. La tarea de cuotas amplía el horizonte de las ligas principales y mantiene la cadencia existente. Cuando conoce los identificadores del proveedor, pide cuotas solo de los partidos que necesitan actualización. El recolector dinámico no hace llamadas al proveedor. Las ligas experimentales utilizan las fuentes y actualizaciones que ya tenían habilitadas. Los logs `prematch.odds` desglosan páginas devueltas por API-Football, alcance y partidos más allá de cinco horas. El incremento diario depende del calendario, la disponibilidad de cuotas y la paginación del proveedor.

`football-edge prepare-prematch-pilot` prepara tres bots virtuales equivalentes en borrador, uno por protocolo ejecutable. Usa Mixta 80/20, rango 1,20–1,90, sin córners, 300 € iniciales y 10 € fijos. Cada bot conserva su propia banca y empieza a acumular evidencia tras la activación explícita. Los nuevos bots solo consumen eventos observados después de su activación y cuyo precio aún está verificable. Arena, Supervisor y el comparador identifican el protocolo. Los umbrales de promoción existentes se aplican sin cambios.

Las migraciones 009 y 010 añaden el registro de eventos y el vínculo de procedencia en las decisiones nuevas. El rollback de aplicación usa las imágenes de v4.0 y su fichero Compose. Si se activaron pilotos v4.1, páusalos antes del rollback. Las tablas y columnas añadidas se conservan para que la evidencia siga disponible. Restaurar el dump se reserva para un incidente de datos y debe hacerse primero en una base aislada para comprobarlo.
