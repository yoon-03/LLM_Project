import math
import re
from sqlite3 import Error as DatabaseError
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Dict, List
import streamlit as st
from study_loading import skeleton_html
from study_delete import delete_confirmation
from study_generation import create_generation, get_generation, ensure_generation

st.set_page_config(page_title="Study Loop", layout="wide", initial_sidebar_state="auto")
st.html(Path(__file__).with_name("study_workspace.css"))
st.html(Path(__file__).with_name("study_loading.css"))

from openai import APIError, RateLimitError
from ai_engine import (
    answer_study_question,
    generate_study_material,
    grade_essay_answers,
)
from database import (
    get_starred_question_ids,
    get_study_chat,
    get_study_documents,
    get_room_document_metadata,
    get_room_summary,
    get_recent_rooms,
    get_room_id,
    delete_study_room,
    save_question_progress,
    clear_question_progress,
    get_wrong_notes,
    grade_and_record,
    record_unknown_question,
    init_db,
    load_quiz_set,
    save_study_material,
    save_study_chat_turn,
    toggle_star_question,
)
from pdf_handler import check_document_status
from study_documents import StudyDocument, prepare_study_pages
from schemas import PageContent
from study_profile import render_profile
from study_views import render_attachment, render_results
from study_motion import show_flowing_reply, thinking_dots
from study_wrong_notes import render_wrong_notes
from study_archive import render_archive
from study_concepts import render_concepts
from study_quotes import render_summary, request_quote
from study_room import pages_for_document, practice_material

init_db()
page_view = st.container()

defaults = {
    "current_set_id": None,
    "current_title": "",
    "current_file_name": "",
    "current_attachments": [],
    "attachment_documents": {},
    "review_index": 0,
    "new_quiz_open": False,
    "wrong_index": 0,
    "quiz_notice": "",
    "pending_quote": "",
    "requested_tab": None,
    "generation_document": None,
    "file_bytes": None,
    "file_password": "",
    "page_text_map": {},
    "context_text": "",
    "summary": "",
    "questions": [],
    "grade_result": None,
    "quiz_index": 0,
    "quiz_direction": "next",
    "quiz_answers": {},
    "toast_msg": "",
    "upload_revision": 0,
    "queued_generation": None,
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
    st.session_state.quiz_index = 0
    st.session_state.quiz_direction = "next"
    st.session_state.quiz_answers = {}
    st.session_state.quiz_notice = ""
    for q in questions:
        qid = q["id"]
        st.session_state.pop(f"q_radio_{qid}", None)
        st.session_state.pop(f"q_essay_{qid}", None)


def move_to_quiz_question(index: int) -> None:
    previous = st.session_state.quiz_index
    st.session_state.quiz_direction = "previous" if index < previous else "next"
    st.session_state.quiz_index = index


def advance_quiz_question(next_index: int) -> None:
    question = st.session_state.questions[st.session_state.quiz_index]
    qid = question["id"]
    if question.get("question_type") == "essay":
        value = st.session_state.get(f"q_essay_{qid}", "").strip()
        if value:
            st.session_state.quiz_answers[qid] = value
    if qid not in st.session_state.quiz_answers:
        st.session_state.quiz_notice = "답안을 선택하거나 ‘모르겠음’을 눌러 주세요."
        return
    st.session_state.quiz_notice = ""
    move_to_quiz_question(next_index)


def skip_quiz_question(question_id: int, next_index: int) -> None:
    try:
        record_unknown_question(question_id)
    except DatabaseError:
        st.session_state.quiz_notice = "오답노트에 저장하지 못했어요. 다시 눌러 주세요."
        return
    st.session_state.quiz_answers[question_id] = None
    if f"q_radio_{question_id}" in st.session_state:
        st.session_state[f"q_radio_{question_id}"] = None
    if f"q_essay_{question_id}" in st.session_state:
        st.session_state[f"q_essay_{question_id}"] = ""
    st.session_state.quiz_notice = ""
    move_to_quiz_question(next_index)


def keep_quiz_answer(question_id: int, widget_key: str) -> None:
    value = st.session_state[widget_key]
    answers = st.session_state.quiz_answers
    if isinstance(value, str):
        value = value.strip()
    if value is None or value == "":
        answers.pop(question_id, None)
        clear_question_progress(question_id)
    else:
        save_question_progress(question_id, value)
        answers[question_id] = value
        st.session_state.quiz_notice = ""


def quiz_progress(index: int, total: int, answered: int, unknown: int = 0) -> str:
    return f"""
        <div class="u042-quiz-progress">
          <div class="u042-quiz-status">
            <strong>문항 <span>{index + 1}</span> / {total}</strong>
            <small>답변 {answered - unknown}개 / 모르겠음 {unknown}개</small>
          </div>
          <div class="u042-quiz-track" role="progressbar" aria-label="답변한 문항"
               aria-valuemin="0" aria-valuemax="{total}" aria-valuenow="{answered}">
            <span style="--answered:{answered / total:.4f}"></span>
          </div>
        </div>
    """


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
            f" ({q.get('pdf_name', '')} | {q['source_page']}p)"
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


def open_study_set(set_id: int) -> None:
    loaded = load_quiz_set(set_id)
    if loaded:
        st.query_params.pop("generation", None)
        st.query_params["room"] = str(set_id)
        clear_question_widget_states(st.session_state.questions)
        clear_question_widget_states(loaded["questions"])

        st.session_state.upload_revision += 1
        st.session_state.file_password = ""
        st.session_state.current_set_id = loaded["id"]
        st.session_state.current_file_name = loaded["pdf_name"]
        st.session_state.file_bytes = None
        st.session_state.current_title = (
            f"{loaded['pdf_name']} ({loaded['page_range']} | {loaded.get('difficulty', '기본')})"
        )
        st.session_state.context_text = loaded.get("context_text", "")
        st.session_state.page_text_map = parse_context_to_map(
            loaded.get("context_text", "")
        )
        st.session_state.current_attachments = list(dict.fromkeys(
            page.splitlines()[0].removeprefix("자료 출처: ").rsplit(" / ", 1)[0]
            for page in st.session_state.page_text_map.values()
            if loaded["page_range"].startswith("자료 ") and page.startswith("자료 출처: ")
        )) or [loaded["pdf_name"]]
        st.session_state.attachment_documents = {}
        document_names = [item["name"] for item in get_room_document_metadata(set_id)]
        if document_names:
            st.session_state.current_attachments = document_names
        st.session_state.review_index = 0
        st.session_state.new_quiz_open = False
        st.session_state.pending_quote = ""
        st.session_state.summary = get_room_summary(set_id) or loaded["summary"]
        st.session_state.questions = loaded["questions"]
        st.session_state.grade_result = None
        st.session_state.toast_msg = ""
        st.rerun(scope="app")


def start_saved_practice(items: list[dict]) -> None:
    material, page_map, context = practice_material(items, st.session_state.summary)
    set_id, saved = save_study_material(
        st.session_state.current_file_name, "중요 문제", "기본", context, material,
        documents=st.session_state.attachment_documents.values(),
        room_id=st.session_state.current_set_id)
    st.session_state.pending_round_id = set_id
    st.session_state.new_quiz_open = False
    st.rerun()


def request_document_generation(name):
    st.session_state.generation_document = name
    st.session_state.new_quiz_open = True
    st.session_state.requested_tab = "문제 풀기"
    st.rerun()


def start_new_study() -> None:
    st.query_params.pop("generation", None)
    st.query_params.pop("room", None)
    clear_question_widget_states(st.session_state.questions)
    upload_revision = st.session_state.upload_revision + 1
    st.session_state.update(defaults)
    st.session_state.upload_revision = upload_revision


if st.session_state.get("completed_generation_set_id"):
    completed_set_id = st.session_state.pop("completed_generation_set_id")
    st.session_state.requested_tab = "질문하기"
    open_study_set(completed_set_id)

if st.session_state.get("pending_round_id"):
    round_id = st.session_state.pop("pending_round_id")
    st.session_state.requested_tab = "문제 풀기"
    open_study_set(round_id)

if not st.session_state.current_title and st.query_params.get("room", "").isdigit():
    open_study_set(int(st.query_params["room"]))


@st.dialog("채팅 삭제", dismissible=False)
def confirm_delete_chat(set_id: int, title: str) -> None:
    attempt_key = f"delete_attempt_{set_id}"
    error_key = f"delete_error_{set_id}"
    with st.container(key="delete_modal"):
        action = delete_confirmation(set_id, title, st.session_state.get(attempt_key, 0))
    if st.session_state.get(error_key):
        st.error("채팅을 삭제하지 못했어요. 다시 시도해 주세요.")
    if action == "cancel":
        st.rerun()
    if action == "delete":
        try:
            current = st.session_state.current_set_id
            deleting_current = current is not None and get_room_id(current) == get_room_id(set_id)
            delete_study_room(set_id)
        except DatabaseError:
            st.session_state[error_key] = True
            st.session_state[attempt_key] = st.session_state.get(attempt_key, 0) + 1
            st.rerun(scope="fragment")
        st.session_state.pop(error_key, None)
        if deleting_current:
            start_new_study()
        st.rerun()


with st.sidebar:
    with st.container(key="sidebar_toolbar"):
        render_profile()
        st.button(
            "새 채팅", icon=":material/edit_square:", key="new_chat",
            width="stretch", on_click=start_new_study,
        )
    st.caption("최근")
    recent_sets = get_recent_rooms()
    for study_set in recent_sets:
        set_id = study_set["id"]
        active = set_id == st.session_state.current_set_id
        title = study_set["pdf_name"]
        if title.lower().endswith((".pdf", ".hwpx")):
            title = title.rsplit(".", 1)[0]
        title = re.sub(r"([\\`*_{}\[\]<>])", r"\\\1", title.replace("\n", " ").replace("\r", " "))
        with st.container(key=f"history_{'active' if active else 'idle'}_{set_id}"):
            with st.container(horizontal=True, gap=None, vertical_alignment="center"):
                with st.container(width="stretch"):
                    if st.button(title, key=f"recent_{set_id}", width="stretch"):
                        open_study_set(set_id)
                with st.container(key=f"chat_delete_{set_id}", width="content"):
                    if st.button("", icon=":material/delete:", key=f"delete_chat_{set_id}",
                                 help="채팅 삭제"):
                        confirm_delete_chat(set_id, study_set["pdf_name"])
    if not recent_sets:
        st.caption("학습방이 생기면 여기에 표시됩니다.")


def dismiss_new_quiz():
    st.session_state.new_quiz_open = False
    st.session_state.generation_document = None


@st.dialog("새 문제 생성", width="small", on_dismiss=dismiss_new_quiz)
def new_quiz_dialog():
    current = st.session_state.current_title.rsplit("|", 1)[-1].strip(" )")
    levels = ["입문", "기본", "응용", "심화", "고급"]
    current = current if current in levels else "기본"
    document_name = st.session_state.generation_document
    if document_name:
        st.caption(document_name)
    with st.form("new_quiz_settings", border=False):
        level = st.radio("난이도", ["더 쉽게", "비슷하게", "더 어렵게"], index=1, horizontal=True, key="new_quiz_level")
        count = st.slider("생성할 문항 수", 5, 20, key="new_quiz_count")
        submitted = st.form_submit_button("문제 생성", type="primary", width="stretch", key="submit_new_quiz")
    if submitted:
        shift = {"비슷하게": 0, "더 어렵게": 1, "더 쉽게": -1}[level]
        difficulty = levels[max(0, min(len(levels)-1, levels.index(current) + shift))]
        counts = allocate_counts_from_pct(count, {
            kind: sum(q.get("question_type", "mcq") == kind for q in st.session_state.questions)
            for kind in ("mcq", "ox", "essay")})
        try:
            with st.spinner("새 문제를 준비하고 있어요…"):
                pages = (pages_for_document(st.session_state.current_set_id, document_name)
                         if document_name else [PageContent(page_num=n, text=text)
                                               for n, text in st.session_state.page_text_map.items()])
                if not pages:
                    contexts = dict.fromkeys(q.get("context_text", "") for q in st.session_state.questions)
                    for context in contexts:
                        for number, text in parse_context_to_map(context).items():
                            pages.append(PageContent(page_num=len(pages) + 1,
                                                     text=f"원본 위치 {number}페이지\n{text}"))
                generation_context = "\n\n".join(f"--- [{p.page_num}페이지] ---\n{p.text}" for p in pages)
                material = generate_study_material(pages, counts, difficulty)
                set_id, saved = save_study_material(
                    st.session_state.current_file_name, "전체", difficulty,
                    generation_context, material,
                    documents=st.session_state.attachment_documents.values(),
                    room_id=st.session_state.current_set_id)
        except (APIError, DatabaseError, ValueError):
            st.error("새 문제를 준비하지 못했어요. 다시 시도해 주세요.")
        else:
            st.session_state.new_quiz_open = False
            st.session_state.generation_document = None
            st.session_state.pending_round_id = set_id
            st.rerun()


is_new_study = not st.session_state.current_title


def show_study_request(file_names: list[str], documents=None, job_id=None) -> None:
    with st.container(key="study_request"), st.chat_message("user"):
        st.markdown("**학습 시작**")
        for index, name in enumerate(sorted(file_names)):
            render_attachment(name, index, st.session_state.page_text_map,
                              documents if documents is not None else st.session_state.attachment_documents,
                              job_id=job_id)



STUDY_TABS = ["핵심 요약", "질문하기", "문제 풀기", "오답노트", "문제 보관함", "부족한 개념"]


def show_room_header(title: str, details: str) -> None:
    with st.container(key="study_room_header"):
        st.title(title)
        st.caption(details)


def generation_stage_html(title: str, detail: str) -> str:
    return f"""
        <div class="generation-stage u453">
          <details open>
            <summary class="u453-h">
              <span class="u453-ic" aria-hidden="true"></span>
              <span class="u453-a" role="status" aria-live="polite">{escape(title)}</span>
              <span class="u453-cv" aria-hidden="true"></span>
            </summary>
            <p class="u453-ls">{escape(detail)}</p>
          </details>
          {skeleton_html()}
        </div>
    """


@st.fragment(run_every="3s")
def show_generation_progress(job_id):
    job = get_generation(job_id, metadata_only=True)
    if job is None:
        st.error("생성 요청을 찾지 못했어요. 새 채팅에서 다시 시작해 주세요.")
        return
    if job["status"] == "complete":
        st.session_state.completed_generation_set_id = job["set_id"]
        st.rerun(scope="app")
    if job["status"] == "failed":
        st.error(job["error"])
        st.caption("첨부 자료는 저장되어 있어요. 다시 생성하면 같은 자료로 재시도합니다.")
        if st.button("다시 생성"):
            from study_generation import retry_generation
            retry_generation(job_id)
            st.rerun(scope="app")
    else:
        stage = {
            "queued": ("학습을 준비하고 있어요", "첨부 자료를 안전하게 저장했어요."),
            "reading": ("첨부 자료를 읽고 있어요", "파일에서 본문을 추출하고 있어요."),
            "generating": ("핵심을 정리하고 문제를 만들고 있어요", "자료 분량에 따라 시간이 걸릴 수 있어요. 새로고침해도 작업은 계속됩니다."),
            "saving": ("학습 세트를 저장하고 있어요", "요약과 문제를 저장하고 있어요."),
        }.get(job["status"], ("학습 준비 중", "잠시 기다려 주세요."))
        st.html(generation_stage_html(*stage))


def queue_study_generation(documents, form_key):
    first = documents[0]
    start, end = st.session_state.get(f"study_range_{form_key}", (1, first.page_count))
    count = int(st.session_state[f"study_count_{form_key}"])
    ratios = {kind:int(st.session_state[f"study_{kind}_{form_key}"])
              for kind in ("mcq", "ox", "essay")}
    combined = len(documents) > 1
    st.session_state.queued_generation = dict(
        documents=documents, start=1 if combined else start,
        end=first.page_count if combined else end,
        counts=allocate_counts_from_pct(count, ratios),
        difficulty=st.session_state[f"study_level_{form_key}"] or "기본",
        page_range=(f"자료 {len(documents)}개 전체" if combined else
                    f"{start}~{end}{'파트' if first.unit == '파트' else 'p'}"),
        fallback_title=(f"{first.name} 외 {len(documents)-1}개" if combined else first.name),
    )


def show_generation_layout(request, job_id=None, documents=None):
    with st.container(key="study_composer"):
        pass
    show_room_header("새 학습 준비 중", request["page_range"] + " | " + request["difficulty"])
    _, pending_chat, *_ = st.tabs(STUDY_TABS, default="질문하기")
    with pending_chat, st.container(key="study_transcript"):
        show_study_request([item["name"] for item in request["documents"]],
                           documents=documents or {}, job_id=job_id)
        with st.container(key="study_reply"), st.chat_message("assistant"):
            with st.container(key="generation_thread"):
                if job_id:
                    show_generation_progress(job_id)
                else:
                    st.html(generation_stage_html("첨부 자료를 저장하고 있어요", "학습을 시작할 준비를 하고 있어요."))


with page_view.container(key=("generation_page" if st.query_params.get("generation") or
                              st.session_state.queued_generation else
                              "upload_page" if is_new_study else "room_page")):
    pending_job_id = st.query_params.get("generation")
    queued = st.session_state.queued_generation
    if queued and not pending_job_id:
        request = {**queued, "documents":[{"name":d.name} for d in queued["documents"]]}
        show_generation_layout(request, documents={d.name:d for d in queued["documents"]})
        try:
            job_id = create_generation(**queued)
        except (DatabaseError, ValueError):
            st.error("학습을 시작하지 못했어요. 다시 시도해 주세요.")
            st.button("다시 시도", key="retry_queued_generation")
            st.stop()
        st.session_state.queued_generation = None
        st.query_params.pop("room", None)
        st.query_params["generation"] = job_id
        st.rerun(scope="app")
    if pending_job_id:
        ensure_generation(pending_job_id)
        pending_job = get_generation(pending_job_id, metadata_only=True)
        if pending_job:
            show_generation_layout(pending_job["request"], job_id=pending_job_id)
        else:
            st.error("생성 요청을 찾지 못했어요. 새 채팅에서 다시 시작해 주세요.")
        st.stop()


    with st.container(key="study_composer"):
        if is_new_study:
            wave_letters = "".join(
                f'<span class="u205-letter" style="--letter:{index}">{letter}</span>'
                for index, letter in enumerate("공부할까요?")
            )
            composer_heading = st.empty()
            intro_html = f"""
                <div class="study-intro">
                  <h1 aria-label="어떤 자료로 공부할까요?">
                    <span class="u237-ln" aria-hidden="true"><span class="u237-in" style="--line:0">어떤 자료로</span></span>
                    <span class="u237-ln" aria-hidden="true"><span class="u237-in" style="--line:1"><span class="u205-wave">{wave_letters}</span></span></span>
                  </h1>
                  <p>강의자료를 올리면 핵심 요약과 연습 문제를 만들 수 있어요.</p>
                </div>
            """
            with st.container(key="study_source"):
                with st.container(key="study_upload"):
                    upload_header = st.empty()
                    uploaded_files = st.file_uploader(
                        "강의자료 업로드", type=["pdf", "hwpx"], label_visibility="collapsed",
                        accept_multiple_files=True,
                        key=f"study_upload_{st.session_state.upload_revision}",
                        help="PDF 또는 HWPX 파일을 여러 개 선택할 수 있어요. 파일당 최대 200MB입니다.",
                    )
                    if uploaded_files:
                        composer_heading.html('<h1 class="study-prep-title">학습 준비</h1>')
                        upload_header.html(f"""
                            <div class="upload-filled u075-hd" role="status">
                              <span class="u075-ring" aria-hidden="true"></span>
                              <span class="u075-ht">
                                <strong>첨부 자료</strong>
                                <small>{len(uploaded_files)}개 업로드 완료</small>
                              </span>
                            </div>
                        """)
                    else:
                        composer_heading.html(intro_html)
                        upload_header.html("""
                            <div class="u432-idle" aria-hidden="true">
                              <span class="u432-ar"></span>
                              <strong>파일을 여기로 끌어다 놓으세요</strong>
                              <small>PDF 또는 HWPX / 여러 개 선택 가능 / 파일당 최대 200MB</small>
                            </div>
                        """)


            if uploaded_files:
                with st.container(key="study_options"):
                    st.html('<h2 class="study-options-title">학습 설정</h2>')
                    documents = []
                    for uploaded_file in uploaded_files:
                        file_bytes = uploaded_file.getvalue()
                        password = ""
                        status = check_document_status(file_bytes, uploaded_file.name)
                        if status.get("needs_password"):
                            password = st.text_input(
                                f"{uploaded_file.name} 비밀번호", type="password",
                                key=f"pdf_pwd_{uploaded_file.file_id}",
                            )
                            if password:
                                status = check_document_status(file_bytes, uploaded_file.name, password)
                            if status.get("needs_password"):
                                st.warning(
                                    f"{uploaded_file.name}의 올바른 비밀번호를 입력하면 계속할 수 있어요."
                                )
                                continue
                        if status.get("error") or not status["page_count"]:
                            reason = status.get("error", "내용이 없는 문서입니다.")
                            st.error(f"{uploaded_file.name}을 읽을 수 없어요. {reason}")
                            continue
                        documents.append(StudyDocument(
                            uploaded_file.name, file_bytes, password,
                            status["page_count"], status["unit_label"],
                        ))

                    if len(documents) != len(uploaded_files):
                        st.caption("첨부 자료를 모두 읽을 수 있어야 출제를 시작할 수 있어요.")
                        st.stop()

                    combined = len(documents) > 1
                    first = documents[0]
                    study_name = f"{first.name} 외 {len(documents) - 1}개" if combined else first.name
                    if combined:
                        st.caption(f"첨부한 {len(documents)}개 자료의 전체 내용을 사용해요.")
                    else:
                        st.caption(f"전체 {first.page_count}{first.unit}")

                    with st.container(key="quiz_setup"):
                        form_key = "_".join(file.file_id for file in uploaded_files)
                        with st.form(f"quiz_config_{form_key}", border=False, enter_to_submit=False):
                            start_p, end_p = 1, first.page_count
                            if not combined and first.page_count > 1:
                                with st.container(key="quiz_range"):
                                    start_p, end_p = st.slider(
                                        "학습 범위", 1, first.page_count, (1, min(5, first.page_count)),
                                        format=f"%d{first.unit}",
                                        key=f"study_range_{form_key}",
                                    )
                            count_col, level_col = st.columns([1, 3])
                            with count_col:
                                max_q = st.number_input(
                                    "문항 수", 1, 20, st.session_state.get("default_question_count", 5),
                                    step=1, width=112,
                                    key=f"study_count_{form_key}",
                                )
                            with level_col:
                                difficulty = st.segmented_control(
                                    "난이도", ["기본", "응용", "심화"],
                                    default=st.session_state.get("default_difficulty", "기본"),
                                    width="stretch",
                                    key=f"study_level_{form_key}",
                                ) or st.session_state.get("default_difficulty", "기본")

                            with st.expander("문제 유형 비율", icon=":material/tune:"):
                                with st.container(key="quiz_type_inputs"):
                                    pct_mcq = st.slider("객관식", 0, 100, 60, step=5, format="%d%%", key=f"study_mcq_{form_key}")
                                    pct_ox = st.slider("OX", 0, 100, 20, step=5, format="%d%%", key=f"study_ox_{form_key}")
                                    pct_essay = st.slider("서술형", 0, 100, 20, step=5, format="%d%%", key=f"study_essay_{form_key}")
                                st.caption("설정한 비중에 맞춰 전체 문항을 나눠요.")

                            with st.container(horizontal=True, horizontal_alignment="right"):
                                submitted = st.form_submit_button(
                                    "요약 및 문제 생성", type="primary", width="content",
                                    icon=":material/arrow_forward:",
                                    on_click=queue_study_generation, args=(documents, form_key),
                                )

    if is_new_study:
        st.stop()

    details = st.session_state.current_title.removeprefix(st.session_state.current_file_name).strip()
    show_room_header(st.session_state.current_file_name, details.strip("()"))

    @st.fragment
    def render_room_tabs():
        if st.session_state.requested_tab:
            st.session_state.room_tabs = st.session_state.requested_tab
            st.session_state.requested_tab = None
        tab1, chat_tab, tab2, tab3, tab4, tab5 = st.tabs(STUDY_TABS, key="room_tabs", on_change="rerun")
        starred_ids = get_starred_question_ids() if tab2.open or tab3.open else set()

        # ================= TAB 1: 핵심 요약 =================
        with tab1:
            if tab1.open:
                with st.container(key="summary_document"):
                    quoted_text = render_summary(st.session_state.summary or "표시할 핵심 요약이 없습니다.", st.session_state.current_set_id)
                    if quoted_text:
                        request_quote(quoted_text)

        with chat_tab:
            if chat_tab.open:
                with st.container(key="study_transcript"):
                    show_study_request(st.session_state.current_attachments or [st.session_state.current_file_name])
                    with st.container(key="study_reply"):
                        with st.chat_message("assistant"):
                            count = len(st.session_state.questions)
                            st.markdown(f"자료 정리와 연습 문제 {count}개 생성이 완료됐어요.")
                            st.caption("핵심 요약에서 정리한 내용을 읽거나, 여기서 자료에 대해 질문해 보세요.")

                    set_id = st.session_state.current_set_id
                    history = get_study_chat(set_id) if set_id is not None else []
                    for index, (prompt, reply) in enumerate(history):
                        with st.container(key=f"chat_user_{index}"), st.chat_message("user"):
                            st.markdown(prompt)
                        with st.chat_message("assistant"):
                            st.markdown(reply)

                    if set_id is not None:
                        pending_turn = st.empty()
                        quote_box = st.empty()
                        if st.session_state.pending_quote:
                            with quote_box.container(key="chat_quote"):
                                quote_text, cancel_quote = st.columns([8, 1])
                                quote_text.html('<blockquote class="chat-selected-quote">'+escape(st.session_state.pending_quote)+'</blockquote>')
                                if cancel_quote.button("취소", key="cancel_quote", type="tertiary"):
                                    st.session_state.pending_quote = ""
                                    st.rerun()
                        with st.container(key="study_chat_composer"):
                            question = st.chat_input(
                                "자료에 대해 질문해 보세요", key=f"study_chat_{set_id}", max_chars=1800,
                            )
                        if question and question.strip():
                            question = question.strip()
                            if st.session_state.pending_quote:
                                quoted = st.session_state.pending_quote.replace("\n", "\n> ")
                                question = f"> {quoted}\n\n{question}"
                            st.session_state.pending_quote = ""
                            quote_box.empty()
                            with pending_turn.container():
                                with st.container(key="chat_user_new"), st.chat_message("user"):
                                    st.markdown(question)
                                with st.container(key="study_followup_pending"), st.chat_message("assistant"):
                                    followup = st.empty()
                                    followup.html(thinking_dots())
                                    try:
                                        reply = answer_study_question(
                                            question, history, st.session_state.page_text_map, st.session_state.summary,
                                        )
                                        save_study_chat_turn(set_id, question, reply)
                                    except RateLimitError:
                                        followup.error("API 잔액이나 사용 한도를 확인한 뒤 다시 질문해 주세요.")
                                    except (APIError, DatabaseError, ValueError):
                                        followup.error("답변을 완료하지 못했어요. 잠시 후 다시 질문해 주세요.")
                                    else:
                                        with followup.container():
                                            show_flowing_reply(reply, key=f"flow_reply_{set_id}_{len(history)}")

        # ================= TAB 2: 문제 풀기 =================
        with tab2:
            if tab2.open:
                questions = st.session_state.questions
                if not questions:
                    st.info("생성되거나 불러온 문제가 없습니다.")
                else:
                    user_answers = st.session_state.quiz_answers

                    if st.session_state.grade_result is None:
                        idx = min(st.session_state.quiz_index, len(questions) - 1)
                        q = questions[idx]
                        qid = q["id"]
                        qtype = q.get("question_type", "mcq")
                        is_starred = qid in starred_ids
                        unanswered = [i for i, item in enumerate(questions) if item["id"] not in user_answers]

                        with st.container(key="quiz_runner"):
                            st.html(quiz_progress(idx, len(questions), len(questions) - len(unanswered),
                                                  sum(item["id"] in user_answers and user_answers[item["id"]] is None for item in questions)))
                            direction = st.session_state.quiz_direction
                            with st.container(key=f"quiz_step_{direction}_{qid}"):
                                st.caption(TYPE_BADGE.get(qtype, "객관식"))
                                st.subheader(q["question"])

                                if qtype == "essay":
                                    widget_key = f"q_essay_{qid}"
                                    typed_answer = st.text_area(
                                        "서술형 답안 작성", value=user_answers.get(qid) or "",
                                        placeholder="핵심 개념과 근거를 포함해 답을 적어보세요.",
                                        key=widget_key, height=135, label_visibility="collapsed",
                                        on_change=keep_quiz_answer, args=(qid, widget_key),
                                    )
                                    if typed_answer and typed_answer.strip():
                                        user_answers[qid] = typed_answer.strip()
                                else:
                                    options = q["options"]
                                    if qtype == "ox" and len(options) != 2:
                                        options = ["O (맞다)", "X (틀리다)"]
                                    widget_key = f"q_radio_{qid}"
                                    with st.container(key=f"quiz_choices_{qid}"):
                                        st.radio(
                                            "정답 선택", options=range(len(options)), index=user_answers.get(qid),
                                            format_func=lambda i: options[i] if qtype == "ox" else f"{chr(65 + i)}. {options[i]}",
                                            key=widget_key, label_visibility="collapsed",
                                            on_change=keep_quiz_answer, args=(qid, widget_key),
                                        )

                                with st.container(key="quiz_actions", horizontal=True, gap="small"):
                                    hint_key = f"hint_open_{qid}"
                                    if st.button("힌트 닫기" if st.session_state.get(hint_key) else "힌트",
                                                 icon=":material/lightbulb:", key=f"hint_button_{qid}", type="tertiary"):
                                        st.session_state[hint_key] = not st.session_state.get(hint_key, False)
                                        st.rerun()
                                    with st.container(key=f"bookmark_{'on' if is_starred else 'off'}_{qid}"):
                                        if st.button(
                                            "중요 표시됨" if is_starred else "중요 표시",
                                            icon=":material/bookmark:" if is_starred else ":material/bookmark_border:",
                                            key=f"star_solve_{qid}", type="tertiary",
                                        ):
                                            now_starred = toggle_star_question(qid)
                                            st.toast("중요 문제집에 저장했어요." if now_starred else "중요 표시를 해제했어요.")
                                            st.rerun()
                            if st.session_state.get(f"hint_open_{qid}"):
                                with st.container(key="quiz_inline_hint", border=True):
                                    st.markdown("**풀이 힌트**")
                                    guidance = {
                                        "mcq": "선택지의 표현보다 개념의 정의와 실제 역할을 기준으로 비교해 보세요. 서로 다른 기능을 설명하는 선택지를 먼저 제외해 보세요.",
                                        "ox": "문장 전체가 맞는지 확인하세요. 조건을 생략했거나 항상, 반드시처럼 범위를 넓힌 표현이 있는지 살펴보세요.",
                                        "essay": "핵심 개념을 먼저 정의하고, 작동 원리나 이유를 설명한 뒤 자료 속 예시로 근거를 덧붙여 보세요.",
                                    }
                                    st.write(guidance.get(qtype, guidance["mcq"]))
                                    st.caption(f"자료 위치 {q['source_page']}에서 관련 개념을 확인할 수 있어요.")

                            unanswered = [i for i, item in enumerate(questions) if item["id"] not in user_answers]
                            back, forward = st.columns(2)
                            back.button(
                                "이전", icon=":material/arrow_back:", disabled=idx == 0,
                                key=f"quiz_previous_{qid}",
                                on_click=move_to_quiz_question, args=(max(0, idx - 1),), width="content",
                            )
                            with forward, st.container(horizontal=True, horizontal_alignment="right"):
                                st.button("모르겠음", key=f"unknown_{qid}",
                                          on_click=skip_quiz_question, args=(qid, min(idx + 1, len(questions)-1)),
                                          help="오답노트에 저장하고 다음 문제로 넘어가요.")
                                if idx < len(questions) - 1:
                                    st.button(
                                        "다음", icon=":material/arrow_forward:", type="primary",
                                        key=f"quiz_next_{qid}",
                                        on_click=advance_quiz_question, args=(idx + 1,),
                                    )
                                elif st.button("채점하기", icon=":material/check:", type="primary", key=f"quiz_grade_{qid}"):
                                    if unanswered:
                                        st.session_state.quiz_notice = "모든 문제에 답하거나 ‘모르겠음’을 표시해 주세요."
                                    else:
                                        essay_subs = [
                                            {
                                                "id": item["id"],
                                                "question": item["question"],
                                                "source_page": item.get("source_page"),
                                                "model_answer": item.get("model_answer", ""),
                                                "explanation": item["explanation"],
                                                "context_text": item.get("context_text", ""),
                                                "user_text": user_answers[item["id"]],
                                            }
                                            for item in questions if item.get("question_type") == "essay" and user_answers.get(item["id"]) is not None
                                        ]
                                        try:
                                            essay_grades = {}
                                            if essay_subs:
                                                with st.spinner("서술형 답안을 AI로 채점하고 있어요..."):
                                                    essay_grades = grade_essay_answers(st.session_state.context_text, essay_subs)
                                            st.session_state.grade_result = grade_and_record(
                                                st.session_state.current_set_id, questions, user_answers, essay_grades,
                                            )
                                        except RateLimitError:
                                            st.error("API 잔액이나 사용 한도를 확인한 뒤 다시 채점해 주세요.")
                                        except (APIError, DatabaseError, ValueError):
                                            st.error("채점을 완료하지 못했어요. 잠시 후 다시 시도해 주세요.")
                                        else:
                                            st.rerun()
                            if st.session_state.quiz_notice:
                                st.error(st.session_state.quiz_notice)
                            if qid in user_answers and user_answers[qid] is None:
                                st.caption("모르겠음으로 표시했어요. 오답노트에서 다시 풀 수 있어요.")
                            if idx == len(questions) - 1 and unanswered:
                                st.caption(f"아직 답하지 않은 문항이 {len(unanswered)}개 있어요.")

                    if st.session_state.grade_result:
                        res = st.session_state.grade_result
                        render_results(res, st.session_state.page_text_map)
                        with st.container(key="new_quiz_action", horizontal=True, horizontal_alignment="right"):
                            if st.button("새 문제 생성", icon=":material/refresh:", type="primary"):
                                st.session_state.generation_document = None
                                st.session_state.new_quiz_open = True

        # ================= TAB 3: 오답노트 =================
        with tab3:
            if tab3.open:
                render_wrong_notes(get_wrong_notes(st.session_state.current_set_id), starred_ids)

        # ================= TAB 4: 문제 보관함 (학습 세트 + 중요 표시 문제집 통합) =================
        with tab4:
            if tab4.open:
                render_archive(start_saved_practice, request_document_generation)

        # ================= TAB 5: 부족한 개념 알아보기 =================
        with tab5:
            if tab5.open:
                render_concepts()

        if st.session_state.get("new_quiz_open"):
            new_quiz_dialog()

    render_room_tabs()
