import streamlit as st

st.set_page_config(page_title="Generatore di QR code", page_icon=":material/qr_code_2:")

pages = [
    st.Page(
        "app_pages/generatore.py",
        title="Genera QR code",
        icon=":material/qr_code_2:",
        default=True,
    ),
    st.Page(
        "app_pages/galleria.py",
        title="Galleria",
        icon=":material/photo_library:",
    ),
]

st.navigation(pages).run()
