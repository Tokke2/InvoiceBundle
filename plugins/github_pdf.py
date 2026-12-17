# -*- coding: utf-8 -*-
"""
github_pdf.py — ladda upp faktura-PDF:er till GitHub.

Användarkrav: bilder/PDF:er man tar ska kunna laddas upp till GitHub
så att de finns sparade och kan kollas — och de lokala PDF:erna ska
rensas efter att de laddats upp.

Flöde:
  1. resolve_repo() bestämmer target-repo: antingen från inställningen
     ``github_repo`` eller via ``gh repo view`` om gh CLI är installerat
     och autentiserat.
  2. upload_pdf() laddar upp en fil till repot under en undermapp
     (standard ``invoices/``). Först försöker vi ``gh api`` (rå och
     trådsäker), annars faller vi tillbaka till GitHub REST API med en
     personlig access-token från inställningen ``github_token``.
  3. upload_pdfs() uppladdning av flera filer i en gång, med en
     sammanfattande rapport (ok/fel/rensat).

Modulen är Qt-fri och kan testas rakt av (samma mönster som
plugins/updater.py).
"""
from __future__ import annotations

import base64
import json
import logging
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("invoice_bundle")

USER_AGENT = "Fakturabunten-PDF-Uploader/1.0"
API_BASE = "https://api.github.com"

#: Undermapp i repot som PDF:er laddas upp till.
DEFAULT_SUBDIR = "invoices"

#: Högsta filstorlek vi laddar upp (GitHub API har en 100 MB gräns för
#: enskilda filer; faktura-PDF:er är ofta stora men låt oss vara på
#: sidan).
MAX_FILE_BYTES = 90 * 1024 * 1024


# ═════════════════════════════════════════════════════════════════════
#  gh CLI: hitta repo + ladda upp
# ═════════════════════════════════════════════════════════════════════

def gh_available() -> bool:
    """True om ``gh`` CLI:et finns i PATH."""
    return shutil.which("gh") is not None


def _run_gh(args: list[str], timeout: int = 60) -> tuple[int, str, str]:
    """Kör ``gh`` och returnerar (exit, stdout, stderr)."""
    try:
        proc = subprocess.run(
            ["gh"] + args,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except FileNotFoundError:
        return 127, "", "gh hittades inte"
    except subprocess.TimeoutExpired:
        return 124, "", "gh tidd ut"
    except Exception as exc:  # pragma: no cover — subprocess-fel
        return 1, "", str(exc)


def gh_repo_view(cwd: str | Path | None = None) -> str | None:
    """Returnerar ``owner/repo`` för det aktuella repot via gh, eller
    None om gh saknas/inte är autentiserat/inte i en repo."""
    if not gh_available():
        return None
    args = ["repo", "view", "--json", "nameWithOwner"]
    if cwd is not None:
        args += ["--"]
    # gh repo view körs i nuvarande working-directory; om vi vill
    # peka på en specifik plats använder vi -C.
    code, out, err = _run_gh(args, timeout=30)
    if code != 0:
        return None
    try:
        data = json.loads(out)
        name = str(data.get("nameWithOwner", "") or "").strip()
        return name or None
    except (ValueError, TypeError):
        return None


def resolve_repo(
    repo_setting: str = "",
    cwd: str | Path | None = None,
    gh_probe: Callable[[str | Path | None], str | None] = gh_repo_view,
) -> str:
    """Bestämmer target-repo.

    Prioritering:
      1. Explicit inställning ``github_repo`` (``owner/repo``).
      2. ``gh repo view`` om gh är tillgängligt.
      3. Tom sträng (ej tillgängligt).
    """
    explicit = str(repo_setting or "").strip()
    if explicit:
        return explicit
    try:
        detected = gh_probe(cwd)
    except Exception:
        detected = None
    return str(detected or "").strip()


def _gh_upload(
    path: Path, repo: str, rel_path: str, message: str
) -> dict[str, Any]:
    """Laddar upp en fil via ``gh api`` (PUT /repos/.../contents/...)."""
    content = path.read_bytes()
    encoded = base64.b64encode(content).decode("ascii")
    body = json.dumps(
        {"message": message, "content": encoded}
    ).encode("utf-8")
    # gh api tar ett JSON-lagret med --input -; vi skickar PUT och
    # matar body via stdin.
    url = (
        f"repos/{repo}/contents/{urllib.parse.quote(rel_path)}"
    )
    try:
        proc = subprocess.run(
            ["gh", "api", url, "--method", "PUT", "--input", "-"],
            capture_output=True,
            text=True,
            timeout=120,
            input=body.decode("utf-8"),
        )
    except FileNotFoundError:
        return {"ok": False, "error": "gh hittades inte"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "gh tidd ut vid uppladdning"}
    except Exception as exc:  # pragma: no cover
        return {"ok": False, "error": f"gh uppladdning misslyckades: {exc}"}
    code = proc.returncode
    out = proc.stdout or ""
    err = proc.stderr or ""
    if code != 0:
        return {
            "ok": False,
            "error": (err or out or "gh api misslyckades").strip()[:300],
        }
    try:
        data = json.loads(out)
        return {
            "ok": True,
            "url": str(data.get("content", {}).get("html_url", "") or ""),
            "path": rel_path,
        }
    except (ValueError, TypeError):
        return {"ok": True, "url": "", "path": rel_path}


# ═════════════════════════════════════════════════════════════════════
#  GitHub REST API fallback (token)
# ═════════════════════════════════════════════════════════════════════

def _https_url(url: str) -> str:
    """Kastar ValueError om URL:en inte är https."""
    parsed = urllib.parse.urlparse(str(url or ""))
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError(f"GitHub tillåter bara https-URL:er: {url!r}")
    return url


def _api_put(
    url: str, body: dict[str, Any], token: str, timeout: int = 120
) -> tuple[int, str]:
    """PUT mot GitHub API med token; returnerar (status, text)."""
    _https_url(url)
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="PUT",
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except Exception as exc:  # pragma: no cover
        return 0, str(exc)


def _api_get_json(
    url: str, token: str, timeout: int = 30
) -> tuple[int, Any]:
    """GET mot GitHub API; returnerar (status, parsed_json)."""
    _https_url(url)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except Exception:
        return 0, None


def _api_upload(
    path: Path, repo: str, rel_path: str, token: str, message: str
) -> dict[str, Any]:
    """Laddar upp en fil via GitHub REST API med token."""
    if not token:
        return {"ok": False, "error": "Inget GitHub-token configured"}
    content = path.read_bytes()
    encoded = base64.b64encode(content).decode("ascii")
    base = f"{API_BASE}/repos/{repo}"
    # Kollar först om filen redan finns (för att undvika namnkollisjon
    # genom att lägga till ett kort hash-suffix).
    check_url = f"{base}/contents/{urllib.parse.quote(rel_path)}"
    status, _existing = _api_get_json(check_url, token, timeout=20)
    if status == 200:
        # Fil existerande — lägg till kort hash för att inte överskriva.
        short = _short_hash(path)
        rel_path = _append_hash(rel_path, short)
    url = f"{base}/contents/{urllib.parse.quote(rel_path)}"
    body = {"message": message, "content": encoded}
    status, text = _api_put(url, body, token, timeout=120)
    if status in (200, 201):
        try:
            data = json.loads(text)
            return {
                "ok": True,
                "url": str(
                    data.get("content", {}).get("html_url", "") or ""
                ),
                "path": rel_path,
            }
        except (ValueError, TypeError):
            return {"ok": True, "url": "", "path": rel_path}
    return {
        "ok": False,
        "error": f"HTTP {status}: {text[:200]}",
        "path": rel_path,
    }


# ═════════════════════════════════════════════════════════════════════
#  Hjälpfunktioner
# ═════════════════════════════════════════════════════════════════════

def _short_hash(path: Path) -> str:
    """Kort stabil hash av filens innehåll (8 tecken)."""
    import hashlib

    h = hashlib.sha1()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:8]


def _append_hash(rel_path: str, short: str) -> str:
    """Lägger till ``-<hash>`` innan filtillägget (beholder mappen)."""
    p = Path(rel_path)
    parent = str(p.parent)
    stem = p.stem
    suffix = p.suffix
    name = f"{stem}-{short}{suffix}"
    if parent and parent != ".":
        return f"{parent}/{name}"
    return name


def _build_rel_path(
    filename: str, subdir: str = DEFAULT_SUBDIR
) -> str:
    """Spekifierar relpath i repo: ``<subdir>/<filename>``."""
    sub = str(subdir or "").strip().strip("/")
    name = str(filename or "").strip().strip("/")
    if not name:
        name = "unnamed.pdf"
    if sub:
        return f"{sub}/{name}"
    return name


def upload_pdf(
    path: str | Path,
    repo: str,
    *,
    token: str = "",
    subdir: str = DEFAULT_SUBDIR,
    message: str = "",
    use_gh: bool | None = None,
    gh_uploader: Callable[..., dict[str, Any]] = _gh_upload,
    api_uploader: Callable[..., dict[str, Any]] = _api_upload,
) -> dict[str, Any]:
    """Laddar upp en PDF till GitHub.

    Returnerar ``{ok, url, path, error}``. Först försöker vi gh CLI
    (om tillgängligt och autentiserat), annars faller vi tillbaka till
    REST API med token.
    """
    p = Path(path)
    if not p.is_file():
        return {"ok": False, "error": f"Fil hittades inte: {path}"}
    try:
        size = p.stat().st_size
    except OSError as exc:
        return {"ok": False, "error": f"Kan inte läsa fil: {exc}"}
    if size > MAX_FILE_BYTES:
        return {
            "ok": False,
            "error": (
                f"Filen är för stor ({size} > {MAX_FILE_BYTES} byte)"
            ),
        }
    repo = str(repo or "").strip()
    if not repo:
        return {
            "ok": False,
            "error": "Inget GitHub-repo angivet (ange i Inställningar)",
        }
    # Val av uppladdningsmetod.
    if use_gh is None:
        use_gh = gh_available()
    rel_path = _build_rel_path(p.name, subdir)
    msg = message or f"Upload invoice {p.name}"
    if use_gh:
        res = gh_uploader(p, repo, rel_path, msg)
        if res.get("ok"):
            return res
        # Fallback till API om gh misslyckades.
        log.warning(
            "github_pdf: gh uppladdning misslyckades (%s) — försöker "
            "API", res.get("error"),
        )
    if not token:
        return {
            "ok": False,
            "error": (
                "Inget GitHub-token configured och gh CLI gick ej — "
                "ange token i Inställningar"
            ),
            "path": rel_path,
        }
    return api_uploader(p, repo, rel_path, token, msg)


def upload_pdfs(
    paths: list[str | Path],
    repo: str,
    *,
    token: str = "",
    subdir: str = DEFAULT_SUBDIR,
    cleanup_local: bool = False,
    use_gh: bool | None = None,
    gh_uploader: Callable[..., dict[str, Any]] = _gh_upload,
    api_uploader: Callable[..., dict[str, Any]] = _api_upload,
) -> dict[str, Any]:
    """Uppladdning av flera PDF:er. Returnerar en rapport:

    ``{total, ok, failed, cleaned, results: [{path, ok, url, error}]}``
    """
    results: list[dict[str, Any]] = []
    ok = 0
    failed = 0
    cleaned = 0
    for raw in paths:
        res = upload_pdf(
            raw, repo, token=token, subdir=subdir, use_gh=use_gh,
            gh_uploader=gh_uploader, api_uploader=api_uploader,
        )
        res["path"] = str(raw)
        results.append(res)
        if res.get("ok"):
            ok += 1
            if cleanup_local:
                try:
                    Path(raw).unlink()
                    cleaned += 1
                    res["cleaned"] = True
                except OSError as exc:
                    res["cleaned"] = False
                    res["cleanup_error"] = str(exc)
        else:
            failed += 1
    return {
        "total": len(paths),
        "ok": ok,
        "failed": failed,
        "cleaned": cleaned,
        "results": results,
    }
