# Lucian UX/UI Prompt #097 | MIT License (c) 2026 Seokwoooo | https://lucianlabs.dev/uxui-prompt/#097
from html import escape

import streamlit as st
from pdf_handler import check_document_status
from study_documents import StudyDocument
from database import get_study_documents, save_study_documents


@st.dialog("PDF 보기", width="large")
def open_attachment(name, pages, documents):
    st.markdown(f"**{name}**")
    document = documents.get(name)
    if not document and st.session_state.get("current_set_id") is not None:
        with st.spinner("원본 파일을 불러오고 있어요…"):
            documents.update(get_study_documents(st.session_state.current_set_id))
            document = documents.get(name)
    if not document:
        st.info("이 학습방에는 원본 파일이 저장되지 않았어요. 원본을 한 번 연결해 주세요.")
        uploaded = st.file_uploader("원본 파일 연결", type=["pdf", "hwpx"], key=f"restore_document_{name}")
        if uploaded:
            if uploaded.name != name:
                st.error("같은 이름의 원본 파일을 선택해 주세요.")
                return
            password = st.text_input("PDF 비밀번호", type="password", key="restore_password")
            if st.button("원본 연결", type="primary"):
                status = check_document_status(uploaded.getvalue(), name, password=password)
                if status.get("error"):
                    st.error(status["error"])
                    return
                if status.get("needs_password"):
                    st.error("PDF 비밀번호를 확인해 주세요.")
                    return
                document = StudyDocument(name, uploaded.getvalue(), password,
                                         status["page_count"], status["unit_label"])
                save_study_documents(st.session_state.current_set_id, [document])
                st.session_state.attachment_documents[name] = document
                st.rerun()
        return
    st.download_button("원본 다운로드", document.content, file_name=name)
    if name.lower().endswith(".pdf"):
        content = document.content
        if document.password:
            import fitz
            with fitz.open(stream=content, filetype="pdf") as pdf:
                if not pdf.authenticate(document.password):
                    st.error("PDF 비밀번호를 확인해 주세요.")
                    return
                content = pdf.tobytes(encryption=fitz.PDF_ENCRYPT_NONE)
        st.pdf(content, height=600, key=f"pdf_viewer_{name}", alt=name)
    else:
        st.caption("HWPX 원본은 다운로드해서 열 수 있어요.")


def render_evidence(question, page_map, documents=None):
    import re
    if question["source_page"] not in page_map and question.get("context_text"):
        parts = re.split(r"--- \[(\d+)페이지\] ---\n", question["context_text"])
        page_map = {int(parts[i]):parts[i+1] for i in range(1, len(parts), 2)}
    text = page_map.get(question["source_page"], "")
    location = re.match(r"자료 출처: (.*?) / (\d+)(페이지|파트)", text)
    filename = location.group(1) if location else question.get("pdf_name", "강의자료")
    page = location.group(2) if location else str(question["source_page"])
    st.html(f'<div class="evidence-heading"><strong>{escape(filename)}</strong><span>원본 {escape(page)}페이지</span></div>')
    body = text.split("\n", 1)[1] if location else text
    terms = set(re.findall(r"[가-힣a-zA-Z0-9]{2,}",
                           question["question"] + " " + question.get("model_answer", "")))
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    ranked = sorted(enumerate(lines), key=lambda item: sum(t.lower() in item[1].lower() for t in terms), reverse=True)
    chosen = sorted({i for index, _ in ranked[:2] for i in range(max(0, index-1), min(len(lines), index+3))})
    st.markdown("**관련 원문**")
    st.info("\n\n".join(lines[i] for i in chosen) or "원문이 저장되지 않았어요.")
    st.markdown("**문제 해설과 비교하기**")
    st.write(question["explanation"])
    with st.expander("이 페이지 전체 본문"):
        st.text(body or "원문이 저장되지 않았어요.")
    available = documents or st.session_state.get("attachment_documents", {})
    if filename in available:
        # Avoid a nested dialog when evidence is already displayed in a dialog.
        document = available[filename]
        st.download_button("근거 PDF 다운로드", document.content, file_name=filename,
                           key=f"evidence_download_{question.get('id', question.get('question_id', 0))}")


def render_attachment(name, index, pages, documents, job_id=None):
    if st.button(name, icon=":material/description:", key=f"attachment_open_{index}",
                 type="secondary", help="첨부 자료 열기"):
        if job_id and name not in documents:
            from study_generation import get_generation_document
            with st.spinner("원본 파일을 불러오고 있어요…"):
                document = get_generation_document(job_id, name)
                if document:
                    documents[name] = document
        open_attachment(name, pages, documents)


def result_chart(correct, total):
    fraction = correct / total if total else 0
    return f"""<div class="u097-results" role="img" aria-label="{total}문항 중 {correct}문항 정답">
      <div class="u097-dn">
        <div class="u097-ring" style="--score:{fraction*100:.4f}%" aria-hidden="true"></div>
        <div class="u097-c"><small>정답률</small><b>{fraction:.0%}</b><span>{correct} / {total}문항</span></div>
      </div>
      <div class="result-counts"><span>정답 <b>{correct}</b></span><span>오답 <b>{total-correct}</b></span></div>
    </div>"""


def render_results(result, page_map):
    with st.container(key="quiz_results"):
        overview, detail = st.columns([1, 2], gap="large", vertical_alignment="top")
        with overview:
            st.subheader("학습 결과")
            st.html(result_chart(result["correct"], result["total"]))
            st.caption("오답을 확인한 뒤 다시 풀어 보세요.")
        with detail:
            selected = st.segmented_control("검토할 문제", ["전체", "오답", "정답"], default="전체", key="review_filter")
            items = [(i, q) for i, q in enumerate(result["details"])
                     if selected == "전체" or (q["is_correct"] == (selected == "정답"))]
            if not items:
                st.info("해당하는 문제가 없어요.")
                return
            index = min(st.session_state.review_index, len(items)-1)
            number, question = items[index]
            with st.container(key="review_question"):
                status = "모르겠음" if question.get("is_unknown") else "정답" if question["is_correct"] else "오답"
                st.caption(f"문항 {number + 1} / {result['total']}   {status}")
                st.subheader(question["question"])
                if question.get("question_type") == "essay":
                    st.markdown("**내 답안**")
                    st.write(question.get("user_text_answer", ""))
                    st.markdown("**모범 답안**")
                    st.write(question.get("model_answer", ""))
                    st.caption(f"채점 점수 {question.get('essay_score', 0)}점")
                    st.write(question.get("essay_feedback", ""))
                else:
                    option_rows = []
                    for option_index, option in enumerate(question["options"]):
                        labels = []
                        if option_index == question["answer_index"]:
                            labels.append("정답")
                        if option_index == question["user_answer"]:
                            labels.append("내 선택")
                        kind = "correct" if option_index == question["answer_index"] else "chosen" if labels else ""
                        label = escape(" / ".join(labels))
                        option_rows.append(f'<div class="review-option {kind}"><span>{escape(option)}</span><small>{label}</small></div>')
                    st.html('<div class="review-options">' + ''.join(option_rows) + '</div>')
                with st.container(key="review_explanation"):
                    st.markdown("**해설**")
                    st.write(question["explanation"])
                with st.expander("교재 근거 보기", icon=":material/menu_book:"):
                    render_evidence(question, page_map)
            left, middle, right = st.columns([1, 1, 1])
            if left.button("이전 해설", disabled=index == 0, width="stretch"):
                st.session_state.review_index = index - 1
                st.rerun()
            middle.html(f'<div class="review-page-count">{index + 1} / {len(items)}</div>')
            if right.button("다음 해설", disabled=index == len(items)-1, width="stretch"):
                st.session_state.review_index = index + 1
                st.rerun()
