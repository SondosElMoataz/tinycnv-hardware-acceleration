import numpy as np
import pytest
import torch
from PIL import Image
from torch.utils.data import Dataset

from model.data import build_cifar10_datasets, load_data_config


class FixtureCIFAR10(Dataset):
    def __init__(self, root, train=True, transform=None, download=False):
        self.train = train
        self.transform = transform
        self.download = download
        self.targets = [index % 10 for index in range(100 if train else 20)]
        self.data = np.zeros((len(self.targets), 32, 32, 3), dtype=np.uint8)
        gradient = (np.arange(32) * 255 // 31).astype(np.uint8)
        self.data[:, :, :, 0] = gradient[None, None, :]
        self.data[:, :, :, 1] = gradient[None, :, None]
        for index, label in enumerate(self.targets):
            self.data[index, :, :, 2] = label * 20

    def __len__(self):
        return len(self.targets)

    def __getitem__(self, index):
        image = Image.fromarray(self.data[index])
        if self.transform is not None:
            image = self.transform(image)
        return image, self.targets[index]


@pytest.fixture
def data_config(monkeypatch):
    monkeypatch.setattr("model.data.CIFAR10", FixtureCIFAR10)
    config = load_data_config()
    config["validation_size"] = 20
    return config


def test_seeded_stratified_split_is_disjoint_and_excludes_test_data(
    data_config, tmp_path
):
    first = build_cifar10_datasets(tmp_path, config=data_config, seed=42)
    second = build_cifar10_datasets(tmp_path, config=data_config, seed=42)
    different = build_cifar10_datasets(tmp_path, config=data_config, seed=43)
    train, validation, test = first["train"], first["validation"], first["test"]
    assert (len(train), len(validation), len(test)) == (80, 20, 20)
    assert set(train.indices).isdisjoint(validation.indices)
    assert set(train.indices) | set(validation.indices) == set(range(100))
    assert train.indices == second["train"].indices
    assert validation.indices == second["validation"].indices
    assert train.indices != different["train"].indices
    assert train.dataset.train and validation.dataset.train and not test.train
    assert (
        not train.dataset.download
        and not validation.dataset.download
        and not test.download
    )
    labels = [validation.dataset.targets[index] for index in validation.indices]
    assert np.bincount(labels, minlength=10).tolist() == [2] * 10


def test_evaluation_preserves_rgb_pixel_codes_and_is_not_augmented(
    data_config, tmp_path
):
    datasets = build_cifar10_datasets(tmp_path, config=data_config)
    for split in ("validation", "test"):
        dataset = datasets[split]
        raw_dataset = dataset.dataset if split == "validation" else dataset
        raw_index = dataset.indices[0] if split == "validation" else 0
        image, label = dataset[0]
        expected = torch.from_numpy(raw_dataset.data[raw_index].copy()).permute(2, 0, 1)
        assert image.shape == (3, 32, 32)
        assert image.dtype == torch.float32
        assert image.min() == 0 and image.max() == 1
        torch.testing.assert_close(image, expected.float() / 255, rtol=0, atol=0)
        torch.testing.assert_close(image, dataset[0][0], rtol=0, atol=0)
        assert label == raw_dataset.targets[raw_index]


def test_augmentation_is_training_only_and_reproducible(data_config, tmp_path):
    data_config["random_crop_padding"] = 0
    data_config["horizontal_flip_probability"] = 1.0
    datasets = build_cifar10_datasets(tmp_path, config=data_config)
    training = datasets["train"]
    raw_index = training.indices[0]
    expected = torch.from_numpy(training.dataset.data[raw_index].copy()).permute(
        2, 0, 1
    )
    torch.testing.assert_close(training[0][0], expected.flip(-1).float() / 255)
    data_config["random_crop_padding"] = 4
    data_config["horizontal_flip_probability"] = 0.5
    training = build_cifar10_datasets(tmp_path, config=data_config)["train"]
    torch.manual_seed(42)
    first = training[0][0]
    torch.manual_seed(42)
    torch.testing.assert_close(first, training[0][0], rtol=0, atol=0)


@pytest.mark.parametrize("validation_size", [0, 100])
def test_invalid_split_size_is_rejected(data_config, tmp_path, validation_size):
    data_config["validation_size"] = validation_size
    with pytest.raises(ValueError):
        build_cifar10_datasets(tmp_path, config=data_config)
