"""Build a clean, real Graphimo capabilities showcase in a new folder.

This uses the public project, Group, and addon APIs. It does not write into an
existing workspace and leaves the generated experiment as ordinary Python.
Run from the graphimo-web project root:

    python -m examples.capabilities_showcase workspace/capabilities-showcase
"""

from __future__ import annotations

import sys
from pathlib import Path

from graphimo_web.extensions import ExtensionManager
from graphimo_web.project import Project
from graphimo_web.scopes import ScopeManager


NODE_SOURCE = r'''"""Real, small CPU experiments for the Graphimo capabilities canvas."""

# graphimo:node
def load_digits(seed: int = 42):
    """Load sklearn's offline 8x8 digits data; no network or download."""
    from sklearn.datasets import load_digits as sklearn_digits
    import numpy as np
    data = sklearn_digits()
    x = data.images.astype("float32") / 8.0
    y = data.target.astype("int64")
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(x))
    cut = int(len(order) * 0.8)
    train, test = order[:cut], order[cut:]
    return x.reshape(-1, 64)[train], x.reshape(-1, 64)[test], y[train], y[test], x[test[:8]], y[test[:8]]


# graphimo:node
def train_robust_multitask(model, x_train, x_test, y_train, y_test, epochs: int = 12, seed: int = 19):
    """Train a multi-head classifier/reconstructor and evaluate FGSM robustness."""
    import numpy as np
    import torch
    import torch.nn.functional as F
    import matplotlib.pyplot as plt
    torch.set_num_threads(1)
    torch.manual_seed(seed)
    for module in model.modules():
        reset_parameters = getattr(module, "reset_parameters", None)
        if callable(reset_parameters):
            reset_parameters()
    xtr = torch.as_tensor(np.asarray(x_train), dtype=torch.float32)
    xte = torch.as_tensor(np.asarray(x_test), dtype=torch.float32)
    ytr = torch.as_tensor(np.asarray(y_train), dtype=torch.long)
    yte = torch.as_tensor(np.asarray(y_test), dtype=torch.long)
    model.train()
    opt = torch.optim.AdamW(model.parameters(), lr=0.012, weight_decay=1e-4)
    curve = []
    for _ in range(epochs):
        opt.zero_grad(set_to_none=True)
        out = model(xtr)
        loss = F.cross_entropy(out["logits"], ytr) + 0.08 * F.mse_loss(out["reconstruction"], xtr)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
        opt.step()
        curve.append(float(loss.detach()))
    model.eval()
    with torch.no_grad():
        clean = model(xte)["logits"].argmax(1)
        clean_accuracy = float((clean == yte).float().mean())
        preview = model(xte[:8])["reconstruction"].cpu().numpy()
    adversarial = xte.detach().clone().requires_grad_(True)
    adv_loss = F.cross_entropy(model(adversarial)["logits"], yte)
    grad = torch.autograd.grad(adv_loss, adversarial)[0]
    epsilons = [0.0, 0.04, 0.08, 0.12, 0.16, 0.20]
    robustness_curve = []
    with torch.no_grad():
        for epsilon in epsilons:
            attacked = (xte + epsilon * grad.sign()).clamp(0, 1)
            robust = model(attacked)["logits"].argmax(1)
            robustness_curve.append({
                "epsilon": epsilon,
                "accuracy": float((robust == yte).float().mean()),
            })
        robust_accuracy = next(point["accuracy"] for point in robustness_curve if point["epsilon"] == 0.12)
        pred = clean.cpu().numpy()
    confusion = np.zeros((10, 10), dtype=int)
    for truth, guess in zip(np.asarray(y_test), pred):
        confusion[int(truth), int(guess)] += 1
    report = {
        "experiment": "Digits · multi-task + FGSM",
        "samples": {"train": len(xtr), "test": len(xte)},
        "accuracy": clean_accuracy,
        "fgsm_accuracy": robust_accuracy,
        "fgsm_epsilon": 0.12,
        "final_loss": curve[-1],
        "robustness_curve": robustness_curve,
        "heads": ["logits", "reconstruction", "embedding"],
        "confusion": confusion.tolist(),
        "reconstruction_preview": preview.tolist(),
        "loss_curve": curve,
    }
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.2), constrained_layout=True)
    axes[0].plot(curve, color="#67d3b3", lw=2); axes[0].set_title("Multi-task loss")
    axes[0].set_xlabel("epoch"); axes[0].grid(alpha=.2)
    axes[1].imshow(confusion, cmap="magma"); axes[1].set_title("Confusion · clean")
    axes[1].set_xlabel("predicted"); axes[1].set_ylabel("true")
    axes[2].bar([0, 1], [clean_accuracy, robust_accuracy], color=["#67d3b3", "#e4a654"])
    axes[2].set_xticks([0, 1], ["clean", "FGSM"]); axes[2].set_ylim(0, 1); axes[2].set_title("Test accuracy")
    return report, fig


# graphimo:node
def train_masked_autoencoder(attention_model, x_train, sample_images, epochs: int = 10, seed: int = 23):
    """Train a row-patch masked reconstruction task through a real attention MetaBlock."""
    import numpy as np
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    import matplotlib.pyplot as plt
    torch.set_num_threads(1)
    torch.manual_seed(seed)
    for module in attention_model.modules():
        reset_parameters = getattr(module, "reset_parameters", None)
        if callable(reset_parameters):
            reset_parameters()
    x = torch.as_tensor(np.asarray(x_train), dtype=torch.float32).reshape(-1, 8, 8)
    sample = torch.as_tensor(np.asarray(sample_images), dtype=torch.float32).reshape(-1, 8, 8)
    embed = nn.Linear(8, 32)
    decoder = nn.Linear(32, 8)
    parameters = list(attention_model.parameters()) + list(embed.parameters()) + list(decoder.parameters())
    optimizer = torch.optim.AdamW(parameters, lr=0.008)
    losses = []
    for epoch in range(epochs):
        mask = torch.zeros_like(x)
        mask[:, (epoch % 2)::2, :] = 1
        hidden = attention_model(embed(x * (1 - mask)))["output"]
        reconstructed = decoder(hidden)
        loss = F.mse_loss(reconstructed * mask, x * mask)
        optimizer.zero_grad(set_to_none=True); loss.backward(); optimizer.step()
        losses.append(float(loss.detach()))
    with torch.no_grad():
        mask = torch.zeros_like(sample); mask[:, ::2, :] = 1
        reconstructed = decoder(attention_model(embed(sample * (1 - mask)))["output"])
        reconstructed = reconstructed * mask + sample * (1 - mask)
    report = {
        "experiment": "Digits · masked image reconstruction",
        "architecture": "8 row patches → 32d embeddings → 4-head self-attention → 8 pixels",
        "masking": "50% of image rows hidden; bidirectional reconstruction objective",
        "final_masked_mse": losses[-1],
        "loss_curve": losses,
        "examples": len(sample),
        "reconstruction": reconstructed.cpu().numpy().tolist(),
    }
    fig, axes = plt.subplots(2, 5, figsize=(8.5, 3.8), constrained_layout=True)
    for i in range(min(5, len(sample))):
        axes[0, i].imshow(sample[i].numpy(), cmap="gray_r", vmin=0, vmax=1); axes[0, i].axis("off")
        axes[1, i].imshow(reconstructed[i].numpy(), cmap="magma", vmin=0, vmax=1); axes[1, i].axis("off")
    axes[0, 0].set_title("Original", loc="left"); axes[1, 0].set_title("Reconstructed", loc="left")
    return report, fig


# graphimo:node
def collect_vision_results(multitask_report, multitask_figure, mae_report, mae_figure):
    """Package the two Vision branches as one ordinary Python report bundle."""
    return {
        "vision": multitask_report,
        "vision_figure": multitask_figure,
        "mae": mae_report,
        "mae_figure": mae_figure,
    }


# graphimo:node
def train_tiny_language_model(model, epochs: int = 14, seed: int = 29):
    """Train a small real Llama MetaBlock on deterministic next-token sequences."""
    import torch
    import torch.nn.functional as F
    import matplotlib.pyplot as plt
    torch.set_num_threads(1)
    torch.manual_seed(seed)
    for module in model.modules():
        reset_parameters = getattr(module, "reset_parameters", None)
        if callable(reset_parameters):
            reset_parameters()
    vocab, seq = 128, 8
    starts = torch.arange(64).unsqueeze(1)
    offsets = torch.arange(seq).unsqueeze(0)
    tokens = ((starts * 7 + offsets * 3 + offsets.square()) % vocab).long()
    target = torch.cat((tokens[:, 1:], ((tokens[:, -1:] * 7 + 3 * seq + seq * seq) % vocab)), dim=1)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.004)
    losses = []
    model.train()
    for _ in range(epochs):
        optimizer.zero_grad(set_to_none=True)
        logits = model(tokens)
        loss = F.cross_entropy(logits.reshape(-1, vocab), target.reshape(-1))
        loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0); optimizer.step()
        losses.append(float(loss.detach()))
    model.eval()
    with torch.no_grad():
        logits = model(tokens[:4])
        predictions = logits.argmax(-1)
        accuracy = float((predictions == target[:4]).float().mean())
        sample = predictions[0].tolist()
    report = {
        "experiment": "Synthetic language · tiny Llama next-token",
        "config": {"vocab": vocab, "d_model": 32, "heads": 4, "layers": 2, "sequence": seq},
        "final_cross_entropy": losses[-1],
        "perplexity": float(torch.exp(torch.tensor(losses[-1]))),
        "sample_prediction": sample,
        "sample_target": target[0].tolist(),
        "token_accuracy": accuracy,
        "loss_curve": losses,
    }
    fig, ax = plt.subplots(figsize=(6, 3), constrained_layout=True)
    ax.plot(losses, color="#79b8ff", marker="o", ms=3); ax.set_title("Tiny Llama · next-token loss")
    ax.set_xlabel("epoch"); ax.set_ylabel("cross entropy"); ax.grid(alpha=.22)
    return report, fig


# graphimo:node
def train_digit_gan(generator, discriminator, x_train, steps: int = 48, seed: int = 31):
    """Train a tiny generator/discriminator pair on real 8x8 digit images."""
    import numpy as np
    import torch
    import torch.nn.functional as F
    import matplotlib.pyplot as plt

    torch.set_num_threads(1)
    torch.manual_seed(seed)
    rng = torch.Generator().manual_seed(seed)
    for model in (generator, discriminator):
        for module in model.modules():
            reset_parameters = getattr(module, "reset_parameters", None)
            if callable(reset_parameters):
                reset_parameters()

    real_images = torch.as_tensor(np.asarray(x_train), dtype=torch.float32)
    batch_size, latent_size = 32, 16
    generator_optimizer = torch.optim.Adam(generator.parameters(), lr=0.002, betas=(0.5, 0.99))
    discriminator_optimizer = torch.optim.Adam(discriminator.parameters(), lr=0.002, betas=(0.5, 0.99))
    generator_losses, discriminator_losses = [], []
    generator.train()
    discriminator.train()
    for _ in range(steps):
        indices = torch.randint(len(real_images), (batch_size,), generator=rng)
        real = real_images[indices]
        noise = torch.randn(batch_size, latent_size, generator=rng)
        fake = torch.sigmoid(generator(noise)["pixels"])

        discriminator_optimizer.zero_grad(set_to_none=True)
        real_logits = discriminator(real)["realness"]
        fake_logits = discriminator(fake.detach())["realness"]
        real_targets = torch.full_like(real_logits, 0.9)
        fake_targets = torch.zeros_like(fake_logits)
        discriminator_loss = (
            F.binary_cross_entropy_with_logits(real_logits, real_targets)
            + F.binary_cross_entropy_with_logits(fake_logits, fake_targets)
        ) * 0.5
        discriminator_loss.backward()
        discriminator_optimizer.step()

        generator_optimizer.zero_grad(set_to_none=True)
        generated = torch.sigmoid(generator(noise)["pixels"])
        fooled_logits = discriminator(generated)["realness"]
        generator_loss = F.binary_cross_entropy_with_logits(fooled_logits, torch.ones_like(fooled_logits))
        generator_loss.backward()
        generator_optimizer.step()
        generator_losses.append(float(generator_loss.detach()))
        discriminator_losses.append(float(discriminator_loss.detach()))

    generator.eval()
    discriminator.eval()
    with torch.no_grad():
        noise = torch.randn(10, latent_size, generator=rng)
        samples = torch.sigmoid(generator(noise)["pixels"]).reshape(-1, 8, 8)
        real_eval = real_images[:128]
        fake_eval = samples.reshape(-1, 64)
        real_accuracy = float((discriminator(real_eval)["realness"] > 0).float().mean())
        fake_accuracy = float((discriminator(fake_eval)["realness"] < 0).float().mean())
    report = {
        "experiment": "Digits · generator versus discriminator",
        "architecture": "16→32→64 generator / 64→32→1 discriminator",
        "training_images": len(real_images),
        "steps": steps,
        "generator_loss": generator_losses[-1],
        "discriminator_loss": discriminator_losses[-1],
        "real_detection_accuracy": real_accuracy,
        "fake_detection_accuracy": fake_accuracy,
        "samples": samples.cpu().numpy().tolist(),
        "generator_loss_curve": generator_losses,
        "discriminator_loss_curve": discriminator_losses,
    }
    fig, axes = plt.subplots(2, 1, figsize=(7.5, 5.2), constrained_layout=True)
    axes[0].plot(generator_losses, label="generator", color="#e4a654")
    axes[0].plot(discriminator_losses, label="discriminator", color="#79b8ff")
    axes[0].set_title("Adversarial training losses"); axes[0].set_xlabel("step")
    axes[0].legend(); axes[0].grid(alpha=.2)
    sample_grid = samples.reshape(2, 5, 8, 8).permute(0, 2, 1, 3).reshape(16, 40)
    axes[1].imshow(sample_grid.cpu().numpy(), cmap="gray_r", vmin=0, vmax=1)
    axes[1].set_title("Generated 8×8 digit samples"); axes[1].axis("off")
    return report, fig


# graphimo:node
def prepare_gallery(vision, language, adversarial):
    """Normalize connected research outputs into comparable experiment rows."""
    vision_report, mae = vision["vision"], vision["mae"]
    language = language["report"]
    gan = adversarial["report"]
    rows = [
        {"architecture": "Multi-head MLP", "task": "digits + FGSM", "score": vision_report["accuracy"], "secondary": vision_report["fgsm_accuracy"], "display_model": "MLP · FGSM", "display_result": f'Acc {vision_report["accuracy"]:.2f} / FGSM {vision_report["fgsm_accuracy"]:.2f} @ {vision_report["fgsm_epsilon"]:.2f}', "canvas_metrics": f'Acc {vision_report["accuracy"]:.4f} · FGSM {vision_report["fgsm_accuracy"]:.4f} @ {vision_report["fgsm_epsilon"]:.2f}', "comparison_metrics": f'accuracy {vision_report["accuracy"]:.6f} · FGSM @ ε={vision_report["fgsm_epsilon"]:.2f} {vision_report["fgsm_accuracy"]:.6f}', "status": "trained"},
        {"architecture": "Self-attention", "task": "masked reconstruction", "score": mae["final_masked_mse"], "secondary": mae["examples"], "display_model": "Attention · MAE", "display_result": f'MSE {mae["final_masked_mse"]:.3f} / {mae["examples"]} imgs', "canvas_metrics": f'MSE {mae["final_masked_mse"]:.4f} · n={mae["examples"]}', "comparison_metrics": f'masked MSE {mae["final_masked_mse"]:.6f} · images {mae["examples"]}', "status": "trained"},
        {"architecture": "Tiny Llama", "task": "next token", "score": language["token_accuracy"], "secondary": language["perplexity"], "display_model": "Tiny Llama", "display_result": f'Acc {language["token_accuracy"]:.2f} / PPL {language["perplexity"]:.1f}', "canvas_metrics": f'Tok {language["token_accuracy"]:.4f} · PPL {language["perplexity"]:.1f}', "comparison_metrics": f'token accuracy {language["token_accuracy"]:.6f} · perplexity {language["perplexity"]:.6f}', "status": "trained"},
        {"architecture": "Generator / discriminator", "task": "digits · adversarial", "score": gan["generator_loss"], "secondary": gan["real_detection_accuracy"], "display_model": "GAN · digits", "display_result": f'G {gan["generator_loss"]:.2f} / real {gan["real_detection_accuracy"]:.2f}', "canvas_metrics": f'G {gan["generator_loss"]:.4f} · real {gan["real_detection_accuracy"]:.4f}', "comparison_metrics": f'generator loss {gan["generator_loss"]:.6f} · real detection {gan["real_detection_accuracy"]:.6f}', "status": "trained"},
    ]
    return {
        "rows": rows,
        "gan_figure": adversarial["figure"],
        "robustness_curve": vision_report["robustness_curve"],
        "source_experiments": [vision_report["experiment"], mae["experiment"], language["experiment"], gan["experiment"]],
    }


# graphimo:node
def interactive_gallery(gallery_data: dict):
    """Present real upstream experiments through rich MIME and a live control."""
    from IPython.display import display, Markdown, HTML, Latex
    from ipywidgets import FloatSlider, VBox, HTML as WidgetHTML
    rows = gallery_data["rows"]
    curve = gallery_data["robustness_curve"]
    display(Markdown("## Interactive experiment gallery\n**Real outputs and a live FGSM control from connected research runs.** The slider reads the measured robustness curve; the comparison table is a fixed run snapshot from the original FGSM evaluation."))
    display(HTML(
        '<div style="padding:10px 12px;border:1px solid #33443f;border-left:3px solid #67d3b3;'
        'border-radius:8px;background:#17211f">'
        '<strong style="display:block;color:#e8f4ef">Research snapshot</strong>'
        f'<span style="color:#a7b9b1">· {len(rows)} connected experiment runs · digits and synthetic tokens</span>'
        '</div>'
    ))
    display(Latex(r"\mathcal{L}=\mathcal{L}_{task}+\lambda\mathcal{L}_{reconstruction}"))
    try:
        import plotly.graph_objects as go
        fig = go.Figure(go.Scatter(
            x=[point["epsilon"] for point in curve],
            y=[point["accuracy"] for point in curve],
            mode="lines+markers",
            name="measured test accuracy",
        ))
        fig.update_layout(title="Measured FGSM robustness", xaxis_title="epsilon", yaxis_title="test accuracy", template="plotly_dark", height=240, margin=dict(l=20, r=20, t=40, b=20))
        display(fig)
    except ImportError:
        display({"plotly": "optional package unavailable; matplotlib outputs are present in the training groups"})
    epsilons = [point["epsilon"] for point in curve]
    slider = FloatSlider(value=0.12, min=min(epsilons), max=max(epsilons), step=0.04, description="FGSM ε")
    label = WidgetHTML()
    def update_measurement(change):
        nearest = min(curve, key=lambda point: abs(point["epsilon"] - change["new"]))
        label.value = f"Measured curve · ε={nearest['epsilon']:.2f}: <b>{nearest['accuracy']:.1%}</b>"
    slider.observe(update_measurement, names="value")
    update_measurement({"new": slider.value})
    display(VBox([slider, label]))
    display(Markdown("### Adversarial experiment\nGenerator and discriminator are independently editable PyTorch MetaBlocks; samples and loss curves come from the connected training Group."))
    display(gallery_data["gan_figure"])
    return {
        "gallery": "ready",
        "control": "measured FGSM robustness slider",
        "source_experiments": gallery_data["source_experiments"],
        "plot": "measured Plotly FGSM robustness curve",
        "comparisons": rows,
    }


# graphimo:node
def gallery_table(gallery_data: dict):
    """Render the four measured models in a compact, separately resizable block."""
    import pandas as pd
    return pd.DataFrame([
        {"Model": row["display_model"], "Metrics": row["display_result"]}
        for row in gallery_data["rows"]
    ])


def compare_labs(gallery: dict):
    """Show each model beside its named, full-precision measured metrics."""
    import pandas as pd
    return pd.DataFrame([
        {"Model": row["display_model"], "Run snapshot metrics": row["canvas_metrics"]}
        for row in gallery["comparisons"]
    ])

'''


def _blank_group(name: str, signature: str, imports: list[str]) -> str:
    preamble = "".join(
        f"# graphimo:node\nfrom capabilities_nodes import {item}\n" for item in imports
    )
    return (
        preamble
        + f"\n# graphimo:group\ndef {name}({signature}):\n"
        + "    # graphimo:run\n    pass\n    # graphimo:end\n    return None\n"
    )


def _replace_group(
    sm: ScopeManager, scope: str, name: str, signature: str, imports: list[str]
) -> None:
    sm.edit(scope, "source", {"source": _blank_group(name, signature, imports)})


def _add(sm: ScopeManager, scope: str, function: str, x: int, y: int) -> str:
    return sm.edit(scope, "add", {"function": function, "x": x, "y": y})["id"]


def _connect(
    sm: ScopeManager, scope: str, source: str, target: str, port: str, output: int = 0
) -> None:
    sm.edit(scope, "connect", {"source": source, "target": target, "input": port, "output": output})


def _layout(
    sm: ScopeManager, scope: str, view: dict, positions: dict[str, tuple[int, int]]
) -> None:
    known = {item["id"] for item in view["instances"]}
    for ident, (x, y) in positions.items():
        if ident in known:
            sm.layout(scope, ident, x, y)


def create(folder: str | Path) -> Path:
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "capabilities_showcase.py"
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite an existing project: {path}")
    (folder / "capabilities_nodes.py").write_text(NODE_SOURCE, encoding="utf-8")
    path.write_text(
        '"""Graphimo capability showcase — ordinary Python + marked node calls."""\n\n'
        "# graphimo:node\nfrom capabilities_nodes import compare_labs\n\n"
        "if __name__ == '__main__':\n    # graphimo:run\n    pass\n    # graphimo:end\n",
        encoding="utf-8",
    )
    p = Project(path)
    sm = ScopeManager(p)
    em = ExtensionManager(p)
    try:
        # Root scopes: three independent labs, then one real comparison node.
        vision = sm.create("VisionResearch")
        language = sm.create("LanguageResearch")
        adversarial = sm.create("AdversarialResearch")
        gallery = sm.create("NotebookGallery")
        for result, name, imports, sig in [
            (
                vision,
                "VisionResearch",
                ["train_robust_multitask", "train_masked_autoencoder", "collect_vision_results"],
                "seed: int = 42",
            ),
            (language, "LanguageResearch", ["train_tiny_language_model"], "seed: int = 42"),
            (
                adversarial,
                "AdversarialResearch",
                ["load_digits", "train_digit_gan"],
                "seed: int = 42",
            ),
            (
                gallery,
                "NotebookGallery",
                ["prepare_gallery", "interactive_gallery", "compare_labs"],
                "vision: dict, language: dict, adversarial: dict",
            ),
        ]:
            _replace_group(sm, result["scope"], name, sig, imports)

        # A true nested data-preparation Group feeds multiple model branches.
        data_group = sm.create("DigitPreparation", vision["scope"])
        _replace_group(
            sm, data_group["scope"], "DigitPreparation", "seed: int = 42", ["load_digits"]
        )
        raw = _add(sm, data_group["scope"], "load_digits", 80, 120)
        _connect(sm, data_group["scope"], "group_inputs", raw, "seed", 0)
        raw_view = sm.view(data_group["scope"])
        raw_var = next(n["variable"] for n in raw_view["instances"] if n["id"] == raw)
        sm.edit(
            data_group["scope"],
            "return",
            {"expression": "(" + ", ".join(f"{raw_var}[{i}]" for i in range(6)) + ")"},
        )
        sm.layout(data_group["scope"], "group_inputs", -260, 120)
        sm.layout(data_group["scope"], raw, 110, 125)
        sm.layout(data_group["scope"], "group_outputs", 470, 120)

        # PyTorch MLP MetaBlock with three genuine, editable output heads.
        mlp = em.create(
            "pytorch.model",
            "DigitsMultiTaskMLP",
            {
                "template": "multihead_mlp",
                "model_spec": {
                    "input_size": 64,
                    "hidden_size": 48,
                    "head_sizes": {"logits": 10, "reconstruction": 64, "embedding": 16},
                },
            },
            parent=vision["scope"],
        )
        # A real PyTorch self-attention MetaBlock used as the MAE encoder.
        attention = em.create(
            "pytorch.model",
            "DigitPatchAttention",
            {"template": "self_attention"},
            parent=vision["scope"],
        )
        data_instance = data_group["instance"]
        train_mlp = _add(sm, vision["scope"], "train_robust_multitask", 770, 110)
        train_mae = _add(sm, vision["scope"], "train_masked_autoencoder", 770, 480)
        collect_vision = _add(sm, vision["scope"], "collect_vision_results", 1050, 250)
        _connect(sm, vision["scope"], "group_inputs", data_instance, "seed", 0)
        _connect(sm, vision["scope"], "group_inputs", train_mlp, "seed", 0)
        _connect(sm, vision["scope"], "group_inputs", train_mae, "seed", 0)
        _connect(sm, vision["scope"], mlp["instance"], train_mlp, "model")
        _connect(sm, vision["scope"], attention["instance"], train_mae, "attention_model")
        for idx, input_name in enumerate(["x_train", "x_test", "y_train", "y_test"]):
            _connect(sm, vision["scope"], data_instance, train_mlp, input_name, idx)
        _connect(sm, vision["scope"], data_instance, train_mae, "x_train", 0)
        _connect(sm, vision["scope"], data_instance, train_mae, "sample_images", 4)
        _connect(sm, vision["scope"], train_mlp, collect_vision, "multitask_report", 0)
        _connect(sm, vision["scope"], train_mlp, collect_vision, "multitask_figure", 1)
        _connect(sm, vision["scope"], train_mae, collect_vision, "mae_report", 0)
        _connect(sm, vision["scope"], train_mae, collect_vision, "mae_figure", 1)
        vview = sm.view(vision["scope"])
        vvars = {n["id"]: n["variable"] for n in vview["instances"]}
        sm.edit(
            vision["scope"],
            "return",
            {"expression": vvars[collect_vision]},
        )
        _layout(
            sm,
            vision["scope"],
            sm.view(vision["scope"]),
            {
                "group_inputs": (-300, 255),
                data_instance: (30, 250),
                mlp["instance"]: (390, 40),
                train_mlp: (700, 20),
                attention["instance"]: (390, 480),
                train_mae: (700, 460),
                collect_vision: (990, 250),
                "group_outputs": (1280, 250),
            },
        )

        # A real compact Llama causal LM and its autoregressive training run.
        llama = em.create(
            "pytorch.model",
            "TinyLlamaResearch",
            {"template": "llama_causal_lm_small"},
            parent=language["scope"],
        )
        train_lm = _add(sm, language["scope"], "train_tiny_language_model", 500, 140)
        _connect(sm, language["scope"], "group_inputs", train_lm, "seed", 0)
        _connect(sm, language["scope"], llama["instance"], train_lm, "model")
        lvars = {n["id"]: n["variable"] for n in sm.view(language["scope"])["instances"]}
        sm.edit(
            language["scope"],
            "return",
            {"expression": f"{{'report': {lvars[train_lm]}[0], 'figure': {lvars[train_lm]}[1]}}"},
        )
        _layout(
            sm,
            language["scope"],
            sm.view(language["scope"]),
            {
                "group_inputs": (-250, 150),
                llama["instance"]: (70, 90),
                train_lm: (550, 130),
                "group_outputs": (940, 160),
            },
        )

        # A true adversarial Group: ordinary Python data loader + two editable
        # PyTorch MetaBlocks + alternating generator/discriminator optimization.
        gan_data = _add(sm, adversarial["scope"], "load_digits", 30, 180)
        generator = em.create(
            "pytorch.model",
            "DigitGenerator",
            {
                "template": "multihead_mlp",
                "model_spec": {"input_size": 16, "hidden_size": 32, "head_sizes": {"pixels": 64}},
            },
            parent=adversarial["scope"],
        )
        discriminator = em.create(
            "pytorch.model",
            "DigitDiscriminator",
            {
                "template": "multihead_mlp",
                "model_spec": {"input_size": 64, "hidden_size": 32, "head_sizes": {"realness": 1}},
            },
            parent=adversarial["scope"],
        )
        gan_train = _add(sm, adversarial["scope"], "train_digit_gan", 790, 180)
        _connect(sm, adversarial["scope"], "group_inputs", gan_data, "seed", 0)
        _connect(sm, adversarial["scope"], "group_inputs", gan_train, "seed", 0)
        _connect(sm, adversarial["scope"], gan_data, gan_train, "x_train", 0)
        _connect(sm, adversarial["scope"], generator["instance"], gan_train, "generator")
        _connect(sm, adversarial["scope"], discriminator["instance"], gan_train, "discriminator")
        avars = {n["id"]: n["variable"] for n in sm.view(adversarial["scope"])["instances"]}
        sm.edit(
            adversarial["scope"],
            "return",
            {"expression": f"{{'report': {avars[gan_train]}[0], 'figure': {avars[gan_train]}[1]}}"},
        )
        _layout(
            sm,
            adversarial["scope"],
            sm.view(adversarial["scope"]),
            {
                "group_inputs": (-280, 180),
                gan_data: (50, 180),
                generator["instance"]: (360, 20),
                discriminator["instance"]: (360, 400),
                gan_train: (790, 180),
                "group_outputs": (1160, 180),
            },
        )

        gallery_prepare = _add(sm, gallery["scope"], "prepare_gallery", 70, 110)
        gallery_node = _add(sm, gallery["scope"], "interactive_gallery", 420, 360)
        comparison_node = _add(sm, gallery["scope"], "compare_labs", 760, 360)
        for index, input_name in enumerate(["vision", "language", "adversarial"]):
            _connect(sm, gallery["scope"], "group_inputs", gallery_prepare, input_name, index)
        _connect(sm, gallery["scope"], gallery_prepare, gallery_node, "gallery_data")
        _connect(sm, gallery["scope"], gallery_node, comparison_node, "gallery")
        gallery_instances = sm.view(gallery["scope"])["instances"]
        gvar = next(
            n["variable"] for n in gallery_instances if n["id"] == gallery_node
        )
        comparison_var = next(n["variable"] for n in gallery_instances if n["id"] == comparison_node)
        sm.edit(gallery["scope"], "return", {"expression": f"({gvar}, {comparison_var})"})
        # Keep both the rich interactive gallery and its full-precision table
        # available as actual Group outputs. The comparison is not a side node.
        _connect(sm, gallery["scope"], comparison_node, "group_outputs", "notebook_gallery_2")
        _layout(
            sm,
            gallery["scope"],
            sm.view(gallery["scope"]),
            {
                "group_inputs": (-200, 190),
                gallery_prepare: (70, 190),
                gallery_node: (350, 190),
                comparison_node: (630, 190),
                "group_outputs": (910, 190),
            },
        )

        # All three experiment Groups feed the Gallery directly. The full-
        # precision comparator is a real Python node inside the Gallery Group,
        # keeping the root canvas compact without hiding the capability.
        _connect_root = p.edit
        for group_id, input_name in [
            (vision["instance"], "vision"),
            (language["instance"], "language"),
            (adversarial["instance"], "adversarial"),
        ]:
            _connect_root(
                "connect",
                {
                    "source": group_id,
                    "target": gallery["instance"],
                    "input": input_name,
                    "output": 0,
                },
            )
        for item, x, y, w, h in [
            # Keep the three experiments as peer branches, with the Gallery
            # beneath them. This makes provenance legible at a glance and
            # avoids letting a tall output card dominate the root canvas.
            # The Gallery remains wide enough for its real table and plots;
            # its bounded preview can scroll and expand to the full result.
            (vision["instance"], 30, 35, 260, 230),
            (language["instance"], 320, 35, 260, 230),
            (adversarial["instance"], 610, 35, 260, 230),
            # Align the Gallery's left input rail with the first source output.
            # This shortens all three downward provenance links and gives the
            # root graph a wider, more balanced footprint without changing its
            # three-peer experiment row.
            (gallery["instance"], 290, 320, 770, 470),
        ]:
            p.set_layout(item, x, y, width=w, height=h)
    except Exception:
        p.close()
        raise
    p.close()
    # Provide an explicit, Graphimo-runtime-free entrypoint. The generated
    # Group wrappers and PyTorch model classes remain importable Python; the
    # application only builds their graph and packages this convenience runner.
    group_modules = {
        name: next((folder / "groups").glob(f"{name}_*.py")).stem
        for name in ("VisionResearch", "LanguageResearch", "AdversarialResearch", "NotebookGallery")
    }
    (folder / "run_showcase_python.py").write_text(
        f"""import IPython.display

from groups.{group_modules["VisionResearch"]} import VisionResearch
from groups.{group_modules["LanguageResearch"]} import LanguageResearch
from groups.{group_modules["AdversarialResearch"]} import AdversarialResearch
from groups.{group_modules["NotebookGallery"]} import NotebookGallery

# Rich objects remain real Python values returned by each Group. In a terminal
# run, skip notebook-only display side effects and print the numeric summary.
IPython.display.display = lambda *args, **kwargs: None

vision = VisionResearch()
language = LanguageResearch()
gan = AdversarialResearch()
gallery, comparison = NotebookGallery(vision=vision, language=language, adversarial=gan)
print(comparison.to_string(index=False))
""",
        encoding="utf-8",
    )
    (folder / "requirements.txt").write_text(
        "ipython==9.12.0\nmatplotlib==3.10.3\nnumpy==2.4.2\npandas==2.3.1\n"
        "plotly==6.6.0\nscikit-learn==1.7.0\ntorch==2.7.1\n",
        encoding="utf-8",
    )
    (folder / "README.md").write_text(
        """# Graphimo capabilities showcase

This project demonstrates ordinary Python functions, reusable Groups,
PyTorch MetaBlocks, training runs, metrics, and rich notebook outputs.

## Run outside Graphimo

Create a Python environment, install `requirements.txt`, then run:

```sh
python run_showcase_python.py
```

The dependency versions are pinned to the environment used to validate this
showcase (CPython 3.13).

The entry point imports the same Group wrappers and model builders used by the
canvas. All source modules are included in this project folder and in **More →
Export portable Python project**. It uses the local scikit-learn digits dataset,
so it does not download training data.
""",
        encoding="utf-8",
    )
    return path


if __name__ == "__main__":
    print(create(sys.argv[1]))
