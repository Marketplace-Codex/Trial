import html
import cgi
import re
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Iterable

ASIN_RE = re.compile(r"\b([A-Z0-9]{10})\b", re.IGNORECASE)
BSR_PATTERNS = [
    re.compile(r"Best Sellers Rank\s*#([\d,]+)", re.IGNORECASE),
    re.compile(r"#([\d,]+)\s+in\s+", re.IGNORECASE),
]
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


@dataclass
class ASINResult:
    input_value: str
    asin: str | None
    bsr: str | None
    status: str


def extract_asin(value: str) -> str | None:
    value = value.strip()
    if not value:
        return None

    if len(value) == 10 and ASIN_RE.fullmatch(value):
        return value.upper()

    parsed = urllib.parse.urlparse(value)
    if parsed.netloc:
        path_match = re.search(r"/(?:dp|gp/product|product)/([A-Z0-9]{10})", parsed.path, re.IGNORECASE)
        if path_match:
            return path_match.group(1).upper()

    match = ASIN_RE.search(value)
    return match.group(1).upper() if match else None


def parse_bsr(page_text: str) -> str | None:
    normalized = re.sub(r"\s+", " ", page_text)
    for pattern in BSR_PATTERNS:
        match = pattern.search(normalized)
        if match:
            return f"#{match.group(1)}"
    return None


def fetch_bsr_for_asin(asin: str, timeout: int = 20) -> tuple[str | None, str]:
    req = urllib.request.Request(f"https://www.amazon.com/dp/{asin}", headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            if response.status != 200:
                return None, f"HTTP {response.status}"
            html_text = response.read().decode("utf-8", errors="ignore")
    except urllib.error.HTTPError as exc:
        return None, f"HTTP {exc.code}"
    except urllib.error.URLError as exc:
        return None, f"Request failed: {exc.reason}"

    bsr = parse_bsr(html_text)
    if not bsr:
        return None, "BSR not found"
    return bsr, "OK"


def parse_input_lines(lines: Iterable[str]) -> list[str]:
    values: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        for part in re.split(r"[,\t]", stripped):
            item = part.strip()
            if item:
                values.append(item)
    return values


def process_bulk_inputs(raw_values: list[str]) -> list[ASINResult]:
    extracted: list[tuple[str, str | None]] = [(value, extract_asin(value)) for value in raw_values]
    results: list[ASINResult] = []

    unique_asins = sorted({asin for _, asin in extracted if asin})
    bsr_lookup: dict[str, tuple[str | None, str]] = {}

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(fetch_bsr_for_asin, asin): asin for asin in unique_asins}
        for future in as_completed(futures):
            asin = futures[future]
            bsr_lookup[asin] = future.result()

    for original, asin in extracted:
        if not asin:
            results.append(ASINResult(original, None, None, "Invalid ASIN or Amazon URL"))
            continue
        bsr, status = bsr_lookup.get(asin, (None, "Lookup failed"))
        results.append(ASINResult(original, asin, bsr, status))
    return results


def render_page(results: list[ASINResult] | None = None) -> str:
    rows = ""
    if results:
        for row in results:
            rows += (
                "<tr>"
                f"<td>{html.escape(row.input_value)}</td>"
                f"<td>{html.escape(row.asin or '-')}</td>"
                f"<td>{html.escape(row.bsr or '-')}</td>"
                f"<td>{html.escape(row.status)}</td>"
                "</tr>"
            )

    result_block = ""
    if rows:
        result_block = f"""
        <section class=\"card\">
          <h2>Results</h2>
          <div class=\"table-wrap\">
            <table>
              <thead>
                <tr><th>Input</th><th>ASIN</th><th>BSR</th><th>Status</th></tr>
              </thead>
              <tbody>{rows}</tbody>
            </table>
          </div>
        </section>
        """

    return f"""<!doctype html>
<html lang=\"en\">
<head>
<meta charset=\"UTF-8\" />
<meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />
<title>Amazon ASIN to BSR Dashboard</title>
<link rel=\"stylesheet\" href=\"/static/style.css\" />
</head>
<body>
<main class=\"container\">
<h1>Amazon ASIN → BSR Dashboard</h1>
<p class=\"subtitle\">Upload a CSV/TXT file or paste ASINs/Amazon product links (one per line or comma-separated).</p>
<form method=\"post\" enctype=\"multipart/form-data\" class=\"card\">
<label for=\"input_text\">Paste ASINs/links</label>
<textarea name=\"input_text\" id=\"input_text\" rows=\"7\" placeholder=\"B07PGL2ZSL&#10;https://www.amazon.com/dp/B08N5WRWNW\"></textarea>
<label for=\"input_file\">Or upload file (.csv, .txt)</label>
<input type=\"file\" id=\"input_file\" name=\"input_file\" accept=\".csv,.txt\" />
<button type=\"submit\">Fetch BSR</button>
</form>
{result_block}
</main>
</body>
</html>"""


class AppHandler(BaseHTTPRequestHandler):
    def _send_html(self, html_body: str, status: int = 200) -> None:
        body = html_body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_css(self, css_text: str) -> None:
        body = css_text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/css; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path

        if path == "/":
            self._send_html(render_page())
            return
        if path == "/health":
            self._send_html("ok")
            return
        if path == "/static/style.css":
            css_path = Path("static/style.css")
            self._send_css(css_path.read_text(encoding="utf-8"))
            return

        # If user lands on an unknown route in the browser, show dashboard instead
        # of a raw 404 message to keep the app usable.
        self._send_html(render_page(), status=200)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if path != "/":
            self.send_error(404)
            return

        content_type = self.headers.get("Content-Type", "")
        values: list[str] = []

        if "multipart/form-data" in content_type:
            form = cgi.FieldStorage(
                fp=self.rfile,
                headers=self.headers,
                environ={"REQUEST_METHOD": "POST", "CONTENT_TYPE": content_type},
            )
            input_text = form.getvalue("input_text", "")
            values.extend(parse_input_lines(str(input_text).splitlines()))

            input_file = form["input_file"] if "input_file" in form else None
            if input_file is not None and getattr(input_file, "file", None):
                content = input_file.file.read().decode("utf-8", errors="ignore")
                values.extend(parse_input_lines(content.splitlines()))
        else:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8", errors="ignore")
            form = urllib.parse.parse_qs(body)
            input_text = form.get("input_text", [""])[0]
            values.extend(parse_input_lines(input_text.splitlines()))

        results = process_bulk_inputs(values)
        self._send_html(render_page(results))


def run():
    server = HTTPServer(("0.0.0.0", 8000), AppHandler)
    print("Serving on http://0.0.0.0:8000")
    server.serve_forever()


if __name__ == "__main__":
    run()
