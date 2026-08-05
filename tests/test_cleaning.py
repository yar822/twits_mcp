from twits_mcp.cleaning import clean_message_text


def test_cleaning_preserves_markers_and_removes_promo_footer() -> None:
    text = "🇷🇺❗️#нефть\n\nHeadline\n\nMT в MAX"

    assert clean_message_text(text) == "❗️#нефть Headline"


def test_structured_cleaning_moves_hashtags_out_of_text() -> None:
    text = "⚠️#сша #ии  Headline"

    assert clean_message_text(text, remove_hashtags=True) == "⚠️ Headline"
