from fastapi import APIRouter, BackgroundTasks, Request, status

router = APIRouter(tags=["app"])


@router.post("/app/open", status_code=status.HTTP_202_ACCEPTED)
async def app_open(request: Request, background: BackgroundTasks) -> dict[str, object]:
    """Called by the frontend on every app load: starts guest cleanup in the background.

    Skipped when a cleanup started in the last 60 seconds.
    """
    trigger = request.app.state.cleanup
    if trigger.should_run():
        background.add_task(trigger.run)
    return {}
