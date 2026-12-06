# Auditoría individual de los métodos de capital de Capital Lab

Complementa a `docs/auditoria-capital-lotes.md` (hallazgos y contrato contable
generales del motor `capital-batch-v1`) con el detalle pedido método por
método. Fuente única de verdad: `backend/app/services/capital_methods.py`
(fijo, porcentaje, reinversión, reserva, Kelly), `backend/app/services/
capital_allocation.py` (reparto conjunto de un lote) y `backend/app/services/
adaptive_capital.py` (CAI v1/v2). Ningún número de esta auditoría se calculó
aparte: son los mismos que produce el motor en producción.

Convención común a todos los métodos: el "capital de referencia" de un
método describe **la intención matemática por selección**, calculada contra
un `LedgerState` (efectivo disponible, comprometido, reserva protegida,
beneficio/pérdida realizados, patrimonio). Esa intención nunca es el importe
final cuando hay más de una selección en el mismo lote — eso lo decide
`capital_allocation.resolve_batch()` (ver sección "Distribución simultánea"
al final).

## Fijo (`fixed`)

- **Fórmula**: `stake = params.stake_cents` (constante).
- **Capital de referencia**: ninguno — es un importe absoluto, no una
  fracción de nada.
- **Interpretación**: no aplica (no es un porcentaje).
- **Simultáneo**: cada selección pide el mismo importe fijo; si la suma de
  un lote supera el presupuesto conjunto, `resolve_batch` prorratea
  proporcionalmente (nunca por orden de llegada).
- **Solapado**: cada selección ve el efectivo disponible actualizado por
  cualquier compromiso previo todavía abierto, aunque no sea del mismo lote.
- **Post-liquidación**: el importe fijo no cambia nunca con el resultado de
  liquidaciones anteriores.
- **Reinversión**: no tiene — es el método base sin adaptación.
- **Reservas**: no reserva nada por sí mismo (puede combinarse implícitamente
  con `reserve`, que es un método distinto).
- **Límites de exposición**: una única solicitud que no alcance a cubrirse
  con el efectivo libre se abstiene directamente (`capital_disponible_
  insuficiente`); en lote, la reducción conjunta puede dejarla en 0.
- **Mínimo/máximo**: sin límites propios más allá del importe configurado.
- **Redondeo**: no aplica (entero en céntimos por diseño).
- **Restricciones**: límite diario de volumen y límite por partido, si el
  catálogo de la configuración los define, se aplican en `resolve_batch`.
- **Errores encontrados y corregidos**: ninguno propio de este método; sí lo
  afectaba el bug general de reparto secuencial (ver `auditoria-capital-
  lotes.md`, caso #2170) cuando compartía lote con otras selecciones.

## Porcentaje (`percent`) y Fracción óptima (`optimal_fraction`)

`optimal_fraction` es un alias directo de `percent` con la fracción fijada
por `capital_math.optimize_fraction()` sobre resultados ya liquidados —
nunca un motor de cálculo aparte (`capital_methods.METHOD_SIZERS["optimal_
fraction"] is size_percent`).

- **Fórmula**: `stake = floor(fraction * available_cents)`.
- **Capital de referencia**: el **efectivo disponible** del lote en el
  instante de la decisión — explícitamente excluye lo comprometido y la
  reserva protegida (`capital_methods.py:62-64`).
- **Interpretación del porcentaje**: es un porcentaje **por selección**,
  no un presupuesto conjunto del lote. Cinco selecciones equivalentes al 5 %
  reciben, cada una, el 5 % del mismo efectivo de partida (ver ejemplo del
  pedido: 300 € → 15 € cada una) — nunca el 5 % repartido entre las cinco.
- **Simultáneo**: cada solicitud del lote se calcula sobre el **mismo**
  `available_cents` congelado al abrir el lote (antes de que ninguna se
  descuente); solo si la suma excede el presupuesto conjunto entra el
  prorrateo proporcional de `resolve_batch`.
- **Solapado**: una selección que se decide mientras otra sigue comprometida
  (pero en lotes de instantes distintos) ve el efectivo ya reducido por esa
  otra — nunca una foto independiente desactualizada (ver `test_partidos_
  solapados_comparten_estado_aunque_no_sean_simultaneos`, añadido en esta
  auditoría).
- **Post-liquidación**: el porcentaje se recalcula sobre el efectivo
  disponible ya actualizado tras cada liquidación, nunca sobre el capital
  inicial de la banca.
- **Reinversión**: implícita — como la base es el efectivo disponible (que
  crece con cada beneficio liquidado), el importe absoluto crece y decrece
  con la banca sin lógica adicional.
- **Reservas**: ninguna propia; si el método concreto fuera `reserve` en vez
  de `percent`, la reserva ya está descontada de `available_cents` antes de
  llegar aquí.
- **Límites de exposición**: sin tope propio; los límites de posición
  simultánea y de volumen diario, si existen en la configuración, se aplican
  en `resolve_batch`.
- **Mínimo/máximo**: sin mínimo/máximo propio (aparte del mínimo de
  transporte de céntimos que aplica `resolve_batch`); si el resultado es 0 o
  negativo, se abstiene (`stake_resultante_nulo`).
- **Redondeo**: siempre hacia abajo a céntimos (`math.floor`) — nunca al
  alza; el resto se queda en efectivo disponible, nunca se inventa ni se
  pierde (verificado en `test_porcentaje_redondea_siempre_hacia_abajo_a_
  centimos`).
- **Restricciones**: una fracción congelada (`optimal_fraction` con
  `computed_at`) nunca puede leer selecciones posteriores a su instante de
  congelación, ni usar un resultado cuya hora de disponibilidad no esté
  verificada como anterior a ese instante (guarda anti-fuga, spec 4).
- **Errores encontrados y corregidos**: el reparto secuencial pre-
  `capital-batch-v1` (caso #2170: 5 selecciones a 2,94/2,91/2,88/2,85/2,82 €
  en vez de 2,94 € cada una). Nada adicional encontrado en esta auditoría.

## Reinversión (`reinvestment`)

- **Fórmula**: durante las primeras `lockup_selections` liquidaciones del
  ledger, `stake = base_stake_cents` (fase inicial, cuenten como ganen o
  pierdan). A partir de ahí, `stake = min(base_stake_cents, floor(profit_
  fraction * net_realizado), available_cents)`, donde `net_realizado =
  realized_profit_cents - realized_loss_cents`.
- **Capital de referencia**: el **beneficio neto ya realizado** (liquidado),
  nunca el capital comprometido ni ganancias todavía pendientes de liquidar.
- **Interpretación del porcentaje**: `profit_fraction` es la proporción del
  colchón de beneficio neto que se arriesga, topada siempre por el importe
  base configurado.
- **Simultáneo**: todas las solicitudes de un mismo lote ven el mismo
  `settled_count`/`net_realizado` (snapshot común); `resolve_batch` reparte
  si el presupuesto conjunto no alcanza.
- **Solapado**: igual que `percent` — el contador de liquidaciones y el neto
  realizado solo cambian cuando una liquidación real ocurre, nunca por un
  compromiso todavía abierto de otra selección.
- **Post-liquidación**: tras cada liquidación se actualiza `realized_profit_
  cents`/`realized_loss_cents`, y por tanto el importe de la siguiente
  selección — confirmado en `test_reinversion_reduce_el_importe_tras_una_
  perdida_y_lo_recupera_tras_ganar` (racha: 1000 € → 1000 € → 600 € tras una
  pérdida → 300 € tras otra reducción de neto).
- **Reinversión**: es el propósito central del método — sin reinversión no
  hay método.
- **Reservas**: ninguna propia.
- **Límites de exposición**: si el neto realizado es ≤ 0 tras la fase
  inicial, se abstiene (`sin_beneficios_disponibles_tras_fase_inicial`) —
  nunca arriesga capital que no sea excedente ya liquidado.
- **Mínimo/máximo**: tope superior siempre `base_stake_cents`; sin mínimo
  propio distinto del de transporte.
- **Redondeo**: `floor` sobre `profit_fraction * net_realizado`.
- **Restricciones**: `lockup_selections` debe cumplirse por banca (ledger),
  no por partido — cuenta liquidaciones, no intentos.
- **Errores encontrados y corregidos**: el motor operativo previo no recibía
  el contador de liquidaciones que su propia fórmula necesita (hallazgo de
  `auditoria-capital-lotes.md`); ya corregido en `capital-batch-v1`. Nada
  adicional encontrado en esta auditoría.

## Reserva (`reserve`)

- **Fórmula**: `reserve = reserve_fraction * initial_capital_cents` se
  descuenta **una sola vez**, al crear la banca, de `available_cents`.
  Después, `stake = base_stake_cents` (importe fijo) calculado siempre sobre
  el efectivo ya neto de reserva.
- **Capital de referencia**: el **capital inicial** de la banca, solo para
  fijar el tamaño de la reserva; el stake en sí usa el mismo efectivo
  disponible que `fixed`.
- **Interpretación del porcentaje**: `reserve_fraction` es la fracción del
  capital inicial que queda **permanentemente** fuera de juego — no es un
  porcentaje por selección.
- **Simultáneo**: igual que `fixed`, compartiendo presupuesto vía
  `resolve_batch`.
- **Solapado**: igual que `fixed`.
- **Post-liquidación**: la reserva nunca se toca al liquidar — solo entra y
  sale del efectivo disponible el importe apostado más el resultado neto,
  nunca la reserva.
- **Reinversión**: no tiene (importe fijo).
- **Reservas**: es el propósito central — la reserva permanece constante en
  céntimos durante toda la vida de la banca, confirmado explícitamente en
  esta auditoría (`test_reserva_protegida_persiste_tras_varias_
  liquidaciones`: `protected_reserve_cents == 5.000` en los cuatro puntos
  del timeline, nunca una cifra distinta).
- **Límites de exposición**: una solicitud que no alcance a cubrirse con el
  efectivo (ya neto de reserva) se abstiene.
- **Mínimo/máximo**: el importe fijo configurado; la reserva no se puede
  gastar bajo ninguna combinación de pérdidas.
- **Redondeo**: la reserva se calcula con `int(...)` (truncado) al crear la
  banca; el stake no necesita redondeo (es un entero de céntimos).
- **Restricciones**: ninguna adicional.
- **Errores encontrados y corregidos**: ninguno propio; nada nuevo en esta
  auditoría.

## Kelly fraccionado (`kelly`)

- **Fórmula**: `f = kelly_fraction(p_efectiva, cuota) * params.kelly_
  fraction * drawdown_multiplier(equity, pico_de_equity)`; `stake =
  floor(f * equity_cents)`, topado por `available_cents` salvo en el modo
  "intención sin tope" (`request_stake(..., uncapped=True)`, usado solo para
  calcular la intención matemática antes de aplicar restricciones de lote).
- **Capital de referencia**: el **patrimonio total** (`equity_cents`:
  efectivo + comprometido + reserva), no solo el efectivo disponible — es la
  fracción de Kelly clásica sobre banca total, nunca sobre lo que queda
  libre en ese instante.
- **Interpretación del porcentaje**: `kelly_fraction` es un multiplicador
  prudencial sobre el Kelly completo (p.ej. 0,25 = "Kelly a cuarto"); no es
  en sí mismo el porcentaje final apostado.
- **Simultáneo**: cada solicitud calcula su propia fracción (pueden diferir
  legítimamente entre selecciones por probabilidad/cuota distintas — nunca
  por orden de ejecución); `resolve_batch` solo interviene si la suma excede
  el presupuesto.
- **Solapado**: `drawdown_multiplier` usa el patrimonio y el pico vigentes
  en el momento exacto de cada decisión, así que una pérdida ya liquidada
  reduce el tamaño de las siguientes solicitudes del mismo ledger.
- **Post-liquidación**: el patrimonio tras liquidar alimenta directamente
  la siguiente fracción de Kelly (vía `equity_cents` y el nuevo pico).
- **Reinversión**: implícita en el uso de `equity_cents` (crece y decrece
  con la banca).
- **Reservas**: respeta `protected_reserve_cents` en la medida en que el tope
  final es `available_cents` (que ya excluye la reserva), salvo en el modo
  sin tope usado solo como intención.
- **Límites de exposición**: se abstiene si la muestra de fiabilidad es
  insuficiente (`muestra_insuficiente_para_ventaja_robusta`), si falla la
  puerta de confianza estadística (`sin_confianza_estadistica`), o si la
  probabilidad efectiva no implica ventaja sobre la cuota (`sin_ventaja_
  tras_confianza`) — nunca apuesta "a ciegas" por falta de evidencia.
- **Mínimo/máximo**: `min_stake_cents` configurado (si el resultado es
  menor, se abstiene: `stake_inferior_al_minimo`); máximo implícito en el
  tope de `available_cents`.
- **Redondeo**: `floor`.
- **Restricciones**: regla dura documentada en el propio módulo — ninguna
  función de dimensionamiento lee resultados de tickets ya liquidados antes
  de fijar el stake (evita ajustar el método con el mismo ROI que luego se
  reporta).
- **Errores encontrados y corregidos**: la caché de fiabilidad solo
  distinguía la competición, no el instante de corte, pese a que el cálculo
  depende de él (hallazgo de `auditoria-capital-lotes.md`); ya corregido.
  Nada adicional encontrado en esta auditoría.

## CAI v1 y v2 (`cai`, presupuesto conjunto — no por selección)

A diferencia de todos los métodos anteriores, CAI **no** calcula un
porcentaje independiente por selección y lo deja a merced de `resolve_
batch`: resuelve el lote completo de una vez (`adaptive_capital.allocate`),
con su propio presupuesto, reserva y límite simultáneo internos. El Centro
de Bots aplica además las reglas externas (límite diario, por partido) sobre
esa salida ya conjunta.

- **Fórmula**: `deseado = equity * min(individual, multiplicador_kelly *
  kelly) * throttle / penalización_por_solape`, recortado por un
  presupuesto del lote `budget = min(efectivo_disponible - colchón -
  reserva, límite_vivo - comprometido)`. `throttle` decae con el drawdown
  vigente, el histórico, y (en v2, políticas `riesgo`/`proteccion`) con la
  calibración reciente y el ROI reciente por ventana.
- **Capital de referencia**: el patrimonio (`equity_cents`); en v2,
  explícitamente `capital inicial + beneficio neto realizado` — con una
  comprobación de conciliación contra el ledger real (`ValueError` si no
  coincide).
- **Interpretación del porcentaje**: no hay un único "porcentaje" — el
  perfil (`prudente`/`equilibrada`/`intensiva`) fija el multiplicador de
  Kelly, el tope por partido y el tope de exposición viva conjunta; en v2,
  la `policy` (`compuesta`/`riesgo`/`proteccion`) decide además si hay
  fricción adicional por mal desempeño reciente y si la reserva es dinámica
  (`proteccion`) o fija.
- **Simultáneo**: es intrínsecamente un reparto de lote — todas las
  solicitudes del mismo instante comparten `budget`, con una penalización
  explícita por solapamiento de liga+fecha (`overlap`) y por exposición ya
  pendiente del mismo grupo (`pending_group`), para no sobreexponerse a
  eventos correlacionados.
- **Solapado**: `pending` (posiciones vivas de otros lotes) entra
  directamente en la penalización de correlación, incluso si no son del
  mismo instante exacto.
- **Post-liquidación**: cada observación liquidada alimenta el histórico de
  acierto/ROI/calibración que determina el `throttle` de la siguiente
  decisión — una racha de pérdidas reduce la exposición futura.
- **Reinversión**: implícita en `equity`/`realized_net_cents`.
- **Reservas**: v1 usa una reserva proporcional simple sobre el patrimonio;
  v2 (política `proteccion`) usa una reserva **dinámica** creciente con el
  beneficio por encima del capital inicial (`reserve_target`, en puntos
  básicos de retención) — nunca decrece por debajo del mínimo fijo.
- **Límites de exposición**: `live_cap` (tope de exposición viva conjunta
  del perfil) y el presupuesto de efectivo/reserva simultáneos.
- **Mínimo/máximo**: sin mínimo propio aparte de redondeo; máximo, el
  presupuesto del lote.
- **Redondeo**: v1 usa `round()` (medio al par) para el beneficio al ganar;
  v2 usa `Decimal` con `ROUND_HALF_EVEN` explícito — mismo criterio de
  redondeo, API distinta por fecha de incorporación. Los importes propios
  se truncan con `floor`.
- **Restricciones**: perfiles y políticas validados (`profile_index`/
  `engine_version`, `ValueError` si son inválidos); conciliación obligatoria
  patrimonio↔ledger en v2.
- **Errores encontrados y corregidos**: ninguno nuevo en esta auditoría —
  CAI no participa del bug de reparto secuencial porque nunca delegó en
  `resolve_batch`/el sizing independiente por selección.

## Distribución simultánea (`capital_allocation.resolve_batch`)

Punto único de reparto para los métodos que SÍ calculan una intención por
selección (todos excepto CAI): cada solicitud calcula su importe de forma
independiente sobre un `LedgerState` común y congelado al abrir el lote;
solo si la suma de las solicitudes válidas excede el presupuesto conjunto
(`min(efectivo, límite diario restante)`) se prorratea con `amount * budget
// total` (floor a céntimos, resto en efectivo). Un límite de posiciones
simultáneas que corta un empate exacto de importes abstiene **todo el
grupo empatado**, nunca desempata por el identificador de partido
(`capital_allocation.py:50-65`). Verificado con pruebas de permutación a
dos niveles: `resolve_batch()` en aislamiento (`test_capital_allocation.py`,
tamaños 1/2/3/5/10/20) y el motor completo `_replay()` end-to-end
(`test_permutacion_completa_del_replay_no_cambia_el_resultado_final`,
añadida en esta auditoría) — en ambos casos, barajar el orden de entrada
nunca cambia el resultado final.

### Bug encontrado y corregido en esta auditoría (2026-12-06)

`_replay()` reutilizaba el nombre de variable `key` dentro del bucle que
construye las solicitudes de un lote (para la caché de fiabilidad de
Kelly), pisando el `key` externo que identifica la ronda/jornada y que el
propio `_replay()` usa justo después para construir `batch_id`/`batch_size`
del ticket. Efecto observable: la **primera** operación procesada de cada
lote recibía `batch_size = 0` y un `batch_id` corrupto (con una tupla
`(liga, mercado, instante)` incrustada), mientras el resto del lote
mostraba el tamaño correcto — nunca afectaba al importe asignado (que ya
estaba resuelto por `resolve_batch` antes del error), solo a la
trazabilidad visual (sección 8 del pedido). Corregido renombrando la
variable interna a `reliability_key`
(`backend/app/services/capital_lab.py`); detectado por
`test_percent_batch_and_timeline_reconcile` (ya existente en el WIP sin
commitear) al fallar con `{0, N} != {N}`.
