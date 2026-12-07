# Auditoría matemática de Capital Lab · replay 7

## Inventario

PostgreSQL contiene 16 configuraciones activas en siete familias de catálogo.
Hay seis ejecutores distintos porque la fracción óptima dimensiona con la misma
fórmula que porcentaje.
Hay 17 opciones analizables al incluir el cálculo óptimo retrospectivo sin
fila propia. La séptima banda de cuotas registrada es 1,30–1,70 y también entra
en el recálculo. Las configuraciones persistidas se mantienen identificadas
por su versión y sus parámetros originales.

| Identificador | Versión de configuración | Regla y parámetros | Estado del replay |
|---|---:|---|---|
| `fijo_10` | 1 | Solicitud de 1.000 céntimos | Correcto |
| `fijo_5_test` | 1 | Solicitud de 500 céntimos | Correcto |
| `pct_baja_1` | 1 | 1 % del efectivo libre por selección | Corregido, aritmética decimal |
| `pct_media_2` | 1 | 2 % del efectivo libre por selección | Corregido, aritmética decimal |
| `pct_alta_5` | 1 | 5 % del efectivo libre por selección. Estrés | Corregido, aritmética decimal |
| `reinversion_estandar` | 1 | 1.000 céntimos hasta 20 liquidaciones. Después, hasta 1.000 céntimos del 100 % del beneficio neto realizado positivo | Correcto. El cálculo decimal también cubre fracciones personalizadas |
| `reserva_50` | 1 | Solicitud de 1.000 céntimos. Reserva del 50 % de la banca inicial | Correcto. El cálculo decimal también cubre reservas personalizadas |
| `kelly_prudente` | 1 | ¼ de Kelly, muestra ≥30, confianza ≥0,30, mínimo 200 céntimos | Correcto con procedencia. Pendiente el significado operativo de la etiqueta de perfil |
| `kelly_moderado` | 1 | 0,35 de Kelly, muestra ≥30, confianza ≥0,30, mínimo 200 céntimos | Correcto con procedencia. Pendiente el significado operativo de la etiqueta de perfil |
| `cai_prudente` | 1 | Multiplicador 0,25, tope 3,5 %, exposición 22 %, colchón 20 % | Corregido, correlación |
| `cai_equilibrada` | 1 | Multiplicador 0,40, tope 5,5 %, exposición 35 %, colchón 15 % | Corregido, correlación |
| `cai_intensiva` | 1 | Multiplicador 0,60, tope 8 %, exposición 50 %, colchón 10 % | Corregido, correlación |
| `cai_v2_compuesta` | 2 | Perfil equilibrado. Ajuste v2 de base y colchón | Corregido, correlación |
| `cai_v2_riesgo` | 2 | Perfil equilibrado. Freno v2 de riesgo e incertidumbre | Corregido, correlación y residual duplicado |
| `cai_v2_proteccion` | 2 | Riesgo v2 más reserva de principal y retención predeterminada del 50 % del beneficio | Corregido, correlación y residual duplicado |
| `optima_mixta_80_20_1.20-1.90_no_corners_20261202T1546` | 1 | Fracción congelada 0,7554791985065443 sobre efectivo libre, disponible desde su fecha de creación | Corregido, aritmética decimal. Muestra de ajuste de 27 selecciones marcada insuficiente |
| `optima_retrospectiva` | replay 7 | Maximiza el logaritmo medio de retornos individuales en la muestra, con extremos 0 y 99,9 %, y aplica la fracción sobre el efectivo libre | Corregido, aritmética decimal y extremos. Pendiente resolver la divergencia entre objetivo individual y ejecución por lote |

## Fórmulas y límites

Todos los saldos son céntimos. Patrimonio = efectivo + comprometido + reserva.
El efectivo sale al comprometer y vuelve con el importe y el resultado neto
al liquidar. La pérdida total devuelve cero y la anulación devuelve el importe.
Los beneficios pendientes permanecen fuera del cálculo. En una coincidencia
temporal la decisión precede a la liquidación. El reloj histórico usa evidencia
registrada o una estimación de inicio + 2 h identificada en el detalle.

Fijo, reserva y la fase inicial de reinversión solicitan el importe base. Si
solo hay una solicitud fija y falta caja, se abstiene. En un lote mayor el
motor admite importes parciales. La reserva fija se separa al abrir la banca.
Porcentaje solicita `floor(fracción × efectivo libre)`. La fase madura de
reinversión solicita `min(base, floor(fracción × neto realizado positivo))`
y se abstiene con neto no positivo. El contador aumenta al liquidar, incluidas
las anulaciones. Ninguna de estas configuraciones impone un mínimo superior a
un céntimo. El redondeo de porcentaje y reserva usa el decimal publicado
en el replay 6. Por ejemplo, 100 × 0,29 produce 29 céntimos en vez de 28.

Kelly sobre patrimonio usa `f × (q×cuota−1)/(cuota−1) × factor_drawdown`.
`q` interpola entre el punto de equilibrio y la media de la probabilidad
archivada con el límite inferior de su intervalo, ponderada por confianza.
El factor de drawdown vale 1 hasta una caída del 10 %. Luego vale
`max(0,25, 1−2,5(D−0,10))`. La confianza utiliza intervalo (25 %), tamaño de muestra (20 %), fiabilidad de
mercado (15 %), calibración (15 %), acuerdo con mercado (15 %) y frescura
(10 %). Aplica las puertas de procedencia, frescura, muestra, confianza y
ventaja positiva. El factor de drawdown procede de `bot_capital.py`. El
mínimo de 200 céntimos se comprueba antes y después de prorratear. El parámetro
`profile` de estas dos configuraciones es una etiqueta y el multiplicador
efectivo es `kelly_fraction`. Los topes por perfil del Centro de Bots
pertenecen a ese servicio. Ante un intervalo original inexistente el replay
puede reproducir la abstención, pero carece de base para reconstruir una
asignación Kelly positiva.

Para métodos ordinarios, `capital-batch-v1` prorratea lo admitido como
`floor(solicitud × presupuesto / total)` cuando el total excede el presupuesto.
Una asignación por debajo de su mínimo se convierte en abstención y el
remanente queda libre. Candidaturas equivalentes conservan el mismo resultado.
El replay usa el presupuesto de efectivo, con reserva ya excluida. El motor
también admite restricciones externas de posiciones y volumen para otros
consumidores. La corrección altera su traza opcional y conserva las reglas.

### CAI por etapas

- Evidencia disponible antes del corte. Peso por observación
  `(1 + mercado igual + liga igual + banda igual)/4 × 0,5^(días/60)`.
  El prior de 24 observaciones se centra en el promedio ponderado de
  probabilidades históricas. El posterior ajusta las *odds* de la predicción
  congelada por el cociente entre *odds* posterior y de referencia.
- Incertidumbre `σ = sqrt(p(1−p)/(25+peso))`. Probabilidad robusta
  `p−min(0,35σ+0,15×ancho, max(0,p−1/cuota)/2)`, acotada inferiormente a 0,01.
  Cuando falta intervalo archivado, el método usa ancho 0,24 identificado
  como supuesto de diseño. El objetivo habitual usa la probabilidad robusta.
- Kelly positivo `k=max(0,(p_robusta×cuota−1)/(cuota−1))`. Importe teórico
  `patrimonio × min(tope_individual,multiplicador×k)`.
- Freno base `max(0,25,1−2D−0,25H−2F)`; D mide caída actual desde el pico
  y H el máximo histórico sobre beneficio realizado. F combina residual
  negativo de hasta 20 decisiones y una cuarta parte de la caída de ROI
  acotada y ponderada por muestra. Riesgo/protección restan el promedio
  de penalizaciones de ventanas 10/20/50/100, el término de ROI global
  negativo y `0,5/sqrt(25+n)`, manteniendo el freno mínimo de 0,25.
- El replay 6 omite el componente de calibración de una ventana cuando
  coincide exactamente con la muestra y el denominador del residual ya
  incluido en F. Conserva las penalizaciones de ROI, las ventanas largas
  con evidencia distinta y el ajuste de incertidumbre de cartera.
- Se multiplica la solicitud por el freno y se divide por
  `1 + 0,20×solicitudes correlacionadas + 2×importe pendiente correlacionado/patrimonio`.
  La correlación coincide por competición y día. El replay 6 excluye del
  recuento candidaturas con Kelly cero, que carecen de exposición.
- La protección v2 aparta `max(reserva fija, floor(min(inicial,patrimonio)/10)
  + floor(max(0,patrimonio−inicial)×retención))`, limitada por efectivo.
  En v2 la base del límite simultáneo y del colchón excluye esa reserva. En
  v1 el colchón es el máximo entre cero y el porcentaje del patrimonio
  menos la reserva fija. Presupuesto = máximo entre cero y el mínimo entre
  caja utilizable y límite simultáneo menos comprometido. El tope de
  exposición limita nuevos compromisos cuando cae la banca bajo posiciones
  ya abiertas. Esas posiciones conservan su importe hasta liquidar.
- CAI calcula un presupuesto conjunto y prorratea en su propio asignador.
  El importe se redondea una vez hacia abajo y cero produce abstención.
  La rama de objetivo `tail` existe para experimentos con pérdida conjunta,
  pero ninguna configuración activa la usa. `log` tampoco está registrado.
  Los filtros por cohorte limitan el universo de evidencia. En la cohorte
  mixta, mercados distintos conservan un peso base común. Cambiar esa
  transferencia, el freno persistente o la doble protección ante incertidumbre
  exige decidir el nivel de riesgo. Una ventana solapada no equivale por sí
  sola a una duplicación exacta de información.
- Las seis variantes pueden producir céntimos. `compuesta` y CAI v1 equilibrada
  coinciden con reserva fija cero cuando las diferencias de redondeo de
  beneficios y de fórmula de colchón no se materializan. Los porcentajes,
  fijo y las dos Kelly conservan variantes de parámetros. No se retira ninguna.

## Evidencia operativa de céntimos

La lectura de PostgreSQL encontró 19.114 tickets seleccionados bajo 5 €.
Todos eran prospectivos. Los CSV de operaciones y agrupaciones conservan
competición, estrategia, cuota, mercado, cohorte, efectivo, lote y restricción
cuando fue archivada. Los umbrales son estrictos y acumulativos.

| Método | <0,10 € | <0,50 € | <1 € | <2 € | <5 € | Ticket real de ejemplo |
|---|---:|---:|---:|---:|---:|---:|
| cai_equilibrada | 73 | 186 | 315 | 560 | 1.201 | 22271 |
| cai_intensiva | 87 | 160 | 282 | 450 | 952 | 22296 |
| cai_prudente | 88 | 252 | 448 | 770 | 1.573 | 30042 |
| cai_v2_compuesta | 93 | 208 | 348 | 598 | 1.243 | 22274 |
| cai_v2_proteccion | 97 | 205 | 341 | 620 | 1.291 | 15503, 15523 |
| cai_v2_riesgo | 81 | 204 | 385 | 685 | 1.347 | 22276 |
| Kelly moderado | 0 | 0 | 0 | 0 | 164 | 11716 |
| Kelly prudente | 0 | 0 | 0 | 0 | 268 | 4627 |
| Óptima congelada | 7 | 12 | 14 | 16 | 24 | 27560 |
| Porcentaje 5 % | 0 | 0 | 0 | 13 | 478 | 51592 |
| Porcentaje 1 % | 0 | 0 | 0 | 45 | 8.824 | 59307 |
| Porcentaje 2 % | 0 | 0 | 0 | 0 | 1.746 | 51590 |
| Reinversión | 0 | 0 | 0 | 1 | 3 | 92164 |

Los demás métodos registrados no tenían tickets prospectivos seleccionados
bajo 5 € en esa lectura. El histórico reconstruido puede mostrar fracciones
de importes fijos y de reserva por el prorrateo permitido en lotes.

- **#30042, 0,04 €.** Caja 276,17 €, patrimonio 288,79 €, comprometido 12,62 €
  y presupuesto 35,58 €. Cuota 1,40. P congelada 72,204 %, adaptada 71,479 %,
  robusta 71,454 % y equilibrio 71,429 %. Kelly 0,00088188. Con multiplicador
  0,25, freno 0,75871 y correlación 1, la solicitud es 4,831 céntimos. El
  presupuesto no la recortó.
- **#15503, 0,10 €.** Caja 301,47 € y presupuesto 81,95 €. A cuota 1,28, la
  P robusta 78,151 % apenas supera el 78,125 % de equilibrio. Kelly 0,00119284
  con multiplicador 0,40, freno 0,86485 y correlación 1,20 solicita 10,366
  céntimos. El historial de tres observaciones se repite en las cuatro
  ventanas y el residual exacto entraba también en el deterioro base.
- **#15523, 0,28 €.** Caja 300 €, reserva objetivo 30 € y presupuesto 85,05 €.
  Kelly 0,00265712, multiplicador 0,40 y freno 0,90 producen 28,697 céntimos.
  Aquí se aplicó el freno inicial de incertidumbre sin observaciones, una
  protección de diseño que el replay conserva.
- **#22271, 0,01 €.** CAI equilibrada, caja 198,94 €. El límite de exposición
  dejó 1 céntimo al lote aunque la ventaja era amplia. En este caso sí
  limitó el presupuesto. **#27560** tenía 0,02 € de efectivo y el porcentaje
  congelado pedía 0,01 €. **#92164** tenía 301,30 € y reinvirtió 1,30 € de
  neto realizado. Los importes porcentuales se explican con el efectivo
  y Kelly conserva su mínimo de 2 €.

## Alcance y reproducibilidad

El replay 6 aplica las correcciones solo al cálculo histórico. Conserva
las probabilidades, cuotas, selecciones, resultados y liquidaciones
originales. Los bots y ledgers operativos conservan su ruta de cálculo.
Early Payout conserva la distinción entre marcador y liquidación económica,
las modalidades por competición y el reloj verificable o estándar.

Los históricos legados pueden carecer de importe solicitado, saldo común
del lote, restricciones o intervalo de incertidumbre original. El CSV
identifica los campos ausentes y permite distinguir una reconstrucción de
una decisión archivada. El método óptimo retrospectivo optimiza una
función individual aproximada y no garantiza el óptimo del proceso
cronológico con caja comprometida. Cambiar esa función exige una decisión
de diseño. Los límites de la muestra sintética y de la histórica no
constituyen estimaciones de rentabilidad.

La reserva calculada de CAI protección se presenta con la misma regla en
resumen, comparador, clasificación y gráfico. La reclasificación de efectivo
a reserva conserva el patrimonio y se aplica después del cálculo de importes.

## Regeneración y comparación

Se comparó replay 5 con replay 6 usando la misma liquidación por modalidad,
las mismas selecciones, los mismos cortes y capitales iniciales. Se cubrieron
ocho estrategias, siete bandas de cuota, tres cohortes, 21 competiciones,
jornadas individuales, los periodos estándar y el histórico acumulado.
Se ejecutaron **138.100 combinaciones por modalidad**, de las cuales
101.919 tenían selecciones y 101.882 firmas se evaluaron sin reutilizar un
resultado previo dentro de cada barrido. **14.124** eran reconstrucciones
del ámbito de una banca prospectiva. Los archivos operativos permanecen
como evidencia y esos ámbitos se recalcularon en memoria.

El barrido encontró cero descuadres y cero diferencias de asignación entre
solicitudes equivalentes del mismo lote. Ejecutó 61 consultas SQL por
modalidad, tardó 152,04 s y 157,69 s, utilizó 147,54 s y 152,79 s de CPU y
alcanzó aproximadamente 804 MiB de RSS por proceso. Los CSV completos
ocupan 40–41 MiB por modalidad y conservan ambas versiones. Incluyen ROI,
drawdown, exposición máxima, exposición media ponderada por tiempo,
percentiles 5/25/75/95, mediana, mínimos y máximos, volumen, abstenciones,
motivos y umbrales de importes. La exposición por jornada considera el
tiempo observado dentro de cada banca independiente.

Las seis variantes CAI muestran cambios en escenarios históricos. Las
correcciones decimales corrigen un defecto numérico reproducido en pruebas
controladas y no movieron el resultado de los escenarios de esta muestra.
Los dos CAI v2 con freno de riesgo utilizaban el residual exacto repetido.
El caso de un importe pequeño por ventaja marginal o por presupuesto
residual sigue siendo válido. La prueba controlada recorrió las 17
opciones con 50, 100, 300, 500 y 1.000 € y lotes de 1, 5, 10 y 20, invirtiendo
el orden y alternando liquidaciones, rachas y solapamientos.

Ejemplo de corte comparable. Original, banda principal, todos los mercados,
histórico acumulado, banca inicial de 300 €, modo automático.

| Método | Capital final € · replay 5 → 6 | Operaciones | Importe mínimo € |
|---|---:|---:|---:|
| `fijo_10` | 320,09 → 320,09 | 163 → 163 | 2,45 → 2,45 |
| `pct_baja_1` | 305,77 → 305,77 | 178 → 178 | 1,97 → 1,97 |
| `pct_media_2` | 303,86 → 303,86 | 178 → 178 | 2,64 → 2,64 |
| `pct_alta_5` | 278,06 → 278,06 | 178 → 178 | 1,70 → 1,70 |
| `reinversion_estandar` | 218,10 → 218,10 | 25 → 25 | 10,00 → 10,00 |
| `reserva_50` | 272,82 → 272,82 | 121 → 121 | 0,01 → 0,01 |
| `kelly_prudente` | 280,19 → 280,19 | 2 → 2 | 2,97 → 2,97 |
| `kelly_moderado` | 272,93 → 272,93 | 3 → 3 | 2,02 → 2,02 |
| `cai_prudente` | 277,11 → 278,02 | 76 → 76 | 0,01 → 0,01 |
| `cai_equilibrada` | 266,48 → 267,64 | 76 → 76 | 0,02 → 0,02 |
| `cai_intensiva` | 256,29 → 257,57 | 76 → 76 | 0,03 → 0,03 |
| `cai_v2_compuesta` | 266,48 → 267,64 | 76 → 76 | 0,02 → 0,02 |
| `cai_v2_riesgo` | 271,88 → 271,24 | 76 → 76 | 0,02 → 0,02 |
| `cai_v2_proteccion` | 271,88 → 271,38 | 76 → 76 | 0,02 → 0,02 |
| `fijo_5_test` | 318,05 → 318,05 | 178 → 178 | 5,00 → 5,00 |
| `optima_mixta_80_20_1.20-1.90_no_corners_20261202T1546` | 2192,20 → 2192,20 | 41 → 41 | 0,26 → 0,26 |
| `optima_retrospectiva` | 290,89 → 290,89 | 178 → 178 | 2,31 → 2,31 |

Quedan para decisión de diseño los perfiles nominales de Kelly, la
generalización entre mercados, las penalizaciones con señales correlacionadas
pero distintas y la función objetivo de la fracción óptima. Las operaciones
legadas con traza incompleta conservan sus saldos y resultados observados.

### Verificación adicional de replay 7

La búsqueda acotada de SciPy devuelve un punto interior incluso cuando el
máximo matemático cae en un extremo. El replay 7 compara ese candidato con
los dos extremos originales, 0 y 0,999. Una muestra de solo pérdidas devuelve
exactamente cero. Una muestra de solo ganancias puede alcanzar el tope
configurado. Se mantiene la exclusión del ajuste retrospectivo del Top 3
y se conserva la fracción de las configuraciones ya congeladas.

Se recalcularon adicionalmente **7.352 escenarios de la fracción óptima
por modalidad**, con 4.220 firmas únicas, cero descuadres y 61 consultas SQL
por pasada. Los tiempos fueron 38,63 s y 39,55 s, con 35,79 s y 36,61 s de
CPU y unos 540 MiB de RSS. El barrido focalizado tomó su propia instantánea
de PostgreSQL, que ya incluía un partido más. Cada fila compara ambas
versiones sobre la misma selección y cronología dentro de esa instantánea.

Se verificaron en el despliegue local la versión de replay, el patrimonio y
la reserva entre el gráfico y el resumen, los importes entre el histórico y
CSV, las ocho filas de la comparativa y el Top 3 en ambos ámbitos. El filtro
aparece en experimentales y los datos deportivos alimentan la precisión,
Brier y log loss de ambas modalidades. Pasaron 177 pruebas y una quedó
omitida. Se conservaron las imágenes locales de rollback.
