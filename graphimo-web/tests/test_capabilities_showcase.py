"""Structural regression checks for the real, user-facing ML showcase."""

import ast
import subprocess
import sys
from io import BytesIO
from zipfile import ZipFile

from graphimo_web.extensions import ExtensionManager
from graphimo_web.project import Project
from graphimo_web.python_export import python_project_archive
from graphimo_web.scopes import ScopeManager
from examples.capabilities_showcase import NODE_SOURCE, create


def test_gallery_rows_keep_measured_metrics_and_compact_labels():
    namespace = {}
    exec(compile(NODE_SOURCE, "<capabilities-nodes>", "exec"), namespace)
    vision = {
        "vision": {
            "experiment": "Digits · multi-task + FGSM",
            "accuracy": 0.91,
            "fgsm_accuracy": 0.68,
            "fgsm_epsilon": 0.12,
            "robustness_curve": [],
        },
        "mae": {
            "experiment": "Digits · masked image reconstruction",
            "final_masked_mse": 0.17,
            "examples": 8,
        },
    }
    language = {"report": {"experiment": "Tiny Llama", "token_accuracy": 0.72, "perplexity": 4.2}}
    adversarial = {
        "report": {
            "experiment": "Digits · GAN",
            "generator_loss": 0.31,
            "real_detection_accuracy": 0.84,
        },
        "figure": None,
    }

    rows = namespace["prepare_gallery"](vision, language, adversarial)["rows"]

    assert [row["architecture"] for row in rows] == [
        "Multi-head MLP",
        "Self-attention",
        "Tiny Llama",
        "Generator / discriminator",
    ]
    assert rows[0]["display_model"] == "MLP · FGSM"
    assert rows[0]["display_result"] == "Acc 0.91 / FGSM 0.68 @ 0.12"
    assert rows[1]["display_result"] == "MSE 0.170 / 8 imgs"
    assert rows[2]["display_result"] == "Acc 0.72 / PPL 4.2"
    assert rows[3]["display_result"] == "G 0.31 / real 0.84"
    assert rows[0]["comparison_metrics"] == "accuracy 0.910000 · FGSM @ ε=0.12 0.680000"
    assert rows[1]["comparison_metrics"] == "masked MSE 0.170000 · images 8"
    assert rows[0]["canvas_metrics"] == "Acc 0.9100 · FGSM 0.6800 @ 0.12"
    assert rows[1]["canvas_metrics"] == "MSE 0.1700 · n=8"
    assert rows[2]["canvas_metrics"] == "Tok 0.7200 · PPL 4.2"
    assert rows[3]["canvas_metrics"] == "G 0.3100 · real 0.8400"
    assert '"Model": row["display_model"], "Run snapshot metrics": row["canvas_metrics"]' in NODE_SOURCE
    assert '"canvas_capabilities"' not in NODE_SOURCE
    bundled = namespace["collect_vision_results"]("mlp", "mlp-plot", "mae", "mae-plot")
    assert bundled == {
        "vision": "mlp",
        "vision_figure": "mlp-plot",
        "mae": "mae",
        "mae_figure": "mae-plot",
    }


def test_gallery_shows_interactive_curve_and_control_before_long_gan_figure():
    function = next(
        item for item in ast.parse(NODE_SOURCE).body
        if isinstance(item, ast.FunctionDef) and item.name == "interactive_gallery"
    )

    class DisplayCalls(ast.NodeVisitor):
        def __init__(self):
            self.arguments = []

        def visit_Call(self, node):
            if isinstance(node.func, ast.Name) and node.func.id == "display" and node.args:
                self.arguments.append(ast.unparse(node.args[0]))
            self.generic_visit(node)

    visitor = DisplayCalls()
    visitor.visit(function)
    display_arguments = visitor.arguments
    assert display_arguments.index("fig") < display_arguments.index("VBox([slider, label])")
    assert display_arguments.index("VBox([slider, label])") < display_arguments.index("gallery_data['gan_figure']")
    assert 'label.value = f"Measured curve · ε=' in NODE_SOURCE
    assert "the comparison table is a fixed run snapshot from the original FGSM evaluation" in NODE_SOURCE
    assert "HTML MIME · local and sanitized by the renderer" not in NODE_SOURCE
    assert "Research snapshot" in NODE_SOURCE
    assert "Research snapshot</strong>'" in NODE_SOURCE
    assert "· {len(rows)} connected experiment runs" in NODE_SOURCE
    assert "{len(rows)} connected experiment runs" in NODE_SOURCE


def test_capabilities_showcase_keeps_real_groups_and_pytorch_metablocks(tmp_path):
    path = create(tmp_path / "showcase")
    dependency_lines = (path.parent / "requirements.txt").read_text(encoding="utf-8").splitlines()
    assert dependency_lines == [
        "ipython==9.12.0",
        "matplotlib==3.10.3",
        "numpy==2.4.2",
        "pandas==2.3.1",
        "plotly==6.6.0",
        "scikit-learn==1.7.0",
        "torch==2.7.1",
    ]
    assert "Export portable Python project" in (path.parent / "README.md").read_text(encoding="utf-8")
    project = Project(path)
    scopes = ScopeManager(project)
    extensions = ExtensionManager(project)
    try:
        root = project.view()
        groups = {
            item["function"]: item
            for item in root["instances"]
            if item["definition"]["kind"] == "group"
        }
        assert set(groups) == {
            "VisionResearch",
            "LanguageResearch",
            "AdversarialResearch",
            "NotebookGallery",
        }
        assert len(root["edges"]) == 3
        root_positions = {item["function"]: item["position"] for item in root["instances"]}
        assert root_positions["VisionResearch"]["x"] == root_positions["LanguageResearch"]["x"]
        assert root_positions["LanguageResearch"]["x"] == root_positions["AdversarialResearch"]["x"]
        assert root_positions["VisionResearch"]["y"] < root_positions["LanguageResearch"]["y"]
        assert root_positions["LanguageResearch"]["y"] < root_positions["AdversarialResearch"]["y"]
        assert root_positions["LanguageResearch"]["y"] - root_positions["VisionResearch"]["y"] == 300
        assert root_positions["AdversarialResearch"]["y"] - root_positions["LanguageResearch"]["y"] == 300
        assert root_positions["NotebookGallery"]["x"] > root_positions["VisionResearch"]["x"]
        assert root_positions["NotebookGallery"]["y"] == 250, "the Gallery is centered beside the source column"
        assert root_positions["NotebookGallery"]["x"] - (
            root_positions["VisionResearch"]["x"]
            + root_positions["VisionResearch"]["width"]
        ) == 100, "the Gallery follows the source column with a clear gutter"
        assert root_positions["NotebookGallery"]["width"] == 560
        assert root_positions["VisionResearch"]["height"] == 260
        assert root_positions["LanguageResearch"]["height"] == 260
        assert root_positions["AdversarialResearch"]["height"] == 260
        assert root_positions["NotebookGallery"]["height"] == 460
        rectangles = [
            (p["x"], p["y"], p["x"] + p["width"], p["y"] + p["height"])
            for p in root_positions.values()
        ]
        assert max(rect[2] for rect in rectangles) <= 1000
        assert max(rect[3] for rect in rectangles) <= 950
        for i, a in enumerate(rectangles):
            for b in rectangles[i + 1 :]:
                assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]
        assert len(root["edges"]) == 3
        for edge in root["edges"]:
            source = next(item for item in root["instances"] if item["id"] == edge["source"])
            target = next(item for item in root["instances"] if item["id"] == edge["target"])
            assert source["position"]["x"] + source["position"]["width"] <= target["position"]["x"]

        vision = scopes.view(groups["VisionResearch"]["definition"]["scope"])
        nested_groups = [
            item for item in vision["instances"] if item["definition"]["kind"] == "group"
        ]
        metablocks = [item for item in vision["instances"] if item["definition"]["kind"] == "meta"]
        assert len(nested_groups) == 1
        assert nested_groups[0]["definition"]["name"] == "DigitPreparation"
        vision_meta_ids = {item["definition"]["scope"] for item in metablocks}
        assert {extensions.load(ident)["name"] for ident in vision_meta_ids} == {
            "DigitsMultiTaskMLP",
            "DigitPatchAttention",
        }
        gallery = scopes.view(groups["NotebookGallery"]["definition"]["scope"])
        gallery_comparison = next(
            item for item in gallery["instances"] if item["function"] == "compare_labs"
        )
        gallery_display = next(
            item for item in gallery["instances"] if item["function"] == "interactive_gallery"
        )
        assert any(
            edge["source"] == gallery_display["id"] and edge["target"] == gallery_comparison["id"]
            for edge in gallery["edges"]
        )
        assert len(vision["edges"]) >= 10
        vision_packager = next(
            item for item in vision["instances"] if item["function"] == "collect_vision_results"
        )
        vision_boundary = next(item for item in vision["instances"] if item["id"] == "group_outputs")
        assert any(edge["source"] == vision_packager["id"] and edge["target"] == "group_outputs"
                   for edge in vision["edges"])
        assert vision_boundary["bindings"]["vision_bundle"] == vision_packager["variable"]

        language = scopes.view(groups["LanguageResearch"]["definition"]["scope"])
        llama = next(item for item in language["instances"] if item["definition"]["kind"] == "meta")
        llama_record = extensions.load(llama["definition"]["scope"])
        assert llama_record["name"] == "TinyLlamaResearch"

        adversarial = scopes.view(groups["AdversarialResearch"]["definition"]["scope"])
        adversarial_models = [
            item for item in adversarial["instances"] if item["definition"]["kind"] == "meta"
        ]
        assert {
            extensions.load(item["definition"]["scope"])["name"] for item in adversarial_models
        } == {"DigitGenerator", "DigitDiscriminator"}
        gan_training = next(
            item for item in adversarial["instances"] if item["function"] == "train_digit_gan"
        )
        assert set(gan_training["bindings"]) >= {"generator", "discriminator", "x_train", "seed"}
        assert len(adversarial["edges"]) >= 5

        gallery = scopes.view(groups["NotebookGallery"]["definition"]["scope"])
        assert [port["name"] for port in gallery["group"]["inputs"]] == [
            "vision",
            "language",
            "adversarial",
        ]
        assert all(port["annotation"] == "dict" for port in gallery["group"]["inputs"])
        gallery_nodes = {
            item["function"]: item
            for item in gallery["instances"]
            if item["definition"]["kind"] == "node"
        }
        assert set(gallery_nodes) == {"prepare_gallery", "interactive_gallery", "compare_labs"}
        assert set(gallery_nodes["prepare_gallery"]["bindings"]) == {"vision", "language", "adversarial"}
        assert set(gallery_nodes["interactive_gallery"]["bindings"]) == {"gallery_data"}
        assert set(gallery_nodes["compare_labs"]["bindings"]) == {"gallery"}
        gallery_boundary = next(
            item for item in gallery["instances"] if item["id"] == "group_outputs"
        )
        comparison_edge = next(
            edge for edge in gallery["edges"]
            if edge["source"] == gallery_nodes["compare_labs"]["id"]
            and edge["target"] == "group_outputs"
        )
        assert comparison_edge["output"] == 0
        assert comparison_edge["input"] == "notebook_gallery_2"
        assert gallery_boundary["bindings"]["notebook_gallery_1"] == gallery_nodes[
            "interactive_gallery"
        ]["variable"]
        assert gallery_boundary["bindings"]["notebook_gallery_2"] == gallery_nodes[
            "compare_labs"
        ]["variable"]
        assert len(gallery["edges"]) == 7
        gallery_positions = {item["id"]: item["position"] for item in gallery["instances"]}
        row_ids = [
            "group_inputs",
            gallery_nodes["prepare_gallery"]["id"],
            gallery_nodes["interactive_gallery"]["id"],
            gallery_nodes["compare_labs"]["id"],
            "group_outputs",
        ]
        row_x = [gallery_positions[ident]["x"] for ident in row_ids]
        row_y = [gallery_positions[ident]["y"] for ident in row_ids]
        assert row_x == sorted(row_x)
        assert len(set(row_y)) == 1

        records = [extensions.load(path.stem) for path in extensions.dir.glob("*.json")]
        assert {item["name"] for item in records} == {
            "DigitsMultiTaskMLP",
            "DigitPatchAttention",
            "TinyLlamaResearch",
            "DigitGenerator",
            "DigitDiscriminator",
        }
        assert all(extensions.view(item["id"])["materialized"] for item in records)

        vision_training = [
            item
            for item in vision["instances"]
            if item["function"] in {"train_robust_multitask", "train_masked_autoencoder"}
        ]
        language_training = [
            item
            for item in language["instances"]
            if item["function"] == "train_tiny_language_model"
        ]
        assert len(vision_training) == 2 and len(language_training) == 1
        assert all(
            item["bindings"].get("seed") == "seed"
            for item in [*vision_training, *language_training]
        )

        comparison = gallery_nodes["compare_labs"]
        assert {item["name"] for item in comparison["definition"]["inputs"]} == {"gallery"}
        assert comparison["definition"]["inputs"][0]["annotation"] == "dict"
    finally:
        project.close()


def test_capabilities_showcase_ordinary_python_runs_are_deterministic(tmp_path):
    script = create(tmp_path / "deterministic-showcase")
    plain_runner = script.with_name("run_showcase_python.py")
    outputs = [
        subprocess.run(
            [sys.executable, str(script)],
            cwd=script.parent,
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout
        for _ in range(2)
    ]
    assert outputs[0] == outputs[1]
    assert "AdversarialResearch" in script.read_text(encoding="utf-8")

    plain_outputs = [
        subprocess.run(
            [sys.executable, str(plain_runner)],
            cwd=plain_runner.parent,
            check=True,
            capture_output=True,
            text=True,
            timeout=90,
        ).stdout
        for _ in range(2)
    ]
    assert plain_outputs[0] == plain_outputs[1]
    plain_python = plain_outputs[0]
    assert "Acc 0.9139 · FGSM 0.6750 @ 0.12" in plain_python
    assert "MSE 0.1687 · n=8" in plain_python
    assert "Tok 0.2812 · PPL" in plain_python
    assert "G 1.5831 · real" in plain_python

    project = Project(script)
    try:
        exported = python_project_archive(project)
    finally:
        project.close()
    portable_root = tmp_path / "portable-export"
    with ZipFile(BytesIO(exported)) as archive:
        archive.extractall(portable_root)
    portable_runner = portable_root / "run_showcase_python.py"
    portable_output = subprocess.run(
        [sys.executable, str(portable_runner)],
        cwd=portable_root,
        check=True,
        capture_output=True,
        text=True,
        timeout=90,
    ).stdout
    assert portable_output == plain_python
    assert "GAN · digits" in plain_python
    assert "<IPython.core.display" not in plain_python
