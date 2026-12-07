"""imgtext on Linux: the tesseract helper keeps the Swift helper's contract.

Two halves. imgtext.ImageText on platform "linux": no build, tesseract on
PATH or OFF with one line, the helper's argv, and read() through it. Then
imgtext_tesseract.main itself: the JSON, every exit code (0, 2, 3, 4, 5),
the pixel cap read from the header before tesseract runs, and the header
readers with Pillow absent.

Fakes only: `run` and `which` are stand-ins, so no test spawns tesseract.
"""
import json
import struct
import subprocess
import sys

import pytest

from sessionphone import imgtext, imgtext_tesseract
from sessionphone.imgtext import ImageText


class Log(list):
    def __call__(self, line):
        self.append(line)


def tess(name):
    return "/usr/bin/tesseract" if name == "tesseract" else None


class Run:
    """subprocess.run's stand-in: each call recorded, answered by answer(argv)."""

    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        a = self.answer(argv)
        if isinstance(a, BaseException):
            raise a
        rc, out, err = a
        return subprocess.CompletedProcess(argv, rc, out, err)


def helper(argv):
    """The Python helper as imgtext runs it: answers like the contract says."""
    if argv[-1] == "--warm":
        return 0, '{"height": 0, "lines": [], "width": 0}\n', ""
    return 0, json.dumps({"lines": ["EXIT 3", "Platform 9"], "width": 640, "height": 290}), ""


# ---- ImageText on linux ----------------------------------------------------------------

def test_linux_with_tesseract_warms_the_python_helper_and_is_ready(tmp_path):
    eng, run, log = ImageText(), Run(helper), Log()
    eng.start(tmp_path / "bin", log, run=run, which=tess, platform="linux", background=False)
    assert eng.READY.is_set() and not eng.OFF.is_set()
    assert log == ["IMGTEXT ready: tesseract (imgtext_tesseract.py)"]
    argv, kw = run.calls[0]
    assert argv == [sys.executable, "-I", str(imgtext.LINUX_HELPER), "--warm"]
    assert kw["timeout"] == imgtext.WARM_TIMEOUT_S
    assert not (tmp_path / "bin").exists()          # nothing is built on Linux


def test_linux_without_tesseract_is_one_line_and_off(tmp_path):
    eng, run, log = ImageText(), Run(helper), Log()
    eng.start(tmp_path, log, run=run, which=lambda n: None, platform="linux", background=False)
    assert eng.OFF.is_set() and run.calls == []
    assert log == ["IMGTEXT off: no tesseract (install: sudo apt install tesseract-ocr)"]


def test_linux_failed_warm_up_is_one_line_and_off(tmp_path):
    eng, log = ImageText(), Log()
    run = Run(lambda argv: (4, '{"error": "tesseract --version rc=1"}', ""))
    eng.start(tmp_path, log, run=run, which=tess, platform="linux", background=False)
    assert eng.OFF.is_set()
    assert log == ["IMGTEXT off: warm-up failed: rc=4 tesseract --version rc=1"]


def test_linux_read_runs_the_helper_with_the_cap(tmp_path):
    img = tmp_path / "sign.png"
    img.write_bytes(b"\x89PNG fake")
    eng, run, log = ImageText(), Run(helper), Log()
    eng.start(tmp_path, log, run=run, which=tess, platform="linux", background=False)
    assert eng.read(img, log, run) == ["EXIT 3", "Platform 9"]
    argv, kw = run.calls[-1]
    assert argv == [sys.executable, "-I", str(imgtext.LINUX_HELPER),
                    "--max-pixels", str(imgtext.IMAGE_MAX_PIXELS), str(img)]
    assert kw["timeout"] == imgtext.OCR_TIMEOUT_S


def test_linux_read_failure_is_one_log_line(tmp_path):
    img = tmp_path / "huge.png"
    img.write_bytes(b"x")
    eng, log = ImageText(), Log()

    def answer(argv):
        if argv[-1] == "--warm":
            return helper(argv)
        return 5, '{"error": "over the pixel cap: 9000x9000 > 50000000"}', ""
    run = Run(answer)
    eng.start(tmp_path, log, run=run, which=tess, platform="linux", background=False)
    assert eng.read(img, log, run) is None
    assert log[-1] == "IMGTEXT fail huge.png: rc=5 over the pixel cap: 9000x9000 > 50000000"


def test_darwin_is_unchanged_by_the_linux_path(tmp_path):
    eng, log = ImageText(), Log()
    eng.start(tmp_path, log, run=Run(helper), which=lambda n: None, platform="darwin", background=False)
    assert log == ["IMGTEXT off: no swiftc (install Xcode Command Line Tools)"]
    assert eng.cmd is None


# ---- the helper: imgtext_tesseract.main ----------------------------------------------

def png(w, h):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\x08\x02\0\0\0"


def jpeg(w, h):
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\0" + b"\0" * 9
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, h, w, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


def gif(w, h):
    return b"GIF89a" + struct.pack("<HH", w, h) + b"\0\0\0"


def bmp(w, h):
    return b"BM" + b"\0" * 16 + struct.pack("<ii", w, -h) + b"\0" * 8


def webp_vp8x(w, h):
    body = b"VP8X" + struct.pack("<I", 10) + b"\0" * 4 + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little")
    return b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WEBP" + body


@pytest.fixture
def no_pillow(monkeypatch):
    """The header readers alone, as on a host with no Pillow."""
    monkeypatch.setitem(sys.modules, "PIL", None)


@pytest.mark.parametrize("make", [png, jpeg, gif, bmp, webp_vp8x], ids=["png", "jpeg", "gif", "bmp", "webp"])
def test_header_readers_without_pillow(tmp_path, no_pillow, make):
    p = tmp_path / "img"
    p.write_bytes(make(640, 290))
    assert imgtext_tesseract.header_size(str(p)) == (640, 290)


def test_header_size_with_pillow(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    p = tmp_path / "real.png"
    Image.new("RGB", (37, 21), "white").save(p)
    assert imgtext_tesseract.header_size(str(p)) == (37, 21)


def call(capsys, args, run=None, which=tess):
    run = run or Run(lambda argv: (0, "EXIT 3\n\n  Platform 9 \n\x0c", ""))
    rc = imgtext_tesseract.main(args, run=run, which=which)
    return rc, json.loads(capsys.readouterr().out), run


def test_main_reads_the_lines(tmp_path, capsys, no_pillow):
    p = tmp_path / "a.png"
    p.write_bytes(png(640, 290))
    rc, out, run = call(capsys, ["--max-pixels", "1000000", str(p)])
    assert rc == 0 and out == {"height": 290, "lines": ["EXIT 3", "Platform 9"], "width": 640}
    argv, kw = run.calls[0]
    assert argv == ["/usr/bin/tesseract", str(p), "stdout"]
    assert kw["stdin"] is subprocess.DEVNULL and kw["timeout"] == imgtext_tesseract.TESSERACT_TIMEOUT_S
    assert imgtext_tesseract.TESSERACT_TIMEOUT_S < imgtext.OCR_TIMEOUT_S


def test_main_over_the_cap_is_5_and_tesseract_never_runs(tmp_path, capsys, no_pillow):
    p = tmp_path / "bomb.png"
    p.write_bytes(png(100_000, 100_000))
    rc, out, run = call(capsys, ["--max-pixels", "50000000", str(p)])
    assert rc == 5 and run.calls == []
    assert out == {"error": "over the pixel cap: 100000x100000 > 50000000", "width": 100000, "height": 100000}


def test_main_undecodable_is_3(tmp_path, capsys, no_pillow):
    p = tmp_path / "x.png"
    p.write_bytes(b"not an image at all")
    rc, out, run = call(capsys, [str(p)])
    assert rc == 3 and out == {"error": "cannot decode image"} and run.calls == []


@pytest.mark.parametrize("args", [[], ["a", "b"], ["--max-pixels", "x", "p"], ["--max-pixels", "0", "p"]])
def test_main_usage_is_2(capsys, args):
    rc, out, _ = call(capsys, args)
    assert rc == 2 and out == {"error": imgtext_tesseract.USAGE}


def test_main_tesseract_failure_and_timeout_are_4(tmp_path, capsys, no_pillow):
    p = tmp_path / "a.png"
    p.write_bytes(png(10, 10))
    rc, out, _ = call(capsys, [str(p)], run=Run(lambda a: (1, "", "\nError: cannot read\n")))
    assert rc == 4 and out == {"error": "tesseract rc=1 Error: cannot read"}
    rc, out, _ = call(capsys, [str(p)], run=Run(lambda a: subprocess.TimeoutExpired(a, 8)))
    assert rc == 4 and out == {"error": "tesseract ran past 8s"}
    rc, out, _ = call(capsys, [str(p)], which=lambda n: None)
    assert rc == 4 and out == {"error": "no tesseract on PATH"}


def test_main_warm(capsys):
    rc, out, run = call(capsys, ["--warm"], run=Run(lambda a: (0, "tesseract 4.1.1\n", "")))
    assert rc == 0 and out == {"height": 0, "lines": [], "width": 0}
    assert run.calls[0][0] == ["/usr/bin/tesseract", "--version"]
    rc, out, _ = call(capsys, ["--warm"], which=lambda n: None)
    assert rc == 4 and out == {"error": "no tesseract on PATH"}


def test_the_helper_sits_beside_the_module_and_uses_no_network():
    assert imgtext.LINUX_HELPER.is_file()
    code = "\n".join(ln.split("#", 1)[0] for ln in imgtext.LINUX_HELPER.read_text().splitlines())
    for word in ("socket", "urllib", "http", "requests"):
        assert word not in code
