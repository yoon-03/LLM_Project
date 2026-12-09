from typing import List, Literal
from pydantic import BaseModel, Field


class PageContent(BaseModel):
    page_num: int
    text: str


class QuizItem(BaseModel):
    question_type: Literal["mcq", "ox", "essay"] = Field(
        description="문항 유형: mcq(4지선다 객관식), ox(OX 퀴즈), essay(서술형)"
    )
    question: str = Field(description="문제 지문 (OX 퀴즈는 참/거짓을 판별할 수 있는 평서문으로 작성)")
    options: List[str] = Field(
        default_factory=list,
        description="mcq는 4개 선택지, ox는 ['O (맞다)', 'X (틀리다)'], essay는 빈 리스트 []",
    )
    answer_index: int = Field(
        description="mcq는 정답 인덱스(0~3), ox는 O가 정답이면 0 / X가 정답이면 1, essay는 -1"
    )
    model_answer: str = Field(
        default="",
        description="essay(서술형)인 경우 핵심 키워드가 포함된 모범 답안. mcq/ox는 빈 문자열",
    )
    explanation: str = Field(
        description="정답 근거 및 오답 이유 상세 해설 (essay인 경우 채점 기준 및 필수 포함 키워드 안내)"
    )
    source_page: int = Field(description="정답 근거가 포함된 교재의 실제 페이지(또는 파트) 번호")


class StudyMaterial(BaseModel):
    title: str = Field(default="", description="자료 전체의 중심 주제를 담은 간단한 한국어 학습 제목, 8~22자, 파일명과 확장자 제외")
    summary: str = Field(description="선택한 범위의 핵심 내용 요약 (마크다운 불릿 형식)")
    quizzes: List[QuizItem] = Field(description="요청된 개수를 정확히 충족하는 생성된 문항 리스트")


class EssayGradeItem(BaseModel):
    question_id: int = Field(description="채점 대상 문항 ID")
    score: int = Field(description="0~100 사이의 채점 점수")
    is_correct: bool = Field(description="70점 이상이면 True(정답 인정), 70점 미만이면 False(보완 필요)")
    feedback: str = Field(description="교재 내용 및 모범 답안 대비 잘 작성된 점과 부족한 핵심 키워드 피드백")


class EssayBatchGradeResult(BaseModel):
    results: List[EssayGradeItem]


class ConceptCard(BaseModel):
    concept_title: str = Field(description="핵심 개념의 명확한 제목")
    source_type: str = Field(
        description="개념 추출 근거 구분: '자주 틀린 개념', '중요 표시 개념', 또는 '자주 틀림 + 중요 표시'"
    )
    summary_explanation: str = Field(
        description="교재 원문과 문제 해설을 종합하여 이해하기 쉽게 정리한 핵심 개념 설명 (3~5문장)"
    )
    key_points: List[str] = Field(
        description="시험 대비를 위해 반드시 기억해야 할 핵심 포인트 2~4개"
    )
    common_mistake: str = Field(
        description="오답 분석을 바탕으로 헷갈리기 쉬운 함정이나 주의할 점"
    )
    related_sources: str = Field(
        description="관련 교재 파일명 및 페이지 정보 (예: 운영체제_3장.pdf 12p, 15p)"
    )


class WeakConceptsReport(BaseModel):
    concepts: List[ConceptCard] = Field(
        description="중복 없이 개념 단위로 묶어 정리한 취약/중요 개념 카드 리스트"
    )
