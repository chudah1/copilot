"""Company cards should match the business being explained, not every related issuer."""
import pytest

from tests.test_idea_research import _URL, _reply, draft, isolated, model


async def test_named_business_omits_extra_verified_card_without_retry(client, model, isolated, draft):
    isolated.return_value["0"]["title"] = "Netflix Media S.A."
    draft["companies"][0]["name"] = "Netflix Media S.A."
    model[2].content = _reply(draft)
    response = await client.post(_URL, json={"question": "How does Netflix earn subscription fees?"})
    assert response.status_code == 200, response.text
    assert [company["ticker"] for company in response.json()["companies"]] == ["NFLX"]
    model[1].assert_awaited_once()
    isolated.assert_awaited_once()


@pytest.mark.parametrize("subject", ["Apple", "$AAPL", "AAPL"])
async def test_missing_named_business_gets_one_correction_then_no_receipt(client, model, subject):
    response = await client.post(_URL, json={"question": f"How does {subject} make money from music?"})
    assert response.status_code == 422, response.text
    assert not response.json().get("receipt")
    assert model[1].await_count == 2


@pytest.mark.parametrize("question", [
    "How do streaming platforms earn money?",
    "How does a streaming platform earn money?",
    "Who supplies content to Netflix?",
    "How does Netflix make money compared to Disney?",
    "How does Netflix make money from its deal with Disney?",
    "How does Netflix make money and how does Disney make money?",
    "How does Netflix make money compared with other streaming services?",
    "How does Netflix make money and which companies supply its films?",
    "How do Netflix and Disney make money?",
    "How does streaming make money?",
])
async def test_comparisons_relations_and_themes_keep_examples(client, model, isolated, question):
    isolated.return_value["4"] = {"ticker": "STRM", "cik_str": 4, "title": "Streaming, Inc."}
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 200, response.text
    assert [company["ticker"] for company in response.json()["companies"]] == ["NFLX", "DIS"]
    model[1].assert_awaited_once()


async def test_common_word_in_question_is_not_a_second_issuer(client, model, isolated, draft):
    isolated.return_value["1"]["title"] = "Content Inc."
    draft["companies"][1]["name"] = "Content Inc."
    model[2].content = _reply(draft)
    response = await client.post(_URL, json={"question": "How does Netflix earn fees from original content?"})
    assert response.status_code == 200, response.text
    assert [company["ticker"] for company in response.json()["companies"]] == ["NFLX"]


async def test_share_classes_of_one_issuer_are_not_ambiguous(client, model):
    response = await client.post(_URL, json={"question": "What is Walt Disney’s business model?"})
    assert response.status_code == 200, response.text
    assert [company["ticker"] for company in response.json()["companies"]] == ["DIS"]


async def test_different_owners_of_one_brand_do_not_narrow_a_question(client, model, isolated, draft):
    for key, label in [("0", "Studio Networks Inc."), ("1", "Studio Rentals Inc.")]:
        isolated.return_value[key]["title"] = label
        draft["companies"][int(key)]["name"] = label
    model[2].content = _reply(draft)
    response = await client.post(_URL, json={"question": "How does Studio earn money?"})
    assert response.status_code == 200, response.text
    assert [company["ticker"] for company in response.json()["companies"]] == ["NFLX", "DIS"]


async def test_secondary_name_cannot_replace_the_subject(client, model):
    response = await client.post(_URL, json={"question": "How does Apple earn fees from Netflix?"})
    assert response.status_code == 422, response.text
