# Equilibrio histórico de ElPelotazo

## Auditoría previa

Las tres tarjetas ordenaban por beneficio virtual, con un mínimo de diez operaciones financiadas. El ranking rápido paginaba y ordenaba en el servidor, con caché persistente para las tarjetas. El camino rápido omitía el análisis de riesgo avanzado. Por eso el líder histórico podía tener una caída del 53,5 %.

`capital_ranking._period_view` reconstruye el saldo en orden cronológico a partir de los compromisos y liquidaciones de `capital_lab._replay` (capital-batch-v1). El beneficio es el cambio de patrimonio. El ROI divide el beneficio entre el importe liquidado. El drawdown compara cada patrimonio con su máximo anterior. La exposición es capital abierto simultáneamente, con los compromisos procesados antes que las liquidaciones en un empate. Los tiempos se toman de liquidaciones observadas cuando existen y el motor usa su estimación explícita en los demás casos.

En modo independiente se parte de la banca configurada y se financian las selecciones del periodo. En modo acumulado se mantiene el saldo al inicio y se incluyen posiciones heredadas. Compararemos ventanas independientes de forma explícita. Los tickets de bots y los libros prospectivos existentes son observaciones publicadas en su momento. Recalcular importes sobre capturas prepartido inmutables es una reconstrucción aunque las predicciones se hubieran emitido antes del encuentro.

El Supervisor aporta remuestreo de jornadas completas, tamaño efectivo, anotaciones prospectivas y comparación por fecha. El Laboratorio aporta el replay, exposición, control uniforme a igualdad de pico y volumen, y comparadores de capital. El Centro de Conclusiones distingue evidencia retrospectiva de confirmación fuera de muestra y utiliza diferencias de Brier emparejadas con mercado. El criterio nuevo debe aprovechar esas piezas sin cambiar los importes ni convertir el ranking en una afirmación de validación.

## Fórmula aplicada

La clasificación se normaliza contra las combinaciones elegibles del mismo ámbito y periodo. Las cantidades monetarias se calculan en céntimos sobre los tickets del replay. La muestra mínima para la tarjeta histórica y el informe es de 30 operaciones financiadas. La tabla permite variar ese mínimo.

| Dimensión | Peso | Indicador orientado a mayor puntuación |
|---|---:|---|
| Rentabilidad ajustada | 30 % | Retorno sobre banca dividido por el mayor entre la caída máxima porcentual y 2 %. Para retornos negativos se intensifica la penalización según la caída. |
| Consistencia temporal | 25 % | Media de proporciones de jornadas y semanas positivas, más la peor pérdida al retirar un bloque favorable en unidades de banca, si la hubiera. |
| Eficiencia del capital | 15 % | Diferencia de ROI frente al control de pico y volumen emparejados. Si es inviable, diferencia frente a 10 € sobre las mismas apuestas financiadas. |
| Robustez estadística | 15 % | Opuesto de la proporción remuestreada con una pérdida de al menos 10 % de la banca. |
| Capacidad predictiva | 10 % | Mejora Brier deportiva frente a la probabilidad implícita de la cuota por selección. Se informa, por separado, de la mejora emparejada frente al mercado sin margen allí donde quedó archivado. |
| Exposición | 5 % | Opuesto del máximo capital comprometido abierto dividido por el patrimonio en ese instante. |

Para cada dimensión se ordenan sus observaciones válidas y se toman percentiles de rango medio. En consistencia y robustez se verifica la correlación de rangos con rentabilidad ajustada. Si es positiva y al menos 0,70 con 30 observaciones, se resta la proyección lineal sobre ese rango y se recalculan los percentiles de los residuos. Esto limita que un mismo resultado realizado domine tres dimensiones. Los percentiles controlan magnitudes extremas y conservan empates.

Si el percentil es (P\) en escala 0–100, la dimensión vale (50+(P-50)\,[n/(n+30)]\,[d_e/(d_e+5)]\). (n\) es el número de financiadas o la muestra deportiva en predicción. (d_e=(\sum_j n_j)^2/\sum_j n_j^2\) mide jornadas equivalentes de igual peso bajo concentración intrajornada. El valor refleja tamaño y concentración de bloques. No se interpreta como una estimación exacta de correlación entre jornadas. La puntuación final es la media de esas dimensiones con los seis pesos fijados. Los campos ausentes se conservan como nulos y aportan un 50 neutral al agregado, con cobertura de peso separada. Un Recovery Factor monetario sin caída es nulo. La fórmula auxiliar para crecimiento ajustado es `log(banca final / banca inicial) − caída máxima`, que queda sin calcular si la banca final es cero.

El riesgo y los intervalos percentiles usan 256 remuestras deterministas de jornadas de Madrid enteras. Hay un mínimo de cinco jornadas para publicar intervalos. Cada bloque conserva todas sus apuestas, importes y resultados. Los intervalos de ROI y crecimiento remuestrean los flujos realizados. El intervalo logarítmico se calcula entre trayectorias solventes e informa también de cuántas no lo fueron. No se simulan apuestas nuevas a partir de resultados reordenados ni se trató cada combinación como una prueba independiente. El tiempo de recuperación se mide con el reloj de compromisos y liquidaciones. Se separan recuperación completada y caída aún abierta.

Las cuatro exclusiones son pruebas de contribución sobre importes realizados, sin volver a dimensionar apuestas. El detalle conserva beneficio y ROI semanal, peor día y semana, dispersión diaria, concentración por jornada, partido, competición y mercado, porcentaje de exposición media ponderado por tiempo, pendientes y liquidez. Los signos deportivos se comparan con la predicción congelada. El pago anticipado se conserva únicamente en el resultado económico. Una competición sin resultados no añade jornadas negativas.

La frontera usa retorno, menor drawdown, menor exposición y menor riesgo remuestreado. Las filas sin las cuatro métricas quedan fuera de esa comparación. El análisis de sensibilidad conserva el universo de 30 financiadas y usa doce variaciones univariantes de ±20 % con renormalización. El análisis temporal congela el ID de las configuraciones en el primer tramo y comprueba el segundo como replay independiente, admitiendo para la puntuación solo liquidaciones con tiempo observado. Empieza de nuevo con 300 € en cada tramo y puede quedar exposición abierta cuando falte una liquidación verificable.

## Arquitectura

Los cálculos se materializan en instantáneas pequeñas comprimidas y se sirven paginados. El scheduler revisa Temporada e Histórico por ámbito cada 15 minutos. La revisión tiene en cuenta capturas, resultados y cambios de métodos. Un ámbito o periodo sin instantánea se prepara en segundo plano a petición. Cada clave usa un bloqueo de archivo y publicación atómica. Un resultado materializado conserva su fecha mientras se actualiza. El camino de beneficio de las tarjetas recientes conserva sus instantáneas de lectura rápida. No hay consultas a API-Football ni entrenamiento en esta ruta.

La evaluación predictiva toma las selecciones de la familia fijo 10 €, con medidas deportivas independientes del importe. El porcentaje económico sigue visible en la clasificación global. El detalle muestra la referencia de 10 € sobre las apuestas efectivamente financiadas y el control emparejado real cuando está disponible. Los indicadores del Supervisor se adjuntan solo para configuraciones compatibles. Sin observaciones prospectivas equivalentes, su comparación se marca como no disponible.

## Verificación y límites

- Se ejecutaron 85 pruebas de equilibrio, ranking de capital, caché de líderes, Laboratorio de capital y estrategias. Se comprobaron casos sin pérdida, con poca muestra, con evidencia deportiva diferente de la económica, dependencia por jornada, drawdown, exposición ponderada por tiempo y redundancia entre indicadores.
- La prueba funcional local comprobó el orden global, el cambio de página sin duplicados y los filtros predictivos de 10 € y sin córners. Un navegador local de pruebas renderizó la pantalla de 1512 × 1050 y de 390 × 844, comprobó las tres tarjetas, el Top 3 expandido y el desplazamiento del carrusel hasta la tarjeta histórica.
- La consulta histórica en frío antes del materializado había tardado unos 41 segundos. La lectura del equilibrio materializado tardó 0,143 s en primera página y 0,117 s en la segunda. El ranking predictivo filtrado tardó 0,045 s y la respuesta HTML, 0,099 s. Son mediciones locales puntuales por HTTP. La primera materialización de una combinación de filtros sigue teniendo coste de replay y puede tardar varios segundos o más.
- El backend, frontend, PostgreSQL y scheduler se verificaron después del despliegue. Los cálculos de investigación leen los datos históricos y escriben archivos regenerables en el volumen de caché. Los bloques sellados y los métodos de capital se conservan.
- El tamaño observado sigue siendo pequeño en tiempo, con unas tres semanas de capturas y una sola semana posterior en el contraste. La correlación puede persistir entre jornadas. El remuestreo local no corrige selección entre miles de alternativas, dependencia temporal prolongada ni cambios de mercado. Los resultados marcadamente provisionales pueden cambiar al ampliar el histórico.
- La barra inferior móvil y las áreas seguras se mantienen. La captura móvil corresponde a una emulación de ventana táctil local. La comprobación no se realizó sobre un dispositivo iOS físico.
- En el entorno local, el frontend se volvió a empaquetar sobre la misma imagen de ejecución con los artefactos de `next build`, evitando duplicar las dependencias con el disco al límite. El Dockerfile habitual sigue siendo apto para reconstruir desde el código.

[Resultados y top 10](resultados-equilibrio-2026-12-15.md) · [Escritorio](equilibrio-escritorio.png) · [Móvil](equilibrio-movil.png)
