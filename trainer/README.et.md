# Treener

Treenib koguja 1-sekundilistel WAV-klippidel (`../Data/recordings/`, 16 kHz mono) märksõnatuvastuse CNN-i ja
ekspordib selle ESP32-le. Kogu töövoog: [juur-README](../README.et.md#4-oma-mudeli-treenimine).

🇬🇧 [In English: README.md](README.md)

`labels.csv` → train/val/test jaotus → augmentatsioon → log-mel tunnused → SpecAugment → CNN
(`models/my_model.py`) → kontrollpunkt + segadusmaatriks → `export.py` → firmware päised

## Paigaldus

```bash
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt   # GPU jaoks paigalda torch enne pytorch.org juhendi järgi
```

## Treenimine

```bash
python train.py                                            # seaded failist utils/config.py
python train.py -o training.epochs=2                       # muuda üht seadet ühe jooksu jaoks
python train.py -o data.split_by=recording                 # aus "uue sessiooni" test, vt allpool
python train.py -o "data.classes=[kone, sisse, taust, valja]"   # ainult osa silte
```

Iga jooks kirjutab kausta `runs/<run_name>_<aeg>/`:

| Fail | Sisu |
|---|---|
| `best.pt` / `last.pt` | parim (val täpsuse järgi) ja viimane kontrollpunkt |
| `training_curves.png` | loss ja täpsus epohhi kaupa, uueneb iga epohhi järel |
| `confusion_matrix.png` | testijaotus |
| `config.yaml`, `splits.json` | kasutatud seaded ja train/val/test klippide id-d |
| `metrics.csv`, `training_log.txt` | graafikute arvud, kogu logi |

## Seaded

Kõik seaded koos selgitustega on failis `utils/config.py`. Oma püsivad muudatused pane faili
`config.local.yaml` (gitignored; ainult muudetud väärtused):

```yaml
data:
  exclude_recordings: [test, "20261220_001"]
training:
  batch_size: 32
```

- **`data.exclude_recordings`** jätab salvestused treeningust välja ilma neid kustutamata. Kirje on
  salvestuse nimi (`test` katab ka `test (2)` jne) või `recording_id` failist `recordings.csv` (jutumärkides).
  Logi näitab, mitu klippi iga kirje välja jättis, ja hoiatab, kui kirje millelegi ei vasta.
- **`data.split_by`** määrab, mis jaotamisel kokku jääb:

  | Väärtus | Jääb kokku | Millal |
  |---|---|---|
  | `overlap` (vaikimisi) | klipid, mille heli kattub | tavaline treening; val/test on samadest sessioonidest, seega on tulemus optimistlik |
  | `recording` | terved salvestused | aus test uutel sessioonidel; vajab ≥ 3 salvestust klassi kohta |

- **`augment`** (ainult treeningklipid): juhuslik helikõrgus ja kõnekiirus (jäljendab teisi hääli),
  ajanihe, helitugevus, `taust` klippide segamine mürana, SpecAugment.
- **`features`**: firmware arvutab samad tunnused C++-is, seega jäta `center=False` ja `n_fft` kahe astmeks.

## Hindamine

```bash
python eval.py --checkpoint runs/<run>/best.pt                          # jooksu testijaotus
python eval.py --checkpoint runs/<run>/best.pt --recording-name test    # salvestused nimega "test"
python eval.py --checkpoint runs/<run>/best.pt --wav-dir minu_wavid/    # suvaline WAV-ide kaust
```

Ausaks testiks salvesta kogujas eraldi sessioon nimega `test`: treening jätab selle vaikimisi välja.
Aruanne loetleb kõik valed klipid ja klipid, mille kindlus on alla `--threshold` (0.80, ESP32
`KWS_THRESHOLD`). Kõigi klippide tõenäosused lähevad faili `eval_<jaotus>_predictions.csv`.

## Eksport ESP32-le

TFLite teisendus töötab ainult Linuxis (Windowsis: WSL), Python 3.12-ga:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh && source ~/.local/bin/env
uv venv --python 3.12 ~/vs-export && source ~/vs-export/bin/activate
uv pip install litert-torch torchaudio pyyaml matplotlib tqdm
python export.py --checkpoint runs/<run>/best.pt
```

`export.py` vajab samas masinas treeningklippe (int8 kalibreerimine ja kontrollid). See

1. kontrollib päris klippidel, et firmware tunnuste algoritm annab samad arvud nagu treening;
2. kvantiseerib mudeli int8-ks ja võrdleb selle testitäpsust PyTorchiga;
3. kirjutab `features.h`, `model_data.h` ja `test_clip.h` kausta `../esp32/voicestrip/` ning
   `../models/voicestrip.{pt,tflite}`.

Kolmel päisel on sama `EXPORT_ID`; segamini aetud päistega firmware ei kompileeru.
**`test_clip.h` sisaldab üht sekundit päris salvestusest** sinu testijaotusest.
`--features-only` jätab TFLite osa vahele ja töötab ka Windowsis.

## Oma mudel

Muuda faili `models/my_model.py` või lisa `models/` kausta fail, mille klassil on
`@register_model("<nimi>")`, ja pane `model.name` sellele nimele. Sisend on `[B, 1, 40, 97]`, väljund
`[B, num_classes]` logitid; konstruktori argumendid tulevad `model.args`-ist. Kui eksport kasutab uut
TFLite op-i, lisa see `../esp32/voicestrip/kws.cpp` resolverisse.
