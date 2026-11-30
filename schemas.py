from typing import List, Literal, Optional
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
    summary: str = Field(description="선택한 범위의 핵심 내용 요약 (마크다운 불릿 형식)")
    quizzes: List[QuizItem] = Field(description="생성된 문항 리스트")
    generation_note: str = Field(
        default="",
        description="요청된 문항 수보다 적게 출제된 경우 그 사유 안내",
    )


class QuestionReviewResult(BaseModel):
    is_flawed: bool = Field(
        description="객관적으로 명백한 출제 오류(교재와 사실 불일치, 명백한 복수 정답, 채점 기준 오류, 범위 이탈)가 있을 때만 True"
    )
    audit_comment: str = Field(
        description="교재 본문을 근거로 기존 문항의 타당성 또는 오류 여부를 객관적으로 설명하는 검토 의견"
    )
    replacement_quiz: Optional[QuizItem] = Field(
        default=None,
        description="is_flawed가 True일 때만 기존 문항과 동일한 question_type으로 생성하는 대체 1문항. 정상 문항이면 null",
    )


class EssayGradeItem(BaseModel):
    question_id: int = Field(description="채점 대상 문항 ID")
    score: int = Field(description="0~100 사이의 채점 점수")
    is_correct: bool = Field(description="70점 이상이면 True(정답 인정), 70점 미만이면 False(보완 필요)")
    feedback: str = Field(description="교재 내용 및 모범 답안 대비 잘 작성된 점과 부족한 핵심 키워드 피드백")


class EssayBatchGradeResult(BaseModel):
    results: List[EssayGradeItem]