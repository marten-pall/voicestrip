# Voice Collector

Collects voice data for the voicestrip keyword model. Record a longer take (ESP32 or browser
microphone), place 1-second boxes on the waveform over the words, and the collector cuts them into
16 kHz / 16-bit / mono WAV clips plus a CSV label file.

🇪🇪 [Eesti keeles: README.et.md](README.et.md)

Single user, no login, plain files + CSV (no database). The user interface is partly in Estonian.
Connecting the ESP32 and the whole workflow: [main README](../README.md#41-collect-data).

## Run

```bash
python -m venv venv
venv\Scripts\activate          # Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
python app.py --host 0.0.0.0
```

- Open `http://localhost:5000`. The browser microphone only works via `localhost` or HTTPS.
- The ESP32 needs `--host 0.0.0.0`. The app prints the IP to put in the ESP32's `config.h`
  (`SERVER_HOST`). Reserve that IP for this PC in your router, or `SERVER_HOST` must be changed with it.
- There is no password and recordings can be deleted: use it only on a network you trust.

## Use

1. **Allikas** (source): *ESP32 mikrofon* (green dot = online) or *Brauseri mikrofon* (browser).
   The ESP32's level and WiFi signal are on `/esp32-mic-test`.
2. Pick the default label and a name for the recording.
3. **RECORD** (or Space) → say the words with pauses → **STOP**. The original WAV is saved at once.
4. Click the waveform, press `B` to add a box, drag it over the word, pick its label
   → **💾 Accept & save all**.

Keys: `Space` record/stop or play/pause, `B` add a box at the playhead, `Delete` delete the selected box.

Saved boxes stay visible (dashed) and more can be added. Continue an older recording from the
**Jätka hiljuti salvestust** menu or at `/review/<recording_id>`. **Playback** lists all clips per
recording, filtered by label and source. If the ESP32 connection drops while recording, everything
received so far is kept.

## Labels

Defined in [`../labels.json`](../labels.json) (key → Estonian name + UI colour), shared with the trainer.
The commands are explained in the [main README](../README.md#1-commands); `taust` is background (silence,
room noise, music, doors, coughs) and `kone` is ordinary speech that is not a command.

## Files

```
recordings/                 # gitignored
├── original/               # full takes: YYYYMMDD_NNN_<name>.wav
├── clips/<label>/          # 1.0 s clips: <clip_id>.wav
├── labels.csv              # one row per clip
└── recordings.csv          # one row per full take
```

`labels.csv` (UTF-8 with BOM, so Excel shows special letters):

| Column | Meaning |
|---|---|
| `clip_id` | `<recording_id>_<N>_<label>`, e.g. `20261020_001_2_punane` |
| `recording_id` | `YYYYMMDD_NNN` (daily counter) |
| `label` | label key |
| `start_sec` | start of the clip in the original, seconds |
| `clip_path` | relative to `recordings/` |
| `recording_name` | name of the recording |
| `source` | `browser` or `esp32` |
| `created_at` | ISO timestamp |

Do not keep `labels.csv` open in Excel while collecting: Excel locks the file and saving fails
(the collector says so and leaves no half-saved clips behind).

## ESP32 protocol

The ESP32 is always the HTTP client (`esp32_link.py` and `../esp32/voicestrip/collector.cpp`):

- idle: `GET /api/esp32/poll` every 300 ms (3 s of silence = offline);
- recording: `POST /api/esp32/chunk?stream=<id>&seq=<n>&dropped=<k>&final=<0|1>`, body = ~0.25 s of raw
  16 kHz int16 PCM;
- every reply is one line of text: `idle`, `stream <id>` or `stop <id>`.

After STOP the ESP32 sends what is still buffered (last chunk `final=1`). Repeated chunks are recognised
by `seq`; buffer overflows and interruptions produce a warning.
