import io
import re
from shutil import which
from subprocess import SubprocessError, run

import httpx
from pypdf import PdfReader
from pypdf.errors import PdfReadError


PDF_URL = re.compile(r"https://static\.nhtsa\.gov/odi/tsbs/[0-9]{4}/MC-[0-9]{8,9}-0001\.pdf")
MAX_PDF_BYTES = 8_000_000


def extract_honda_scope(text):
    version = re.search(r"^[ \t]*Service Bulletin[ \t]+26-024[ \t\r]*\n"
                        r"[ \t]*[A-Za-z]+[ \t]+\d{1,2},[ \t]+\d{4}[ \t]+Version[ \t]+(\d+)[ \t\r]*$",
                        text, re.M | re.I)
    applies = re.search(r"^\s*APPLIES TO\s*$\s*(.+?)^\s*BACKGROUND\s*$", text, re.M | re.S)
    symptom = re.search(r"^\s*BACKGROUND\s*$\s*(.+?)^\s*CORRECTIVE ACTION\s*$", text, re.M | re.S)
    if not version or not applies or not symptom:
        return None

    description = " ".join(symptom[1].lower().split())
    siri_in_wireless_carplay = r"\bsiri (?:stops? (?:working|responding)|(?:can (?:also )?)?freez(?:e|es))\b[^.!?]*\bwireless carplay\b"
    if (not re.search(siri_in_wireless_carplay, description)
            or re.search(r"(?:black|blank)\s+(?:screen|display)", description)):
        return None

    rows = re.findall(r"^\s*2026\s+CR-V\s+Hybrid[^\S\n]+([^\n]+?)[^\S\n]+ALL[ \t\r]*$", applies[1], re.M | re.I)
    hybrid_rows = re.findall(r"^\s*2026\s+CR-V\s+Hybrid\b", applies[1], re.M | re.I)
    if len(rows) != 1 or len(hybrid_rows) != 1:
        return None
    trim = " ".join(rows[0].split())
    trims = {part.strip().casefold() for part in trim.split(",")}
    if trims & {"all", "sport touring", "sport touring hybrid"}:
        scope = "included"
    elif trims <= {"sport", "sport-l", "trailsport"}:
        scope = "excluded"
    else:
        return None
    return {"version": int(version[1]), "trim": trim, "scope": scope}


def download_pdf(url):
    curl = which("curl")
    if curl:
        return run([curl, "--fail", "--silent", "--max-time", "12", "--max-filesize", str(MAX_PDF_BYTES), url],
                   capture_output=True, check=True, timeout=13).stdout
    with httpx.stream("GET", url, timeout=8, follow_redirects=False) as response:
        response.raise_for_status()
        body = bytearray()
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body) > MAX_PDF_BYTES:
                return b""
    return body


def read_honda_bulletin(url, *, download=download_pdf):
    if not PDF_URL.fullmatch(url):
        return None
    try:
        body = download(url)
        if not body.startswith(b"%PDF-") or len(body) > MAX_PDF_BYTES:
            return None
        document = PdfReader(io.BytesIO(body))
        return extract_honda_scope(document.pages[0].extract_text())
    except (OSError, SubprocessError, httpx.HTTPError, PdfReadError, IndexError, ValueError):
        return None
