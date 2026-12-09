from dataclasses import dataclass

from pdf_handler import extract_pages
from schemas import PageContent


@dataclass(frozen=True)
class StudyDocument:
    name: str
    content: bytes
    password: str
    page_count: int
    unit: str


def prepare_study_pages(
    documents: list[StudyDocument], start_page: int, end_page: int
) -> list[PageContent]:
    combined = len(documents) > 1
    pages = []
    for document in documents:
        content = extract_pages(
            document.content,
            document.name,
            1 if combined else start_page,
            document.page_count if combined else end_page,
            password=document.password,
        )
        if not content:
            raise ValueError(f"{document.name}에서 추출할 수 있는 텍스트가 없습니다.")
        if not combined:
            return content

        filename = " ".join(document.name.splitlines())
        for page in content:
            pages.append(PageContent(
                page_num=len(pages) + 1,
                text=f"자료 출처: {filename} / {page.page_num}{document.unit}\n\n{page.text}",
            ))
    return pages
