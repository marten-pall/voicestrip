// voicestrip - voice-controlled RGB LED strip on an ESP32-S3 + INMP441 microphone.
//
// Two modes (config.h, see config.example.h):
//   COLLECTOR_MODE 0 (default)  voice control: recognises Estonian commands on the chip and
//                               drives the strip. Needs features.h + model_data.h from
//                               trainer/export.py (the published model is already here).
//   COLLECTOR_MODE 1            WiFi microphone for the data collector (Data/app.py).
//
// Toolchain: Arduino IDE + "esp32" by Espressif 3.x, board "ESP32S3 Dev Module",
// PSRAM "OPI PSRAM". Setup and wiring: README.md in the repository root.
//
// Files: audio.*      INMP441 capture (I2S) into a ring buffer
//        leds.*       MOSFET board PWM: status colours, light state, effects
//        kws.*        log-mel + TFLite Micro keyword spotting   (COLLECTOR_MODE 0)
//        collector.*  WiFi streaming to the collector          (COLLECTOR_MODE 1)
//        ota.*        firmware updates over WiFi (ArduinoOTA)  (both, with OTA_PASSWORD)

#include "settings.h"

#include "audio.h"
#include "collector.h"
#include "kws.h"
#include "leds.h"
#include "ota.h"

#if !COLLECTOR_MODE

// What each recognised command does. Unknown labels (e.g. a model trained on new words) are
// only printed. Everything except "sisse" only works while the light is on, so a misheard
// colour word can never switch the strip on by itself.
static void onCommand(const char *label, float confidence) {
  if (strcmp(label, "sisse") && !leds::isOn()) {
    Serial.printf("Käsklus: %s (%.2f) - eiratud, tuled on kustus (ütle enne \"sisse\")\n", label, confidence);
    return;
  }
  Serial.printf("Käsklus: %s (%.2f)\n", label, confidence);
  if (!strcmp(label, "sisse")) leds::turnOn();
  else if (!strcmp(label, "valja")) leds::turnOff();
  else if (!strcmp(label, "punane")) leds::setColor(255, 0, 0);
  else if (!strcmp(label, "roheline")) leds::setColor(0, 255, 0);
  else if (!strcmp(label, "sinine")) leds::setColor(0, 0, 255);
  else if (!strcmp(label, "valge")) leds::setColor(255, 170, 0);  // "valge" gives a warm yellow
  else if (!strcmp(label, "hajuv")) leds::startPulse();
  else if (!strcmp(label, "vilkuv")) leds::startRainbow();
  else if (!strcmp(label, "heledam")) leds::brighter();
  else if (!strcmp(label, "tumedam")) leds::dimmer();
}

#endif

void setup() {
  Serial.begin(115200);
  // USB CDC (Tools -> USB CDC On Boot: Enabled): the port re-appears after every reset, so wait up
  // to 3 s for Serial Monitor to reconnect - otherwise the boot messages are lost. UART returns at once.
  for (uint32_t t0 = millis(); !Serial && millis() - t0 < 3000;) delay(10);
  delay(300);
  Serial.println();
  Serial.println("voicestrip " FW_VERSION);
  Serial.printf("INMP441: SCK=%d WS=%d SD=%d · LED R=%d G=%d B=%d (%s)\n", PIN_I2S_SCK, PIN_I2S_WS, PIN_I2S_SD,
                PIN_LED_R, PIN_LED_G, PIN_LED_B, LED_ACTIVE_LOW ? "LOW = põleb" : "HIGH = põleb");

  leds::begin();
  audio::begin();
  ota::begin();
#if COLLECTOR_MODE
  collector::begin();
#else
  if (!kws::begin(onCommand)) {
    leds::setStatus(leds::Status::Error);
    Serial.println("Häälkäsklused ei käivitunud - vaata ülal olevat viga.");
    for (;;) {  // still reachable over WiFi, so a fixed firmware can be uploaded without USB
      ota::step();
      delay(10);
    }
  }
  leds::flash(0, 255, 0, 600);  // short green flash: ready, listening
  Serial.println("Kuulan. Ütle nt \"sisse\".");
#endif
}

void loop() {
  ota::step();
#if COLLECTOR_MODE
  collector::step();
#else
  kws::step();
#endif
}
