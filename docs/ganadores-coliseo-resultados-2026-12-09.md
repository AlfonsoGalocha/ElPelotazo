# Verificación local de Ganadores · 9 de diciembre de 2026

Corte observado 09/12/2026 08:58 Europe/Madrid. [Definición, fuentes y criterios](ganadores-coliseo.md).

| Periodo | Ganador anterior | Ganador corregido | Inicio Madrid | Cierre exclusivo Madrid |
|---|---|---|---|---|
| Último fin de semana | #1424 · 56,52 | #2524 · 53,13 | 04/12/2026 00:00 | 08/12/2026 00:00 |
| Última semana | #146 · 53,79 | #2524 · 53,13 | 01/12/2026 00:00 | 08/12/2026 00:00 |
| Histórico | #1424 · 58,91 | #2524 · 53,83 | 03/12/2026 21:00 | 09/12/2026 08:58 |

La tarjeta semanal anterior usaba la semana en curso desde el lunes. La nueva compara la última semana futbolística terminada. Los resultados anteriores empleaban además la escala anterior. El #2524 lidera los tres periodos observados con la ponderación predeterminada. Su método es CAI intensiva, estrategia Original, cuotas 1,30–1,70 y solo córners.

En el fin de semana y la semana cerrados, el #2524 pasa de 300,00 € a 404,36 €. En el histórico pasa de 300,00 € a 408,71 €. Ambos cierres mantienen saldo pendiente cero para el líder y el beneficio queda en 56,10 € y 60,45 €, respectivamente, después de quitar su mejor jornada.

## Activación y reconstrucción

El inventario contiene 2694 bots con fecha de creación y versión persistida. Hay 936 con transición activa registrada y 1699 con alguna decisión financiada registrada. Cuando la transición falta se conserva la primera decisión por separado, sin deducir una fecha exacta de activación.

El primer partido observado empieza el 03/12/2026 21:00. La primera captura del archivo prepartido corresponde a un partido del 23/11/2026 20:00 y la primera operación financiada reconstruible al 23/11/2026 20:45. Se examinaron 322 capturas y 2694 configuraciones. Hay 2047 configuraciones con liquidación financiada, 448 sin liquidaciones verificables para sus selecciones, 196 sin liquidaciones financiadas y 3 con políticas personalizadas fuera del replay.

## Clasificaciones

Las últimas seis columnas muestran el aporte en puntos de beneficio, crecimiento, ROI, protección, robustez y consistencia. Se suman a la base de 50 antes del redondeo. La columna de muestra indica partidos distintos y liquidaciones. El resultado sin mejor día solo quita ese P&L, conservando los tamaños históricos.

### Observado · Último fin de semana

1436 bots o configuraciones, 15274 liquidaciones antes de agrupar equivalentes y 690 posiciones agrupadas.

| Puesto | Bot | Beneficio | ROI | DD máximo | Pico | Partidos / liquidaciones | Sin mejor día | Puntuación | Benef. | Crec. | ROI pts | Prot. | Rob. | Cons. |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | #2524 · original:1.30-1.70:corners_only:cai_intensiva | 104,36 € | 43,85 % | 3,58 % | 29,64 % | 13 / 13 | 56,10 € | 53,13 | 1,45 | 1,40 | 0,34 | -1,16 | 0,68 | 0,41 |
| 2 | #2523 · original:1.30-1.70:corners_only:cai_equilibrada | 70,25 € | 44,05 % | 2,38 % | 20,41 % | 13 / 13 | 37,57 € | 52,85 | 1,28 | 1,27 | 0,23 | -0,80 | 0,59 | 0,27 |
| 3 | #2526 · original:1.30-1.70:corners_only:cai_v2_riesgo | 63,60 € | 44,07 % | 2,15 % | 18,59 % | 13 / 13 | 33,97 € | 52,75 | 1,22 | 1,23 | 0,21 | -0,73 | 0,57 | 0,25 |
| 4 | #2209 · corregida:1.30-1.70:corners_only:cai_intensiva | 93,57 € | 42,50 % | 3,58 % | 29,64 % | 12 / 12 | 45,31 € | 52,72 | 1,33 | 1,28 | 0,28 | -1,09 | 0,56 | 0,36 |
| 5 | #1448 · original:1.20-1.90:corners_only:pct_alta_5 | 63,31 € | 25,68 % | 6,45 % | 26,49 % | 18 / 18 | 23,26 € | 52,55 | 1,56 | 1,42 | 0,27 | -1,44 | 0,46 | 0,27 |
| 6 | #2208 · corregida:1.30-1.70:corners_only:cai_equilibrada | 63,05 € | 42,71 % | 2,38 % | 20,41 % | 12 / 12 | 30,37 € | 52,44 | 1,14 | 1,15 | 0,19 | -0,75 | 0,48 | 0,24 |
| 7 | #2211 · corregida:1.30-1.70:corners_only:cai_v2_riesgo | 57,07 € | 42,74 % | 2,15 % | 18,59 % | 12 / 12 | 27,44 € | 52,35 | 1,07 | 1,11 | 0,17 | -0,68 | 0,46 | 0,22 |
| 8 | #2522 · original:1.30-1.70:corners_only:cai_prudente | 43,95 € | 44,14 % | 1,49 % | 13,02 % | 13 / 13 | 23,41 € | 52,31 | 0,97 | 1,07 | 0,14 | -0,51 | 0,47 | 0,17 |
| 8 | #1525 · original:1.71-1.90:all:pct_alta_5 | 86,15 € | 50,09 % | 5,00 % | 22,61 % | 12 / 12 | 32,21 € | 52,31 | 1,30 | 1,12 | 0,26 | -0,88 | 0,38 | 0,14 |
| 10 | #1499 · original:1.51-1.70:all:cai_intensiva | 67,70 € | 40,88 % | 4,28 % | 20,89 % | 10 / 10 | 40,04 € | 52,27 | 1,01 | 1,03 | 0,18 | -0,70 | 0,52 | 0,23 |

### Observado · Última semana

1436 bots o configuraciones, 15456 liquidaciones antes de agrupar equivalentes y 690 posiciones agrupadas.

| Puesto | Bot | Beneficio | ROI | DD máximo | Pico | Partidos / liquidaciones | Sin mejor día | Puntuación | Benef. | Crec. | ROI pts | Prot. | Rob. | Cons. |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | #2524 · original:1.30-1.70:corners_only:cai_intensiva | 104,36 € | 43,85 % | 3,58 % | 29,64 % | 13 / 13 | 56,10 € | 53,13 | 1,45 | 1,40 | 0,34 | -1,16 | 0,68 | 0,41 |
| 2 | #2523 · original:1.30-1.70:corners_only:cai_equilibrada | 70,25 € | 44,05 % | 2,38 % | 20,41 % | 13 / 13 | 37,57 € | 52,85 | 1,28 | 1,27 | 0,23 | -0,80 | 0,59 | 0,27 |
| 3 | #2526 · original:1.30-1.70:corners_only:cai_v2_riesgo | 63,60 € | 44,07 % | 2,15 % | 18,59 % | 13 / 13 | 33,97 € | 52,75 | 1,22 | 1,23 | 0,21 | -0,73 | 0,57 | 0,25 |
| 4 | #2209 · corregida:1.30-1.70:corners_only:cai_intensiva | 93,57 € | 42,50 % | 3,58 % | 29,64 % | 12 / 12 | 45,31 € | 52,72 | 1,33 | 1,28 | 0,28 | -1,09 | 0,56 | 0,36 |
| 5 | #1448 · original:1.20-1.90:corners_only:pct_alta_5 | 63,31 € | 25,68 % | 6,45 % | 26,49 % | 18 / 18 | 23,26 € | 52,55 | 1,56 | 1,42 | 0,27 | -1,44 | 0,46 | 0,27 |
| 6 | #2208 · corregida:1.30-1.70:corners_only:cai_equilibrada | 63,05 € | 42,71 % | 2,38 % | 20,41 % | 12 / 12 | 30,37 € | 52,44 | 1,14 | 1,15 | 0,19 | -0,75 | 0,48 | 0,24 |
| 7 | #2211 · corregida:1.30-1.70:corners_only:cai_v2_riesgo | 57,07 € | 42,74 % | 2,15 % | 18,59 % | 12 / 12 | 27,44 € | 52,35 | 1,07 | 1,11 | 0,17 | -0,68 | 0,46 | 0,22 |
| 8 | #2522 · original:1.30-1.70:corners_only:cai_prudente | 43,95 € | 44,14 % | 1,49 % | 13,02 % | 13 / 13 | 23,41 € | 52,31 | 0,97 | 1,07 | 0,14 | -0,51 | 0,47 | 0,17 |
| 8 | #1525 · original:1.71-1.90:all:pct_alta_5 | 86,15 € | 50,09 % | 5,00 % | 22,61 % | 12 / 12 | 32,21 € | 52,31 | 1,30 | 1,12 | 0,26 | -0,88 | 0,38 | 0,14 |
| 10 | #1425 · original:1.20-1.90:all:pct_media_2 | 43,56 € | 20,73 % | 9,03 % | 30,47 % | 40 / 40 | 10,50 € | 52,30 | 2,07 | 1,91 | 0,32 | -2,86 | 0,39 | 0,47 |

### Observado · Histórico

1699 bots o configuraciones, 18900 liquidaciones antes de agrupar equivalentes y 855 posiciones agrupadas.

| Puesto | Bot | Beneficio | ROI | DD máximo | Pico | Partidos / liquidaciones | Sin mejor día | Puntuación | Benef. | Crec. | ROI pts | Prot. | Rob. | Cons. |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | #2524 · original:1.30-1.70:corners_only:cai_intensiva | 108,71 € | 32,09 % | 10,69 % | 29,64 % | 17 / 17 | 60,45 € | 53,83 | 1,80 | 1,76 | 0,39 | -1,65 | 0,89 | 0,63 |
| 2 | #1525 · original:1.71-1.90:all:pct_alta_5 | 114,52 € | 45,96 % | 6,43 % | 22,61 % | 16 / 16 | 60,58 € | 53,71 | 1,74 | 1,62 | 0,43 | -1,17 | 0,78 | 0,30 |
| 3 | #2523 · original:1.30-1.70:corners_only:cai_equilibrada | 72,99 € | 32,71 % | 6,75 % | 20,41 % | 17 / 17 | 40,31 € | 53,63 | 1,60 | 1,60 | 0,30 | -1,12 | 0,77 | 0,47 |
| 4 | #2526 · original:1.30-1.70:corners_only:cai_v2_riesgo | 66,07 € | 32,75 % | 6,09 % | 18,59 % | 17 / 17 | 36,44 € | 53,50 | 1,52 | 1,55 | 0,27 | -1,01 | 0,74 | 0,43 |
| 5 | #2209 · corregida:1.30-1.70:corners_only:cai_intensiva | 97,79 € | 30,72 % | 10,41 % | 29,64 % | 16 / 16 | 49,53 € | 53,48 | 1,68 | 1,64 | 0,36 | -1,57 | 0,76 | 0,61 |
| 6 | #1522 · original:1.71-1.90:all:fijo_10 | 73,80 € | 46,12 % | 3,33 % | 16,97 % | 16 / 16 | 33,10 € | 53,20 | 1,53 | 1,45 | 0,28 | -0,83 | 0,58 | 0,19 |
| 7 | #2208 · corregida:1.30-1.70:corners_only:cai_equilibrada | 65,74 € | 31,30 % | 6,62 % | 20,41 % | 16 / 16 | 33,06 € | 53,19 | 1,45 | 1,47 | 0,26 | -1,06 | 0,65 | 0,42 |
| 8 | #1448 · original:1.20-1.90:corners_only:pct_alta_5 | 64,12 € | 19,21 % | 6,45 % | 26,49 % | 23 / 23 | 24,07 € | 53,17 | 1,86 | 1,71 | 0,30 | -1,74 | 0,56 | 0,47 |
| 9 | #2517 · original:1.30-1.70:corners_only:pct_alta_5 | 59,74 € | 23,55 % | 5,84 % | 22,62 % | 17 / 17 | 36,37 € | 53,13 | 1,45 | 1,55 | 0,25 | -1,19 | 0,80 | 0,27 |
| 10 | #2211 · corregida:1.30-1.70:corners_only:cai_v2_riesgo | 59,50 € | 31,34 % | 5,97 % | 18,59 % | 16 / 16 | 29,87 € | 53,07 | 1,38 | 1,42 | 0,23 | -0,97 | 0,62 | 0,38 |

### Reconstruido · Histórico

2047 bots o configuraciones, 43508 liquidaciones antes de agrupar equivalentes y 1259 posiciones agrupadas.

| Puesto | Bot | Beneficio | ROI | DD máximo | Pico | Partidos / liquidaciones | Sin mejor día | Puntuación | Benef. | Crec. | ROI pts | Prot. | Rob. | Cons. |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | #2151 · original:1.20-1.90:all:fijo_5_test | 60,85 € | 12,42 % | 7,47 % | 28,75 % | 98 / 98 | 28,95 € | 55,70 | 3,81 | 3,63 | 0,41 | -4,01 | 1,48 | 0,38 |
| 2 | #1425 · original:1.20-1.90:all:pct_media_2 | 69,98 € | 12,13 % | 9,40 % | 31,00 % | 98 / 98 | 33,32 € | 55,62 | 4,09 | 3,70 | 0,40 | -4,46 | 1,52 | 0,38 |
| 3 | #1424 · original:1.20-1.90:all:pct_baja_1 | 35,87 € | 12,32 % | 4,59 % | 16,68 % | 98 / 98 | 17,12 € | 55,09 | 2,66 | 2,90 | 0,39 | -2,35 | 1,12 | 0,37 |
| 4 | #1448 · original:1.20-1.90:corners_only:pct_alta_5 | 80,18 € | 12,54 % | 9,75 % | 27,74 % | 44 / 44 | 38,36 € | 55,01 | 3,06 | 2,72 | 0,29 | -2,85 | 1,14 | 0,65 |
| 5 | #2540 · corregida:1.35-1.50:corners_only:seis_por_ciento | 93,39 € | 15,62 % | 11,67 % | 39,99 % | 30 / 30 | 73,14 € | 54,83 | 2,57 | 2,82 | 0,29 | -3,17 | 1,85 | 0,47 |
| 6 | #1445 · original:1.20-1.90:corners_only:fijo_10 | 52,70 € | 11,98 % | 6,67 % | 20,52 % | 44 / 44 | 27,00 € | 54,47 | 2,48 | 2,38 | 0,28 | -2,07 | 1,02 | 0,39 |
| 7 | #1525 · original:1.71-1.90:all:pct_alta_5 | 114,02 € | 26,34 % | 17,34 % | 24,00 % | 30 / 30 | 60,15 € | 54,35 | 2,69 | 2,35 | 0,48 | -2,39 | 1,11 | 0,10 |
| 8 | #2681 · original:1.20-1.90:corners_only:seis_por_ciento | 100,74 € | 12,26 % | 11,87 % | 36,05 % | 44 / 44 | 47,54 € | 54,33 | 3,27 | 2,83 | 0,29 | -3,66 | 1,20 | 0,39 |
| 9 | #1522 · original:1.71-1.90:all:fijo_10 | 76,90 € | 25,63 % | 12,50 % | 18,35 % | 30 / 30 | 36,20 € | 54,23 | 2,41 | 2,15 | 0,47 | -1,79 | 0,88 | 0,10 |
| 10 | #95 · corregida:1.35-1.50:corners_only:pct_alta_5 | 64,58 € | 13,53 % | 8,59 % | 35,38 % | 32 / 32 | 49,16 € | 54,08 | 2,32 | 2,48 | 0,26 | -2,84 | 1,54 | 0,33 |

## Sensibilidad

| Ponderación | Beneficio / crecimiento / ROI / protección / robustez / consistencia | Fin de semana | Semana | Histórico |
|---|---|---|---|---|
| Predeterminada | 15 / 20 / 10 / 35 / 15 / 5 | #2524 · 53,13 | #2524 · 53,13 | #2524 · 53,83 |
| Mayor protección | 10 / 15 / 10 / 45 / 15 / 5 | #2524 · 51,96 | #2524 · 51,96 | #1525 · 52,39 |
| Mayor rendimiento | 20 / 30 / 15 / 20 / 10 / 5 | #1423 · 55,15 | #1423 · 55,67 | #2524 · 55,92 |

Con más peso de protección, el histórico cambia al #1525. Con más peso de rendimiento, el #1423 lidera ambos periodos cerrados con un pico del 65,60 %. Su beneficio del fin de semana cae de 77,60 € a 13,80 € al retirar su mejor día. La sensibilidad es descriptiva y muestra el coste de cambiar la preferencia por riesgo.

## Conciliación

Se verificó residuo cero en los tres rankings observados antes de agrupar. Un ejemplo que distingue ambos relojes es:

Las comprobaciones de calendario incluyen lunes–martes con cambio horario, viernes–sábado y mes cruzado. También se verificaron los Top 10, filtros, paginación y fichas en 375, 390, 430 y 1920 píxeles.
