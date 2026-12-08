import streamlit as st

st.set_page_config(page_title="AFG-CodeLab", page_icon="🎓", layout="centered")
st.title("AFG-CodeLab")
st.write("Python · 3 модуля · 12 заданий")
st.write("Курсқа кіру үшін мұғалім берген логин мен құпиясөзді қолдан.  "
         "Для входа используй логин и пароль от учителя.")
st.link_button("Курсқа кіру / Войти в CodeLab", "./campus/", type="primary")
