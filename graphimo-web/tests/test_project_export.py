from zipfile import ZipFile
from io import BytesIO

from fastapi.testclient import TestClient

from graphimo_web.project import Project
from graphimo_web.server import create_app


def test_python_export_downloads_workspace_sources_and_excludes_runtime_state(tmp_path):
    root = tmp_path / "workspace"
    (root / "groups").mkdir(parents=True)
    (root / ".graphimo" / "cache").mkdir(parents=True)
    (root / "pipeline.py").write_text(
        'if __name__ == "__main__":\n'
        "    # graphimo:run\n"
        "    pass\n"
        "    # graphimo:end\n",
        encoding="utf-8",
    )
    (root / "requirements.txt").write_text("numpy\n", encoding="utf-8")
    (root / "groups" / "__init__.py").write_text("", encoding="utf-8")
    (root / "groups" / "Research.py").write_text("def Research(): return 42\n", encoding="utf-8")
    (root / ".graphimo" / "cache" / "secret.py").write_text("token = 'private'\n", encoding="utf-8")
    notebook = root / "pipeline.py"
    project = Project(notebook)

    with TestClient(create_app(project, token="export-test")) as client:
        assert client.get("/api/export/python").status_code == 401
        response = client.get(
            "/api/export/python", headers={"X-Graphimo-Token": "export-test"}
        )

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert "attachment; filename=\"graphimo-python-project.zip\"" in response.headers["content-disposition"]
    with ZipFile(BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert {"pipeline.py", "groups/__init__.py", "groups/Research.py", "requirements.txt"} <= names
        assert "README-graphimo-export.md" in names
        assert not any(".graphimo" in name or "secret.py" in name for name in names)
