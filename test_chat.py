import io
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.data_structures import Size
from prompt_toolkit.document import Document
from prompt_toolkit.output.vt100 import Vt100_Output

import chat


@patch("chat.search.search")
@patch("chat.search.format_results")
def test_run_search_formats_results_on_success(mock_format, mock_search):
    mock_search.return_value = [{"title": "T", "url": "U", "content": "C"}]
    mock_format.return_value = "1. T (U)\n   C"

    result = chat.run_search("some query", "api-key")

    mock_search.assert_called_once_with("some query", "api-key")
    assert result == "1. T (U)\n   C"


@patch("chat.search.search", side_effect=Exception("network down"))
def test_run_search_degrades_gracefully_on_failure(mock_search):
    result = chat.run_search("some query", "api-key")

    assert "Web search failed" in result
    assert "network down" in result


def _fake_tool_call(call_id="call_1", name="web_search", arguments='{"query": "latest news"}'):
    tc = MagicMock()
    tc.id = call_id
    tc.function.name = name
    tc.function.arguments = arguments
    tc.model_dump.return_value = {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": arguments},
        "extra_content": {"google": {"thought_signature": "sig"}},
    }
    return tc


@patch("chat.run_search", return_value="1. Result (http://x.com)\n   snippet")
@patch("chat.llm_client.get_tool_calls")
def test_maybe_auto_search_appends_tool_messages_when_model_calls_tool(mock_get_tool_calls, mock_run_search):
    tool_call = _fake_tool_call()
    mock_get_tool_calls.return_value = MagicMock(content="", tool_calls=[tool_call])
    messages = [{"role": "user", "content": "what's today's news?"}]

    chat.maybe_auto_search(client=MagicMock(), model="gemini-3.5-flash-lite", messages=messages, tavily_key="key", max_tokens=1024)

    mock_run_search.assert_called_once_with("latest news", "key")
    assert messages[1]["role"] == "assistant"
    assert messages[1]["tool_calls"][0]["id"] == "call_1"
    assert messages[1]["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "sig"
    assert messages[2] == {
        "role": "tool",
        "name": "web_search",
        "tool_call_id": "call_1",
        "content": "1. Result (http://x.com)\n   snippet",
    }


@patch("chat.run_search")
@patch("chat.llm_client.get_tool_calls")
def test_maybe_auto_search_does_nothing_when_model_answers_directly(mock_get_tool_calls, mock_run_search):
    mock_get_tool_calls.return_value = MagicMock(content="direct answer", tool_calls=None)
    messages = [{"role": "user", "content": "what is 2+2?"}]

    chat.maybe_auto_search(client=MagicMock(), model="gemini-3.5-flash-lite", messages=messages, tavily_key="key", max_tokens=1024)

    mock_run_search.assert_not_called()
    assert len(messages) == 1
    assert mock_get_tool_calls.call_args.kwargs["force"] is False


@patch("chat.run_search", return_value="results")
@patch("chat.llm_client.get_tool_calls")
def test_maybe_auto_search_forces_tool_for_time_sensitive_query(mock_get_tool_calls, mock_run_search):
    mock_get_tool_calls.return_value = MagicMock(content="", tool_calls=[_fake_tool_call()])
    messages = [{"role": "user", "content": "what's the weather today?"}]

    chat.maybe_auto_search(client=MagicMock(), model="gemini-3.5-flash-lite", messages=messages, tavily_key="key", max_tokens=1024)

    assert mock_get_tool_calls.call_count == 1
    assert mock_get_tool_calls.call_args.kwargs["force"] is True
    mock_run_search.assert_called_once()


@patch("chat.run_search", return_value="results")
@patch("chat.llm_client.get_tool_calls")
def test_maybe_auto_search_retries_forced_when_model_refuses(mock_get_tool_calls, mock_run_search):
    refusal = MagicMock(content="Sorry, I can't access the internet.", tool_calls=None)
    grounded = MagicMock(content="", tool_calls=[_fake_tool_call()])
    mock_get_tool_calls.side_effect = [refusal, grounded]
    messages = [{"role": "user", "content": "who is the ceo of that startup"}]

    chat.maybe_auto_search(client=MagicMock(), model="gemini-3.5-flash-lite", messages=messages, tavily_key="key", max_tokens=1024)

    assert mock_get_tool_calls.call_count == 2
    assert mock_get_tool_calls.call_args_list[0].kwargs["force"] is False
    assert mock_get_tool_calls.call_args_list[1].kwargs["force"] is True
    mock_run_search.assert_called_once()


@patch("chat.run_search")
@patch("chat.llm_client.get_tool_calls")
def test_maybe_auto_search_no_retry_when_direct_answer_is_fine(mock_get_tool_calls, mock_run_search):
    mock_get_tool_calls.return_value = MagicMock(content="2 + 2 is 4.", tool_calls=None)
    messages = [{"role": "user", "content": "what is 2+2?"}]

    chat.maybe_auto_search(client=MagicMock(), model="gemini-3.5-flash-lite", messages=messages, tavily_key="key", max_tokens=1024)

    assert mock_get_tool_calls.call_count == 1
    mock_run_search.assert_not_called()


def test_exclude_active_session_removes_the_active_path():
    active, other = Path("active.json"), Path("other.json")

    result = chat.exclude_active_session([active, other], active)

    assert result == [other]


def test_exclude_active_session_leaves_list_unchanged_when_no_match():
    p1, p2 = Path("a.json"), Path("b.json")

    result = chat.exclude_active_session([p1, p2], Path("c.json"))

    assert result == [p1, p2]


def test_slash_command_completer_lists_all_commands_for_bare_slash():
    completer = chat.SlashCommandCompleter(["/exit", "/clear", "/model"])

    completions = [c.text for c in completer.get_completions(Document("/"), None)]

    assert set(completions) == {"/exit", "/clear", "/model"}


def test_slash_command_completer_narrows_by_prefix():
    completer = chat.SlashCommandCompleter(["/exit", "/clear", "/model"])

    completions = [c.text for c in completer.get_completions(Document("/mo"), None)]

    assert completions == ["/model"]


def test_slash_command_completer_no_completions_for_non_slash_text():
    completer = chat.SlashCommandCompleter(["/exit", "/clear"])

    completions = list(completer.get_completions(Document("hello"), None))

    assert completions == []


def test_slash_command_completer_no_completions_once_args_typed():
    completer = chat.SlashCommandCompleter(["/model"])

    completions = list(completer.get_completions(Document("/model foo"), None))

    assert completions == []


def test_preselect_first_completion_selects_index_zero_when_unset():
    buffer = MagicMock()
    buffer.complete_state.complete_index = None
    buffer.complete_state.completions = ["/model", "/max-tokens"]

    chat.preselect_first_completion(buffer)

    assert buffer.complete_state.complete_index == 0


def test_preselect_first_completion_leaves_explicit_selection_alone():
    buffer = MagicMock()
    buffer.complete_state.complete_index = 1
    buffer.complete_state.completions = ["/model", "/max-tokens"]

    chat.preselect_first_completion(buffer)

    assert buffer.complete_state.complete_index == 1


def test_preselect_first_completion_noop_when_no_completions_open():
    buffer = MagicMock()
    buffer.complete_state = None

    chat.preselect_first_completion(buffer)  # must not raise

    assert buffer.complete_state is None


def test_handle_enter_completes_preselected_suggestion_for_partial_command():
    buffer = MagicMock()
    buffer.document.text = "/mo"
    buffer.complete_state.completions = [MagicMock(text="/model")]
    buffer.complete_state.complete_index = 0

    chat.handle_enter(buffer, chat.SLASH_COMMANDS)

    buffer.apply_completion.assert_called_once_with(buffer.complete_state.completions[0])
    buffer.validate_and_handle.assert_not_called()


def test_handle_enter_submits_when_text_is_already_an_exact_command():
    buffer = MagicMock()
    buffer.document.text = "/exit"
    buffer.complete_state.completions = [MagicMock(text="/exit")]
    buffer.complete_state.complete_index = 0

    chat.handle_enter(buffer, chat.SLASH_COMMANDS)

    buffer.validate_and_handle.assert_called_once()
    buffer.apply_completion.assert_not_called()


def test_handle_enter_submits_normally_for_non_slash_text():
    buffer = MagicMock()
    buffer.document.text = "hello there"
    buffer.complete_state = None

    chat.handle_enter(buffer, chat.SLASH_COMMANDS)

    buffer.validate_and_handle.assert_called_once()


def test_request_file_permission_skips_prompt_when_already_allowed():
    proceed, new_flag = chat.request_file_permission(True)

    assert proceed is True
    assert new_flag is True


@patch("builtins.input", return_value="1")
def test_request_file_permission_allow_once_does_not_set_session_flag(mock_input):
    proceed, new_flag = chat.request_file_permission(False)

    assert proceed is True
    assert new_flag is False


@patch("builtins.input", return_value="2")
def test_request_file_permission_allow_session_sets_flag(mock_input):
    proceed, new_flag = chat.request_file_permission(False)

    assert proceed is True
    assert new_flag is True


@patch("builtins.input", return_value="3")
def test_request_file_permission_deny(mock_input):
    proceed, new_flag = chat.request_file_permission(False)

    assert proceed is False
    assert new_flag is False


@patch("builtins.input", return_value="anything else")
def test_request_file_permission_unrecognized_input_denies(mock_input):
    proceed, new_flag = chat.request_file_permission(False)

    assert proceed is False
    assert new_flag is False


def test_path_aware_completer_delegates_to_path_completion_for_read():
    completer = chat.PathAwareCompleter(["/exit", "/read"])

    with patch.object(completer.file_completer, "get_completions", return_value=iter([])) as mock_get:
        list(completer.get_completions(Document("/read some/pa"), None))

    mock_get.assert_called_once()
    sub_document = mock_get.call_args[0][0]
    assert sub_document.text == "some/pa"


def test_path_aware_completer_delegates_to_dir_only_completion_for_ls():
    completer = chat.PathAwareCompleter(["/exit", "/ls"])

    with patch.object(completer.dir_completer, "get_completions", return_value=iter([])) as mock_get:
        list(completer.get_completions(Document("/ls sub"), None))

    mock_get.assert_called_once()
    sub_document = mock_get.call_args[0][0]
    assert sub_document.text == "sub"


def test_path_aware_completer_falls_back_to_slash_commands():
    completer = chat.PathAwareCompleter(["/exit", "/model"])

    completions = [c.text for c in completer.get_completions(Document("/mo"), None)]

    assert completions == ["/model"]


def test_main_names_terminal_tab_and_releases_it_on_exit(monkeypatch):
    titles = []
    monkeypatch.setattr(chat, "parse_args", lambda: None)
    monkeypatch.setattr(chat, "set_tab_title", titles.append)

    def fail(args):
        assert titles == ["TerminalChat"]
        raise RuntimeError("boom")

    monkeypatch.setattr(chat, "run_repl", fail)
    with pytest.raises(RuntimeError):
        chat.main()
    assert titles == ["TerminalChat", ""]


def test_set_tab_title_writes_and_flushes_the_title_sequence():
    buffer = io.StringIO()
    output = Vt100_Output(buffer, lambda: Size(rows=24, columns=80), term="xterm")
    with create_app_session(output=output):
        chat.set_tab_title("TerminalChat")
        assert buffer.getvalue() == "\x1b]2;TerminalChat\x07"
        chat.set_tab_title("")
    assert buffer.getvalue().endswith("\x1b]2;\x07")


@pytest.mark.parametrize("command", ["/cls", "/clear"])
def test_cls_and_clear_clear_window_and_keep_context(command):
    sent = []

    def fake_reply(client, model, messages, max_tokens, style):
        sent.append([m["content"] for m in messages])
        return "reply"

    with patch.object(chat.config, "get_credentials", return_value={"GEMINI_API_KEY": "g", "TAVILY_API_KEY": "t"}), \
         patch.object(chat.llm_client, "make_client"), \
         patch.object(chat.history, "start_session"), \
         patch.object(chat.history, "append_turn"), \
         patch.object(chat, "PromptSession") as session_cls, \
         patch.object(chat, "maybe_auto_search"), \
         patch.object(chat, "stream_reply", side_effect=fake_reply), \
         patch.object(chat.os, "system") as system:
        session_cls.return_value.prompt.side_effect = ["first", command, "second", "/exit"]
        chat.run_repl(MagicMock(model="m", max_tokens=10, style="norm"))

    system.assert_called_once_with("cls" if chat.os.name == "nt" else "clear")
    assert sent[-1] == ["first", "reply", "second"]
