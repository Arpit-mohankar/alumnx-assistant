import pytest

from app.privacy import mask


@pytest.mark.parametrize("text, secret", [
    ("mail me at rahul.sharma+jobs@gmail.com please", "rahul"),
    ("write to rahul (at) gmail (dot) com", "gmail"),
    ("write to rahul at gmail dot com", "gmail"),
    ("my upi is rahul@okaxis", "okaxis"),
    ("call 9876543210", "9876543210"),
    ("call +91 98765 43210 now", "43210"),
    ("whatsapp +91-98765-43210.", "43210"),
    ("aadhaar 1234 5678 9012", "5678"),
    ("pan ABCDE1234F", "ABCDE1234F"),
    ("see https://www.linkedin.com/in/rahul-sharma", "rahul"),
    ("see linkedin.com/in/rahul-sharma/", "rahul"),
    ("portfolio is rahulsharma.dev", "rahulsharma"),
    ("not ours: https://alumnx.com.rahul.in/me", "rahul"),
    ("Thanks, I've read your resume: *SDE at Acme*, 4 years of experience, strongest in Python.\n\nThese 5 jobs fit you best.", "Acme"),
])
def test_personal_details_are_hidden(text, secret):
    result = mask(text)
    assert secret.lower() not in result.lower()
    assert "hidden]" in result


@pytest.mark.parametrize("text", [
    "How much is the course? ₹20,060 (incl. GST) [1]",
    "The next batch runs from 18 January 2027 to 26 February 2027, 9:00 PM – 10:00 PM",
    "Write to support@alumnx.com or WhatsApp +91 99490 14298 [1].",
    "Jobs are at https://alumnx.com/jobs",
    "Vijender is the founder: linkedin.com/in/vijenderp",
    "I am a fresher looking for Python jobs in Pune",
    "I am Backend Engineer, which jobs suit me?",
    "I'm Interested. This is Great!",
    "This is wrong, you didn't answer my question.",
    "I use Node.js and scikit-learn, 2019 - 2023",
    "I did B.Com and then M.Tech.",
    "What is the name of the founder?",
])
def test_ordinary_text_is_unchanged(text):
    assert mask(text) == text


def test_details_the_model_found_are_hidden_everywhere():
    private = {"names": ["Rahul Sharma", "राहुल"], "other": ["Flat 12, MG Road", "VIT"]}
    assert mask("Hi Rahul! Nice to meet you, rahul sharma.", private) == "Hi [name hidden]! Nice to meet you, [name hidden]."
    assert mask("मेरा नाम राहुल है", private) == "मेरा नाम [name hidden] है"
    assert mask("I live at Flat 12, MG Road, Pune and study at VIT", private) == (
        "I live at [private detail hidden], Pune and study at [private detail hidden]")
    assert mask("Invite Rahula to VITAL", private) == "Invite Rahula to VITAL"  # only whole words
