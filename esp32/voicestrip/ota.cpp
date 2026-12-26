#include "ota.h"

#include "settings.h"

#if OTA_ENABLED

#include <ArduinoOTA.h>
#include <WiFi.h>

#include "audio.h"
#include "leds.h"

namespace ota {
namespace {

bool started = false;

}  // namespace

void begin() {
#if !COLLECTOR_MODE
  // voice control has no WiFi of its own: connect in the background, commands work meanwhile
  WiFi.mode(WIFI_STA);
  WiFi.setHostname(OTA_HOSTNAME);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.printf("WiFi (OTA jaoks): ühendan võrku \"%s\"...\n", WIFI_SSID);
#endif
  ArduinoOTA.setHostname(OTA_HOSTNAME);
  ArduinoOTA.setPassword(OTA_PASSWORD);
  ArduinoOTA.onStart([]() {
    audio::setCapturing(false);  // flash writes stall everything else anyway
    leds::setStatus(leds::Status::Monitor);  // cyan while updating
    Serial.println("OTA: uuendus algas");
  });
  ArduinoOTA.onProgress([](unsigned int done, unsigned int total) {
    static unsigned int lastTenth = 11;
    unsigned int tenth = total ? done * 10 / total : 0;
    if (tenth != lastTenth) Serial.printf("OTA: %u%%\n", tenth * 10);
    lastTenth = tenth;
  });
  ArduinoOTA.onEnd([]() { Serial.println("OTA: valmis, taaskäivitan"); });
  ArduinoOTA.onError([](ota_error_t error) {
    Serial.printf("OTA viga %u (vale parool? katkenud ühendus?) - taaskäivitan vana firmware'iga\n",
                  static_cast<unsigned>(error));
    delay(100);
    ESP.restart();  // the old firmware is untouched; a restart is the simplest way back to normal
  });
}

void step() {
  if (WiFi.status() != WL_CONNECTED) return;
  if (!started) {
    ArduinoOTA.begin();
    started = true;
    Serial.printf("OTA valmis: Arduino IDE -> Tools -> Port -> \"%s at %s\"\n", OTA_HOSTNAME,
                  WiFi.localIP().toString().c_str());
  }
  ArduinoOTA.handle();
}

}  // namespace ota

#else  // !OTA_ENABLED

namespace ota {

void begin() {
  Serial.println("OTA väljas (WiFi uuendusteks lisa config.h-sse WIFI_SSID, WIFI_PASSWORD ja OTA_PASSWORD)");
}

void step() {}

}  // namespace ota

#endif  // OTA_ENABLED
