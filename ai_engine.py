from typing import Dict, List, Optional, TypedDict
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from schemas import (
    EssayBatchGradeResult,
    PageContent,
    QuestionReviewResult,
    QuizItem,
    StudyMaterial,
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


llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.3)
structured_llm = llm.with_structured_output(StudyMaterial)
review_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.1).with_structured_output(
    QuestionReviewResult
)
swap_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.4).with_structured_output(QuizItem)
essay_grader_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.1).with_structured_output(
    EssayBatchGradeResult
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


def generate_node(state: GraphState) -> dict:
    tc = state["type_counts"]
    total_requested = tc["mcq"] + tc["ox"] + tc["essay"]
    feedback_note = ""
    if state.get("validation_feedback"):
        feedback_note = f"\n[이전 생성 오류 수정 지시]\n{state['validation_feedback']}\n"

    prompt = f"""당신은 대학 전공 및 자격증 시험 출제 전문가입니다.
아래 제공된 [교재 본문]만을 근거로 핵심 내용을 요약하고 요청된 유형별 문제를 출제하세요.

[문항 유형별 출제 목표 (최대 총 {total_requested}문제)]
- 객관식(question_type="mcq"): 최대 {tc['mcq']}문제 (정확히 4개의 선택지, answer_index는 0~3)
- OX 퀴즈(question_type="ox"): 최대 {tc['ox']}문제 (참/거짓을 판별할 수 있는 명확한 진술문, options=["O (맞다)", "X (틀리다)"], answer_index는 O=0, X=1)
- 서술형(question_type="essay"): 최대 {tc['essay']}문제 (개념의 원리·비교·이유를 서술하는 문제, options=[], answer_index=-1, model_answer에 핵심 키워드가 담긴 모범 답안 작성, explanation에 채점 기준 명시)

[중요 규칙]
- [억지 출제 금지] 선택한 교재 본문의 정보량이 부족할 경우, 문항 수를 채우기 위해 같은 개념을 말만 바꿔 중복 출제하지 마세요.
- 본문에서 명확하게 출제 가능한 독립적 개념만큼만 출제하고, 요청된 수보다 적게 출제한 경우 `generation_note`에 그 이유를 한 줄로 안내하세요.
- 난이도: {state['difficulty']}
- source_page는 반드시 본문에 표기된 실제 번호({state['valid_pages']}) 중 하나여야 합니다.
- 본문에 없는 외부 지식을 끌어와 출제하지 마세요.
{feedback_note}
[교재 본문]
{state['context_text']}
"""
    material = structured_llm.invoke(prompt)
    return {
        "result": material,
        "retry_count": state["retry_count"] + 1,
    }


def validate_node(state: GraphState) -> dict:
    material = state.get("result")
    if not material or not material.quizzes:
        return {"is_valid": False, "validation_feedback": "문항이 최소 1개 이상 생성되지 않았습니다."}

    tc = state["type_counts"]
    total_max = tc["mcq"] + tc["ox"] + tc["essay"]
    if len(material.quizzes) > total_max:
        material.quizzes = material.quizzes[:total_max]

    valid_set = set(state["valid_pages"])
    fallback_p = state["valid_pages"][0] if state["valid_pages"] else 1

    for idx, q in enumerate(material.quizzes, start=1):
        if q.source_page not in valid_set:
            return {
                "is_valid": False,
                "validation_feedback": f"{idx}번 문항의 source_page({q.source_page})가 허용 범위({state['valid_pages']})를 벗어났습니다.",
            }
        if q.question_type == "mcq" and (len(q.options) != 4 or not (0 <= q.answer_index <= 3)):
            return {
                "is_valid": False,
                "validation_feedback": f"{idx}번 객관식 문항의 선택지가 4개가 아니거나 정답 인덱스가 잘못되었습니다.",
            }
        if q.question_type == "essay" and not q.model_answer.strip():
            return {
                "is_valid": False,
                "validation_feedback": f"{idx}번 서술형 문항의 모범 답안(model_answer)이 비어 있습니다.",
            }
        material.quizzes[idx - 1] = _normalize_quiz_item(q, state["valid_pages"], fallback_p)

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


def generate_study_material(
    pages: List[PageContent],
    type_counts: Dict[str, int],
    difficulty: str = "기본",
) -> StudyMaterial:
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


def _format_question_for_prompt(q: dict) -> str:
    qtype = q.get("question_type", "mcq")
    if qtype == "ox":
        ans_str = "O (맞다)" if q["answer_index"] == 0 else "X (틀리다)"
        return f"- 유형: OX 퀴즈\n- 지문: {q['question']}\n- 지정 정답: {ans_str}\n- 해설: {q['explanation']}"
    if qtype == "essay":
        return f"- 유형: 서술형\n- 문제: {q['question']}\n- 모범 답안: {q.get('model_answer', '')}\n- 채점 기준/해설: {q['explanation']}"

    opts = "\n".join(f"  {i + 1}. {opt}" for i, opt in enumerate(q["options"]))
    return f"- 유형: 4지선다 객관식\n- 문제: {q['question']}\n- 선택지:\n{opts}\n- 지정 정답: {q['answer_index'] + 1}번\n- 해설: {q['explanation']}"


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


def review_question_objectively(
    context_text: str,
    valid_pages: List[int],
    current_question: dict,
    user_feedback: str,
    other_questions: List[str],
) -> QuestionReviewResult:
    qtype = current_question.get("question_type", "mcq")
    others_text = "\n".join(f"- {q}" for q in other_questions) if other_questions else "없음"
    page_constraint = (
        f"반드시 {valid_pages} 중 하나여야 합니다."
        if valid_pages
        else f"기존 번호({current_question['source_page']})를 사용하세요."
    )

    prompt = f"""당신은 공정하고 객관적인 시험 문항 이의심사 위원입니다.
학생의 이의 제기를 무조건 수용하지 말고, 오직 아래 [교재 본문]의 객관적 사실만을 기준으로 기존 문항에 실제 오류가 있는지 판정하세요.

[판정 기준]
1. 기각 (is_flawed = False):
   - 지정된 정답(또는 모범 답안)이 교재 본문과 정확히 일치하고 출제 결함이 없는 경우.
   - 학생이 단순히 헷갈리거나 난이도가 높아서 이의를 제기한 경우.
   - 정상 문항으로 판정되면 `replacement_quiz`는 반드시 `null`로 반환하세요.
2. 인용 (is_flawed = True):
   - 지정된 정답이나 모범 답안이 교재 본문 내용과 실제로 모순되거나 틀린 경우.
   - 객관식에서 명백한 복수 정답이 성립하거나, OX 진술이 참/거짓을 가릴 수 없을 만큼 모호한 경우.
   - 교재 본문에 없는 외부 지식을 묻는 경우.
   - 오류가 인정된 경우에만 동일한 유형의 `replacement_quiz` 1개를 생성하세요.

[학생 이의 제기 내용]
{user_feedback}

[심사 대상 문항]
{_format_question_for_prompt(current_question)}
- 근거 위치: {current_question['source_page']}

[세트 내 다른 문항 (대체 문항 출제 시 중복 금지)]
{others_text}

[대체 문항 규칙 (is_flawed=True일 때만 적용)]
{_type_generation_rule(qtype, page_constraint)}

[교재 본문]
{context_text}
"""
    res = review_llm.invoke(prompt)
    if res.is_flawed and res.replacement_quiz:
        res.replacement_quiz.question_type = qtype
        res.replacement_quiz = _normalize_quiz_item(
            res.replacement_quiz, valid_pages, current_question["source_page"]
        )
    else:
        res.is_flawed = False
        res.replacement_quiz = None
    return res


def grade_essay_answers(context_text: str, submissions: List[dict]) -> Dict[int, dict]:
    """서술형 문항 일괄 AI 채점"""
    if not submissions:
        return {}

    items_block = []
    for s in submissions:
        items_block.append(
            f"[문항 ID: {s['id']}]\n"
            f"- 문제: {s['question']}\n"
            f"- 모범 답안: {s.get('model_answer', '')}\n"
            f"- 채점 기준: {s['explanation']}\n"
            f"- 학생 작성 답안: {s['user_text']}"
        )

    prompt = f"""당신은 대학 전공 시험 채점 조교입니다.
아래 [교재 본문]과 [모범 답안/채점 기준]을 바탕으로 각 문항에 대한 [학생 작성 답안]을 채점하세요.

[채점 원칙]
- 표현이 모범 답안과 완전히 똑같지 않더라도 핵심 개념과 논리가 정확하면 높은 점수를 부여하세요.
- 핵심 키워드가 빠졌거나 교재 내용과 틀린 서술이 있으면 감점하고, 무엇이 부족한지 구체적으로 피드백하세요.
- 70점 이상이면 `is_correct = True`, 70점 미만이면 `is_correct = False`로 판정하세요.

[교재 본문]
{context_text}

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