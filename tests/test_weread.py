import io
import json
import os
from itertools import cycle
from unittest.mock import Mock, patch

import pytest

from bookrefine.scripts.weread import auth, cli, client

KEY = "wrk-" + "fixture"


@pytest.fixture(autouse=True)
def fake_native_binary(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, "native_binary", lambda _: tmp_path / "keychain")


def test_keychain_lifecycle_and_environment_precedence():
    with patch.dict(os.environ, {}, clear=True), patch.object(auth.subprocess, "run") as run:
        run.return_value.returncode = 0
        auth.save_key(KEY)
        assert run.call_args.kwargs["input"] == KEY.encode()
        assert KEY not in run.call_args.args[0]
        run.return_value.stdout = KEY.encode()
        assert auth.read_key() == KEY
        auth.clear_key()
        assert run.call_args.args[0][-1] == "clear"
        os.environ["WEREAD_API_KEY"] = KEY + "2"
        run.reset_mock()
        assert auth.read_key() == KEY + "2"
        run.assert_not_called()


def test_invalid_key_and_keychain_failure_are_safe():
    with patch.object(auth.subprocess, "run", side_effect=OSError(KEY)):
        for value in (KEY + "\n", KEY):
            with pytest.raises(auth.WeReadError) as caught:
                auth.save_key(value)
            assert KEY not in str(caught.value)
            assert caught.value.__context__ is None


@pytest.mark.parametrize("status", [0, 4])
def test_auth_set_opens_native_prompt_without_passing_a_key(status, capsys):
    with patch.dict(os.environ, {}, clear=True), patch.object(auth.subprocess, "run") as run:
        run.return_value.returncode = status
        assert cli.main(["auth", "set"]) == int(status != 0)
        assert run.call_args.args[0][-1] == "prompt"
        assert run.call_args.kwargs["input"] == b""
        out, err = capsys.readouterr()
        if status:
            assert not out
            assert json.loads(err) == {"error": "API key entry cancelled.", "code": "CANCELLED", "stage": "auth"}
        else:
            assert not err
            assert json.loads(out) == {"stored": "macOS Keychain"}


def test_auth_set_preserves_injected_credential_input():
    with patch.dict(os.environ, {"WEREAD_API_KEY": KEY}, clear=True), patch.object(auth.subprocess, "run") as run:
        run.return_value.returncode = 0
        assert cli.main(["auth", "set"]) == 0
        assert run.call_args.args[0][-1] == "set"
        assert run.call_args.kwargs["input"] == KEY.encode()
        assert "WEREAD_API_KEY" not in run.call_args.kwargs["env"]


class TestGateway:
    @pytest.fixture(autouse=True)
    def gateway(self, monkeypatch):
        factory = Mock()
        monkeypatch.setattr(client.http.client, "HTTPSConnection", factory)
        self.connection = factory.return_value
        self.response = self.connection.getresponse.return_value
        self.response.status = 200
        self.response.getheader.return_value = None
        self.api = client.WeReadClient(KEY)
        self.factory = factory

    def reply(self, value):
        self.response.read1.side_effect = cycle([json.dumps(value).encode(), b""])

    def check_request(self, name, **params):
        self.factory.assert_called_with("i.weread.qq.com", timeout=15)
        method, path, body, headers = self.connection.request.call_args.args
        assert (method, path) == ("POST", "/api/agent/gateway")
        assert json.loads(body) == {"api_name": name, "skill_version": "1.0.6", **params}
        assert headers == {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}
        self.connection.set_debuglevel.assert_called_with(0)
        self.response.close.assert_called()
        self.connection.close.assert_called()

    @pytest.mark.parametrize(
        "method, path, params, data",
        [
            ("book", "/book/info", {"bookId": "123"}, {"title": "三体"}),
        ],
    )
    def test_book_details_preserve_fields(self, method, path, params, data):
        self.reply(data)
        assert getattr(self.api, method)(*params.values()) == data
        self.check_request(path, **params)

    @pytest.mark.parametrize(
        "method, args, path, cursor_name, items, params",
        [
            (
                "search",
                ["三体", "找三体"],
                "/store/search",
                "maxIdx",
                {"results": [{"scope": 17, "books": [{"searchIdx": 8}]}, {"books": []}]},
                {"keyword": "三体", "context": "找三体", "scope": 10},
            ),
        ],
    )
    def test_paginated_endpoints(self, method, args, path, cursor_name, items, params):
        first = {"hasMore": 1, "upgrade_info": {}, **items}
        self.reply(first)
        fetch = getattr(self.api, method)
        page = fetch(*args)
        self.check_request(path, **params)
        assert page == {"data": first, "next_cursor": 8}
        self.reply({"hasMore": 0, **items})
        assert fetch(*args, cursor=page["next_cursor"], count=2)["next_cursor"] is None
        self.check_request(path, **params, **{cursor_name: 8}, count=2)

    def test_search_overview_and_unusable_audio_continuation(self):
        data = {"sid": "session", "results": [{"scope": 17, "books": []}]}
        self.reply(data)
        assert self.api.search("k", "ctx", scope=0) == {"data": data, "next_cursor": None}
        with pytest.raises(auth.WeReadError, match="pagination flag"):
            self.api.search("k", "ctx", scope=10)
        self.reply({"hasMore": 1, "results": [{"scope": 14, "currentCount": 1}]})
        with pytest.raises(auth.WeReadError, match="pagination cursor"):
            self.api.search("k", "ctx", scope=14, count=1)

    def test_http_and_transport_errors(self):
        self.response.read1.side_effect = cycle([b"unavailable", b""])
        for status, message, code in [
            (403, "denied", "ACCESS_DENIED"),
            (401, "denied", "ACCESS_DENIED"),
            (429, "Rate limited", "RATE_LIMITED"),
            (302, "302", "REQUEST_FAILED"),
            (503, "503", "REQUEST_FAILED"),
        ]:
            self.response.status = status
            with pytest.raises(auth.WeReadError, match=message) as caught:
                self.api.book("123")
            assert caught.value.code == code
        self.response.status = 499
        self.reply({"errcode": -2003, "errlog": KEY})
        with pytest.raises(auth.WeReadError, match=r"WeRead gateway error -2003 \(HTTP 499\)\."):
            self.api.book("missing")
        self.connection.getresponse.side_effect = TimeoutError(KEY)
        with pytest.raises(auth.WeReadError, match="timed out") as caught:
            self.api.book("123")
        assert caught.value.code == "REQUEST_TIMEOUT" and KEY not in str(caught.value)
        self.connection.getresponse.side_effect = OSError(KEY)
        with pytest.raises(auth.WeReadError, match="connection failed"):
            self.api.book("123")
        assert self.connection.request.call_count == 8

    def test_oversized_request_rejected_before_connection(self):
        with pytest.raises(auth.WeReadError, match="request exceeds"):
            self.api.search("book", "x" * client.MAX_REQUEST_BYTES)
        self.factory.assert_not_called()

    def test_response_reading_stops_after_elapsed_budget(self, monkeypatch):
        clock = [0.0]
        monkeypatch.setattr(client, "monotonic", lambda: clock[0])

        def slow_read(_size):
            clock[0] = client.MAX_REQUEST_SECONDS + 1
            return b"{"

        self.response.read1.side_effect = slow_read
        with pytest.raises(auth.WeReadError, match="timed out"):
            self.api.book("123")
        self.response.close.assert_called_once()
        self.connection.close.assert_called_once()

    def test_upgrade_notice_is_nonblocking(self):
        response = {"results": [], "hasMore": 0, "upgrade_info": {"version": "fixture"}}
        self.reply(response)
        assert self.api.search("book", "Find book")["data"] == response
        assert self.connection.request.call_count == 1

    def test_oversized_content_length_rejected_before_reading(self, monkeypatch):
        monkeypatch.setattr(client, "MAX_RESPONSE_BYTES", 12)
        self.response.getheader.side_effect = {"Content-Length": "13"}.get
        with pytest.raises(auth.WeReadError, match="response exceeds"):
            self.api.book("123")
        self.response.read1.assert_not_called()
        self.response.close.assert_called_once()

    @pytest.mark.parametrize(
        "name, headers, body, error",
        (
            ("fixed", b"Content-Length: 12", b'{"books":[]}', None),
            ("fixed truncated", b"Content-Length: 3", b"{}", "Incomplete gateway response"),
            ("unknown length", b"Connection: close", b" " * 20, "response exceeds"),
            ("chunked", b"Transfer-Encoding: Chunked\r\nContent-Length: 99", b"2\r\n{}\r\n0\r\n\r\n", None),
            ("chunked truncated", b"Transfer-Encoding: chunked", b"2\r\n{}", "Incomplete gateway response"),
            ("chunked oversized", b"Transfer-Encoding: chunked", b"d\r\n" + b" " * 13, "response exceeds"),
            (
                "ambiguous length",
                b"Content-Length: 2\r\nContent-Length: 3",
                b"{}",
                "Invalid gateway Content-Length",
            ),
            (
                "unsupported coding",
                b"Transfer-Encoding: gzip, chunked",
                b"",
                "Unsupported gateway transfer encoding",
            ),
        ),
    )
    def test_response_size_limit_and_truncation(self, monkeypatch, name, headers, body, error):
        monkeypatch.setattr(client, "MAX_RESPONSE_BYTES", 12)
        socket = Mock()
        socket.makefile.return_value = io.BytesIO(b"HTTP/1.1 200 OK\r\n" + headers + b"\r\n\r\n" + body)
        response = client.http.client.HTTPResponse(socket)
        response.begin()
        self.connection.getresponse.return_value = response
        if error:
            with pytest.raises(auth.WeReadError, match=error):
                self.api.book("123")
        else:
            assert self.api.book("123") == ({"books": []} if name == "fixed" else {})
        assert response.closed

    def test_malformed_business_and_credential_echo_responses(self):
        for raw in [
            b"broken",
            b"[]",
            b'{"progress":NaN}',
            b'{"progress":1e999}',
            b'{"errcode":1,"errcode":0}',
            b'{"errcode":-17}',
            json.dumps({"books": [{"title": KEY}]}).encode(),
        ]:
            self.response.read1.side_effect = cycle([raw, b""])
            with pytest.raises(auth.WeReadError) as caught:
                self.api.book("123")
            assert KEY not in str(caught.value)

    def test_cli_json_and_exit_status(self, monkeypatch, capsys):
        monkeypatch.setenv("WEREAD_API_KEY", KEY)
        for args, response, expected, status in [
            (
                ["auth", "verify"],
                {"hasMore": 0, "results": []},
                {"verified": True},
                0,
            ),
            (["book", "123"], {"title": "三体"}, {"title": "三体"}, 0),
            (
                ["book", "123"],
                {"errcode": -1, "errmsg": KEY},
                {"error": "WeRead gateway error -1 (HTTP 200).", "code": "REQUEST_FAILED", "stage": "book"},
                1,
            ),
            (
                ["search", "三体", "--context", "找电子书"],
                {"hasMore": 0, "results": []},
                {"data": {"hasMore": 0, "results": []}, "next_cursor": None},
                0,
            ),
        ]:
            self.reply(response)
            assert cli.main(args) == status
            out, err = capsys.readouterr()
            assert json.loads(err if status else out) == expected
            if args[0] == "auth":
                self.check_request(
                    "/store/search", keyword="book", context="Verify book search access", scope=10, count=1
                )
            elif args[0] == "search":
                self.check_request("/store/search", keyword="三体", context="找电子书", scope=10)
        with pytest.raises(SystemExit) as caught:
            cli.main(["auth", "set", KEY])
        assert caught.value.code == 2
        assert KEY not in json.loads(capsys.readouterr().err)["error"]

    def test_network_failure_before_response(self):
        self.connection.request.side_effect = ValueError(KEY)
        with pytest.raises(auth.WeReadError, match="Invalid gateway request") as caught:
            self.api.book("123")
        assert caught.value.__context__ is None
        self.connection.close.assert_called_once()
        self.connection.getresponse.assert_not_called()

    def test_invalid_parameters_do_not_send_requests(self):
        for args in [(None, "ctx"), ("k", []), ("k", " "), ("k", "ctx", False), ("k", "ctx", 10.0)]:
            with pytest.raises(auth.WeReadError):
                self.api.search(*args)
        for value in [True, -1, 2.5, "1"]:
            with pytest.raises(auth.WeReadError):
                self.api.search("k", "ctx", cursor=value)
            with pytest.raises(auth.WeReadError):
                self.api.search("k", "ctx", count=value)
        with pytest.raises(auth.WeReadError):
            self.api.search("k", "ctx", count=0)
        with pytest.raises(auth.WeReadError):
            self.api.book(None)
        self.factory.assert_not_called()

    @pytest.mark.parametrize("results", [[None], ["invalid"], [1]])
    def test_malformed_terminal_page_is_rejected(self, results):
        self.reply({"hasMore": 0, "results": results})
        with pytest.raises(auth.WeReadError, match="Invalid gateway page contents"):
            self.api.search("k", "ctx")

    def test_oversized_search_rejected_before_serialization(self, monkeypatch):
        def unexpected(*_args, **_kwargs):
            pytest.fail("Oversized search should not be serialized")

        monkeypatch.setattr(client.json, "dumps", unexpected)
        with pytest.raises(auth.WeReadError, match="request exceeds"):
            self.api.search("book", "x" * client.MAX_REQUEST_BYTES)
        self.factory.assert_not_called()

    def test_malformed_page_flags_and_cursors(self):
        for flag in [False, 1.0, "1", 2]:
            self.reply({"hasMore": flag, "results": [{"books": [{"searchIdx": 2}]}]})
            with pytest.raises(auth.WeReadError):
                self.api.search("k", "ctx")
        for cursor in [False, 0, -1, 1.0, "2"]:
            self.reply({"hasMore": 1, "results": [{"books": [{"searchIdx": cursor}]}]})
            with pytest.raises(auth.WeReadError):
                self.api.search("k", "ctx")
        self.reply({"hasMore": 1, "results": [{"books": [{"searchIdx": 1}]}]})
        with pytest.raises(auth.WeReadError, match="backwards"):
            self.api.search("k", "ctx", cursor=3)

    def test_pagination_history_stays_local_and_rejects_loops(self, monkeypatch, capsys):
        for history in ([True], [-1], "123"):
            with pytest.raises(auth.WeReadError, match="Cursor history"):
                self.api.search("k", "ctx", cursor=8, seen_cursors=history)
        with pytest.raises(auth.WeReadError, match="already appears"):
            self.api.search("k", "ctx", cursor=8, seen_cursors=[8])
        self.factory.assert_not_called()
        self.reply({"hasMore": 1, "results": [{"books": [{"searchIdx": 9}]}]})
        monkeypatch.setenv("WEREAD_API_KEY", KEY)
        assert cli.main(["search", "k", "--context", "ctx", "--cursor", "8", "--seen-cursor", "3"]) == 0
        assert json.loads(capsys.readouterr().out)["next_cursor"] == 9
        self.check_request("/store/search", keyword="k", context="ctx", scope=10, maxIdx=8)

    def test_cli_hidden_input_unavailable(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(auth.getpass, "getpass", side_effect=auth.getpass.GetPassWarning),
            patch.object(auth, "save_key") as save,
        ):
            assert cli.main(["auth", "set", "--terminal"]) == 1
            save.assert_not_called()
