# Clasificación de Capital Lab

La evaluación retrospectiva usa el catálogo vigente de estrategias, cuotas y configuraciones de capital. La referencia de optimización sobre el histórico se muestra identificada y queda fuera del Top 3. Una fracción configurada para uso prospectivo solo puede clasificarse si ya existía al decidir sus operaciones del periodo. El filtro de familias afecta a la tabla. El Top 3 conserva el catálogo completo.

## Reloj y capital de apertura

Una oportunidad pertenece al intervalo por el inicio programado del partido. Los días e intervalos personalizados usan medianoche de Madrid y el final es exclusivo. El último fin de semana aplica el calendario de Capital Lab, desde el viernes hasta el final del lunes. La última jornada se determina por competición con el selector de jornadas existente. Las ventanas de 7 y 30 días son móviles.

En modo independiente, cada combinación dispone del capital configurado desde su primera decisión incluida, que puede preceder al inicio del periodo. En modo acumulado se reproducen las decisiones anteriores con la misma configuración y se arrastran banca, aprendizaje y operaciones abiertas. Una liquidación de una operación arrastrada afecta a la cuenta del intervalo si ocurre dentro de él. El reloj histórico prioriza la primera observación concordante del resultado archivado, con inicio más dos horas como estimación si falta. A la fecha de corte, los pendientes conservan su importe comprometido y no generan P&L. El replay reconstruye la historia y puede diferir de decisiones prospectivas congeladas.

## Índice experimental capital-quality-v1

Cada componente válido produce de 0 a 100 puntos y se multiplica por su peso dividido por 100. El intervalo va de la suma de aportes conocidos a esa suma más el peso pendiente de evaluar. El orden usa el límite inferior. La cobertura se publica al lado de cada puntuación. Las escalas son fijas y no dependen de otras filas.

| Componente | Peso | Fórmula aplicada |
|---|---:|---|
| Crecimiento ajustado | 25 | `50 + 50 tanh(log(cierre/apertura) / (0,15 + sqrt(sum((PnL diario/apertura)^2))))`. Banca agotada vale cero. |
| Distribución | 20 | `50 + 50 tanh((ROI real − ROI uniforme) / 0,10)`. Ambos usan las mismas operaciones liquidadas, volumen en céntimos y pico simultáneo. Se verifica la liquidez, reserva y límites registrados. Si la distribución plana global no encaja se prueba el reparto uniforme en ventanas temporales idénticas. |
| Protección | 20 | `100 − 80 × drawdown/0,25 − 20 × pico de exposición agrupada/(0,5 × apertura)`, acotado entre 0 y 100. Agrupación por liga y día. |
| Robustez | 15 | `100 − 50 × frecuencia de pérdida − 50 × max(0, −CVaR5%)/0,25`, acotado. Usa el escenario adverso del 55 %. |
| Oportunidades | 10 | Captura ponderada por ventaja esperada `max(0, probabilidad × cuota − 1)`. Cada operación alcanza captura plena al comprometer 1 % de la banca de apertura. Se descuenta la fracción del volumen dedicada a ventajas no positivas. |
| Consistencia | 5 | Porcentaje de días con liquidaciones y P&L positivo. Requiere dos días. |
| Liquidez | 5 | Porcentaje de decisiones financiadas que respetan el efectivo y el presupuesto de lote registrados. |

Protección y robustez miden respectivamente trayectoria observada y riesgo simulado. Los aportes favorables de ambos se acercan a 50 cuando el volumen es escaso en relación con el 1 % de la banca por oportunidad de ventaja positiva. La sensibilidad prueba cada peso por separado a ±20 %, renormaliza y publica el rango de posiciones. Pareto usa crecimiento logarítmico y drawdown porcentual observado. El agrupamiento identifica resultados con operaciones equivalentes y granularidad económica del 0,1 % de la apertura. El ROI mostrado es P&L dividido por volumen liquidado. El crecimiento de la banca se indica con capital inicial y final.

## Estrés y evidencia

Cada escenario utiliza 512 trayectorias por nivel, semilla 2171 y semillas comunes por partido. Se evalúan las probabilidades registradas y límites superiores de 75 %, 65 % y 55 %. El modelo añade perturbaciones por partido, liga y día, con persistencia de tres días. CVaR promedia el 5 % inferior de las trayectorias en términos de rentabilidad sobre la banca de apertura. Los stakes históricos son techos condicionados y se recortan por efectivo, reservas y límite simultáneo. La simulación es un estrés de la asignación auditada. Carece de reentrenamiento adaptativo dentro de la trayectoria y no estima el rendimiento futuro fuera de muestra.

El intervalo Wilson nominal del 95 % describe la incertidumbre de la tasa de acierto individual. Dependencia entre partidos, estrategias y ventanas de cuota, selección del ganador y ajuste retrospectivo impiden interpretarlo como evidencia conjunta. La confianza presentada depende también de muestra y días. Un ganador de fin de semana es retrospectivo. Las etiquetas preliminar y validada requieren evidencia prospectiva compatible. La validación exige el dictamen con datos fuera de muestra del Supervisor. La clasificación carece de efectos sobre la promoción.

## Ejecución

Las entradas históricas, predicciones y huellas temporales se cargan por lotes. La caché evita recomputar por paginación, familia, categoría o cambio de pesos y deduplica peticiones del mismo escenario. Una instantánea PostgreSQL de solo lectura y las versiones matemáticas forman parte de la clave. En un corte vivo, la clave incluye el minuto de evaluación. Las simulaciones comparten sorteos y resultados compatibles. La carga del Top 3 es asíncrona y la tabla y los detalles se solicitan por separado.

## Resultados verificados

PostgreSQL local, todas las ligas y capital de entrada configurado en 300 €. Se agruparon equivalencias. Orden de los siete componentes según la tabla del índice. NE significa no evaluable. Pos. indica la sensibilidad al peso. Los cortes de cada ejecución están expresados en UTC.

### Independiente · Último fin de semana · Todos

2026-11-26T23:00:00Z a 2026-11-30T23:00:00Z · 768 evaluadas, 533 clasificables · 5,30 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_20_80 / 1.20-1.34 / pct_baja_1 | 72,34–72,34 | 1,86 € | 2 | 1–1 | 52,00 / 50,00 / 99,60 / 62,80 / 100,00 / 100,00 / 100,00 |
| 2 | mixta_20_80 / 1.20-1.34 / fijo_5_test | 72,20–72,20 | 3,10 € | 2 | 2–2 | 53,26 / 50,00 / 99,33 / 60,13 / 100,00 / 100,00 / 100,00 |
| 3 | mixta_20_80 / 1.35-1.50 / pct_baja_1 | 71,98–71,98 | 2,64 € | 2 | 3–6 | 52,80 / 50,00 / 99,60 / 59,08 / 100,00 / 100,00 / 100,00 |

Mayor beneficio clasificable de **mixta_50_50 / 1.20-1.90 / pct_alta_5**, 66,39 €.

Mayor beneficio al incluir la referencia retrospectiva de **mixta_50_50 / 1.20-1.90 / optima_retrospectiva**, 513,03 €.

### Independiente · Último fin de semana · Sin córners

2026-11-26T23:00:00Z a 2026-11-30T23:00:00Z · 769 evaluadas, 507 clasificables · 4,11 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | corregida / 1.51-1.70 / cai_prudente | 75,27–75,27 | 14,66 € | 10 | 1–5 | 61,53 / 92,33 / 87,58 / 37,96 / 98,80 / 66,67 / 100,00 |
| 2 | mixta_50_50 / 1.51-1.70 / fijo_5_test | 74,79–74,79 | 9,00 € | 3 | 1–4 | 58,51 / 50,00 / 99,33 / 68,61 / 100,00 / 100,00 / 100,00 |
| 3 | mixta_50_50 / 1.51-1.70 / fijo_10 | 74,67–74,67 | 18,00 € | 3 | 2–3 | 64,60 / 50,00 / 98,67 / 58,61 / 100,00 / 100,00 / 100,00 |

Mayor beneficio clasificable de **mixta_80_20 / 1.20-1.90 / cai_intensiva**, 173,20 €.

Mayor beneficio al incluir la referencia retrospectiva de **mixta_80_20 / 1.51-1.70 / optima_retrospectiva**, 2287,36 €.

### Independiente · Último fin de semana · Solo córners

2026-11-26T23:00:00Z a 2026-11-30T23:00:00Z · 768 evaluadas, 455 clasificables · 3,23 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | corregida / 1.20-1.34 / fijo_5_test | 65,62–65,62 | -0,65 € | 4 | 1–1 | 49,34 / 50,00 / 94,03 / 40,96 / 100,00 / 66,67 / 100,00 |
| 2 | mixta_50_50 / 1.51-1.70 / fijo_5_test | 64,80–64,80 | 1,65 € | 9 | 2–3 | 51,49 / 50,00 / 92,67 / 44,87 / 100,00 / 33,33 / 100,00 |
| 3 | mixta_35_65 / 1.20-1.90 / fijo_5_test | 64,68–64,68 | -5,35 € | 6 | 2–4 | 44,69 / 50,00 / 92,18 / 56,05 / 100,00 / 33,33 / 100,00 |

Mayor beneficio clasificable de **mixta_50_50 / 1.71-1.90 / cai_intensiva**, 18,72 €.

Mayor beneficio al incluir la referencia retrospectiva de **mixta_50_50 / 1.71-1.90 / optima_retrospectiva**, 233,76 €.

### Independiente · Últimos siete días · Todos

2026-11-26T14:15:00Z a 2026-12-03T14:15:00Z · 768 evaluadas, 588 clasificables · 6,53 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_35_65 / 1.71-1.90 / fijo_5_test | 73,67–73,67 | 11,70 € | 5 | 1–1 | 60,52 / 50,00 / 92,74 / 66,62 / 100,00 / 100,00 / 100,00 |
| 2 | mixta_50_50 / 1.71-1.90 / fijo_5_test | 72,69–72,69 | 15,60 € | 6 | 2–3 | 62,96 / 50,00 / 92,07 / 56,88 / 100,00 / 100,00 / 100,00 |
| 3 | mixta_20_80 / 1.35-1.50 / fijo_5_test | 72,59–72,59 | 9,10 € | 4 | 2–5 | 58,76 / 50,00 / 99,33 / 53,56 / 100,00 / 100,00 / 100,00 |

Mayor beneficio clasificable de **mixta_50_50 / principal / cai_intensiva**, 137,92 €.

Mayor beneficio al incluir la referencia retrospectiva de **mixta_20_80 / 1.35-1.50 / optima_retrospectiva**, 1042,21 €.

### Independiente · Últimos siete días · Sin córners

2026-11-26T14:15:00Z a 2026-12-03T14:15:00Z · 769 evaluadas, 563 clasificables · 3,43 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_80_20 / 1.71-1.90 / fijo_5_test | 75,56–75,56 | 18,00 € | 5 | 1–3 | 65,51 / 50,00 / 99,33 / 62,11 / 100,00 / 100,00 / 100,00 |
| 2 | mixta_80_20 / 1.71-1.90 / fijo_10 | 75,50–75,50 | 36,00 € | 5 | 1–2 | 74,31 / 50,00 / 98,67 / 47,95 / 100,00 / 100,00 / 100,00 |
| 3 | mixta_80_20 / 1.71-1.90 / reserva_50 | 75,50–75,50 | 36,00 € | 5 | 2–3 | 74,31 / 50,00 / 98,67 / 47,95 / 100,00 / 100,00 / 100,00 |

Mayor beneficio clasificable de **mixta_80_20 / 1.20-1.90 / cai_intensiva**, 282,98 €.

Mayor beneficio al incluir la referencia retrospectiva de **mixta_80_20 / 1.20-1.90 / optima_retrospectiva**, 3875,60 €.

### Independiente · Últimos siete días · Solo córners

2026-11-26T14:15:00Z a 2026-12-03T14:15:00Z · 768 evaluadas, 455 clasificables · 2,66 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_35_65 / 1.71-1.90 / fijo_5_test | 73,67–73,67 | 11,70 € | 5 | 1–1 | 60,52 / 50,00 / 92,74 / 66,62 / 100,00 / 100,00 / 100,00 |
| 2 | mixta_50_50 / 1.71-1.90 / fijo_5_test | 72,69–72,69 | 15,60 € | 6 | 2–2 | 62,96 / 50,00 / 92,07 / 56,88 / 100,00 / 100,00 / 100,00 |
| 3 | mixta_35_65 / 1.71-1.90 / fijo_10 | 72,07–72,07 | 23,40 € | 5 | 3–3 | 67,30 / 50,00 / 85,60 / 54,14 / 100,00 / 100,00 / 100,00 |

Mayor beneficio clasificable de **mixta_50_50 / 1.71-1.90 / cai_intensiva**, 63,63 €.

### Independiente · Histórico completo · Todos

2026-11-23T19:00:00Z a 2026-12-03T14:15:00Z · 768 evaluadas, 623 clasificables · 4,69 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_20_80 / 1.35-1.50 / fijo_5_test | 72,07–72,07 | 11,10 € | 5 | 1–3 | 60,53 / 50,00 / 99,33 / 47,16 / 100,00 / 100,00 / 100,00 |
| 2 | mixta_20_80 / 1.35-1.50 / fijo_10 | 71,75–71,75 | 22,20 € | 5 | 1–2 | 67,96 / 50,00 / 98,67 / 33,48 / 100,00 / 100,00 / 100,00 |
| 3 | mixta_20_80 / 1.35-1.50 / reserva_50 | 71,75–71,75 | 22,20 € | 5 | 2–3 | 67,96 / 50,00 / 98,67 / 33,48 / 100,00 / 100,00 / 100,00 |

Mayor beneficio clasificable de **original / 1.35-1.50 / pct_alta_5**, 51,78 €.

Mayor beneficio al incluir la referencia retrospectiva de **mixta_20_80 / 1.35-1.50 / optima_retrospectiva**, 1578,60 €.

### Independiente · Histórico completo · Sin córners

2026-11-23T19:00:00Z a 2026-12-03T14:15:00Z · 769 evaluadas, 602 clasificables · 4,28 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_20_80 / principal / fijo_5_test | 73,28–73,28 | 16,60 € | 7 | 1–3 | 64,80 / 50,00 / 99,33 / 48,07 / 100,00 / 100,00 / 100,00 |
| 2 | mixta_20_80 / principal / fijo_10 | 72,81–72,81 | 33,20 € | 7 | 1–6 | 73,77 / 50,00 / 98,67 / 30,91 / 100,00 / 100,00 / 100,00 |
| 3 | mixta_20_80 / principal / reserva_50 | 72,81–72,81 | 33,20 € | 7 | 2–7 | 73,77 / 50,00 / 98,67 / 30,91 / 100,00 / 100,00 / 100,00 |

Mayor beneficio clasificable de **mixta_80_20 / principal / cai_intensiva**, 213,69 €.

Mayor beneficio al incluir la referencia retrospectiva de **mixta_20_80 / principal / optima_retrospectiva**, 1669,95 €.

### Independiente · Histórico completo · Solo córners

2026-11-23T19:00:00Z a 2026-12-03T14:15:00Z · 768 evaluadas, 485 clasificables · 4,50 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_35_65 / 1.71-1.90 / fijo_5_test | 69,20–69,20 | 6,70 € | 6 | 1–1 | 55,99 / 50,00 / 91,49 / 57,11 / 100,00 / 66,67 / 100,00 |
| 2 | mixta_35_65 / 1.71-1.90 / fijo_10 | 66,27–66,27 | 13,40 € | 6 | 2–2 | 59,93 / 50,00 / 82,99 / 42,35 / 100,00 / 66,67 / 100,00 |
| 3 | mixta_35_65 / 1.71-1.90 / reserva_50 | 66,27–66,27 | 13,40 € | 6 | 3–3 | 59,93 / 50,00 / 82,99 / 42,35 / 100,00 / 66,67 / 100,00 |

Mayor beneficio clasificable de **mixta_35_65 / 1.71-1.90 / pct_alta_5**, 15,49 €.

### Acumulada · Último fin de semana · Todos

2026-11-26T23:00:00Z a 2026-11-30T23:00:00Z · 768 evaluadas, 521 clasificables · 5,03 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_20_80 / 1.20-1.34 / pct_baja_1 | 72,34–72,34 | 1,84 € | 2 | 1–1 | 52,00 / 50,00 / 99,60 / 62,80 / 100,00 / 100,00 / 100,00 |
| 2 | mixta_20_80 / 1.20-1.34 / fijo_5_test | 72,20–72,20 | 3,10 € | 2 | 2–2 | 53,32 / 50,00 / 99,32 / 60,02 / 100,00 / 100,00 / 100,00 |
| 3 | mixta_20_80 / 1.35-1.50 / pct_baja_1 | 71,98–71,98 | 2,65 € | 2 | 3–6 | 52,80 / 50,00 / 99,60 / 59,08 / 99,94 / 100,00 / 100,00 |

Mayor beneficio clasificable de **mixta_50_50 / 1.20-1.90 / reserva_50**, 47,50 €.

Mayor beneficio al incluir la referencia retrospectiva de **mixta_20_80 / 1.35-1.50 / optima_retrospectiva**, 450,08 €.

### Acumulada · Último fin de semana · Sin córners

2026-11-26T23:00:00Z a 2026-11-30T23:00:00Z · 769 evaluadas, 495 clasificables · 3,81 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_50_50 / 1.51-1.70 / fijo_5_test | 74,79–74,79 | 9,00 € | 3 | 1–3 | 58,56 / 50,00 / 99,33 / 68,54 / 100,00 / 100,00 / 100,00 |
| 2 | mixta_50_50 / 1.51-1.70 / fijo_10 | 74,66–74,66 | 18,00 € | 3 | 1–2 | 64,74 / 50,00 / 98,65 / 58,34 / 100,00 / 100,00 / 100,00 |
| 3 | mixta_50_50 / 1.51-1.70 / reserva_50 | 74,66–74,66 | 18,00 € | 3 | 2–3 | 64,74 / 50,00 / 98,65 / 58,34 / 100,00 / 100,00 / 100,00 |

Mayor beneficio clasificable de **mixta_80_20 / 1.20-1.90 / pct_alta_5**, 109,87 €.

Mayor beneficio al incluir la referencia retrospectiva de **mixta_80_20 / 1.51-1.70 / optima_retrospectiva**, 1126,24 €.

### Acumulada · Último fin de semana · Solo córners

2026-11-26T23:00:00Z a 2026-11-30T23:00:00Z · 768 evaluadas, 455 clasificables · 3,16 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | corregida / 1.20-1.34 / fijo_5_test | 65,62–65,62 | -0,65 € | 4 | 1–1 | 49,34 / 50,00 / 94,03 / 40,96 / 100,00 / 66,67 / 100,00 |
| 2 | mixta_50_50 / 1.51-1.70 / fijo_5_test | 64,65–64,65 | 1,65 € | 9 | 2–4 | 51,53 / 50,00 / 92,41 / 44,11 / 100,00 / 33,33 / 100,00 |
| 3 | corregida / 1.20-1.34 / pct_media_2 | 64,65–64,65 | -0,85 € | 4 | 2–4 | 49,15 / 48,53 / 92,80 / 38,38 / 100,00 / 66,67 / 100,00 |

Mayor beneficio clasificable de **mixta_35_65 / 1.71-1.90 / pct_alta_5**, 11,12 €.

### Acumulada · Últimos siete días · Todos

2026-11-26T14:15:00Z a 2026-12-03T14:15:00Z · 768 evaluadas, 611 clasificables · 5,09 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_35_65 / 1.71-1.90 / fijo_5_test | 73,63–73,63 | 11,70 € | 5 | 1–1 | 60,81 / 50,00 / 92,49 / 66,19 / 100,00 / 100,00 / 100,00 |
| 2 | mixta_20_80 / 1.35-1.50 / fijo_5_test | 72,59–72,59 | 9,10 € | 4 | 2–2 | 58,71 / 50,00 / 99,34 / 53,65 / 100,00 / 100,00 / 100,00 |
| 3 | mixta_20_80 / 1.35-1.50 / fijo_10 | 72,09–72,09 | 18,20 € | 4 | 3–5 | 65,06 / 50,00 / 98,68 / 40,58 / 100,00 / 100,00 / 100,00 |

Mayor beneficio clasificable de **mixta_50_50 / principal / pct_alta_5**, 77,83 €.

Mayor beneficio al incluir la referencia retrospectiva de **mixta_20_80 / 1.35-1.50 / optima_retrospectiva**, 1458,72 €.

### Acumulada · Últimos siete días · Sin córners

2026-11-26T14:15:00Z a 2026-12-03T14:15:00Z · 769 evaluadas, 564 clasificables · 3,70 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_80_20 / 1.71-1.90 / fijo_5_test | 75,57–75,57 | 18,00 € | 5 | 1–3 | 65,70 / 50,00 / 99,32 / 61,87 / 100,00 / 100,00 / 100,00 |
| 2 | mixta_80_20 / 1.71-1.90 / fijo_10 | 75,46–75,46 | 36,00 € | 5 | 1–3 | 74,76 / 50,00 / 98,62 / 46,98 / 100,00 / 100,00 / 100,00 |
| 3 | mixta_80_20 / 1.71-1.90 / reserva_50 | 75,46–75,46 | 36,00 € | 5 | 2–4 | 74,76 / 50,00 / 98,62 / 46,98 / 100,00 / 100,00 / 100,00 |

Mayor beneficio clasificable de **mixta_80_20 / principal / cai_intensiva**, 225,37 €.

Mayor beneficio al incluir la referencia retrospectiva de **mixta_80_20 / 1.51-1.70 / optima_retrospectiva**, 1621,32 €.

### Acumulada · Últimos siete días · Solo córners

2026-11-26T14:15:00Z a 2026-12-03T14:15:00Z · 768 evaluadas, 485 clasificables · 2,86 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_35_65 / 1.71-1.90 / fijo_5_test | 73,65–73,65 | 11,70 € | 5 | 1–1 | 60,66 / 50,00 / 92,61 / 66,41 / 100,00 / 100,00 / 100,00 |
| 2 | mixta_35_65 / 1.71-1.90 / fijo_10 | 71,93–71,93 | 23,40 € | 5 | 2–2 | 67,67 / 50,00 / 85,12 / 53,28 / 100,00 / 100,00 / 100,00 |
| 3 | mixta_35_65 / 1.71-1.90 / reserva_50 | 71,93–71,93 | 23,40 € | 5 | 3–3 | 67,67 / 50,00 / 85,12 / 53,28 / 100,00 / 100,00 / 100,00 |

Mayor beneficio clasificable de **mixta_35_65 / 1.71-1.90 / cai_intensiva**, 37,54 €.

### Acumulada · Histórico completo · Todos

2026-11-23T19:00:00Z a 2026-12-03T14:15:00Z · 768 evaluadas, 623 clasificables · 5,16 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_20_80 / 1.35-1.50 / fijo_5_test | 72,07–72,07 | 11,10 € | 5 | 1–3 | 60,53 / 50,00 / 99,33 / 47,16 / 100,00 / 100,00 / 100,00 |
| 2 | mixta_20_80 / 1.35-1.50 / fijo_10 | 71,75–71,75 | 22,20 € | 5 | 1–2 | 67,96 / 50,00 / 98,67 / 33,48 / 100,00 / 100,00 / 100,00 |
| 3 | mixta_20_80 / 1.35-1.50 / reserva_50 | 71,75–71,75 | 22,20 € | 5 | 2–3 | 67,96 / 50,00 / 98,67 / 33,48 / 100,00 / 100,00 / 100,00 |

Mayor beneficio clasificable de **original / 1.35-1.50 / pct_alta_5**, 51,78 €.

Mayor beneficio al incluir la referencia retrospectiva de **mixta_20_80 / 1.35-1.50 / optima_retrospectiva**, 1578,60 €.

### Acumulada · Histórico completo · Sin córners

2026-11-23T19:00:00Z a 2026-12-03T14:15:00Z · 769 evaluadas, 602 clasificables · 3,51 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_20_80 / principal / fijo_5_test | 73,28–73,28 | 16,60 € | 7 | 1–3 | 64,80 / 50,00 / 99,33 / 48,07 / 100,00 / 100,00 / 100,00 |
| 2 | mixta_20_80 / principal / fijo_10 | 72,81–72,81 | 33,20 € | 7 | 1–6 | 73,77 / 50,00 / 98,67 / 30,91 / 100,00 / 100,00 / 100,00 |
| 3 | mixta_20_80 / principal / reserva_50 | 72,81–72,81 | 33,20 € | 7 | 2–7 | 73,77 / 50,00 / 98,67 / 30,91 / 100,00 / 100,00 / 100,00 |

Mayor beneficio clasificable de **mixta_80_20 / principal / cai_intensiva**, 213,69 €.

Mayor beneficio al incluir la referencia retrospectiva de **mixta_20_80 / principal / optima_retrospectiva**, 1669,95 €.

### Acumulada · Histórico completo · Solo córners

2026-11-23T19:00:00Z a 2026-12-03T14:15:00Z · 768 evaluadas, 485 clasificables · 2,87 s en el barrido local.

| # | Estrategia / cuota / método | Puntos | P&L | N | Pos. | Componentes |
|---:|---|---:|---:|---:|---:|---|
| 1 | mixta_35_65 / 1.71-1.90 / fijo_5_test | 69,20–69,20 | 6,70 € | 6 | 1–1 | 55,99 / 50,00 / 91,49 / 57,11 / 100,00 / 66,67 / 100,00 |
| 2 | mixta_35_65 / 1.71-1.90 / fijo_10 | 66,27–66,27 | 13,40 € | 6 | 2–2 | 59,93 / 50,00 / 82,99 / 42,35 / 100,00 / 66,67 / 100,00 |
| 3 | mixta_35_65 / 1.71-1.90 / reserva_50 | 66,27–66,27 | 13,40 € | 6 | 3–3 | 59,93 / 50,00 / 82,99 / 42,35 / 100,00 / 66,67 / 100,00 |

Mayor beneficio clasificable de **mixta_35_65 / 1.71-1.90 / pct_alta_5**, 15,49 €.
