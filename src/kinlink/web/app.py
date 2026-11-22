from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from kinlink.sources import FILE_COLUMN
from kinlink.sources.csv_files import CsvFile
from kinlink.sources.uploads import Upload, UploadNotFoundError, suggest_mapping
from kinlink.store import Decision, QueueView
from kinlink.workspace import Workspace

MAX_UPLOAD_BYTES = 200 * 1024 * 1024
PAGE_SIZE = 50
_HERE = Path(__file__).parent
_log = logging.getLogger(__name__)


def create_app(workspace: Workspace) -> FastAPI:
    app = FastAPI(title="Kinlink", docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=_HERE / "static"), name="static")
    templates = Jinja2Templates(directory=_HERE / "templates")
    templates.env.globals["project"] = workspace.project
    templates.env.globals["accepts_uploads"] = workspace.project.source.type == "csv"
    store = workspace.store
    thresholds = workspace.project.thresholds
    display_columns = [c for c in workspace.source_columns if c != workspace.id_column]
    summary_columns = [
        c for spec in workspace.project.fields if spec.type == "person_name" for c in spec.columns
    ] or list(workspace.fields[0].source_columns)

    def page(request: Request, name: str, **context: object) -> HTMLResponse:
        return templates.TemplateResponse(request, name, context)

    def start_run() -> bool:
        if store.is_running():
            return False
        threading.Thread(target=_run_quietly, args=(workspace,), daemon=True).start()
        return True

    @app.get("/")
    def home() -> RedirectResponse:
        return RedirectResponse("/queue/review", status_code=303)

    @app.get("/queue/{view}", response_class=HTMLResponse)
    def queue(request: Request, view: QueueView, page_number: int = 1) -> HTMLResponse:
        offset = (max(page_number, 1) - 1) * PAGE_SIZE
        result = store.queue(view, thresholds, PAGE_SIZE, offset)
        ids = [i for pair in result.pairs for i in (pair.id_l, pair.id_r)]
        counts = {v.value: store.queue(v, thresholds, limit=0).total for v in QueueView}
        return page(
            request,
            "queue.html",
            view=view,
            result=result,
            records=store.records(ids),
            summary_columns=summary_columns,
            counts=counts,
            page_number=max(page_number, 1),
            pages=max(1, -(-result.total // PAGE_SIZE)),
        )

    @app.get("/pairs/{id_a}/{id_b}", response_class=HTMLResponse)
    def pair(
        request: Request, id_a: str, id_b: str, view: QueueView = QueueView.REVIEW
    ) -> HTMLResponse:
        found = store.pair(id_a, id_b)
        if found is None:
            raise HTTPException(404, "This pair is not in the latest run.")
        members = sorted(
            set(store.cluster_members(found.id_l)) | set(store.cluster_members(found.id_r))
        )
        records = store.records([found.id_l, found.id_r, *members])
        return page(
            request,
            "pair.html",
            pair=found,
            view=view,
            left=records.get(found.id_l, {}),
            right=records.get(found.id_r, {}),
            columns=[*display_columns, FILE_COLUMN],
            cluster=[(m, records.get(m, {})) for m in members] if len(members) > 2 else [],
            decisions=list(Decision),
        )

    @app.post("/pairs/{id_a}/{id_b}")
    def decide(
        id_a: str,
        id_b: str,
        decision: Annotated[Decision, Form()],
        view: Annotated[QueueView, Form()] = QueueView.REVIEW,
        note: Annotated[str, Form()] = "",
    ) -> RedirectResponse:
        if store.pair(id_a, id_b) is None:
            raise HTTPException(404, "This pair is not in the latest run.")
        store.decide(id_a, id_b, decision, note.strip())
        following = store.queue(view, thresholds, limit=1).pairs
        if view is not QueueView.DECIDED and following:
            nxt = following[0]
            return RedirectResponse(
                f"/pairs/{nxt.id_l}/{nxt.id_r}?view={view.value}", status_code=303
            )
        return RedirectResponse(f"/queue/{view.value}", status_code=303)

    @app.get("/runs", response_class=HTMLResponse)
    def runs(request: Request, busy: bool = False) -> HTMLResponse:
        return page(request, "runs.html", runs=store.runs(), busy=busy)

    @app.post("/runs")
    def run_now() -> RedirectResponse:
        started = start_run()
        return RedirectResponse("/runs" if started else "/runs?busy=true", status_code=303)

    @app.get("/uploads", response_class=HTMLResponse)
    def uploads(request: Request, error: str = "") -> HTMLResponse:
        _require_csv(workspace)
        return page(request, "uploads.html", uploads=workspace.uploads.all(), error=error)

    @app.post("/uploads")
    async def upload(file: Annotated[UploadFile, File()]) -> RedirectResponse:
        _require_csv(workspace)
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            return RedirectResponse("/uploads?error=too_large", status_code=303)
        if not data.strip():
            return RedirectResponse("/uploads?error=empty", status_code=303)
        saved = workspace.uploads.save(file.filename or "upload.csv", data)
        return RedirectResponse(f"/uploads/{saved.id}", status_code=303)

    @app.get("/uploads/{upload_id}", response_class=HTMLResponse)
    def upload_detail(request: Request, upload_id: str) -> HTMLResponse:
        _require_csv(workspace)
        found, csv_file = _upload(workspace, upload_id)
        expected = workspace.source_columns
        mapping = found.mapping or suggest_mapping(csv_file.headers, expected)
        return page(
            request,
            "upload.html",
            upload=found,
            csv=csv_file,
            expected=expected,
            mapping=mapping,
            preview=csv_file.records.head(5).fillna("").to_dict("records"),
        )

    @app.post("/uploads/{upload_id}")
    async def save_mapping(request: Request, upload_id: str) -> RedirectResponse:
        _require_csv(workspace)
        _, csv_file = _upload(workspace, upload_id)
        form = await request.form()
        mapping = {
            column: str(form[f"map__{column}"])
            for column in workspace.source_columns
            if form.get(f"map__{column}") in csv_file.headers
        }
        missing = [c for c in workspace.source_columns if c not in mapping]
        if missing:
            raise HTTPException(400, f"Choose a column for: {', '.join(missing)}")
        workspace.uploads.set_mapping(upload_id, mapping)
        if form.get("run_now"):
            start_run()
            return RedirectResponse("/runs", status_code=303)
        return RedirectResponse("/uploads", status_code=303)

    @app.post("/uploads/{upload_id}/delete")
    def delete_upload(upload_id: str) -> RedirectResponse:
        _require_csv(workspace)
        try:
            workspace.uploads.delete(upload_id)
        except UploadNotFoundError as error:
            raise HTTPException(404, "Upload not found.") from error
        return RedirectResponse("/uploads", status_code=303)

    return app


def _require_csv(workspace: Workspace) -> None:
    if workspace.project.source.type != "csv":
        raise HTTPException(404, "Uploads are available when the source type is csv.")


def _upload(workspace: Workspace, upload_id: str) -> tuple[Upload, CsvFile]:
    try:
        return workspace.uploads.get(upload_id), workspace.uploads.csv(upload_id)
    except UploadNotFoundError as error:
        raise HTTPException(404, "Upload not found.") from error


def _run_quietly(workspace: Workspace) -> None:
    try:
        workspace.run()
    except Exception:
        _log.exception("run failed")
