# Centro de conclusiones del Centro de Bots

## Base de integración

La rama de integración parte de `d36942f`, punta publicada de
`codex/capital-lab-replay`, y contiene `13e9c1c`, punta del Gran Senado.
Strategy Lab, Capital Lab y `capital-batch-v1/replay-7` son consumidores
independientes de los mismos históricos. Se conservaron sus interfaces,
fórmulas, filtros y reglas de liquidación.

Antes del cambio, Arena clasificaba por instantáneas de cada bot,
Coliseo remuestreaba universos comparables, el Supervisor registraba
evaluaciones por bot y el Senado archivaba sesiones y contrastes.
El Centro de conclusiones reúne las lecturas en una evaluación científica
versionada. Mantiene el catálogo, Arena, Coliseo, Supervisor, Senado,
evolución e histórico en navegación avanzada. Coliseo tiene una vista
de tablas con la distribución ya calculada y la ruta anterior redirige
a ella. Sus endpoints avanzados de ranking, campeón, duelo y detalle
siguen disponibles.

### Componentes y actualizaciones

- `bot_research.py` verifica procedencia, consolida el inventario,
  proyecta las dimensiones de evaluación y registra experimentos.
- `bot_research_statistics.py` calcula puntuaciones emparejadas, intervalos
  descriptivos por fechas, calibración, concentración temporal y Holm.
- `bot_research_runs` conserva instantáneas y sus firmas. Las tablas
  `bot_research_experiments` y `bot_research_evaluations` separan el protocolo
  congelado de su evaluación final. PostgreSQL impide reescribir filas.
- El scheduler ejecuta la actualización junto a su ciclo de investigación.
  La tarea comprueba señales de cambios de resultados, capturas, estado
  de bots, configuraciones, Senado y vencimientos. Una firma equivalente
  reutiliza el resultado. Un bloqueo transaccional evita dos ejecuciones
  simultáneas. La actualización consulta los archivos locales sin descargar
  datos del proveedor ni requerir un agente externo.
- La API sirve una proyección de lectura para el inicio y páginas de
  selección, segmentos, calibración, experimentos y capital. Las tablas
  grandes se consultan por páginas y su desplazamiento es local.

## Qué evidencia entra

| Estrato | Regla | Lectura inicial |
|---|---|---:|
| A. Prospectiva operativa | Resultado y liquidación registrados, decisión anterior al inicio y evento concordante con captura verificable | 21 eventos únicos en 19 partidos |
| B. Histórica prepartido | Captura congelada, predicción activa o archivada, cuota histórica, referencia independiente, identificador de modelo y resultado | 799 eventos únicos en 249 partidos y 12 fechas |
| C. Retrospectiva reproducible | Replay de Capital Lab sobre la misma selección y cronología de cada comparación | 284 universos de selección con evidencia verificable. Capital se muestra en un universo de referencia |
| D. Incompleta | Referencias, cronología o resultado insuficientes para la comprobación correspondiente | 203 eventos históricos y 61 eventos operativos ajenos al subconjunto A |

A y B pueden solaparse. Las cifras de las dos fuentes se presentan por
separado. La verificación contrasta IDs de la cuota y de las citas
independientes, fechas, valor observado e identidad del partido. Recupera
predicciones históricas de `prediction_snapshots` si la fila activa fue
sustituida. Cuando una captura antigua carece de política dinámica,
expone la versión de su esquema archivado como tal. Los experimentos
nuevos requieren una política explícita y congelada. El resultado
deportivo se obtiene con la regla ya usada por Strategy Lab. Un cambio
económico +2 se clasifica por competición, mercado y prueba documental,
y queda fuera de Brier, log loss y calibración.

La unidad deduplicada es partido–mercado. Para la comparación predictiva,
cada partido pesa una vez, promediando sus mercados. El remuestreo
mantiene juntos los partidos y mercados de cada fecha de Madrid.
El número de fechas es un recuento de bloques aproximados, con posible
dependencia entre fechas y competiciones. Con esta historia, se evita
estimar un tamaño efectivo de muestra escalar.

## Inventario operativo y selección

- 2.526 bots registrados, con 2.522 activos, tres borradores y uno
  archivado. Hay 2.526 configuraciones distintas al comparar parámetros,
  universo, perfil, calendario y exposición. Nombres e IDs quedan fuera
  de la firma.
- 13.012 decisiones ganadas o perdidas registradas con 82 eventos únicos
  partido–mercado. La procedencia estricta acepta 21 de estos eventos.
  Hay 1.044 configuraciones con algún evento prospectivo verificable.
  El máximo de cualquier configuración es 16 eventos verificados.
- Los 2.526 grupos de configuración están en el tramo 0–29 de liquidaciones
  únicas verificadas. Los tramos 30–49, 50–99, 100–199, 200–499, 500–999
  y 1.000 o más tienen cero configuraciones en el primer corte.
- Capital Lab tenía 65.659 liquidaciones prospectivas persistidas en
  la lectura. Los replays en memoria aparecen como evidencia retrospectiva.
- De 284 universos de selección por estrategia, banda, cohorte, ámbito y
  modalidad, 237 dieron ROI fijo positivo retrospectivo. El máximo fue
  46 partidos por universo. Ninguno alcanza 100. En 36, el ROI positivo
  desaparece al quitar la mejor fecha. En 103, las dos mitades tienen
  signo opuesto. Hay 166 universos adicionales con huella idéntica de
  selecciones. Los grupos de candidaturas aplican además un solapamiento
  Jaccard del 90 % sobre los eventos seleccionados.
- 36 universos tienen un intervalo Brier descriptivo por debajo de cero
  en sus propias selecciones. Esa cifra procede de un barrido de 284
  universos relacionados y sirve para generación de hipótesis. Las ocho
  estrategias globalmente emparejadas comparten eventos y referencias.
  Sus resultados se presentan a continuación.

## Comparación predictiva y calibración

Δ indica la pérdida de la estrategia menos la pérdida del mercado sin
margen. Un valor negativo favorece a la estrategia. Son intervalos
descriptivos por bloques de fecha del mismo universo, con 249 partidos
compartidos en 12 fechas. Cada estrategia tiene también AUC descriptiva,
sesgo, log loss e intervalos segmentados en la pantalla de evidencia.

| Estrategia | Δ Brier | Intervalo descriptivo | Δ log loss |
|---|---:|---:|---:|
| Original | +0,00307 | −0,00438 a +0,00939 | +0,00593 |
| Corregida | +0,00643 | −0,00258 a +0,01418 | +0,01295 |
| Mixta 80/20 | +0,00094 | −0,00515 a +0,00597 | +0,00139 |
| Mixta 65/35 | −0,00015 | −0,00519 a +0,00397 | −0,00082 |
| Mixta 50/50 | −0,00083 | −0,00475 a +0,00236 | −0,00210 |
| Mixta 35/65 | −0,00108 | −0,00384 a +0,00119 | −0,00250 |
| Mixta 20/80 | −0,00090 | −0,00248 a +0,00040 | −0,00202 |
| Mercado | 0 | Referencia | 0 |

Los siete intervalos globales abarcan cero. La mezcla 35/65 presenta una
diferencia observada favorable, con incertidumbre compatible con un
resultado desfavorable. El original y la corregida muestran error
observado superior al mercado en esta muestra. Ninguna estrategia ha
demostrado valor incremental independiente.

Se registraron 1.142 segmentos de familia, versión, política y estrategia,
con 2.152 tramos ocupados. Ningún tramo reúne 30 partidos y cinco fechas.
En córners, los tramos 90–95 % y 95–100 % tienen una sola observación
por combinación de versión y estrategia en la evidencia verificada.
Por ello la evaluación deja abierta la hipótesis de descalibración
extrema. La pantalla permite filtrar córners sin alterar el modelo.

## Protocolo y decisión científica

La primera evaluación produjo cero candidaturas para seguimiento.
El Senado conservaba tres sesiones. La sesión 3, del 6 de diciembre,
tenía cero hipótesis nuevas publicadas. El Supervisor anterior clasificó
2.525 bots como experimentales y uno como archivado. Arena tenía 170
huellas de selección en sus 2.526 instantáneas acumuladas. Las huellas de
Arena y las del barrido histórico describen universos diferentes.

Se registraron dos contrastes prospectivos para Original y Corregida y un
control de mercado. Los tres fijan importe de 10 € virtuales, banda
principal, principales, sin córners, modelo 185, versión de corrección
archivada, política dinámica y modalidad automática. Cada par se puntúa
sobre las mismas selecciones del control de mercado, tomadas después de
congelar el protocolo, con liquidación registrada antes de su cierre del
**7 de marzo de 2027, 12:59 UTC**. La selección de un método de capital
se reserva al análisis de exposición y sensibilidad.

Los checkpoints 30, 50, 100, 200, 500 y 1.000 son descriptivos. El único
corte confirmatorio del protocolo fija 100 partidos, 10 fechas y una
diferencia material de 0,005 Brier. Se contrasta el signo del promedio
por fecha y se ajusta con Holm para la familia de contrastes vencidos.
El contraste se apoya en una aproximación de independencia entre
bloques diarios. Con solapamiento temporal grave, versiones inestables o
muestra escasa, la conclusión se limita a ese diseño y puede quedar
inconclusa. Los votos del Senado se conservan como contexto de investigación.

Una candidatura futura requiere ROI fijo favorable con intervalo
descriptivo positivo, estabilidad en las dos mitades, sensibilidad a la
mejor fecha y comparación predictiva favorable. Se ordenan por cobertura
temporal y muestra verificable, se agrupan candidaturas con solapamiento y
se abren como máximo cuatro plazas. Se congela el universo de cada
nominación antes de acumular evidencia. La primera evaluación deja las
cuatro plazas vacías y mantiene el control prospectivo.

Coliseo conserva el remuestreo conjunto de jornadas y las comprobaciones
de reconstrucción y versión. La vista avanzada muestra mediana, P5,
P25, P75, P95 y capital final medio del peor 5 % cuando hay al menos cinco
bloques de origen. Se conserva la restricción del Coliseo frente a jornadas
solapadas y faltas de evidencia de asignación. El número de trayectorias
simuladas describe precisión numérica, mientras que los grupos originales
siguen siendo la base de la evidencia.

## Métricas técnicas e integridad

La evaluación real 4 consumió 39 consultas SQL, 10,70 s de proceso
incluido arranque, 8,76 s dentro del servicio, 8,76 s de CPU total
usuario+sistema y aproximadamente 366 MiB de RSS. La instantánea
ocupó 167.773 bytes en PostgreSQL. Reintentar el mismo estado ejecutó
13 consultas y devolvió la evaluación 4. Una transacción concurrente
con el mismo bloqueo impidió iniciar otro cálculo.

La prueba sintética aislada del inventario sobre SQLite tardó 0,271 s
con 5.000 configuraciones y 0,434 s con 10.000, con cuatro consultas
por prueba y aproximadamente 242 MiB de RSS máximo del proceso.
Mide agrupación de configuraciones sin liquidaciones. La medición real
anterior cubre PostgreSQL y el cálculo estadístico.

El backup previo a la migración es un dump PostgreSQL de 1,1 GiB con
índice de 475 entradas verificado. La comparación de filas con el
backup encontró cero diferencias en las 227.060 decisiones, 13.012
liquidaciones de bots, 2.526 balances, 65.659 liquidaciones de Capital Lab
y tres sesiones del Senado. Se conservaron las imágenes de rollback de
backend, frontend y scheduler. PostgreSQL y su volumen siguieron en uso.

Las 90 pruebas focalizadas cubrieron evidencia emparejada, filtro temporal,
calibración, cohortes pequeñas y contradictorias, deduplicación, Holm,
inmutabilidad lógica de experimentos, Arena, Coliseo, Supervisor, Senado,
Early Payout y replay 7. El despliegue local confirmó la ruta antigua de
Coliseo, los menús avanzados y la respuesta de ambos laboratorios.
El navegador verificó inicio, calibración de córners y validación a
375, 390, 430, 768 y 1.920 px, sin desbordamiento de página. Mediana
local de carga del inicio en cinco anchos, 0,189 s. El manifiesto PWA y
el service worker respondieron 200. Las capturas de 390 y 1.920 px y el
JSON de evidencia están en `Downloads/ElPelotazo-centro-conclusiones`.

## Limitaciones y decisiones pendientes

La muestra todavía carece de evidencia independiente favorable. Un
modelo congelado puede dejar de contener nuevos pronósticos al cambiar
la versión de producción. En ese caso cabe cerrar el experimento como
inconcluso y abrir una versión nueva con un control contemporáneo.
No se sustituyen retrospectivamente el modelo ni la política.

La primera versión cuantifica equivalencia exacta y solapamiento de
candidaturas. Una matriz global de correlación de retornos y similitud
de exposición requeriría comparar universos y trayectorias igualmente
observables. El estado operativo anterior de deterioro se conserva en
Supervisor. El juicio confirmatorio nuevo distingue validación,
refutación e inconclusión y mantiene un único corte para cada protocolo.

El comparador de capital usa replays emparejados de un universo de
referencia, con importe fijo como control. No emite una clasificación
general de métodos fuera de muestra. Las primeras validaciones prueban
la hipótesis predictiva y no estiman el rendimiento futuro de métodos de
capital. La primera lectura registra escasez de fechas y procedencia
incompleta. Esos casos se muestran en la interfaz.

## Referencias

- Kelly, J. L. (1956). El criterio logarítmico define un objetivo bajo
  ciertos supuestos de probabilidades y repetición. [A New Interpretation of Information Rate](https://doi.org/10.1002/j.1538-7305.1956.tb03809.x)
- Baker, R. y McHale, I. (2013). La incertidumbre en las probabilidades
  estimadas cambia la decisión de dimensionamiento. [Optimal Betting Under Parameter Uncertainty](https://doi.org/10.1287/deca.2013.0271)
- Gneiting, T. y Raftery, A. E. (2007). Las reglas propias permiten evaluar
  probabilidades y compararlas con un control. [Strictly Proper Scoring Rules, Prediction, and Estimation](https://doi.org/10.1198/016214506000001437)
- Rockafellar, R. T. y Uryasev, S. (2000). La medida de cola caracteriza
  resultados adversos bajo una distribución modelada. [Optimization of Conditional Value-at-Risk](https://sites.math.washington.edu/~rtr/papers/rtr179-CVaR1.pdf)
- Busseti, E., Ryu, E. K. y Boyd, S. (2016). El crecimiento logarítmico
  admite restricciones de riesgo de drawdown. [Risk-Constrained Kelly Gambling](https://web.stanford.edu/~boyd/papers/kelly.html)
- Bailey, D. H. y colaboradores. La búsqueda amplia de estrategias
  aumenta el riesgo de sobreajuste. [The Probability of Backtest Overfitting](https://doi.org/10.21314/jcf.2016.322)
- Holm, S. (1979). El ajuste secuencial controla el error familiar con
  valores p válidos bajo dependencia entre las pruebas. [A Simple Sequentially Rejective Multiple Test Procedure](https://www.jstor.org/stable/4615733)
