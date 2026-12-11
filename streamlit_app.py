"""Streamlit Community Cloud entry point. Mount the same classroom used locally."""
import os
from contextlib import asynccontextmanager, closing
from pathlib import Path

import streamlit as st
from a2wsgi import WSGIMiddleware
from starlette.routing import Mount

import app as classroom


@asynccontextmanager
async def startup(_app):
    # The tutor reads its free Gemini key from the environment; copy it from Secrets (TOML).
    try:
        for key in ("GEMINI_API_KEY", "AFG_TUTOR_MODEL"):
            if key in st.secrets:
                os.environ.setdefault(key, str(st.secrets[key]))
    except Exception:  # no secrets.toml: the tutor stays hidden
        pass
    with closing(classroom.dbconnect()) as conn:
        conn.executescript(classroom.SCHEMA)
        password = classroom.setup_teacher(conn)
        if password:
            print(f"CodeLab | ADMIN | {password}", flush=True)
    yield


app = st.App(
    str(Path(__file__).with_name("welcome.py")),
    routes=[Mount("/campus", app=WSGIMiddleware(classroom.application))],
    lifespan=startup,
)
