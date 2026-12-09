import re
from sqlite3 import Error as DatabaseError

import streamlit as st
from openai import APIError
from ai_engine import grade_essay_answers
from database import resolve_wrong_note, toggle_star_question
from study_views import render_evidence


def render_wrong_notes(notes, starred_ids):
    with st.container(key="wrong_note_runner"):
        st.subheader("오답 복습")
        if not notes:
            st.success("복습할 오답이 없어요.")
            return
        st.caption(f"미해결 {len(notes)}문항")
        kind = st.segmented_control("문제 유형", ["전체", "객관식", "OX", "서술형"], default="전체", key="wrong_type") or "전체"
        types = {"객관식": "mcq", "OX": "ox", "서술형": "essay"}
        filtered = [q for q in notes if kind == "전체" or q["question_type"] == types[kind]]
        if not filtered:
            st.info("해당 유형의 오답이 없어요.")
            return
        index = min(st.session_state.get("wrong_index", 0), len(filtered)-1)
        note = filtered[index]
        nid = note["note_id"]
        qtype = note["question_type"]
        with st.container(key=f"wrong_question_{nid}"):
            header, mark = st.columns([4, 1])
            if note.get("was_unknown"):
                st.caption("모르겠음으로 저장한 문제")
            header.caption(f"복습 {index+1} / {len(filtered)}   누적 오답 {note['wrong_count']}회")
            starred = note["question_id"] in starred_ids
            with mark, st.container(horizontal=True, horizontal_alignment="right"), st.container(key=f"bookmark_{'on' if starred else 'off'}_wrong_{nid}", width="content"):
                if st.button("저장됨" if starred else "저장", icon=":material/bookmark:", key=f"wrong_star_{nid}"):
                    toggle_star_question(note["question_id"])
                    st.rerun()
            st.subheader(note["question"])
            with st.expander("이전 답안 확인"):
                if note.get("was_unknown"):
                    st.write("모르겠음으로 표시했어요.")
                elif qtype == "essay":
                    st.write(note.get("user_text_answer") or "작성된 답안이 없어요.")
                else:
                    previous = note["user_answer"]
                    st.write(note["options"][previous] if 0 <= previous < len(note["options"]) else "미응답")
            with st.form(f"wrong_answer_{nid}", border=False):
                if qtype == "essay":
                    answer = st.text_area("새 답안", placeholder="개념과 근거를 포함해 다시 작성해 보세요.", height=140,
                                          label_visibility="collapsed", key=f"retry_essay_{nid}")
                else:
                    answer = st.radio("정답 선택", range(len(note["options"])), index=None,
                                      format_func=lambda i: note["options"][i], label_visibility="collapsed", key=f"retry_{nid}")
                submitted = st.form_submit_button("답안 확인", type="primary")
            if submitted:
                if answer is None or isinstance(answer, str) and not answer.strip():
                    st.warning("답안을 입력해 주세요.")
                else:
                    try:
                        if qtype == "essay":
                            with st.spinner("답안을 확인하고 있어요…"):
                                grade = grade_essay_answers(note.get("context_text", ""), [{
                                    "id": note["question_id"], "question": note["question"],
                                    "source_page": note["source_page"], "model_answer": note.get("model_answer", ""),
                                    "explanation": note["explanation"], "user_text": answer,
                                }]).get(note["question_id"], {})
                            correct = grade.get("is_correct", False)
                            feedback = grade.get("feedback", "")
                        else:
                            correct, feedback = answer == note["answer_index"], note["explanation"]
                        if correct:
                            resolve_wrong_note(nid)
                            st.session_state.wrong_index = min(index, max(0, len(filtered)-2))
                            st.toast("정답이에요. 복습을 완료했어요.")
                            st.rerun()
                        st.session_state[f"wrong_feedback_{nid}"] = feedback
                    except (APIError, DatabaseError, ValueError):
                        st.error("답안을 확인하지 못했어요. 다시 시도해 주세요.")
            if st.session_state.get(f"wrong_feedback_{nid}"):
                st.warning("아직 보완할 부분이 있어요.")
                st.write(st.session_state[f"wrong_feedback_{nid}"])
                with st.expander("해설과 교재 근거"):
                    parts = re.split(r"--- \[(\d+)페이지\] ---\n", note.get("context_text", ""))
                    page_map = {int(parts[i]):parts[i+1] for i in range(1, len(parts), 2)}
                    render_evidence(note, page_map, documents={})
        with st.container(key="wrong_note_navigation", horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
            if st.button("이전 문제", disabled=index == 0, key="wrong_prev"):
                st.session_state.wrong_index=index-1
                st.rerun()
            st.html(f'<div class="review-page-count">{index+1} / {len(filtered)}</div>')
            if st.button("다음 문제", disabled=index == len(filtered)-1, key="wrong_next"):
                st.session_state.wrong_index=index+1
                st.rerun()
