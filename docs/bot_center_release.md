# Centro de Bots · Informe de validación

## Interfaz

La Arena heredaba `display:flex`, `flex-direction:column` y `min-height:402px` de `.lab-panel`. El propio formulario alineaba sus elementos al final de ese eje. El resultado fue un formulario de 546 px, con siete filas de etiquetas y un botón aparte, en las cinco resoluciones medidas.

El formulario ahora usa una cuadrícula propia en dos filas en escritorio, 156 px de alto. A 820 × 1180 ocupa tres filas de etiquetas y a 390 × 844 se dispone en dos columnas. La clasificación comienza inmediatamente debajo. Durante la comprobación, la página no superó el ancho de la ventana en ninguna pestaña. Las tablas secundarias anchas mantienen desplazamiento dentro de su panel. En móvil la Arena convierte las filas en fichas compactas.

Resumen, Bots activos, catálogo, Arena, Supervisor, Élite, propuestas, campeones e Histórico consultan páginas del servidor. Las páginas de documentación del bot incluyen operaciones, informes, versiones y cambios de estado paginados. El límite por defecto es 25, con tamaños de 10, 25, 50 y 100. Búsqueda y ordenación se aplican antes del límite y los enlaces preservan los filtros. Los indicadores del Resumen se agregan en SQL globalmente. Favoritos se guardan en el navegador, y la selección se mantiene en la sesión.

El comparador admite de dos a cuatro bots, incluso de páginas distintas. Usa el periodo común más reciente, muestra las diferencias de universos y configuraciones y reconoce un control emparejado cuando coinciden las selecciones liquidadas, el capital de apertura, el volumen y el pico comprometido. La ficha y el comparador calculan los acumulados de capital y aciertos en SQL y entregan una curva condensada de hasta aproximadamente 200 puntos por bot. Muestran una advertencia cuando falta evidencia.

Los accesos antiguos a la Banca del bot redirigen al Centro de Bots. Sus datos y endpoints históricos siguen disponibles en el backend.

## Evaluaciones

Capital Lab clasifica replays retrospectivos. La Arena lee una clasificación prospectiva materializada sobre decisiones congeladas. Su puntuación reutiliza la escala, los pesos, el crecimiento ajustado y la consistencia de `capital-quality-v1` donde hay datos. La cobertura acumulada alcanza el 30 % si existen al menos dos días de liquidaciones. Los criterios restantes quedan no evaluables y producen un intervalo de puntuación. El Supervisor conserva sus métricas de calibración compartidas, su muestra fuera de muestra y sus umbrales de evidencia. Campeón-Aspirante utiliza la evaluación prospectiva y los periodos de persistencia existentes.

Los escenarios Monte Carlo que solo consumen la probabilidad base conservan su semilla y sus 2.000 trayectorias. Se omiten escenarios hipotéticos cuya salida no es consumida por la Arena y el Supervisor. Las cargas batch conservan apuestas, reglas de exposición y fórmulas. Las liquidaciones, las decisiones y sus movimientos de banca se escriben en la misma transacción; se verificaron reintentos y dos llamadas concurrentes con un solo asiento.

## Catálogo local

PostgreSQL local tenía 2.019 bots al inicio. El catálogo base cubre 8 estrategias × 6 rangos × 3 cohortes × 14 configuraciones, con 2.016 bots de catálogo y tres externos. La cifra original de 1.584 correspondía a once configuraciones. Las tres políticas de CAI v2 añaden 432 combinaciones. La detección automática encontró además la configuración fija de 5 € ya existente en Capital Lab y añadió 144 borradores. La fracción optimizada congelada para un universo concreto no se combina automáticamente con otros universos.

Después del despliegue, PostgreSQL registró 2.163 bots, de los que 2.160 pertenecen al catálogo. Había 1.586 activos, 576 borradores, uno archivado, 8.138 decisiones y cero liquidaciones a las 16:10 de Madrid del 3 de diciembre de 2026. Los activos conservaron su estado. Los borradores adicionales requieren activación explícita. El scheduler usa la configuración vigente para descubrir altas y su identidad determinista para conservar los bots existentes.

## Migraciones

La inicialización aplica SQL versionado 004–008 bajo un bloqueo transaccional de PostgreSQL, con checksum e historial. El ORM prepara el esquema base. Se probaron un PostgreSQL nuevo, una actualización desde la imagen antigua con banca y bot existentes, una segunda ejecución y dos llamadas concurrentes. Se comprobó que la configuración anterior solo acepta el cierre de vigencia al crear una nueva versión. El historial de transiciones de ciclo de vida comienza con la instalación del registro; la ficha muestra el último estado conocido cuando faltan eventos anteriores verificables.

La comprobación PostgreSQL se hizo con bases aisladas. Los datos sintéticos nunca se dirigieron al PostgreSQL de ElPelotazo. Para repetir la carga, ejecutar `scripts/benchmark-bot-center.py` con `DATABASE_URL` apuntando a una base PostgreSQL vacía cuyo nombre empiece por `bot_center_synthetic`. El script rechaza un nombre diferente o un esquema con bots existentes.

## Carga de PostgreSQL aislada

Se activaron 2.016 bots sintéticos y se ampliaron las jornadas de 10 a 25, 50 y 100 partidos. En cada etapa se agruparon varios inicios simultáneos. Las capturas y liquidaciones procesan los partidos nuevos de la etapa. Arena y Supervisor evalúan el histórico acumulado. Las pruebas de catálogo de 5.000 y 10.000 añaden bots sintéticos con snapshots de Arena sin liquidaciones propias, conservando el histórico lleno de los 2.016 activos.

| Partidos acumulados | Captura | SQL de captura antes → después | Liquidación | SQL de liquidación antes → después | Arena | Supervisor | Decisiones / liquidaciones | Base MiB | RSS pico MiB |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 24,60 s | 18152 → 757 | 8,69 s | 10692 → 78 | 8,69 s | 4,54 s | 17280 / 10668 | 39,04 | 331.1 |
| 25 | 34,68 s | 26792 → 844 | 9,61 s | 15804 → 159 | 12,88 s | 7,85 s | 43200 / 26392 | 79,79 | 375.6 |
| 50 | 78,90 s | 44072 → 1016 | 25,49 s | 26125 → 216 | 29,82 s | 15,94 s | 86400 / 52432 | 144,94 | 457.3 |
| 100 | 119,08 s | 87272 → 1448 | 34,12 s | 46569 → 376 | 44,44 s | 51,45 s | 172800 / 98858 | 268,47 | 622.7 |

La referencia anterior corresponde al primer corte de esta tarea, con lecturas por lotes y escritura de cada fila por separado. Ambos barridos tuvieron solapamiento de CPU durante parte de la ejecución: los recuentos SQL y de filas son comparables directamente; los tiempos ilustran la carga local y no constituyen una prueba de capacidad en infraestructura dedicada.

En el tramo final, la captura consumió 99,33 s de CPU del proceso y la liquidación 30,76 s. Arena y Supervisor consumieron 40,14 y 44,95 s de CPU, respectivamente. La observación puntual de PostgreSQL durante la carga fue de 120 % de CPU y 1,48 GiB de memoria de contenedor. La memoria de proceso se registró como máximo acumulado de RSS. La consulta de la página 40 de decisiones utilizó `ix_bot_decision_kickoff_page` mediante un recorrido de solo índice; la parte de paginación ejecutó en 0,33 ms sobre 172.800 filas. El tiempo total de API también incluye el conteo y el JSON.

Los reintentos de captura y liquidación devolvieron cero inserciones en las cuatro etapas y al final cada ledger satisfizo la igualdad exacta en céntimos. La repetición de captura en el tramo final pasó de 869 consultas y 12,61 s a 5 consultas y 1,21 s.

### Latencia HTTP con 10.000 bots

Tres peticiones por ruta a una API aislada, con 172.800 decisiones persistidas. La página 40 pidió 25 filas. El Supervisor mostró los 2.016 bots evaluados.

| Ruta | Mediana | Intervalo observado |
|---|---:|---:|
| Directorio, orden por nombre | 96 ms | 86–115 ms |
| Búsqueda en directorio | 85 ms | 77–95 ms |
| Arena | 97 ms | 94–104 ms |
| Supervisor | 144 ms | 132–150 ms |
| Decisiones | 571 ms | 417–617 ms |
| Ficha de análisis | 43 ms | 41–44 ms |
| Comparación de dos bots | 55 ms | 53–58 ms |

La consulta optimizada de la Arena acota la lectura del Supervisor a los bots de la página. Antes de ese cambio, la misma página en el barrido de 10.000 bots tardó 9,23 s. Capital Lab respondió con HTTP 200 durante la carga en 17 sondeos después de arrancar la API aislada, con 0.02–2.12 s observados. El historial global aún tiene coste de conteo y serialización en páginas con muchas alternativas; una página de 25 decisiones pesó 146 kB en el escenario sintético.


## Validación de entrega

Se ejecutaron 96 pruebas focalizadas de Centro de Bots, CAI y Capital Lab, con 95 aprobadas y una omitida. La validación en navegador cubrió las ocho pestañas a 1920 × 1080, 1600 × 900, 1366 × 768, 820 × 1180 y 390 × 844. La comprobación de migraciones y concurrencia se ejecutó en PostgreSQL 16 aislado.

Antes de un lanzamiento, queda medir la capacidad sostenida con una flota de 5.000 o 10.000 bots **activos** y con mercados de córners liquidados. La prueba masiva de captura y liquidación cubrió 2.016 activos y utilizó un mercado sintético de resultado de partido. Las pruebas a 10.000 miden escala de lectura y paginación. Élite y Campeón-Aspirante siguen dependiendo de la evidencia prospectiva que se acumule con el uso, y el índice prospectivo todavía expone cobertura parcial.
