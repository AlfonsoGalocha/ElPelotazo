# Rendimiento del Laboratorio de Capital

Mediciones locales en Docker con PostgreSQL 16 y Brave. La base contenía 134 capturas, 70 de ellas en la consulta de referencia del ámbito principal. Se midió la tabla completa de ocho estrategias desde la navegación o el envío del formulario hasta su aparición en pantalla. El perfil de la API usó un proceso aparte, contó ejecuciones SQL con eventos de SQLAlchemy y midió tiempo de pared, tiempo de CPU y pico de RSS. Las cifras son observaciones de esta instalación.

| Medición | Antes | Después | Mejora | SQL antes → después | HTTP antes → después |
| --- | ---: | ---: | ---: | ---: | ---: |
| Tabla completa en navegador, caché de aplicación fría | 9,564 s | 0,392 s | 95,9 % | — | 8 → 2 de escenarios |
| Tabla completa en navegador, recarga caliente instrumentada | 2,681 s | 0,181 s | 93,2 % | — | 8 → 2 de escenarios |
| Filtro nuevo por rango de cuota | 3,033 s | 0,272 s | 91,0 % | — | 8 → 2 de escenarios |
| Regreso a un filtro visitado | 0,244 s | 0,030 s | 87,7 % | — | 8 → 2 de escenarios |
| API, comparativa por estrategia | 3,247 s | 0,167 s | 94,9 % | 978 → 4 | 1 → 1 |
| API, comparativa por método | 21,218 s | 0,158 s | 99,3 % | 1.468 → 7 | 1 → 1 |
| API, evolución con capitalización óptima | 1,838 s | 0,834 s | 54,6 % | 350 → 3 | 1 → 1 |
| API, simulación de riesgo de 10.000 trayectorias | 1,603 s | 0,477 s | 70,2 % | 298 → 4 | 1 → 1 |
| API, seguimiento prospectivo | 0,043 s | 0,021 s | 51,2 % | 55 → 7 | 1 → 1 |

La primera petición de escenarios entrega 3,9 kB de JSON para indicadores y tabla. Antes se enviaban 38,8 kB para las ocho peticiones que alimentaban a la vez la tabla y los gráficos. Las ocho curvas completas llegan en una segunda petición de 35,8 kB. En las capturas de red de la carga inicial, Brave registró 27 peticiones totales antes y 20 después, incluidos recursos comunes. Las cifras de filtros cuentan peticiones de escenarios iniciadas durante el cambio, incluida la actualización en segundo plano.

El tiempo de CPU de la comparativa por método bajó de 18,36 a 0,12 s y el pico de RSS durante la secuencia del perfil pasó de 261,1 a 239,5 MiB. En la consulta principal de capturas, `EXPLAIN (ANALYZE, BUFFERS)` midió 0,75 ms antes y 1,70 ms después. La consulta nueva trae también las relaciones necesarias en la misma lectura. Ambas muestras leyeron los bloques desde los búferes compartidos. El coste relevante provenía de cientos de cargas de relaciones y del trabajo de calibración repetido por método y decisión. Las mediciones favorecieron agrupar consultas y usar una caché en memoria.

El perfil instrumentado de Brave registró 15 → 9 commits de React en la página, 10 → 5 del componente de comparativa y 89 → 38 ms de ejecución de JavaScript. Registró cero tareas de al menos 50 ms en esas dos cargas. El heap de JavaScript muestreado fue de 13,2 → 16,4 MiB. Estas muestras de memoria dependen del momento de la recolección y de la llegada de las curvas.

## Integridad y pruebas

- Comparación exacta de 16 respuestas entre ambas versiones sobre la misma base, con las ocho estrategias, seis rangos, ocho métodos de referencia y el método retrospectivo, filtros de competición, ámbito, mercado, fechas y jornada, optimización, Monte Carlo con semilla fija, seguimiento, paginación y CSV. Coincidieron todos los valores de los JSON comparados y los bytes del CSV.
- Prueba en PostgreSQL con reversión de la transacción. Tras consultar dos veces un partido pendiente, se registró un resultado ganado y la siguiente lectura reflejó inmediatamente los 600 céntimos de beneficio. Una prueba unitaria verifica también que la simulación se ejecuta una sola vez por revisión.
- Validación en navegador de tres cambios rápidos de filtro con latencia artificial. Brave canceló entre cinco y siete peticiones de escenarios y dejó visible el último filtro. La página 2 del historial mostró otras operaciones y 25 filas. El resumen de riesgo fue visible mientras seguía cargando Monte Carlo.
- Prueba de escalado aislada para el motor de riesgo con 3.000 operaciones sintéticas y 10.000 trayectorias. La ejecución en frío pasó de 42,675 a 19,336 s y la repetición con el resultado en caché tardó 4 ms. Los tres JSON coincidieron. Esta prueba mide exclusivamente el motor de riesgo.
- La suite unitaria local dio 825 aprobadas y un fallo por la dependencia MLflow ausente en el entorno local. La prueba de MLflow pasó en un contenedor con sus dependencias. Se validó la compilación de producción de Next.js y se ejecutaron las pruebas específicas de Capital Lab después del último ajuste de SQL.

## Comportamiento de la caché

Cada replay reutilizable incluye método y parámetros, capital inicial, filtros, versión matemática y una huella de las selecciones efectivas con resultados, orden, fechas y jornada. Las simulaciones y los diagnósticos se reutilizan por sus entradas exactas. Si cambia un dato pertinente, la siguiente lectura usa la nueva huella. Los cálculos iguales en curso se comparten dentro del proceso. El histórico de Kelly lee evidencia por lotes y aplica el corte temporal de cada decisión. El prospectivo lee tickets y liquidaciones de los ledgers persistidos y agrupa esas lecturas en la comparativa.

La caché de cálculos vive en memoria en cada proceso del backend y se llena bajo demanda. Hay un límite por número de entradas y, para los replays, también por número de tickets retenidos. El navegador limita tanto las entradas como el número de puntos de gráfico retenidos y vuelve a consultar los datos al cambiar de filtro. Los objetivos de navegación se alcanzaron en la base local medida. Un Monte Carlo frío de gran tamaño sigue siendo un cálculo intensivo y se carga aparte. La carga bajo demanda cubrió los objetivos de navegación observados.
