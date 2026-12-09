# Lucian UX/UI Prompt #079 | MIT License (c) 2026 Seokwoooo | https://lucianlabs.dev/uxui-prompt/#079
"""Skeleton slots replaced when actual content is ready."""


def skeleton_html(*, page=False):
    def line(width, height=13):
        return f'<div class="u079-s" style="width:{width};height:{height}px"><span class="u079-sk"></span></div>'
    body = line("84%") + line("100%") + line("92%") + line("65%")
    if page:
        body = (line("55%", 32) + line("38%", 12)
                + '<div class="u079-acts">' + line("70px", 28) * 4 + '</div>'
                + '<div class="u079-panel">' + body + line("100%", 130) + '</div>')
    return ('<div class="u079 study-skeleton' + (' page-skeleton' if page else '')
            + '" role="status" aria-label="화면을 불러오는 중" aria-busy="true">'
            + '<div aria-hidden="true">' + body + '</div></div>')
