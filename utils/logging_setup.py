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
utils/logging_setup.py – Zentrales Logging mit rotierenden Logdateien.

Ersetzt alle print()-Aufrufe im Bot schrittweise.
Logdateien: bot_log_YYYYMMDD.log (max 1 MB, 5 Backups).

Verwendung:
    from utils.logging_setup import setup_logging
    setup_logging()   # einmalig in main.py aufrufen

    import logging
    logging.info("Bot gestartet")
    logging.warning("Warnung!")
    logging.error("Fehler!")
"""
import re
import shutil
import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime
from config import BASE_DIR, LOG_DIR


# Name eines geheimen Feldes: …token / …secret / password / api-key / Authorization / Cookie,
# auch mit Präfix/Suffix (DISCORD_TOKEN, bot_token, secret_key). „tokens“ (max_tokens) bleibt.
# Gesucht wird das Kernwort selbst, ohne Präfix-Suche: linearer Aufwand auch bei langen Zeilen
# wie „token_token_…“ (eine Präfix-Wiederholung wäre quadratisch → Bot hängt). Ein Präfix davor
# bleibt stehen, der Wert wird trotzdem geschwärzt. „key“ allein nur ohne Präfix (check_key,
# sort_key bleiben lesbar; api_key/access_key stehen in der Liste).
_NAME = (r"(?:(?:token|secret|password|passwd|passphrase|pwd|api[-_]?key|apikey|access[-_]?key|"
         r"private[-_]?key|session[-_]?id|sessionid|session|authorization|cookie)"
         r"|(?<![A-Za-z0-9_-])(?:key|pw|pass))(?![a-z])"
         r"(?:[-_](?!(?:counts?|len|length|limits?|types?|usage|used|size|costs?|ttl|expiry|expires)\b)"
         r"[A-Za-z0-9]{1,24}){0,3}")            # token_count/token_limit sind Zahlen, kein Geheimnis
_MAX_LEN = 20000                    # längere Meldungen werden vor dem Schwärzen gekürzt
# Name = Wert / "Name": "Wert" / 'Name': 123 / Name: Wert (Wert in "…", '…', ohne Anführungszeichen, Zahl)
_SECRET_KV = re.compile(
    r"""(?i)(["']?""" + _NAME + r"""["']?\s*[:=]\s*)"""
    r"""((?:(?:Bearer|Bot|Basic|Token|Digest|ApiKey)\s+)?"""        # „token: Bot abc“ → Schema + Wert
    r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|"[^"]*$|'[^']*$|[^\s,;&'"}\])]+))""")
# (auch ein durch Kürzen offenes "abc… ohne schließendes Anführungszeichen wird geschwärzt)
_SECRET_RAW = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"),                                   # Anthropic/OpenAI-artige Schlüssel
    re.compile(r"(?i)(\b(?:Proxy-)?Authorization:)[ \t]*[^\r\n]+"),          # Authorization-Header: ganzer Rest
    re.compile(r"(?i)(\b(?:password|passwd|passphrase|pwd)[ \t]*[:=][ \t]*)(?![\"'])[^\r\n]+"),  # Passwort mit Leerzeichen
    re.compile(r"(?i)(\bBearer)\s+[A-Za-z0-9._\-~+/=]{16,}"),                  # Bearer-Token ohne Header-Namen
    re.compile(r"(?i)(\b(?:Set-)?Cookie:)\s*[^\r\n]+"),                         # Cookie-Header komplett
    re.compile(r"\b[MNO][A-Za-z0-9_-]{23,27}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{27,}"),  # Discord-Bot-Token
)


def _mask_value(v: str) -> str:
    return v[0] + "***" + v[0] if v[:1] in ("'", '"') else "***"


def _raw_sub(m: re.Match) -> str:
    if not m.lastindex:
        return "***"
    g = m.group(1)
    return g + ("***" if g[-1:] in " \t=" else " ***")


def redact(text: str, max_len: int = _MAX_LEN) -> str:
    """API-Schlüssel, Tokens, Passwörter und Cookies (Zuweisungen, URL-Parameter, JSON,
    Python-Dicts, Header, bekannte Formate) für Logs unkenntlich machen."""
    if len(text) > 4 * max_len:             # extrem lang: grob vorkürzen (Schutz vor Riesenzeilen)
        text = text[:2 * max_len] + " …[gekürzt]… " + text[-2 * max_len:]
    for rx in _SECRET_RAW:
        text = rx.sub(_raw_sub, text)
    text = _SECRET_KV.sub(lambda m: m.group(1) + (m.group(2) if m.group(2) in _KEEP else _mask_value(m.group(2))),
                          text)
    # erst NACH dem Schwärzen kürzen: ein Geheimnis an der Schnittkante bleibt nicht halb stehen
    if len(text) > max_len:                 # Anfang und Ende behalten (Fehlertyp steht am Ende)
        text = text[:max_len // 3] + " …[gekürzt]… " + text[-(max_len - max_len // 3):]
    return text


_KEEP = {"***"}                    # bereits geschwärzt


class RedactSecrets(logging.Filter):
    """Log-Filter: maskiert Schlüssel und Tokens in jeder Log-Meldung und in Tracebacks."""
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            # Formatfehler: nicht die rohen Argumente ausgeben, sondern geschwärzt
            record.msg, record.args = redact(f"{record.msg} {record.args!r}"), ()
            return True
        red = redact(msg)
        if red != msg:
            record.msg, record.args = red, ()
        if record.exc_info and record.exc_info[1] is not None and not record.exc_text:
            # Tracebacks großzügiger (100.000 Zeichen), damit keine Aufrufstelle verloren geht
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info), 100_000)
        if record.stack_info:
            record.stack_info = redact(record.stack_info, 100_000)
        return True


def setup_logging(level: int = logging.INFO) -> None:
    """Konfiguriert Root-Logger mit Datei- und Console-Handler."""
    # Bestehende Bot-Logs einmalig aus dem Projekt-Root nach LOG_DIR verschieben
    # (Konsolidierung, analog zum data/-Ordner; idempotent, nur wenn Ziel fehlt).
    try:
        if LOG_DIR.resolve() != BASE_DIR.resolve():
            for old in BASE_DIR.glob("bot_log_*.log*"):
                dest = LOG_DIR / old.name
                if not dest.exists():
                    shutil.move(str(old), str(dest))
    except Exception:
        pass

    log_file = LOG_DIR / f"bot_log_{datetime.now().strftime('%Y%m%d')}.log"

    logger = logging.getLogger()
    logger.setLevel(level)

    # Verhindert doppelte Handler bei Hot-Reload
    if logger.handlers:
        logger.handlers.clear()

    fmt = logging.Formatter(
        "%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # ── Datei (rotierend) ─────────────────────────────────────────────────────
    fh = RotatingFileHandler(
        log_file, maxBytes=1024 * 1024, backupCount=5, encoding="utf-8"
    )
    fh.setFormatter(fmt)
    fh.addFilter(RedactSecrets())
    logger.addHandler(fh)

    # ── Konsole ───────────────────────────────────────────────────────────────
    ch = logging.StreamHandler()
    ch.setLevel(level)
    ch.setFormatter(fmt)
    ch.addFilter(RedactSecrets())
    logger.addHandler(ch)

    # discord.py-interne Logs nur auf WARNING reduzieren
    logging.getLogger("discord").setLevel(logging.WARNING)
    logging.getLogger("discord.http").setLevel(logging.WARNING)
