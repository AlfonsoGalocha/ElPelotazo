# Protocolo acumulativo del Centro de Bots

## Registro y calendario

`evidence-2026-v2` quedó registrado el 7 de diciembre de 2026 antes de su
primera liquidación prospectiva. Las tres fichas anteriores conservan su
protocolo y su corte confirmatorio original del 7 de marzo de 2027. El
registro intermedio v1 también queda en el archivo inmutable. El Centro
usa v2 para el seguimiento activo.

La revisión integral está programada para la primera ejecución del
scheduler a partir del 1 de enero de 2027 a las 00:00 de Madrid
(31 de diciembre a las 23:00 UTC). El disparador cambia la firma de la
evaluación aunque la cantidad de evidencia sea la misma. La ejecución
registra su hora real si el servicio arranca más tarde. Esta revisión
describe inventario, procedencia, predicción, selección, capital y
correlaciones. Los contrastes acumulativos pueden concluir antes o
después de esa revisión.

## Evaluaciones

Los checkpoints descriptivos se activan al alcanzar **30, 50, 100, 150,
200, 300, 500 y 1.000** liquidaciones verificables. El estado muestra el
último checkpoint alcanzado. Los cuatro prefijos confirmatorios se
congelan al alcanzar **150, 300, 500 y 1.000** observaciones de cada
familia, ordenadas por hora registrada de liquidación, partido y mercado.
Cada contraste se guarda una sola vez. Las visitas, los reinicios y la
llegada tardía del scheduler mantienen el registro original.

- **Predicción.** Siete contrastes Brier emparejados, con mercado sin margen
  como control del conjunto de selecciones. Solo entran eventos con las
  ocho probabilidades y cotizaciones independientes archivadas. El umbral
  material es una mejora de 0,005 Brier.
- **Capital.** Tres contrastes frente a importe fijo. Debe haber una
  diferencia material mínima de 1 % de la banca inicial, signo favorable
  en ambas mitades por fecha y límite inferior descriptivo del intervalo
  por bloques mayor que cero. Al menos el 80 % del prefijo debe disponer
  de referencia predictiva emparejada y el límite superior del diferencial
  Brier del original debe estar por debajo del umbral de deterioro 0,005.
- **Tamaño efectivo.** Se usa el número de fechas ponderadas por tamaño de
  bloque mediante \((\sum n_d)^2/\sum n_d^2\), con mínimo de ocho. Es un
  indicador de concentración, no una estimación exacta de independencia.
  El contraste de signo opera sobre medias de fecha y los intervalos
  descriptivos remuestrean fechas juntas. Fechas correlacionadas,
  cambios de versión o insuficiente cobertura limitan la inferencia.
- **Multiplicidad y parada.** El alfa de 0,05 se reparte entre dos familias
  y cuatro cortes, 0,00625 por familia y corte. Dentro de cada corte se
  aplica Holm a todos sus contrastes, incluidas comparaciones
  inconclusas con valor conservador. El procedimiento conserva su
  presupuesto con dependencia entre miradas si los valores p de cada
  corte son válidos. Se mantienen los cuatro prefijos aunque un
  resultado anterior sea favorable. La muestra histórica es evidencia
  de descubrimiento y auditoría y no se reutiliza para calcular esos
  valores p confirmatorios.

## Capital prospectivo y cronología

El seguimiento empezó al registrar el protocolo. Compara los métodos de
catálogo fijo 10 €, porcentaje 2 %, CAI equilibrada y CAI v2 protección,
con banca de 300 €, estrategia Original, banda principal, ligas
principales, sin córners y modalidad automática. Se congelan los IDs,
versiones y parámetros del catálogo. La política de selección se sigue
como un flujo con versiones de modelo registradas en cada captura,
sujeto a comparaciones sobre los mismos eventos. Se conserva la
separación entre experimentos de diciembre y la nueva cohorte.

El Centro llama al motor existente `capital-batch-v1/replay-7`. Las
decisiones congeladas se comprometen en su corte prepartido. Una posición
permanece pendiente mientras no haya resultado y reloj verificables.
Las promociones hipotéticas se conservan para análisis histórico.
El contraste prospectivo usa el resultado deportivo o una promoción
verificada. Si existe un justificante de abono verificable se usa su
hora; en otro caso se usa la liquidación registrada. Las abstenciones
contribuyen cero al diferencial emparejado. Los cuatro métodos usan la
misma trayectoria observada y el mismo capital inicial. El seguimiento
prospectivo es virtual y no activa ni crea bots.

## Auditoría de procedencia

El filtro que produjo 21 de 82 buscaba la decisión en `common`, un
universo diseñado para comparación de los ocho pronósticos. **59** de los
61 restantes estaban fuera de ese conjunto, aunque sus selecciones
seguían archivadas por banda y cohorte. Los otros **2** eran mercados de
córners cuyo resultado pudo verificarse con el total de la estadística
guardada, el mismo respaldo que usa Capital Lab.

La auditoría ampliada verificó los **82 eventos operativos**. Comprueba
captura, mercado, precio, casa, probabilidad, IDs exactos de cuota y
predicción, y cronología de la decisión y liquidación. Los eventos sin
mercado sin margen quedan en evidencia operativa, sin incorporarlos al
contraste Brier emparejado. El histórico contiene **1.230 eventos
verificables**, de los que **1.033** aportan comparación emparejada; 62
quedaron incompletos. Ninguna decisión anterior se reescribió.

Las selecciones operativas nuevas incorporan a su registro inmutable un
enlace al partido, corte, política y modelos, cuota histórica, predicción
y cotizaciones de referencia disponibles, con una huella determinista.
Cuando falta una referencia independiente se indica la carencia y la
evaluación predictiva omite ese evento. La elegibilidad operativa de los
bots y la fórmula de sus asignaciones se mantienen.

## Matriz observacional

La instantánea inicial agrupó los vectores observados en **649 clases**.
La pantalla permite elegir cualquier clase como referencia y recorrer el
resto de la matriz por páginas. Las series idénticas se almacenan una vez
y declaran cuántas configuraciones representan.

- Selección. Índice de Jaccard de eventos partido–mercado.
- Retorno. Pearson del beneficio liquidado sobre banca inicial en eventos
  comunes. Las posiciones pendientes no se tratan como pérdidas.
- Exposición. Pearson del comprometido tras aceptar el lote, normalizado
  por banca inicial, en eventos comunes. La exposición incluye posiciones
  ya abiertas y el total ordenado en el lote.
- Filas constantes o con menos de tres pares carecen de coeficiente. Se
  muestra el tamaño del cruce y se evita interpretar correlación alta
  como evidencia independiente o como diversificación.

## Referencia metodológica

El calendario fijo de miradas aplica un reparto conservador de Bonferroni
y Holm dentro de cada familia. La literatura de gasto alfa distingue
miradas planificadas de búsquedas repetidas por conveniencia. Este
protocolo usa un reparto discreto, no la frontera continua de Lan y
DeMets. [Lan y DeMets (1983), Discrete sequential boundaries for clinical trials](https://academic.oup.com/biomet/article-abstract/70/3/659/247777) · [Holm (1979), A Simple Sequentially Rejective Multiple Test Procedure](https://www.jstor.org/stable/4615733)
