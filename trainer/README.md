# Voice trainer

## Mis see on

Häälkäskluste klassifikaator (keyword spotting) RGB LED kontrollerile. Treenitakse kollektori
(`../Data/`) kogutud 1-sekundilistel WAV-klippidel: 16 kHz, mono, kuni 12 klassi (`data.classes` valib alamhulga).

Torustik: `labels.csv` → stratifitseeritud train/val/test jaotus → augmentatsioon (nihe, helitugevus,
taustamüra) → log-mel või MFCC tunnused (GPU-l) → SpecAugment → sinu CNN (`models/my_model.py`) →
kontrollpunktid + segadusmaatriks.

Sihtkeskkond: Ubuntu + GTX 1650 (4 GB), SSH + tmux. Töötab ka CPU-l (aeglasemalt).

## Setup Ubuntu/SSH

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Windowsis aktiveeri venv käsuga `venv\Scripts\activate`.

Kontrolli, et GPU on nähtav: `python -c "import torch; print(torch.cuda.is_available())"`.
Kui tulemus on `False`, paigalda oma CUDA versioonile sobiv torch (vt https://pytorch.org/get-started/locally/).

Andmed loetakse kohast `../Data/recordings/` (vt `utils/config.py` → `DataConfig.clips_dir`, `DataConfig.csv_path`).
Suhtelised teed arvutatakse `trainer/` kausta suhtes, seega skripte võib käivitada ükskõik kust.

## Käivitamine tmux-is

```bash
tmux new -s train
python train.py
# Ctrl+B D (detach)
tmux attach -t train
```

Üksikuid väärtusi saab üle kirjutada ilma configi muutmata (nt kiire suitsutest):

```bash
python train.py -o training.epochs=2
python train.py -o features.type=mfcc
```

Iga treening loob kausta `runs/<run_name>_<YYYYMMDD_HHMMSS>/`:

| fail                   | sisu                                                          |
|------------------------|---------------------------------------------------------------|
| `config.yaml`          | koopia kasutatud seadetest (koos `-o` muudatustega)           |
| `splits.json`          | train/val/test `clip_id`-d (eval kasutab sama testijaotust)   |
| `metrics.csv`          | epohhi kaupa train/val loss + täpsus + LR                     |
| `best.pt` / `last.pt`  | parim (val täpsuse järgi) ja viimane kontrollpunkt            |
| `confusion_matrix.png` | testihulga segadusmaatriks                                    |
| `training_curves.png`  | loss ja täpsus epohhi kaupa (train vs val), uueneb iga epohhi järel |
| `training_log.txt`     | kogu logi (sh batch-taseme read)                              |

Vanema jooksu graafiku saab joonistada hiljem: `python plot_curves.py` (uusim jooks) või
`python plot_curves.py runs/<run>`.

### Hindamine

```bash
python eval.py --checkpoint runs/<run>/best.pt                  # salvestatud testijaotus
python eval.py --checkpoint runs/<run>/best.pt --split all      # kõik klipid
python eval.py --checkpoint runs/<run>/best.pt --recording-name test   # salvestused nimega 'test'
python eval.py --checkpoint runs/<run>/best.pt --wav-dir minu_wavid/
```

`--recording-name`: ausaks testiks salvesta kogujas uus sessioon (nt nimega `test`, iga sõna eraldi
salvestusena) ja hinda seda **enne** järgmist treeningut — siis pole mudel neid klippe näinud.
Võetakse kõik selle nimega salvestuste klipid, kõigist sildikaustadest (ka `test (2)` jne).
Treening jätab need salvestused vaikimisi välja (`data.exclude_recordings: ["test"]` failis
`utils/config.py`), nii et testisessioon jääb ausaks ka pärast uut treeningut. Kui tahad need klipid
hiljem treeningusse lisada: `python train.py -o "data.exclude_recordings=[]"`.

Iga hindamine prindib ka **kindluse** (tõenäosuse): keskmine kindlus klassi kohta ning kõik valed ja
ebakindlad klipid (alla `--threshold`, vaikimisi 0.80 = ESP32 `KWS_THRESHOLD`, millest madalamal seade ei
reageeri). Kõigi klippide kõigi klasside tõenäosused lähevad faili `runs/<run>/eval_<split>_predictions.csv`.

`--wav-dir`: kui WAV on sildinimelises kaustas (`minu_wavid/punane/x.wav`), arvutatakse täpsus;
muidu prinditakse ainult ennustused.

## Oma mudeli ehitamine

Mudel elab failis `models/my_model.py`. Täida `__init__` ja `forward`:

```python
@register_model("my_model")
class MyModel(nn.Module):
    def __init__(self, num_classes, channels=32, dropout=0.3):
        super().__init__()
        # sinu kihid siin
        ...

    def forward(self, x):
        # x: [B, 1, n_mels, n_frames]
        # tagasta: [B, num_classes]
        ...
```

Lisa oma hüperparameetrid `utils/config.py` → `ModelConfig.args` alla:

```python
@dataclass
class ModelConfig:
    name: str = "my_model"
    args: dict[str, Any] = field(default_factory=lambda: {
        "channels": [32, 64, 128],
        "dropout": 0.2,
    })
```

`num_classes` lisatakse automaatselt — see on klasside arv `data.classes`-is (vaikimisi 4: `kone, sisse, taust, valja`). Kui paned selle
ise `model.args` alla ja see ei klapi, annab treening vea.

Train:
```bash
python train.py
```

Enne kui mudel on valmis, lõpeb treening veaga `NotImplementedError: Build your model in
trainer/models/my_model.py ...` — see tähendab, et kõik muu on paigas.

Teiste mudelite lisamiseks: loo uus fail `models/<nimi>.py`, dekoreeri klass
`@register_model("<nimi>")`, muuda `utils/config.py` → `model.name` sellele nimele.
Kõik `models/` kausta failid imporditakse automaatselt.

## Ainult osa klassidega treenimine

Kui kõigi 12 klassi jaoks pole veel andmeid, vali `data.classes` abil alamhulk — mudeli väljundkiht
tehakse täpselt nii suur, teiste siltide klipid jäetakse välja:

```python
@dataclass
class DataConfig:
    ...
    classes: list[str] | None = field(default_factory=lambda: ["kone", "sisse", "taust", "valja"])  # None = kõik 12
```

või ilma configi muutmata:

```bash
python train.py -o "data.classes=[kone, punane, sisse, taust, valja]"
```

- Klassid sorteeritakse tähestikuliselt; väljundi indeks `i` = `classes[i]`. Nimekiri salvestatakse
  kontrollpunkti (`classes`), `eval.py` ja hilisem eksport loevad selle sealt.
- `taust` klippe kasutatakse müra segamiseks ka siis, kui `taust` pole ise klass.
- Kui lisad hiljem klassi, treeni uuesti — erineva klasside arvuga kontrollpunkte ei saa omavahel vahetada.

## Train/val/test jaotus ja lekkekontroll

Kollektoris võivad kastid kattuda. Kui kaks kattuvat klippi satuvad üks treeningusse ja teine testi, on
testitulemus liiga hea (mudel on testiklippi sisuliselt juba näinud). `data.split_by` määrab, mis peab
jaotamisel koos püsima:

| `split_by` | mis jääb kokku | millal |
|---|---|---|
| `clip` | mitte midagi (iga klipp eraldi) | ainult võrdluseks vanade jooksudega — kattuvad kastid lekivad |
| `overlap` (vaikimisi) | sama salvestise ajaliselt kattuvad klipid | tavaline valik |
| `recording` | terved salvestised | aus „uue sessiooni“ test; vajab igale klassile ≥ 3 salvestist |

Iga treeningu logi alguses on lekkekontroll, näiteks:

```
Leak check test: 0/76 clips overlap a train clip's audio, 76/76 come from a recording that is also in train
```

Esimene arv peab `overlap`/`recording` puhul olema 0. Teine näitab, kui palju testiklippe on samast
sessioonist (ruum, mikrofon, hääl) kui treeningklipid — mida suurem, seda optimistlikum on testitulemus.

## Config overview

Kõik seaded on failis `utils/config.py` — dataclass'ide (`DataConfig`, `TrainingConfig`, …) vaikeväärtused. Muuda väärtusi seal —
`train.py` loeb need otse. Ühekordseks katseks ilma faili muutmata: `python train.py -o training.epochs=2`.

Kõik võtmed on kohustuslikud — puuduv või valesti kirjutatud võti annab kohe vea (vaikeväärtusi koodis pole).

- **data** — CSV ja klippide asukoht, `classes` (alamhulk või `null`), `split_by` (vt ülal), diskreetimissagedus, klipi pikkus (lühem → nullidega, pikem → keskelt lõigatud),
  val/test osakaal, seeme, DataLoaderi töötajad. Klassid, kus on alla 3 klipi, lähevad ainult treeningusse.
- **features** — `melspec` (ESP32 toetab ainult seda) või `mfcc`, FFT/akna/hüppe parameetrid, normaliseerimine
  (keskmine/std arvutatakse treeninghulgalt ja salvestatakse kontrollpunkti). Vaikimisi `n_fft=512`,
  aken 400, hüpe 160, `center=false` → 40 × 97 tunnust 1 s kohta; ESP32 arvutab täpselt sama (vt Eksport).
- **augment** — ainult treeningul: ajanihe, helitugevus, `taust` klippide segamine juhusliku SNR-iga,
  SpecAugment (sagedus- ja ajamaskid). `enabled: false` lülitab kõik välja.
- **model** — registri nimi + konstruktori argumendid. `num_classes` tuletatakse `data.classes`-ist, configis seda pole.
- **training** — batch, epohhid, optimeerija (`adamw`/`adam`/`sgd`), LR-graafik (`cosine`/`step`/`none` + warmup),
  gradiendi lõikamine, early stopping, klasside kaalumine, mixed precision (ainult CUDA-l).
- **logging** — jooksu nimi, kaust, batch-logi sagedus, TensorBoard (`pip install tensorboard`),
  `save_best_only: false` salvestab iga epohhi.

## Eksport ESP32-le

TFLite teisendus töötab ainult Linuxis — Windowsis WSL-i Ubuntu kaudu. Ühekordne seadistus (Python 3.12
`uv`-ga, sest Ubuntu enda Python võib olla uuem kui litert-torch toetab):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh && source ~/.local/bin/env
uv venv --python 3.12 ~/vs-export && source ~/vs-export/bin/activate
uv pip install litert-torch torchaudio pyyaml matplotlib tqdm
cd /mnt/c/<tee>/voicestrip/trainer
```

```bash
python export.py --checkpoint runs/<run>/best.pt
python export.py --checkpoint runs/<run>/best.pt --features-only   # ilma TFLite'ita (töötab ka Windowsis)
```

`export.py`:

1. ehitab firmware tunnuste algoritmi (`FirmwareFeatures`, sama mis `esp32/voicestrip/kws.cpp`) ja võrdleb
   seda treeneri extractoriga päris klippidel (lubatud max erinevus 1e-3, tavaliselt ~1e-6);
2. kvantiseerib mudeli int8-ks (pt2e, kalibreerimine ~300 treeningklipiga; `--float` = float32) ja
   võrdleb TFLite ja PyTorchi täpsust testijaotusel;
3. kirjutab `esp32/voicestrip/features.h`, `model_data.h`, `test_clip.h` ning `models/voicestrip.{pt,tflite}`.

Kolmel päisel on sama `EXPORT_ID` ja firmware ei kompileeru, kui need on eri ekspordist. `test_clip.h`
abil kontrollib firmware (`KWS_SELFTEST 1`), et seadmes tulevad samad tunnused ja tõenäosused.

Firmware toetab mudeli ope, mis on `kws.cpp` resolveris (Conv2D, MaxPool, Mean, FullyConnected, ReLU,
Reshape, Transpose, Quantize, …). Uue kihi lisamisel prindib eksport TFLite op-ide nimekirja; puuduv op
tuleb lisada sinna.

## Teadmiseks

- Sildid tulevad failist `../labels.json` (ühine kogujaga); indeksid on võtmete tähestikulises järjekorras.
  Kontrollpunkt salvestab oma klassid (`classes`), eval ja eksport loevad need sealt.
- Kollektoris võivad kastid kattuda. Kui sama salvestuse kattuvad klipid satuvad eri jaotustesse,
  võib testitäpsus olla optimistlik.
- WAV-id loetakse standardse `wave` mooduliga (torchaudio ≥ 2.9 `load()` vajaks TorchCodecit + FFmpegi).
