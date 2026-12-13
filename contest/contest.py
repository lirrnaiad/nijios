#!/usr/bin/env python3
"""contest: NijiOS's built-in AtCoder practice tool.

Python 3 standard library only (INV-2). Never logs in or submits (INV-1).
Never overwrites your main.cpp (INV-3). Works offline after `fetch` (INV-4).
"""
import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

VERSION = "0.2.1"
TASKS = "abcdefg"
BASE_URL = os.environ.get("CONTEST_BASE_URL", "https://atcoder.jp")  # override only for testing
CXXFLAGS = ["-std=gnu++23", "-O2", "-Wall"]
USE_COLOR = sys.stdout.isatty()


# ---------- small helpers ----------

def color(text, code):
    return f"\033[{code}m{text}\033[0m" if USE_COLOR else text


VERDICT_COLOR = {"AC": "32", "WA": "31", "TLE": "33", "RE": "35"}


def err(msg):
    print(f"contest: {msg}", file=sys.stderr)


def find_template():
    """User template first, then the system one, then the one next to this script (dev)."""
    for path in (
        Path.home() / ".config/contest/template.cpp",
        Path("/usr/share/contest/template.cpp"),
        Path(__file__).resolve().parent / "template.cpp",
    ):
        if path.is_file():
            return path
    return None


def find_acl_include():
    """Directory that contains atcoder/ (AtCoder Library), or None."""
    for base in (
        Path("/usr/local/include"),
        Path("/usr/include"),
        Path.home() / "ac-library",
        Path(__file__).resolve().parent.parent / "ac-library",
    ):
        if (base / "atcoder").is_dir():
            return base
    return None


def task_dir(task):
    """`contest test a` from the contest folder, or `contest test` inside the task folder."""
    if task is None:
        return Path.cwd()
    path = Path(task)
    return path if path.is_dir() else Path.cwd() / task


def case_numbers(folder):
    nums = []
    for f in folder.glob("in*.txt"):
        stem = f.stem[2:]
        if stem.isdigit() and (folder / f"out{stem}.txt").is_file():
            nums.append(int(stem))
    return sorted(nums)


def normalize(text):
    """Ignore trailing spaces on each line and trailing blank lines."""
    return "\n".join(line.rstrip() for line in text.rstrip().splitlines())


# ---------- story 1: new ----------

def cmd_new(args):
    template = find_template()
    if template is None:
        err("no template.cpp found (looked in ~/.config/contest, /usr/share/contest, script folder)")
        return 1
    root = Path(args.contest_id)
    for letter in TASKS:
        folder = root / letter
        folder.mkdir(parents=True, exist_ok=True)
        main_cpp = folder / "main.cpp"
        if main_cpp.exists():
            print(f"kept {letter}/main.cpp")  # INV-3
        else:
            main_cpp.write_text(template.read_text())
    print(f"created {root} ({len(TASKS)} tasks, template: {template})")
    return 0


# ---------- story 2: fetch ----------

class SampleParser(HTMLParser):
    """Collect <pre> blocks that follow 'Sample Input N' / 'Sample Output N' headings.

    Only the English section uses these headings (Japanese uses 入力例/出力例),
    so we don't need to track the lang-en / lang-ja wrappers.
    """

    def __init__(self):
        super().__init__()
        self.in_h3 = False
        self.in_pre = False
        self.heading = ""
        self.buf = []
        self.inputs, self.outputs = [], []

    def handle_starttag(self, tag, attrs):
        if tag == "h3":
            self.in_h3, self.heading = True, ""
        elif tag == "pre" and self.heading.startswith("Sample"):
            self.in_pre, self.buf = True, []

    def handle_endtag(self, tag):
        if tag == "h3":
            self.in_h3 = False
        elif tag == "pre" and self.in_pre:
            self.in_pre = False
            text = "".join(self.buf).replace("\r\n", "\n").lstrip("\n")
            if not text.endswith("\n"):
                text += "\n"
            if self.heading.startswith("Sample Input"):
                self.inputs.append(text)
            elif self.heading.startswith("Sample Output"):
                self.outputs.append(text)
            self.heading = ""

    def handle_data(self, data):
        if self.in_h3:
            self.heading += data.strip()
        if self.in_pre:
            self.buf.append(data)


TEX = [
    (r"\leq", "≤"), (r"\le", "≤"), (r"\geq", "≥"), (r"\ge", "≥"), (r"\neq", "≠"),
    (r"\times", "×"), (r"\cdots", "…"), (r"\ldots", "…"), (r"\dots", "…"), (r"\vdots", "⋮"),
    (r"\lbrace", "{"), (r"\rbrace", "}"), (r"\{", "{"), (r"\}", "}"), (r"\mathrm", ""),
    (r"\lfloor", "⌊"), (r"\rfloor", "⌋"), (r"\lceil", "⌈"), (r"\rceil", "⌉"),
    (r"\sum", "Σ"), (r"\max", "max"), (r"\min", "min"), (r"\bmod", "mod"), (r"\mod", "mod"),
    (r"\,", " "), (r"\ ", " "), (r"\quad", "  "), ("~", " "),
]


def tex_to_text(tex):
    """Turn the small TeX used in AtCoder <var> tags into readable plain text."""
    for old, new in TEX:
        tex = tex.replace(old, new)
    tex = re.sub(r"\\(?:text|textrm|texttt|mathbf|mathit)\{([^}]*)\}", r"\1", tex)
    return tex.replace("{", "").replace("}", "")


class StatementParser(HTMLParser):
    """Plain-text version of the English statement (falls back to the whole page body)."""

    BLOCK_END = {"p": "\n\n", "pre": "\n", "ul": "\n", "ol": "\n", "section": "\n", "div": "\n"}

    def __init__(self):
        super().__init__()
        self.en_depth = 0       # >0 inside <span class="lang-en">
        self.skip_depth = 0     # >0 inside "Copy" buttons
        self.in_pre = self.in_var = False
        self.parts = []
        self.all_parts = []     # fallback when the page has no English section

    def _emit(self, text):
        (self.parts if self.en_depth else self.all_parts).append(text)

    def handle_starttag(self, tag, attrs):
        cls = (dict(attrs).get("class") or "").split()
        if tag == "span":
            if self.skip_depth:
                self.skip_depth += 1
            elif "btn" in cls or "btn-copy" in cls:
                self.skip_depth = 1
            if self.en_depth:
                self.en_depth += 1
            elif "lang-en" in cls:
                self.en_depth = 1
            return
        if tag == "h3":
            self._emit("\n\n== ")
        elif tag == "li":
            self._emit("\n  - ")
        elif tag == "br":
            self._emit("\n")
        elif tag == "pre":
            self.in_pre = True
            self._emit("\n")
        elif tag == "var":
            self.in_var = True

    def handle_endtag(self, tag):
        if tag == "span":
            if self.skip_depth:
                self.skip_depth -= 1
            if self.en_depth:
                self.en_depth -= 1
            return
        if tag == "h3":
            self._emit(" ==\n")
        elif tag == "pre":
            self.in_pre = False
        elif tag == "var":
            self.in_var = False
        if tag in self.BLOCK_END:
            self._emit(self.BLOCK_END[tag])

    def handle_data(self, data):
        if self.skip_depth:
            return
        if self.in_var:
            self._emit(tex_to_text(data))
        elif self.in_pre:
            self._emit(data.replace("\r\n", "\n"))
        else:
            text = re.sub(r"\s+", " ", data)
            if text.strip():
                self._emit(text)

    def text(self):
        raw = "".join(self.parts or self.all_parts)
        raw = "\n".join(line.rstrip() for line in raw.splitlines())
        raw = re.sub(r" +==$", " ==", raw, flags=re.M)
        return re.sub(r"\n{3,}", "\n\n", raw).strip() + "\n"


def resolve_fetch_target(contest_id, task):
    """Work out contest id, task letter and destination folder.

    `contest fetch abc400 a` from the parent folder -> abc400/a
    `contest fetch abc400 a` inside abc400/        -> a/
    `contest fetch` inside abc400/a/               -> . (ids taken from folder names)
    """
    cwd = Path.cwd()
    if contest_id is None:
        return cwd.parent.name, cwd.name, cwd
    if task is None:
        err("usage: contest fetch <contest-id> <task>")
        return None
    for candidate in (Path(contest_id) / task, Path(task)):
        if candidate.is_dir():
            return contest_id, task, candidate
    if cwd.name == task:
        return contest_id, task, cwd
    return contest_id, task, Path(contest_id) / task


def cmd_fetch(args):
    target = resolve_fetch_target(args.contest_id, args.task)
    if target is None:
        return 2
    contest_id, task, folder = target
    url = f"{BASE_URL}/contests/{contest_id}/tasks/{contest_id}_{task}"
    req = urllib.request.Request(url, headers={"User-Agent": f"nijios-contest/{VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # certificate check is on by default
            html = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        err(f"HTTP {e.code} for {url}")
        return 1
    except urllib.error.URLError as e:
        err(f"network error for {url}: {e.reason}")
        return 1

    parser = SampleParser()
    parser.feed(html)
    pairs = list(zip(parser.inputs, parser.outputs))
    if not pairs:
        err(f"no samples found at {url} (contest not started, or login needed)")
        return 1  # E01-REQ-07: nothing written, old samples untouched

    folder.mkdir(parents=True, exist_ok=True)
    statement = StatementParser()
    statement.feed(html)
    tl = re.search(r"Time Limit:\s*([\d.]+)\s*sec", html)
    header = f"{contest_id} {task.upper()}   {url}\n"
    if tl:
        header += f"Time Limit: {tl.group(1)} sec\n"
        (folder / ".tl").write_text(tl.group(1) + "\n")
    (folder / "statement.txt").write_text(header + "\n" + statement.text())
    for i, (inp, out) in enumerate(pairs, 1):
        (folder / f"in{i}.txt").write_text(inp)
        (folder / f"out{i}.txt").write_text(out)
    print(f"saved {len(pairs)} sample(s) and statement.txt to {folder}"
          + (f" (time limit {tl.group(1)} s)" if tl else ""))
    return 0


# ---------- story 3: test ----------

def compile_solution(folder):
    src, binary = folder / "main.cpp", folder / "a.out"
    if not src.is_file():
        err(f"{src} not found")
        return None
    if binary.exists() and binary.stat().st_mtime_ns > src.stat().st_mtime_ns:
        return binary  # up to date, skip the slow bits/stdc++ compile
    cmd = ["g++", *CXXFLAGS]
    acl = find_acl_include()
    if acl is not None and acl not in (Path("/usr/include"), Path("/usr/local/include")):
        cmd += ["-I", str(acl)]
    cmd += ["-o", str(binary), str(src)]
    print("compiling:", " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stderr, end="")
        err("compile error, no cases run")  # E01-REQ-09
        return None
    if result.stderr:
        print(result.stderr, end="")  # warnings
    return binary


def side_by_side(expected, actual, width=38):
    exp, act = expected.splitlines(), actual.splitlines()
    print(f"    {'expected':<{width}} | actual")
    for i in range(max(len(exp), len(act))):
        e = exp[i] if i < len(exp) else ""
        a = act[i] if i < len(act) else ""
        mark = " " if e.rstrip() == a.rstrip() else "!"
        print(f"  {mark} {e[:width]:<{width}} | {a[:width]}")


def cmd_test(args):
    folder = task_dir(args.task)
    nums = case_numbers(folder)
    if not nums:
        err(f"no cases in {folder} (run `contest fetch` or `contest add` first)")
        return 1
    binary = compile_solution(folder)
    if binary is None:
        return 1
    if args.tl is None:
        try:
            args.tl = float((folder / ".tl").read_text())
        except (OSError, ValueError):
            args.tl = 2.0

    passed = 0
    for n in nums:
        inp = (folder / f"in{n}.txt").read_text()
        expected = (folder / f"out{n}.txt").read_text()
        start = time.monotonic()
        try:
            run = subprocess.run([str(binary.resolve())], input=inp, capture_output=True,
                                 text=True, timeout=args.tl, cwd=folder)
            ms = int((time.monotonic() - start) * 1000)
            if run.returncode != 0:
                verdict = "RE"
            elif normalize(run.stdout) == normalize(expected):
                verdict = "AC"
            else:
                verdict = "WA"
        except subprocess.TimeoutExpired:
            ms, verdict, run = int(args.tl * 1000), "TLE", None

        passed += verdict == "AC"
        print(f"case {n}: {color(verdict, VERDICT_COLOR[verdict])}  {ms} ms")
        if verdict == "WA":
            side_by_side(expected, run.stdout)
        elif verdict == "RE":
            code = run.returncode
            if code < 0:
                print(f"  killed by {signal.Signals(-code).name}")
            else:
                print(f"  exit code {code}")
            if run.stderr.strip():
                print("  " + run.stderr.strip().replace("\n", "\n  "))

    summary = f"{passed}/{len(nums)} passed"
    print(color(summary, "32" if passed == len(nums) else "31"))
    return 0 if passed == len(nums) else 1  # E01-REQ-12


def cmd_show(args):
    path = task_dir(args.task) / "statement.txt"
    if not path.is_file():
        err(f"{path} not found (run `contest fetch` first)")
        return 1
    if sys.stdout.isatty() and shutil.which("less"):
        return subprocess.run(["less", "-R", str(path)]).returncode
    print(path.read_text(), end="")
    return 0


# ---------- story 4: add, tmux ----------

def cmd_add(args):
    folder = task_dir(args.task)
    folder.mkdir(parents=True, exist_ok=True)
    nums = case_numbers(folder)
    n = (nums[-1] + 1) if nums else 1
    print("Input (finish with Ctrl-D on an empty line):")
    inp = sys.stdin.read()
    print("Expected output (finish with Ctrl-D):")
    out = sys.stdin.read()
    if not inp.strip():
        err("empty input, nothing saved")
        return 1
    (folder / f"in{n}.txt").write_text(inp if inp.endswith("\n") else inp + "\n")
    (folder / f"out{n}.txt").write_text(out if out.endswith("\n") else out + "\n")
    print(f"saved case {n} in {folder}")
    return 0


def cmd_tmux(args):
    if shutil.which("tmux") is None:
        err("tmux is not installed")
        return 1
    folder = task_dir(args.task).resolve()
    if not folder.is_dir():
        err(f"{folder} does not exist (run `contest new` first)")
        return 1
    session = f"contest-{folder.parent.name}-{folder.name}"
    exists = subprocess.run(["tmux", "has-session", "-t", session],
                            capture_output=True).returncode == 0
    if not exists:
        editor = os.environ.get("EDITOR", "vim")
        d = str(folder)
        # remember the editor pane by id: pane numbers depend on base-index in tmux.conf
        editor_pane = subprocess.run(
            ["tmux", "new-session", "-d", "-P", "-F", "#{pane_id}", "-s", session, "-c", d, f"{editor} main.cpp"],
            check=True, capture_output=True, text=True).stdout.strip()
        subprocess.run(["tmux", "split-window", "-h", "-t", session, "-c", d], check=True)
        if (folder / "statement.txt").is_file():
            subprocess.run(["tmux", "send-keys", "-t", session, "contest show", "Enter"], check=True)
        subprocess.run(["tmux", "split-window", "-v", "-t", session, "-c", d], check=True)
        subprocess.run(["tmux", "send-keys", "-t", session, "contest test", ""], check=True)  # typed, not run
        subprocess.run(["tmux", "select-pane", "-t", editor_pane], check=True)
    action = "switch-client" if os.environ.get("TMUX") else "attach-session"
    os.execvp("tmux", ["tmux", action, "-t", session])


# ---------- story 5: doctor ----------

def cmd_doctor(args):
    checks = []

    if shutil.which("g++"):
        ver = subprocess.run(["g++", "--version"], capture_output=True, text=True).stdout.splitlines()[0]
        checks.append(("g++", True, ver))
    else:
        checks.append(("g++", False, "g++ not found in PATH"))

    acl = find_acl_include()
    checks.append(("AtCoder Library", acl is not None,
                   f"{acl}/atcoder" if acl else "copy ac-library/atcoder to /usr/local/include/"))

    tpl = find_template()
    checks.append(("template", tpl is not None,
                   str(tpl) if tpl else "install template.cpp to /usr/share/contest/"))

    certs = Path("/etc/ssl/certs")
    count = len(list(certs.glob("*.pem"))) if certs.is_dir() else 0
    checks.append(("CA certificates", count > 0,
                   f"{count} in {certs}" if count else "run /usr/sbin/make-ca -g as root"))

    try:
        req = urllib.request.Request(BASE_URL + "/", headers={"User-Agent": f"nijios-contest/{VERSION}"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            checks.append(("HTTPS to AtCoder", True, f"HTTP {resp.status}"))
    except Exception as e:  # any failure here is a FIX hint, not a crash
        checks.append(("HTTPS to AtCoder", False, f"{e} (check network / certificates)"))

    for name, ok, detail in checks:
        status = color("OK ", "32") if ok else color("FIX", "31")
        print(f"[{status}] {name:<17} {detail}")
    return 0 if all(ok for _, ok, _ in checks) else 1


# ---------- CLI ----------

def build_parser():
    parser = argparse.ArgumentParser(prog="contest", description="AtCoder practice loop for NijiOS.")
    parser.add_argument("--version", action="version", version=f"contest {VERSION}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    p = sub.add_parser("new", help="create a folder per task (a-g) with main.cpp from the template")
    p.add_argument("contest_id", help="e.g. abc400")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("fetch", help="download samples and the statement (no args: use current folder names)")
    p.add_argument("contest_id", nargs="?", help="e.g. abc400")
    p.add_argument("task", nargs="?", help="e.g. a")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("show", help="read the problem statement saved by fetch")
    p.add_argument("task", nargs="?", help="task folder (default: current folder)")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("test", help="compile main.cpp and judge all cases")
    p.add_argument("task", nargs="?", help="task folder (default: current folder)")
    p.add_argument("--tl", type=float, default=None,
                   help="time limit in seconds (default: from the task page, else 2)")
    p.set_defaults(func=cmd_test)

    p = sub.add_parser("add", help="add your own test case")
    p.add_argument("task", nargs="?", help="task folder (default: current folder)")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("tmux", help="open editor / test / shell panes for a task")
    p.add_argument("task", nargs="?", help="task folder (default: current folder)")
    p.set_defaults(func=cmd_tmux)

    p = sub.add_parser("doctor", help="check g++, AtCoder Library, certificates and network")
    p.set_defaults(func=cmd_doctor)
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()  # unknown command: argparse prints usage and exits 2
    if args.command is None:
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())

