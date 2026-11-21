// RGB LED strip through the MOSFET board: status colours (collector mode, errors) and the
// light itself (voice control). tick() is called every ~16 ms from the audio capture task,
// so blinking and fading keep going while the main loop is busy.
#pragma once

#include <stdint.h>

namespace leds {

enum class Status : uint8_t {
  None,         // no status shown: the strip shows the light state (voice control)
  Wifi,         // blue blink: connecting to WiFi
  NoServer,     // yellow blink: WiFi ok, collector server not answering
  Idle,         // green: collector online, waiting
  Monitor,      // cyan: mic test page open
  Recording,    // red: recording
  UploadError,  // fast red blink: uploads failing
  Error,        // fast red blink: fatal error (see Serial)
};

void begin();
void tick();
void setStatus(Status status);
void flash(uint8_t r, uint8_t g, uint8_t b, uint32_t ms);  // short confirmation, then back to normal

// Voice control. Only turnOn() switches the light on; the others change the light's colour,
// effect or brightness and are meant for when it is on (voicestrip.ino ignores them otherwise).
bool isOn();
void turnOn();
void turnOff();                                  // also stops effects
void setColor(uint8_t r, uint8_t g, uint8_t b);  // glides there in 1.5 s through the hues, stops effects
void startPulse();                               // current colour breathes 40..100 % over 6 s ("hajuv")
void startRainbow();                             // slow rainbow fade, 12 s per round ("vilkuv")
void brighter();
void dimmer();

}  // namespace leds
