import math
import re
from typing import Dict
import streamlit as st
from ai_engine import (
    generate_replacement_only,
    generate_study_material,
    grade_essay_answers,
    review_question_objectively,
)
from database import (
    delete_quiz_set,
    get_all_quiz_sets,
    get_wrong_notes,
    grade_and_record,
    init_db,
    load_quiz_set,
    resolve_wrong_note,
    save_study_material,
    update_question,
)
from pdf_handler import check_document_status, extract_pages, render_page_image

st.set_page_config(page_title="AI 학습 도우미", layout="wide")
init_db()

# 세션 상태 초기화
defaults = {
    "current_set_id": None,
    "current_title": "",
    "current_file_name": "",
    "file_bytes": None,
    "file_password": "",
    "page_text_map": {},
    "context_text": "",
    "summary": "",
    "generation_note": "",
    "questions": [],
    "grade_result": None,
    "review_feedbacks": {},
    "toast_msg": "",
    "max_q_slider": 5,
    "pct_mcq": 60,
    "pct_ox": 20,
    "pct_essay": 20,
}
for key, val in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = val

if st.session_state.toast_msg:
    st.toast(st.session_state.toast_msg, icon="✅")
    st.success(st.session_state.toast_msg)
    st.session_state.toast_msg = ""

TYPE_BADGE = {
    "mcq": "객관식",
    "ox": "OX 퀴즈",
    "essay": "서술형",
}


def _round5(val: float) -> int:
    return int(round(val / 5.0) * 5)


def on_pct_change(changed: str) -> None:
    """세 유형 비율 슬라이더 중 하나를 변경하면 합계 100%가 유지되도록 나머지 비율 자동 조정"""
    keys = ["mcq", "ox", "essay"]
    others = [k for k in keys if k != changed]
    new_val = int(st.session_state[f"pct_{changed}"])
    rem = 100 - new_val

    o1, o2 = others[0], others[1]
    v1 = int(st.session_state[f"pct_{o1}"])
    v2 = int(st.session_state[f"pct_{o2}"])

    if v1 + v2 == 0:
        new_v1 = _round5(rem / 2.0)
        new_v2 = rem - new_v1
    else:
        new_v1 = _round5(rem * (v1 / (v1 + v2)))
        new_v1 = max(0, min(rem, new_v1))
        new_v2 = rem - new_v1

    st.session_state[f"pct_{o1}"] = new_v1
    st.session_state[f"pct_{o2}"] = new_v2


def allocate_counts_from_pct(total: int, pcts: Dict[str, int]) -> Dict[str, int]:
    """최대 문항 수와 비율(%)을 바탕으로 정수 문항 수 배분 (최대 잔여법)"""
    raw = {k: total * (pct / 100.0) for k, pct in pcts.items()}
    counts = {k: int(math.floor(val)) for k, val in raw.items()}
    remainder = total - sum(counts.values())

    order = sorted(
        [k for k, pct in pcts.items() if pct > 0],
        key=lambda k: (raw[k] - counts[k], pcts[k]),
        reverse=True,
    )
    for i in range(remainder):
        counts[order[i % len(order)]] += 1
    return counts


def parse_context_to_map(context_text: str) -> dict:
    page_map = {}
    parts = re.split(r"--- \[(\d+)페이지\] ---\n", context_text)
    for i in range(1, len(parts), 2):
        p_num = int(parts[i])
        page_map[p_num] = parts[i + 1].strip()
    return page_map


def clear_question_widget_states(questions: list) -> None:
    for q in questions:
        qid = q["id"]
        st.session_state.pop(f"q_radio_{qid}", None)
        st.session_state.pop(f"q_essay_{qid}", None)


def apply_question_replacement(q_idx: int, qid: int, new_quiz) -> None:
    updated = update_question(qid, new_quiz)
    st.session_state.questions[q_idx] = updated
    st.session_state.pop(f"q_radio_{qid}", None)
    st.session_state.pop(f"q_essay_{qid}", None)
    st.session_state.grade_result = None


st.title("📚 AI 학습 도우미")

# --- 사이드바: 문서 업로드 및 출제 설정 ---
with st.sidebar:
    st.header("1. 새 학습 세트 생성")
    uploaded_file = st.file_uploader("강의자료 업로드 (PDF, HWPX)", type=["pdf", "hwpx"])

    if uploaded_file:
        file_bytes = uploaded_file.getvalue()
        if (
            st.session_state.file_bytes != file_bytes
            or st.session_state.current_file_name != uploaded_file.name
        ):
            st.session_state.file_bytes = file_bytes
            st.session_state.current_file_name = uploaded_file.name
            st.session_state.file_password = ""

        status = check_document_status(
            file_bytes, uploaded_file.name, st.session_state.file_password
        )
        unit = status.get("unit_label", "페이지")

        if status.get("error"):
            st.error(f"문서를 읽을 수 없습니다: {status['error']}")
        else:
            if status["needs_password"]:
                st.warning("🔒 암호로 보호된 PDF입니다. 비밀번호를 입력해주세요.")
                pwd_input = st.text_input("PDF 비밀번호", type="password", key="pdf_pwd_input")
                if pwd_input:
                    status = check_document_status(file_bytes, uploaded_file.name, pwd_input)
                    if not status["needs_password"]:
                        st.session_state.file_password = pwd_input
                        st.success("비밀번호 확인 완료!")
                    else:
                        st.error("비밀번호가 올바르지 않습니다.")

            if not status["needs_password"]:
                total_pages = status["page_count"]
                if status["file_type"] == "hwpx":
                    st.caption(f"HWPX 문서 · 총 {total_pages}파트 (약 1,500자 단위 분할)")
                else:
                    st.caption(f"PDF 문서 · 총 {total_pages}페이지")

                col1, col2 = st.columns(2)
                start_p = col1.number_input(
                    f"시작 {unit}", min_value=1, max_value=total_pages, value=1
                )
                end_p = col2.number_input(
                    f"끝 {unit}",
                    min_value=start_p,
                    max_value=total_pages,
                    value=min(5, total_pages),
                )

                max_q = st.slider(
                    "최대 생성 문항 수",
                    min_value=1,
                    max_value=20,
                    key="max_q_slider",
                )

                st.markdown("**유형별 출제 비율 (%)**")
                pct_mcq = st.slider(
                    "객관식 (%)",
                    min_value=0,
                    max_value=100,
                    step=5,
                    key="pct_mcq",
                    on_change=on_pct_change,
                    args=("mcq",),
                )
                pct_ox = st.slider(
                    "OX 퀴즈 (%)",
                    min_value=0,
                    max_value=100,
                    step=5,
                    key="pct_ox",
                    on_change=on_pct_change,
                    args=("ox",),
                )
                pct_essay = st.slider(
                    "서술형 (%)",
                    min_value=0,
                    max_value=100,
                    step=5,
                    key="pct_essay",
                    on_change=on_pct_change,
                    args=("essay",),
                )

                type_counts = allocate_counts_from_pct(
                    int(max_q),
                    {"mcq": int(pct_mcq), "ox": int(pct_ox), "essay": int(pct_essay)},
                )
                st.caption(
                    f"배분 결과: 객관식 {type_counts['mcq']}문항 · "
                    f"OX {type_counts['ox']}문항 · 서술형 {type_counts['essay']}문항"
                )

                difficulty = st.selectbox("난이도", ["기본", "응용", "심화"])

                if st.button("✨ 요약 및 문제 생성", type="primary", use_container_width=True):
                    with st.spinner("문서 분석 및 AI 문제 출제 중..."):
                        try:
                            pages = extract_pages(
                                file_bytes,
                                uploaded_file.name,
                                int(start_p),
                                int(end_p),
                                password=st.session_state.file_password,
                            )
                        except PermissionError as e:
                            st.error(str(e))
                            pages = []

                        if not pages:
                            st.error("선택한 범위에서 추출할 수 있는 텍스트가 없습니다.")
                        else:
                            context_text = "\n\n".join(
                                f"--- [{p.page_num}페이지] ---\n{p.text}" for p in pages
                            )
                            material = generate_study_material(pages, type_counts, difficulty)
                            unit_suffix = "파트" if status["file_type"] == "hwpx" else "p"
                            page_range_str = f"{start_p}~{end_p}{unit_suffix}"
                            set_id, saved_qs = save_study_material(
                                uploaded_file.name,
                                page_range_str,
                                difficulty,
                                context_text,
                                material,
                            )

                            clear_question_widget_states(st.session_state.questions)
                            st.session_state.current_set_id = set_id
                            st.session_state.current_title = (
                                f"{uploaded_file.name} ({page_range_str} · {difficulty})"
                            )
                            st.session_state.page_text_map = {p.page_num: p.text for p in pages}
                            st.session_state.context_text = context_text
                            st.session_state.summary = material.summary
                            st.session_state.generation_note = material.generation_note or ""
                            st.session_state.questions = saved_qs
                            st.session_state.grade_result = None
                            st.session_state.review_feedbacks = {}
                            st.session_state.toast_msg = (
                                f"총 {len(saved_qs)}문항 생성 및 자동 보관 완료!"
                            )
                            st.rerun()

if st.session_state.current_title:
    st.caption(f"현재 학습 중인 세트: **{st.session_state.current_title}**")

# --- 메인 탭 구성 ---
tab1, tab2, tab3, tab4 = st.tabs(
    ["📘 핵심 요약", "✍️ 문제 풀기", "📒 오답노트", "🗂️ 문제 보관함"]
)

# ================= TAB 1: 핵심 요약 =================
with tab1:
    if st.session_state.summary:
        st.markdown(st.session_state.summary)
    else:
        st.info("왼쪽 사이드바에서 PDF 또는 HWPX 파일을 업로드해 생성하거나, [🗂️ 문제 보관함]에서 이전 문제를 불러오세요.")

# ================= TAB 2: 문제 풀기 & 문제 재검토/교체 =================
with tab2:
    questions = st.session_state.questions
    if not questions:
        st.info("생성되거나 불러온 문제가 없습니다.")
    else:
        if st.session_state.generation_note:
            st.info(f"ℹ️ {st.session_state.generation_note}")

        user_answers = {}
        valid_pages = sorted(st.session_state.page_text_map.keys())
        is_current_hwpx = st.session_state.current_file_name.lower().endswith(".hwpx")
        loc_unit = "파트" if is_current_hwpx else "페이지"

        for idx, q in enumerate(questions):
            qid = q["id"]
            qtype = q.get("question_type", "mcq")
            badge = TYPE_BADGE.get(qtype, "객관식")

            st.subheader(f"Q{idx + 1}. [{badge}] {q['question']}")

            if qtype == "essay":
                essay_val = st.text_area(
                    "서술형 답안 작성",
                    placeholder="교재 핵심 개념과 근거를 포함해 서술하세요.",
                    key=f"q_essay_{qid}",
                    height=110,
                    label_visibility="collapsed",
                )
                if essay_val and essay_val.strip():
                    user_answers[qid] = essay_val.strip()
            elif qtype == "ox":
                ox_opts = q["options"] if len(q.get("options", [])) == 2 else ["O (맞다)", "X (틀리다)"]
                choice = st.radio(
                    "OX 선택",
                    options=[0, 1],
                    format_func=lambda i, opts=ox_opts: opts[i],
                    index=None,
                    key=f"q_radio_{qid}",
                    horizontal=True,
                    label_visibility="collapsed",
                )
                if choice is not None:
                    user_answers[qid] = choice
            else:
                choice = st.radio(
                    "정답 선택",
                    options=range(len(q["options"])),
                    format_func=lambda i, opts=q["options"]: f"{i + 1}. {opts[i]}",
                    index=None,
                    key=f"q_radio_{qid}",
                    label_visibility="collapsed",
                )
                if choice is not None:
                    user_answers[qid] = choice

            with st.expander("🔍 문제가 이상한가요? (AI 재검토 / 문제 교체)"):
                reason_preset = st.selectbox(
                    "이상 유형 선택",
                    [
                        "정답(또는 모범답안)이 모호함 / 복수 정답 의심",
                        "교재 내용과 다르거나 범위에서 벗어남",
                        "문제 지문이나 선택지 표현이 어색함",
                        "단순히 다른 문제로 바꾸고 싶음",
                    ],
                    key=f"reason_sel_{qid}",
                )
                custom_reason = st.text_input(
                    "상세 의견 (선택사항)",
                    placeholder="예: 교재 3페이지 설명과 반대되는 내용인 것 같아요.",
                    key=f"reason_txt_{qid}",
                )

                btn_col1, btn_col2 = st.columns(2)
                review_clicked = btn_col1.button(
                    "🤖 AI 정밀 재검토", key=f"btn_audit_{qid}", use_container_width=True
                )
                replace_clicked = btn_col2.button(
                    "🔄 즉시 다른 문제로 교체", key=f"btn_swap_{qid}", use_container_width=True
                )

                if review_clicked:
                    if not st.session_state.context_text:
                        st.error("원본 교재 텍스트 정보가 없어 재검토할 수 없습니다.")
                    else:
                        full_feedback = (
                            f"{reason_preset} - {custom_reason}" if custom_reason else reason_preset
                        )
                        other_qs = [
                            item["question"] for item in questions if item["id"] != qid
                        ]
                        with st.spinner("AI 이의심사 위원이 교재 원문과 대조 중입니다..."):
                            res = review_question_objectively(
                                context_text=st.session_state.context_text,
                                valid_pages=valid_pages,
                                current_question=q,
                                user_feedback=full_feedback,
                                other_questions=other_qs,
                            )

                        if res.is_flawed and res.replacement_quiz:
                            apply_question_replacement(idx, qid, res.replacement_quiz)
                            st.session_state.review_feedbacks[qid] = {
                                "status": "replaced",
                                "comment": f"이의가 받아들여져 새 문제로 교체했습니다.\n\n**심사 결과:** {res.audit_comment}",
                            }
                            st.rerun()
                        else:
                            st.session_state.review_feedbacks[qid] = {
                                "status": "valid",
                                "comment": res.audit_comment,
                            }

                if replace_clicked:
                    if not st.session_state.context_text:
                        st.error("원본 교재 텍스트 정보가 없어 교체할 수 없습니다.")
                    else:
                        other_qs = [
                            item["question"] for item in questions if item["id"] != qid
                        ]
                        with st.spinner("동일 유형의 새로운 문제를 출제하는 중입니다..."):
                            new_quiz = generate_replacement_only(
                                context_text=st.session_state.context_text,
                                valid_pages=valid_pages,
                                current_question=q,
                                other_questions=other_qs,
                            )
                        apply_question_replacement(idx, qid, new_quiz)
                        st.session_state.review_feedbacks[qid] = {
                            "status": "replaced",
                            "comment": "요청에 따라 새로운 문제로 즉시 교체했습니다.",
                        }
                        st.rerun()

                fb = st.session_state.review_feedbacks.get(qid)
                if fb:
                    if fb["status"] == "replaced":
                        st.success(fb["comment"])
                    elif fb["status"] == "valid":
                        st.info(f"**AI 심사 결과 (기존 문항 유지):** {fb['comment']}")
                        if st.button("그래도 다른 문제로 교체하기", key=f"btn_force_{qid}"):
                            other_qs = [
                                item["question"] for item in questions if item["id"] != qid
                            ]
                            with st.spinner("새로운 문제를 출제하는 중입니다..."):
                                new_quiz = generate_replacement_only(
                                    context_text=st.session_state.context_text,
                                    valid_pages=valid_pages,
                                    current_question=q,
                                    other_questions=other_qs,
                                )
                            apply_question_replacement(idx, qid, new_quiz)
                            st.session_state.review_feedbacks[qid] = {
                                "status": "replaced",
                                "comment": "사용자 선택에 따라 새 문제로 교체되었습니다.",
                            }
                            st.rerun()

            st.divider()

        if st.button("채점하기", type="primary"):
            if len(user_answers) < len(questions):
                st.warning("모든 문항의 답을 입력/선택한 뒤 채점해주세요.")
            else:
                essay_subs = [
                    {
                        "id": q["id"],
                        "question": q["question"],
                        "model_answer": q.get("model_answer", ""),
                        "explanation": q["explanation"],
                        "user_text": user_answers[q["id"]],
                    }
                    for q in questions
                    if q.get("question_type") == "essay"
                ]
                essay_grades = {}
                if essay_subs:
                    with st.spinner("AI가 서술형 답안을 채점 중입니다..."):
                        essay_grades = grade_essay_answers(
                            st.session_state.context_text, essay_subs
                        )

                st.session_state.grade_result = grade_and_record(
                    st.session_state.current_set_id, questions, user_answers, essay_grades
                )

        if st.session_state.grade_result:
            res = st.session_state.grade_result
            st.success(f"채점 결과: {res['total']}문제 중 {res['correct']}문제 정답! (보관함에 점수 반영됨)")

            for idx, d in enumerate(res["details"]):
                qtype = d.get("question_type", "mcq")
                status = "✅ 정답" if d["is_correct"] else "❌ 오답"

                if qtype == "essay":
                    st.markdown(
                        f"**Q{idx + 1}. [서술형] {status}** (AI 채점 점수: **{d.get('essay_score', 0)}점** / 70점 이상 정답 인정)"
                    )
                    st.write(f"**내 답안:** {d.get('user_text_answer', '')}")
                    st.write(f"**AI 첨삭 피드백:** {d.get('essay_feedback', '')}")
                    st.write(f"**모범 답안:** {d.get('model_answer', '')}")
                elif qtype == "ox":
                    u_str = "O" if d["user_answer"] == 0 else "X"
                    a_str = "O" if d["answer_index"] == 0 else "X"
                    st.markdown(f"**Q{idx + 1}. [OX] {status}** (내 선택: {u_str} / 정답: {a_str})")
                else:
                    st.markdown(
                        f"**Q{idx + 1}. [객관식] {status}** (내 선택: {d['user_answer'] + 1}번 / 정답: {d['answer_index'] + 1}번)"
                    )

                st.write(f"**해설 및 채점 기준:** {d['explanation']}")

                with st.expander(f"📄 교재 근거 확인 ({d['source_page']}{loc_unit})"):
                    if st.session_state.file_bytes:
                        img = render_page_image(
                            st.session_state.file_bytes,
                            st.session_state.current_file_name,
                            d["source_page"],
                            password=st.session_state.file_password,
                        )
                        if img:
                            st.image(img, width=500)
                    st.text(st.session_state.page_text_map.get(d["source_page"], "원문 텍스트 없음"))

# ================= TAB 3: 오답노트 =================
with tab3:
    notes = get_wrong_notes()
    if not notes:
        st.info("현재 복습할 오답이 없습니다.")
    else:
        st.caption(f"미해결 오답 {len(notes)}건")
        for note in notes:
            qtype = note.get("question_type", "mcq")
            badge = TYPE_BADGE.get(qtype, "객관식")

            with st.container(border=True):
                if qtype == "essay":
                    prev_ans_label = f"이전 작성 답안: {note['user_text_answer'][:40]}..." if note["user_text_answer"] else "이전 답안 기록"
                elif qtype == "ox":
                    prev_ans_label = f"이전 오답: {'O' if note['user_answer'] == 0 else 'X'}"
                else:
                    prev_ans_label = f"이전 오답: {note['user_answer'] + 1}번"

                st.caption(
                    f"[{badge}] 출처: {note['pdf_name']} ({note['source_page']}번 위치) | "
                    f"{prev_ans_label} | 누적 오답 {note['wrong_count']}회"
                )
                st.markdown(f"**{note['question']}**")

                if qtype == "essay":
                    retry_text = st.text_area(
                        "서술형 다시 풀기",
                        placeholder="핵심 키워드를 포함해 다시 작성해보세요.",
                        key=f"retry_essay_{note['note_id']}",
                        height=100,
                        label_visibility="collapsed",
                    )
                    if st.button("AI 재채점 확인", key=f"btn_retry_{note['note_id']}"):
                        if not retry_text or not retry_text.strip():
                            st.warning("답안을 작성한 뒤 확인해주세요.")
                        else:
                            with st.spinner("AI가 서술형 답안을 재채점 중입니다..."):
                                eg_map = grade_essay_answers(
                                    note.get("context_text", ""),
                                    [
                                        {
                                            "id": note["question_id"],
                                            "question": note["question"],
                                            "model_answer": note.get("model_answer", ""),
                                            "explanation": note["explanation"],
                                            "user_text": retry_text.strip(),
                                        }
                                    ],
                                )
                            eg = eg_map.get(note["question_id"], {"score": 0, "is_correct": False, "feedback": ""})
                            if eg["is_correct"]:
                                resolve_wrong_note(note["note_id"])
                                st.session_state.toast_msg = (
                                    f"정답 인정({eg['score']}점)! 오답노트에서 완료 처리되었습니다."
                                )
                                st.rerun()
                            else:
                                st.error(f"보완이 필요합니다 ({eg['score']}점 / 70점 이상 통과)")
                                st.write(f"**피드백:** {eg['feedback']}")
                                st.write(f"**모범 답안:** {note.get('model_answer', '')}")
                elif qtype == "ox":
                    ox_opts = note["options"] if len(note.get("options", [])) == 2 else ["O (맞다)", "X (틀리다)"]
                    retry_choice = st.radio(
                        "OX 다시 풀기",
                        options=[0, 1],
                        format_func=lambda i, opts=ox_opts: opts[i],
                        index=None,
                        key=f"retry_{note['note_id']}",
                        horizontal=True,
                        label_visibility="collapsed",
                    )
                    if st.button("정답 확인", key=f"btn_retry_{note['note_id']}"):
                        if retry_choice == note["answer_index"]:
                            resolve_wrong_note(note["note_id"])
                            st.session_state.toast_msg = "정답입니다! 오답노트에서 완료 처리되었습니다."
                            st.rerun()
                        else:
                            st.error("오답입니다. 해설을 다시 확인해보세요.")
                            st.write(note["explanation"])
                else:
                    retry_choice = st.radio(
                        "다시 풀기",
                        options=range(len(note["options"])),
                        format_func=lambda i, opts=note["options"]: f"{i + 1}. {opts[i]}",
                        index=None,
                        key=f"retry_{note['note_id']}",
                        label_visibility="collapsed",
                    )
                    if st.button("정답 확인", key=f"btn_retry_{note['note_id']}"):
                        if retry_choice == note["answer_index"]:
                            resolve_wrong_note(note["note_id"])
                            st.session_state.toast_msg = "정답입니다! 오답노트에서 완료 처리되었습니다."
                            st.rerun()
                        else:
                            st.error("오답입니다. 해설을 다시 확인해보세요.")
                            st.write(note["explanation"])

# ================= TAB 4: 문제 보관함 =================
with tab4:
    saved_sets = get_all_quiz_sets()
    if not saved_sets:
        st.info("아직 보관된 문제 세트가 없습니다. 문서를 업로드해 문제를 생성하면 자동으로 이곳에 보관됩니다.")
    else:
        solved_cnt = sum(1 for s in saved_sets if s["last_score"])
        m1, m2 = st.columns(2)
        m1.metric("전체 보관 세트", f"{len(saved_sets)}세트")
        m2.metric("풀이 완료 세트", f"{solved_cnt}세트")
        st.divider()

        for item in saved_sets:
            with st.container(border=True):
                top_col, act_col1, act_col2 = st.columns([5, 1.5, 1])
                score_badge = (
                    f"최근 점수: **{item['last_score']}**"
                    if item["last_score"]
                    else "상태: **미응시**"
                )
                top_col.markdown(
                    f"### 📄 {item['pdf_name']} (`{item['page_range']}` · {item['difficulty']})"
                )
                top_col.caption(
                    f"문항 수: {item['question_count']}문제 | {score_badge} | 생성일: {item['created_at']}"
                )

                if act_col1.button(
                    "📂 불러오기", key=f"load_set_{item['id']}", use_container_width=True
                ):
                    loaded = load_quiz_set(item["id"])
                    if loaded:
                        clear_question_widget_states(st.session_state.questions)
                        clear_question_widget_states(loaded["questions"])

                        st.session_state.current_set_id = loaded["id"]
                        st.session_state.current_file_name = loaded["pdf_name"]
                        st.session_state.file_bytes = None
                        st.session_state.current_title = (
                            f"{loaded['pdf_name']} ({loaded['page_range']} · {loaded.get('difficulty', '기본')})"
                        )
                        st.session_state.context_text = loaded.get("context_text", "")
                        st.session_state.page_text_map = parse_context_to_map(
                            loaded.get("context_text", "")
                        )
                        st.session_state.summary = loaded["summary"]
                        st.session_state.generation_note = ""
                        st.session_state.questions = loaded["questions"]
                        st.session_state.grade_result = None
                        st.session_state.review_feedbacks = {}
                        st.session_state.toast_msg = (
                            f"'{loaded['pdf_name']}' 세트를 불러왔습니다! [📘 핵심 요약] 또는 [✍️ 문제 풀기] 탭을 확인하세요."
                        )
                        st.rerun()

                if act_col2.button(
                    "🗑️ 삭제", key=f"del_set_{item['id']}", use_container_width=True
                ):
                    delete_quiz_set(item["id"])
                    if st.session_state.current_set_id == item["id"]:
                        clear_question_widget_states(st.session_state.questions)
                        st.session_state.current_set_id = None
                        st.session_state.current_title = ""
                        st.session_state.current_file_name = ""
                        st.session_state.summary = ""
                        st.session_state.generation_note = ""
                        st.session_state.questions = []
                        st.session_state.grade_result = None
                    st.rerun()

                with st.expander("핵심 요약 미리보기"):
                    st.markdown(item["summary"])