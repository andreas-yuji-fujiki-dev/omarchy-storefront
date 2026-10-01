#!/usr/bin/env python3
"""Storefront backend: one JSON interface over pacman, the AUR, Flatpak and Snap.

    backend.py sources
    backend.py search <sources> <query>      sources: comma list, e.g. pacman,aur
    backend.py installed <sources>
    backend.py updates <sources>
    backend.py plan <action> <source> [id] [--remote R]
    backend.py run  <action> <source> [id] [--remote R]

Read commands print {"items": [...], "errors": {source: message}}.
`plan` prints how an action would be executed; `run` executes it and streams the
output. Actions: install, remove, update, source-install, source-remove,
source-enable, source-disable. With STOREFRONT_DRY_RUN=1, `run` only prints the plan.

Only the standard library is used. Package names are validated and always passed
as separate argv entries, never through a shell.
"""
import concurrent.futures
import http.client
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

SOURCES = ("pacman", "aur", "flatpak", "snap")
LABELS = {"pacman": "Arch", "aur": "AUR", "flatpak": "Flatpak", "snap": "Snap"}
RESULT_LIMIT = 60
NETWORK_TIMEOUT = 25
SNAPD_SOCKET = "/run/snapd.socket"
ENV = dict(os.environ, LC_ALL="C.UTF-8", LANG="C.UTF-8")

ID_PATTERNS = {
    "pacman": r"[a-z0-9@_][a-z0-9@._+-]*",
    "aur": r"[a-z0-9@_][a-z0-9@._+-]*",
    "flatpak": r"[A-Za-z0-9_][A-Za-z0-9._-]*",
    "snap": r"[a-z0-9][a-z0-9-]*",
}
NAME_PATTERN = r"[A-Za-z0-9_][A-Za-z0-9._-]*"

# One click must not be able to take the system apart. pacman already refuses to
# remove packages that others depend on; this covers the explicitly installed
# ones that would still leave the machine unbootable or unmanageable.
PROTECTED = {"base", "base-devel", "pacman", "sudo", "polkit", "systemd", "glibc", "bash",
             "linux", "linux-lts", "linux-zen", "linux-hardened", "linux-firmware",
             "limine", "grub", "hyprland", "uwsm"}


def is_protected(source, name):
    return source in ("pacman", "aur") and (name in PROTECTED or name.startswith("omarchy"))


class BackendError(Exception):
    pass


# ---------------------------------------------------------------- validation

def valid_id(source, ident):
    pattern = ID_PATTERNS.get(source)
    return bool(pattern and ident and len(ident) <= 200 and re.fullmatch(pattern, ident))


def valid_name(value):
    return bool(value and len(value) <= 100 and re.fullmatch(NAME_PATTERN, value))


def clean_query(query):
    query = re.sub(r"[\x00-\x1f\x7f]", " ", str(query or "")).strip()
    return query[:100]


def regex_escape(query):
    return re.sub(r"([.+*?\[\](){}|^$\\])", r"\\\1", query)


# ------------------------------------------------------------------ process

def run(argv, timeout=60, ok=(0,)):
    """Run a command and return its stdout; raise BackendError on failure."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, errors="replace",
                              timeout=timeout, env=ENV)
    except FileNotFoundError:
        raise BackendError("%s is not installed" % argv[0])
    except subprocess.TimeoutExpired:
        raise BackendError("%s timed out" % argv[0])
    if done.returncode not in ok:
        message = (done.stderr or done.stdout or "").strip().splitlines()
        raise BackendError(message[-1] if message else "%s failed (%d)" % (argv[0], done.returncode))
    return done.stdout


def have(command):
    return shutil.which(command) is not None


def item(source, ident, name=None, version="", description="", installed=False, **extra):
    entry = {"source": source, "id": ident, "name": name or ident, "version": version,
             "description": description, "installed": bool(installed)}
    entry.update(extra)
    return entry


# ------------------------------------------------------------------- parsers

def parse_pacman_search(text):
    items = []
    current = None
    for line in text.splitlines():
        if not line.strip():
            continue
        if line[0] not in " \t":
            match = re.match(r"^([^/\s]+)/(\S+) (\S+)(.*)$", line)
            if not match:
                current = None
                continue
            repo, name, version, rest = match.groups()
            current = item("pacman", name, version=version, installed="[installed" in rest, repo=repo,
                           protected=is_protected("pacman", name))
            items.append(current)
        elif current is not None:
            current["description"] = (current["description"] + " " + line.strip()).strip()
    return items


def parse_pacman_info(text, source):
    """Blocks from `pacman -Qi`-style output, separated by blank lines."""
    items = []
    for block in re.split(r"\n\s*\n", text.strip()):
        fields = {}
        for line in block.splitlines():
            key, sep, value = line.partition(" : ")
            if sep:
                fields[key.strip()] = value.strip()
        if fields.get("Name"):
            items.append(item(source, fields["Name"], version=fields.get("Version", ""),
                              description=fields.get("Description", ""), installed=True,
                              protected=is_protected(source, fields["Name"])))
    return items


def parse_aur_results(data):
    if data.get("type") == "error":
        raise BackendError(str(data.get("error") or "AUR search failed"))
    items = []
    for row in data.get("results", []):
        items.append(item("aur", row["Name"], version=row.get("Version", ""),
                          description=row.get("Description") or "",
                          votes=row.get("NumVotes", 0), popularity=row.get("Popularity", 0),
                          outOfDate=bool(row.get("OutOfDate"))))
    items.sort(key=lambda entry: -float(entry.get("popularity") or 0))
    return items


def parse_flatpak_search(text):
    items = []
    for line in text.splitlines():
        cols = line.split("\t")
        if len(cols) < 2 or not cols[0].strip():
            continue
        cols += [""] * (5 - len(cols))
        items.append(item("flatpak", cols[0].strip(), name=cols[1].strip(), description=cols[2].strip(),
                          version=cols[3].strip(), remote=cols[4].strip() or "flathub"))
    return items


def parse_flatpak_list(text):
    items = []
    for line in text.splitlines():
        cols = line.split("\t")
        if len(cols) < 2 or not cols[0].strip():
            continue
        cols += [""] * (5 - len(cols))
        items.append(item("flatpak", cols[0].strip(), name=cols[1].strip(), version=cols[2].strip(),
                          installed=True, installation=cols[3].strip() or "system",
                          remote=cols[4].strip()))
    return items


def parse_update_lines(text, source):
    """`name old -> new` lines from checkupdates and yay -Qua."""
    items = []
    for line in text.splitlines():
        match = re.match(r"^(\S+)\s+(\S+)\s+->\s+(\S+)", line)
        if match:
            name, old, new = match.groups()
            items.append(item(source, name, version="%s → %s" % (old, new), installed=True, update=True))
    return items


def parse_flatpak_updates(text):
    items = parse_flatpak_search(text)
    for entry in items:
        entry["installed"] = True
        entry["update"] = True
    return items


def parse_snapd_results(data, update=False):
    items = []
    for row in data.get("result") or []:
        if row.get("type") in ("base", "core", "os", "snapd", "kernel", "gadget"):
            continue
        publisher = (row.get("publisher") or {}).get("display-name", "")
        items.append(item("snap", row["name"], version=row.get("version", ""),
                          description=row.get("summary", ""), installed=row.get("status") == "active" or update,
                          confinement=row.get("confinement", "strict"), publisher=publisher,
                          update=update))
    return items


# ------------------------------------------------------------------- sources

def installed_names():
    names = {}
    for source, argv in (("pacman", ["pacman", "-Qq"]), ("flatpak", ["flatpak", "list", "--app", "--columns=application"])):
        try:
            names[source] = {line.strip() for line in run(argv).splitlines() if line.strip()}
        except BackendError:
            names[source] = set()
    names["aur"] = names["pacman"]
    try:
        names["snap"] = {entry["id"] for entry in list_snap()}
    except BackendError:
        names["snap"] = set()
    return names


def snapd_get(path):
    if not os.path.exists(SNAPD_SOCKET):
        raise BackendError("snapd is not running")

    class Connection(http.client.HTTPConnection):
        def connect(self):
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.settimeout(NETWORK_TIMEOUT)
            self.sock.connect(SNAPD_SOCKET)

    try:
        connection = Connection("localhost")
        connection.request("GET", path)
        response = connection.getresponse()
        data = json.loads(response.read().decode("utf-8", "replace"))
    except (OSError, ValueError) as error:
        raise BackendError("snapd: %s" % error)
    if data.get("type") == "error":
        raise BackendError(str((data.get("result") or {}).get("message") or "snapd error"))
    return data


def list_snap():
    return parse_snapd_results(snapd_get("/v2/snaps"))


def search(source, query):
    if source == "pacman":
        try:
            out = run(["pacman", "-Ss", "--", regex_escape(query)], ok=(0, 1))
        except BackendError as error:
            raise error
        return parse_pacman_search(out)
    if source == "aur":
        if len(query) < 2:
            raise BackendError("type at least two characters to search the AUR")
        url = "https://aur.archlinux.org/rpc/v5/search/%s?by=name-desc" % urllib.parse.quote(query, safe="")
        request = urllib.request.Request(url, headers={"User-Agent": "omarchy-storefront"})
        try:
            with urllib.request.urlopen(request, timeout=NETWORK_TIMEOUT) as response:
                return parse_aur_results(json.loads(response.read().decode("utf-8", "replace")))
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise BackendError("AUR unreachable (%s)" % getattr(error, "reason", error))
    if source == "flatpak":
        return parse_flatpak_search(run(
            ["flatpak", "search", "--columns=application,name,description,version,remotes", "--", query],
            timeout=NETWORK_TIMEOUT + 15))
    if source == "snap":
        return parse_snapd_results(snapd_get("/v2/find?q=%s" % urllib.parse.quote(query, safe="")))
    raise BackendError("unknown source %s" % source)


def installed(source):
    if source == "pacman":
        return parse_pacman_info(run(["pacman", "-Qeni"]), "pacman")
    if source == "aur":
        return parse_pacman_info(run(["pacman", "-Qmi"]), "aur")
    if source == "flatpak":
        return parse_flatpak_list(run(
            ["flatpak", "list", "--app", "--columns=application,name,version,installation,origin"]))
    if source == "snap":
        return list_snap()
    raise BackendError("unknown source %s" % source)


def updates(source):
    if source == "pacman":
        return parse_update_lines(run(["checkupdates"], timeout=90, ok=(0, 2)), "pacman")
    if source == "aur":
        return parse_update_lines(run(["yay", "-Qua"], timeout=90, ok=(0, 1)), "aur")
    if source == "flatpak":
        return parse_flatpak_updates(run(
            ["flatpak", "remote-ls", "--updates", "--app", "--columns=application,name,description,version,origin"],
            timeout=90))
    if source == "snap":
        return parse_snapd_results(snapd_get("/v2/find?select=refresh"), update=True)
    raise BackendError("unknown source %s" % source)


def rank(entries, query):
    q = query.lower()

    def score(entry):
        name = entry["name"].lower()
        ident = entry["id"].lower()
        if q in (name, ident):
            return 0
        if name.startswith(q) or ident.startswith(q):
            return 1
        return 2

    ranked = sorted(enumerate(entries), key=lambda pair: (score(pair[1]), pair[0]))
    return [entry for _, entry in ranked]


def collect(kind, sources, query=""):
    """Run one read command over several sources in parallel, isolating failures."""
    wanted = [name for name in sources if name in SOURCES]
    items, errors = [], {}
    names = installed_names() if kind == "search" else {}

    def work(name):
        if kind == "search":
            entries = rank(search(name, query), query)[:RESULT_LIMIT]
            for entry in entries:
                entry["installed"] = entry["installed"] or entry["id"] in names.get(name, set())
            return entries
        return {"installed": installed, "updates": updates}[kind](name)

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, len(wanted))) as pool:
        futures = {pool.submit(work, name): name for name in wanted}
        for future in concurrent.futures.as_completed(futures):
            name = futures[future]
            try:
                items.extend(future.result())
            except BackendError as error:
                errors[name] = str(error)
            except Exception as error:  # a parser bug must not take the other sources down
                errors[name] = "%s: %s" % (type(error).__name__, error)
    order = {name: index for index, name in enumerate(wanted)}
    items.sort(key=lambda entry: order.get(entry["source"], 99))
    return {"items": items, "errors": errors}


def source_states():
    flathub_present = flathub_enabled = False
    if have("flatpak"):
        try:
            for line in run(["flatpak", "remotes", "--columns=name,options"]).splitlines():
                cols = line.split("\t")
                if cols and cols[0].strip() == "flathub":
                    flathub_present = True
                    flathub_enabled = "disabled" not in (cols[1] if len(cols) > 1 else "")
        except BackendError:
            pass
    snap_enabled = False
    if have("snap"):
        try:
            snap_enabled = run(["systemctl", "is-enabled", "snapd.socket"], ok=(0, 1)).strip() == "enabled"
        except BackendError:
            pass

    def state(source, present, enabled, actions, note):
        return {"id": source, "label": LABELS[source], "present": present, "enabled": enabled,
                "actions": actions, "note": note}

    flatpak_actions = (["source-install"] if not have("flatpak") else
                       ["source-enable" if not flathub_enabled else "source-disable", "source-remove"])
    snap_actions = (["source-install"] if not have("snap") else
                    ["source-enable" if not snap_enabled else "source-disable", "source-remove"])
    flatpak_note = ("Not installed" if not have("flatpak") else
                    "Flathub not added" if not flathub_present else
                    "Flathub enabled" if flathub_enabled else "Flathub disabled")
    snap_note = ("Not installed (snapd comes from the AUR)" if not have("snap") else
                 "snapd running" if snap_enabled else "snapd stopped")
    return [
        state("pacman", have("pacman"), True, [], "Official Arch repositories"),
        state("aur", have("yay"), have("yay"), [], "Community build scripts, built with yay" if have("yay") else "yay is not installed"),
        state("flatpak", have("flatpak"), flathub_enabled, flatpak_actions, flatpak_note),
        state("snap", have("snap"), snap_enabled, snap_actions, snap_note),
    ]


# ---------------------------------------------------------------------- plan

def flatpak_installation(ident):
    try:
        for entry in parse_flatpak_list(run(
                ["flatpak", "list", "--app", "--columns=application,name,version,installation,origin"])):
            if entry["id"] == ident:
                return entry["installation"]
    except BackendError:
        pass
    return "system"


def snap_is_classic(ident):
    try:
        data = snapd_get("/v2/find?name=%s" % urllib.parse.quote(ident, safe=""))
        return any(row.get("confinement") == "classic" for row in data.get("result") or [])
    except BackendError:
        return False


def plan(action, source, ident=None, remote=None):
    """How to carry out an action: {"mode", "steps", "title"}.

    mode "direct" runs as the user, "pkexec" runs each step as root through
    polkit, and "terminal" runs the steps in a floating terminal so password
    prompts and AUR build output are visible.
    """
    if source not in SOURCES:
        raise BackendError("unknown source %s" % source)

    if action in ("install", "remove") and not valid_id(source, ident):
        raise BackendError("invalid package name")
    if action == "update" and ident is not None and not valid_id(source, ident):
        raise BackendError("invalid package name")
    if remote is not None and not valid_name(remote):
        raise BackendError("invalid remote name")

    if action == "remove" and is_protected(source, ident):
        raise BackendError("%s is a protected system package" % ident)

    label = LABELS[source]
    if action == "install":
        title = "Installing %s" % ident
        if source == "pacman":
            return {"mode": "pkexec", "title": title, "steps": [["pacman", "-S", "--needed", "--noconfirm", ident]]}
        if source == "aur":
            return {"mode": "terminal", "title": title, "steps": [["yay", "-S", "--needed", "aur/" + ident]]}
        if source == "flatpak":
            return {"mode": "direct", "title": title,
                    "steps": [["flatpak", "install", "--system", "-y", remote or "flathub", ident]]}
        if source == "snap":
            argv = ["snap", "install", ident] + (["--classic"] if snap_is_classic(ident) else [])
            return {"mode": "pkexec", "title": title, "steps": [argv]}

    if action == "remove":
        title = "Removing %s" % ident
        if source in ("pacman", "aur"):
            return {"mode": "pkexec", "title": title, "steps": [["pacman", "-Rs", "--noconfirm", ident]]}
        if source == "flatpak":
            return {"mode": "direct", "title": title, "steps": [[
                "flatpak", "uninstall", "--noninteractive", "--%s" % (
                    "user" if flatpak_installation(ident) == "user" else "system"), "-y", ident]]}
        if source == "snap":
            return {"mode": "pkexec", "title": title, "steps": [["snap", "remove", ident]]}

    if action == "update":
        title = "Updating %s" % (ident or label)
        if source == "pacman":
            return {"mode": "pkexec", "title": "Updating the system",
                    "steps": [["pacman", "-Syu", "--noconfirm"]]}
        if source == "aur":
            steps = [["yay", "-S", "--needed", "aur/" + ident]] if ident else [["yay", "-Sua"]]
            return {"mode": "terminal", "title": title, "steps": steps}
        if source == "flatpak":
            return {"mode": "direct", "title": title,
                    "steps": [["flatpak", "update", "--noninteractive", "-y"] + ([ident] if ident else [])]}
        if source == "snap":
            return {"mode": "pkexec", "title": title, "steps": [["snap", "refresh"] + ([ident] if ident else [])]}

    if action == "source-install":
        if source == "flatpak":
            return {"mode": "terminal", "title": "Installing Flatpak support", "steps": [
                ["sudo", "pacman", "-S", "--needed", "flatpak"],
                ["sudo", "flatpak", "remote-add", "--if-not-exists", "flathub",
                 "https://dl.flathub.org/repo/flathub.flatpakrepo"]]}
        if source == "snap":
            return {"mode": "terminal", "title": "Installing Snap support", "steps": [
                ["yay", "-S", "--needed", "snapd"],
                ["sudo", "systemctl", "enable", "--now", "snapd.socket"],
                ["sudo", "ln", "-sfn", "/var/lib/snapd/snap", "/snap"]]}
    if action == "source-remove":
        if source == "flatpak":
            return {"mode": "terminal", "title": "Removing Flatpak support",
                    "steps": [["sudo", "pacman", "-Rns", "flatpak"]]}
        if source == "snap":
            return {"mode": "terminal", "title": "Removing Snap support", "steps": [
                ["sudo", "systemctl", "disable", "--now", "snapd.socket"],
                ["sudo", "pacman", "-Rns", "snapd"]]}
    if action in ("source-enable", "source-disable"):
        enable = action == "source-enable"
        if source == "flatpak":
            if enable and not any(s["id"] == "flatpak" and s["note"] != "Flathub not added" for s in source_states()):
                return {"mode": "direct", "title": "Adding Flathub", "steps": [[
                    "flatpak", "remote-add", "--system", "--if-not-exists", "flathub",
                    "https://dl.flathub.org/repo/flathub.flatpakrepo"]]}
            return {"mode": "direct", "title": "%s Flathub" % ("Enabling" if enable else "Disabling"), "steps": [[
                "flatpak", "remote-modify", "--system", "--enable" if enable else "--disable", "flathub"]]}
        if source == "snap":
            return {"mode": "pkexec", "title": "%s snapd" % ("Starting" if enable else "Stopping"), "steps": [[
                "systemctl", "enable" if enable else "disable", "--now", "snapd.socket"]]}

    raise BackendError("%s is not supported for %s" % (action, label))


# ----------------------------------------------------------------------- run

def terminal_launcher():
    for candidate in ("omarchy-launch-floating-terminal-with-presentation",):
        if have(candidate):
            return [candidate]
    if have("xdg-terminal-exec"):
        return ["xdg-terminal-exec", "-e"]
    raise BackendError("no terminal launcher found")


def run_in_terminal(steps, title):
    workdir = tempfile.mkdtemp(prefix="storefront-")
    status = os.path.join(workdir, "status")
    script = os.path.join(workdir, "run.sh")
    lines = ["#!/usr/bin/env bash",
             "rc=0",
             "trap 'echo \"$rc\" > %s' EXIT" % shlex.quote(status),
             "trap 'rc=129; exit 129' HUP TERM",
             "echo %s; echo" % shlex.quote("== " + title)]
    for argv in steps:
        lines.append("echo %s" % shlex.quote("$ " + shlex.join(argv)))
        lines.append("%s || { rc=$?; exit $rc; }" % shlex.join(argv))
    with open(script, "w") as handle:
        handle.write("\n".join(lines) + "\n")
    os.chmod(script, 0o700)
    subprocess.Popen(terminal_launcher() + ["bash", script], env=os.environ, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    print("Waiting for the terminal window…", flush=True)
    deadline = time.time() + 3 * 3600
    while time.time() < deadline:
        if os.path.exists(status):
            try:
                code = int(open(status).read().strip() or "1")
            except ValueError:
                code = 1
            shutil.rmtree(workdir, ignore_errors=True)
            return code
        time.sleep(0.5)
    return 1


def run_plan(spec):
    if spec["mode"] == "terminal":
        return run_in_terminal(spec["steps"], spec["title"])
    prefix = ["pkexec"] if spec["mode"] == "pkexec" else []
    for argv in spec["steps"]:
        full = prefix + argv
        print("$ " + shlex.join(full), flush=True)
        try:
            process = subprocess.Popen(full, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                       errors="replace", env=ENV)
        except FileNotFoundError:
            print("%s is not installed" % full[0], flush=True)
            return 127
        for line in process.stdout:
            print(line.rstrip("\n"), flush=True)
        code = process.wait()
        if code != 0:
            return code
    return 0


# ----------------------------------------------------------------------- cli

def parse_args(argv):
    remote = None
    rest = []
    index = 0
    while index < len(argv):
        if argv[index] == "--remote" and index + 1 < len(argv):
            remote = argv[index + 1]
            index += 2
        else:
            rest.append(argv[index])
            index += 1
    return rest, remote


def main(argv):
    args, remote = parse_args(argv)
    if not args:
        print(__doc__, file=sys.stderr)
        return 2
    command, rest = args[0], args[1:]
    try:
        if command == "sources":
            print(json.dumps({"items": source_states(), "errors": {}}))
        elif command == "search" and len(rest) >= 2:
            print(json.dumps(collect("search", rest[0].split(","), clean_query(" ".join(rest[1:])))))
        elif command in ("installed", "updates") and len(rest) == 1:
            print(json.dumps(collect(command, rest[0].split(","))))
        elif command in ("plan", "run") and len(rest) >= 2:
            spec = plan(rest[0], rest[1], rest[2] if len(rest) > 2 else None, remote)
            if command == "plan" or os.environ.get("STOREFRONT_DRY_RUN"):
                print(json.dumps(spec))
                return 0
            return run_plan(spec)
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except BackendError as error:
        print("storefront: %s" % error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
