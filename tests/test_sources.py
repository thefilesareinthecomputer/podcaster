import io
import tempfile
import unittest
from contextlib import redirect_stderr
from ipaddress import ip_address, ip_network
from pathlib import Path

from podcaster import pipeline, sources

HTML = "<html><head><title>T</title></head><body><nav>menu menu</nav><article><p>The article body says one thing plainly and at some length so the extractor keeps it.</p><p>A second paragraph follows with more of the same.</p></article></body></html>"


def two_page_pdf(path: Path) -> Path:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    w = PdfWriter()
    for text in ("first page words", "second page words"):
        page = w.add_blank_page(width=200, height=200)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): w._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 10 100 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = w._add_object(stream)
    with open(path, "wb") as fh:
        w.write(fh)
    return path


class ReadSources(unittest.TestCase):
    """Each file kind through the live path: a folder resolved, then the writer input built."""

    def read(self, folder: Path, fetch=None) -> str:
        return pipeline.build_writer_input(pipeline.resolve_sources([folder]), fetch)

    def test_pdf_pages_are_marked(self):
        with tempfile.TemporaryDirectory() as d:
            two_page_pdf(Path(d) / "paper.pdf")
            text = self.read(Path(d))
        self.assertIn("<<< source: paper.pdf >>>", text)
        self.assertIn("# page 1\n\nfirst page words", text)
        self.assertIn("# page 2\n\nsecond page words", text)

    def test_html_keeps_the_article_and_drops_the_nav(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "page.html").write_text(HTML)
            text = self.read(Path(d))
        self.assertIn("article body", text)
        self.assertNotIn("menu menu", text)

    def test_url_files_are_skipped_without_fetch_and_read_with_it(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "links.url").write_text("# comment\nhttps://example.test/a\n")
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertNotIn("https://example.test/a", self.read(Path(d)))
            self.assertIn("pass --fetch", err.getvalue())
            text = self.read(Path(d), fetch=lambda url: HTML)
        self.assertIn("# url: https://example.test/a", text)
        self.assertIn("article body", text)

    def test_failed_fetch_is_noted_not_fatal(self):
        def boom(url: str) -> str:
            raise OSError("down")

        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "links.url").write_text("https://example.test/a\n")
            (Path(d) / "note.md").write_text("kept\n")
            err = io.StringIO()
            with redirect_stderr(err):
                text = self.read(Path(d), fetch=boom)
        self.assertIn("kept", text)
        self.assertIn("skipped https://example.test/a: down", err.getvalue())

    def test_text_files_concatenate_in_name_order_and_unknown_kinds_are_left_out(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "b.txt").write_text("second\n")
            (Path(d) / "a.md").write_text("first\n")
            (Path(d) / "skip.docx").write_bytes(b"x")
            self.assertEqual(
                self.read(Path(d)), "<<< source: a.md >>>\n\nfirst\n\n<<< source: b.txt >>>\n\nsecond"
            )


class FetchGuards(unittest.TestCase):
    """--fetch is the only outbound path in the repo, and what comes back enters the prompt."""

    def test_only_http_and_https_are_fetched(self):
        for url in ("file:///etc/passwd", "gopher://x/1", "ftp://example.com/a"):
            with self.assertRaises(OSError) as ctx:
                sources.check_url(url)
            self.assertIn("only http and https", str(ctx.exception))

    def test_loopback_is_refused_by_name_and_by_address(self):
        for url in ("http://127.0.0.1:8080/admin", "http://localhost:37701/search", "http://[::1]/x"):
            with self.assertRaises(OSError) as ctx:
                sources.check_url(url)
            self.assertIn("not a public address", str(ctx.exception))

    def test_every_special_purpose_block_is_refused_also_inside_ipv6(self):
        # One address per block, built from the block, so each case names the range it covers.
        # 0.0.0.0/8 reaches local services on macOS; 100.64.0.0/10 is carrier NAT; the
        # link-local block holds the cloud metadata service.
        blocks = (
            "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
            "172.16.0.0/12", "192.168.0.0/16", "224.0.0.0/4", "fc00::/7", "fe80::/10",
        )
        for block in blocks:
            address = ip_network(block)[1]
            forms = [address] if address.version == 6 else [address, ip_address(f"::ffff:{address}")]
            for form in forms:
                with self.subTest(block=block, address=str(form)):
                    self.assertFalse(sources.publicly_routable(form))

    def test_the_downloader_refuses_local_addresses_on_its_own(self):
        # The second layer: trafilatura vets the address it actually connected to, after DNS
        # and on every redirect. A loopback server here, so nothing leaves the machine; each
        # address form must come back empty even with podgen's own check_url skipped.
        import http.server
        import logging
        import threading

        import trafilatura

        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"<html><body><p>local service</p></body></html>")

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        with self.assertLogs("trafilatura", level=logging.WARNING) as logs:
            for host in ("127.0.0.1", "0.0.0.0", "[::ffff:127.0.0.1]"):
                with self.subTest(host=host):
                    self.assertIsNone(trafilatura.fetch_url(f"http://{host}:{port}/"))
        self.assertTrue(all("non-public address blocked" in line for line in logs.output))

    def test_a_public_address_is_allowed(self):
        self.assertTrue(sources.publicly_routable(ip_address("1.1.1.1")))
        self.assertTrue(sources.publicly_routable(ip_address("2606:4700:4700::1111")))

    def test_a_url_with_no_host_is_refused(self):
        with self.assertRaises(OSError):
            sources.check_url("http:///nohost")


class Symlinks(unittest.TestCase):
    def test_a_symlinked_source_is_not_read(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            link_target = root / "secret.txt"
            link_target.write_text("a private key would be here\n")
            (root / "real.md").write_text("real material\n")
            (root / "notes.md").symlink_to(link_target)
            self.assertFalse(sources.readable_file(root / "notes.md"))
            names = [p.name for p in pipeline.resolve_sources([root])]
        self.assertEqual(names, ["real.md", "secret.txt"])  # the link itself is gone

    def test_resolve_sources_skips_a_symlink_in_a_folder(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            outside = Path(d) / "outside.md"
            outside.write_text("x\n")
            inner = root / "folder"
            inner.mkdir()
            (inner / "real.md").write_text("y\n")
            (inner / "link.md").symlink_to(outside)
            names = [p.name for p in pipeline.resolve_sources([inner])]
        self.assertEqual(names, ["real.md"])


class ThroughTheWriterInput(unittest.TestCase):
    """The readers sit behind build_writer_input, so the marker contract holds for every format.

    sources.py turns each file into text; build_writer_input marks each source so the
    grounding checker can tell them apart. These tests hold the two together.
    """

    def test_a_pdf_arrives_under_its_own_marker_with_page_markers_intact(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            two_page_pdf(root / "paper.pdf")
            (root / "notes.md").write_text("plain notes\n")
            text = pipeline.build_writer_input(pipeline.resolve_sources([root]))
        self.assertIn("<<< source: notes.md >>>", text)
        self.assertIn("<<< source: paper.pdf >>>", text)
        self.assertIn("# page 1", text)
        self.assertIn("first page words", text)
        # Order follows resolve_sources, which sorts a folder by name.
        self.assertLess(text.index("notes.md"), text.index("paper.pdf"))

    def test_html_is_extracted_not_passed_through_raw(self):
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "page.html"
            page.write_text(HTML)
            text = pipeline.build_writer_input([page])
        self.assertIn("The article body says one thing plainly", text)
        self.assertNotIn("<article>", text)

    def test_a_url_file_is_not_fetched_without_fetch(self):
        with tempfile.TemporaryDirectory() as d:
            link = Path(d) / "links.url"
            link.write_text("https://example.invalid/a\n")
            err = io.StringIO()
            with redirect_stderr(err):
                text = pipeline.build_writer_input([link])
        self.assertIn("<<< source: links.url >>>", text)
        self.assertIn("pass --fetch", err.getvalue())

    def test_the_word_cap_marks_the_cut(self):
        with tempfile.TemporaryDirectory() as d:
            big = Path(d) / "big.md"
            big.write_text("word " * 300)
            err = io.StringIO()
            with redirect_stderr(err):
                text = pipeline.build_writer_input([big], max_words=100)
        self.assertIn("# truncated:", text)
        self.assertIn("cut to 100", err.getvalue())

    def test_truncation_keeps_every_marker_on_its_own_line(self):
        # Joining the input and slicing words collapses it onto one line, markers included,
        # so past the cap the grounding checker finds no markers and scores every claim
        # against undifferentiated text.
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name in ("a.md", "b.md"):
                (root / name).write_text("word " * 200)
            err = io.StringIO()
            with redirect_stderr(err):
                text = pipeline.build_writer_input(pipeline.resolve_sources([root]), max_words=150)
        markers = [ln for ln in text.splitlines() if ln.startswith("<<< source:")]
        self.assertEqual(markers, ["<<< source: a.md >>>"])
        self.assertIn("1 source(s) cut entirely", text)

    def test_a_whole_source_past_the_cap_is_named_not_silently_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name in ("a.md", "b.md", "c.md"):
                (root / name).write_text("word " * 100)
            err = io.StringIO()
            with redirect_stderr(err):
                pipeline.build_writer_input(pipeline.resolve_sources([root]), max_words=100)
        self.assertIn("2 source(s) cut entirely", err.getvalue())

    def test_no_cap_is_the_default_so_a_caller_opts_in(self):
        with tempfile.TemporaryDirectory() as d:
            big = Path(d) / "big.md"
            big.write_text("word " * 300)
            self.assertNotIn("# truncated:", pipeline.build_writer_input([big]))


class CodeFolders(unittest.TestCase):
    """A --source folder inside a git work tree is read as code: the tracked files, minus named skips."""

    @classmethod
    def setUpClass(cls):
        import subprocess

        cls.tmp = tempfile.TemporaryDirectory()
        repo = cls.repo = Path(cls.tmp.name) / "repo"
        files = {
            "src/app.py": "def handle(request):\n    return render(request)\n",
            "README.md": "The station's gauge reader.\n",
            ".gitignore": "ignored.py\n",
            "ignored.py": "print('never read')\n",
            "uv.lock": "version = 1\n",
            "vendor/lib.py": "VENDORED = True\n",
            "node_modules/x.js": "module.exports = 1\n",
            # A fake value only: the test proves a committed env file is never read into a brief.
            ".env": "TOKEN=xxxxxxxx\n",
            "keys/server.pem": "-----BEGIN CERT-----\n",
            "config/credentials.json": "{}\n",
        }
        for rel, text in files.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text, encoding="utf-8")
        (repo / "data.bin").write_bytes(b"\x00\x01binary")
        (repo / "link.py").symlink_to(repo / "src" / "app.py")
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        err = io.StringIO()
        with redirect_stderr(err):
            cls.files = pipeline.resolve_sources([repo])
        cls.err = err.getvalue()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_tracked_text_files_of_any_suffix_are_read(self):
        self.assertEqual(
            [f.relative_to(self.repo).as_posix() for f in self.files], [".gitignore", "README.md", "src/app.py"]
        )
        self.assertIn("def handle(request):", pipeline.build_writer_input(self.files))

    def test_each_skip_is_named_with_its_reason(self):
        for line in (
            "sources: skipped uv.lock: a lockfile",
            "sources: skipped vendor/lib.py: under vendor/, vendored or generated code",
            "sources: skipped node_modules/x.js: under node_modules/, vendored or generated code",
            "sources: skipped .env: named like a secret; never read",
            "sources: skipped keys/server.pem: named like a secret; never read",
            "sources: skipped config/credentials.json: named like a secret; never read",
            "sources: skipped data.bin: binary",
            "sources: skipped link.py: a symlink; never followed",
        ):
            self.assertIn(line, self.err)
        self.assertNotIn("ignored.py", self.err)  # git does not track it, so it is never considered

    def test_a_folder_outside_git_is_read_as_before_and_its_code_is_named(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a.py").write_text("x = 1\n")
            (Path(d) / "b.md").write_text("notes\n")
            err = io.StringIO()
            with redirect_stderr(err):
                files = pipeline.resolve_sources([Path(d)])
        self.assertEqual([f.name for f in files], ["b.md"])
        self.assertIn("is not a git repository; 1 file(s) not read: a.py", err.getvalue())

    def test_without_git_on_the_path_a_folder_is_read_as_before_and_says_so(self):
        from unittest import mock

        err = io.StringIO()
        with mock.patch.object(pipeline.shutil, "which", return_value=None), redirect_stderr(err):
            files = pipeline.resolve_sources([self.repo])
        self.assertEqual([f.name for f in files], ["README.md"])
        self.assertIn("git is not on PATH", err.getvalue())

    def test_a_folder_git_tracks_nothing_under_is_read_as_a_plain_folder(self):
        notes = self.repo / "drafts"
        notes.mkdir(exist_ok=True)
        (notes / "a.md").write_text("draft notes\n")
        err = io.StringIO()
        with redirect_stderr(err):
            files = pipeline.resolve_sources([notes])
        self.assertEqual([f.name for f in files], ["a.md"])
        self.assertIn("git tracks no files under", err.getvalue())

    def test_a_code_file_named_directly_is_read_as_text(self):
        self.assertIn("def handle(request):", pipeline.build_writer_input([self.repo / "src" / "app.py"]))


class CodeFolderSafety(unittest.TestCase):
    """What a repository must not be able to do to the brief or to the machine reading it.

    Fake credentials are assembled at run time, so no line of this file has a secret's shape.
    """

    @classmethod
    def setUpClass(cls):
        import subprocess

        cls.tmp = tempfile.TemporaryDirectory()
        # Registered first, so a setup that fails part way still removes everything it made.
        cls.addClassCleanup(cls.tmp.cleanup)
        base = Path(cls.tmp.name)
        repo = cls.repo = base / "repo"
        outside = base / "outside"
        outside.mkdir()
        (outside / "f.txt").write_text("OUTSIDE THE FOLDER\n")
        cls.marker = base / "fsmonitor-ran"
        key_header = "-----BEGIN " + "OPENSSH PRIVATE KEY-----"
        access_key = "AKIA" + "X" * 16
        files = {
            "app.py": "def handle(request):\n    return request\n",
            "id_ed25519": "not really a key\n",
            ".netrc": "machine example.test\n",
            "deploy/prod.tfvars": "region = 1\n",
            "secrets/notes.txt": "kept apart on purpose\n",
            "config.py": f"KEY = '{access_key}'\n",
            "certs/server.txt": f"{key_header}\nxxxx\n",
            "links.url": "https://example.test/page\n",
            "sub/f.txt": "inside\n",
            "locked.txt": "cannot read me\n",
            "esc\x1b[31mname.lock": "a skipped file whose name holds an escape code\n",
        }
        for rel, text in files.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text, encoding="utf-8")
        (repo / "big.txt").write_text("word " * 220_000)
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        # After git tracks sub/f.txt, the folder on disk becomes a link out of the repository.
        (repo / "sub" / "f.txt").unlink()
        (repo / "sub").rmdir()
        (repo / "sub").symlink_to(outside)
        (repo / "locked.txt").chmod(0)
        cls.addClassCleanup((repo / "locked.txt").chmod, 0o644)
        # A repository that arrives as an archive or a synced folder can carry its own config.
        subprocess.run(["git", "config", "core.fsmonitor", f"touch {cls.marker}"], cwd=repo, check=True)
        err = io.StringIO()
        with redirect_stderr(err):
            cls.files = pipeline.resolve_sources([repo])
        cls.err = err.getvalue()
        cls.text = pipeline.build_writer_input(cls.files)

    def test_reading_a_repository_runs_none_of_its_configured_commands(self):
        self.assertFalse(self.marker.exists(), "git ran the repository's core.fsmonitor command")

    def test_a_file_behind_a_symlinked_folder_is_not_read(self):
        self.assertNotIn("OUTSIDE THE FOLDER", self.text)
        self.assertIn("sources: skipped sub/f.txt: resolves outside the folder; never followed", self.err)

    def test_key_files_secret_folders_and_secrets_inside_files_are_skipped(self):
        for rel in ("id_ed25519", ".netrc", "deploy/prod.tfvars", "secrets/notes.txt", "config.py", "certs/server.txt"):
            with self.subTest(rel=rel):
                self.assertIn(f"sources: skipped {rel}:", self.err)
        self.assertNotIn("AKIA", self.text)
        self.assertNotIn("PRIVATE KEY", self.text)
        self.assertIn("sources: skipped config.py: holds what looks like a credential; never read", self.err)

    def test_link_lists_big_files_and_unreadable_files_are_skipped_with_reasons(self):
        self.assertIn("sources: skipped links.url: a list of links; never fetched from a repository", self.err)
        self.assertIn("sources: skipped big.txt: larger than 1 MB", self.err)
        self.assertIn("sources: skipped locked.txt: could not be read", self.err)

    def test_printed_names_have_control_characters_replaced(self):
        self.assertNotIn("\x1b", self.err)
        self.assertIn("sources: skipped esc?[31mname.lock: a lockfile", self.err)

    def test_the_rest_is_read(self):
        self.assertEqual([f.name for f in self.files], ["app.py"])


if __name__ == "__main__":
    unittest.main()
