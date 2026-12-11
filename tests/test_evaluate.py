import json

import pytest
import torch
from torch.utils.data import DataLoader, TensorDataset

from model.evaluate import main
from model.quantized import QuantTinyCNV
from model.tinycnv import TinyCNV
from model.train import load_training_config, run_epoch


@pytest.mark.parametrize("model_class", [TinyCNV, QuantTinyCNV])
def test_final_evaluation_reloads_checkpoint_and_keeps_partial_batch(
    model_class, monkeypatch, tmp_path
):
    model = model_class().eval()
    data = TensorDataset(torch.rand(3, 3, 32, 32), torch.tensor([0, 1, 2]))
    expected = run_epoch(model, DataLoader(data, batch_size=2))
    checkpoint = tmp_path / "best.pt"
    torch.save(
        {
            "model": model.state_dict(),
            "model_class": model_class.__name__,
            "model_config": model.config,
            "data_config": {},
            "training_config": load_training_config(),
            "epoch": 1,
        },
        checkpoint,
    )
    monkeypatch.setattr(
        "model.evaluate.build_cifar10_datasets",
        lambda *args, **kwargs: {"test": data},
    )
    output = tmp_path / "test.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "evaluate",
            "--checkpoint",
            str(checkpoint),
            "--output",
            str(output),
            "--batch-size",
            "2",
        ],
    )
    main()
    report = json.loads(output.read_text())
    assert report["test"] == expected
    assert len(report["checkpoint_sha256"]) == 64
    assert report["reload_exact"] is True
    assert report["meets_78_percent"] == (expected["accuracy"] >= 0.78)
