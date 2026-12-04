# ElPelotazo v3.0 · Expansión experimental

Auditoría y despliegue local del 30 de noviembre de 2026. El [detalle de cobertura](v3-coverage.json) contiene temporadas disponibles, estados y cobertura por temporada, mercados, casas, antigüedad de las cuotas y procedencia local. La [validación temporal](v3-validation.json) desglosa las métricas por liga, versión y mercado.

Se inspeccionaron PostgreSQL, los SQLite procesados, el CSV externo, la auditoría v2.9 y los artefactos. Ninguna candidata tenía partidos en PostgreSQL ni en los dos SQLite. El CSV ya contenía historia de varias ligas, pero sus precios carecen de un timestamp de captura verificable y no se usaron como cuotas prepartido. Durante la importación se reutilizaron las 32 respuestas de calendario de esta auditoría y sus muestras de estadísticas.

## Candidatas

El total comprende las cuatro temporadas auditadas. Para la temporada actual se indican finalizados sobre los fixtures publicados. C/T/P son córners de ambos equipos, tiros y tiros a puerta sobre hasta 20 partidos reglamentarios de cada temporada. Las cuotas se comprobaron en hasta cuatro páginas del proveedor. Se contaron los fixtures cuyo precio se observó antes del inicio con timestamp verificable.

| Competición | API ID | Ediciones auditadas | Cerradas | Finalizados | Actual | Goles / 1ª parte | C/T/P | Fixtures con cuotas futuras | Clase |
|---|---:|---|---:|---:|---:|---|---|---:|---|
| Primeira Liga | 94 | 2023–2026 | 3 | 1029 | 105/306 | 1029/1029 | 80/80/80 de 80 | 9 | A |
| Jupiler Pro League | 144 | 2023–2026 | 3 | 1068 | 117/306 | 1068/1068 | 80/80/80 de 80 | 0 | B |
| 2. Bundesliga | 79 | 2023–2026 | 3 | 1041 | 117/306 | 1041/1041 | 80/80/80 de 80 | 9 | A |
| Ligue 2 | 62 | 2023–2026 | 3 | 1118 | 117/306 | 1118/1118 | 80/80/80 de 80 | 18 | A |
| Serie B | 136 | 2023–2026 | 3 | 1308 | 139/380 | 1308/1308 | 80/80/80 de 80 | 19 | A |
| Superliga | 119 | 2023–2026 | 3 | 674 | 95/132 | 674/674 | 80/80/80 de 80 | 5 | B |
| Premiership | 179 | 2023–2026 | 3 | 791 | 89/198 | 791/791 | 79/78/79 de 80 | 12 | A |
| Bundesliga | 218 | 2023–2026 | 3 | 669 | 84/132 | 669/669 | 80/80/80 de 80 | 12 | B |
| Super League | 207 | 2023–2026 | 3 | 780 | 90/132 | 780/780 | 80/80/80 de 80 | 6 | A |
| Allsvenskan | 113 | 2023–2026 | 3 | 968 | 242/244 | 968/968 | 80/80/80 de 80 | 0 | B |
| Eliteserien | 103 | 2023–2026 | 3 | 948 | 223/240 | 948/948 | 80/80/80 de 80 | 9 | A |
| Serie A | 71 | 2023–2026 | 3 | 1510 | 370/380 | 1510/1510 | 80/80/80 de 80 | 10 | A |
| Liga Profesional Argentina | 128 | 2023–2026 | 3 | 1773 | 507/509 | 1773/1773 | 80/80/80 de 80 | 0 | B |
| J1 League | 98 | 2024–2027 | 3 | 1127 | 167/380 | 1127/1127 | 80/80/80 de 80 | 10 | B |
| K League 1 | 292 | 2023–2026 | 3 | 918 | 222/228 | 918/918 | 52/52/52 de 80 | 6 | C |
| Major League Soccer | 253 | 2023–2026 | 3 | 2111 | 528/532 | 2111/2111 | 80/80/80 de 80 | 0 | B |
| Liga MX | 262 | 2023–2026 | 3 | 1178 | 161/165 | 1178/1178 | 80/80/80 de 80 | 0 | B |

A: incorporada. B: pendiente por cuotas, volumen relativo o formato. C: cobertura irregular para determinados mercados. No hubo exclusiones definitivas D. En las elegidas hubo clasificación disponible en las cuatro temporadas y más del 98 % de partidos finalizados en las cerradas. Cero en la muestra de cuotas no demuestra que una liga nunca tenga precios.

- **Jupiler Pro League**. Sin precios futuros en las páginas observadas.
- **Superliga**. Menor volumen relativo en esta fase.
- **Bundesliga**. Menor volumen relativo en esta fase.
- **Allsvenskan**. Sin cuotas futuras en la muestra y con dos fixtures abiertos al cierre.
- **Liga Profesional Argentina**. Sin cuotas futuras en la muestra; requiere revisar su formato.
- **J1 League**. El catálogo separa el torneo de transición 2026 de la edición 2027, ya en curso.
- **K League 1**. 52/80 muestras con córners y tiros a puerta.
- **Major League Soccer**. Sin cuota futura verificada en la muestra.
- **Liga MX**. Sin cuota futura verificada en la muestra; queda revisar Apertura y Clausura.

## Importación y modelos

Portugal, Alemania, Francia, Italia, Escocia y Suiza usan las temporadas 2023/24 a 2026/27. Noruega y Brasil conservan las temporadas anuales 2023 a 2026. Se preservan ronda y estado del proveedor. Los encuentros AET/PEN se califican con el marcador reglamentario. Sus córners se mantienen sin dato cuando no se puede aislar el tiempo reglamentario.

| Competición | Fixtures | Finalizados | Goles / 1ª parte | Córners | Tiros / a puerta | Candidato | Evaluados | Predicciones iniciales |
|---|---:|---:|---|---:|---|---:|---:|---:|
| Primeira Liga | 1230 | 1029 | 1029 / 1029 | 1029 | 1029 / 1029 | #273 | 105 | 209 |
| 2. Bundesliga | 1230 | 1041 | 1041 / 1041 | 1039 | 1039 / 1039 | #274 | 117 | 171 |
| Ligue 2 | 1308 | 1118 | 1118 / 1118 | 1111 | 1113 / 1113 | #275 | 117 | 171 |
| Serie B | 1550 | 1308 | 1308 / 1308 | 1306 | 1307 / 1307 | #276 | 139 | 399 |
| Premiership | 900 | 791 | 791 / 791 | 775 | 773 / 775 | #277 | 89 | 228 |
| Super League | 822 | 780 | 780 / 780 | 775 | 775 / 775 | #278 | 90 | 114 |
| Eliteserien | 966 | 948 | 948 / 948 | 946 | 947 / 947 | #279 | 223 | 171 |
| Serie A | 1520 | 1510 | 1510 / 1510 | 1509 | 1509 / 1509 | #280 | 370 | 190 |

Las ocho ligas generaron 19 mercados del catálogo existente: 1X2, doble oportunidad, goles totales, goles por equipo, ambos marcan y córners. El entrenamiento reutiliza Poisson, Dixon–Coles, clasificadores y calibradores existentes. La evaluación externa reserva los partidos desde el 1 de enero de 2026 en ligas anuales y desde el 1 de julio en las restantes. En los datos anteriores al corte se mantiene la separación temporal del ajuste y la calibración. El JSON incluye Brier, Log Loss, ECE, acierto a umbral 0,5, cuantiles y tamaños de muestra. Para córners, el Poisson del artefacto es la referencia original.

Las cuotas retrospectivas sin captura verificable quedaron fuera. Los cortes prospectivos experimentales guardan probabilidad implícita, mercado sin margen, margen, casas, dispersión, edad e IDs de precios cuando hay un mercado completo. Aprendizaje puntúa las variantes sobre el mismo conjunto pareado y conserva comparaciones con una versión experimental anterior cuando ambas cubren la misma observación. La muestra prospectiva aún no permite comparar la eficiencia de las ligas.

## Antes y después

| Indicador | Antes | Después |
|---|---:|---:|
| Competiciones principales | 8 | 8 |
| Competiciones experimentales | 4 | 12 |
| Fixtures en las ocho ligas nuevas | 0 | 9526 |
| Finalizados en las ocho ligas nuevas | 0 | 8525 |
| Candidatos iniciales validados | 0 | 8 |
| Capturas anteriores preservadas | 67 | 67 |
| PostgreSQL | 1713 MB | 1793 MB |

La auditoría guardó 255 respuestas de catálogo, calendario, muestras estadísticas, clasificación y cuotas. La carga adicional registró 405 peticiones de estadísticas en lotes de hasta 20 partidos. El plan Pro reportó 1294 de 7500 peticiones diarias durante el despliegue, incluyendo procesos existentes. Se mantuvieron aproximadamente 31 GB libres y los candidatos iniciales ocupaban 14 MB. Docker tenía al inicio 13,83 GB de imágenes, 4,166 GB de volúmenes y 2,427 GB de caché. El scheduler conserva la reserva de 2500 peticiones y 5 GB, el orden principal y el timeout experimental de 420 segundos.

## Operación y pruebas

- El encuentro real 44959 se incluyó en Experimental y Todas y quedó fuera de Principales y del ranking oficial. Se comprobaron ficha, predicciones y Aprendizaje.
- Las dos primeras pruebas del Laboratorio, sobre los encuentros 44959 y 42047, devolvieron 19 predicciones y los 48 motivos o decisiones por encuentro en previsualización. No se persistieron cortes fuera de la ventana. Se archivaron precios reales antes del inicio para ambos.
- Los cuatro servicios quedaron operativos. Ventanas nuevas en Madrid el 30/11: Eliteserien 18:00, Serie B 19:30 y Primeira Liga 20:15. La persistencia automática y la liquidación reales quedan pendientes de esos encuentros.
- Se probó importación aislada SQLite con Primeira Liga y Brasileirão. Pasaron 23 pruebas focalizadas, TypeScript y la compilación de las imágenes. Se comprobaron aislamiento, entrenamiento temporal, liquidación y referencia de mercado. Las 67 capturas anteriores y los resultados finalizados de las doce ligas anteriores coincidieron por hash. La consulta de identificadores de API-Football no detectó duplicados. Las reglas de las estrategias, banca y bots se conservaron.
