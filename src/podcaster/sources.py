"""Turn one source file into text. pipeline.py picks the files and marks and caps the result.

Text (.md, .txt) is read as is, and so is any file with a suffix not listed here, such as code. PDF pages come through pypdf with a `# page N` marker each.
HTML files go through trafilatura for the main text. A .url file holds one URL per line and is
fetched only when the caller passes a `fetch` function; by default nothing leaves the machine
and the file is listed as skipped.
"""

from __future__ import annotations

from ipaddress import IPv4Address, IPv6Address, ip_address
from pathlib import Path
from socket import gaierror, getaddrinfo
from typing import Callable
from urllib.parse import urlparse

TEXT = (".md", ".txt")
PDF = (".pdf",)
HTML = (".html", ".htm")
URLS = (".url",)
EXTENSIONS = TEXT + PDF + HTML + URLS
DEFAULT_MAX_WORDS = 20000

Fetch = Callable[[str], str]  # url -> html


def readable_file(path: Path) -> bool:
    """True for a real file this repo will read. A symlink is never one.

    `is_file()` follows the link, so one `notes.md -> ~/.ssh/id_rsa` inside a folder handed to
    --source becomes source text and, under a writer that leaves the machine, leaves with it.
    A folder is pointed at material, not curated file by file, so the link is the case to
    refuse rather than the one to trust.
    """
    return path.is_file() and not path.is_symlink()


def read_pdf(path: Path) -> str:
    from pypdf import PdfReader

    pages = []
    for n, page in enumerate(PdfReader(str(path)).pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            pages.append(f"# page {n}\n\n{text}")
    return "\n\n".join(pages)


def read_html(html: str, url: str | None = None) -> str:
    import trafilatura

    return (trafilatura.extract(html, url=url, include_comments=False, include_tables=True) or "").strip()


def check_url(url: str) -> None:
    """Refuse a URL this repo should not fetch. Raises OSError naming the reason.

    Two checks. The scheme must be http or https, so a `.url` file cannot reach `file://` or
    anything else the library would happily open. Every address the host resolves to must be
    publicly routable (see publicly_routable): this is the only outbound path in the repo, and whatever
    comes back goes into the writer's prompt and from there into a script, so a URL pointing
    at a local service would read that service's response into the episode.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise OSError(f"refusing {url}: only http and https are fetched")
    if not parsed.hostname:
        raise OSError(f"refusing {url}: no host")
    try:
        infos = getaddrinfo(parsed.hostname, None)
    except gaierror as e:
        raise OSError(f"refusing {url}: {parsed.hostname} does not resolve ({e})") from e
    for info in infos:
        address = ip_address(info[4][0].split("%", 1)[0])  # drop an IPv6 zone id such as %en0
        if not publicly_routable(address):
            raise OSError(f"refusing {url}: {parsed.hostname} resolves to {address}, not a public address")


def publicly_routable(address: IPv4Address | IPv6Address) -> bool:
    """True only for a globally routable unicast address.

    A list of private ranges always misses one: 0.0.0.0 reaches local services on macOS,
    ::ffff:127.0.0.1 is loopback wearing an IPv6 address, and 100.64.0.0/10 is carrier NAT.
    The standard library's is_global covers every special-purpose block the IANA registries
    list, so the guard asks it, after unwrapping an IPv4 address carried inside IPv6.
    """
    if isinstance(address, IPv6Address):
        inner = address.ipv4_mapped or address.sixtofour
        if inner is not None:
            address = inner
    return address.is_global and not address.is_multicast


def default_fetch(url: str) -> str:
    import trafilatura

    check_url(url)
    downloaded = trafilatura.fetch_url(url)
    if downloaded is None:
        raise OSError(f"could not fetch {url}")
    return downloaded


def read_one(path: Path, fetch: Fetch | None) -> tuple[str, list[str]]:
    """Return (text, notes). Notes are stderr lines about what was skipped."""
    suffix = path.suffix.lower()
    if suffix in TEXT:
        return path.read_text().strip(), []
    if suffix in PDF:
        return read_pdf(path), []
    if suffix in HTML:
        return read_html(path.read_text(errors="replace")), []
    if suffix not in URLS:
        # Anything else is read as text: source code, config, a plain file with no suffix.
        return path.read_text(errors="replace").strip(), []
    urls = [ln.strip() for ln in path.read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    if fetch is None:
        return "", [f"skipped {path.name}: {len(urls)} url(s); pass --fetch to allow network"]
    parts, notes = [], []
    for url in urls:
        try:
            parts.append(f"# url: {url}\n\n{read_html(fetch(url), url)}")
        except OSError as e:
            notes.append(f"skipped {url}: {e}")
    return "\n\n".join(parts), notes
