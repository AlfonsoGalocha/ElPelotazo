"""v3.1 -- motor de fuerza entre categorias (Copa del Rey / cold start).

Deliberadamente SEPARADO del pipeline Dixon-Coles/ML por liga
(backend/app/models/goals): ese pipeline asume un conjunto homogeneo de
equipos de UNA competicion con historico suficiente -- aqui, en cambio,
cada eliminatoria enfrenta equipos de categorias distintas, muchos con
apenas 10-20 partidos reales disponibles. Nunca se reusa como modelo
"activo"/candidato de ninguna liga existente (ver
services/cross_category_predictions.py).
"""
