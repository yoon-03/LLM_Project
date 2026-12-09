# Lucian UX/UI Prompt #086 | MIT License (c) 2026 Seokwoooo | https://lucianlabs.dev/uxui-prompt/#086
from pathlib import Path
import streamlit as st

_assets = Path(__file__).parent
_flow = st.components.v2.component(
    'study_flow_reply',
    html=(_assets/'flow_reply.html').read_text(encoding='utf-8'),
    css=(_assets/'flow_reply.css').read_text(encoding='utf-8'),
    js=(_assets/'flow_reply.js').read_text(encoding='utf-8'),
)


def show_flowing_reply(reply, key):
    _flow(key=key, data={'reply': reply})


def thinking_dots():
    return '<div class="u086-dots" role="status" aria-label="생각하는 중"><i></i><i></i><i></i><span>생각하고 있어요</span></div>'
