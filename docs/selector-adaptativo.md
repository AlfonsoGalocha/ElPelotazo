# Selector adaptativo V1

La pestaña **Estrategias elegidas** forma parte de **Mejores estrategias**. El scheduler materializa sus resultados en el volumen de datos existente. La API lee el informe persistido y el frontend lo consulta cada minuto mientras está abierta la pestaña.

## Fuentes y auditoría

- Strategy Lab aporta las selecciones congeladas, la cuota, la probabilidad, el mercado y la versión de modelo de cada corte. La simulación utiliza esas decisiones archivadas sin volver a generar predicciones.
- Capital Lab aporta las configuraciones versionadas, la lógica de selección por mercado y los replays `capital-batch-v1`. El selector utiliza el mismo replay y el mismo cálculo de exposición y drawdown del ranking.
- Equilibrio histórico aporta las dimensiones y la puntuación del comparador. Su referencia se calcula sobre los representantes de grupos de resultados semejantes y con las observaciones verificables disponibles en el corte. El ranking anterior por beneficio aporta otra referencia con los periodos de la misma clase.
- Supervisor y las estadísticas de investigación aportan la comparación por bloques y la metodología de normalización de Equilibrio histórico. El Centro de Conclusiones y el aprendizaje continuo se revisaron como fuentes de evidencia. Sus estados vigentes pueden incluir datos posteriores a un corte histórico, así que V1 no los emplea como señales.
- Configuraciones y versiones fechadas después del corte quedan fuera. Una fracción optimizada entra únicamente si ya existía como configuración congelada y coincide con su universo operativo. El ajuste retrospectivo de fracciones queda excluido.

## Regla congelada

Una semana transcurre de martes a lunes y un fin de semana de viernes a lunes, en Europe/Madrid. Dentro de la hora previa al inicio, el scheduler congela la elección y hasta dos alternativas de investigación. Si termina fuera de plazo, registra la ausencia de elección. Cada corte histórico usa la hora anterior al inicio del periodo y excluye la evidencia registrada a partir de ese momento.

Para cada combinación, el entrenamiento usa los periodos anteriores de la misma clase, con banca independiente de 300 €. Solo cuentan periodos con volumen liquidado. Sean `P` los beneficios por periodo divididos por 300 €, `D` la media de sus drawdowns porcentuales expresada como fracción, `R` el ROI global sobre el volumen liquidado, `n` los partidos únicos financiados y `k` los periodos con volumen.

| Dimensión | Valor acotado entre −1 y 1 | Peso |
|---|---|---:|
| Consistencia | 2 × proporción de periodos positivos − 1 | 25/85 |
| Rentabilidad ajustada al riesgo | tanh(media de P / max(0,05, D)) | 20/85 |
| Rendimiento reciente | tanh((media de los dos últimos P − media de P) / 0,10) | 15/85 |
| Robustez | tanh(mínimo del retorno acumulado sin el mejor periodo y sin la mejor jornada / 0,20) | 15/85 |
| Eficiencia del capital | tanh(R / 0,20) | 10/85 |
| Calendario próximo | Desactivado por falta de un histórico suficiente de contexto congelado | 0 |

La puntuación es `50 + 50 × n/(n+30) × k/(k+4) × media ponderada`. Una elección diferenciada requiere al menos 30 partidos, ocho jornadas, cuatro periodos, una puntuación superior a 50 y beneficio positivo al quitar el mejor periodo. La exposición se mide y se usa al emparejar referencias, sin volver a penalizarla dentro del componente de rentabilidad ajustada al riesgo. Se conserva la diferencia entre probabilidad prevista y tasa observada como diagnóstico. Para V1 no se ajustan coeficientes con las ganancias recientes.

Se agrupan candidatos con Jaccard ≥ 0,80 sobre pares partido y mercado, o ≥ 0,50 junto con una correlación de resultados económicos por jornada ≥ 0,90. Un representante puede aportar una alternativa. La sensibilidad indica cuántos representantes del Top 3 sobreviven cuando se cambia un peso en ±20 % manteniendo los grupos. Estas ponderaciones son hipótesis de investigación.

## Disponibilidad temporal y bancas

Se requiere una cuota con timestamps coherentes, una predicción congelada y una versión disponible a la hora del corte. Se simulan las operaciones cuyo corte y partido pertenecen al periodo. Las operaciones con un corte anterior a su inicio quedan fuera para evitar comprometer efectivo antes de activar la elección. La liquidación estricta exige un resultado deportivo fechado e inequívoco. Un pago por dos goles de ventaja puede intervenir si hay un crédito verificado con prueba disponible al cierre de datos. Los pagos hipotéticos y las horas estimadas de liquidación quedan fuera del cálculo estricto.

El selector, cada referencia y los dos tipos de periodo tienen bancas separadas. La tabla compara cada periodo con banca inicial de 300 €. La curva acumulada vuelve a ejecutar el motor con su banca previa. Si quedan operaciones pendientes de evidencia al llegar al siguiente periodo, esa banca acumulada queda en pausa y se retoma cuando el saldo de apertura es verificable. La evaluación independiente sigue disponible. El motor actual no simula en un mismo replay operaciones abiertas gestionadas por dos métodos distintos. Las alternativas de investigación no se financian con la banca del selector.

La referencia fija es Original, Principal 1,35–1,90, todas las ligas, sin córners y la primera versión registrada de Fijo 10 €. También se comparan la mejor configuración por Equilibrio histórico previo, el mayor beneficio del periodo anterior disponible y Fijo 10 € sobre las mismas selecciones. Las comparaciones conservan pares por periodo y por tipo. El informe persiste además los pares cuya exposición máxima difiere hasta cinco puntos porcentuales. El intervalo requiere cinco bloques temporales. La mejor combinación observada después del periodo solo aparece como referencia retrospectiva.

Las elecciones se guardan por versión, tipo, modo y fecha en archivos inmutables de decisión. El bloqueo compartido serializa el trabajo y la publicación usa reemplazos atómicos. Los resultados se materializan aparte. Las decisiones reconstruidas tienen fecha de corte y carecen de fecha real de elección. La próxima revisión de reglas requiere otra versión y su propia evaluación en sombra.

## Primera prueba local

El archivo contenía 536 decisiones de Strategy Lab desde el 23 de noviembre de 2026 a las 19:24 de Madrid hasta el 15 de diciembre. Los 395 cortes de política versionada son un subconjunto. Las configuraciones persistidas comenzaron a aparecer el 2 de diciembre. El primer recorrido reconstruyó tres semanas y tres fines de semana ya terminados. Tres periodos quedaron sin referencia verificable disponible en su fecha de corte y tres usaron la referencia fija por falta de evidencia para diferenciarse.

| Inicio del periodo | Tipo | Selector | Fijo de referencia | Equilibrio anterior | Rendimiento anterior |
|---|---|---:|---:|---:|---:|
| 8 dic | Semana | −68,88 € | −68,88 € | Sin muestra | Sin muestra |
| 4 dic | Fin de semana | +19,93 € | +19,93 € | Sin muestra | Sin muestra |
| 11 dic | Fin de semana | −1,50 € | −1,50 € | −97,55 € | +702,01 € |

Al materializar el informe inicial había liquidaciones pendientes de evidencia en los dos primeros periodos de la tabla. El último fue el único par cerrado. El +702,01 € correspondió a una fracción previamente congelada con exposición simultánea máxima del 100 %. Por esa diferencia de riesgo el resultado no acredita ventaja comparable. En el corte del último fin de semana hubo 2.241 combinaciones con resultados, reducidas a 236 grupos, y solo dos fines de semana anteriores como máximo. Ninguna elección adaptativa superó los umbrales de evidencia y no existe evidencia de superioridad frente a la referencia fija. Los intervalos entre periodos y cualquier patrón de calendario permanecen sin estimación.

Tras la validación cronológica, las primeras ventanas prospectivas posibles son la noche del 17 al 18 de diciembre para el fin de semana y la noche del 21 al 22 para la semana. El scheduler consulta cada cinco minutos y conserva exclusivamente las elecciones guardadas antes de su inicio.
