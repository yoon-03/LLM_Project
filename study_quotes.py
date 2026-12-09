# Lucian UX/UI Prompt #220 | MIT License (c) 2026 Seokwoooo | https://lucianlabs.dev/uxui-prompt/#220
from pathlib import Path
from markdown_it import MarkdownIt
import streamlit as st

_assets = Path(__file__).parent
_summary = st.components.v2.component('study_summary_quote',
    html=(_assets/'summary_quote.html').read_text(encoding='utf-8'),
    css=(_assets/'summary_quote.css').read_text(encoding='utf-8'),
    js=(_assets/'summary_quote.js').read_text(encoding='utf-8'))


def render_summary(markdown, set_id):
    html = MarkdownIt('commonmark', {'html': False}).enable(['table','strikethrough']).render(markdown)
    result = _summary(key=f'summary_quote_{set_id}', data={'html':html}, on_quote_change=lambda:None)
    return result.get('quote')


def request_quote(text):
    st.session_state.pending_quote = text
    st.session_state.requested_tab = '질문하기'
    st.rerun()
