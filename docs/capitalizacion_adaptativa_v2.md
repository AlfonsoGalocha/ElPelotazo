# CAI v2. Banca realizada y reserva efectiva

## Auditoría

CAI v1 calcula sobre el patrimonio del ledger, igual a efectivo más comprometido más reserva. El patrimonio ya incorpora el beneficio y la pérdida realizados. Las apuestas parecidas se explican por los límites de exposición, el freno, la dependencia y los cortes que comparten patrimonio mientras las posiciones siguen abiertas. En la cohorte auditada, cuatro decisiones del 2 de diciembre a las 15:09:06 UTC tuvieron exactamente 340,65 € de banca v1 y 46,88 € previamente comprometidos, con importes de 9,91 €, 7,35 €, 11,34 € y 3,40 €. La variante v2 compuesta reproduce el resultado de v1 en esta muestra.

CAI v2 explicita la base del lote, concilia la identidad contable y guarda la versión en cada decisión. Las configuraciones v1 y v2 usan escenarios de Capital Lab distintos. El Centro de Bots permite elegir ambas versiones y el catálogo de la Arena incorpora las tres políticas v2 como nuevas configuraciones. Cada bot conserva su propia banca. Si un bot crea una nueva versión con otra banda, el aprendizaje de v2 usa solo la estrategia y banda actuales, mientras todas las posiciones abiertas del bot siguen consumiendo efectivo y presupuesto.

## Fórmulas y reloj

Para cada lote, todos los importes usan una misma instantánea. En céntimos, `B = B₀ + G − D = A + C + R₀`, donde `B₀` es el capital inicial, `G` y `D` los beneficios y pérdidas brutos realizados, `A` el efectivo contable, `C` el comprometido y `R₀` la reserva ya contabilizada. Los resultados pendientes no forman parte de `G` ni de `D`. Un fallo de conciliación detiene el cálculo v2. La liquidación de una ganadora v2 es `importe × (cuota − 1)` con cuota decimal y redondeo al céntimo, mitad al par. La perdedora realiza el negativo del importe. Las restricciones del Centro de Bots pueden reducir adicionalmente la asignación del motor.

La estimación conserva la semivida de 60 días, el peso por similitud de mercado, competición y tramo de cuota y el prior de 24 pseudocasos de [CAI v1](capitalizacion_adaptativa.md). Para cada lote se usan liquidaciones con registro estrictamente anterior al corte. La probabilidad posterior se ajusta por odds respecto a la media de predicción de la evidencia ponderada. La deducción por incertidumbre es `min(0,35σ + 0,15 amplitud, ventaja_positiva / 2)`. La fracción de Kelly es `max(0, (p_robusta × cuota − 1)/(cuota − 1))`. La puntuación depende de la probabilidad individual, no de fijar el acierto de la estrategia en 84 %.

El freno base es `T₀ = max(0,25, 1 − 2 DD_actual − 0,25 DD_histórico − 2 deterioro₂₀)`. El deterioro₂₀ combina el residuo negativo de acierto respecto a las probabilidades, regularizado con 20 pseudocasos, y la caída del ROI reciente respecto al acumulado, truncada a 20 puntos porcentuales y ponderada por 0,25. Las políticas riesgo y protección usan `T = max(0,25, T₀ − M − 0,5/√(25+n))`. `M` es la media de cuatro penalizaciones de las ventanas 10, 20, 50 y 100, más `0,10 × max(0,−ROI_acumulado) × n/(24+n)`. Cada penalización de ventana es `max(0,−residuo_regularizado) + 0,25 × max(0,−ROI_ventana) × n_ventana/(20+n_ventana)`. La política compuesta usa `T₀`.

En protección, `objetivo = max(R₀, floor(min(B₀,B)/10) + floor(max(0,B−B₀) × retención))`. Se retiene el 50 % de los beneficios netos como hipótesis por defecto y se informan alternativas. La reserva efectiva `R = min(objetivo, A+R₀)` puede quedar por debajo del objetivo si hay efectivo ya comprometido. En las otras dos variantes v2, `R = R₀`. La parte `R−R₀` se aparta del efectivo asignable, sin simular transferencias ni aportaciones. Esta reserva se recalcula al variar el patrimonio. Protege la fracción retenida en cada corte y su objetivo puede caer tras pérdidas.

Para un perfil equilibrado, el máximo individual es 5,5 %, el Kelly se multiplica por 0,40, el límite total es 35 % y el colchón es 15 %. El importe deseado de cada selección es `B × min(tope_individual, multiplicador_Kelly × f_Kelly) × T / penalización`. La penalización es `1 + 0,20 × otras_del_grupo + 2 × compromiso_del_grupo / max(1,B)`, donde el grupo es competición y día de inicio. El presupuesto conjunto en v2 es:

```text
colchón = ceil(fracción_colchón × (B − R))
límite_simultáneo = floor(fracción_límite × T × (B − R))
presupuesto = max(0, min(A − (R − R₀) − colchón, límite_simultáneo − C))
importe = floor(deseado × min(1, presupuesto / suma_deseados))
```

Así, el peor caso simultáneo de los compromisos de ese corte es `C + suma(importes)`, y los importes nuevos no consumen el efectivo reservado. La interfaz distingue efectivo tras reserva, patrimonio, P&L, compromisos y reserva. El presupuesto incorpora las posiciones que siguen abiertas, incluido cuando solo se liquida un partido de un lote. En el replay se usa el registro concordante cuando existe y el inicio programado más dos horas cuando falta. Una liquidación con el mismo sello de tiempo se procesa después de las decisiones del lote. En prospectivo se usa el registro de liquidación tras observar el resultado, y CAI v2 concilia resultados terminales del feed antes del nuevo lote del scheduler. El instante exacto de publicación externa puede preceder al registro local.

## Comparación auditada

Mixta 80/20, todas las ligas, sin córners y cuotas 1,20–1,90. El script de validación exige los 50 IDs de la auditoría y comprueba la referencia original de 42 aciertos, 8 fallos y 406,00 €. Después reaplica el mismo reloj de liquidación a los ocho escenarios. Los porcentajes de riesgo y protección son hipótesis experimentales, fijadas antes de usar la comparación como informe.

| Método | Final | Beneficio | ROI | Drawdown | Pico comprometido | Volumen | Abstenciones |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `fijo_10` | 406,00 € | 106,00 € | 21,20% | 38,10 € | 130,00 € | 500,00 € | 0 |
| `pct_baja_1` | 331,41 € | 31,41 € | 21,23% | 11,26 € | 39,46 € | 147,93 € | 0 |
| `pct_media_2` | 362,16 € | 62,16 € | 21,28% | 22,27 € | 79,56 € | 292,12 € | 0 |
| `pct_alta_5` | 447,32 € | 147,32 € | 21,25% | 53,62 € | 196,84 € | 693,29 € | 0 |
| `cai_equilibrada` | 366,57 € | 66,57 € | 20,21% | 38,76 € | 115,46 € | 329,46 € | 8 |
| `cai_v2_compuesta` | 366,57 € | 66,57 € | 20,21% | 38,76 € | 115,46 € | 329,46 € | 8 |
| `cai_v2_riesgo` | 360,56 € | 60,56 € | 20,72% | 33,08 € | 106,62 € | 292,23 € | 8 |
| `cai_v2_proteccion` | 353,94 € | 53,94 € | 19,48% | 33,08 € | 91,33 € | 276,94 € | 11 |

En v2 protección, el mismo lote de cuatro decisiones del 2 de diciembre a las 15:09:06 UTC usó 336,63 € de banca en cada fila. Tenía 293,35 € de efectivo, 43,28 € comprometidos y 48,31 € de reserva efectiva. Al terminar el replay quedaron 296,97 € de efectivo libre de reserva y 56,97 € protegidos. La evolución completa y los importes de las últimas diez selecciones por variante se exportan como CSV.

| Retención de beneficios | Capital final | Pico comprometido |
| --- | ---: | ---: |
| 0,00% | 356,40 € | 97,12 € |
| 25,00% | 355,16 € | 94,23 € |
| 50,00% | 353,94 € | 91,33 € |
| 75,00% | 352,72 € | 88,43 € |

La retención de 0 % sigue protegiendo el componente de principal. El 50 % es un punto de estudio intermedio, no un porcentaje validado ni elegido por maximizar el beneficio de estos partidos.

## Estrés con reasignación y estado continuo

Las primeras 35 oportunidades conservan el orden y los resultados auditados. En las 15 restantes, desde el 1 de diciembre a las 15:07:19 UTC, se sustituyen los resultados por escenarios de acierto con shocks compartidos de día y competición y ruido de incertidumbre individual. El futuro simulado liquida dos horas después del inicio. La política vuelve a dimensionar después de cada liquidación. Se ejecutaron 160 trayectorias por nivel y política con semilla 7 y números aleatorios comunes. La probabilidad de pérdida usa los 300 € iniciales como referencia, incluido el prefijo observado. El CVaR recoge la media del 5 % de menores saldos.

| Acierto de la cola simulada | Mediana protegida | Probabilidad de pérdida protegida | CVaR final protegido |
| --- | ---: | ---: | ---: |
| 55,00% | 303,31 € | 44,38% | 257,66 € |
| 60,00% | 311,83 € | 35,00% | 261,42 € |
| 65,00% | 319,81 € | 26,25% | 265,37 € |
| 70,00% | 325,54 € | 17,50% | 276,96 € |
| 75,00% | 334,82 € | 6,88% | 280,31 € |
| 80,00% | 348,81 € | 3,12% | 293,32 € |
| 84,00% | 354,09 € | 3,12% | 295,02 € |

El informe de riesgo de Capital Lab ejecuta una simulación distinta de 10.000 trayectorias con importes históricos congelados, restringidos por el efectivo, la reserva y el colchón de cada trayectoria. El estrés dinámico usa el motor en cada decisión y se reproduce con `scripts/validate_cai_v2.py --match-ids <lista separada por comas>`. Las hipótesis de correlación no son estimaciones empíricas de estas ligas. Los resultados describen esta muestra auditada y un futuro sintético condicionado a ella. Para evaluar fuera de muestra hacen falta liquidaciones futuras reales. Las pruebas de flujo prospectivo con datos controlados se ejecutaron con reversión de la transacción.

No hay una señal fiable de liquidez ejecutable en la fuente. El saldo protegido es un límite interno de capital virtual. Cuando el mercado carece de un timestamp de resultado, la estimación de dos horas puede diferir de la disponibilidad verdadera. La banca de la Arena sigue siendo separada por bot.
