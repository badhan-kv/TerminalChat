from unittest.mock import MagicMock, patch

import httpx
import pytest
from openai import APIStatusError

import llm_client


def _status_error(status: int = 429, retry_after: str | None = None, body=None) -> APIStatusError:
    headers = {} if retry_after is None else {"retry-after": retry_after}
    response = httpx.Response(status, headers=headers, request=httpx.Request("POST", llm_client.BASE_URL))
    return APIStatusError("API error occurred", response=response, body=body)


FAKE_SYSTEM_MESSAGE = {"role": "system", "content": "The current date is a fake fixed date."}


def _fake_client(reply_text: str) -> MagicMock:
    client = MagicMock()
    response = MagicMock()
    response.choices = [MagicMock(message=MagicMock(content=reply_text))]
    client.chat.completions.create.return_value = response
    return client


def test_send_message_returns_reply_text():
    client = _fake_client("Hello there!")
    messages = [{"role": "user", "content": "Hi"}]

    result = llm_client.send_message(client, "gemini-3.5-flash-lite", messages)

    assert result == "Hello there!"


@patch("llm_client.current_date_system_message", return_value=FAKE_SYSTEM_MESSAGE)
def test_send_message_passes_model_and_full_history(mock_system_message):
    client = _fake_client("ok")
    messages = [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "reply"},
        {"role": "user", "content": "second"},
    ]

    llm_client.send_message(client, "gemini-3.5-flash-lite", messages)

    client.chat.completions.create.assert_called_once_with(
        model="gemini-3.5-flash-lite",
        messages=[FAKE_SYSTEM_MESSAGE] + messages,
        max_tokens=llm_client.DEFAULT_MAX_TOKENS,
        reasoning_effort="low",
    )


@patch("llm_client.current_date_system_message", return_value=FAKE_SYSTEM_MESSAGE)
def test_send_message_passes_custom_max_tokens(mock_system_message):
    client = _fake_client("ok")
    messages = [{"role": "user", "content": "hi"}]

    llm_client.send_message(client, "gemini-3.5-flash-lite", messages, max_tokens=64)

    client.chat.completions.create.assert_called_once_with(
        model="gemini-3.5-flash-lite", messages=[FAKE_SYSTEM_MESSAGE] + messages, max_tokens=64, reasoning_effort="low"
    )


def test_send_message_grounds_model_in_real_current_date():
    """Regression test: the model must be told the real current date on every
    call, not left to infer it from training data (which caused it to think
    "today" was several days in the past).
    """
    client = _fake_client("ok")
    messages = [{"role": "user", "content": "hi"}]

    llm_client.send_message(client, "gemini-3.5-flash-lite", messages)

    sent_messages = client.chat.completions.create.call_args.kwargs["messages"]
    assert sent_messages[0]["role"] == "system"
    assert "current date" in sent_messages[0]["content"].lower()
    assert sent_messages[1:] == messages


def _fake_tool_call(call_id="call_1", name="web_search", arguments='{"query": "latest news"}'):
    tc = MagicMock()
    tc.id = call_id
    tc.function.name = name
    tc.function.arguments = arguments
    return tc


@patch("llm_client.current_date_system_message", return_value=FAKE_SYSTEM_MESSAGE)
def test_get_tool_calls_returns_message_with_tool_calls(mock_system_message):
    client = MagicMock()
    response = MagicMock()
    tool_call = _fake_tool_call()
    response.choices = [MagicMock(message=MagicMock(tool_calls=[tool_call]))]
    client.chat.completions.create.return_value = response
    messages = [{"role": "user", "content": "what's today's news?"}]

    message = llm_client.get_tool_calls(client, "gemini-3.5-flash-lite", messages)

    assert message.tool_calls == [tool_call]
    client.chat.completions.create.assert_called_once_with(
        model="gemini-3.5-flash-lite",
        messages=llm_client._build_messages([FAKE_SYSTEM_MESSAGE, llm_client.WEB_SEARCH_AVAILABLE_MESSAGE], messages),
        max_tokens=llm_client.DEFAULT_MAX_TOKENS,
        reasoning_effort="low",
        tools=[llm_client.WEB_SEARCH_TOOL],
        tool_choice="auto",
    )


def test_get_tool_calls_returns_message_with_no_tool_calls():
    client = MagicMock()
    response = MagicMock()
    response.choices = [MagicMock(message=MagicMock(tool_calls=None))]
    client.chat.completions.create.return_value = response
    messages = [{"role": "user", "content": "what is 2+2?"}]

    message = llm_client.get_tool_calls(client, "gemini-3.5-flash-lite", messages)

    assert not message.tool_calls


def _fake_event(content):
    event = MagicMock()
    choice = MagicMock()
    choice.delta.content = content
    event.choices = [choice]
    return event


def _fake_streaming_client(chunks: list) -> MagicMock:
    client = MagicMock()
    event_stream_cm = MagicMock()
    event_stream_cm.__enter__.return_value = iter(chunks)
    event_stream_cm.__exit__.return_value = False
    client.chat.completions.create.return_value = event_stream_cm
    return client


def test_stream_message_yields_text_chunks_in_order():
    events = [_fake_event("Hel"), _fake_event("lo"), _fake_event(" world")]
    client = _fake_streaming_client(events)
    messages = [{"role": "user", "content": "hi"}]

    result = list(llm_client.stream_message(client, "gemini-3.5-flash-lite", messages))

    assert result == ["Hel", "lo", " world"]


def test_stream_message_skips_empty_and_non_string_content():
    events = [
        _fake_event(None),
        _fake_event(""),
        _fake_event("real chunk"),
    ]
    client = _fake_streaming_client(events)
    messages = [{"role": "user", "content": "hi"}]

    result = list(llm_client.stream_message(client, "gemini-3.5-flash-lite", messages))

    assert result == ["real chunk"]


def test_stream_message_skips_events_with_no_choices():
    empty_event = MagicMock()
    empty_event.choices = []
    events = [empty_event, _fake_event("chunk")]
    client = _fake_streaming_client(events)
    messages = [{"role": "user", "content": "hi"}]

    result = list(llm_client.stream_message(client, "gemini-3.5-flash-lite", messages))

    assert result == ["chunk"]


@patch("llm_client.current_date_system_message", return_value=FAKE_SYSTEM_MESSAGE)
def test_stream_message_passes_model_max_tokens_and_history(mock_system_message):
    client = _fake_streaming_client([_fake_event("hi")])
    messages = [{"role": "user", "content": "hi"}]

    list(llm_client.stream_message(client, "gemini-3.5-flash-lite", messages, max_tokens=64))

    client.chat.completions.create.assert_called_once_with(
        model="gemini-3.5-flash-lite", messages=[FAKE_SYSTEM_MESSAGE] + messages, max_tokens=64, reasoning_effort="low", stream=True
    )


@patch("llm_client.time.sleep")
def test_send_message_retries_on_rate_limit_then_succeeds(mock_sleep):
    client = MagicMock()
    ok = MagicMock()
    ok.choices = [MagicMock(message=MagicMock(content="recovered"))]
    client.chat.completions.create.side_effect = [_status_error(), _status_error(), ok]

    result = llm_client.send_message(client, "gemini-3.5-flash-lite", [{"role": "user", "content": "hi"}])

    assert result == "recovered"
    assert client.chat.completions.create.call_count == 3
    assert mock_sleep.call_count == 2


@patch("llm_client.time.sleep")
def test_send_message_gives_up_after_max_retries(mock_sleep):
    client = MagicMock()
    client.chat.completions.create.side_effect = _status_error()

    with pytest.raises(APIStatusError):
        llm_client.send_message(client, "gemini-3.5-flash-lite", [{"role": "user", "content": "hi"}])

    assert client.chat.completions.create.call_count == llm_client.MAX_RETRIES + 1


@patch("llm_client.time.sleep")
def test_retry_honors_retry_after_header(mock_sleep):
    client = MagicMock()
    ok = MagicMock()
    ok.choices = [MagicMock(message=MagicMock(content="ok"))]
    client.chat.completions.create.side_effect = [_status_error(retry_after="7"), ok]

    llm_client.send_message(client, "gemini-3.5-flash-lite", [{"role": "user", "content": "hi"}])

    mock_sleep.assert_called_once_with(7.0)


def test_zero_allowance_429_fails_fast_without_retrying():
    client = MagicMock()
    client.chat.completions.create.side_effect = _status_error(body={"message": "Quota exceeded, quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier"})

    with pytest.raises(RuntimeError, match="gemini-3.5-flash-lite.*used up"):
        llm_client.send_message(client, "gemini-3.5-flash-lite", [{"role": "user", "content": "hi"}])

    assert client.chat.completions.create.call_count == 1


def test_non_retryable_error_propagates_immediately():
    client = MagicMock()
    client.chat.completions.create.side_effect = _status_error(400)

    with pytest.raises(APIStatusError):
        llm_client.send_message(client, "gemini-3.5-flash-lite", [{"role": "user", "content": "hi"}])

    assert client.chat.completions.create.call_count == 1


def test_current_date_system_message_contains_todays_date():
    from datetime import datetime

    message = llm_client.current_date_system_message()

    assert message["role"] == "system"
    assert datetime.now().strftime("%Y-%m-%d") in message["content"]


def test_style_messages_short_adds_brevity_instruction():
    assert llm_client.style_messages("short") == [llm_client.SHORT_STYLE_MESSAGE]


def test_style_messages_norm_adds_nothing():
    assert llm_client.style_messages("norm") == []


def test_style_messages_norm_switch_adds_lift_instruction():
    assert llm_client.style_messages("norm-switch") == [llm_client.NORM_SWITCH_MESSAGE]


@patch("llm_client.current_date_system_message", return_value=FAKE_SYSTEM_MESSAGE)
def test_send_message_includes_style_message_after_date_message(_mock_date):
    client = _fake_client("ok")
    messages = [{"role": "user", "content": "Hi"}]

    llm_client.send_message(client, "m", messages, style="short")

    sent = client.chat.completions.create.call_args.kwargs["messages"]
    assert sent == llm_client._build_messages([FAKE_SYSTEM_MESSAGE, llm_client.SHORT_STYLE_MESSAGE], messages)
    assert messages == [{"role": "user", "content": "Hi"}]  # history not mutated


@patch("llm_client.current_date_system_message", return_value=FAKE_SYSTEM_MESSAGE)
def test_send_message_default_style_sends_no_style_message(_mock_date):
    client = _fake_client("ok")
    messages = [{"role": "user", "content": "Hi"}]

    llm_client.send_message(client, "m", messages)

    sent = client.chat.completions.create.call_args.kwargs["messages"]
    assert sent == [FAKE_SYSTEM_MESSAGE] + messages


def test_build_messages_merges_system_messages():
    result = llm_client._build_messages(
        [{"role": "system", "content": "a"}, {"role": "system", "content": "b"}],
        [{"role": "user", "content": "hi"}],
    )

    assert result == [{"role": "system", "content": "a\n\nb"}, {"role": "user", "content": "hi"}]


def test_forced_tool_call_uses_required():
    client = _fake_client("ok")

    llm_client.get_tool_calls(client, "m", [{"role": "user", "content": "hi"}], force=True)

    assert client.chat.completions.create.call_args.kwargs["tool_choice"] == "required"


@patch("llm_client.time.sleep")
def test_retry_honors_retry_delay_in_body(mock_sleep):
    client = _fake_client("ok")
    ok = client.chat.completions.create.return_value
    client.chat.completions.create.side_effect = [_status_error(body=[{"retryDelay": "12s"}]), ok]

    llm_client.send_message(client, "m", [{"role": "user", "content": "hi"}])

    mock_sleep.assert_called_once_with(12.0)


def test_tool_call_dump_keeps_thought_signature():
    from openai.types.chat import ChatCompletionMessage

    extra = {"google": {"thought_signature": "sig"}}
    message = ChatCompletionMessage.model_validate({
        "role": "assistant",
        "tool_calls": [{"id": "c", "type": "function", "extra_content": extra,
                        "function": {"name": "web_search", "arguments": "{}"}}],
    })

    assert message.tool_calls[0].model_dump(exclude_none=True)["extra_content"] == extra


def test_thinking_headroom():
    assert llm_client.REASONING_EFFORT == "low"
    assert llm_client.DEFAULT_MAX_TOKENS >= 2048


def test_list_error_body_is_shown():
    client = MagicMock()
    client.chat.completions.create.side_effect = _status_error(400, body=[{"error": {"message": "bad key"}}])

    with pytest.raises(RuntimeError, match="bad key"):
        llm_client.send_message(client, "m", [{"role": "user", "content": "hi"}])


def test_zero_limit_429_fails_fast():
    client = MagicMock()
    client.chat.completions.create.side_effect = _status_error(body={"message": "quota exceeded, limit: 0"})

    with pytest.raises(RuntimeError, match="used up"):
        llm_client.send_message(client, "m", [{"role": "user", "content": "hi"}])

    assert client.chat.completions.create.call_count == 1


@patch("llm_client.OpenAI")
@patch("llm_client.httpx.Client")
@patch("llm_client.search._ca_bundle", return_value="root.pem")
def test_make_client_uses_ca_bundle_and_no_sdk_retries(_bundle, http_client, openai_cls):
    llm_client.make_client("k")

    http_client.assert_called_once_with(verify="root.pem")
    assert openai_cls.call_args.kwargs["http_client"] is http_client.return_value
    assert openai_cls.call_args.kwargs["max_retries"] == 0
