# Capitalización Adaptativa Inteligente

CAI es experimental y opera con capital virtual. Capital Lab y el Centro de Bots llaman a `adaptive_capital.allocate`. El orquestador entrega las selecciones congeladas, el estado contable, las posiciones abiertas y las liquidaciones conocidas estrictamente antes del corte. El motor calcula un lote completo antes de comprometer fondos. Los tres perfiles usan banca acumulada.

## Motor v1

Para cada decisión histórica anterior se usa un peso de similitud `(1 + mismo_mercado + misma_competición + mismo_tramo)/4`, multiplicado por una decadencia exponencial de semivida de 60 días a partir de la liquidación registrada. El rendimiento se mantiene por escenario o bot, con su estrategia, banda y ámbito. Se registran acierto y ROI acumulados y de las últimas 10, 20, 50 y 100 liquidaciones.

Si `W` es el peso total, `S` los aciertos ponderados y `r` el promedio ponderado de probabilidades archivadas, la media posterior beta es `q=(24r+S)/(24+W)`. La probabilidad individual se ajusta multiplicando sus odds por `odds(q)/odds(r)`. Con historial vacío el ajuste es neutro. Es una actualización con pseudoconteos ponderados. Su incertidumbre aproximada es `sqrt(p(1-p)/(25+W))`. La deducción por robustez combina 0,35 veces esa incertidumbre y 0,15 veces la amplitud del intervalo de la predicción, con un máximo de la mitad de la ventaja positiva sobre el punto de equilibrio. Esto reduce el tamaño cuando hay incertidumbre. Cuando falta un intervalo comprobable se usa amplitud 0,24.

Se dimensiona con `max(0,(p_robusta × cuota − 1)/(cuota − 1))`. El lote se escala conjuntamente al presupuesto de efectivo, descontando el colchón y la exposición ya comprometida. El importe individual se reduce cuando coincide con otros candidatos o posiciones abiertas de la misma competición y día, aproximación conservadora a la dependencia. El multiplicador de exposición cae con el drawdown contable, el drawdown realizado histórico y el deterioro reciente regularizado mediante residuo de calibración y caída de ROI. Las pérdidas reducen el presupuesto. Los importes se redondean hacia abajo a céntimos.

| Perfil | Multiplicador Kelly | Tope individual | Tope simultáneo | Colchón de efectivo |
| --- | ---: | ---: | ---: | ---: |
| Prudente | 25 % | 3,5 % | 22 % | 20 % |
| Equilibrada | 40 % | 5,5 % | 35 % | 15 % |
| Intensiva | 60 % | 8 % | 50 % | 10 % |

Los topes son porcentajes de la banca y el freno reduce los topes de riesgo efectivos. El colchón se descuenta del presupuesto disponible y se distingue de la reserva contable. Los registros de decisión guardan versión, perfil, probabilidades, amplitud, evidencia, presupuesto, freno, exposición, importe y estadísticas previas. En prospectivo se recalculan a partir de liquidaciones terminales registradas. El corte de decisión es el de asignación real. Se guardan tickets y auditoría con inserción única; captura y liquidación comparten el bloqueo transaccional de cada servicio. Las restricciones del Centro de Bots pueden reducir adicionalmente el importe elegido.

## Relojes y alcance de la validación

El histórico utiliza el primer resultado concordante del mismo mercado registrado en `prediction_results` cuando existe. Si falta, el reloj simulado usa inicio archivado más dos horas. Una liquidación con el mismo timestamp de una decisión se procesa después del compromiso del lote. La hipótesis de dos horas puede anticipar o retrasar la disponibilidad real. En prospectivo el sello guardado es el momento de liquidación del servicio tras observar un resultado terminal. El inicio no libera efectivo. Las selecciones abstencionistas quedan registradas y el historial de aprendizaje incorpora las operaciones efectivamente financiadas y liquidadas.

Mixta 80/20, todas las ligas, sin córners, 1,20–1,90 y 300 € iniciales. Se cotejaron los 50 IDs con la exportación auditada. El replay fijo original reprodujo 42 aciertos, 8 fallos y 406 €. Se volvió a comparar con el reloj CAI compartido. Los perfiles se fijaron como políticas experimentales y los resultados de esta cohorte se presentan como retrospectivos. El último tramo se reprodujo en orden cronológico con la política ya definida y el historial que iba estando disponible. Como se conocía el marcador global previo a este trabajo, ese tramo tampoco se interpreta como validación independiente. La evidencia prospectiva empieza con los nuevos tickets y registra hitos de 50, 100, 200, 300, 500 y 1.000 resultados.

| Método | Final | Beneficio | ROI | Aciertos / fallos | Abstenciones | Drawdown |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `fijo_10` | 406,00 € | 106,00 € | 21,20% | 42 / 8 | 0 | 38,10 € |
| `pct_baja_1` | 331,41 € | 31,41 € | 21,23% | 42 / 8 | 0 | 11,26 € |
| `pct_media_2` | 362,16 € | 62,16 € | 21,28% | 42 / 8 | 0 | 22,27 € |
| `pct_alta_5` | 447,32 € | 147,32 € | 21,25% | 42 / 8 | 0 | 53,62 € |
| `reinversion_estandar` | 406,00 € | 106,00 € | 21,20% | 42 / 8 | 0 | 38,10 € |
| `reserva_50` | 406,00 € | 106,00 € | 21,20% | 42 / 8 | 0 | 38,10 € |
| `kelly_prudente` | 300,00 € | 0,00 € | — | 0 / 0 | 50 | 0,00 € |
| `kelly_moderado` | 300,00 € | 0,00 € | — | 0 / 0 | 50 | 0,00 € |
| `cai_prudente` | 343,69 € | 43,69 € | 20,27% | 35 / 7 | 8 | 25,94 € |
| `cai_equilibrada` | 366,57 € | 66,57 € | 20,21% | 35 / 7 | 8 | 38,76 € |
| `cai_intensiva` | 390,46 € | 90,46 € | 19,74% | 35 / 7 | 8 | 53,13 € |
| `cai_log` | 389,14 € | 89,14 € | 21,73% | 32 / 7 | 11 | 43,57 € |
| `cai_cvar` | 291,05 € | -8,95 € | -27,73% | 2 / 1 | 47 | 16,50 € |
| `fijo_5_test` | 353,00 € | 53,00 € | 21,20% | 42 / 8 | 0 | 19,05 € |
| `optima_mixta_80_20_1.20-1.90_no_corners_20261202T1546` | 37,59 € | -262,41 € | -52,37% | 34 / 7 | 9 | 320,47 € |
| `optima_retrospectiva` | 382,86 € | 82,86 € | 6,09% | 42 / 8 | 0 | 296,87 € |

La variante logarítmica usa la probabilidad posterior en Kelly fraccionado con los mismos presupuestos. La variante CVaR compara cinco escalas del lote mediante utilidad logarítmica esperada menos 0,15 veces la pérdida media de la cola simulada, con 256 escenarios fijos y un presupuesto adicional por pérdidas de grupo. Esa variante fue sustancialmente más restrictiva en la muestra y se conserva como comparación de investigación. El óptimo retrospectivo usa información del conjunto completo y figura como referencia descriptiva. El método fijo obtuvo más beneficio que los tres perfiles CAI; el perfil prudente tuvo menor drawdown absoluto en esta muestra.

En las 15 selecciones del último tramo cronológico, los beneficios atribuidos a decisiones del tramo fueron 25,44 €, 41,17 € y 58,99 € para prudente, equilibrada e intensiva respectivamente, con banca continua. La exposición simultánea máxima en todo el replay fue 70,58 €, 115,46 € y 169,37 €.

## Estrés del perfil equilibrado

10.000 trayectorias por escenario con semilla 7. Las simulaciones usan los importes del escenario histórico, reducidos si falta efectivo en una trayectoria. Aplican ruido individual, un factor compartido por competición y día y un factor común con persistencia de 0,65 de un día al siguiente. Los niveles de estrés sustituyen la probabilidad central. El CVaR es la media del 5 % de menores saldos finales. La evaluación es condicional a las oportunidades y a los importes históricos; la política de sizing no se vuelve a entrenar en cada trayectoria y las correlaciones son hipótesis, no estimaciones de mercado.

| Acierto central | Capital final mediano | Probabilidad de pérdida | CVaR final del 5 % |
| --- | ---: | ---: | ---: |
| Individual adaptado | 347,31 € | 14,75% | 252,20 € |
| 55 % | 243,58 € | 87,73% | 141,95 € |
| 60 % | 268,68 € | 74,44% | 167,58 € |
| 65 % | 293,64 € | 55,30% | 193,43 € |
| 70 % | 318,73 € | 34,04% | 220,34 € |
| 75 % | 343,93 € | 16,38% | 247,14 € |
| 80 % | 369,25 € | 5,98% | 275,69 € |
| 84 % | 388,33 € | 1,94% | 300,02 € |

El mercado disponible, el precio y la dependencia se limitan a lo archivado. No hay observaciones fiables de liquidez ejecutable. El cálculo adaptativo opera sobre las selecciones conocidas en cada corte y las posiciones ya abiertas. Un partido cuya selección todavía no estaba congelada queda fuera del lote.

## Referencias

- J. L. Kelly Jr., *A New Interpretation of Information Rate*. [Artículo original](https://doi.org/10.1002/j.1538-7305.1956.tb03809.x)
- R. T. Rockafellar y S. Uryasev, *Optimization of Conditional Value-at-Risk*. [Artículo original](https://sites.math.washington.edu/~rtr/papers/rtr179-CVaR1.pdf)

