# Trainer

Trains the keyword-spotting CNN on the collector's 1-second WAV clips (`../Data/recordings/`,
16 kHz mono) and exports it to the ESP32. Overview of the whole workflow: [main README](../README.md#4-train-your-own-model).

🇪🇪 [Eesti keeles: README.et.md](README.et.md)

`labels.csv` → train/val/test split → augmentation → log-mel features → SpecAugment → CNN
(`models/my_model.py`) → checkpoint + confusion matrix → `export.py` → firmware headers

## Setup

```bash
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt   # for a GPU, install torch from pytorch.org first
```

## Train

```bash
python train.py                                            # settings from utils/config.py
python train.py -o training.epochs=2                       # change one setting for one run
python train.py -o data.split_by=recording                 # honest "new session" test, see below
python train.py -o "data.classes=[kone, sisse, taust, valja]"   # only some of the labels
```

Each run writes `runs/<run_name>_<timestamp>/`:

| File | Contents |
|---|---|
| `best.pt` / `last.pt` | best (by validation accuracy) and last checkpoint |
| `training_curves.png` | loss and accuracy per epoch, redrawn after every epoch |
| `confusion_matrix.png` | test split |
| `config.yaml`, `splits.json` | the settings and the train/val/test clip ids used |
| `metrics.csv`, `training_log.txt` | the numbers behind the plots, the full log |

## Settings

All settings and their explanations are in `utils/config.py`. Your own permanent changes go in
`config.local.yaml` (gitignored; only the values you change):

```yaml
data:
  exclude_recordings: [test, "20261220_001"]
training:
  batch_size: 32
```

- **`data.exclude_recordings`** leaves recordings out of training without deleting them. An entry is a
  recording name (`test` also covers `test (2)` etc.) or a `recording_id` from `recordings.csv` (in quotes).
  The log shows how many clips each entry removed and warns if it matched nothing.
- **`data.split_by`** decides what must stay together when splitting:

  | Value | Kept together | Use |
  |---|---|---|
  | `overlap` (default) | clips whose audio overlaps | normal training; val/test come from the same sessions, so the score is optimistic |
  | `recording` | whole recordings | honest test on new sessions; needs ≥ 3 recordings per class |

- **`augment`** (training clips only): random pitch and speaking speed (imitates other voices), time
  shift, volume, `taust` clips mixed in as noise, SpecAugment.
- **`features`**: the firmware recomputes these in C++, so keep `center=False` and a power-of-two `n_fft`.

## Evaluate

```bash
python eval.py --checkpoint runs/<run>/best.pt                          # the run's test split
python eval.py --checkpoint runs/<run>/best.pt --recording-name test    # recordings named "test"
python eval.py --checkpoint runs/<run>/best.pt --wav-dir my_wavs/       # any folder of WAVs
```

For an honest test, record a separate session in the collector and name it `test`: training leaves
it out by default. The report lists every wrong clip and every clip below `--threshold` (0.80, the
ESP32's `KWS_THRESHOLD`). Probabilities of all clips go to `eval_<split>_predictions.csv`.

## Export to the ESP32

The TFLite conversion runs on Linux only (on Windows: WSL), with Python 3.12:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh && source ~/.local/bin/env
uv venv --python 3.12 ~/vs-export && source ~/vs-export/bin/activate
uv pip install litert-torch torchaudio pyyaml matplotlib tqdm
python export.py --checkpoint runs/<run>/best.pt
```

`export.py` needs the training clips on the same machine (int8 calibration and checks). It

1. checks that the firmware's feature algorithm gives the same numbers as training on real clips;
2. quantises the model to int8 and compares its test accuracy with PyTorch's;
3. writes `features.h`, `model_data.h` and `test_clip.h` to `../esp32/voicestrip/`, and
   `../models/voicestrip.{pt,tflite}`.

The three headers carry the same `EXPORT_ID`; the firmware refuses to compile if they are mixed.
**`test_clip.h` contains one second of a real recording** from your test split.
`--features-only` skips the TFLite part and works on Windows.

## Your own model

Edit `models/my_model.py`, or add a file to `models/` with a class decorated
`@register_model("<name>")` and set `model.name`. Input is `[B, 1, 40, 97]`, output `[B, num_classes]`
logits; constructor arguments come from `model.args`. If the export uses a new TFLite op, add it to the
resolver in `../esp32/voicestrip/kws.cpp`.
