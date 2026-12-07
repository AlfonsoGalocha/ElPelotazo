# Corrección integral de Capital Lab — informe final (2026-12-06)

Cierra, sobre la base ya desplegada de `capital-batch-v1` (commit `80a7579`,
auditada en `docs/auditoria-capital-lotes.md`) y el trabajo sin commitear que
ya estaba en curso en esta rama, los 12 puntos del pedido. Detalle por
método en `docs/capital-lab-metodos.md`. Todas las cifras de este informe
proceden de una ejecución real contra la base de datos local (PostgreSQL,
contenedor `elpelotazo-postgres-1`), nunca de una estimación.

## 1. Métodos y combinaciones auditados

- **16 configuraciones** en el catálogo persistido (`CapitalMethodConfig`
  no retiradas): las 8 semillas de referencia (fijo, 3× porcentaje, 
  reinversión, reserva, 2× Kelly) + 6 semillas CAI (3 perfiles v1, 3
  políticas v2) + 2 configuraciones personalizadas/congeladas existentes.
  Familias de fórmula distintas (nunca variantes de una sola): fijo,
  porcentaje (con alias "fracción óptima"), reinversión, reserva, Kelly
  fraccionado, CAI (presupuesto conjunto, no por selección).
- **7 bandas de cuota** vigentes tras el WIP de esta rama (no 6): `principal,
  1.20-1.34, 1.35-1.50, 1.51-1.70, 1.71-1.90, 1.20-1.90, 1.30-1.70`. La
  séptima (`1.30-1.70`) ya estaba añadida en el trabajo sin commitear sobre
  el que se construyó esta corrección — se señala explícitamente aquí
  porque el pedido original habla de "los seis rangos de cuotas"; no se ha
  retirado banda alguna sin confirmación expresa.
- **137.968 escenarios** recalculados con `capital-batch-v1` en una sola
  pasada: cada estrategia × banda × cohorte (con/sin/solo córners) × método
  × contexto (histórico acumulado, cada periodo nombrado, cada competición,
  cada jornada individual, y además cada ledger realmente persistido en su
  ámbito exacto), más la variante `per_round` del histórico acumulado.
  **101.379** de esos escenarios son réplicas únicas (el resto reutiliza una
  firma ya calculada — mismas selecciones, mismo método, misma banca).
- **14.060 bancas** (`CapitalLabLedger` en modo `prospective`) — exactamente
  la misma cifra que el audit previo al despliegue de `capital-batch-v1`;
  ninguna se perdió ni se duplicó.
- **278 partidos** y **466 pares partido-mercado** distintos cubiertos por
  el barrido, en **21 competiciones**.
- Reproducible con `docker exec <backend> python3 -m scripts.
  audit_capital_lab_replays --out <csv> --before <capital_lab.py de HEAD>`.

## 2. Distribución simultánea de capital

Verificado con datos reales, no solo con la prueba sintética del pedido:
pidiendo el historial de `original`/`pct_media_2`/banda principal, un lote
de **6 selecciones simultáneas** reales (lote `2026-11-29T13:10:19…`)
recibió **501 céntimos cada una, las seis** — ninguna diferencia por orden
de llegada. A escala completa: la métrica `equal_intent_spread` (máxima
diferencia observada entre selecciones que pidieron exactamente el mismo
importe dentro de un mismo lote) es **0 en los 137.968 escenarios**, tanto
con el motor ya desplegado como con esta corrección — el reparto conjunto
nunca favorece ni penaliza por orden de proceso, en ningún método ni
combinación reproducible de la base de datos real.

## 3-4. Reinversión, evolución de banca y cronología histórica

Sin cambios de fórmula: el contrato contable (patrimonio = efectivo +
comprometido + reserva = banca inicial + beneficio neto realizado) se
verificó en los 137.968 escenarios (`reconciled` = 0 inválidos). Análisis
de sensibilidad del reloj de liquidación estimado (`scripts/
sensitivity_settlement_clock.py`, ejecutado contra la base real, 8
configuraciones de referencia × 2 bandas × 4 duraciones = 64 réplicas en
2,47 s): entre el 6 % y el 7 % de las operaciones de cada escenario carecen
de hora de liquidación verificada y usan la estimación; variar esa
estimación entre 1 y 4 horas desplaza el beneficio final, en el peor caso
observado (`pct_alta_5`, la configuración de estrés explícita), **4,51 €**
sobre una banca de 300 € (≈1,5 %) — el resto de configuraciones se mueve
entre 0 y 0,65 €. Ningún caso usó información futura ni incorporó
retroactivamente una selección a un lote anterior a su disponibilidad
(garantizado por las pruebas `test_frozen_method_cannot_replay_earlier_
selections` y `test_ausencia_de_fuga_temporal_…`, y por el filtro `timing.
observed`/`row["capture"] >= frozen_at` ya presente en el motor).

## 5. Recálculo completo

Las 137.968 combinaciones reproducibles se recalcularon con `capital-
batch-v1` sobre las selecciones históricas reales de las 8 estrategias —
no solo las simulaciones futuras. Las vistas analíticas (matrices,
rankings, comparadores, Top 3) nunca leen un resultado persistido: se
recalculan en caliente en cada petición vía `replay_historical()`, cacheadas
en memoria y versionadas por `MATH_VERSION` (4 tras este trabajo) — por
diseño no puede quedar una matriz obsoleta. Las 14.060 bancas en vivo
(`CapitalLabLedger`) se conservan intactas como registro histórico
append-only (nunca se reescribe un ticket ya liquidado, con un trigger de
Postgres como respaldo); el motor corregido rige todas las decisiones
nuevas desde el despliegue de `capital-batch-v1`. Artefacto de auditoría
conservado: `docs/capital-lab-recalculo-2026-12-06.csv` (137.968 filas, una
por escenario, con sus métricas antes/después).

## 6. Auditoría individual por método

Ver `docs/capital-lab-metodos.md` — fórmula, capital de referencia,
interpretación del porcentaje, comportamiento simultáneo/solapado/post-
liquidación, reinversión, reservas, límites, mínimo/máximo, redondeo,
restricciones y errores encontrados por cada uno de los 7 métodos (fijo,
porcentaje, reinversión, reserva, Kelly, CAI v1, CAI v2), distinguiendo
explícitamente los que reparten por selección de CAI (presupuesto
conjunto).

## 7. Comparación antes/después

Mismo CSV de la sección 5, columna `before_*`: comparando el motor ya
desplegado (commit `80a7579`) contra esta corrección, sobre exactamente las
mismas 137.968 combinaciones y selecciones:

| Métrica | Filas con diferencia |
|---|---:|
| Capital final, beneficio, ROI, drawdown, comprometido, importe mín/máx/medio, volumen, operaciones, abstenciones, reducciones por lote, exposición simultánea máxima, dispersión entre equivalentes | **0 de 137.968** |
| Pico de capital comprometido del timeline (`peak`) | 85.941 de 137.968 |

La única diferencia es descriptiva, no contable: `capital_timeline` (el
desglose cronológico de las secciones 8-9) es una pieza nueva de este
trabajo — el motor ya desplegado no la tenía, así que su "antes" queda
vacío donde el "después" sí reporta un pico; se confirmó explícitamente que
no hay ni una sola fila con un pico *distinto* entre ambos, solo filas con
pico *ausente* antes. Ningún resultado monetario cambió para ninguna
estrategia, método, banda, cohorte o periodo real de la base de datos.

### Ejemplo de distribución simultánea corregida

Caso #2170 (documentado en `auditoria-capital-lotes.md`): 5 solicitudes a
2,94/2,91/2,88/2,85/2,82 € con el motor anterior a `capital-batch-v1` →
2,94 € las cinco con el motor corregido. Esta auditoría añade un caso real
adicional de 6 selecciones simultáneas (lote del 2026-11-29, método
`pct_media_2`): 501 céntimos las seis, verificado contra la API en vivo
tras el despliegue local (sección 8).

## 8. Trazabilidad visual

Corregido un bug real encontrado en esta auditoría: `_replay()` reutilizaba
el nombre de variable `key` para dos cosas distintas dentro del mismo
bucle, de forma que la primera operación de cada lote recibía `batch_size =
0` y un `batch_id` corrupto (nunca afectaba al importe, solo a la
trazabilidad) — corregido renombrando la variable interna a
`reliability_key`. Añadido: parámetro `history_batch` en `/capital-lab/
report` que devuelve un lote completo sin paginar aunque sus operaciones
queden repartidas entre páginas (`History.tsx` ofrece "Ver el lote
completo" cuando faltan filas); campo `capital_available_before_cents`
(efectivo disponible, distinto de la banca/patrimonio) ahora viaja hasta la
UI y se muestra en cada fila y en el resumen de cada lote. Exportación CSV,
paginación y diseño móvil se mantienen sin cambios.

## 9. Gráficos de evolución

Verificado matemáticamente y con una prueba dedicada
(`test_drawdown_del_timeline_no_salta_por_comprometer_solo_por_perder`):
comprometer capital nunca cambia el patrimonio (sale de efectivo libre,
entra en comprometido, la suma no se mueve), así que el drawdown del
timeline solo puede crecer en el punto de liquidación que materializa una
pérdida, nunca en el punto de compromiso — ningún gráfico puede mostrar
dinero comprometido como pérdida antes de liquidar el partido.

## 10. Pruebas

Suite completa del backend: **1.010 aprobadas, 3 falladas (no
relacionadas con Capital Lab — `test_experimental_competitions.py`, un
desajuste de huso horario pre-existente en el entorno, fuera del alcance
de este trabajo), 1 omitida**. Específico de Capital Lab: 73 pruebas entre
`test_capital_lab.py`/`test_capital_allocation.py`/`test_capital_ranking.py`,
todas en verde, incluyendo 6 casos nuevos de esta auditoría (partidos
solapados, reserva protegida persistente, racha de reinversión, redondeo,
invariante de drawdown, y permutación completa de `_replay()` para lotes de
1/2/5/20 barajados con 8 semillas aleatorias) que se suman a la matriz ya
existente de `resolve_batch()` (tamaños 1/2/3/5/10/20, permutación,
mínimos de transporte, empates en el límite de posiciones). Reconciliación
de las 14.060 bancas verificada en la ejecución real (sección 1).

## 11. Rendimiento

Barrido completo de 137.968 escenarios (101.379 réplicas únicas, con
`HistoricalInputs` y una caché de firma compartida entre estrategias/bandas/
métodos para evitar recomputar o re-consultar lo mismo): **102,32 s** de
reloj, **100,21 s** de CPU, **603 MB** de RSS pico, sin ninguna llamada a
API externa. Ningún volumen, histórico ni backup se tocó ni se eliminó.

## 12. Entrega

- **Métodos auditados**: 7 fórmulas distintas (16 configuraciones
  persistidas).
- **Combinaciones recalculadas**: 137.968 (101.379 réplicas únicas).
- **Selecciones históricas usadas**: 466 pares partido-mercado sobre 278
  partidos, 21 competiciones.
- **Errores encontrados**: 1 nuevo en esta auditoría (bug de `batch_size`
  descrito en la sección 8), más los ya documentados y corregidos en
  `auditoria-capital-lotes.md` (reparto secuencial, contador de
  reinversión, caché de fiabilidad de Kelly sin instante de corte).
- **Diferencias antes/después**: ninguna contable; solo la nueva
  instrumentación del timeline (sección 7).
- **Pruebas**: 1.010/1.014 aprobadas (3 fallos pre-existentes y ajenos a
  Capital Lab).
- **Conciliación de bancas**: 14.060/14.060, sin saldos negativos ni
  descuadres, en la ejecución real de esta sesión.
- **Matrices y rankings**: siempre recalculados en caliente, versionados
  por `MATH_VERSION=4` — no pueden quedar obsoletos por diseño.
- **Gráficos**: verificados matemática y empíricamente (sección 9).
- **Despliegue local**: backend reiniciado sirviendo el código corregido
  (verificado contra la API real, sección 2); frontend reconstruido y
  servido localmente con las mejoras de la sección 8.

### Limitaciones pendientes

- La séptima banda de cuota (`1.30-1.70`) queda en el sistema porque ya
  formaba parte del trabajo sin commitear sobre el que se construyó esta
  corrección; no se ha decidido aquí si debe retirarse — queda pendiente de
  confirmación explícita.
- Las bancas en vivo del Centro de Bots (`CapitalLabLedger`) no se
  reescriben retroactivamente: su histórico de tickets ya liquidados se
  conserva append-only (decisión de arquitectura ya documentada en
  `auditoria-capital-lotes.md`, no una limitación nueva de este trabajo).
  Si se quisiera además recalcular y versionar el estado de las bancas ya
  materializadas, es un cambio de arquitectura mayor que requeriría
  confirmación explícita antes de implementarse.
- El análisis de sensibilidad del reloj (sección 4) cubre 2 bandas y las 8
  configuraciones de referencia, no las 7 bandas × 16 configuraciones
  completas, para mantener el tiempo de ejecución razonable; es
  representativo, no exhaustivo.
- Quedan sin resolver 3 fallos de prueba pre-existentes y ajenos a Capital
  Lab (`test_experimental_competitions.py`, desajuste de huso horario del
  entorno) — fuera de alcance de este pedido (Centro de Bots/Supervisor/
  Coliseo/Senado no se tocan).

## Liquidación histórica por competición (2026-12-07)

Los simuladores reutilizan las selecciones congeladas y el reparto de
`capital-batch-v1`. El modo `auto` aplica +2 goles a las selecciones de
victoria en competiciones principales y conserva el resultado final en
experimentales. El filtro experimental habilita +2 para ese ámbito. Los
partidos, las métricas predictivas y los registros prospectivos conservan
el resultado deportivo y sus decisiones originales.

La secuencia se lee del archivo de respuestas de API-Football. Para
validarla, los goles reglamentarios deben cuadrar con el marcador final
archivado. La simulación conserva el reloj estándar salvo que exista un
justificante con la hora de abono de la selección exacta. La ventaja de
dos goles por sí sola se etiqueta como hipótesis.

La verificación documental admite registros revisados en
`provider_responses` con operación `verified_early_payout`, ruta
`/lab/early-payout` y la casa de apuestas como proveedor. Los parámetros
identifican `match_id`, `captured_at` en UTC, `market` y `price` de la
cuota congelada. La respuesta guarda `goal_lead: 2` y `source` como
referencia documental. `receipt_reference` y `credited_at` permiten
usar una hora de abono acreditada. El archivo deportivo nunca genera
estos registros.

El informe histórico se regenera al consultar el laboratorio. El
barrido de auditoría funciona en una transacción de solo lectura y
acepta los modos `auto`, `early_payout` y `traditional` con
`python -m scripts.audit_capital_lab_replays --settlement-mode <modo> --out <csv>`.
El modo de auditoría `early_payout` aplica +2 a principales y a
experimentales para poder exportar ambas por competición. La opción
`--before` acepta el motor anterior y añade la liquidación tradicional
como referencia en cada fila.
