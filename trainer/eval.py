"""Evaluate a checkpoint without retraining.

    python eval.py --checkpoint runs/<run>/best.pt                 # saved test split
    python eval.py --checkpoint runs/<run>/best.pt --split all     # every clip in the CSV
    python eval.py --checkpoint runs/<run>/best.pt --recording-name test   # recordings named 'test'
    python eval.py --checkpoint runs/<run>/best.pt --wav-dir some/folder

--recording-name: every clip (all labels) of the recordings with that name in the collector -
record a new session, name it e.g. 'test', and evaluate it before the next training run uses it.

--wav-dir: every *.wav below the folder is predicted. If a WAV sits in a folder
named after a label (e.g. some/folder/punane/x.wav) it counts as ground truth
and metrics are reported; otherwise only predictions are listed.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import torch
from torch import nn

from data import ClipItem, VoiceDataset, load_items, recording_name_matches, select_by_ids
from engine import evaluate, load_checkpoint, make_loader
from utils.config import default_raw
from utils.logger import setup_logging
from utils.metrics import confusion_matrix_plot, format_report

TRAINER_DIR = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--split", choices=["test", "val", "train", "all"], default="test",
                        help="which clips of the CSV to evaluate (ignored with --wav-dir)")
    parser.add_argument("--recording-name", nargs="+", metavar="NAME",
                        help="only clips of recordings with this name (case-insensitive, also 'test (2)' etc.)")
    parser.add_argument("--wav-dir", type=Path, help="evaluate an arbitrary folder of WAVs instead")
    parser.add_argument("--current-data", action="store_true",
                        help="use the data section of utils/config.py instead of the one stored in the checkpoint")
    parser.add_argument("--threshold", type=float, default=0.80,
                        help="confidence the ESP32 needs to act (KWS_THRESHOLD); clips below it are listed")
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--num-workers", type=int, default=0)
    parser.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    return parser.parse_args()


def wav_dir_items(folder: Path, classes: list[str]) -> list[ClipItem]:
    """Folder named after one of the model's classes = ground truth; anything else is unlabelled."""
    items = []
    for path in sorted(folder.rglob("*.wav")):
        label = path.parent.name if path.parent.name in classes else None
        items.append(ClipItem(path.stem, path, label, "", "wav-dir"))
    return items


def write_predictions(path: Path, items: list[ClipItem], result, classes: list[str]) -> Path:
    """One row per clip: true label, prediction, its confidence and the probability of every class."""
    with path.open("w", newline="", encoding="utf-8-sig") as f:  # BOM: Excel shows the labels correctly
        writer = csv.writer(f)
        writer.writerow(["clip_id", "true", "pred", "confidence", "correct", "recording_name", *classes])
        for item, pred, probs in zip(items, result.preds.tolist(), result.probs):
            correct = "" if item.label is None else int(item.label == classes[pred])
            writer.writerow([item.clip_id, item.label or "", classes[pred], f"{probs[pred]:.3f}", correct,
                             item.recording_name, *(f"{p:.3f}" for p in probs.tolist())])
    return path


def confidence_report(items: list[ClipItem], result, classes: list[str], threshold: float) -> list[str]:
    """Mean confidence per class, plus every clip that is wrong or below the ESP32 threshold."""
    rows = [(item, pred, result.probs[i]) for i, (item, pred) in enumerate(zip(items, result.preds.tolist()))
            if item.label is not None]
    lines = [f"Confidence per class (mean on correct clips; < {threshold:.2f} = the ESP32 would not act):"]
    width = max(len(c) for c in classes)
    for label in classes:
        own = [(classes[pred] == label, probs[pred].item()) for item, pred, probs in rows if item.label == label]
        if not own:
            continue
        good = [conf for ok, conf in own if ok]
        low = sum(1 for ok, conf in own if ok and conf < threshold)
        mean = f"{sum(good) / len(good):.2f}" if good else " n/a"
        lines.append(f"    {label:<{width}}  {mean}   correct {len(good)}/{len(own)}, below threshold {low}")

    flagged = [(item, pred, probs) for item, pred, probs in rows
               if item.label != classes[pred] or probs[pred] < threshold]
    if flagged:
        lines.append(f"Wrong or unsure clips ({len(flagged)}):")
        for item, pred, probs in sorted(flagged, key=lambda r: r[2][r[1]].item()):
            top2 = probs.topk(2)
            second = classes[top2.indices[1]] if top2.indices[0] == pred else classes[top2.indices[0]]
            mark = "WRONG " if item.label != classes[pred] else "unsure"
            lines.append(f"    {mark} {item.clip_id:<38} true {item.label:<{width}} -> {classes[pred]:<{width}} "
                         f"{probs[pred]:.2f}  (next: {second} {probs[classes.index(second)]:.2f})")
    return lines


def main() -> None:
    args = parse_args()
    log = setup_logging()
    device = torch.device(args.device)

    raw_config = None
    if args.current_data:
        ckpt_cfg = torch.load(args.checkpoint, map_location="cpu", weights_only=False)["config"]
        ckpt_cfg["data"] = default_raw()["data"]  # only the data section is swapped
        raw_config = ckpt_cfg
    model, extractor, cfg, ckpt = load_checkpoint(args.checkpoint, device, TRAINER_DIR, raw_config)
    classes = ckpt["classes"]
    log.info("Checkpoint: %s (model %s, epoch %d, val acc %.1f%%)",
             args.checkpoint, ckpt["model_name"], ckpt["epoch"], ckpt["val_acc"] * 100)
    log.info("Classes (%d): %s", len(classes), ", ".join(classes))

    if args.wav_dir:
        items = wav_dir_items(args.wav_dir, classes)
        source = str(args.wav_dir)
    else:
        all_items = load_items(cfg.data.csv_path, cfg.data.clips_dir, classes)
        if args.recording_name:
            items = [it for it in all_items if recording_name_matches(it.recording_name, args.recording_name)]
            source = "recording " + ", ".join(args.recording_name)
            trained_on = set(ckpt["split_ids"]["train"]) | set(ckpt["split_ids"]["val"])
            seen = sum(it.clip_id in trained_on for it in items)
            if seen:
                log.warning("%d of these %d clips were in this checkpoint's train/val data - the result is "
                            "optimistic for them", seen, len(items))
        elif args.split == "all":
            items = all_items
        else:
            items = select_by_ids(all_items, ckpt["split_ids"][args.split])
        if not args.recording_name:
            source = f"{args.split} split"
    if not items:
        raise SystemExit(f"No clips to evaluate ({source})")

    dataset = VoiceDataset(items, cfg.data.sample_rate, cfg.data.num_samples, classes=classes)
    loader = make_loader(dataset, args.batch_size, False, args.num_workers, device, cfg.data.seed)
    use_amp = cfg.training.mixed_precision and device.type == "cuda"
    result = evaluate(model, extractor, loader, nn.CrossEntropyLoss(), device, use_amp, desc=source)

    name = "wavdir" if args.wav_dir else ("recording" if args.recording_name else args.split)
    pred_path = write_predictions(args.checkpoint.parent / f"eval_{name}_predictions.csv", items, result, classes)

    labelled = result.targets >= 0
    if not labelled.all():
        for item, pred, probs in zip(items, result.preds, result.probs):
            if item.label is None:
                log.info("  %-40s -> %-9s (p=%.2f)", item.path.name, classes[pred], probs[pred].item())
    if labelled.any():
        preds, targets = result.preds[labelled], result.targets[labelled]
        for line in format_report(preds, targets, classes, f"Results on {source} ({int(labelled.sum())} clips)"):
            log.info(line)
        for line in confidence_report(items, result, classes, args.threshold):
            log.info(line)
        cm_path = confusion_matrix_plot(preds, targets, classes,
                                        args.checkpoint.parent / f"eval_{name}_confusion_matrix.png",
                                        title=f"{args.checkpoint.parent.name} / {source}")
        log.info("Confusion matrix saved: %s", cm_path)
    log.info("Per-clip confidences saved: %s", pred_path)


if __name__ == "__main__":
    main()
