"""Page About autonome pour un environnement disposant de Streamlit."""

from importlib.resources import files

import streamlit as st


st.set_page_config(page_title="À propos de MaintiDoc", layout="wide")
st.html(files("maintidoc").joinpath("about.html").read_text(encoding="utf-8"))
