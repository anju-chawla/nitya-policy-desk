import logging

from app.core.request_context import RequestIdFilter


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s",
    )
    # On the handlers, so records from every logger (uvicorn, libraries) get a request id.
    for handler in logging.getLogger().handlers:
        handler.addFilter(RequestIdFilter())
