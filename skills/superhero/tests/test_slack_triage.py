from slack_triage import is_handled, make_permalink, select_unhandled


def msg(text="Alert text", channel="payment-patterns", channel_id="C0", ts="1.0",
        replies=None, reactions=None):
    return {
        "ts": ts,
        "text": text,
        "channel": channel,
        "channel_id": channel_id,
        "replies": replies or [],
        "reactions": reactions or [],
    }


def bot():
    return {"is_bot": True}


def human():
    return {"is_bot": False}


def react(bot):
    return {"users_are_bot": [bot]}


def test_only_bot_reply_is_unhandled():
    assert is_handled(msg(replies=[bot()])) is False


def test_only_bot_reaction_is_unhandled():
    assert is_handled(msg(reactions=[react(True)])) is False


def test_human_reply_is_handled():
    assert is_handled(msg(replies=[human()])) is True


def test_human_reaction_is_handled():
    assert is_handled(msg(reactions=[react(False)])) is True


def test_no_replies_no_reactions_is_unhandled():
    assert is_handled(msg()) is False


def test_human_message_with_only_bot_activity_is_unhandled():
    # the common weekend case: a bot replied and a bot reacted, no human touched it
    assert is_handled(msg(replies=[bot()], reactions=[react(True)])) is False


def test_mixed_reaction_with_one_human_user_is_handled():
    assert is_handled(msg(reactions=[{"users_are_bot": [True, False]}])) is True


def test_select_unhandled_filters_and_shapes_rows():
    messages = [
        msg(text="Elevated declines\ndetail line", channel="payment-patterns",
            channel_id="C06Q9MKLGAG", ts="1.1"),
        msg(text="Handled one", replies=[human()], ts="2.2"),
    ]
    rows = select_unhandled(messages)
    assert len(rows) == 1
    assert rows[0] == {
        "title": "Elevated declines",
        "channel": "payment-patterns",
        "ts": "1.1",
        "permalink": make_permalink("C06Q9MKLGAG", "1.1"),
    }


def test_make_permalink_builds_archive_url():
    assert make_permalink("C06Q9MKLGAG", "1792580686.356609") == (
        "https://checkout.enterprise.slack.com/archives/C06Q9MKLGAG/p1792580686356609")


def test_make_permalink_empty_when_missing_ids():
    assert make_permalink("", "1.0") == ""
    assert make_permalink("C1", "") == ""
