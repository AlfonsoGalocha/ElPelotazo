# Equilibrio histórico de ElPelotazo

## Auditoría previa

Las tres tarjetas ordenaban por beneficio virtual, con un mínimo de diez operaciones financiadas. El ranking rápido paginaba y ordenaba en el servidor, con caché persistente para las tarjetas. El camino rápido omitía el análisis de riesgo avanzado. Por eso el líder histórico podía tener una caída del 53,5 %.

`capital_ranking._period_view` reconstruye el saldo en orden cronológico a partir de los compromisos y liquidaciones de `capital_lab._replay` (capital-batch-v1). El beneficio es el cambio de patrimonio. El ROI divide el beneficio entre el importe liquidado. El drawdown compara cada patrimonio con su máximo anterior. La exposición es capital abierto simultáneamente, con los compromisos procesados antes que las liquidaciones en un empate. Los tiempos se toman de liquidaciones observadas cuando existen y el motor usa su estimación explícita en los demás casos.

En modo independiente se parte de la banca configurada y se financian las selecciones del periodo. En modo acumulado se mantiene el saldo al inicio y se incluyen posiciones heredadas. Compararemos ventanas independientes de forma explícita. Los tickets de bots y los libros prospectivos existentes son observaciones publicadas en su momento. Recalcular importes sobre capturas prepartido inmutables es una reconstrucción aunque las predicciones se hubieran emitido antes del encuentro.

El Supervisor aporta remuestreo de jornadas completas, tamaño efectivo, anotaciones prospectivas y comparación por fecha. El Laboratorio aporta el replay, exposición, control uniforme a igualdad de pico y volumen, y comparadores de capital. El Centro de Conclusiones distingue evidencia retrospectiva de confirmación fuera de muestra y utiliza diferencias de Brier emparejadas con mercado. El criterio nuevo debe aprovechar esas piezas sin cambiar los importes ni convertir el ranking en una afirmación de validación.
