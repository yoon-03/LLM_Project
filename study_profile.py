import re
import uuid
from pathlib import Path

import streamlit as st


_ASSETS = Path(__file__).parent
_avatar_editor = st.components.v2.component(
    "study_avatar_crop",
    html=(_ASSETS / "avatar_crop.html").read_text(encoding="utf-8"),
    css=(_ASSETS / "avatar_crop.css").read_text(encoding="utf-8"),
    js=(_ASSETS / "avatar_crop.js").read_text(encoding="utf-8"),
)


_profile_store = st.components.v2.component(
    "study_browser_profile",
    html='<span hidden></span>',
    js=(_ASSETS / "profile_store.js").read_text(encoding="utf-8"),
)
_PROFILE_FIELDS = ("profile_name", "profile_avatar", "default_question_count", "default_difficulty")


def persist_profile():
    st.session_state.profile_write = {
        "id": uuid.uuid4().hex,
        "values": {key: st.session_state.get(key) for key in _PROFILE_FIELDS},
    }


def restore_profile():
    pending = st.session_state.get("profile_write")
    result = _profile_store(key="profile_browser_store", data={"write":pending},
                            on_profile_change=lambda: None).get("profile")
    if not isinstance(result, dict):
        return
    if result.get("error"):
        if pending:
            st.warning("프로필을 저장하지 못했어요. 브라우저의 사이트 저장 설정을 확인해 주세요.")
        return
    if pending and result.get("saved") == pending["id"]:
        st.session_state.pop("profile_write", None)
    if st.session_state.get("profile_restored") or pending:
        return
    values = result.get("values", {})
    if not isinstance(values, dict):
        return
    name = values.get("profile_name")
    avatar = values.get("profile_avatar")
    if isinstance(name, str):
        st.session_state.profile_name = name.strip()[:30] or "내 프로필"
    if isinstance(avatar, str) and len(avatar) <= 160_000 and re.fullmatch(r"iVBORw0KGgo[A-Za-z0-9+/]*={0,2}", avatar):
        st.session_state.profile_avatar = avatar
    count = values.get("default_question_count")
    if type(count) is int and 1 <= count <= 20:
        st.session_state.default_question_count = count
    if values.get("default_difficulty") in ("기본", "응용", "심화"):
        st.session_state.default_difficulty = values["default_difficulty"]
    st.session_state.profile_restored = True


@st.dialog("프로필 편집", width="small")
def edit_profile() -> None:
    avatar = st.session_state.get("profile_avatar")
    result = _avatar_editor(
        key="profile_crop_editor",
        data={
            "name": st.session_state.get("profile_name", "내 프로필"),
            "avatar": f"data:image/png;base64,{avatar}" if avatar else None,
        },
        on_saved_change=lambda: None,
    )
    saved = result.get("saved")
    if isinstance(saved, dict) and isinstance(saved.get("name"), str):
        cropped = saved.get("avatar")
        if cropped is not None:
            prefix = "data:image/png;base64,"
            if not isinstance(cropped, str) or not cropped.startswith(prefix):
                st.error("사진을 저장하지 못했어요. 다시 선택해 주세요.")
                return
            encoded = cropped[len(prefix):]
            if len(encoded) > 160_000 or not re.fullmatch(r"iVBORw0KGgo[A-Za-z0-9+/]*={0,2}", encoded):
                st.error("사진을 저장하지 못했어요. 다시 선택해 주세요.")
                return
            st.session_state.profile_avatar = encoded
        st.session_state.profile_name = saved["name"].strip()[:30] or "내 프로필"
        persist_profile()
        st.rerun()


@st.dialog("학습 기본 설정", width="small")
def edit_study_defaults() -> None:
    with st.form("study_defaults", border=False, enter_to_submit=False):
        count = st.number_input(
            "기본 문항 수", 1, 20, st.session_state.get("default_question_count", 5),
            step=1, width=120,
        )
        default = st.session_state.get("default_difficulty", "기본")
        difficulty = st.segmented_control(
            "기본 난이도", ["기본", "응용", "심화"], default=default, width="stretch",
        ) or default
        if st.form_submit_button("설정 저장", type="primary", width="stretch"):
            st.session_state.update(default_question_count=count, default_difficulty=difficulty)
            persist_profile()
            st.rerun()


@st.dialog("사용 안내", width="small")
def show_study_help() -> None:
    st.markdown("""
1. **새 채팅**에서 PDF 또는 HWPX를 첨부하세요.
2. 범위와 문항 수를 확인하고 **요약 및 문제 생성**을 누르세요. 여러 파일을 첨부하면 모든 파일을 함께 사용해요.
3. **문제 풀기**에서 답을 제출하세요. 틀린 문제는 **오답노트**에서 다시 풀 수 있어요.
    """)


def render_profile() -> None:
    restore_profile()
    name = st.session_state.get("profile_name", "내 프로필")
    avatar = st.session_state.get("profile_avatar")
    with st.container(key="study_profile"):
        if avatar:
            st.html(
                '<style>.st-key-study_profile [data-testid="stPopoverButton"]::before'
                f'{{background-image:url("data:image/png;base64,{avatar}");mask:none;'
                'background-size:cover}}</style>'
            )
        with st.popover(name, width="stretch", key="profile_popover"):
            with st.container(key="profile_menu"):
                profile_clicked = st.button(
                    "프로필 편집", icon=":material/person_edit:", width="stretch",
                )
                settings_clicked = st.button(
                    "학습 설정", icon=":material/settings:", width="stretch",
                )
                help_clicked = st.button(
                    "사용 안내", icon=":material/help_outline:", width="stretch",
                )
    if profile_clicked:
        edit_profile()
    elif settings_clicked:
        edit_study_defaults()
    elif help_clicked:
        show_study_help()
