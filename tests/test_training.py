import random
from copy import deepcopy

import numpy as np
import pytest
import torch
import yaml
from torch import nn
from torch.utils.data import DataLoader, Dataset, TensorDataset

from model.quantized import QuantTinyCNV
from model.tinycnv import TinyCNV
from model.train import (
    create_optimizer_and_scheduler,
    fit,
    load_training_config,
    main,
    make_loaders,
    run_epoch,
    seed_everything,
)


class AugmentedSamples(Dataset):
    def __len__(self):
        return 4

    def __getitem__(self, index):
        image = torch.linspace(0, 0.9, 3 * 32 * 32).reshape(3, 32, 32)
        noise = (torch.rand(()).item() + np.random.random() + random.random()) / 100
        return image + noise, index


def datasets():
    return {
        "train": AugmentedSamples(),
        "validation": TensorDataset(
            torch.full((3, 3, 32, 32), 0.3), torch.tensor([0, 1, 2])
        ),
        "test": object(),  # The engine must not access test data for model selection.
    }


@pytest.fixture
def config():
    config = load_training_config()
    config.update(epochs=2, batch_size=2, num_workers=0)
    return config


def test_evaluation_uses_inference_mode_and_sample_weighted_metrics():
    class InferenceOnly(nn.Module):
        def forward(self, inputs):
            assert torch.is_inference_mode_enabled()
            assert not self.training
            return inputs

    logits = torch.tensor([[3.0, 0.0], [0.0, 2.0], [1.0, 0.0], [2.0, 0.0], [0.0, 4.0]])
    labels = torch.tensor([0, 1, 1, 0, 0])
    loader = DataLoader(TensorDataset(logits, labels), batch_size=2)
    result = run_epoch(InferenceOnly(), loader)
    assert result["samples"] == 5
    assert result["accuracy"] == 3 / 5
    assert result["loss"] == pytest.approx(
        nn.functional.cross_entropy(logits, labels).item()
    )


@pytest.mark.parametrize("model_class", [TinyCNV, QuantTinyCNV])
def test_epoch_resume_matches_uninterrupted_training(model_class, config, tmp_path):
    seed_everything(config["seed"])
    full = model_class()
    fit(full, make_loaders(datasets(), config), config, tmp_path / "full")
    expected = torch.load(tmp_path / "full" / "last.pt", weights_only=True)

    seed_everything(config["seed"])
    partial = model_class()
    fit(
        partial,
        make_loaders(datasets(), config),
        config,
        tmp_path / "resume",
        max_epochs=1,
    )
    random.random()
    np.random.random()
    torch.rand(11)
    resumed = model_class()
    fit(
        resumed,
        make_loaders(datasets(), config),
        config,
        tmp_path / "resume",
        resume=tmp_path / "resume" / "last.pt",
    )
    actual = torch.load(tmp_path / "resume" / "last.pt", weights_only=True)
    assert actual["epoch"] == 2
    assert actual["history"] == expected["history"]
    assert actual["scheduler"] == expected["scheduler"]
    assert actual["optimizer"]["param_groups"] == expected["optimizer"]["param_groups"]
    for name, value in expected["model"].items():
        torch.testing.assert_close(actual["model"][name], value, rtol=0, atol=0)
    for key, state in expected["optimizer"]["state"].items():
        torch.testing.assert_close(
            actual["optimizer"]["state"][key]["momentum_buffer"],
            state["momentum_buffer"],
            rtol=0,
            atol=0,
        )
    assert actual["rng"]["python"] == expected["rng"]["python"]
    assert actual["rng"]["numpy"] == expected["rng"]["numpy"]
    torch.testing.assert_close(
        actual["rng"]["torch"], expected["rng"]["torch"], rtol=0, atol=0
    )
    for split in ("train", "validation"):
        torch.testing.assert_close(
            actual["loader_rng"][split], expected["loader_rng"][split], rtol=0, atol=0
        )
    wrong_config = deepcopy(config)
    wrong_config["seed"] += 1
    with pytest.raises(ValueError, match="configuration"):
        fit(
            resumed,
            make_loaders(datasets(), wrong_config),
            wrong_config,
            tmp_path / "resume",
            resume=tmp_path / "resume" / "last.pt",
        )


def test_best_checkpoint_uses_validation_accuracy(monkeypatch, config, tmp_path):
    config["epochs"] = 3
    loaders = make_loaders(datasets(), config)
    validation_accuracy = iter([0.25, 0.75, 0.5])

    def epoch(model, loader, *, device="cpu", optimizer=None):
        if optimizer is not None:
            optimizer.step()
            return {"loss": 1.0, "accuracy": 1.0, "samples": 4}
        assert loader is loaders["validation"]
        return {"loss": 1.0, "accuracy": next(validation_accuracy), "samples": 3}

    monkeypatch.setattr("model.train.run_epoch", epoch)
    fit(TinyCNV(), loaders, config, tmp_path)
    best = torch.load(tmp_path / "best.pt", weights_only=True)
    last = torch.load(tmp_path / "last.pt", weights_only=True)
    assert best["epoch"] == 2 and best["best_accuracy"] == 0.75
    assert last["epoch"] == 3 and last["best_accuracy"] == 0.75


def test_worker_augmentation_replays_from_epoch_generator_state(config):
    config["num_workers"] = 1
    loader = make_loaders(datasets(), config)["train"]
    list(loader)
    state = loader.generator.get_state()
    expected = list(loader)
    restored = make_loaders(datasets(), config)["train"]
    restored.generator.set_state(state)
    actual = list(restored)
    for (images, labels), (expected_images, expected_labels) in zip(
        actual, expected, strict=True
    ):
        torch.testing.assert_close(images, expected_images, rtol=0, atol=0)
        torch.testing.assert_close(labels, expected_labels, rtol=0, atol=0)


@pytest.mark.parametrize("optimizer_name", ["sgd", "adamw"])
def test_optimizer_and_schedule_are_configurable(config, optimizer_name):
    config["optimizer"] = {"name": optimizer_name, "lr": 0.002, "weight_decay": 0.01}
    config["scheduler"] = {"name": "step", "step_size": 1, "gamma": 0.5}
    model = TinyCNV()
    optimizer, scheduler = create_optimizer_and_scheduler(model, config)
    assert isinstance(
        optimizer, {"sgd": torch.optim.SGD, "adamw": torch.optim.AdamW}[optimizer_name]
    )
    model.fc2.weight.sum().backward()
    optimizer.step()
    scheduler.step()
    assert optimizer.param_groups[0]["lr"] == 0.001


def test_training_rejects_single_sample_batches_and_empty_evaluation(config):
    config["batch_size"] = 1
    with pytest.raises(ValueError, match="batch"):
        make_loaders(datasets(), config)
    empty = DataLoader(
        TensorDataset(torch.empty(0, 2), torch.empty(0, dtype=torch.long))
    )
    with pytest.raises(ValueError, match="empty"):
        run_epoch(nn.Identity(), empty)


def test_cli_initializes_qat_from_fp32_checkpoint(monkeypatch, config, tmp_path):
    config_path = tmp_path / "train.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    monkeypatch.setattr(
        "model.train.build_cifar10_datasets", lambda *args, **kwargs: datasets()
    )
    fp32_output, qat_output = tmp_path / "fp32", tmp_path / "qat"
    arguments = ["train", "--config", str(config_path), "--max-epochs", "1"]
    monkeypatch.setattr("sys.argv", [*arguments, "--output", str(fp32_output)])
    main()
    monkeypatch.setattr(
        "sys.argv",
        [
            *arguments,
            "--model",
            "qat",
            "--output",
            str(qat_output),
            "--fp32-checkpoint",
            str(fp32_output / "best.pt"),
        ],
    )
    main()
    checkpoint = torch.load(qat_output / "last.pt", weights_only=True)
    assert checkpoint["model_class"] == "QuantTinyCNV"
    assert checkpoint["epoch"] == 1
    assert checkpoint["history"][0]["train"]["samples"] == 4
