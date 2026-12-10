import base64
import json
import os
import tempfile
import unittest

from integuru.util.har_processing import (
    decode_content_text,
    format_request,
    format_response,
    get_har_urls,
    parse_event_stream,
    parse_har_file,
    summarize_live_stream,
)

SSE_BODY = (
    "event: progress\ndata: Checking bookings...\n\n"
    'event: reservations\ndata: {"total": 2, "id": "cr_res_123"}\n\n'
    "event: done\ndata: Login complete\n\n"
)


def _entry(url, mime, text="", encoding=None, ws_frames=None, status=200):
    content = {"mimeType": mime, "text": text}
    if encoding:
        content["encoding"] = encoding
    entry = {
        "request": {"method": "GET", "url": url, "headers": [], "queryString": []},
        "response": {"status": status, "content": content},
    }
    if ws_frames is not None:
        entry["_webSocketMessages"] = ws_frames
    return entry


class TestEventStreamParsing(unittest.TestCase):
    def test_parses_named_events(self):
        events = parse_event_stream(SSE_BODY)
        self.assertEqual([e["event"] for e in events], ["progress", "reservations", "done"])
        self.assertEqual(events[-1]["data"], "Login complete")

    def test_default_event_name_comments_and_multiline_data(self):
        events = parse_event_stream(": keepalive\n\ndata: a\ndata: b\n\n")
        self.assertEqual(events, [{"event": "message", "data": "a\nb"}])

    def test_crlf_separators(self):
        events = parse_event_stream("event: x\r\ndata: 1\r\n\r\nevent: y\r\ndata: 2\r\n\r\n")
        self.assertEqual([e["event"] for e in events], ["x", "y"])


class TestDecoding(unittest.TestCase):
    def test_base64_body_is_decoded(self):
        encoded = base64.b64encode(b'{"token": "abc"}').decode()
        self.assertEqual(decode_content_text({"text": encoded, "encoding": "base64"}), '{"token": "abc"}')

    def test_plain_body_unchanged(self):
        self.assertEqual(decode_content_text({"text": "hello"}), "hello")


class TestLiveStreamSummary(unittest.TestCase):
    def test_sse_summary(self):
        summary = summarize_live_stream(_entry("https://x/stream", "text/event-stream", SSE_BODY))
        self.assertIn("progress x1", summary)
        self.assertIn("done x1", summary)
        self.assertIn("last: Login complete", summary)

    def test_websocket_summary(self):
        frames = [
            {"type": "send", "opcode": 1, "data": '{"op": "subscribe"}'},
            {"type": "receive", "opcode": 1, "data": '{"status": "ok"}'},
            {"type": "receive", "opcode": 2, "data": "AAEC"},
        ]
        summary = summarize_live_stream(_entry("wss://x/ws", "", ws_frames=frames, status=101))
        self.assertIn("1 sent / 2 received", summary)
        self.assertIn("subscribe", summary)

    def test_regular_json_is_not_a_stream(self):
        self.assertIsNone(summarize_live_stream(_entry("https://x/api", "application/json", "{}")))


class TestHarIntegration(unittest.TestCase):
    def setUp(self):
        frames = [{"type": "receive", "opcode": 1, "data": '{"session_id": "ws-secret-42"}'}]
        har = {"log": {"entries": [
            _entry("https://x/", "text/html", "<html></html>"),
            _entry("https://x/sync-stream", "text/event-stream", SSE_BODY),
            _entry("https://x/b64", "application/json",
                   base64.b64encode(b'{"token": "tok-99"}').decode(), encoding="base64"),
            _entry("wss://x/ws", "", ws_frames=frames, status=101),
        ]}}
        fd, self.path = tempfile.mkstemp(suffix=".har")
        with os.fdopen(fd, "w") as f:
            json.dump(har, f)

    def tearDown(self):
        os.remove(self.path)

    def test_get_har_urls_labels_streams(self):
        rows = {url: (fmt, preview) for _, url, fmt, preview in get_har_urls(self.path)}
        fmt, preview = rows["https://x/sync-stream"]
        self.assertEqual(fmt, "text/event-stream (live stream)")
        self.assertIn("done x1", preview)
        self.assertEqual(rows["wss://x/ws"][0], "websocket (live stream)")
        self.assertEqual(rows["https://x/b64"][1], '{"token": "tok-99"}')
        self.assertEqual(rows["https://x/"][0], "text/html")

    def test_chrome_identity_headers_do_not_trigger_keyword_filter(self):
        entry = _entry("https://x/api", "application/json", "{}")
        entry["request"]["headers"] = [
            {"name": "sec-ch-ua", "value": '"Google Chrome";v="143"'},
            {"name": "User-Agent", "value": "Mozilla/5.0 Google"},
        ]
        tracker = _entry("https://www.google-analytics.com/collect", "text/plain", "")
        fd, path = tempfile.mkstemp(suffix=".har")
        with os.fdopen(fd, "w") as f:
            json.dump({"log": {"entries": [entry, tracker]}}, f)
        try:
            urls = [url for _, url, _, _ in get_har_urls(path)]
        finally:
            os.remove(path)
        self.assertEqual(urls, ["https://x/api"])

    def test_parse_har_file_exposes_searchable_stream_text(self):
        texts = [r["text"] for r in parse_har_file(self.path).values()]
        self.assertTrue(any("cr_res_123" in t for t in texts))   # SSE payload
        self.assertTrue(any("tok-99" in t for t in texts))       # base64 decoded
        self.assertTrue(any("ws-secret-42" in t for t in texts)) # WebSocket frame

    def test_http2_pseudo_headers_are_dropped(self):
        request = format_request({
            "method": "GET", "url": "https://x/a",
            "headers": [{"name": ":authority", "value": "x"}, {"name": ":path", "value": "/a"},
                        {"name": "priority", "value": "u=1"}],
        })
        self.assertEqual(request.headers, {"priority": "u=1"})

    def test_format_response_without_entry_is_backward_compatible(self):
        self.assertEqual(format_response({"content": {"mimeType": "text/plain", "text": "hi"}}),
                         {"text": "hi", "type": "text/plain"})


if __name__ == "__main__":
    unittest.main()
