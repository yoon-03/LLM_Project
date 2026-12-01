import math
from typing import Dict, List, Optional, TypedDict
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from schemas import (
    EssayBatchGradeResult,
    PageContent,
    QuizItem,
    StudyMaterial,
    WeakConceptsReport,
)

load_dotenv()


class GraphState(TypedDict):
    context_text: str
    valid_pages: List[int]
    type_counts: Dict[str, int]
    difficulty: str
    result: Optional[StudyMaterial]
    validation_feedback: str
    retry_count: int
    is_valid: bool


llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.35)
structured_llm = llm.with_structured_output(StudyMaterial)
swap_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.4).with_structured_output(QuizItem)
essay_grader_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.1).with_structured_output(
    EssayBatchGradeResult
)
concept_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.25).with_structured_output(
    WeakConceptsReport
)


def _normalize_quiz_item(quiz: QuizItem, valid_pages: List[int], fallback_page: int) -> QuizItem:
    if valid_pages and quiz.source_page not in valid_pages:
        quiz.source_page = fallback_page if fallback_page in valid_pages else valid_pages[0]

    if quiz.question_type == "ox":
        quiz.options = ["O (맞다)", "X (틀리다)"]
        if quiz.answer_index not in (0, 1):
            quiz.answer_index = 0
        quiz.model_answer = ""
    elif quiz.question_type == "essay":
        quiz.options = []
        quiz.answer_index = -1
        if not quiz.model_answer.strip():
            quiz.model_answer = quiz.explanation
    else:
        quiz.question_type = "mcq"
        if not (0 <= quiz.answer_index <= 3):
            quiz.answer_index = 0
        quiz.model_answer = ""

    return quiz


def _build_generation_prompt(
    context_text: str,
    valid_pages: List[int],
    type_counts: Dict[str, int],
    difficulty: str,
    feedback_note: str = "",
) -> str:
    total_requested = type_counts["mcq"] + type_counts["ox"] + type_counts["essay"]
    return f"""당신은 대학 전공 및 자격증 시험 출제 전문가입니다.
아래 제공된 [교재 본문]만을 근거로 핵심 내용을 요약하고 요청된 유형별 문항 수를 **정확히** 채워 출제하세요.

[필수 출제 수량 — 총 {total_requested}문제 (부족하거나 초과하지 말 것)]
- 객관식(question_type="mcq"): 정확히 {type_counts['mcq']}문제 (정확히 4개의 선택지, answer_index는 0~3)
- OX 퀴즈(question_type="ox"): 정확히 {type_counts['ox']}문제 (참/거짓을 판별할 수 있는 명확한 진술문, options=["O (맞다)", "X (틀리다)"], answer_index는 O=0, X=1)
- 서술형(question_type="essay"): 정확히 {type_counts['essay']}문제 (개념의 원리·비교·이유를 서술하는 문제, options=[], answer_index=-1, model_answer에 핵심 키워드가 담긴 모범 답안 작성, explanation에 채점 기준 명시)

[개념이 적을 때 다각도 확장 출제 원칙]
- 절대 요청된 문항 수({total_requested}문제)보다 적게 출제하지 마세요.
- 선택한 교재 본문의 독립 개념 수가 문항 수보다 적을 경우, 같은 문장을 반복하지 말고 **핵심 개념들을 서로 다른 관점(정의·작동 원리·사례 적용·비교 대조·예외 조건)으로 확장 출제**하세요.

[기본 규칙]
- 난이도: {difficulty}
- source_page는 반드시 본문에 표기된 실제 번호({valid_pages}) 중 하나여야 합니다.
- 본문에 없는 외부 지식을 끌어와 출제하지 마세요.
{feedback_note}
[교재 본문]
{context_text}
"""


def generate_node(state: GraphState) -> dict:
    feedback_note = ""
    if state.get("validation_feedback"):
        feedback_note = f"\n[이전 생성 오류 수정 지시]\n{state['validation_feedback']}\n"

    prompt = _build_generation_prompt(
        context_text=state["context_text"],
        valid_pages=state["valid_pages"],
        type_counts=state["type_counts"],
        difficulty=state["difficulty"],
        feedback_note=feedback_note,
    )
    material = structured_llm.invoke(prompt)
    return {
        "result": material,
        "retry_count": state["retry_count"] + 1,
    }


def validate_node(state: GraphState) -> dict:
    material = state.get("result")
    tc = state["type_counts"]
    total_requested = tc["mcq"] + tc["ox"] + tc["essay"]

    if not material or not material.quizzes:
        return {
            "is_valid": False,
            "validation_feedback": f"문항이 생성되지 않았습니다. 정확히 {total_requested}문제를 생성하세요.",
        }

    if len(material.quizzes) > total_requested and state["retry_count"] >= 2:
        material.quizzes = material.quizzes[:total_requested]

    if len(material.quizzes) != total_requested:
        return {
            "is_valid": False,
            "validation_feedback": (
                f"요청한 문항 수는 총 {total_requested}문제(객관식 {tc['mcq']}, OX {tc['ox']}, 서술형 {tc['essay']})이나 "
                f"{len(material.quizzes)}문제만 생성되었습니다. 핵심 개념을 정의·원리·적용·비교 등 서로 다른 관점으로 확장하여 "
                f"반드시 정확히 {total_requested}문제를 채우세요."
            ),
        }

    actual_counts = {"mcq": 0, "ox": 0, "essay": 0}
    valid_set = set(state["valid_pages"])
    fallback_p = state["valid_pages"][0] if state["valid_pages"] else 1

    for idx, q in enumerate(material.quizzes, start=1):
        qtype = q.question_type if q.question_type in actual_counts else "mcq"
        actual_counts[qtype] += 1

        if q.source_page not in valid_set:
            return {
                "is_valid": False,
                "validation_feedback": f"{idx}번 문항의 source_page({q.source_page})가 허용 범위({state['valid_pages']})를 벗어났습니다.",
            }
        if qtype == "mcq" and (len(q.options) != 4 or not (0 <= q.answer_index <= 3)):
            return {
                "is_valid": False,
                "validation_feedback": f"{idx}번 객관식 문항의 선택지가 4개가 아니거나 정답 인덱스가 잘못되었습니다.",
            }
        if qtype == "essay" and not q.model_answer.strip():
            return {
                "is_valid": False,
                "validation_feedback": f"{idx}번 서술형 문항의 모범 답안(model_answer)이 비어 있습니다.",
            }
        material.quizzes[idx - 1] = _normalize_quiz_item(q, state["valid_pages"], fallback_p)

    if actual_counts != tc:
        return {
            "is_valid": False,
            "validation_feedback": (
                f"유형별 문항 수가 일치하지 않습니다. 요청: 객관식 {tc['mcq']}·OX {tc['ox']}·서술형 {tc['essay']} / "
                f"생성됨: 객관식 {actual_counts['mcq']}·OX {actual_counts['ox']}·서술형 {actual_counts['essay']}. 정확히 맞춰주세요."
            ),
        }

    return {"is_valid": True, "validation_feedback": ""}


def route_after_validate(state: GraphState) -> str:
    if state["is_valid"] or state["retry_count"] >= 2:
        return END
    return "generate"


builder = StateGraph(GraphState)
builder.add_node("generate", generate_node)
builder.add_node("validate", validate_node)
builder.add_edge(START, "generate")
builder.add_edge("generate", "validate")
builder.add_conditional_edges("validate", route_after_validate)
study_graph = builder.compile()


def _split_pages_into_chunks(pages: List[PageContent], num_chunks: int) -> List[List[PageContent]]:
    n = len(pages)
    base, rem = divmod(n, num_chunks)
    chunks: List[List[PageContent]] = []
    idx = 0
    for i in range(num_chunks):
        size = base + (1 if i < rem else 0)
        chunks.append(pages[idx : idx + size])
        idx += size
    return chunks


def _distribute_type_counts(
    type_counts: Dict[str, int], weights: List[int]
) -> List[Dict[str, int]]:
    """청크별 페이지 비중(weights)에 맞춰 유형별 문항 수를 정확히 분배"""
    k = len(weights)
    total_w = sum(weights)
    per_chunk = [{"mcq": 0, "ox": 0, "essay": 0} for _ in range(k)]

    for qtype, total_q in type_counts.items():
        if total_q <= 0:
            continue
        raw = [total_q * (w / total_w) for w in weights]
        floors = [int(math.floor(x)) for x in raw]
        rem = total_q - sum(floors)
        order = sorted(range(k), key=lambda i: (raw[i] - floors[i], weights[i]), reverse=True)
        for r in range(rem):
            floors[order[r % k]] += 1
        for i in range(k):
            per_chunk[i][qtype] = floors[i]

    return per_chunk


def _generate_parallel_for_long_docs(
    pages: List[PageContent],
    type_counts: Dict[str, int],
    difficulty: str,
) -> StudyMaterial:
    """10페이지 초과 장문 문서를 청크로 분할해 .batch() 병렬 생성 후 병합"""
    total_requested = sum(type_counts.values())
    num_chunks = min(4, max(2, math.ceil(len(pages) / 9)), max(1, total_requested))
    chunks = _split_pages_into_chunks(pages, num_chunks)
    weights = [len(c) for c in chunks]
    chunk_type_counts = _distribute_type_counts(type_counts, weights)

    prompts = []
    for chunk_pages, c_counts in zip(chunks, chunk_type_counts):
        c_text = "\n\n".join(f"--- [{p.page_num}페이지] ---\n{p.text}" for p in chunk_pages)
        c_valid = [p.page_num for p in chunk_pages]
        prompts.append(_build_generation_prompt(c_text, c_valid, c_counts, difficulty))

    chunk_results: List[StudyMaterial] = structured_llm.batch(
        prompts, config={"max_concurrency": 4}
    )

    merged_summaries: List[str] = []
    merged_quizzes: List[QuizItem] = []

    for chunk_pages, c_counts, res in zip(chunks, chunk_type_counts, chunk_results):
        s_p, e_p = chunk_pages[0].page_num, chunk_pages[-1].page_num
        merged_summaries.append(f"#### 📄 {s_p}~{e_p}번 구간 핵심 요약\n{res.summary}")

        c_valid = [p.page_num for p in chunk_pages]
        fallback_p = c_valid[0]
        bucket: Dict[str, List[QuizItem]] = {"mcq": [], "ox": [], "essay": []}
        for q in res.quizzes:
            norm_q = _normalize_quiz_item(q, c_valid, fallback_p)
            bucket[norm_q.question_type].append(norm_q)

        for qtype in ("mcq", "ox", "essay"):
            merged_quizzes.extend(bucket[qtype][: c_counts[qtype]])

    # 혹시 청크별 생성 개수가 미세하게 부족할 경우 부족한 유형만 단일 패치 보충
    actual = {"mcq": 0, "ox": 0, "essay": 0}
    for q in merged_quizzes:
        actual[q.question_type] += 1

    deficit = {t: max(0, type_counts[t] - actual[t]) for t in ("mcq", "ox", "essay")}
    if sum(deficit.values()) > 0:
        full_text = "\n\n".join(f"--- [{p.page_num}페이지] ---\n{p.text}" for p in pages)
        all_valid = [p.page_num for p in pages]
        patch_state = study_graph.invoke(
            {
                "context_text": full_text,
                "valid_pages": all_valid,
                "type_counts": deficit,
                "difficulty": difficulty,
                "result": None,
                "validation_feedback": "",
                "retry_count": 0,
                "is_valid": False,
            }
        )
        if patch_state.get("result"):
            merged_quizzes.extend(patch_state["result"].quizzes)

    return StudyMaterial(
        summary="\n\n".join(merged_summaries),
        quizzes=merged_quizzes[:total_requested],
    )


def generate_study_material(
    pages: List[PageContent],
    type_counts: Dict[str, int],
    difficulty: str = "기본",
) -> StudyMaterial:
    if len(pages) > 10:
        return _generate_parallel_for_long_docs(pages, type_counts, difficulty)

    context_text = "\n\n".join(f"--- [{p.page_num}페이지] ---\n{p.text}" for p in pages)
    valid_pages = [p.page_num for p in pages]

    final_state = study_graph.invoke(
        {
            "context_text": context_text,
            "valid_pages": valid_pages,
            "type_counts": type_counts,
            "difficulty": difficulty,
            "result": None,
            "validation_feedback": "",
            "retry_count": 0,
            "is_valid": False,
        }
    )
    return final_state["result"]


def _type_generation_rule(qtype: str, page_constraint: str) -> str:
    if qtype == "ox":
        return f'- question_type은 반드시 "ox", options=["O (맞다)", "X (틀리다)"], answer_index는 0(O) 또는 1(X), source_page는 {page_constraint}'
    if qtype == "essay":
        return f'- question_type은 반드시 "essay", options=[], answer_index=-1, model_answer에 모범 답안 작성, source_page는 {page_constraint}'
    return f'- question_type은 반드시 "mcq", 4개 선택지(options), answer_index(0~3), source_page는 {page_constraint}'


def generate_replacement_only(
    context_text: str,
    valid_pages: List[int],
    current_question: dict,
    other_questions: List[str],
) -> QuizItem:
    qtype = current_question.get("question_type", "mcq")
    others_text = "\n".join(f"- {q}" for q in other_questions) if other_questions else "없음"
    page_constraint = (
        f"반드시 {valid_pages} 중 하나여야 합니다."
        if valid_pages
        else f"기존 번호({current_question['source_page']})를 사용하세요."
    )

    prompt = f"""아래 [교재 본문]을 근거로 기존 문항을 대체할 동일한 유형의 새로운 1문항을 출제하세요.

[제외할 기존 문항]
- {current_question['question']}

[세트 내 다른 문항 (중복 금지)]
{others_text}

[출제 규칙]
{_type_generation_rule(qtype, page_constraint)}
- 반드시 교재 본문에 명시된 내용만 근거로 출제하세요.

[교재 본문]
{context_text}
"""
    new_quiz = swap_llm.invoke(prompt)
    new_quiz.question_type = qtype
    return _normalize_quiz_item(new_quiz, valid_pages, current_question["source_page"])


def grade_essay_answers(context_text: str, submissions: List[dict]) -> Dict[int, dict]:
    if not submissions:
        return {}

    items_block = []
    for s in submissions:
        ref_ctx = s.get("context_text") or context_text
        items_block.append(
            f"[문항 ID: {s['id']}]\n"
            f"- 참고 교재 본문: {ref_ctx[:3000]}\n"
            f"- 문제: {s['question']}\n"
            f"- 모범 답안: {s.get('model_answer', '')}\n"
            f"- 채점 기준: {s['explanation']}\n"
            f"- 학생 작성 답안: {s['user_text']}"
        )

    prompt = f"""당신은 대학 전공 시험 채점 조교입니다.
각 문항에 포함된 [참고 교재 본문]과 [모범 답안/채점 기준]을 바탕으로 [학생 작성 답안]을 채점하세요.

[채점 원칙]
- 표현이 모범 답안과 완전히 똑같지 않더라도 핵심 개념과 논리가 정확하면 높은 점수를 부여하세요.
- 핵심 키워드가 빠졌거나 교재 내용과 틀린 서술이 있으면 감점하고, 무엇이 부족한지 구체적으로 피드백하세요.
- 70점 이상이면 `is_correct = True`, 70점 미만이면 `is_correct = False`로 판정하세요.

[채점 대상 목록]
{chr(10).join(items_block)}
"""
    batch_res = essay_grader_llm.invoke(prompt)
    return {
        item.question_id: {
            "score": max(0, min(100, item.score)),
            "is_correct": item.is_correct,
            "feedback": item.feedback,
        }
        for item in batch_res.results
    }


def extract_weak_concepts(
    target_questions: List[dict],
    existing_titles: Optional[List[str]] = None,
) -> WeakConceptsReport:
    existing_titles = existing_titles or []
    records = []
    for idx, q in enumerate(target_questions, start=1):
        tags = []
        if q.get("wrong_count", 0) > 0:
            tags.append(f"자주 틀림 ({q['wrong_count']}회 오답)")
        if q.get("is_starred"):
            tags.append("중요 표시 문제")
        tag_str = " / ".join(tags) if tags else "복습 대상"

        ctx_snippet = (q.get("context_text") or "")[:1200]
        records.append(
            f"--- [대상 {idx}] ({tag_str}) ---\n"
            f"- 출처: {q.get('pdf_name', '')} ({q.get('source_page', '')}p)\n"
            f"- 문제: {q['question']}\n"
            f"- 해설/모범답안: {q['explanation']} {q.get('model_answer', '')}\n"
            f"- 관련 교재 발췌:\n{ctx_snippet}"
        )

    exclude_note = ""
    if existing_titles:
        exclude_note = (
            "\n[이미 정리되어 있는 개념 목록 (중복 생성 제외)]\n"
            + "\n".join(f"- {t}" for t in existing_titles)
            + "\n위 목록과 동일한 핵심 개념은 다시 만들지 말고, 아직 정리되지 않은 새로운 부족/중요 개념만 추출하세요.\n"
        )

    prompt = f"""당신은 학생의 오답 기록과 중요 표시 문제를 분석해 핵심 개념 노트를 만들어주는 학습 튜터입니다.
아래 [분석 대상 문제 및 교재 발췌]를 읽고, 학생이 반드시 복습해야 할 **핵심 개념별 학습 카드**를 작성하세요.

[작성 원칙]
1. 비슷한 개념을 다루는 여러 문제는 하나의 개념 카드로 통합하고, 서로 다른 주제는 각각 별도의 개념 카드로 분리하세요.
2. 각 개념 카드는 문제 풀이가 아니라 **이론 개념 자체를 명확히 이해할 수 있도록** 체계적으로 서술하세요.
3. `source_type`은 근거에 따라 `'자주 틀린 개념'`, `'중요 표시 개념'`, `'자주 틀림 + 중요 표시'` 중 하나로 표기하세요.
4. `key_points`에는 시험에 출제되는 핵심 키워드와 원리를 2~4개의 간결한 문장으로 정리하세요.
5. `common_mistake`에는 학생이 왜 이 부분을 틀리거나 헷갈리기 쉬운지 짚어주세요.
{exclude_note}
[분석 대상 문제 및 교재 발췌]
{chr(10).join(records)}
"""
    return concept_llm.invoke(prompt)