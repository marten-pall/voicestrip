"""Trainer configuration - this file is the main config.

The values are the defaults of the dataclasses below. To change them:

- for one run:           python train.py -o training.epochs=2 -o data.split_by=recording
- for your own machine:  put only the changed values in trainer/config.local.yaml (gitignored), e.g.

    data:
      exclude_recordings: [test, "20261220_001"]

- for everybody:         edit this file

Relative paths are resolved against the trainer/ folder. Each run saves a copy
of the settings it used to runs/<run>/config.yaml.
"""

from __future__ import annotations

import copy
import dataclasses
import typing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

LOCAL_CONFIG = "config.local.yaml"


@dataclass
class DataConfig:
    clips_dir: Path = Path("../Data/recordings/clips")   # collector output: clips/<label>/<clip_id>.wav
    csv_path: Path = Path("../Data/recordings/labels.csv")
    # None = every label in labels.json. A subset, e.g. ["kone", "sisse", "taust", "valja"], gives a
    # smaller output layer; other labels' clips are ignored.
    classes: list[str] | None = None
    sample_rate: int = 16000
    clip_duration_sec: float = 1.0          # shorter clips are zero-padded, longer ones center-cropped
    val_split: float = 0.15
    test_split: float = 0.10
    # overlap | recording - what must stay together when splitting:
    #   overlap: clips whose audio overlaps (no duplicate leak)
    #   recording: whole recordings (honest 'new session' test, needs >= 3 recordings per class)
    split_by: str = "overlap"
    # Recordings left out of training entirely (train, val and test); no files are deleted.
    # One entry per line: the name given in the collector ("test" also covers "test (2)" etc.)
    # or the recording_id from recordings.csv / labels.csv. "test" is the held-out test session
    # (python eval.py --recording-name test); list your own bad recordings in config.local.yaml.
    exclude_recordings: list[str] = field(default_factory=lambda: ["test"])
    seed: int = 42
    num_workers: int = 4

    @property
    def num_samples(self) -> int:
        return int(round(self.sample_rate * self.clip_duration_sec))


@dataclass
class FeaturesConfig:
    n_mels: int = 40
    # The ESP32 firmware recomputes these features in C++ (export.py writes features.h), so
    # keep them easy to reproduce: power-of-two FFT and no centre padding.
    n_fft: int = 512            # FFT size (esp-dsp needs a power of two); the 400-sample window is zero-padded
    hop_length: int = 160       # 10 ms at 16 kHz -> 1 + (16000 - 512) // 160 = 97 frames per 1 s clip
    win_length: int = 400       # 25 ms Hann window
    center: bool = False        # True would reflect-pad the clip edges (harder to match on the ESP32)
    log_eps: float = 1.0e-6     # log(mel + eps)
    normalize: bool = True      # per-feature standardization (mean/std over the training set)
    norm_eps: float = 1.0e-5    # lower bound for std


@dataclass
class SpecAugmentConfig:
    enabled: bool = True
    time_mask_param: int = 20
    freq_mask_param: int = 10
    n_time_masks: int = 1
    n_freq_masks: int = 1


@dataclass
class AugmentConfig:
    enabled: bool = True
    pitch_speed_prob: float = 0.7       # probability of changing pitch and speed (imitates other voices); 0 = off
    pitch_semitones: float = 3.0        # random pitch within +-3 semitones
    speed_jitter: float = 0.15          # random speaking speed +-15 %
    time_shift_ms: float = 100          # random shift within +-100 ms
    noise_mix_prob: float = 0.1         # probability of mixing a `taust` clip in
    noise_snr_db: list[float] = field(default_factory=lambda: [5, 20])   # random SNR range
    volume_jitter: float = 0.2          # random gain +-20 %
    specaugment: SpecAugmentConfig = field(default_factory=SpecAugmentConfig)


@dataclass
class ModelConfig:
    name: str = "my_model"      # resolves to MyModel via @register_model("my_model")
    # Keyword arguments for MyModel(...) - the names must match the parameters of MyModel.__init__
    # (with **kwargs, unknown ones are silently ignored). num_classes is added automatically.
    args: dict[str, Any] = field(default_factory=lambda: {
        "channels": [32, 48, 64, 96, 128],  # one conv -> BN -> ReLU block per entry, max-pool between
        "kernel_size": 3,           # conv kernel size
        "pool_size": 2,             # max-pool after every block except the last
        "dropout": 0.2,             # before the final linear layer; 0.2 worked best on this data so far
    })


@dataclass
class TrainingConfig:
    batch_size: int = 16
    epochs: int = 100                   # early stopping usually ends the run well before this
    lr: float = 1.0e-3                  # AdamW, cosine decay to 0 over `epochs`
    weight_decay: float = 1.0e-4
    grad_clip: float = 1.0              # max grad norm; 0 disables
    early_stopping_patience: int = 50   # epochs without a better val accuracy; a small val set is noisy
    class_weighting: bool = True        # inverse-frequency weighting for imbalanced classes
    mixed_precision: bool = True        # torch.amp on CUDA (ignored on CPU)
    deterministic: bool = False         # True = reproducible cuDNN kernels (slower)


@dataclass
class LoggingConfig:
    run_name: str = "my_model_v1"
    save_dir: Path = Path("runs")
    log_every_batches: int = 10         # batch-level loss lines in training_log.txt


@dataclass
class Config:
    data: DataConfig = field(default_factory=DataConfig)
    features: FeaturesConfig = field(default_factory=FeaturesConfig)
    augment: AugmentConfig = field(default_factory=AugmentConfig)
    model: ModelConfig = field(default_factory=ModelConfig)
    training: TrainingConfig = field(default_factory=TrainingConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    raw: dict[str, Any] = field(default_factory=dict, repr=False)  # plain-dict form, for snapshots/checkpoints


# ============================================================================ #
#  Loader (no need to edit below)
# ============================================================================ #

def _to_raw(value: Any) -> Any:
    """Dataclass -> plain dict (Paths as strings), the form stored in checkpoints and snapshots."""
    if dataclasses.is_dataclass(value):
        return {f.name: _to_raw(getattr(value, f.name)) for f in dataclasses.fields(value) if f.name != "raw"}
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, dict):
        return {k: _to_raw(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_raw(v) for v in value]
    return value


def default_raw() -> dict[str, Any]:
    """The settings defined above, as a plain dict."""
    return _to_raw(Config())


def _build(cls: type, values: Any, where: str, base_dir: Path) -> Any:
    """Strict dict -> dataclass: every field must be present and unknown keys are an error,
    so a typo in an override can never silently fall back to a default."""
    if not isinstance(values, dict):
        raise ValueError(f"Config section '{where}' must be a mapping")
    hints = typing.get_type_hints(cls)
    fields = [f.name for f in dataclasses.fields(cls) if f.name != "raw"]
    missing = [f for f in fields if f not in values]
    unknown = [k for k in values if k not in fields]
    if missing or unknown:
        raise ValueError(f"Config section '{where}': missing keys {missing}, unknown keys {unknown}")

    kwargs = {}
    for name in fields:
        hint, value = hints[name], values[name]
        if dataclasses.is_dataclass(hint):
            kwargs[name] = _build(hint, value, f"{where}.{name}", base_dir)
        elif hint is Path:
            path = Path(value)
            kwargs[name] = path if path.is_absolute() else (base_dir / path).resolve()
        else:
            kwargs[name] = copy.deepcopy(value)
    return cls(**kwargs)


def apply_overrides(raw: dict[str, Any], overrides: list[str]) -> dict[str, Any]:
    """Apply `section.key=value` overrides (value parsed as YAML) to a copy of `raw`."""
    raw = copy.deepcopy(raw)
    for item in overrides:
        if "=" not in item:
            raise ValueError(f"Override '{item}' must look like section.key=value")
        dotted, value = item.split("=", 1)
        *parents, leaf = dotted.split(".")
        node = raw
        for part in parents:
            if not isinstance(node.get(part), dict):
                raise KeyError(f"Override '{dotted}': '{part}' is not a config section")
            node = node[part]
        if leaf not in node:
            raise KeyError(f"Override '{dotted}': unknown key '{leaf}'")
        node[leaf] = yaml.safe_load(value)
    return raw


def config_from_dict(raw: dict[str, Any], base_dir: Path) -> Config:
    """Build a Config from its plain-dict form (checkpoints, overrides); relative paths are
    resolved against `base_dir` (the trainer folder)."""
    fields = [f.name for f in dataclasses.fields(Config) if f.name != "raw"]
    missing = [f for f in fields if f not in raw]
    unknown = [k for k in raw if k not in fields]
    if missing or unknown:
        raise ValueError(f"Config: missing sections {missing}, unknown sections {unknown}")
    hints = typing.get_type_hints(Config)
    sections = {name: _build(hints[name], raw[name], name, base_dir) for name in fields}
    return Config(**sections, raw=copy.deepcopy(raw))


def config_from_checkpoint(stored: dict[str, Any], base_dir: Path) -> Config:
    """Config stored in a checkpoint, which may come from another version of this file: settings that
    no longer exist are dropped, newer ones get their default."""
    raw = default_raw()
    for section, values in stored.items():
        if section in raw:
            raw[section].update({key: value for key, value in values.items() if key in raw[section]})
    return config_from_dict(raw, base_dir)


def load_config(base_dir: Path, overrides: list[str] | None = None) -> Config:
    """The settings in this file + config.local.yaml (if it exists) + `section.key=value` overrides."""
    raw = default_raw()
    local = base_dir / LOCAL_CONFIG
    if local.is_file():
        for section, values in (yaml.safe_load(local.read_text(encoding="utf-8")) or {}).items():
            unknown = set(values) - set(raw.get(section, {}))
            if unknown:
                raise KeyError(f"{LOCAL_CONFIG}: unknown setting(s) in '{section}': {sorted(unknown)}")
            raw[section].update(values)
    return config_from_dict(apply_overrides(raw, overrides or []), base_dir)


def save_config(cfg: Config, path: Path) -> None:
    """Snapshot of the settings a run used (YAML, so it is easy to read next to the results)."""
    with Path(path).open("w", encoding="utf-8") as f:
        yaml.safe_dump(cfg.raw, f, sort_keys=False, allow_unicode=True)
