# El Gran Senado

Primera versión experimental de evidencia y deliberación descriptiva. Acceso en Centro de Bots → El Gran Senado.

## Ejecutar una sesión

Después de arrancar la API y aplicar la migración 011:

```sh
docker compose exec -T backend python -m backend.app.services.senate
```

El comando requiere acceso al Docker local. La interfaz y la API son de lectura. La primera sesión se genera de forma explícita. Una revisión idéntica devuelve la sesión existente. PostgreSQL serializa las ejecuciones y protege las sesiones persistidas contra modificaciones y borrados.

## Cómo leer una sesión

Solo entran decisiones seleccionadas y liquidadas como acierto o fallo antes del corte, con probabilidad, cuota y captura enlazada al mismo partido. La captura debe preceder a la decisión, y la liquidación debe ser posterior al inicio. Dentro de cada estrategia, rango y cohorte, las réplicas idénticas de un partido y mercado cuentan una vez. Si discrepan en probabilidad, cuota o resultado, se excluye ese evento del segmento. Los partidos y eventos globales se deduplican entre delegaciones.

El Brier es la media de (probabilidad − resultado binario) al cuadrado. El control de 10 € virtuales por evento usa la cuota registrada. Si gana, suma 10 € por (cuota − 1). Si falla, resta 10 €. Es un control retrospectivo descriptivo sobre las operaciones observadas. No mide la rentabilidad de una banca operativa ni constituye evidencia prospectiva.

La primera crítica investiga dependencia del día de partido más favorable. Cuando retirarlo vuelve no positivo un resultado descriptivo inicialmente positivo, la sesión registra una defensa, una crítica y una réplica con las cifras de soporte. Los identificadores de decisión remiten a los registros de origen.

Pendientes de fases posteriores: comparación probabilística emparejada, investigación por versión y competición, votos, nominaciones, veredicto independiente, controles prospectivos, hipótesis versionadas, reputación y programación automática.
