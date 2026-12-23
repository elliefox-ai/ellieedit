"""EllieEdit — unified ComfyUI image-tools PWA suite.

One FastAPI service: serves the PWA shell + static modules and hosts one
router per module. Module-shell principle: the shell stays dumb; adding a
tool = dropping in a module file + a FastAPI router.
"""

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import heapdebug as heapdebug_router
from .heapdebug import maybe_start
from .routers import dupe, facecycle, filters, foxden, gallery, library, pending, provenance, puppet, review, update, workflow_vault, worktags
logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(name)s %(levelname)s %(message)s")

HERE = Path(__file__).resolve().parent
STATIC_DIR = HERE.parent / "frontend"

app = FastAPI(title="EllieEdit", version="0.1.0")

app.include_router(dupe.router)
app.include_router(heapdebug_router.router)
app.include_router(facecycle.router)
app.include_router(filters.router)
app.include_router(foxden.router)
app.include_router(gallery.router)
app.include_router(library.router)
app.include_router(pending.router)
app.include_router(provenance.router)
app.include_router(puppet.router)
app.include_router(review.router)
app.include_router(update.router)
app.include_router(workflow_vault.router)
app.include_router(worktags.router)


@app.on_event("startup")
def _heap_debug():
    maybe_start()
    # Warm the provenance index in the background so the first search
    # after a restart is served, never blocked by the cold walk
    # (2026-12-11: a cold search held the endpoint for minutes).
    try:
        from backend.provenance_index import start_background_refresh
        from backend.routers.provenance import _roots
        start_background_refresh(_roots())
    except Exception:
        logging.getLogger("ellieedit").exception(
            "provenance index warm start failed")
    # Reveal-commit temp orphans (crash between temp write and
    # os.replace): sweep the bounded staging dirs a bound result
    # lives in — foxden delivery (flat) and the gallery tmp tree.
    # Deliberately NOT a recursive walk of the gallery/dupe roots
    # (slow mounts, huge trees); dests elsewhere are swept
    # opportunistically by the next commit in that directory, and
    # the dotfile .tmp shape is skipped by every listing/save path
    # meanwhile. Age-guarded inside the sweep.
    try:
        update.sweep_reveal_orphans([foxden.delivery_dir()])
        update.sweep_reveal_orphans([gallery.TMP_DIR], recursive=True)
    except Exception:
        logging.getLogger("ellieedit").exception(
            "reveal orphan sweep failed")


def _tmp_sweep():
    # Startup hygiene: migrate legacy repaint files out of the output root and
    # sweep stale intermediates (>24h) that a missed unlink left behind.
    removed = gallery.cleanup_tmp_dir()
    if removed:
        logging.getLogger("ellieedit").info(
            "startup tmp sweep: removed %d file(s)", removed)


@app.get("/health")
def health():
    return {"ok": True, "app": "ellieedit"}


class NoCacheStaticFiles(StaticFiles):
    """Static JS/CSS must revalidate every load. No Cache-Control header means
    Safari applies heuristic caching (10% of file age) and skips revalidation
    entirely on module imports — stale-module mixups on iPad Safari twice
    (fx-send-seed deploy 2026-10-26). ETag revalidation keeps 304s cheap."""

    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        if resp.headers.get("content-type", "").startswith(("text/javascript", "text/css")):
            resp.headers["Cache-Control"] = "no-cache"
        return resp


# Static shell last so API routes take precedence.
app.mount("/", NoCacheStaticFiles(directory=STATIC_DIR, html=True), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")
