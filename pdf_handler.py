import re
import zipfile
import xml.etree.ElementTree as ET
from typing import List, Optional
import fitz  # PyMuPDF
import streamlit as st
from schemas import PageContent

HWPX_CHARS_PER_PART = 1500


def _extract_paragraphs_from_hwpx_xml(xml_bytes: bytes) -> List[str]:
    """HWPX section XML에서 문단 및 표 내부 텍스트를 중복 없이 추출"""
    root = ET.fromstring(xml_bytes)
    paragraphs: List[str] = []

    def walk(node, in_p: bool = False, buf: Optional[List[str]] = None) -> None:
        tag = node.tag.split("}")[-1] if "}" in node.tag else node.tag
        if tag == "p":
            if in_p and buf:
                line = "".join(buf).strip()
                if line:
                    paragraphs.append(line)
                buf.clear()
            local_buf: List[str] = []
            for child in node:
                walk(child, in_p=True, buf=local_buf)
            line = "".join(local_buf).strip()
            if line:
                paragraphs.append(line)
        else:
            if in_p and buf is not None and tag == "t" and node.text:
                buf.append(node.text)
            for child in node:
                walk(child, in_p=in_p, buf=buf)

    walk(root)
    return paragraphs


@st.cache_data(show_spinner=False)
def _parse_hwpx_parts(file_bytes: bytes) -> List[PageContent]:
    """HWPX 파일을 문단 경계 기준 약 1,500자 단위 파트(PageContent)로 분할"""
    import io

    all_paragraphs: List[str] = []
    with zipfile.ZipFile(io.BytesIO(file_bytes), "r") as zf:
        section_files = sorted(
            [
                name
                for name in zf.namelist()
                if re.match(r"^Contents/section\d+\.xml$", name, re.IGNORECASE)
            ],
            key=lambda s: int(re.search(r"\d+", s).group()),
        )
        for sec in section_files:
            all_paragraphs.extend(_extract_paragraphs_from_hwpx_xml(zf.read(sec)))

    if not all_paragraphs:
        return []

    parts: List[PageContent] = []
    current_lines: List[str] = []
    current_len = 0
    part_num = 1

    for para in all_paragraphs:
        if current_lines and current_len + len(para) > HWPX_CHARS_PER_PART:
            parts.append(PageContent(page_num=part_num, text="\n".join(current_lines)))
            part_num += 1
            current_lines = [para]
            current_len = len(para)
        else:
            current_lines.append(para)
            current_len += len(para)

    if current_lines:
        parts.append(PageContent(page_num=part_num, text="\n".join(current_lines)))

    return parts


@st.cache_data(show_spinner=False)
def check_document_status(file_bytes: bytes, file_name: str, password: str = "") -> dict:
    ext = file_name.lower().rsplit(".", 1)[-1] if "." in file_name else ""
    try:
        if ext == "hwpx":
            parts = _parse_hwpx_parts(file_bytes)
            return {
                "file_type": "hwpx",
                "unit_label": "파트",
                "page_count": len(parts),
                "needs_password": False,
                "error": None if parts else "HWPX 문서에서 추출할 수 있는 텍스트가 없습니다.",
            }

        with fitz.open(stream=file_bytes, filetype="pdf") as doc:
            if doc.needs_pass:
                doc.authenticate(password or "")
            return {
                "file_type": "pdf",
                "unit_label": "페이지",
                "page_count": len(doc),
                "needs_password": bool(doc.needs_pass),
                "error": None,
            }
    except Exception as e:
        return {
            "file_type": ext,
            "unit_label": "페이지",
            "page_count": 0,
            "needs_password": False,
            "error": str(e),
        }


@st.cache_data(show_spinner=False)
def extract_pages(
    file_bytes: bytes, file_name: str, start_page: int, end_page: int, password: str = ""
) -> List[PageContent]:
    ext = file_name.lower().rsplit(".", 1)[-1] if "." in file_name else ""

    if ext == "hwpx":
        all_parts = _parse_hwpx_parts(file_bytes)
        s = max(1, start_page)
        e = min(len(all_parts), end_page)
        return [p for p in all_parts if s <= p.page_num <= e]

    pages: List[PageContent] = []
    with fitz.open(stream=file_bytes, filetype="pdf") as doc:
        if doc.needs_pass:
            doc.authenticate(password or "")
        if doc.needs_pass:
            raise PermissionError("암호화된 PDF입니다. 올바른 비밀번호를 입력해주세요.")

        total = len(doc)
        s = max(1, start_page)
        e = min(total, end_page)
        for p in range(s, e + 1):
            raw_text = doc[p - 1].get_text("text")
            cleaned = "\n".join(line.strip() for line in raw_text.splitlines() if line.strip())
            if cleaned:
                pages.append(PageContent(page_num=p, text=cleaned))
    return pages


@st.cache_data(show_spinner=False)
def render_page_image(
    file_bytes: Optional[bytes], file_name: str, page_num: int, password: str = ""
) -> Optional[bytes]:
    if not file_bytes or not file_name.lower().endswith(".pdf"):
        return None
    with fitz.open(stream=file_bytes, filetype="pdf") as doc:
        if doc.needs_pass:
            doc.authenticate(password or "")
        if doc.needs_pass:
            return None
        if 1 <= page_num <= len(doc):
            pix = doc[page_num - 1].get_pixmap(dpi=150)
            return pix.tobytes("png")
    return None