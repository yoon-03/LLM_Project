from collections import Counter
import io
import re
from typing import List, Optional, Tuple
import xml.etree.ElementTree as ET
import zipfile
import fitz
import streamlit as st
from schemas import PageContent


def _compress_and_clean_pages(raw_pages: List[Tuple[int, str]]) -> List[PageContent]:
    """공백·빈 줄 압축 및 5페이지 이상 문서의 반복 머리글/꼬리글 제거"""
    cleaned_pairs: List[Tuple[int, List[str]]] = []
    first_lines = Counter()
    last_lines = Counter()

    for p_num, raw_text in raw_pages:
        text = re.sub(r"[ \t]+", " ", raw_text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if lines:
            first_lines[lines[0]] += 1
            if len(lines) > 1:
                last_lines[lines[-1]] += 1
        cleaned_pairs.append((p_num, lines))

    total = len(cleaned_pairs)
    repeated_headers = (
        {ln for ln, cnt in first_lines.items() if cnt >= max(3, int(total * 0.5)) and len(ln) <= 60}
        if total >= 5
        else set()
    )
    repeated_footers = (
        {ln for ln, cnt in last_lines.items() if cnt >= max(3, int(total * 0.5)) and len(ln) <= 60}
        if total >= 5
        else set()
    )

    result: List[PageContent] = []
    for p_num, lines in cleaned_pairs:
        if lines and lines[0] in repeated_headers:
            lines = lines[1:]
        if lines and lines[-1] in repeated_footers:
            lines = lines[:-1]
        joined = "\n".join(lines).strip()
        if joined:
            result.append(PageContent(page_num=p_num, text=joined))

    return result


def _parse_hwpx_parts(file_bytes: bytes, chunk_chars: int = 1500) -> List[str]:
    """HWPX 압축 내부 XML에서 문단 텍스트를 추출해 약 1,500자 단위 파트로 분할"""
    paragraphs: List[str] = []
    with zipfile.ZipFile(io.BytesIO(file_bytes), "r") as zf:
        section_files = sorted(
            name
            for name in zf.namelist()
            if name.startswith("Contents/section") and name.endswith(".xml")
        )
        for sec in section_files:
            root = ET.fromstring(zf.read(sec))
            for elem in root.iter():
                if elem.tag.endswith("}p") or elem.tag == "p":
                    texts = [
                        t_el.text
                        for t_el in elem.iter()
                        if (t_el.tag.endswith("}t") or t_el.tag == "t") and t_el.text
                    ]
                    line = "".join(texts).strip()
                    if line:
                        paragraphs.append(line)

    if not paragraphs:
        return []

    parts: List[str] = []
    buf: List[str] = []
    cur_len = 0
    for para in paragraphs:
        if cur_len + len(para) > chunk_chars and buf:
            parts.append("\n".join(buf))
            buf = [para]
            cur_len = len(para)
        else:
            buf.append(para)
            cur_len += len(para)
    if buf:
        parts.append("\n".join(buf))

    return parts


@st.cache_data(show_spinner=False)
def check_document_status(file_bytes: bytes, file_name: str, password: str = "") -> dict:
    lower_name = file_name.lower()
    if lower_name.endswith(".hwpx"):
        try:
            parts = _parse_hwpx_parts(file_bytes)
            if not parts:
                return {"error": "HWPX 문서에서 텍스트를 찾을 수 없습니다."}
            return {
                "needs_password": False,
                "page_count": len(parts),
                "file_type": "hwpx",
                "unit_label": "파트",
            }
        except Exception as e:
            return {"error": f"HWPX 파싱 오류: {e}"}

    doc = None
    try:
        doc = fitz.open(stream=file_bytes, filetype="pdf")
        if doc.needs_pass:
            if not doc.authenticate(""):
                if not password or not doc.authenticate(password):
                    return {
                        "needs_password": True,
                        "page_count": 0,
                        "file_type": "pdf",
                        "unit_label": "페이지",
                    }
        return {
            "needs_password": False,
            "page_count": len(doc),
            "file_type": "pdf",
            "unit_label": "페이지",
        }
    except Exception as e:
        return {"error": f"PDF 열기 오류: {e}"}
    finally:
        if doc is not None:
            doc.close()


@st.cache_data(show_spinner=False)
def extract_pages(
    file_bytes: bytes,
    file_name: str,
    start_page: int,
    end_page: int,
    password: str = "",
) -> List[PageContent]:
    lower_name = file_name.lower()
    if lower_name.endswith(".hwpx"):
        parts = _parse_hwpx_parts(file_bytes)
        s_idx = max(1, start_page)
        e_idx = min(len(parts), end_page)
        raw = [(i, parts[i - 1]) for i in range(s_idx, e_idx + 1)]
        return _compress_and_clean_pages(raw)

    doc = fitz.open(stream=file_bytes, filetype="pdf")
    try:
        if doc.needs_pass:
            if not doc.authenticate("") and (not password or not doc.authenticate(password)):
                raise PermissionError("PDF 비밀번호가 올바르지 않습니다.")

        s_idx = max(1, start_page)
        e_idx = min(len(doc), end_page)
        raw: List[Tuple[int, str]] = []
        for p_num in range(s_idx, e_idx + 1):
            text = doc[p_num - 1].get_text("text")
            if text and text.strip():
                raw.append((p_num, text))
        return _compress_and_clean_pages(raw)
    finally:
        doc.close()


@st.cache_data(show_spinner=False)
def render_page_image(
    file_bytes: bytes,
    file_name: str,
    page_num: int,
    password: str = "",
) -> Optional[bytes]:
    if not file_name.lower().endswith(".pdf") or not file_bytes:
        return None

    doc = fitz.open(stream=file_bytes, filetype="pdf")
    try:
        if doc.needs_pass:
            if not doc.authenticate("") and (not password or not doc.authenticate(password)):
                return None
        if not (1 <= page_num <= len(doc)):
            return None
        pix = doc[page_num - 1].get_pixmap(dpi=130)
        return pix.tobytes("png")
    finally:
        doc.close()