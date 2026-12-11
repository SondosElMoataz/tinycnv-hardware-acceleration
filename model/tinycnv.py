from copy import deepcopy
from itertools import pairwise
from pathlib import Path

import yaml
from torch import nn


def load_model_config(path=None):
    if path is None:
        path = Path(__file__).resolve().parents[1] / "configs" / "model.yaml"
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


class TinyCNV(nn.Module):
    """FP32 reference for NCHW RGB inputs scaled to [0, 1]."""

    def __init__(self, config=None):
        super().__init__()
        self.config = deepcopy(load_model_config() if config is None else config)
        architecture = self.config["architecture"]
        batchnorm = architecture["batchnorm"]
        channels = [architecture["input_shape"][0], *architecture["conv_channels"]]
        self.features = nn.Sequential()
        for stage, (inputs, outputs) in enumerate(pairwise(channels), 1):
            self.features.add_module(
                f"conv{stage}",
                nn.Conv2d(
                    inputs,
                    outputs,
                    architecture["kernel_size"],
                    stride=architecture["stride"],
                    padding=architecture["padding"],
                    bias=architecture["bias"],
                ),
            )
            self.features.add_module(f"bn{stage}", nn.BatchNorm2d(outputs, **batchnorm))
            self.features.add_module(f"relu{stage}", nn.ReLU())
            self.features.add_module(
                f"pool{stage}",
                nn.MaxPool2d(
                    architecture["pool_kernel_size"], architecture["pool_stride"]
                ),
            )
        flattened, hidden, classes = architecture["fc_features"]
        self.flatten = nn.Flatten(start_dim=1)
        self.fc1 = nn.Linear(flattened, hidden, bias=architecture["bias"])
        self.bn4 = nn.BatchNorm1d(hidden, **batchnorm)
        self.relu4 = nn.ReLU()
        self.fc2 = nn.Linear(hidden, classes, bias=architecture["bias"])

    def forward(self, inputs):
        features = self.flatten(self.features(inputs))
        hidden = self.relu4(self.bn4(self.fc1(features)))
        return self.fc2(hidden)
