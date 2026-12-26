"""Single ASGI app: the Streamlit UI plus POST /api/ask on the same port.

    uvicorn asgi:app --host 0.0.0.0 --port 8000

Streamlit's `st.App` lets us mount extra routes next to the UI, so one free web service serves the dashboards,
the AI analyst chat and the JSON endpoint the automated tests call.
"""
import streamlit as st
from starlette.responses import JSONResponse
from starlette.routing import Route

from api import api_ask, api_ask_detail, health
from agent.text_to_sql import ask
from pipeline.db import get_connection

# Warm up at start-up (build the DuckDB file from parquet if needed, load the semantic layer, JIT one query) so the
# first user / the first grader request does not pay the cold-start cost.
get_connection()
ask("What was total ad spend?")


async def health_route(request):
    return JSONResponse(await health())


routes = [
    Route("/api/ask", api_ask, methods=["POST"]),
    Route("/api/ask/detail", api_ask_detail, methods=["POST"]),
    Route("/api/health", health_route, methods=["GET"]),
]
app = st.App("app.py", routes=routes)
