import base64
import binascii
import json
import os
import re
from urllib.parse import urlparse
from integuru.models.request import Request
from typing import Tuple, Dict, Optional, Any, List

excluded_keywords = (
    "google",
    "taboola",
    "datadog",
    "sentry",
    # "relic"
)

browser_identity_headers = (
    "sec-ch-ua",
    "user-agent",
)

excluded_header_keywords = (
    "cookie",
    "sec-",
    "accept",
    "user-agent",
    "referer",
    "relic",
    "sentry",
    "datadog",
    "amplitude",
    "mixpanel",
    "segment",
    "heap",
    "hotjar",
    "fullstory",
    "pendo",
    "optimizely",
    "adobe",
    "analytics",
    "tracking",
    "telemetry",
    "clarity",  # Microsoft Clarity
    "matomo",
    "plausible",
)

def format_request(har_request: Dict[str, Any]) -> Request:
    """
    Formats a HAR request into a Request object.
    """
    method = har_request.get("method", "GET")
    url = har_request.get("url", "")

    # Store headers as a dictionary, excluding headers containing excluded keywords
    headers = {
        header.get("name", ""): header.get("value", "")
        for header in har_request.get("headers", [])
        # HTTP/2 pseudo-headers (:authority, :path, ...) are not real headers
        if not header.get("name", "").startswith(":")
        and not any(keyword.lower() in header.get("name", "").lower()
                  for keyword in excluded_header_keywords)
    }

    query_params_list = har_request.get("queryString", [])
    query_params = {param["name"]: param["value"] for param in query_params_list} if query_params_list else None

    post_data = har_request.get("postData", {})
    body = post_data.get("text") if post_data else None

    # Try to parse body as JSON if Content-Type is application/json
    if body:
        headers_lower = {k.lower(): v for k, v in headers.items()}
        content_type = headers_lower.get('content-type')
        if content_type and 'application/json' in content_type.lower():
            try:
                body = json.loads(body)
            except json.JSONDecodeError:
                pass  # Keep body as is if not valid JSON

    return Request(
        method=method,
        url=url,
        headers=headers, 
        query_params=query_params,
        body=body
    )


LIVE_STREAM_LABEL = " (live stream)"


def decode_content_text(content: Dict[str, Any]) -> str:
    """
    Returns the response body as text, decoding base64 bodies (common for
    streamed and binary-ish responses in HAR files).
    """
    text = content.get("text", "") or ""
    if text and content.get("encoding") == "base64":
        try:
            return base64.b64decode(text).decode("utf-8", "replace")
        except (binascii.Error, ValueError):
            return text
    return text


def is_event_stream(mime_type: str) -> bool:
    return "text/event-stream" in (mime_type or "").lower()


def parse_event_stream(text: str) -> List[Dict[str, str]]:
    """
    Parses a Server-Sent Events body into a list of {"event", "data"} dicts.
    Multi-line data fields are joined with newlines, per the SSE spec.
    """
    events = []
    for block in re.split(r"\r?\n\r?\n", text or ""):
        event_name, data_lines = "message", []
        for line in block.splitlines():
            if line.startswith(":"):
                continue
            field, _, value = line.partition(":")
            value = value[1:] if value.startswith(" ") else value
            if field == "event":
                event_name = value
            elif field == "data":
                data_lines.append(value)
        if data_lines:
            events.append({"event": event_name, "data": "\n".join(data_lines)})
    return events


def websocket_frames_text(entry: Dict[str, Any]) -> str:
    """
    Joins the text of WebSocket frames recorded by Chrome DevTools-style HARs
    (entry["_webSocketMessages"]). Binary (opcode 2) frames are skipped.
    """
    frames = entry.get("_webSocketMessages") or []
    return "\n".join(
        f"{frame.get('type', '')}: {frame.get('data', '')}"
        for frame in frames
        if frame.get("opcode", 1) == 1
    )


def summarize_live_stream(entry: Dict[str, Any], max_len: int = 200) -> Optional[str]:
    """
    One-line summary of a live stream (SSE or WebSocket) so the LLM can tell
    what the stream did, instead of a meaningless 30-char prefix.
    Returns None when the entry is not a live stream.
    """
    content = entry.get("response", {}).get("content", {})
    frames = entry.get("_webSocketMessages")
    if frames:
        sent = sum(1 for f in frames if f.get("type") == "send")
        received = sum(1 for f in frames if f.get("type") == "receive")
        first_text = next((f.get("data", "") for f in frames if f.get("opcode", 1) == 1), "")
        summary = f"WebSocket: {sent} sent / {received} received; first frame: {first_text}"
        return summary[:max_len]
    if is_event_stream(content.get("mimeType", "")):
        events = parse_event_stream(decode_content_text(content))
        if not events:
            return "SSE: no events"
        counts: Dict[str, int] = {}
        for event in events:
            counts[event["event"]] = counts.get(event["event"], 0) + 1
        names = ", ".join(f"{name} x{count}" for name, count in counts.items())
        summary = f"SSE events: {names}; last: {events[-1]['data']}"
        return summary[:max_len]
    return None


def format_response(har_response: Dict[str, Any], entry: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """
    Extracts and returns the content text and content type from a HAR response.
    Base64 bodies are decoded, and WebSocket frames (if the entry has any) are
    appended so dependency search can find values carried over the socket.
    """
    content = har_response.get("content", {})
    text = decode_content_text(content)
    mime_type = content.get("mimeType", "")
    if entry and entry.get("_webSocketMessages"):
        frames = websocket_frames_text(entry)
        text = f"{text}\n{frames}" if text else frames
        mime_type = mime_type or "websocket"
    return {
        "text": text,
        "type": mime_type
    }


def parse_har_file(har_file_path: str) -> Dict[Request, Dict[str, str]]:
    """
    Parses the HAR file and returns a dictionary mapping Request objects to response dictionaries.
    """
    req_res_dict = {}

    with open(har_file_path, 'r', encoding='utf-8') as file:
        har_data = json.load(file)

    entries = har_data.get("log", {}).get("entries", [])

    for entry in entries:
        request_data = entry.get("request", {})
        response_data = entry.get("response", {})

        formatted_request = format_request(request_data)
        response_dict = format_response(response_data, entry)

        req_res_dict[formatted_request] = response_dict

    return req_res_dict


def build_url_to_req_res_map(req_res_dict: Dict[Request, Dict[str, str]]) -> Dict[str, Dict[str, Any]]:
    """
    Builds a dictionary mapping URLs to {'request': formatted_request, 'response': response_dict}
    """
    url_to_req_res_dict = {}

    for request, response in req_res_dict.items():
        url = request.url
        # If multiple requests to the same URL, you can choose to overwrite or store all
        url_to_req_res_dict[url] = {
            'request': request,
            'response': response
        }

    return url_to_req_res_dict


def get_har_urls(har_file_path: str) -> List[Tuple[str, str, str, str]]:
    """
    Extracts and returns a list of tuples containing method, URL, response format, and response preview
    from a HAR file, excluding certain file types and keywords.
    """
    # List to store tuples of URLs, request methods, response file formats, and response preview
    urls_with_details = []

    # Define a tuple of file extensions to exclude
    excluded_extensions = (
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".svg",
        ".ico",  # Image files
        ".css",  # Stylesheets
        # ".js",
        # ".map",  # JavaScript files
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".eot",  # Font files
        ".mp3",
        ".mp4",
        ".wav",
        ".avi",
        ".mov",
        ".flv",
        ".wmv",
        ".webm",  # Media files
        # ".pdf",
        # ".zip",
        ".rar",
        ".7z",
        ".tar",
        ".gz",
        ".exe",
        ".dmg",  # Other non-text files
    )

    # Read the HAR file
    with open(har_file_path, "r", encoding="utf-8") as file:
        har_data = json.load(file)

    # Extract entries from the HAR data
    entries = har_data.get("log", {}).get("entries", [])   
    for entry in entries:
        request = entry.get("request", {})
        response = entry.get("response", {})
        url = request.get("url")
        method = request.get("method", "GET")  # Default to 'GET' if method is missing
        response_format = response.get("content", {}).get("mimeType", "")
        stream_summary = summarize_live_stream(entry)
        if stream_summary is not None:
            response_format = (response_format or "websocket") + LIVE_STREAM_LABEL
            response_preview = stream_summary
        else:
            response_text = decode_content_text(response.get("content", {}))
            response_preview = response_text[:30] if response_text else ""

        if url:
            parsed_url = urlparse(url)
            path = parsed_url.path.lower()

            _, extension = os.path.splitext(path)

            request_text = url.lower()

            headers = request.get("headers", [])
            for header in headers:
                # Skip browser-identity headers: real Chrome sends
                # sec-ch-ua: "Google Chrome" on every request, which would
                # match the "google" keyword and drop the whole capture.
                if header.get("name", "").lower().startswith(browser_identity_headers):
                    continue
                request_text += header.get("name", "").lower()
                request_text += header.get("value", "").lower()

            postData = request.get("postData", {}).get("text", "").lower()
            request_text += postData

            # Exclude URLs with the specified extensions or if keywords are in the request
            # this is done to reduce the number of requests we send to the LLM
            if extension not in excluded_extensions and not any(
                keyword.lower() in request_text for keyword in excluded_keywords
            ):
                urls_with_details.append((method, url, response_format, response_preview))

    return urls_with_details
    

def parse_cookie_file_to_dict(cookie_file_path: str) -> Dict[str, Dict[str, Any]]:
    """
    Parses a JSON cookie file and returns a dictionary of cookie data.
    """
    parsed_data = {}

    with open(cookie_file_path, "r") as file:
        cookies = json.load(file)  

    for cookie in cookies:
        name = cookie.get("name")
        value = cookie.get("value")
        domain = cookie.get("domain")
        path = cookie.get("path")

        if name:
            parsed_data[name] = {
                "value": value,
                "domain": domain,
                "path": path,
                "expires": cookie.get("expires"),
                "httpOnly": cookie.get("httpOnly"),
                "secure": cookie.get("secure"),
                "sameSite": cookie.get("sameSite"),
            }

    return parsed_data
