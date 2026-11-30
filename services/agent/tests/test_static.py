from pathlib import Path
from typing import Any

from fakes import ScriptedModel, World
from fastapi.testclient import TestClient

from prosa_agent.api import create_app
from prosa_agent.config import Settings


def app_with(pg_url: str, static_dir: str | None) -> Any:
    world = World()
    settings = Settings(database_url=pg_url, operator_token="test-operator", static_dir=static_dir)
    return create_app(
        settings, model=ScriptedModel(), toolbox=world.toolbox, customer_toolbox=world.customer_toolbox
    )


def build(tmp_path: Path) -> str:
    (tmp_path / "widget" / "assets").mkdir(parents=True)
    (tmp_path / "console").mkdir()
    (tmp_path / "widget" / "widget.js").write_text("/* loader */")
    (tmp_path / "widget" / "frame.html").write_text("<title>Support chat</title>")
    (tmp_path / "console" / "index.html").write_text("<title>Prosa support console</title>")
    return str(tmp_path)


def test_widget_and_console_files_are_served_without_a_token(pg_url: str, conn: Any, tmp_path: Path) -> None:
    with TestClient(app_with(pg_url, build(tmp_path))) as client:
        script = client.get("/widget/widget.js")
        assert script.status_code == 200 and "loader" in script.text
        assert "javascript" in script.headers["content-type"]
        assert "Support chat" in client.get("/widget/frame.html").text
        assert "Prosa support console" in client.get("/console/").text
        assert client.get("/console", follow_redirects=True).status_code == 200
        assert client.get("/widget/nope.js").status_code == 404
        # the widget API still answers under the same prefix
        assert client.post("/widget/api/conversations").status_code == 201


def test_no_static_dir_serves_nothing(pg_url: str, conn: Any) -> None:
    with TestClient(app_with(pg_url, None)) as client:
        assert client.get("/widget/widget.js").status_code == 404
        assert client.get("/console/").status_code == 404
