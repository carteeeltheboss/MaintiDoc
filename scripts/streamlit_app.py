"""Streamlit client for the authenticated loopback MaintiDoc API."""
import base64
import os

import requests
import streamlit as st

st.set_page_config(page_title="MaintiDoc", layout="wide")
st.title("MaintiDoc")
base = os.environ.get("MAINTIDOC_WEB_URL", "http://127.0.0.1:8765")
username = st.sidebar.text_input("Utilisateur")
secret = st.sidebar.text_input("Clé d'accès", type="password")
if not username or not secret:
    st.stop()


def api(path, body=None):
    try:
        response = requests.request("GET" if body is None else "POST", base + path,
                                    auth=(username, secret), json=body, timeout=180)
        if not response.ok:
            st.error(response.json().get("error", "Requête refusée."))
            return None
        return response.json()
    except (requests.RequestException, ValueError):
        st.error("API MaintiDoc indisponible.")
        return None


library = api("/api/library")
if library is None:
    st.stop()
manual, maintenance = st.tabs(["Manuels", "Maintenance"])
with manual:
    files = {item["file"]: item["name"] for item in library["files"] if item["pages"]}
    selected = st.multiselect("Manuels indexés", list(files), default=list(files)[:1], format_func=files.get)
    with st.form("search"):
        question = st.text_input("Question", max_chars=2000)
        image = st.file_uploader("Image", type=["png", "jpeg", "jpg", "webp"])
        generate = st.checkbox("Rédiger une réponse", value=True)
        submitted = st.form_submit_button("Rechercher", disabled=not selected)
    if submitted:
        if image and image.size > 8 * 1024 * 1024:
            st.error("L'image dépasse 8 Mio.")
        else:
            result = api("/api/search", {"files": selected, "question": question, "answer": generate, "agent": True,
                                        "image": base64.b64encode(image.getvalue()).decode() if image else None,
                                        "previous": st.session_state.get(f"previous:{username}:{selected}", "")})
            if result:
                st.session_state[f"previous:{username}:{selected}"] = question
                st.write(result["response"] or result["status"])
                for item in result["evidence"]:
                    if result["citations"] and item["id"] not in result["citations"]:
                        continue
                    with st.expander(f"Page {item['page']} · {item['kind']}"):
                        st.text(item["text"] or "")
                        st.link_button("Ouvrir le PDF", base + item["page_url"])

with maintenance:
    with st.form("equipment"):
        operation = st.selectbox("Action", ["history", "tickets", "prepare"])
        equipment = st.text_input("Identifiant équipement")
        title = st.text_input("Titre du brouillon")
        description = st.text_area("Description du brouillon")
        submitted = st.form_submit_button("Exécuter")
    if submitted:
        result = api("/api/maintenance", {"action": operation, "equipment_id": equipment.strip().upper(),
                                          "title": title, "description": description})
        if result:
            st.json(result)
    draft_id = st.text_input("Identifiant du brouillon à examiner")
    key = f"draft:{username}:{draft_id}"
    if st.button("Charger le brouillon", disabled=not draft_id):
        st.session_state[key] = api("/api/maintenance", {"action": "draft", "draft_id": draft_id})
    state = st.session_state.get(key)
    if state:
        draft = state["draft"]
        st.json(draft["payload"])
        if draft["status"] == "pending":
            with st.form("review"):
                password = st.text_input("Mot de passe opérateur", type="password")
                approval = st.form_submit_button("Approuver et créer")
                rejection = st.form_submit_button("Refuser")
            if approval or rejection:
                result = api("/api/maintenance", {"action": "approve" if approval else "reject",
                    "draft_id": draft_id, "revision": draft["revision"], "expected_hash": draft["payload_hash"],
                    "operator_password": password})
                if result:
                    st.session_state.pop(key, None)
                    st.json(result)
