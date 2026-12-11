import argparse
from pathlib import Path

import numpy as np
import torch
import yaml
from sklearn.model_selection import train_test_split
from torch.utils.data import Subset
from torchvision import transforms
from torchvision.datasets import CIFAR10

from model.tinycnv import load_model_config


def load_data_config(path=None):
    if path is None:
        path = Path(__file__).resolve().parents[1] / "configs" / "data.yaml"
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def build_cifar10_datasets(root="data", *, config=None, seed=None, download=False):
    """Return train/validation/test datasets with a stratified training-set split.

    The split uses a local seed. Callers seed PyTorch (and DataLoader workers)
    for reproducible stochastic training augmentation.
    """
    config = load_data_config() if config is None else config
    model_config = load_model_config()
    seed = model_config["seed"] if seed is None else seed
    image_size = model_config["architecture"]["input_shape"][1:]
    to_tensor = [transforms.PILToTensor(), transforms.ConvertImageDtype(torch.float32)]
    training_transform = transforms.Compose(
        [
            transforms.RandomCrop(
                image_size,
                padding=config["random_crop_padding"],
                padding_mode=config["padding_mode"],
            ),
            transforms.RandomHorizontalFlip(config["horizontal_flip_probability"]),
            *to_tensor,
        ]
    )
    evaluation_transform = transforms.Compose(to_tensor)
    training = CIFAR10(
        root, train=True, transform=training_transform, download=download
    )
    validation = CIFAR10(
        root, train=True, transform=evaluation_transform, download=download
    )
    train_indices, validation_indices = train_test_split(
        np.arange(len(training)),
        test_size=config["validation_size"],
        random_state=seed,
        stratify=training.targets,
    )
    return {
        "train": Subset(training, train_indices.tolist()),
        "validation": Subset(validation, validation_indices.tolist()),
        "test": CIFAR10(
            root, train=False, transform=evaluation_transform, download=download
        ),
    }


def main():
    parser = argparse.ArgumentParser(
        description="Check CIFAR-10 splits and preprocessing."
    )
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--config", type=Path)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    datasets = build_cifar10_datasets(
        args.root,
        config=load_data_config(args.config),
        seed=args.seed,
        download=args.download,
    )
    for split, dataset in datasets.items():
        image, label = dataset[0]
        print(
            f"{split}: {len(dataset)} images, shape={tuple(image.shape)}, dtype={image.dtype}, label={label}"
        )


if __name__ == "__main__":
    main()
