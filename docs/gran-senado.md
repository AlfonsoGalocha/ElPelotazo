# El Gran Senado

Investigación experimental sobre evidencia observada y seguimiento prospectivo. Acceso en Centro de Bots → El Gran Senado.

## Ejecutar una sesión

Después de arrancar la API y aplicar la migración 011:

```sh
docker compose exec -T backend python -m backend.app.services.senate
```

El comando requiere acceso al Docker local. La interfaz y la API son de lectura. El scheduler comprueba cada hora si han pasado siete días desde la última sesión. El comando manual permite ejecutar una sesión antes. Una revisión idéntica devuelve la sesión existente. PostgreSQL serializa las ejecuciones y protege las sesiones persistidas contra modificaciones y borrados.

## Cómo leer una sesión

Solo entran decisiones seleccionadas y liquidadas como acierto o fallo antes del corte, con probabilidad, cuota y captura enlazada al mismo partido. La captura debe preceder a la decisión, y la liquidación debe ser posterior al inicio. Dentro de cada estrategia, rango y cohorte, las réplicas idénticas de un partido y mercado cuentan una vez. Si discrepan en probabilidad, cuota o resultado, se excluye ese evento del segmento. Los partidos y eventos globales se deduplican entre delegaciones.

El Brier es la media de (probabilidad − resultado binario) al cuadrado. El control de 10 € virtuales por evento usa la cuota registrada. Si gana, suma 10 € por (cuota − 1). Si falla, resta 10 €. Es un control retrospectivo descriptivo sobre las operaciones observadas. No mide la rentabilidad de una banca operativa ni constituye evidencia prospectiva.

La primera crítica investiga dependencia del día de partido más favorable. Cuando retirarlo vuelve no positivo un resultado descriptivo inicialmente positivo, la sesión registra una defensa, una crítica y una réplica con las cifras de soporte. Los identificadores de decisión remiten a los registros de origen.

## Contrastes, hipótesis y controles

Se emparejan partidos y códigos de mercado del mismo corte, rango y cohorte. Se compara Brier y log loss, con peso igual por partido. Se informa también la sensibilidad al retirar el día cuya contribución a la diferencia es mayor. Solo se formula una hipótesis cuando la diferencia descriptiva es material y se mantiene al retirar ese día. Los seguimientos usan decisiones posteriores al corte de la hipótesis, con checkpoints de 20, 50, 100, 200 y 500 partidos. La confirmación inferencial queda pendiente.

Las nominaciones requieren al menos 100 liquidaciones, 20 días y pares de métodos distintos dentro del mismo universo y categoría del Coliseo. El criterio experimental del Senado divide el crecimiento observado por uno más el drawdown máximo. Una selección por delegación y familia en cada cupo evita que las variantes de un método monopolicen la lista. El filtro adicional reutiliza el informe observado del Coliseo publicado antes del corte, con probabilidad de ruina ≤ 1 % y de drawdown > 50 % ≤ 10 %. La Arena, el Supervisor por crecimiento logarítmico, el Senado, el Senado pasado por dicho filtro y un control aleatorio reproducible quedan registrados antes de observar liquidaciones posteriores. El seguimiento informa datos descriptivos por brazo.

Los representantes se eligen por días y liquidaciones, con un representante por método. Cada delegación puede aportar un voto o abstención a cada candidatura; la delegación del candidato se abstiene. El voto analiza el drawdown frente a su propio grupo y sirve para priorizar candidaturas, sin peso estadístico. El brazo filtrado exige también un estado compatible en el informe independiente del Supervisor. El Senado no escribe informes ni estados operativos del Supervisor.

El historial de investigación muestra hipótesis respaldadas provisionalmente, refutadas o inconclusas por representante. El recuento no incrementa su peso de voto. Pendientes: métricas inferenciales de utilidad entre controles, revisión temporal de la calidad de las nominaciones y ampliación de los roles.

## Sala de debate

La primera ronda contrapone un dato verificable y una objeción de otra delegación. La investigación posterior recalcula el contraste sin el día de mayor contribución y agrupa los pares por liga y versión temporal de la captura. La réplica registra si la ventaja se conserva, se reduce a menos de la mitad, cambia de signo o presenta una competición con efecto contrario. Se abre un hilo por pareja de delegaciones, hasta 16 por sesión. La etiqueta «sin identificar» preserva la falta de procedencia histórica.

El marcador descriptivo de reputación usa un peso con semivida de 180 días y una contracción neutral equivalente a cuatro observaciones. Una hipótesis inconclusa se cuenta en el historial pero aporta cero al marcador. El peso no interviene en la evaluación del Supervisor.
