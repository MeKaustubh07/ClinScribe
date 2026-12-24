"""Entry point for a host that runs one Streamlit program and nothing else
(Streamlit Community Cloud). Locally, use `make serve` and `make ui` instead.

Such a host gives no second process for the API, so this starts the API in a
background thread of the same process, on a port only this machine can reach, and
then shows the review screen. The screen still reaches the system through HTTP and in
no other way, so sign-in, roles, guest limits and the audit trail are exactly those
of the two-process setup.
"""

import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).parent / "src"))  # the package is not installed here

API_PORT = 8000
os.environ.setdefault("CLINSCRIBE_API_URL", f"http://127.0.0.1:{API_PORT}")
os.environ.setdefault(
    "CLINSCRIBE_MODEL_CACHE_DIR", str(Path(tempfile.gettempdir()) / "clinscribe-models")
)
# The host keeps secrets in its own store; the settings read environment variables.
try:
    for name, value in st.secrets.items():
        if name.startswith("CLINSCRIBE_") and isinstance(value, str | int | float | bool):
            os.environ.setdefault(name, str(value))
except FileNotFoundError:
    pass  # no secrets file: running locally from .env


@st.cache_resource(show_spinner="Starting up: loading the search models…")
def start_api() -> str | None:
    """Runs once per server process, however many visitors arrive. Returns an error
    message if the service cannot start, so the page can say why."""
    import httpx
    import uvicorn

    from clinscribe.api.build import NotConfigured, build_service
    from clinscribe.core.settings import get_settings

    try:
        api = build_service(get_settings())
    except NotConfigured as error:
        return str(error)
    server = uvicorn.Server(
        uvicorn.Config(api, host="127.0.0.1", port=API_PORT, log_level="warning")
    )
    threading.Thread(target=server.run, daemon=True, name="clinscribe-api").start()
    for _ in range(120):
        try:
            if httpx.get(f"http://127.0.0.1:{API_PORT}/health", timeout=2).status_code == 200:
                return None
        except httpx.HTTPError:
            time.sleep(0.5)
    return "the service did not start within a minute"


problem = start_api()
from clinscribe.ui.app import main  # noqa: E402  (after the path and environment are set)

if problem:
    st.set_page_config(page_title="ClinScribe")
    st.error(f"ClinScribe could not start: {problem}")
else:
    main()
