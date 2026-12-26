"""Waveform -> log-mel features for the CNN.

An nn.Module, so it runs batched on the GPU inside the training loop: [B, 1, N] ->
[B, 1, n_mels, n_frames]. Per-band mean/std are buffers, fitted once on the training
set and saved with the checkpoint. The ESP32 computes the same features in C++
(esp32/voicestrip/kws.cpp); export.py checks that both agree.
"""

from __future__ import annotations

import logging

import torch
import torchaudio.transforms as T
from torch import nn
from torch.utils.data import DataLoader

from utils.config import FeaturesConfig

log = logging.getLogger(__name__)


class FeatureExtractor(nn.Module):
    """log(mel power + eps), normalised per mel band."""

    def __init__(self, cfg: FeaturesConfig, sample_rate: int) -> None:
        super().__init__()
        self.normalize = cfg.normalize
        self.norm_eps = cfg.norm_eps
        self.log_eps = cfg.log_eps
        self.mel = T.MelSpectrogram(
            sample_rate=sample_rate, n_fft=cfg.n_fft, win_length=cfg.win_length,
            hop_length=cfg.hop_length, n_mels=cfg.n_mels, center=cfg.center,
        )
        self.register_buffer("mean", torch.zeros(cfg.n_mels, 1))
        self.register_buffer("std", torch.ones(cfg.n_mels, 1))
        self.register_buffer("fitted", torch.tensor(False))

    def compute(self, wav: torch.Tensor) -> torch.Tensor:
        """Unnormalised features."""
        return torch.log(self.mel(wav) + self.log_eps)

    def forward(self, wav: torch.Tensor) -> torch.Tensor:
        features = self.compute(wav)
        if self.normalize:
            if not bool(self.fitted):
                raise RuntimeError("normalize=true but fit_stats() was never called / loaded")
            features = (features - self.mean) / self.std
        return features

    @torch.no_grad()
    def fit_stats(self, loader: DataLoader, device: torch.device) -> None:
        """Per-feature mean/std over every frame of every clip in `loader`."""
        total = torch.zeros(self.mean.shape[0], dtype=torch.float64, device=device)
        total_sq = torch.zeros_like(total)
        count = 0
        for wav, _ in loader:
            feats = self.compute(wav.to(device)).double()          # [B, 1, F, T]
            total += feats.sum(dim=(0, 1, 3))
            total_sq += feats.pow(2).sum(dim=(0, 1, 3))
            count += feats.shape[0] * feats.shape[1] * feats.shape[3]
        if count == 0:
            raise ValueError("Cannot fit normalization stats on an empty dataset")
        mean = total / count
        std = (total_sq / count - mean.pow(2)).clamp_min(0).sqrt().clamp_min(self.norm_eps)
        self.mean.copy_(mean.float().unsqueeze(1))
        self.std.copy_(std.float().unsqueeze(1))
        self.fitted.fill_(True)
        log.info("Feature stats fitted on %d frames (mean %.3f, std %.3f averaged over features)",
                 count, mean.mean().item(), std.mean().item())
