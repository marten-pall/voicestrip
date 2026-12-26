// Firmware updates over WiFi (ArduinoOTA): after one USB upload with OTA_PASSWORD in config.h,
// the board shows up in Arduino IDE under Tools -> Port -> Network ports as "voicestrip".
// Works in both modes; in voice control mode this is the only thing WiFi is used for, and the
// commands keep working without it.
#pragma once

namespace ota {

void begin();  // after the mode's own begin() (collector mode starts WiFi itself)
void step();   // call from loop()

}  // namespace ota
