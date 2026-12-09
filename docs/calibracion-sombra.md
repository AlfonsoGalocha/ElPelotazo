# Calibración predictiva en sombra

Arquitectura separada para probar correcciones de calibración frente a
Original sin tocar la Corregida activa, construida sobre la auditoría de
[`auditoria_original_corregida/informe_final.md`](../auditoria_original_corregida/informe_final.md).
Este documento cubre únicamente la entrega: la auditoría en sí no se repite aquí.

## 1. Arquitectura: cinco componentes separados

| Componente | Módulo | Responsabilidad |
|---|---|---|
| Selección de modelo | `services/model_service.py`, `services/prediction_service.py` (sin cambios) | Qué `ModelVersion` y artefacto producen `model_probability` |
| Generación de probabilidad original | Igual que arriba | `model_probability` crudo, sin calibrar |
| Calibración experimental | `calibration_shadow/estimators.py` | Platt, Beta, temperatura multiclase, isotónica regularizada, jerárquica mercado/competición, parcial α∈{0,.25,.5,.75,1} |
| Coherencia matemática | `calibration_shadow/coherence.py` | Proyecta cualquier conjunto de probabilidades a un contrato válido (ver §2) |
| Validación temporal + selección de oportunidades | `calibration_shadow/protocol.py`, `calibration_shadow/service.py` | Walk-forward con particiones disjuntas; réplica del selector de Strategy Lab sobre las mismas cuotas congeladas |

Activar un candidato de calibración **nunca** cambia la versión del modelo: `estimators.fit`
y `estimators.apply` reciben siempre la probabilidad original ya generada, nunca
recalculan features ni reconsultan el artefacto activo.

## 2. Controles de coherencia (`coherence.py`)

`project()` aplica, en este orden, sobre cualquier diccionario de probabilidades:

1. 1X2 → `simplex()` fuerza que los tres sumen exactamente 1 (softmax con temperatura).
2. Doble oportunidad 1X/X2/12 → se **deriva** siempre como suma de las dos simples
   correspondientes; nunca se calibra ni se lee como entrada independiente.
3. Ambos marcan Sí/No → promedio simétrico forzado a sumar 1.
4. Líneas Over/Under de la misma familia (goles, córners local/visitante) →
   isotónica monótona entre líneas para que Over 1,5 ≥ Over 2,5 ≥ Over 3,5 nunca se cruce.
5. Validación de dominio: cualquier probabilidad fuera de `[0, 1]` lanza `ValueError`
   antes de persistir nada.

Líneas asiáticas y devoluciones se resuelven aparte con `asian_result`/`asian_distribution`
(fracción de stake por resultado: ganada, media ganada, push, media perdida, perdida),
nunca tratadas como Bernoulli simple.

Cobertura en `tests/unit/test_calibration_shadow.py::test_joint_calibration_keeps_probability_contracts`
y `test_asian_total_returns_distinct_settlement_states`.

## 3. Candidatos de calibración (`estimators.py`)

Control obligatorio: **Original sin calibrar** siempre está presente (`CONTROLS` en
`service.py` incluye `original`, `corrected`, `market`). Candidatos ajustados:

- **Platt** y **Beta**: regresión logística regularizada hacia la identidad (coeficiente
  de pendiente ≥ 0, prior en pendiente 1 / intercepto 0) sobre cada mercado con ≥ 12
  partidos y ambas clases presentes.
- **Temperatura multiclase**: una sola temperatura para el triplete 1X2 completo del
  mismo partido/versión/instante, ajustada por máxima verosimilitud con prior en T=1.
- **Isotónica regularizada**: isotónica estándar contraída 50 % hacia Original en la
  aplicación (`.5*p + .5*isotónica(p)`), para evitar la sobreconfianza que hundió a las
  isotónicas legacy 176/185/186/187.
- **Jerárquica mercado/competición**: intercepto Platt por familia de mercado con offset
  regularizado por mercado individual dentro de esa familia.
- **Parcial**: `p_final = (1−α)·p_original + α·p_calibrada`, con α elegido **solo en el
  bloque de validación** (Brier y Log Loss, nunca P&L) — `protocol.choose_partial`.
  `α=0` reproduce Original de forma exacta (verificado por test).

No se impone ningún método de forma universal: `protocol.evaluate` corre los seis en
paralelo sobre la misma captura y el informe de sombra (`/publications/calibration-shadow`)
los compara a todos frente a Original en igualdad de condiciones.

## 4. Validación temporal (`protocol.py`)

`train_and_evaluate` exige, por versión de modelo base + hash de artefacto + competición:

- Partición cronológica estricta ajuste → validación → prueba, verificando que
  **ningún partido aparece en dos bloques** (`ValueError` si ocurre).
- Elección de α exclusivamente con el bloque de validación.
- Un bloque de prueba final nunca tocado por el ajuste ni por la elección de α.
- Walk-forward día a día sobre el tramo validación→prueba, reentrenando solo con lo
  anterior a cada día.
- Intervalos por bootstrap por jornada y por partido (1000 remuestreos) para el
  delta de Brier emparejado.
- Mínimos de muestra (`MIN_FIT_MATCHES=12`, `MIN_EVALUATION_MATCHES=8`) antes de
  aceptar cualquier ajuste; si no hay 5 días distintos de datos, `train_and_evaluate`
  devuelve `None` y el artefacto queda marcado `awaiting_prospective_holdout`
  (`experimental_fit` en `service.train`), nunca se descarta la versión.

Un hallazgo solo se marca `suggested_for_review` si mejora Brier con intervalo por
jornada completamente negativo, mejora Log Loss, y sigue mejorando Brier al excluir
el mejor día individual (control de que una sola jornada no esté arrastrando todo
el resultado). Esto es un filtro **descriptivo** para la propia UI de sombra; no
dispara ninguna promoción automática (no existe tal mecanismo en este módulo).

## 5. Procedencia y aislamiento del legado (`service.train`)

- `LEGACY_UNVERIFIED = {176, 185, 186, 187}` se excluye explícitamente de cualquier
  nuevo ajuste de calibración experimental (no se reentrena sobre ellas, no se borran).
- Cada fila exige `model_key()`: hash SHA-256 real del artefacto (`file_hash`, cacheado)
  coincidente con el que generó la predicción, más versión y lote de features. Sin eso,
  se cuenta en `exclusions["unverified_base_hash"]` y se descarta.
- `version.training_end >= version.created_at.date()` o `created_at > predicted_at`
  excluye versiones con fechas incoherentes (el defecto encontrado en 185/187) sin
  necesidad de declarar contaminación: simplemente no participan.
- Cada `CalibrationArtifact` persiste `base_version_id`, `base_hash`, competición,
  `trained_at`, IDs de partido de ajuste/validación/prueba, IDs de predicción elegibles,
  primera/última predicción de ajuste, última liquidación usada, familias de mercado
  cubiertas y un hash propio del artefacto (`digest`) — la procedencia completa exigida.

## 6. Captura en sombra sin llamadas nuevas a API-Football

`prematch.py::run` ya evalúa cada partido pendiente con las cuotas congeladas de
Strategy Lab. Se añadió un único punto de entrada (`preview_calibration=True` en
`strategy_shadow.capture_strategy_due`) que entrega a `calibration_shadow.service.capture`
exactamente las mismas predicciones y candidatos ya calculados — cero solicitudes
adicionales al proveedor. `capture()`:

1. Proyecta (`project()`) cada grupo de predicciones por versión/hash/lote para obtener
   `coherence_only`, disponible desde la primera captura sin esperar ningún ajuste.
2. Si existe un `CalibrationArtifact` ya entrenado y vigente **antes** del instante de
   captura (`artifact.trained_at <= cutoff` y `latest_result < cutoff`), aplica cada
   método y congela el resultado en `CalibrationCut` (una fila por partido, append-only).
3. Reproduce el selector real de Strategy Lab (`prematch.evaluate`, mismo mínimo de
   probabilidad, banda de cuota y ranking) para cada método experimental, para poder
   comparar también qué habría seleccionado cada candidato.
4. Cualquier fallo queda aislado con `try/except` + log; nunca interrumpe la captura
   real de Strategy Lab (`prematch.py:230-241`).

La captura corre en cada ciclo de prematch (ya en producción); el reajuste de
parámetros (`calibration-shadow-train`) corre cada 30 minutos vía el nuevo bucle del
scheduler en `docker-compose.yml`, usando solo liquidaciones deportivas ya asentadas.

`train()` nunca reajusta un grupo (versión base + hash + competición) que ya tiene
un `CalibrationArtifact` vigente a menos que hayan asentado al menos
`MIN_EVALUATION_MATCHES` (8) partidos nuevos desde el `latest_result` de ese
artefacto (`service.sufficient_new_settlements`) — evita reentrenar y duplicar
artefactos casi idénticos cada 30 minutos cuando no hay liquidaciones nuevas. Los
grupos omitidos por este motivo quedan en `train()["skipped"]` y
`exclusions["awaiting_new_settlements"]`, nunca se descartan en silencio. La
primera captura de un grupo nunca se bloquea por este umbral (solo aplica a
reentrenamientos posteriores al primer artefacto).

## 7. Informe y selección de oportunidades (`service.report`, endpoint, UI)

`GET /publications/calibration-shadow` (filtros `limit∈{10,20,30,50,100}`, `scope`,
`band`, `competition`) y la página `/opportunity-performance/strategies/calibration-shadow`:

- Métricas por método × competición × mercado (`all` agregado, y desglose) frente a
  Original en las mismas filas, desde la primera liquidación — sin bloquear la consulta
  por tamaño de muestra (`service.report` nunca exige un mínimo para responder).
- Early Payout **no** se usa como resultado deportivo: `verified_outcome` llama a
  `selection_outcome` sobre el marcador/córners verificado, no sobre el estado de
  liquidación económica.
- Economía virtual por método (`economics()`): selecciones, liquidadas, altas, bajas,
  cambios de mercado, beneficio en unidad virtual y ROI, comparando siempre contra
  `original` como control — igual metodología que el P&L emparejado de la auditoría
  (§4 del informe), pero corriendo de forma continua sobre capturas nuevas.
- No hay ningún botón ni mecanismo de "promover" un candidato: la tabla de
  `CalibrationArtifact`/`CalibrationCut` es puramente de lectura para esta vista.
- `service.report` además separa, por método: `brier_delta`/`log_loss_delta` (diferencia
  directa vs Original), `insufficient_sample` (cuando `candidate.matches` queda por debajo
  de `MIN_EVALUATION_MATCHES`), un desglose por familia de mercado (misma clave
  `forecast_metrics` que el desglose por competición/mercado, con `competition="family"`),
  `evolution` (Brier acumulado candidato vs Original día a día, sobre exactamente las
  mismas predicciones/versiones/capturas emparejadas que el resto de métricas), y
  `hits`/`misses` en `selection()` (aciertos/fallos de las selecciones liquidadas). También
  expone `last_trained_at` y cuántos artefactos tienen histórico reconstruido
  (`evaluation_status="historical_holdout"`, con partición ajuste→validación→prueba
  certificada) frente a solo seguimiento prospectivo
  (`"awaiting_prospective_holdout"`, únicamente ajuste inicial a la espera de más
  jornadas) — el histórico reconstruido vive en el `payload` de cada artefacto
  (`final`/`walk_forward`); lo que `report()` agrega en vivo es siempre seguimiento
  prospectivo (capturas reales, nunca reconstruidas).
- Sección compacta en Strategy Lab (`ExperimentalCalibration.tsx`, dentro de
  `/opportunity-performance/strategies`, sin entrada propia en el menú lateral): un
  `<details>` colapsado con las métricas de arriba, que enlaza a la página de detalle
  completo (`.../strategies/calibration-shadow`) para filtrar por competición/banda/muestra.

## 8. Qué no se tocó (restricciones del encargo)

Sin cambios en: las ocho estrategias de Strategy Lab, las seis mezclas restantes, la
Corregida activa y sus selecciones, Capital Lab, Ganadores, Bot Center, balances y
liquidaciones históricas. El único punto de contacto con código existente es la
inyección de datos ya calculados en `prematch.py` y el alta del router en `main.py`;
ninguno altera el camino que usan las predicciones activas. La promoción diaria de
modelos base (`continuous_learning.promote_from_frozen_evidence`, `learning-promote`)
solo consulta `ModelVersion` filtrado por `dataset_version` — nunca lee
`CalibrationArtifact`/`CalibrationCut` — por lo que un candidato de calibración en
sombra no puede alcanzarla ni ser promovido por error
(`test_frozen_promotion_never_touches_experimental_calibration_artifacts`).

## 9. Recomendación actual y limitaciones pendientes

La auditoría (datos hasta el 9/12/2026) ya da una lectura preliminar out-of-sample:
**Platt y temperatura mejoran de forma consistente Brier y Log Loss** en el bloque
final con fechas coherentes, pero **sus intervalos por jornada cruzan cero en las
capturas reales de Strategy Lab** (muestra de 4 fechas) — evidencia prometedora, no
todavía suficiente para preferir ningún método sobre Original en producción. La
isotónica regularizada cambia de signo entre el bloque de fechas coherentes y el de
capturas: no se recomienda. Ningún método bate de forma fiable al mercado sin margen
donde existe esa referencia.

**Recomendación operativa: mantener Original como referencia en todos los mercados**
hasta que el sistema de sombra ahora desplegado acumule más jornadas por sí mismo
(el `informe_final.md` es una foto fija; el tablero en
`/opportunity-performance/strategies/calibration-shadow` seguirá creciendo cada día
sin intervención). Dentro de la sombra, priorizar la lectura de Platt y temperatura
multiclase; tratar los córners (Over 8,5 y Over/Under 9,5) como hipótesis todavía
abierta por la alta variabilidad entre jornadas ya documentada.

Limitaciones que siguen abiertas:

- Los 77 pares congelados donde Original y Corregida provienen de versiones de
  modelo distintas no se separan todavía en el tablero en vivo (sí en la auditoría
  estática); el efecto de cambiar de modelo y el de calibrar siguen mezclados ahí.
- Los seis partidos de Copa del Rey con desacuerdo de marcador siguen sin resolver;
  mientras tanto no aportan etiqueta a ningún ajuste (quedan fuera por diseño, no
  se decidió arbitrariamente a su favor o en contra).
- El universo completo de candidatos descartados por el selector no está congelado
  de forma uniforme para los métodos experimentales; la atribución de por qué un
  método elige otro mercado es parcial fuera de los casos que ya cruzan un umbral
  conocido.
- No se ha ajustado por comparaciones múltiples entre las muchas combinaciones de
  método × mercado × competición que el tablero expone; cualquier lectura puntual
  favorable a un método en un mercado concreto debe tratarse como exploratoria
  hasta verla sostenida en walk-forward con más jornadas.

## 10. Reproducir / operar

```bash
# Backfill manual (idempotente, no hace falta esperar al scheduler):
docker exec elpelotazo-backend-1 football-edge calibration-shadow-train

# Mismo cálculo fuera de Docker, con registro de tablas si no existen:
.venv/bin/python -m backend.app.calibration_shadow.cli --register
```

El scheduler ya ejecuta `calibration-shadow-train` cada 30 minutos y la captura ocurre
en cada ciclo de prematch; no se necesita intervención manual en producción.
