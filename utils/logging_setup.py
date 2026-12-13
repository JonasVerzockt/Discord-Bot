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


_SECRET_QS = re.compile(r"(?i)\b(api_key|apikey|access_token|token|key)=([^&\s'\"]+)")


def redact(text: str) -> str:
    """API-Schlüssel in URLs (…?api_key=XYZ) für Logs unkenntlich machen."""
    return _SECRET_QS.sub(lambda m: f"{m.group(1)}=***", text)


class RedactSecrets(logging.Filter):
    """Log-Filter: maskiert Schlüssel in Query-Strings (z. B. aus requests-Fehlertexten)."""
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        if "=" in msg:
            red = redact(msg)
            if red != msg:
                record.msg, record.args = red, ()
        if record.exc_info and record.exc_info[1] is not None and not record.exc_text:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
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
