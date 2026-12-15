#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Jonas Beier
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

"""
update.py – Auto-Deploy für den AAM Discord Bot.

Prüft origin/<BRANCH> auf neue Commits, zieht sie per Fast-Forward und startet
den systemd-Dienst neu. Bei geänderter requirements.txt werden die Abhängigkeiten
im venv nachinstalliert. Lokale, uncommittete Änderungen brechen den Deploy ab
(werden nie überschrieben).

Sicherheitsnetz (seit 5.2.0):
  • Vor dem Neustart läuft eine Vorabprüfung (tests/deploy_check.py: kompilieren,
    alle Cogs laden, Web-Oberfläche + Templates, Sprachdateien) – offline, ohne die
    echten Daten anzufassen.
  • Schlägt die Paket-Installation oder die Vorabprüfung fehl, wird auf den vorherigen
    Commit zurückgesetzt (inkl. der vorherigen Pakete). Der laufende Bot wird NICHT
    neu gestartet und läuft mit dem alten Stand weiter.
  • Der abgelehnte Commit wird gemerkt (.git/aam_update_rejected) und nicht alle 5 Minuten
    erneut versucht – erst ein neuer Commit auf dem Branch löst den nächsten Versuch aus.
  • Optional: DM an den Owner (BOARD_OWNER_ID) über die Discord-API mit dem Bot-Token
    (DISCORD_TOKEN) aus der .env – bei Ablehnung und bei fehlgeschlagenem Neustart.

Konfiguration über Umgebungsvariablen (oder .env im REPO_DIR):
  REPO_DIR          (Default: /opt/discord-bot)
  BRANCH            (Default: main)
  SERVICE           (Default: aam-bot)
  VENV              (Default: <REPO_DIR>/.venv)
  UPDATE_PREFLIGHT  (Default: true)  – Vorabprüfung vor dem Neustart
  UPDATE_NOTIFY_DM  (Default: true)  – DM an den Owner bei Problemen
  RESTART_CMD       (Default: sudo /usr/bin/systemctl restart <SERVICE>)
  DISCORD_API_BASE  (nur für Tests: Ziel der DM statt https://discord.com/api/v10)

Exit-Codes: 0 = nichts zu tun oder Deploy erfolgreich, 1 = Fehler/abgebrochen.

Hinweis: Python liest das komplette Skript beim Start ein – ein Self-Update
(Änderung an update.py) während des Laufs ist daher unkritisch.
"""
import json
import os
import re
import shlex
import subprocess
import sys
import urllib.request

REPO_DIR = os.getenv("REPO_DIR", "/opt/discord-bot")
BRANCH   = os.getenv("BRANCH", "main")
SERVICE  = os.getenv("SERVICE", "aam-bot")
VENV     = os.getenv("VENV", os.path.join(REPO_DIR, ".venv"))
PREFLIGHT = os.getenv("UPDATE_PREFLIGHT", "true").lower() not in ("0", "false", "no")
RESTART_CMD = shlex.split(os.getenv("RESTART_CMD", f"sudo /usr/bin/systemctl restart {SERVICE}"))
# Zustandsdateien in .git/: dorthin darf der (gehärtete) Bot-Dienst nicht schreiben, ein
# übernommener Bot könnte sonst einen Sicherheits-Commit dauerhaft als „abgelehnt“ markieren.
REJECTED_FILE = os.path.join(REPO_DIR, ".git", "aam_update_rejected")
NOTIFIED_FILE = os.path.join(REPO_DIR, ".git", "aam_update_notified")   # „Grund|Commit“ der letzten Fehler-DM
PENDING_DM_FILE = os.path.join(REPO_DIR, ".git", "aam_update_pending_dm")  # nicht zugestellte DM (wird nachgeholt)
ALERT_FILE = os.path.join(REPO_DIR, ".git", "aam_update_alert")    # Rollback gescheitert → Auto-Deploy gesperrt
DISCORD_API = os.getenv("DISCORD_API_BASE", "https://discord.com/api/v10")


def _fail(msg: str) -> "None":
    """Fehlermeldung nach stderr und mit Code 1 abbrechen (wie 'set -e')."""
    print(f"FEHLER: {msg}", file=sys.stderr)
    sys.exit(1)


def run(cmd: list, *, capture: bool = False, check: bool = True) -> subprocess.CompletedProcess:
    """Führt ein Kommando in REPO_DIR aus. capture=True gibt stdout zurück (getrimmt)."""
    return subprocess.run(
        cmd, cwd=REPO_DIR, check=check, text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


def git_out(*args: str) -> str:
    """git-Kommando ausführen und stdout (getrimmt) zurückgeben."""
    return run(["git", *args], capture=True).stdout.strip()


# ── Konfiguration aus der .env (der Update-Dienst hat keine EnvironmentFile) ──
def _env_value(key: str) -> str:
    if os.getenv(key):
        return os.environ[key]
    path = os.path.join(REPO_DIR, ".env")
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip().removeprefix("export ").strip() == key:
                    return v.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def notify_owner(text: str) -> bool:
    """Optionale DM an den Owner über die Discord-REST-API. Fehler werden nur geloggt –
    eine Benachrichtigung darf den Deploy nie beeinflussen."""
    if os.getenv("UPDATE_NOTIFY_DM", "true").lower() in ("0", "false", "no"):
        return False
    token, owner = _env_value("DISCORD_TOKEN"), _env_value("BOARD_OWNER_ID")
    if not token or not owner or owner == "0":
        print("Hinweis: keine DM (DISCORD_TOKEN oder BOARD_OWNER_ID fehlt).")
        return False
    headers = {"Authorization": f"Bot {token}", "Content-Type": "application/json",
               "User-Agent": "DiscordBot (aam-bot-update, 1.0)"}

    def _post(path: str, payload: dict) -> dict:
        req = urllib.request.Request(DISCORD_API + path, data=json.dumps(payload).encode(),
                                     headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode() or "{}")
    try:
        channel = _post("/users/@me/channels", {"recipient_id": str(owner)})
        _post(f"/channels/{channel['id']}/messages", {"content": text[:1900]})
        return True
    except Exception as e:
        print(f"Hinweis: DM an den Owner fehlgeschlagen: {e}", file=sys.stderr)
        return False


def _dm_enabled() -> bool:
    return os.getenv("UPDATE_NOTIFY_DM", "true").lower() not in ("0", "false", "no")


def notify_owner_reliable(text: str) -> bool:
    """Wie notify_owner, aber eine nicht zugestellte DM wird gespeichert und beim nächsten
    Lauf erneut versucht (sonst bliebe ein abgelehnter Deploy für immer unbemerkt)."""
    if notify_owner(text):
        return True
    if _dm_enabled():
        try:
            with open(PENDING_DM_FILE, "w", encoding="utf-8") as f:
                f.write(text)
        except OSError as e:
            print(f"Hinweis: nicht zugestellte DM nicht gespeichert: {e}", file=sys.stderr)
    return False


def _resend_pending_dm() -> None:
    try:
        with open(PENDING_DM_FILE, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return
    if notify_owner("(nachgeholt) " + text):
        try:
            os.remove(PENDING_DM_FILE)
        except OSError:
            pass


# ── Abgelehnte Commits merken (kein Dauer-Neuversuch alle 5 Minuten) ─────────
def _fail_notify(msg: str, remote: str) -> "None":
    """Abbruch mit DM an den Owner – pro Commit und Grund nur EINMAL (das Skript läuft
    alle paar Minuten; ohne Merker käme die gleiche DM jedes Mal)."""
    key = f"{msg.split(':')[0]}|{remote}"
    try:
        with open(NOTIFIED_FILE, encoding="utf-8") as f:
            seen = f.read().strip()
    except OSError:
        seen = ""
    if seen != key:
        if notify_owner(f"⚠️ **Auto-Deploy abgebrochen** – `{remote[:7]}`\n{msg}\n"
                        f"Der Bot läuft unverändert weiter."):
            try:
                os.makedirs(os.path.dirname(NOTIFIED_FILE), exist_ok=True)
                with open(NOTIFIED_FILE, "w", encoding="utf-8") as f:
                    f.write(key + "\n")
            except OSError as e:
                print(f"Hinweis: DM-Merker nicht geschrieben: {e}", file=sys.stderr)
    _fail(msg)


def _read_rejected() -> str:
    try:
        with open(REJECTED_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _write_rejected(sha: str) -> None:
    try:
        os.makedirs(os.path.dirname(REJECTED_FILE), exist_ok=True)
        with open(REJECTED_FILE, "w", encoding="utf-8") as f:
            f.write(sha + "\n")
    except OSError as e:
        print(f"Hinweis: abgelehnter Commit konnte nicht gemerkt werden: {e}", file=sys.stderr)


def _clear_rejected() -> None:
    try:
        os.remove(REJECTED_FILE)
    except OSError:
        pass


class LockError(RuntimeError):
    """requirements.lock fehlt oder passt nicht zu requirements.txt."""


_PIN = re.compile(r"^\s*([A-Za-z0-9_.\-]+)(?:\[[^\]]*\])?\s*==\s*([^\s;#\\]+)")


def _pins(path: str) -> dict[str, str]:
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = _PIN.match(line)
            if m:
                out[re.sub(r"[-_.]+", "-", m.group(1)).lower()] = m.group(2)
    return out


def _lock_problems() -> list[str]:
    """Wie tests/lock_check.py, aber hier im (bereits laufenden, alten) update.py selbst –
    so entscheidet kein Code aus dem frisch gezogenen Commit über die Hash-Prüfung."""
    lock = os.path.join(REPO_DIR, "requirements.lock")
    if not os.path.exists(lock):
        return ["requirements.lock fehlt"]
    req = os.path.join(REPO_DIR, "requirements.txt")
    try:
        want, have = _pins(req), _pins(lock)
        with open(lock, encoding="utf-8") as f:
            lock_text = f.read()
        with open(req, encoding="utf-8") as f:
            req_lines = f.read().splitlines()
    except (OSError, UnicodeError) as e:             # → LockError: Rollback + PN statt Absturz
        return [f"requirements.txt/requirements.lock nicht lesbar: {e}"]
    problems = [f"{n}: requirements.txt {v} ≠ Lockfile {have.get(n, 'fehlt')}"
                for n, v in sorted(want.items()) if have.get(n) != v]
    problems += [f"requirements.txt nicht fest gepinnt: {line.strip()}" for line in req_lines   # fest gepinnt
                 if line.strip() and not line.lstrip().startswith("#")
                 and not _req_ok(line.split("#", 1)[0].strip())]
    problems += _lock_line_problems(lock_text)       # im Lockfile nur name==version + --hash=sha256:…
    return problems


_EXACT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]*(?:\[[A-Za-z0-9_,.\-]*\])?==[A-Za-z0-9_.+!\-]+$")
_HASH = re.compile(r"^--hash=sha256:[0-9a-f]{64}$")
# Umgebungsmarker (PEP 508), z. B. „; sys_platform == "win32"“ – siehe _MARKER_TOKEN


def _req_ok(head: str) -> bool:
    """„name==version“, optional mit Umgebungsmarker nach „;“."""
    req, sep, marker = head.partition(";")
    if not _EXACT.match(req.strip()):
        return False
    if not sep:
        return True
    # Streng Stück für Stück: Marker-Name | Operator | einfacher Wert in Anführungszeichen.
    # Ein „-“ außerhalb von Anführungszeichen (Option wie -"-config-settings=…") passt auf nichts.
    pos, m = 0, marker.strip()
    while pos < len(m):
        t = _MARKER_TOKEN.match(m, pos)
        if not t:
            return False
        if t.group("word") and t.group("word") not in _MARKER_WORDS:
            return False
        pos = t.end()
    return bool(m)


_MARKER_TOKEN = re.compile(r"""\s*(?:(?P<word>[A-Za-z_]+)|'[A-Za-z0-9_. *+]*'|"[A-Za-z0-9_. *+]*"|===|==|!=|<=|>=|~=|<|>|\(|\))\s*""")


_MARKER_WORDS = {"python_version", "python_full_version", "sys_platform", "platform_system",
                 "platform_machine", "platform_release", "os_name", "implementation_name",
                 "platform_python_implementation", "extra", "and", "or", "in", "not"}


def _lock_line_problems(text: str) -> list[str]:
    """Logische Zeilen (mit \\-Fortsetzung): genau „name==version“ + nur sha256-Hashes.
    Lehnt Inline-Optionen (--global-option, --index-url …), URLs (name @ https://…) und
    Platzhalter (==1.*) ab."""
    problems, buf = [], ""
    for raw in text.splitlines() + [""]:
        line = raw.strip()
        if line.startswith("#") and not buf:
            continue
        buf += " " + line.rstrip("\\")
        if line.endswith("\\"):
            continue
        line_all, buf = buf.strip(), ""
        if not line_all:
            continue
        cut = line_all.find(" --")
        head = (line_all if cut < 0 else line_all[:cut]).strip()
        toks = [] if cut < 0 else line_all[cut:].split()
        if head.startswith("-") or not _req_ok(head):
            problems.append(f"Lockfile-Zeile nicht erlaubt: {line_all[:80]}")
            continue
        name = head.split(";")[0].strip()
        bad = [t for t in toks if not _HASH.match(t)]
        if bad or not toks:
            problems.append(f"Lockfile-Zeile {name}: nur --hash=sha256:… erlaubt"
                            + (f" (gefunden: {bad[0][:40]})" if bad else " (kein Hash)"))
    return problems


def _pip_install() -> None:
    """Nur mit Hash-Prüfung installieren. Passt das Lockfile nicht, wird NICHT ohne Hashes
    installiert (die GitHub Action „Lockfile aktualisieren“ hält es bei Dependabot aktuell)."""
    problems = _lock_problems()
    if problems:
        raise LockError("requirements.lock passt nicht zu requirements.txt:\n" + "\n".join(problems[:10]))
    pip = os.path.join(VENV, "bin", "pip")
    run([pip, "install", "--quiet", "--require-hashes", "--no-deps", "-r", "requirements.lock"])


def _preflight() -> tuple[bool, str]:
    """Vorabprüfung mit dem venv-Python des Bots. (ok, Ausgabe)"""
    py = os.path.join(VENV, "bin", "python")
    script = os.path.join(REPO_DIR, "tests", "deploy_check.py")
    if not os.path.exists(script):
        return True, "tests/deploy_check.py fehlt – Vorabprüfung übersprungen."
    try:
        r = subprocess.run([py, script], cwd=REPO_DIR, text=True, capture_output=True, timeout=600)
    except (subprocess.TimeoutExpired, OSError) as e:
        return False, f"Vorabprüfung nicht ausführbar: {e}"
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def _rollback(local: str, remote: str, req_changed: bool, reason: str) -> int:
    """Zurück auf den vorherigen Commit (inkl. Pakete), Commit merken, Owner informieren."""
    print(f"ROLLBACK auf {local[:7]}: {reason}", file=sys.stderr)
    reset = run(["git", "reset", "--hard", local], check=False)
    if reset.returncode != 0:
        # Stand unklar: nichts weiter anfassen, Bot nicht neu starten, Owner informieren und
        # Auto-Deploy sperren, bis der Owner aufgeräumt hat (sonst sähe der nächste Lauf
        # „HEAD == origin“ und würde schweigen, obwohl der abgelehnte Code im Ordner liegt).
        _write_rejected(remote)
        try:
            with open(ALERT_FILE, "w", encoding="utf-8") as f:
                f.write(f"Rollback auf {local} fehlgeschlagen (Commit {remote})\n")
        except OSError as e:
            print(f"Hinweis: Sperr-Merker nicht geschrieben: {e}", file=sys.stderr)
        notify_owner_reliable(
            f"❌ **Auto-Deploy: Rollback fehlgeschlagen** (git reset, Code {reset.returncode}).\n"
            f"Arbeitsverzeichnis `{REPO_DIR}` prüfen! Der laufende Bot wurde nicht neu gestartet.\n"
            f"Auto-Deploy ist gesperrt, bis `.git/aam_update_alert` gelöscht wird.\n"
            f"Ursprünglicher Grund:\n```\n{reason[-1000:]}\n```")
        return 1
    pkg_note = ""
    if req_changed:
        try:
            _pip_install()                       # vorherige Paketversionen wiederherstellen
        except (subprocess.CalledProcessError, FileNotFoundError, LockError) as e:
            print(f"WARNUNG: alte Pakete konnten nicht wiederhergestellt werden: {e}", file=sys.stderr)
            pkg_note = (f"❗ Alte Pakete konnten NICHT wiederhergestellt werden – die Umgebung kann "
                        f"teilweise aktualisiert sein, vor dem nächsten Neustart prüfen!\n"
                        f"```\n{str(e)[:300].replace('`', chr(39))}\n```\n")
    _write_rejected(remote)
    subject = ""
    try:
        subject = git_out("log", "-1", "--format=%s", remote)
    except subprocess.CalledProcessError:
        pass
    notify_owner_reliable(f"⚠️ **Auto-Deploy abgelehnt** – `{remote[:7]}` {subject[:100]}\n"
                          f"Der Bot läuft weiter mit `{local[:7]}`.\n{pkg_note}"
                          f"Grund:\n```\n{reason[-(1000 if pkg_note else 1400):]}\n```\n"
                          f"Ein neuer Commit auf `{BRANCH}` löst den nächsten Versuch aus.")
    return 1


def main() -> int:
    if not os.path.isdir(os.path.join(REPO_DIR, ".git")):
        _fail(f"{REPO_DIR} ist kein Git-Repository.")

    try:
        run(["git", "fetch", "origin", BRANCH, "--quiet"])
        local  = git_out("rev-parse", "HEAD")
        remote = git_out("rev-parse", f"origin/{BRANCH}")
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        _fail(f"git fetch/rev-parse fehlgeschlagen: {e}")

    _resend_pending_dm()                       # eine früher nicht zugestellte DM nachholen
    if os.path.exists(ALERT_FILE):
        print(f"Auto-Deploy gesperrt: {ALERT_FILE} vorhanden (Rollback war fehlgeschlagen). "
              f"Arbeitsverzeichnis prüfen und die Datei löschen.", file=sys.stderr)
        return 1

    if local == remote:
        return 0   # Nichts zu tun

    if remote == _read_rejected():
        return 0   # bereits abgelehnt und gemeldet – warten auf einen neuen Commit

    print(f"Update gefunden: {local} -> {remote}")

    # Lokale, uncommittete Änderungen niemals überschreiben.
    dirty_worktree = run(["git", "diff", "--quiet"], check=False).returncode != 0
    dirty_index    = run(["git", "diff", "--cached", "--quiet"], check=False).returncode != 0
    if dirty_worktree or dirty_index:
        _fail_notify(f"Lokale, uncommittete Änderungen in {REPO_DIR}: Deploy abgebrochen.", remote)

    # Merken, ob sich requirements.txt ändert (vor dem Merge).
    req_changed = bool(git_out("diff", "--name-only", local, remote, "--",
                               "requirements.txt", "requirements.lock"))

    try:
        run(["git", "merge", "--ff-only", f"origin/{BRANCH}"])
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        _fail_notify(f"git merge --ff-only fehlgeschlagen (kein Fast-Forward möglich?): {e}", remote)

    if req_changed:
        print("requirements.txt geändert – installiere Abhängigkeiten...")
        try:
            _pip_install()
        except LockError as e:
            return _rollback(local, remote, req_changed, f"Deploy abgebrochen: {e}")
        except (subprocess.CalledProcessError, FileNotFoundError) as e:
            return _rollback(local, remote, req_changed, f"pip install fehlgeschlagen: {e}")

    if PREFLIGHT:
        print("Vorabprüfung...")
        ok, output = _preflight()
        print(output)
        if not ok:
            return _rollback(local, remote, req_changed, output)

    print(f"Starte {SERVICE} neu...")
    try:
        run(RESTART_CMD)
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        notify_owner_reliable(f"❌ **Auto-Deploy:** Neustart von `{SERVICE}` mit `{remote[:7]}` fehlgeschlagen: {e}")
        _fail(f"systemctl restart fehlgeschlagen: {e}")

    _clear_rejected()
    print(f"Deploy abgeschlossen: {git_out('rev-parse', '--short', 'HEAD')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
