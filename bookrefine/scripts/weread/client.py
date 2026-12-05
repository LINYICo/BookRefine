"""Small synchronous client for the documented read-only gateway operations."""

import http.client
import json
from contextlib import closing
from math import isfinite
from time import monotonic

from .auth import WeReadError, checked_key

HOST = "i.weread.qq.com"
PATH = "/api/agent/gateway"
SKILL_VERSION = "1.0.6"
SEARCH_SCOPES = (0, 6, 10, 14, 16)
MAX_RESPONSE_BYTES = 8 * 1024**2
MAX_REQUEST_BYTES = 64 * 1024
MAX_REQUEST_SECONDS = 45
READ_CHUNK_BYTES = 64 * 1024


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate gateway JSON key")
        result[key] = value
    return result


def _check_response_values(value: object, key: str) -> None:
    """Check credentials and numeric validity without serializing the whole response again."""
    if isinstance(value, str):
        if key in value:
            raise WeReadError("Invalid gateway response.")
    elif isinstance(value, float):
        if not isfinite(value):
            raise ValueError("Nonfinite gateway JSON number")
    elif isinstance(value, list):
        for item in value:
            _check_response_values(item, key)
    elif isinstance(value, dict):
        for name, item in value.items():
            if key in name:
                raise WeReadError("Invalid gateway response.")
            _check_response_values(item, key)


class WeReadClient:
    def __init__(self, api_key: str):
        self._key = checked_key(api_key)

    def _request(self, api_name, **params):
        payload = {k: v for k, v in params.items() if v is not None}
        payload.update(api_name=api_name, skill_version=SKILL_VERSION)
        try:
            body = json.dumps(payload, allow_nan=False)
        except TypeError, ValueError, RecursionError:
            raise WeReadError("Invalid gateway parameters.", "INVALID_ARGUMENTS") from None
        if len(body) > MAX_REQUEST_BYTES:
            raise WeReadError("Gateway request exceeds the 64 KiB limit.", "INVALID_ARGUMENTS")
        if json.dumps(self._key)[1:-1] in body:
            raise WeReadError("Request parameters contain a credential.", "INVALID_ARGUMENTS")
        status = None
        deadline = monotonic() + MAX_REQUEST_SECONDS

        def check_deadline() -> None:
            if monotonic() >= deadline:
                raise TimeoutError("Gateway request exceeded elapsed time budget")

        try:
            with closing(http.client.HTTPSConnection(HOST, timeout=15)) as connection:
                connection.set_debuglevel(0)
                connection.request(
                    "POST", PATH, body, {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}
                )
                check_deadline()
                with closing(connection.getresponse()) as response:
                    check_deadline()
                    status = response.status
                    if status in (401, 403):
                        raise WeReadError("Authentication or access denied.", "ACCESS_DENIED")
                    if status == 429:
                        raise WeReadError("Rate limited. Try again later.", "RATE_LIMITED")
                    if status == 204 or 300 <= status < 400:
                        raise WeReadError(f"Gateway HTTP error {status}.")
                    transfer = response.getheader("Transfer-Encoding")
                    if transfer is not None and transfer.lower() != "chunked":
                        raise WeReadError("Unsupported gateway transfer encoding.")
                    declared = response.getheader("Content-Length") if transfer is None else None
                    length = None
                    if declared is not None:
                        declared = declared.strip(" \t")
                        if not (declared.isascii() and declared.isdecimal()):
                            raise WeReadError("Invalid gateway Content-Length.")
                        try:
                            length = int(declared)
                        except ValueError:
                            raise WeReadError("Invalid gateway Content-Length.") from None
                        if length > MAX_RESPONSE_BYTES:
                            raise WeReadError("Gateway response exceeds the 8 MiB limit.")
                    raw = bytearray()
                    while True:
                        check_deadline()
                        chunk = response.read1(min(READ_CHUNK_BYTES, MAX_RESPONSE_BYTES + 1 - len(raw)))
                        check_deadline()
                        if not chunk:
                            break
                        raw.extend(chunk)
                        if len(raw) > MAX_RESPONSE_BYTES:
                            raise WeReadError("Gateway response exceeds the 8 MiB limit.")
                    if length is not None and len(raw) != length:
                        raise WeReadError("Incomplete gateway response.")
            data = json.loads(raw, object_pairs_hook=_unique_object)
            if not isinstance(data, dict):
                raise WeReadError("Invalid gateway response.")
            code = data.get("errcode", 0)
            if type(code) is not int:
                raise WeReadError("Invalid gateway error code.")
            if code:
                raise WeReadError(f"WeRead gateway error {code} (HTTP {status}).")
            if status != 200:
                raise WeReadError(f"Gateway HTTP error {status}.")
            _check_response_values(data, self._key)
            check_deadline()
            return data
        except WeReadError:
            raise
        except TimeoutError:
            raise WeReadError("Gateway request timed out.", "REQUEST_TIMEOUT") from None
        except http.client.IncompleteRead:
            error = "Incomplete gateway response."
        except OSError, http.client.HTTPException:
            error = "Gateway connection failed."
        except ValueError, RecursionError:
            if status is None:
                error = "Invalid gateway request or response."
            else:
                error = "Invalid gateway JSON." if status == 200 else f"Gateway HTTP error {status}."
        raise WeReadError(error)

    def book(self, book_id):
        if not isinstance(book_id, str) or not book_id.strip():
            raise WeReadError("A book ID is required.", "INVALID_ARGUMENTS")
        return self._request("/book/info", bookId=book_id)

    def search(self, keyword, context, scope=10, count=None, cursor=None, *, seen_cursors=()):
        if (
            not all(isinstance(v, str) and v.strip() for v in (keyword, context))
            or type(scope) is not int
            or scope not in SEARCH_SCOPES
        ):
            raise WeReadError("Supply a search term, context and supported book search scope.", "INVALID_ARGUMENTS")
        if len(keyword) + len(context) > MAX_REQUEST_BYTES:
            raise WeReadError("Gateway request exceeds the 64 KiB limit.", "INVALID_ARGUMENTS")
        if (count is not None and (type(count) is not int or count < 1)) or (
            cursor is not None and (type(cursor) is not int or cursor < 0)
        ):
            raise WeReadError("Count must be positive and cursor nonnegative.", "INVALID_ARGUMENTS")
        if not isinstance(seen_cursors, (tuple, list, set, frozenset)) or any(
            type(value) is not int or value < 0 for value in seen_cursors
        ):
            raise WeReadError("Cursor history must contain nonnegative integers.", "INVALID_ARGUMENTS")
        history = set(seen_cursors)
        if cursor in history:
            raise WeReadError("Requested cursor already appears in pagination history.", "INVALID_ARGUMENTS")
        data = self._request("/store/search", count=count, maxIdx=cursor, keyword=keyword, context=context, scope=scope)
        next_cursor = None
        overview = scope == 0 and not cursor and isinstance(data.get("sid"), str) and data["sid"]
        flag = data.get("hasMore", 0 if overview else None)
        if type(flag) is not int or flag not in (0, 1):
            raise WeReadError("Invalid gateway pagination flag.")
        results = data.get("results")
        if not isinstance(results, list) or any(not isinstance(group, dict) for group in results):
            raise WeReadError("Invalid gateway page contents.")
        if flag:
            for group in reversed(results):
                books = group.get("books")
                if not books:
                    continue
                if isinstance(books, list) and isinstance(books[-1], dict):
                    next_cursor = books[-1].get("searchIdx")
                break
            if type(next_cursor) is not int or next_cursor <= 0:
                raise WeReadError("Missing or invalid gateway pagination cursor.")
            if next_cursor == cursor or next_cursor in history:
                raise WeReadError("Repeated gateway pagination cursor.")
            if cursor and next_cursor < cursor:
                raise WeReadError("Gateway pagination cursor moved backwards.")
        return {"data": data, "next_cursor": next_cursor}
