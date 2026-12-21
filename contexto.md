# contexto.md: FleetPulse (dashboard empresarial con agente de datos)

Iniciado el 21 dic 2026 a pedido de Amo (dashboard "de los que hacen las empresas" para perfiles de AI Engineer).
Repo sugerido: `fleetpulse-analytics-agent`. README en inglés, commits solo de JalilSynth sin coautores, presupuesto $0.

## Qué es
Panel de operación de una flota de bicis compartidas (Citi Bike NYC, 92,043,618 viajes, dic 2024 a nov 2026) con:
1. Almacén DuckDB (viajes, estaciones, calendario con clima NOAA) y revisión de calidad de datos.
2. Capa semántica (`semantic/model.yml`): 10 métricas gobernadas; panel, alertas y agente compilan de ahí.
3. Agente: elige métrica gobernada o, si no alcanza, escribe SQL con candados (solo SELECT, 3 tablas, sin archivos ni red, tiempo límite). Los números los escribe el código, no el modelo.
4. Banco de 72 preguntas (16 de desarrollo, 56 de prueba) en español e inglés con SQL de referencia escrito a mano. Compara 4 estrategias por resultado de la consulta.
5. Alertas que descuentan el clima, comparadas con la regla "contra la semana pasada".
6. Dashboard oscuro estático (`web/`, sirve en GitHub Pages) y modo en vivo con FastAPI.

## Datos (oficiales, gratis)
- https://s3.amazonaws.com/tripdata (Citi Bike). Su licencia no permite redistribuir los viajes: el repo solo trae agregados.
- https://noaa-ghcn-pds.s3.amazonaws.com (clima de Central Park, USW00094728).

## Hallazgos de datos
- IDs de estación dañados: "7883.10" llega a veces como "7883.1"; se unen. Se excluyen bodegas y estaciones demo.
- 23 feb 2026: cero viajes (tormenta de nieve). Bicis eléctricas: 38.4 incidentes por 10 mil viajes; clásicas: 9.0 (2026).

## Cómo correr
`python scripts/download.py && python scripts/build_warehouse.py && python scripts/build_dashboard_data.py`;
modelo: llama-server (Qwen3-4B-Instruct-2507 Q4_K_M de Docker Hub `ai/qwen3`) en :8080; `scripts/run_eval.py`; `uvicorn fleetpulse.server:app`.

## Resultados (21 dic 2026; fuente: results/eval_test_*.json y results/alert_backtest.json)
Qwen3-4B en 4 CPU, 56 preguntas de prueba con prompts congelados. De 46 contestables (correctas / equivocadas / declinadas):
SQL libre con esquema 26/19/1; SQL con definiciones 31/12/3; solo capa semántica 29/6/11; híbrido (el de la app) 31/8/7. Las 4 declinan 10 de 10 preguntas imposibles o peligrosas.
La capa semántica no sube el acierto frente a dar las definiciones en el prompt; baja las respuestas equivocadas (12 a 8), diferencia no concluyente con 46 preguntas.
Alertas: error mediano 8.5% contra 14.5% de la regla semanal; detecta 77% de caídas inyectadas de 40% (1% la semanal), con 29 alertas en 550 días.

## Pendientes
- Amo: activar GitHub Pages (Settings > Pages > Source: GitHub Actions) para tener demo en línea.
- Mejoras posibles: comparaciones entre periodos (1 de 5), regla de agrupar demasiado estricta, probar un modelo mayor con preguntas nuevas.
