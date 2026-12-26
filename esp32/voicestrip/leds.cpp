#include "leds.h"

#include <math.h>

#include "settings.h"

namespace leds {
namespace {

constexpr uint32_t PWM_HZ = 25000;  // above the audio band
constexpr uint8_t PWM_BITS = 8;
// Brightness steps for "heledam" / "tumedam" (scaled by LED_MAX_BRIGHTNESS)
constexpr uint8_t LEVELS[] = {12, 25, 50, 100, 170, 255};
constexpr int N_LEVELS = sizeof(LEVELS) / sizeof(LEVELS[0]);
constexpr int DEFAULT_LEVEL = 4;
constexpr uint32_t PULSE_PERIOD_MS = 6000;  // "hajuv": one slow breath
constexpr float PULSE_MIN = 0.40f;          // ... between 40 % and 100 % of the brightness
// Highest PWM value the pulse may reach. 255 is not PWM but a constant DC level, and through the
// MOSFET board DC is visibly brighter than 254 - at full brightness the top of every breath would
// flash. Staying a little below keeps the strip switching and the curve smooth.
constexpr uint32_t PULSE_TOP = 250;
constexpr uint32_t RAINBOW_PERIOD_MS = 12000;  // "vilkuv": one slow trip around the colour wheel
constexpr uint32_t COLOR_FADE_MS = 1500;    // a colour command glides to the new colour through the hues

enum class Effect : uint8_t { Steady, Pulse, Rainbow };

// Colour transitions go around the colour wheel (HSV) instead of straight through RGB: red ->
// green passes orange and yellow at full brightness instead of a muddy dark yellow.
void rgbToHsv(uint8_t r8, uint8_t g8, uint8_t b8, float &h, float &s, float &v) {
  float r = r8 / 255.0f, g = g8 / 255.0f, b = b8 / 255.0f;
  float mx = fmaxf(r, fmaxf(g, b)), mn = fminf(r, fminf(g, b)), d = mx - mn;
  v = mx;
  s = mx > 0.0f ? d / mx : 0.0f;
  if (d <= 0.0f) h = 0.0f;
  else if (mx == r) h = 60.0f * fmodf((g - b) / d + 6.0f, 6.0f);
  else if (mx == g) h = 60.0f * ((b - r) / d + 2.0f);
  else h = 60.0f * ((r - g) / d + 4.0f);
}

void hsvToRgb(float h, float s, float v, uint8_t &r, uint8_t &g, uint8_t &b) {
  float c = v * s, x = c * (1.0f - fabsf(fmodf(h / 60.0f, 2.0f) - 1.0f)), m = v - c;
  float rf = 0, gf = 0, bf = 0;
  switch (static_cast<int>(h / 60.0f) % 6) {
    case 0: rf = c; gf = x; break;
    case 1: rf = x; gf = c; break;
    case 2: gf = c; bf = x; break;
    case 3: gf = x; bf = c; break;
    case 4: rf = x; bf = c; break;
    default: rf = c; bf = x; break;
  }
  r = static_cast<uint8_t>((rf + m) * 255.0f + 0.5f);
  g = static_cast<uint8_t>((gf + m) * 255.0f + 0.5f);
  b = static_cast<uint8_t>((bf + m) * 255.0f + 0.5f);
}

// x = 0..1 from colour a to colour b the short way around the hue circle
void mixColors(const uint8_t a[3], const uint8_t b[3], float x, uint8_t &r, uint8_t &g, uint8_t &bl) {
  float h1, s1, v1, h2, s2, v2;
  rgbToHsv(a[0], a[1], a[2], h1, s1, v1);
  rgbToHsv(b[0], b[1], b[2], h2, s2, v2);
  if (s1 < 0.05f) h1 = h2;  // white/grey has no hue: just saturate towards the new colour
  if (s2 < 0.05f) h2 = h1;
  float dh = h2 - h1;
  if (dh > 180.0f) dh -= 360.0f;
  if (dh < -180.0f) dh += 360.0f;
  float h = fmodf(h1 + dh * x + 360.0f, 360.0f);
  hsvToRgb(h, s1 + (s2 - s1) * x, v1 + (v2 - v1) * x, r, g, bl);
}

struct State {
  Status status = Status::None;
  bool on = false;
  uint8_t r = 255, g = 255, b = 255;         // the colour set by the last command
  uint8_t from[3] = {255, 255, 255};          // ... and where its transition started
  uint32_t fadeStart = 0;
  bool fading = false;
  int level = DEFAULT_LEVEL;
  Effect effect = Effect::Steady;
  uint32_t effectStart = 0;
  float rainbowHue = 0.0f;                    // "vilkuv" starts from the colour that was showing
  uint8_t flashR = 0, flashG = 0, flashB = 0;
  uint32_t flashUntil = 0;
};

State state;
portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;

void write(uint8_t pin, uint8_t level) {
  ledcWrite(pin, LED_ACTIVE_LOW ? 255 - level : level);
}

uint8_t scale(uint8_t value, uint32_t brightness) {
  return static_cast<uint8_t>(value * brightness / 255);
}

void statusColor(Status status, uint32_t ms, uint8_t &r, uint8_t &g, uint8_t &b) {
  bool slow = (ms / 500) % 2, fast = (ms / 125) % 2;
  r = g = b = 0;
  switch (status) {
    case Status::Wifi:        if (slow) b = 255; break;
    case Status::NoServer:    if (slow) { r = 255; g = 140; } break;
    case Status::Idle:        g = 255; break;
    case Status::Monitor:     g = 120; b = 255; break;
    case Status::Recording:   r = 255; break;
    case Status::UploadError:
    case Status::Error:       if (fast) r = 255; break;
    case Status::None:        break;
  }
  r = scale(r, LED_BRIGHTNESS);
  g = scale(g, LED_BRIGHTNESS);
  b = scale(b, LED_BRIGHTNESS);
}

// The steady colour at time `ms`, including a running transition.
void baseColor(const State &s, uint32_t ms, uint8_t &r, uint8_t &g, uint8_t &b) {
  uint32_t t = ms - s.fadeStart;
  if (!s.fading || t >= COLOR_FADE_MS) {
    r = s.r, g = s.g, b = s.b;
    return;
  }
  float x = static_cast<float>(t) / COLOR_FADE_MS;
  x = x * x * (3.0f - 2.0f * x);  // ease in and out
  const uint8_t to[3] = {s.r, s.g, s.b};
  mixColors(s.from, to, x, r, g, b);
}

// The "vilkuv" colour at time `ms`: full saturation, hue moving slowly around the wheel.
void rainbowColor(const State &s, uint32_t ms, uint8_t &r, uint8_t &g, uint8_t &b) {
  float turn = static_cast<float>((ms - s.effectStart) % RAINBOW_PERIOD_MS) / RAINBOW_PERIOD_MS;
  hsvToRgb(fmodf(s.rainbowHue + 360.0f * turn, 360.0f), 1.0f, 1.0f, r, g, b);
}

// What the light shows at `ms` before brightness: steady colour, transition or rainbow.
void shownColor(const State &s, uint32_t ms, uint8_t &r, uint8_t &g, uint8_t &b) {
  if (s.effect == Effect::Rainbow) rainbowColor(s, ms, r, g, b);
  else baseColor(s, ms, r, g, b);
}

void change(void (*fn)(State &)) {
  portENTER_CRITICAL(&lock);
  fn(state);
  portEXIT_CRITICAL(&lock);
}

}  // namespace

void begin() {
  ledcAttach(PIN_LED_R, PWM_HZ, PWM_BITS);
  ledcAttach(PIN_LED_G, PWM_HZ, PWM_BITS);
  ledcAttach(PIN_LED_B, PWM_HZ, PWM_BITS);
  tick();
}

void tick() {
  static uint32_t last = UINT32_MAX;
  portENTER_CRITICAL(&lock);
  State s = state;
  portEXIT_CRITICAL(&lock);

  uint32_t ms = millis();
  uint8_t r = 0, g = 0, b = 0;
  if (static_cast<int32_t>(s.flashUntil - ms) > 0) {
    r = scale(s.flashR, LED_BRIGHTNESS);
    g = scale(s.flashG, LED_BRIGHTNESS);
    b = scale(s.flashB, LED_BRIGHTNESS);
  } else if (s.status != Status::None) {
    statusColor(s.status, ms, r, g, b);
  } else if (s.on) {
    shownColor(s, ms, r, g, b);
    uint32_t t = ms - s.effectStart;
    uint32_t brightness = static_cast<uint32_t>(LEVELS[s.level]) * LED_MAX_BRIGHTNESS / 255;
    if (s.effect == Effect::Pulse) {
      // Smooth breathing between the current brightness and PULSE_MIN of it. The MOSFET board
      // shows nothing for very short PWM pulses, so the bottom never goes below the dimmest
      // "tumedam" step (LEVELS[0], known to be visible); at the dimmest levels the breath goes up
      // from there instead, keeping the same 1 : PULSE_MIN depth at every brightness.
      float floor = static_cast<float>(LEVELS[0]) * LED_MAX_BRIGHTNESS / 255;
      float hi = fmaxf(static_cast<float>(brightness), floor / PULSE_MIN);
      float lo = fmaxf(hi * PULSE_MIN, floor);
      float phase = static_cast<float>(t % PULSE_PERIOD_MS) / PULSE_PERIOD_MS;
      float w = 0.5f * (1.0f + cosf(2.0f * static_cast<float>(M_PI) * phase));  // 1 -> 0 -> 1
      brightness = static_cast<uint32_t>(lo + (hi - lo) * w + 0.5f);
      if (brightness > PULSE_TOP) brightness = PULSE_TOP;
    }
    r = scale(r, brightness);
    g = scale(g, brightness);
    b = scale(b, brightness);
#if LED_MAX_CURRENT_MA > 0
    // Current budget: each channel draws ~1/3 of LED_STRIP_FULL_MA at full duty, so the strip's
    // current is proportional to r + g + b. Above the budget, scale all three down together
    // (same colour, just dimmer) - with a budget near the full current only white hits it.
    constexpr uint32_t MAX_SUM = 765UL * LED_MAX_CURRENT_MA / LED_STRIP_FULL_MA;
    uint32_t sum = static_cast<uint32_t>(r) + g + b;
    if (sum > MAX_SUM) {
      r = static_cast<uint8_t>(r * MAX_SUM / sum);
      g = static_cast<uint8_t>(g * MAX_SUM / sum);
      b = static_cast<uint8_t>(b * MAX_SUM / sum);
    }
#endif
  }

  uint32_t packed = (r << 16) | (g << 8) | b;
  if (packed == last) return;
  last = packed;
  write(PIN_LED_R, r);
  write(PIN_LED_G, g);
  write(PIN_LED_B, b);
}

void setStatus(Status status) {
  portENTER_CRITICAL(&lock);
  state.status = status;
  portEXIT_CRITICAL(&lock);
}

void flash(uint8_t r, uint8_t g, uint8_t b, uint32_t ms) {
  portENTER_CRITICAL(&lock);
  state.flashR = r, state.flashG = g, state.flashB = b;
  state.flashUntil = millis() + ms;
  portEXIT_CRITICAL(&lock);
}

bool isOn() {
  portENTER_CRITICAL(&lock);
  bool on = state.on;
  portEXIT_CRITICAL(&lock);
  return on;
}

void turnOn() {
  change([](State &s) { s.on = true; });
}

void turnOff() {
  change([](State &s) { s.on = false; s.effect = Effect::Steady; });
}

void setColor(uint8_t r, uint8_t g, uint8_t b) {
  uint32_t ms = millis();
  portENTER_CRITICAL(&lock);
  // start from whatever is showing now (mid-transition or a "vilkuv" colour), so nothing jumps
  uint8_t cr, cg, cb;
  shownColor(state, ms, cr, cg, cb);
  state.from[0] = cr, state.from[1] = cg, state.from[2] = cb;
  state.r = r, state.g = g, state.b = b;
  state.fadeStart = ms;
  state.fading = true;
  state.effect = Effect::Steady;
  portEXIT_CRITICAL(&lock);
}

void startPulse() {
  portENTER_CRITICAL(&lock);
  state.effect = Effect::Pulse;
  state.effectStart = millis();
  portEXIT_CRITICAL(&lock);
}

void startRainbow() {
  uint32_t ms = millis();
  portENTER_CRITICAL(&lock);
  // begin the wheel at the hue that is showing now, so the colour does not jump
  uint8_t cr, cg, cb;
  shownColor(state, ms, cr, cg, cb);
  float h, sat, v;
  rgbToHsv(cr, cg, cb, h, sat, v);
  state.rainbowHue = sat < 0.05f ? 0.0f : h;  // white has no hue: start from red
  state.fading = false;
  state.effect = Effect::Rainbow;
  state.effectStart = ms;
  portEXIT_CRITICAL(&lock);
}

void brighter() {
  change([](State &s) { if (s.level < N_LEVELS - 1) s.level++; });
}

void dimmer() {
  change([](State &s) { if (s.level > 0) s.level--; });
}

}  // namespace leds
