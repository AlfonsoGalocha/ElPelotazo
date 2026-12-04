# Motor de fuerza entre categorías — v1 (Copa del Rey)

Ámbito: `backend/app/models/cross_category/`, `backend/app/services/cross_category_predictions.py`.
Fecha del primer despliegue: 2026-12-01 (Copa del Rey, Dieciseisavos de final).

## Qué es y qué no es

Es un motor **ligero y separado** del pipeline Dixon-Coles/ML por liga
(`backend/app/models/goals`): ese pipeline asume un conjunto homogéneo de
equipos de UNA sola competición con historial suficiente. Una cup como
la Copa del Rey enfrenta equipos de categorías completamente distintas —
muchos con apenas 10-20 partidos reales disponibles — así que entrenar
el modelo habitual sobre ella no tiene sentido estadístico (de hecho, el
primer ciclo del scheduler tras registrar `copa_del_rey` como
EXPERIMENTAL lo hizo por accidente antes de que se añadiera el guard en
`experimental_leagues.py::CROSS_CATEGORY_COMPETITIONS` — se limpiaron
esas filas a mano).

No es el "motor avanzado" completo descrito en el encargo v3.1 (Elo/Glicko
jerárquico completo, partial pooling bayesiano con MCMC, modelos
específicos de prórroga/penaltis, etc.). Es una primera versión
funcional, explícitamente más simple, pensada para tener *algo*
desplegado y validado hoy en vez de nada mientras se construye el motor
completo en una fase posterior.

## Metodología

1. **Rating por equipo** (`rating.py`): ataque/defensa en escala
   log-goles, con *partial pooling* simple (peso `n/(n+8)`) hacia la
   media de la propia competición — nunca hacia un número inventado.
   Por debajo de 3 partidos reales, el equipo queda en `coverage_tier
   = "D"` y el partido se **abstiene** (no se genera ninguna
   probabilidad).

2. **Desnivel entre categorías** (`tier_offsets.py`): en vez de asumir
   un hueco de calidad entre La Liga / Segunda / Primera RFEF / Segunda
   RFEF, se **estima** por mínimos cuadrados a partir de los cruces
   reales ya disputados en la propia Copa del Rey (temporadas 2024/25 y
   2025/26 ingeridas para esto). Si una categoría nunca se ha cruzado
   con otra en nuestro histórico, su desnivel queda `None` — nunca se
   interpola.

3. **Probabilidades de mercado** (`predict.py`): Poisson bivariado
   independiente (mismo tipo de modelo que Dixon-Coles, versión sin la
   corrección de marcadores bajos) sobre los goles esperados de cada
   equipo. Solo se generan `home_win/draw/away_win`, `over_1.5`,
   `over_2.5` y `btts` — nunca córners/tarjetas (sin histórico fiable
   para los equipos de categoría inferior).

4. **`cup_dampening`**: factor (0.35, elegido por validación, ver
   abajo) que atenúa el hueco de calidad antes de convertirlo en goles
   esperados. Sin él, el modelo resultó sobreconfiado: en el backtest,
   entre los partidos donde predijo >80% de probabilidad a un equipo,
   solo aproximadamente la mitad de esas veces acertó — las
   eliminatorias a partido único tienen más sorpresas de las que un
   hueco de categoría por sí solo predice (rotaciones, motivación,
   "sorpresa de copa").

## Validación temporal (walk-forward, nunca con datos futuros)

Reproducible con `python -m backend.app.models.cross_category.validate`.

- **Fold de ajuste** (elige `cup_dampening`): se entrena con datos hasta
  2025-07-01, se evalúa sobre Copa del Rey 2025/26.
- **Fold de validación final** (nunca usado para elegir ningún
  parámetro): se entrena con datos hasta 2026-07-01, se evalúa sobre
  Copa del Rey 2026/27 hasta hoy.

### Resultado honesto

En el fold de **validación final**, el Brier score del modelo
(≈0,71) **no superó** al de una referencia uniforme ingenua (1/3-1/3-1/3,
Brier≈0,67) sobre los n=25 partidos liquidados con cobertura suficiente.
El modelo mejoró frente a la uniforme en el fold de *ajuste* (por eso se
eligió `cup_dampening=0.35` ahí), pero esa mejora **no generalizó** al
fold que nunca tocó la elección del parámetro.

Esto no invalida la arquitectura (los signos de los desniveles de
categoría son consistentes y sensatos: tier 1 < tier 0, tier 2 < tier 1,
tier 3 < tier 2), pero sí significa que **todavía no hay evidencia de
que este v1 bata a la referencia trivial** con el histórico disponible
(125 cruces de categoría en total). Las predicciones se despliegan de
todos modos — marcadas como experimentales, con incertidumbre explícita
y sin sustituir ningún modelo titular — porque el propio encargo pide no
forzar una falsa sensación de validación pero tampoco ocultar el
contexto exploratorio disponible. Tratar estas probabilidades como
información a vigilar, no como una ventaja ya demostrada.

## Qué falta (fase 2, "motor avanzado")

- Partial pooling jerárquico bayesiano de verdad (hoy: *shrinkage*
  simple, no una posterior completa).
- Glicko/incertidumbre que decae con el tiempo desde el último partido.
- Separar explícitamente prórroga/penaltis como su propio mercado
  (hoy: se predice y liquida solo el resultado a 90 minutos — ya
  aislado correctamente por la ingesta vía `score.fulltime`, ver
  `fixtures_provider.py`, pero no hay mercado de "quién pasa de
  ronda").
- Ampliar `AUXILIARY_CATALOG` a las ligas de Arabia Saudí/Japón/Corea/
  Australia/Catar/EAU/Irán/China/Tailandia/Uzbekistán pedidas para AFC
  Champions League Elite (no auditadas todavía — ver informe final).
- Frontend dedicado (rating, nivel de competición, cobertura,
  incertidumbre, motivo de abstención por partido) — hoy esa
  información ya vive en `Prediction.explanation`/`confidence`/
  `data_quality`/`uncertainty_low`/`uncertainty_high` y es visible vía
  la API genérica de predicciones, pero no tiene una ficha visual
  propia todavía.
