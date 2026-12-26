"""The keyword CNN.

Input:  x [B, 1, n_mels, n_frames] normalised log-mel features (40 x 97 for 1 s at 16 kHz)
Output: logits [B, num_classes], no softmax (CrossEntropyLoss and the firmware apply it)

To try another architecture, change this class or add a new file to models/ with its own
@register_model("name") and set model.name in utils/config.py.
"""

import torch
import torch.nn as nn

from .registry import register_model


@register_model("my_model")
class MyModel(nn.Module):
    def __init__(self, num_classes: int, channels: list[int] = (32, 48, 64, 96, 128), kernel_size: int = 3,
                 pool_size: int = 2, dropout: float = 0.2) -> None:
        """Hyperparameters come from utils/config.py -> model.args (num_classes from data.classes).

        One block per entry in `channels`: conv -> BatchNorm -> ReLU, then max-pool after every
        block except the last. Each pool halves the grid, so the deeper blocks see a larger part of
        the clip: with 5 blocks a neuron in the last block covers ~0.8 s and the whole mel range -
        the whole word, not just a short piece of it (2 blocks only covered ~80 ms).
        Only Conv2D / ReLU / MaxPool / Mean / FullyConnected: all cheap int8 ops on the ESP32.
        """
        super().__init__()
        padding = kernel_size // 2
        blocks = []
        in_ch = 1
        for i, out_ch in enumerate(channels):
            blocks += [
                nn.Conv2d(in_ch, out_ch, kernel_size=kernel_size, padding=padding, bias=False),  # BN has the bias
                nn.BatchNorm2d(out_ch),
                nn.ReLU(),
            ]
            if i < len(channels) - 1:
                blocks.append(nn.MaxPool2d(pool_size))
            in_ch = out_ch
        self.features = nn.Sequential(*blocks)
        self.dropout = nn.Dropout(dropout)
        self.Output = nn.Linear(in_ch, num_classes)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.features(x)         # [B, 1, 40, 97] -> 20x48 -> 10x24 -> 5x12 -> [B, C, 2, 6]

        # Collapse the remaining time/frequency grid so the classifier sees one value per
        # channel. nn.Linear works on the LAST dimension, so without this it would try to
        # multiply the frames by a weight expecting C.
        x = x.mean(dim=(2, 3))       # -> [B, C]
        x = self.dropout(x)
        x = self.Output(x)           # -> [B, num_classes]
        return x
