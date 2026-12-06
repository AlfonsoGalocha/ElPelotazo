# Auditoría del motor de capital virtual

## Hallazgos y contrato contable

El motor operativo de bots dimensionaba y descontaba una selección antes de verificar la siguiente. Capital Lab hacía lo mismo en capturas prospectivas y replays no adaptativos. Una segunda selección podía recibir un 1 % de una base menor por compartir lote con la primera. También se aplicaban los límites de volumen y de posiciones a medida que se recorría la consulta. La reinversión operativa no recibía el contador liquidado que sí utiliza su fórmula. La caché de fiabilidad de Kelly solo distinguía la competición, aunque el cálculo depende del instante de corte.

Patrimonio = efectivo libre + importe comprometido + reserva protegida. También equivale a banca inicial + beneficio realizado − pérdida realizada. Al comprometer un importe, sale de efectivo libre y entra en comprometido. Al liquidar, sale de comprometido y el efectivo recibe importe + resultado neto. Para una pérdida total el retorno a efectivo es cero. En una anulación se devuelve el importe comprometido. Las reservas quedan fuera del efectivo libre.

## Caso reproducido antes del cambio

Bot #2170, 5 de diciembre de 2026. Era una configuración de 1 % sobre efectivo libre. Dentro del ciclo operativo de las 13:45:11 de Madrid hubo 13 operaciones. Cinco tenían el mismo instante prepartido (10:34:14 de Madrid). La base al llegar a esa tanda era 294,03 € libres y 5,97 € comprometidos sobre 300 € de patrimonio. Solicitó secuencialmente 2,94 €, 2,91 €, 2,88 €, 2,85 € y 2,82 € para los partidos 716, 718, 720, 722 y 724. Total 14,40 €. Sus liquidaciones llegaron entre las 17:25 y las 18:21. Sobre exactamente esa base y cinco solicitudes simultáneas, el reparto corregido da 2,94 € a cada una, un total de 14,70 €. Si se reproduce el ciclo operativo completo como un único lote recibido a las 13:45, la base real común al abrirlo es 300 € y el objetivo es 3 € por selección.

## Métodos y límites

| Método | Intención por selección | Caja, reserva y restricciones |
|---|---|---|
| Fijo | Importe configurado en céntimos | Una única solicitud requiere el importe fijo completo cuando solo falta caja. En lote se aplica reducción proporcional si las solicitudes exceden el presupuesto. |
| Porcentaje | Fracción por selección sobre efectivo libre del lote | Excluye saldo comprometido y reserva. El porcentaje por selección no equivale a un tope global. |
| Reinversión | Importe base hasta el número configurado de liquidaciones. Después, mínimo entre el importe base y la fracción del neto realizado positivo | El contador y las ganancias proceden de liquidaciones registradas. El efectivo restringe la asignación final. |
| Reserva | Importe base fijo | La reserva se excluye antes de repartir. |
| Kelly fraccionado | Kelly con probabilidad efectiva, confianza estadística, fracción configurada y multiplicador de drawdown, sobre patrimonio | Conserva filtros estadísticos y mínimo configurado, incluso después de una reducción. Si falta evidencia, abstiene. |
| CAI v1/v2 | Objetivo conjunto con probabilidades robustas, evidencia, correlación, riesgo y perfil | Conserva presupuesto, reserva, efectivo y límite simultáneo internos. El Centro de Bots aplica las reglas externas conjuntamente sobre su salida. |
| Fracción óptima | Misma regla porcentual con fracción ajustada retrospectivamente | Es una simulación dentro de muestra. Un escenario congelado aplica la fracción configurada. |

En PostgreSQL, el catálogo operativo utiliza fijo, porcentaje, reinversión, reserva, Kelly y CAI. La fracción óptima también figura en Capital Lab. No aparecieron configuraciones operativas de progresión en la consulta del catálogo. La política separada de banca legada y sus experimentos no forman parte del despachador de este catálogo.

## Motor versionado

La intención se calcula con un único estado, antes de tocar el ledger. Se aplican límites individuales y disponibilidad de posiciones sobre ese estado. Si un límite de posiciones corta un empate exacto, ese grupo se abstiene en conjunto. Cuando varias solicitudes válidas exceden el presupuesto común, se prorratea y se redondea hacia abajo a céntimos; los restos quedan en efectivo. No se rompe un empate con el ID del partido. El tamaño del lote operativo lo determina el momento en que el ciclo acepta las capturas ya disponibles, no el inicio del partido. El replay histórico agrupa por corte prepartido y respeta la hora de liquidación observada o estima inicio + 2 h. Las bancas independientes por jornada mantienen sus compromisos aunque cambie la jornada activa.

La auditoría se guarda para decisiones nuevas con `capital-batch-v1`. Arena y Senado siguen leyendo importes y resultados observados. El replay del Coliseo evita estimar conjuntamente decisiones de distintas versiones. El bootstrap legado por bloques de día excluye los bots con decisiones versionadas, ya que sus observaciones simplificadas no reconstruyen el orden completo de decisiones y liquidaciones. Esto puede dejar sin estimación comparativa una muestra mixta. Las decisiones y los informes existentes se conservan.

## Verificación y límites

La consulta previa al despliegue concilió 2.526 bancas del Centro de Bots y 14.060 de Capital Lab. No encontró saldos negativos ni diferencias entre patrimonio y banca inicial más neto realizado. Esta consulta comprueba el estado persistido, no demuestra el rendimiento predictivo. La comparación de #2170 reproduce el lote identificado, no optimiza el resultado ex post.

## Comparación histórica congelada

Original · rango principal · todas las competiciones · inicio de 300 € · hasta el 5 de diciembre inclusive. Son los mismos 143 partidos por configuración. Además del reparto se corrige el reloj histórico: el modelo anterior liberaba el capital no CAI al inicio; el nuevo usa evidencia de liquidación o inicio + 2 h. El pico se reconstruye cronológicamente a partir de los importes y tiempos de cada simulador. La fracción 2 % se fija como control del mecanismo de porcentaje, sin ajustar el valor retrospectivamente.

| Configuración | Final € | Operaciones | Volumen € | Pico comprometido € | Drawdown € | Importe medio € | Mínimo–máximo € |
|---|---:|---:|---:|---:|---:|---:|---:|
| fijo_10 | 267.40 → 258.49 | 136 → 131 | 1360.00 → 1282.00 | 260.00 → 262.00 | 141.80 → 126.20 | 10.00 → 9.79 | 10.00–10.00 → 2.45–10.00 |
| pct_baja_1 | 294.71 → 293.19 | 143 → 143 | 376.28 → 369.51 | 79.47 → 95.50 | 40.27 → 36.11 | 2.63 → 2.58 | 2.11–3.03 → 1.97–3.02 |
| pct_media_2 | 287.43 → 282.56 | 143 → 143 | 667.57 → 643.35 | 129.24 → 150.15 | 76.67 → 69.02 | 4.67 → 4.50 | 3.03–6.15 → 2.64–6.09 |
| pct_alta_5 | 261.65 → 246.44 | 143 → 143 | 1205.35 → 1106.88 | 183.64 → 207.08 | 166.21 → 150.31 | 8.43 → 7.74 | 3.31–15.99 → 1.70–15.58 |
| reinversion_estandar | 218.10 → 218.10 | 25 → 25 | 250.00 → 250.00 | 90.00 → 90.00 | 100.80 → 114.70 | 10.00 → 10.00 | 10.00–10.00 → 10.00–10.00 |
| reserva_50 | 326.10 → 260.15 | 121 → 101 | 1210.00 → 828.71 | 150.00 → 104.37 | 109.80 → 123.49 | 10.00 → 8.21 | 10.00–10.00 → 0.01–10.00 |
| kelly_prudente | 280.19 → 280.19 | 2 → 2 | 24.03 → 24.03 | 21.06 → 21.06 | 21.06 → 21.06 | 12.02 → 12.02 | 2.97–21.06 → 2.97–21.06 |
| kelly_moderado | 272.93 → 272.93 | 3 → 3 | 35.54 → 35.54 | 29.49 → 29.49 | 29.49 → 29.49 | 11.85 → 11.85 | 2.02–29.49 → 2.02–29.49 |
| cai_prudente | 272.46 → 272.46 | 68 → 68 | 198.20 → 198.20 | 35.25 → 35.25 | 45.80 → 45.80 | 2.91 → 2.91 | 0.01–10.72 → 0.01–10.72 |
| cai_equilibrada | 261.61 → 261.61 | 68 → 68 | 262.01 → 262.01 | 54.90 → 54.90 | 64.13 → 64.13 | 3.85 → 3.85 | 0.02–17.04 → 0.02–17.04 |
| cai_intensiva | 249.32 → 249.32 | 68 → 68 | 318.58 → 318.58 | 79.30 → 79.30 | 84.94 → 84.94 | 4.68 → 4.68 | 0.03–25.17 → 0.03–25.17 |
| cai_v2_compuesta | 261.61 → 261.61 | 68 → 68 | 262.01 → 262.01 | 54.90 → 54.90 | 64.13 → 64.13 | 3.85 → 3.85 | 0.02–17.04 → 0.02–17.04 |
| cai_v2_riesgo | 266.94 → 266.94 | 68 → 68 | 211.48 → 211.48 | 49.80 → 49.80 | 54.71 → 54.71 | 3.11 → 3.11 | 0.02–15.35 → 0.02–15.35 |
| cai_v2_proteccion | 266.94 → 266.94 | 68 → 68 | 211.48 → 211.48 | 49.80 → 49.80 | 54.71 → 54.71 | 3.11 → 3.11 | 0.02–15.35 → 0.02–15.35 |
| fraccion_congelada_2_pct | 287.43 → 282.56 | 143 → 143 | 667.57 → 643.35 | 129.24 → 150.15 | 76.67 → 69.02 | 4.67 → 4.50 | 3.03–6.15 → 2.64–6.09 |

En PostgreSQL 16 aislado, 600 bots sintéticos recibieron 20 selecciones simultáneas. Dos capturas concurrentes insertaron 12.000 operaciones en total (12.000 + 0) en 8,95 s. Cada operación comprometió 15 €. Dos liquidaciones concurrentes insertaron 12.000 liquidaciones en total (12.000 + 0) en 7,31 s. Se verificaron los saldos finales de los 600 bots. El contenedor de prueba se retiró al terminar. El generador de propiedades ensayó 10.000 lotes de 20 solicitudes y una permutación por lote en 1,39 s.

Tras el despliegue, las 2.526 bancas del Centro de Bots y las 14.060 de Capital Lab seguían conciliadas y sin saldos negativos. Se conservaron las tres sesiones existentes del Senado. Se verificó la trazabilidad del replay en un navegador de 1.440 y 390 píxeles. En el primer ciclo del scheduler comprobado no había operaciones nuevas para capturar.
