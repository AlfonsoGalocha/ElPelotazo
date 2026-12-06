"""Configuracion centralizada via variables de entorno.

Toda configuracion sensible o dependiente de entorno vive aqui. Nunca
hardcodear API keys ni URLs de base de datos en el resto del codigo.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    # Ruta ABSOLUTA a proposito (no ".env" relativo): pydantic-settings
    # resuelve una ruta relativa contra el cwd del proceso que arranca la
    # app, no contra la raiz del repo. Si uvicorn/la CLI se lanzan desde
    # otro directorio, un ".env" relativo se "encuentra" (o no) de forma
    # silenciosa y sin ningun error -> variables como ODDS_API_KEY parecen
    # configuradas pero nunca se cargan. Con ruta absoluta, siempre es el
    # `.env` de la raiz del proyecto, se lance como se lance.
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    app_env: str = "development"
    log_level: str = "INFO"

    database_url: str = f"sqlite:///{REPO_ROOT}/data/processed/football_edge.db"
    redis_url: str | None = None

    football_data_co_uk_enabled: bool = True
    understat_enabled: bool = False
    fbref_enabled: bool = False
    api_football_enabled: bool = False
    api_football_key: str | None = None
    # api-football.com emite keys para su propio host directamente
    # ("v3.football.api-sports.io", header x-apisports-key) o, si te
    # registras via RapidAPI, para un host distinto con otras cabeceras
    # ("api-football-v1.p.rapidapi.com", headers X-RapidAPI-Key/-Host).
    # Ambas son la MISMA API/datos, solo cambia como se autentica: por eso
    # este flag en vez de asumir uno de los dos.
    api_football_use_rapidapi: bool = False
    odds_api_enabled: bool = False
    odds_api_key: str | None = None
    # "alternate_totals" (linea 1.5 de goles) y "btts" son mercados
    # "additional" de The Odds API: a diferencia de h2h/totals, la API los
    # factura aparte y solo se pueden pedir por evento individual (ver
    # ingestion/odds/provider.py), lo que multiplica las requests por
    # partido en vez de 1 por liga. Desactivado por defecto para no agotar
    # el plan gratuito (500 req/mes) sin que el usuario lo decida.
    odds_api_fetch_additional_markets: bool = False

    model_artifacts_dir: str = "models/artifacts"
    random_seed: int = 42

    # --- Filtro de calidad para ranking de senhales (prediction/ranking.py) ---
    # Deliberadamente permisivos por defecto (seccion 7 de la revision de
    # arquitectura: "no hardcodear un umbral agresivo sin estudiar antes su
    # efecto"). El filtro DURO solo descarta datos invalidos o sin
    # evidencia real; degradar una senhal de baja calidad (cuota 1.02, poco
    # edge, pocas casas) es trabajo del SCORING de ranking, no de este
    # filtro. Ajustables sin tocar codigo.
    # 1.45 (no 1.01): BUG REAL corregido (feedback de usuario, 2026-09-19).
    # Con 1.01, una cuota 1.02 (modelo 98%, prediccion casi segura, edge
    # practicamente nulo) PASABA el filtro duro -- solo la quedaba abajo
    # el SCORING (probabilidad^2 x edge), pero si un dia habia pocas
    # senhales candidatas, esa cuota irrisoria podia colarse igual en el
    # top-N por falta de competencia, exactamente el mismo problema que
    # `max_signal_odds` resuelve en el extremo alto. 1.45 es simetrico a
    # esa logica: por debajo, el margen para que exista edge real es tan
    # estrecho que casi nunca compensa el riesgo de un modelo mal
    # calibrado. Ajustable; nunca hardcodeado en el frontend.
    min_signal_odds: float = 1.45
    min_edge_pp: float = 0.0  # exige edge NO negativo (el modelo no puede ir peor que el mercado)
    min_bookmakers: int = 1  # al menos una casa real respaldando la cuota (nunca 0 = "sin mercado")
    min_data_quality: float = 0.0  # sin filtro adicional por defecto; confidence ya lo pondera
    # UNICA excepcion deliberada a "el filtro duro no juzga calidad": un
    # "edge" grande en un resultado muy improbable (p.ej. modelo ~12% /
    # cuota justa 8, mercado ofrece 15) es matematicamente un edge real,
    # pero no es una prediccion util para destacar en "Mejores señales" --
    # sigue siendo mas probable que falle que que acierte, y el cuadrado
    # de la probabilidad en el scoring no basta para que quede fuera del
    # top-N si un dia hay pocas senhales candidatas (feedback real de
    # usuario, 2026-09-18).
    #
    # 4.0, no 6.0 (bajado 2026-11, seccion 16 de architecture_audit.md):
    # 6.0 era un valor de partida SIN evidencia (solo "probabilidad
    # implicita < ~17%"). La evidencia real reunida despues
    # (`debug_odds_vs_hitrate.py`, n=1133, por bucket de cuota) muestra
    # que el ROI historico es ~vig normal hasta cuota 4 (1-2: -2.5%, 2-3:
    # -10.3%, 3-4: -2.8%) y se DESPLOMA justo por encima (4-6: -34.3%,
    # hit rate real 13.9% frente a ~21.7% que decia el modelo; 6+: -77.9%,
    # hit rate real 3.6% frente a ~15.8%). Intentar corregir esto via
    # scoring (techo de edge/cola, ver secciones 12-15) demostro en la
    # practica NO ser suficiente: con datos reales, seguian apareciendo
    # como "Destacados"/"Mejores oportunidades" victorias locales a cuota
    # 5-6 (feedback real de usuario, 2026-11-17 -- "quiero que actue con
    # sentido comun"). Mismo mecanismo `max_signal_odds` ya existente
    # (nunca una formula nueva ni pesos inventados), simplemente alineado
    # con donde la evidencia real muestra que el filtro hace falta. Sigue
    # siendo ajustable; `None` desactiva el filtro por completo.
    max_signal_odds: float | None = 4.0

    # --- "Mejores oportunidades": cambio de filosofia del ranking (pedido
    # real del usuario, 2026-11) ---
    # Banda de cuotas DISTINTA (y mas estrecha) que `min_signal_odds`/
    # `max_signal_odds`: esos dos siguen siendo el filtro de SANIDAD
    # general (cuota invalida / tiro muy largo) que usan v1/v2 -- estos
    # dos son el requisito NUEVO, deliberadamente conservador, de la
    # estrategia v3 ("apuestas relativamente conservadoras, pero que
    # sigan teniendo rentabilidad potencial", nunca la mayor discrepancia
    # modelo-mercado). Son los VALORES POR DEFECTO; el usuario puede
    # cambiarlos en Configuracion sin reiniciar el backend -- ver
    # db/models/core.py::RankingConfig y services/ranking_config_service.py,
    # que lee la preferencia guardada y cae aqui solo si no hay ninguna.
    api_football_odds_window_days: int = Field(default=15, ge=1, le=15)
    shadow_min_probability: float = Field(default=.65, ge=0, le=1)
    coliseum_paths: int = Field(default=5000, ge=1, le=50000)
    coliseum_seed: int = 41
    coliseum_risk_low: float = Field(default=.05, gt=0, lt=1)
    coliseum_risk_middle: float = Field(default=.10, gt=0, lt=1)
    coliseum_risk_high: float = Field(default=.20, gt=0, lt=1)
    coliseum_ruin_badge: float = Field(default=.05, ge=0, le=1)
    coliseum_drawdown_badge: float = Field(default=.30, ge=0, le=1)
    coliseum_champion_ruin: float = Field(default=.01, ge=0, le=1)
    coliseum_champion_drawdown: float = Field(default=.10, ge=0, le=1)
    coliseum_stress_percent: int = Field(default=0, ge=0, le=100)
    prematch_open_minutes: int = Field(default=720, gt=0)
    prematch_close_minutes: int = Field(default=300, gt=0)
    prematch_close_fresh_minutes: int = Field(default=15, gt=0)
    prematch_switch_margin: float = Field(default=.015, ge=0, le=1)
    prematch_switch_cooldown_minutes: int = Field(default=20, ge=0)
    # Valor original de v3 (1.35), bajado a 1.30 sin tocar este comentario
    # ni los tests el 2026-11-23 (commit 7f8b7c9). Restaurado en la
    # auditoria v2.8 (2026-11-25) tras confirmarlo explicitamente con el
    # usuario -- `backend/tests/integration/test_api.py::test_ranking_config_*`
    # ya esperaban 1.35 desde que v3 se activo, asi que esos tests estaban
    # en rojo desde esa fecha sin que nadie lo hubiera notado.
    min_opportunity_odds: float = 1.35
    # Virtual bot capital policy (services/bot_capital.py). The experimental
    # aggressive profile needs BOT_AGGRESSIVE_AUTHORIZED=true as well.
    bot_risk_profile: str = "moderado"
    bot_aggressive_authorized: bool = False
    # Floor for every automatic stake, in euros. It never overrides exposure or reserve limits.
    bot_min_stake_eur: float = 2.0
    max_opportunity_odds: float = 1.90  # ver comentario de min_opportunity_odds arriba

    # --- Calidad de mercado (prediction/market_quality.py) ---
    # Clasificacion HIGH/MEDIUM/LOW basada en cuantas casas respaldan el
    # consenso y cuanto se dispersan sus cuotas -- NUNCA se mezcla con la
    # calibracion del modelo (eso es `confidence`, prediction/confidence.py).
    # Umbrales de partida, no un estandar universal: ajustar segun cuantas
    # casas cubre realmente tu fuente de cuotas.
    market_quality_high_min_bookmakers: int = 5
    market_quality_medium_min_bookmakers: int = 3
    # Dispersion relativa = (cuota_max - cuota_min) / cuota_mediana. Por
    # encima de este umbral, muchas casas respaldando el mercado ya NO
    # basta para "HIGH": una dispersion grande sugiere que el "consenso"
    # es menos fiable de lo que el numero de casas por si solo sugiere.
    market_quality_max_dispersion_ratio: float = 0.15

    # --- Frescura de cuotas ---
    # `None` (por defecto): no se excluye nada por antigueedad, solo se
    # muestra la edad de la cuota (seccion 12: "no inventar frescura", pero
    # tampoco descartar senhales sin evidencia de que haga falta). Fija un
    # entero para activar la exclusion dura (`ExclusionReason.STALE_ODDS`).
    max_odds_age_minutes: int | None = None
    opportunity_max_odds_age_minutes: int = 360

    # --- Agente Jarvis (backend/app/agent/) ---
    # Desactivado por defecto: hasta que se ponga una API key real, el
    # endpoint /agent/chat responde 503 en vez de fallar a medias. Nunca
    # se ejecuta ninguna llamada a un LLM externo sin que esto sea true a
    # proposito.
    agent_enabled: bool = False
    # Interfaz LLMClient abstraida (backend/app/agent/llm.py) para poder
    # cambiar de proveedor sin tocar el orquestador. Dos implementaciones:
    # - "anthropic": API de Anthropic facturada por token (necesita
    #   ANTHROPIC_API_KEY de pago, console.anthropic.com).
    # - "claude_code": usa el Claude Agent SDK (el motor de Claude Code)
    #   con el CLI `claude` logueado localmente via suscripcion Claude
    #   Pro/Max ('claude login') -- el consumo sale de esa suscripcion, sin
    #   API key de pago aparte. Requiere tener el CLI instalado en la
    #   maquina donde corre el backend (no vale solo con pip install).
    agent_llm_provider: str = "anthropic"
    anthropic_api_key: str | None = None
    # Haiku por defecto a proposito (seccion 19, control de costes): esta
    # tarea es sobre todo "decidir que tool llamar" e interpretar una
    # respuesta estructurada, no razonamiento complejo -- un modelo barato
    # basta. Subir a un modelo mas potente es cambiar esta variable, nunca
    # tocar codigo.
    agent_llm_model: str = "claude-haiku-4-5-20251001"
    agent_max_tool_iterations: int = 4
    agent_tool_timeout_seconds: float = 10.0
    # Autenticacion MINIMA (uso personal, sin multiusuario, seccion C de la
    # entrevista): un secreto compartido en la cabecera X-Agent-Key. No es
    # un sistema de auth completo, pero sin esto el endpoint quedaria
    # abierto a cualquiera en cuanto se exponga a internet (pedido en la
    # misma conversacion). `None` deshabilita el endpoint por completo,
    # nunca lo deja abierto "por defecto".
    agent_shared_secret: str | None = None

    # --- Alertas proactivas de Jarvis (backend/app/agent/alerts.py, Fase 6) ---
    # Desactivadas por defecto a proposito (seccion 13 del brief: "quiero
    # que esto sea configurable", nunca un ON silencioso). Generan filas en
    # `agent_alerts` (contradicciones/baja fiabilidad/outliers/senhales de
    # valor de la jornada actual) que la tool `get_active_alerts` puede
    # consultar -- de momento SOLO se guardan, no se envian a ningun sitio
    # (no hay canal de notificacion decidido todavia: email/Telegram/push
    # son trabajo futuro cuando el usuario elija uno, ver docs/modeling.md).
    agent_alerts_enabled: bool = False
    # Puntos porcentuales de edge minimo para que la mejor prediccion de un
    # partido genere una alerta de "senhal de valor" (seccion 13: "Minimum
    # edge: 5%").
    agent_alert_min_edge_pp: float = 5.0
    # Nivel minimo de `signal_tier()` (prediction/confidence.py) para esa
    # misma alerta -- reusa la misma clasificacion HIGH/MEDIUM/LOW ya
    # existente en vez de inventar un segundo umbral de "confianza"
    # (seccion 13: "Minimum confidence: MEDIUM").
    agent_alert_min_tier: str = "MEDIUM_DATA_SUPPORT"
    # Lista de competition_code a vigilar; vacia = todas las conocidas
    # (seccion 13: "Leagues: Premier / La Liga / Serie A").
    agent_alert_leagues: list[str] = []

    # --- MLflow (tracking de entrenamientos, seccion 'experiment tracking'
    # del brief profesional) ---
    # Desactivado por defecto (mismo patron que agent_enabled/agent_alerts_enabled:
    # nunca anhadir una dependencia operativa nueva sin que el usuario lo
    # decida a proposito). Cuando esta activo, cada `train_competition_models`
    # registra params/metrics de ESE entrenamiento en un tracking store local
    # (file:// por defecto, sin necesitar un servidor MLflow) -- puramente
    # informativo, nunca cambia que modelo se usa en produccion (eso sigue
    # decidiendolo el backtest real, ver models/goals/model_selection.py).
    mlflow_enabled: bool = False
    # `None` -> SQLite local en <repo>/mlruns.db (sin servidor; MLflow >= 3
    # rechaza el file store plano "file://..." por defecto, ver
    # services/mlflow_tracking.py). Se puede apuntar a un servidor MLflow
    # real (http://...) si se despliega uno.
    mlflow_tracking_uri: str | None = None
    mlflow_experiment_name: str = "football-edge-detector"

    # --- Transcripcion de voz de Jarvis (backend/app/agent/transcription.py, Fase 7) ---
    # faster-whisper corre EN NUESTRO backend (nunca en un servicio externo
    # de Google) -- ver comentario en pyproject.toml sobre por que el
    # reconocimiento de voz nativo del navegador no sirve en Brave. Tamanho
    # de modelo por defecto pequenho a proposito: "base" transcribe bien
    # espanhol conversacional corto y tarda pocos segundos en CPU, sin
    # necesitar GPU. "small" en vez de "base" tras un bug real reportado
    # (2026-09-29): "base" confundia nombres propios como "Bayern de
    # Múnich" -> "Bayern de Monoch"; "small" mejora sensiblemente el
    # reconocimiento de nombres propios/extranjeros mantiendo un tiempo de
    # inferencia razonable en CPU para clips cortos. Sube a "medium" si aun
    # asi no basta.
    whisper_model_size: str = "small"
    # "int8" es mucho mas rapido en CPU que "float32"/"float16" con perdida
    # de precision minima para audio corto -- CTranslate2 (motor de
    # faster-whisper) esta pensado para esto, no es un atajo improvisado.
    whisper_compute_type: str = "int8"
    # Directorio bajo el volumen `./data` (ya montado en docker-compose.yml)
    # para que el modelo descargado sobreviva a un `docker compose down` en
    # vez de re-descargarse en cada arranque del contenedor.
    whisper_model_cache_dir: str = "data/cache/whisper"

    # --- Sintesis de voz de Jarvis (backend/app/agent/tts.py, POST /agent/speak) ---
    # Misma logica que Whisper para STT: `speechSynthesis` nativa del
    # navegador da 0 voces en Linux (Brave/Chromium dependen de un
    # servicio de voces de Google no disponible ahi) -- Piper sintetiza
    # localmente en CPU. "davefx" es una voz neuronal de calidad media en
    # espanhol de Espanha; cambia a otra voz de
    # https://github.com/rhasspy/piper/blob/master/VOICES.md si prefieres
    # otro acento/timbre (formato "<idioma>-<nombre>-<calidad>").
    piper_voice: str = "es_ES-davefx-medium"
    piper_voice_cache_dir: str = "data/cache/piper"

    @property
    def model_artifacts_path(self) -> Path:
        path = REPO_ROOT / self.model_artifacts_dir
        path.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache
def get_settings() -> Settings:
    return Settings()
