import re

import streamlit as st

from app_settings import APP_VERSION, AUTHOR_URL
from qr_storage import delete_qr, load_saved_qrs


st.title("Galleria dei QR salvati")
st.caption(
    "La galleria è condivisa da chi usa questa istanza dell'app. "
    "I QR Wi-Fi salvati contengono la password nel database locale del server; "
    "evita dati riservati se l'app è pubblica."
)

if "gallery_notice" in st.session_state:
    st.success(st.session_state.pop("gallery_notice"))
if "gallery_error" in st.session_state:
    st.error(st.session_state.pop("gallery_error"))


@st.dialog("Conferma eliminazione")
def confirm_delete_dialog(qr_id, name):
    st.warning(f"Vuoi eliminare definitivamente il QR code **{name}**?")
    confirm_col, cancel_col = st.columns(2)
    with confirm_col:
        if st.button("Elimina definitivamente", type="primary", key=f"confirm_delete_{qr_id}"):
            try:
                delete_qr(qr_id)
            except LookupError as exc:
                st.session_state["gallery_error"] = str(exc)
                st.session_state.pop("pending_delete_qr", None)
                st.rerun()
            st.session_state["gallery_notice"] = f"QR code «{name}» eliminato."
            st.session_state.pop("pending_delete_qr", None)
            st.rerun()
    with cancel_col:
        if st.button("Annulla", key=f"cancel_delete_{qr_id}"):
            st.session_state.pop("pending_delete_qr", None)
            st.rerun()


saved_qrs = load_saved_qrs()
if not saved_qrs:
    st.info("Non hai ancora salvato QR code.")
else:
    for saved_qr in saved_qrs:
        with st.container(border=True):
            details_col, delete_col = st.columns([5, 1], vertical_alignment="center")
            with details_col:
                st.write(f"**{saved_qr['name']}** · {saved_qr['qr_type']}")
                st.caption(f"Salvato il {saved_qr['created_at']}")
                if saved_qr["notes"]:
                    st.write(saved_qr["notes"])
                filename = re.sub(
                    r"[^\w.-]+",
                    "_",
                    saved_qr["name"],
                    flags=re.UNICODE,
                ).strip("._")
                st.download_button(
                    "Scarica PNG",
                    data=saved_qr["png"],
                    file_name=f"{filename or 'qr_code'}.png",
                    mime="image/png",
                    key=f"download_saved_{saved_qr['id']}",
                )
            with delete_col:
                if st.button(
                    "Elimina",
                    icon=":material/delete:",
                    key=f"delete_saved_{saved_qr['id']}",
                ):
                    st.session_state["pending_delete_qr"] = (
                        saved_qr["id"],
                        saved_qr["name"],
                    )
                    st.rerun()

pending_delete_qr = st.session_state.get("pending_delete_qr")
if pending_delete_qr:
    confirm_delete_dialog(*pending_delete_qr)

st.divider()
st.caption(f"Versione {APP_VERSION} · © [Davide Pedretti Biagioni]({AUTHOR_URL})")
