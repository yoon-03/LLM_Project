import math
import re
from datetime import datetime
from typing import Dict, List
import streamlit as st
from ai_engine import (
    extract_weak_concepts,
    generate_replacement_only,
    generate_study_material,
    grade_essay_answers,
)
from database import (
    delete_quiz_set,
    delete_weak_concept,
    get_all_quiz_sets,
    get_all_weak_concepts,
    get_starred_question_ids,
    get_starred_questions,
    get_target_questions_for_concepts,
    get_wrong_notes,
    grade_and_record,
    init_db,
    load_quiz_set,
    resolve_wrong_note,
    save_study_material,
    save_weak_concepts,
    toggle_star_question,
    update_question,
)
from pdf_handler import check_document_status, extract_pages, render_page_image

st.set_page_config(page_title="AI 학습 도우미", layout="wide")
init_db()

defaults = {
    "current_set_id": None,
    "current_title": "",
    "current_file_name": "",
    "file_bytes": None,
    "file_password": "",
    "page_text_map": {},
    "context_text": "",
    "summary": "",
    "questions": [],
    "grade_result": None,
    "toast_msg": "",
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


def allocate_counts_from_pct(total: int, pcts: Dict[str, int]) -> Dict[str, int]:
    total_pct = sum(pcts.values())
    if total_pct <= 0:
        norm = {"mcq": 1.0, "ox": 0.0, "essay": 0.0}
    else:
        norm = {k: v / total_pct for k, v in pcts.items()}

    raw = {k: total * norm[k] for k in norm}
    counts = {k: int(math.floor(val)) for k, val in raw.items()}
    remainder = total - sum(counts.values())

    order = sorted(
        [k for k, r in norm.items() if r > 0],
        key=lambda k: (raw[k] - counts[k], norm[k]),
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


def build_export_markdown(title: str, questions: List[dict], include_answers: bool) -> str:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    mode_label = "정답 및 해설 포함" if include_answers else "실전 시험지 (문제 전용)"
    lines = [
        f"# {title} ({mode_label})",
        f"- 생성 일시: {now_str}",
        f"- 총 문항 수: {len(questions)}문항",
        "",
        "---",
        "",
    ]

    for idx, q in enumerate(questions, start=1):
        qtype = q.get("question_type", "mcq")
        badge = TYPE_BADGE.get(qtype, "객관식")
        src_info = (
            f" ({q.get('pdf_name', '')} · {q['source_page']}p)"
            if q.get("pdf_name")
            else f" ({q['source_page']}p)"
        )

        lines.append(f"### Q{idx}. [{badge}] {q['question']}{src_info}")
        lines.append("")

        if qtype == "mcq":
            for i, opt in enumerate(q.get("options", []), start=1):
                lines.append(f"{i}. {opt}")
            lines.append("")
        elif qtype == "ox":
            lines.append("- [ ] O (맞다)   /   - [ ] X (틀리다)")
            lines.append("")
        else:
            lines.append("> 답안 작성란: _______________________________________________________")
            lines.append("")

        if include_answers:
            if qtype == "mcq":
                ans_text = f"{q['answer_index'] + 1}번"
            elif qtype == "ox":
                ans_text = "O (맞다)" if q["answer_index"] == 0 else "X (틀리다)"
            else:
                ans_text = q.get("model_answer", "")

            lines.append(f"- **정답 / 모범 답안:** {ans_text}")
            lines.append(f"- **해설 및 채점 기준:** {q['explanation']}")
            lines.append("")

        lines.append("---")
        lines.append("")

    return "\n".join(lines)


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

                # st.form으로 묶어 슬라이더/페이지 조절 시 불필요한 전체 리렌더링 차단
                with st.form("quiz_config_form"):
                    col1, col2 = st.columns(2)
                    start_p = col1.number_input(
                        f"시작 {unit}", min_value=1, max_value=total_pages, value=1
                    )
                    end_p = col2.number_input(
                        f"끝 {unit}",
                        min_value=1,
                        max_value=total_pages,
                        value=min(5, total_pages),
                    )

                    max_q = st.slider("생성 문항 수", min_value=1, max_value=20, value=5)

                    st.markdown("**유형별 출제 비율 (%)** *(자동 비율 보정)*")
                    pct_mcq = st.slider("객관식 (%)", min_value=0, max_value=100, step=5, value=60)
                    pct_ox = st.slider("OX 퀴즈 (%)", min_value=0, max_value=100, step=5, value=20)
                    pct_essay = st.slider("서술형 (%)", min_value=0, max_value=100, step=5, value=20)

                    difficulty = st.selectbox("난이도", ["기본", "응용", "심화"])
                    submitted = st.form_submit_button(
                        "✨ 요약 및 문제 생성", type="primary", use_container_width=True
                    )

                if submitted:
                    if int(start_p) > int(end_p):
                        st.warning(f"시작 {unit}({start_p})가 끝 {unit}({end_p})보다 클 수 없습니다.")
                    else:
                        type_counts = allocate_counts_from_pct(
                            int(max_q),
                            {"mcq": int(pct_mcq), "ox": int(pct_ox), "essay": int(pct_essay)},
                        )
                        page_span = int(end_p) - int(start_p) + 1
                        spinner_msg = (
                            f"{page_span}{unit} 장문 병렬 분석 및 출제 중..."
                            if page_span > 10
                            else "문서 분석 및 AI 문제 출제 중..."
                        )
                        with st.spinner(spinner_msg):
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
                                st.session_state.questions = saved_qs
                                st.session_state.grade_result = None
                                st.session_state.toast_msg = (
                                    f"총 {len(saved_qs)}문항(객관식 {type_counts['mcq']}·OX {type_counts['ox']}·서술형 {type_counts['essay']}) 생성 완료!"
                                )
                                st.rerun()

if st.session_state.current_title:
    st.caption(f"현재 학습 중인 세트: **{st.session_state.current_title}**")

starred_ids = get_starred_question_ids()

# --- 메인 탭 구성 (5개 핵심 탭) ---
tab1, tab2, tab3, tab4, tab5 = st.tabs(
    [
        "📘 핵심 요약",
        "✍️ 문제 풀기",
        "📒 오답노트",
        "🗂️ 문제 보관함",
        "🧠 부족한 개념",
    ]
)

# ================= TAB 1: 핵심 요약 =================
with tab1:
    if st.session_state.summary:
        st.markdown(st.session_state.summary)
    else:
        st.info("왼쪽 사이드바에서 PDF 또는 HWPX 파일을 업로드해 생성하거나, [🗂️ 문제 보관함]에서 기존 학습 세트를 불러오세요.")

# ================= TAB 2: 문제 풀기 =================
with tab2:
    questions = st.session_state.questions
    if not questions:
        st.info("생성되거나 불러온 문제가 없습니다.")
    else:
        user_answers = {}
        valid_pages = sorted(st.session_state.page_text_map.keys())
        is_current_hwpx = st.session_state.current_file_name.lower().endswith(".hwpx")
        loc_unit = "파트" if is_current_hwpx else "페이지"

        for idx, q in enumerate(questions):
            qid = q["id"]
            qtype = q.get("question_type", "mcq")
            badge = TYPE_BADGE.get(qtype, "객관식")
            q_context = q.get("context_text") or st.session_state.context_text
            is_starred = qid in starred_ids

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
                ox_opts = (
                    q["options"] if len(q.get("options", [])) == 2 else ["O (맞다)", "X (틀리다)"]
                )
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

            # 문항 하단 컴팩트 액션 바: [⭐ 중요 표시] & [🔄 다른 문제로 교체]
            act1, act2, _ = st.columns([1.4, 1.6, 4])
            star_label = "🌟 중요 표시됨" if is_starred else "⭐ 중요 표시"
            if act1.button(star_label, key=f"star_solve_{qid}", use_container_width=True):
                now_starred = toggle_star_question(qid)
                st.toast(
                    "중요 문제집에 저장했습니다." if now_starred else "중요 표시를 해제했습니다.",
                    icon="⭐",
                )
                st.rerun()

            if act2.button("🔄 다른 문제로 교체", key=f"swap_{qid}", use_container_width=True):
                if not q_context:
                    st.error("원본 교재 텍스트 정보가 없어 교체할 수 없습니다.")
                else:
                    other_qs = [item["question"] for item in questions if item["id"] != qid]
                    q_valid_pages = (
                        sorted(parse_context_to_map(q_context).keys())
                        if not valid_pages
                        else valid_pages
                    )
                    with st.spinner("동일 유형의 새 문제를 출제 중입니다..."):
                        new_quiz = generate_replacement_only(
                            context_text=q_context,
                            valid_pages=q_valid_pages,
                            current_question=q,
                            other_questions=other_qs,
                        )
                    updated = update_question(qid, new_quiz)
                    st.session_state.questions[idx] = updated
                    st.session_state.pop(f"q_radio_{qid}", None)
                    st.session_state.pop(f"q_essay_{qid}", None)
                    st.session_state.grade_result = None
                    st.toast("새로운 문제로 교체되었습니다!", icon="🔄")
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
                        "context_text": q.get("context_text", ""),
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
            st.success(f"채점 결과: {res['total']}문제 중 {res['correct']}문제 정답!")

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

                q_page_map = (
                    parse_context_to_map(d["context_text"])
                    if d.get("context_text") and not st.session_state.page_text_map
                    else st.session_state.page_text_map
                )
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
                    st.text(q_page_map.get(d["source_page"], "원문 텍스트 없음"))

# ================= TAB 3: 오답노트 =================
with tab3:
    notes = get_wrong_notes()
    if not notes:
        st.info("현재 복습할 오답이 없습니다.")
    else:
        st.caption(f"미해결 오답 {len(notes)}건")
        for note in notes:
            qid = note["question_id"]
            qtype = note.get("question_type", "mcq")
            badge = TYPE_BADGE.get(qtype, "객관식")
            is_starred = qid in starred_ids

            with st.container(border=True):
                if qtype == "essay":
                    prev_ans_label = (
                        f"이전 작성 답안: {note['user_text_answer'][:40]}..."
                        if note["user_text_answer"]
                        else "이전 답안 기록"
                    )
                elif qtype == "ox":
                    prev_ans_label = f"이전 오답: {'O' if note['user_answer'] == 0 else 'X'}"
                else:
                    prev_ans_label = f"이전 오답: {note['user_answer'] + 1}번"

                top_c, star_c = st.columns([5.5, 1.3])
                top_c.caption(
                    f"[{badge}] 출처: {note['pdf_name']} ({note['source_page']}번 위치) | "
                    f"{prev_ans_label} | 누적 오답 {note['wrong_count']}회"
                )
                star_label = "🌟 중요 표시됨" if is_starred else "⭐ 중요 표시"
                if star_c.button(star_label, key=f"star_wrong_{note['note_id']}", use_container_width=True):
                    now_starred = toggle_star_question(qid)
                    st.toast(
                        "중요 문제집에 저장했습니다." if now_starred else "중요 표시를 해제했습니다.",
                        icon="⭐",
                    )
                    st.rerun()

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
                                            "id": qid,
                                            "question": note["question"],
                                            "model_answer": note.get("model_answer", ""),
                                            "explanation": note["explanation"],
                                            "context_text": note.get("context_text", ""),
                                            "user_text": retry_text.strip(),
                                        }
                                    ],
                                )
                            eg = eg_map.get(
                                qid,
                                {"score": 0, "is_correct": False, "feedback": ""},
                            )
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
                    ox_opts = (
                        note["options"]
                        if len(note.get("options", [])) == 2
                        else ["O (맞다)", "X (틀리다)"]
                    )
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

# ================= TAB 4: 문제 보관함 (학습 세트 + 중요 표시 문제집 통합) =================
with tab4:
    archive_view = st.radio(
        "보관함 보기 선택",
        ["📚 학습 세트 보관함", "⭐ 중요 표시한 문제집"],
        horizontal=True,
        label_visibility="collapsed",
    )
    st.divider()

    if archive_view == "📚 학습 세트 보관함":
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
                            st.session_state.questions = loaded["questions"]
                            st.session_state.grade_result = None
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
                            st.session_state.questions = []
                            st.session_state.grade_result = None
                        st.rerun()

                    with st.expander("핵심 요약 미리보기"):
                        st.markdown(item["summary"])

    else:
        starred_items = get_starred_questions()
        if not starred_items:
            st.info("중요 표시(⭐)한 문제가 없습니다. [✍️ 문제 풀기]나 [📒 오답노트]에서 다시 풀고 싶은 문제를 표시해보세요.")
        else:
            top_info, play_btn_col = st.columns([4.5, 1.8])
            top_info.markdown(f"### ⭐ 중요 표시한 문제 모음 ({len(starred_items)}문항)")

            if play_btn_col.button(
                "✍️ 중요 문제 모의고사 풀기",
                type="primary",
                use_container_width=True,
            ):
                clear_question_widget_states(st.session_state.questions)
                clear_question_widget_states(starred_items)

                st.session_state.current_set_id = None
                st.session_state.current_file_name = ""
                st.session_state.file_bytes = None
                st.session_state.current_title = f"⭐ 중요 표시 문제집 ({len(starred_items)}문항)"
                st.session_state.context_text = ""
                st.session_state.page_text_map = {}
                st.session_state.summary = (
                    f"### ⭐ 중요 표시 문제집 모음 학습\n"
                    f"중요 표시해 둔 **{len(starred_items)}문제**가 로드되었습니다. 상단 **[✍️ 문제 풀기]** 탭에서 바로 풀이 및 채점할 수 있습니다."
                )
                st.session_state.questions = starred_items
                st.session_state.grade_result = None
                st.session_state.toast_msg = (
                    f"중요 문제 {len(starred_items)}문항을 불러왔습니다! [✍️ 문제 풀기] 탭으로 이동하세요."
                )
                st.rerun()

            with st.container(border=True):
                exp1, exp2 = st.columns([3.5, 1.5])
                export_mode = exp1.radio(
                    "파일 내보내기 형식",
                    ["시험지용 (문제만 포함)", "해설지용 (정답·모범답안·해설 포함)"],
                    horizontal=True,
                )
                include_ans = export_mode.startswith("해설지용")
                export_md = build_export_markdown("AI 학습 도우미 - 중요 문제집", starred_items, include_ans)
                exp2.download_button(
                    label="📥 문제집 내보내기 (.md)",
                    data=export_md.encode("utf-8"),
                    file_name="AI학습도우미_중요문제집.md",
                    mime="text/markdown",
                    use_container_width=True,
                )

            for idx, item in enumerate(starred_items, start=1):
                qtype = item.get("question_type", "mcq")
                badge = TYPE_BADGE.get(qtype, "객관식")

                with st.container(border=True):
                    h_col, rm_col = st.columns([5.5, 1.1])
                    h_col.caption(
                        f"[{badge}] 출처: {item['pdf_name']} ({item['page_range']} · {item['source_page']}p)"
                    )
                    h_col.markdown(f"**{idx}. {item['question']}**")

                    if rm_col.button(
                        "⭐ 해제", key=f"unstar_{item['id']}", use_container_width=True
                    ):
                        toggle_star_question(item["id"])
                        st.toast("중요 표시를 해제했습니다.", icon="🗑️")
                        st.rerun()

                    if qtype == "mcq":
                        for i, opt in enumerate(item.get("options", []), start=1):
                            st.write(f"  {i}. {opt}")
                    elif qtype == "ox":
                        st.write("  O (맞다) / X (틀리다)")

                    with st.expander("정답 및 해설 확인"):
                        if qtype == "mcq":
                            st.write(f"**정답:** {item['answer_index'] + 1}번")
                        elif qtype == "ox":
                            st.write(f"**정답:** {'O (맞다)' if item['answer_index'] == 0 else 'X (틀리다)'}")
                        else:
                            st.write(f"**모범 답안:** {item.get('model_answer', '')}")
                        st.write(f"**해설:** {item['explanation']}")

# ================= TAB 5: 부족한 개념 알아보기 =================
with tab5:
    existing_concepts = get_all_weak_concepts()

    with st.container(border=True):
        st.markdown("#### 🔍 부족한 · 중요 개념 자동 정리")
        st.caption(
            "자주 틀린 문제(오답노트)와 중요 표시한 문제를 AI가 종합 분석하여 개념별로 정리합니다."
        )

        opt_col1, opt_col2, opt_col3 = st.columns([1.4, 1.6, 2])
        chk_wrong = opt_col1.checkbox("자주 틀린 문제 포함", value=True)
        chk_starred = opt_col2.checkbox("중요 표시 문제 포함", value=True)
        analyze_mode = opt_col3.radio(
            "정리 방식",
            ["새 개념만 추가 정리", "기존 목록 초기화 후 전체 재정리"],
            horizontal=True,
        )

        if st.button("🧠 부족한 개념 분석 및 카드 생성", type="primary", use_container_width=True):
            if not chk_wrong and not chk_starred:
                st.warning("최소 한 가지 분석 대상(오답 또는 중요 표시 문제)을 선택해주세요.")
            else:
                targets = get_target_questions_for_concepts(
                    include_wrong=chk_wrong, include_starred=chk_starred
                )
                if not targets:
                    st.warning("분석할 오답 기록이나 중요 표시 문제가 아직 없습니다.")
                else:
                    replace_all = analyze_mode.startswith("기존 목록 초기화")
                    existing_titles = (
                        [] if replace_all else [c["concept_title"] for c in existing_concepts]
                    )
                    with st.spinner("AI가 오답 패턴과 중요 문제를 분석해 개념별로 정리 중입니다..."):
                        report = extract_weak_concepts(targets, existing_titles=existing_titles)
                        added_cnt = save_weak_concepts(
                            report.concepts, replace_existing=replace_all
                        )

                    if added_cnt > 0:
                        st.session_state.toast_msg = (
                            f"총 {added_cnt}개의 부족·중요 개념 카드가 정리되었습니다!"
                        )
                    else:
                        st.session_state.toast_msg = "추가로 정리할 새로운 개념이 없습니다."
                    st.rerun()

    st.divider()

    if not existing_concepts:
        st.info(
            "아직 정리된 개념 카드가 없습니다. 상단의 **[🧠 부족한 개념 분석 및 카드 생성]** 버튼을 눌러 취약 개념을 모아보세요."
        )
    else:
        st.subheader(f"📌 정리된 부족 · 중요 개념 ({len(existing_concepts)}개)")

        for concept in existing_concepts:
            cid = concept["id"]
            with st.container(border=True):
                c_head, c_del = st.columns([5.2, 1.3])
                c_head.markdown(f"### 💡 {concept['concept_title']}")
                src_label = (
                    f" | 출처: {concept['related_sources']}"
                    if concept.get("related_sources")
                    else ""
                )
                c_head.caption(f"분류: **{concept['source_type']}**{src_label}")

                if c_del.button(
                    "✅ 숙지 완료 (지우기)",
                    key=f"del_concept_{cid}",
                    use_container_width=True,
                ):
                    delete_weak_concept(cid)
                    st.toast(f"'{concept['concept_title']}' 개념을 목록에서 지웠습니다.", icon="✅")
                    st.rerun()

                st.write(concept["summary_explanation"])

                if concept.get("key_points"):
                    st.markdown("**🎯 시험 핵심 포인트**")
                    for pt in concept["key_points"]:
                        st.markdown(f"- {pt}")

                if concept.get("common_mistake"):
                    st.info(f"**⚠️ 헷갈리기 쉬운 부분 / 오답 주의:** {concept['common_mistake']}")