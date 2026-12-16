# Selector adaptativo V2

V1 exigía 30 partidos, ocho jornadas, cuatro periodos, una puntuación superior a 50 y beneficio positivo sin el mejor periodo. Ninguna combinación pudo alcanzar cuatro periodos verificables en la primera reconstrucción. V1 mantuvo por defecto Original, Fijo 10 €, todas las ligas, sin córners y cuotas 1,35–1,90. Ese historial y el protocolo V1 permanecen disponibles.

## Regla prospectiva de V2

La variante B elige la mejor puntuación de todas las configuraciones con retorno verificable anterior al corte. Una configuración de alta reciente puede aportar el tramo verificable de un periodo desde su alta. Las fechas de captura, cuota, observación del resultado y versión del método siguen pasando los filtros del archivo estricto. Una clasificación vacía genera una abstención. Las elecciones de B son experimentales durante la prueba y las variantes restantes se calculan prospectivamente en paralelo.

Sea `d` el número de jornadas financiadas distintas. El factor de confianza es `q = d/(d+5)` y expresa la fuerza de la evidencia respecto de una referencia neutral de cinco jornadas. Se aplica una sola vez. No representa una probabilidad de ganar. El score de B es `50 + 50qS`, donde:

```text
S = .25 consistencia + .20 retorno ajustado al drawdown
  + .15 cambio reciente + .15 robustez + .10 ROI regularizado
  - .075 exposición máxima
```

Las primeras cinco señales reutilizan las transformaciones acotadas documentadas para V1. La robustez sigue incluyendo el efecto de quitar los mejores bloques; un importe negativo reduce el score sin excluir la configuración. La exposición se expresa como fracción de patrimonio. El contexto del calendario sigue desactivado porque el archivo todavía carece de contextos previos comparables. Al agrupar alternativas se siguen usando Jaccard y correlación diaria.

C usa el Equilibrio histórico de los representantes de grupos de B. D usa `tanh(media del retorno sobre 300 € de los dos últimos periodos activos / .10)`. F promedia consistencia y robustez. G mezcla ese retorno reciente de D con la media ponderada de las dimensiones históricas de B, con peso reciente `(jornadas recientes + 5)/(jornadas totales + 10)`. D, F y G aplican el mismo factor de confianza y la escala centrada en 50. A usa las reglas originales y E conserva el fijo original. Ninguna variante se promovió por el resultado histórico.

La segunda referencia fija quedó congelada al activar el ensayo el 16 de diciembre, con los datos anteriores al corte de la vista previa del primer periodo. Es Corregida, todas las ligas, 1,71–1,90, todos los mercados y porcentaje alto del capital al 5 % (configuración de estrés). Sus comparaciones se generan a partir de los periodos prospectivos.

## Reconstrucción del 16 de diciembre de 2026

Se reconstruyeron tres semanas y tres fines de semana. En las semanas del 24 de noviembre y 1 de diciembre y el finde del 27 de noviembre, ninguna variante emitió una elección verificable. Antes del finde del 4 de diciembre había referencia fija pero faltaban retornos anteriores evaluables para las variantes adaptativas. A y E obtuvieron +19,93 € provisionales; B, C, D, F y G se abstuvieron.

| Variante | Elección previa a la semana del 8 de diciembre | Beneficio virtual posterior | Elección previa al fin de semana 11–14 de diciembre | Beneficio virtual posterior |
|---|---|---:|---|---:|
| A · V1 | Original, fijo 10 €, referencia | −68,88 € | Original, fijo 10 €, referencia | −1,50 € |
| B · Progresivo | 35/65, reserva 50 %, experimentales, sin córners, 1,35–1,50 | −10,00 € | Original, 2 %, principales, todos los mercados, 1,71–1,90 | +18,03 € |
| C · Equilibrio | Original, reserva 50 %, todas las ligas y mercados, 1,35–1,50 | −59,60 € | Original, 2 %, todas las ligas, solo córners, 1,35–1,90 | −21,74 € |
| D · Reciente | Original, 5 %, todas las ligas y mercados, 1,20–1,90 | −83,88 € | 80/20, fracción congelada, todas las ligas, sin córners, 1,20–1,90 | +702,01 € |
| E · Fijo | Original, fijo 10 €, referencia | −68,88 € | Original, fijo 10 €, referencia | −1,50 € |
| F · Consistencia | Original, fijo 5 €, principales, todos los mercados, 1,35–1,90 | −2,35 € | Original, fijo 5 €, principales, solo córners, 1,35–1,90 | +15,55 € |
| G · Mezcla temporal | Original, 5 %, todas las ligas, solo córners, 1,51–1,70 | −39,23 € | Original, 5 %, todas las ligas, solo córners, 1,51–1,70 | −21,65 € |

La semana del 8 de diciembre conserva resultados pendientes. En el finde cerrado, B obtuvo 49,8 % de ROI sobre 36,24 € liquidados, con 1,8 % de caída y 7,8 % de exposición máxima. D alcanzó 100 % de exposición. Una sola observación cerrada por variante no permite verificar superioridad ni compararlas a igualdad de exposición.

La consulta provisional para el **18–21 de diciembre** sitúa primera a **Corregida, 5 %, todas las ligas y mercados, 1,71–1,90** con **69,51 puntos**, **61,5 % de factor de confianza**, 52 partidos, ocho jornadas y dos periodos activos. La evaluación histórica de esa combinación conserva +77,81 € después de retirar el mejor periodo. La primera elección real se congelará durante la hora anterior al viernes en Madrid. En la vista previa de la semana del 22 de diciembre salió la misma combinación con 72,34 puntos y 68 partidos en dos periodos activos.
