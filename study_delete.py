from pathlib import Path
import streamlit as st
_assets=Path(__file__).parent
_delete=st.components.v2.component('study_delete_confirm',html=(_assets/'delete_confirm.html').read_text(encoding='utf-8'),css=(_assets/'delete_confirm.css').read_text(encoding='utf-8'),js=(_assets/'delete_confirm.js').read_text(encoding='utf-8'))

def delete_confirmation(set_id,title,attempt=0):
    result=_delete(key=f'delete_confirm_{set_id}_{attempt}',data={'title':title},on_action_change=lambda:None)
    return result.get('action')
