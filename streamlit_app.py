"""Streamlit Community Cloud entry point. Mount the same classroom used locally."""
from contextlib import asynccontextmanager, closing
from pathlib import Path

import streamlit as st
from a2wsgi import WSGIMiddleware
from starlette.routing import Mount

import app as classroom


@asynccontextmanager
async def startup(_app):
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
