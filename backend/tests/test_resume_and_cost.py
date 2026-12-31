import io
import zipfile
from xml.etree import ElementTree as ET

import pytest

from app import gemini
from app.agent import number_citations
from app.chunking import _split_paragraphs, _text
from app.resume import ResumeError, extract_text, remove_contact_details
from app.trace import Trace, cost_usd
from conftest import text_part
from google.genai import errors

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def docx(text):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("word/document.xml", f"<w:document {NS}><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>")
    return buffer.getvalue()


def test_weekly_and_saturday_projects_stay_apart():
    cell = ET.fromstring(f"<w:tc {NS}><w:p><w:r><w:t>The RAG Chatbot</w:t></w:r></w:p><w:p><w:r><w:t>Sat: AI Orchard Agent</w:t></w:r></w:p></w:tc>")
    assert _text(cell) == "The RAG Chatbot; Saturday session: AI Orchard Agent"


def test_reads_word_file():
    assert extract_text(docx("Python developer " * 10)).startswith("Python developer")


@pytest.mark.parametrize("data, message", [
    (b"MZ program", "PDF or Word"), (b"%PDF-1.4 broken", "couldn't open"), (b"\xd0\xcf\x11\xe0 old", "old .doc"),
    (b"PK\x03\x04 not a document", "couldn't open"), (docx("short"), "readable text"), (b"%PDF-" + b"0" * (4 * 1024 * 1024), "4 MB"),
])
def test_rejects_bad_files(data, message):
    with pytest.raises(ResumeError, match=message):
        extract_text(data)


def test_contact_details_are_removed():
    text = remove_contact_details(
        "Asha Verma\nasha.verma@example.com | +91 98765 43210 | linkedin.com/in/asha\nBackend Engineer, 2019 - 2023\nBuilt APIs for 1000000 users"
    )
    for private in ("Asha", "Verma", "example.com", "98765", "linkedin.com"):
        assert private not in text
    assert "2019 - 2023" in text and "Backend Engineer" in text and "1000000" in text


def test_title_on_first_line_is_kept():
    assert remove_contact_details("Senior Data Scientist\nPython").startswith("Senior Data Scientist")


def test_cost():
    # 600 fresh at $0.25, 400 cached at $0.025, 150 output including thinking at $1.50, per million
    assert cost_usd("gemini-3.1-flash-lite", 1000, 400, 100, 50) == pytest.approx((600 * 0.25 + 400 * 0.025 + 150 * 1.5) / 1e6)


def test_invented_citations_are_dropped():
    chunks = {"kb-07": {"title": "Seven"}, "kb-02": {"title": "Two"}}
    text, sources = number_citations("A [kb-07]. B [kb-99]. C [kb-02, kb-07].", chunks)
    assert text == "A [1]. B. C [2] [1]."
    assert [s["title"] for s in sources] == ["Seven", "Two"]


def test_quotes_stay_with_their_speaker():
    parts = [p for n in range(12) for p in (f"Person {n}", "“" + "words " * 60 + "”")]
    for piece in _split_paragraphs(parts):
        assert piece.startswith("Person")


def test_retries_when_busy_but_not_when_budget_is_gone(model):
    model.say(errors.APIError(429, {"error": {"message": "requests per minute"}}))
    model.say(text_part("ok"))
    trace = Trace()
    assert gemini.generate(trace, "x", "hi").text == "ok"
    assert trace.steps[0].detail["retries"] == 1
    model.say(errors.APIError(429, {"error": {"message": "Monthly budget used up"}}))
    with pytest.raises(errors.APIError):
        gemini.generate(trace, "x", "hi")
    assert trace.steps[1].error == "APIError"
