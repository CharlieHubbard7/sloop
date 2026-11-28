<p align="center"><img src="sloop/web/static/icon.svg" width="96" alt="Sloop"></p>

<h1 align="center">Sloop</h1>
<p align="center"><b>Wake up on the right side of your sleep.</b><br>
A smart wake system for WHOOP straps that works alongside <a href="https://github.com/ryanbr/noop">NOOP</a> and your lights.</p>

<p align="center">
  <img src="docs/tonight.png" width="180" alt="Tonight: wake time and bedtime plan">
  <img src="docs/night.png" width="180" alt="Bedside: live sleep stages">
  <img src="docs/rise.png" width="180" alt="Rise: sunrise and the wake check">
  <img src="docs/checkin.png" width="180" alt="Stay-awake check-in">
</p>

---

Sloop watches your sleep through your WHOOP strap and finds the lightest moment inside your wake window. It wakes you there with a sunrise on your bedroom lights and a gentle buzz that gets firmer, and it never wakes you later than your deadline. Then it makes sure you stay up: a short wake check stops the half-asleep reflex of silencing the alarm, and a stay-awake guard keeps the lights bright and checks in on you. If you miss a check-in, or your strap sees you drift back to sleep, the alarm comes back on.

It runs as a small bedside hub on a Mac or a Raspberry Pi. You use it from a phone web app that you add to your home screen.

## Try it in one minute

```bash
pip install git+https://github.com/charliehubbard7/sloop
```

```bash
sloop demo
```

The demo runs a simulated sleeper with a simulated strap and lights, fast-forwarded. Tap **I'm going to bed** and watch a whole night play out in about two minutes. The night ends with the sunrise, the wake check, the stay-awake guard and a morning brief.

## Set it up for real

```bash
sloop
```

This opens the setup wizard in your browser. It walks you through five steps:

1. **Your strap.** Pick how Sloop reaches your WHOOP (see the table below).
2. **Your lights.** Philips Hue, WiZ, LIFX, Govee, Home Assistant, or any light that lives only in Alexa.
3. **Your phone.** Scan the QR code, then use *Share → Add to Home Screen*. You can also turn on a loud backup alarm through the free [ntfy](https://ntfy.sh) app.
4. **Your schedule.** Set your weekday deadline. The default gentle wake window is 30 minutes.

To make Sloop start at login, run `sloop install-service`. That sets up launchd on macOS or systemd on Linux. `sloop doctor` checks every integration, and `sloop pair` shows the phone pairing QR code in your terminal.

### How Sloop reaches your strap

A WHOOP keeps one Bluetooth bond at a time, so Sloop is designed to share it with NOOP rather than fight over it.

| Setup | Sleep data | Strap buzz | Notes |
|---|---|---|---|
| **NOOP on your Mac** (recommended) | Reads NOOP's database read-only | NOOP's **Buzz Strap** action via a one-step Apple Shortcut named `Sloop Buzz` | Keep NOOP open and the Mac awake overnight. macOS may ask you to give your terminal Full Disk Access so Sloop can read NOOP's data. |
| **NOOP on Android** | NOOP's *Push export* sends each sync to Sloop at `http://<hub>:7878/noop/push` | Not possible while your phone holds the strap, so use the phone backup alarm and NOOP's own alarm | Implements NOOP's push protocol v1.0 exactly: gzip, idempotent acknowledgements, and rolling-window replacement. |
| **WHOOP 4.0 directly** | Live heart rate and R-R over Bluetooth | Strap motor, plus the strap's own firmware alarm armed at your deadline as a backstop | Raspberry Pi or Linux next to the bed. Requires `pip install 'sloop[bluetooth]'`, and the strap must be free of other apps. |
| **Heart-rate broadcast** | Live heart rate and R-R through the standard Bluetooth profile, while NOOP keeps the bond | Through the NOOP shortcut on a Mac | No motion data. |

On the Mac route, also turn on NOOP's own smart alarm and set it a couple of minutes after your Sloop deadline. That gives you a second, independent backstop on the strap itself.

### Lights

| Lights | How | Sunrise |
|---|---|---|
| Philips Hue | Local bridge, press-the-button pairing, pick a room | Smooth, using bridge transitions |
| WiZ | Local Wi-Fi (UDP), auto-discovery | Stepped every few seconds |
| LIFX | Cloud API token | Smooth |
| Govee | Developer API key | Stepped, because of Govee's rate limits |
| Home Assistant | URL and long-lived token, covers Kasa, Sengled, Nanoleaf and more | Smooth |
| **Alexa-only lights** | Alexa Routines triggered through [Voice Monkey](https://voicemonkey.io). The app lists the seven routines to create. | Seven steps |

Amazon offers no official way for an app to dim Alexa lights directly. If your bulbs are really Hue, WiZ or LIFX underneath, connect those directly for a smoother sunrise. The Alexa route is there for everything else. You can also set a **morning routine** that triggers any Alexa Routine (news, coffee, weather) once you're properly up.

## How it decides when to wake you

**Real-time sleep staging.** Each minute, Sloop turns heart rate, heart-rate variability (RMSSD from cleaned R-R intervals) and movement into features measured against your own night. A four-state hidden Markov model (wake, light, deep, REM) runs over those features as a forward filter, so every estimate uses only the past. The model encodes what the literature says about each stage:

- Deep sleep has heart rate at its nightly trough, steady beats, high parasympathetic HRV and no movement.
- REM has a higher heart rate with irregular swings and lower HRV, but no movement, because of muscle atonia.
- Deep sleep concentrates in the early cycles and REM lengthens towards morning.

**The wake policy** works through these rules in order:

1. It never fires before the window opens, and it always fires at the deadline. Smart logic can only move the wake earlier.
2. If you're **stirring** (movement plus a heart-rate lift), it wakes you then. That's the gentlest moment there is.
3. If you hold **light sleep** for two minutes while deep sleep is unlikely, it wakes you.
4. If you're **finishing REM** late in the window, it wakes you. REM carries less sleep inertia than deep sleep.
5. If live data is stale (for example, NOOP hasn't synced), it falls back to your **predicted cycle end**.
6. While **deep sleep** is likely, it waits, because waking from N3 is what causes the worst grogginess (Tassi & Muzet 2000).
7. If you're carrying real **sleep debt**, it only uses the back half of the window, which buys you extra rest.

**Personalised planning.** From up to four weeks of NOOP history, Sloop learns your sleep need (the 75th percentile of recent nights, kept between 7 and 9.5 hours), your cycle length (measured from REM-to-REM spacing in your hypnograms) and your sleep debt. It then recommends a bedtime that fits a whole number of cycles before your wake window.

**Lights.** In the evening the lights wind down warm and dim, because blue-rich evening light suppresses melatonin. In the morning a dawn ramp climbs on a perceptual curve through the window, then rises to 5000 K daylight over three minutes. During the guard they hold bright daylight, which raises self-rated alertness.

Every behaviour, the research behind it, and how strong that evidence is (strong, moderate, limited, mixed, or a design choice) is in **[docs/SCIENCE.md](docs/SCIENCE.md)**, with linked references.

On simulated nights the stager labels about 85% of deep minutes, 94% of REM minutes and 80% of light minutes correctly. Across the test nights it has not once woken the sleeper from deep sleep. Those are checks of the machinery, not clinical validation; see the limits below.

## Safety by design

- **The deadline always fires**, even with no data at all, and the tests prove it.
- **Independent backstops**: the strap's firmware alarm (on direct WHOOP 4.0), NOOP's own alarm (your setting), and the ntfy phone alarm.
- **No snooze, by design.** The research on snoozing is mixed. Sloop leaves it out because your goal is to not fall back asleep. See [the science](docs/SCIENCE.md).
- **Isolation**: a dead bulb, an expired token or a slow cloud API never blocks the strap buzz or the clock.
- **Restart-safe**: Sloop persists the night, so a restart at 4 AM resumes the same alarm.

## Privacy

Everything runs on your own network. NOOP's database is opened read-only, and the tests check that it is never written. Other phones must pair with a QR code before they can see anything. Light and phone integrations only send light levels and alarm text to the services you configure.

## Honest limits

- I couldn't test Sloop against a real strap, real bulbs or a real NOOP install while building it. Everything is tested against NOOP's published protocol documents and golden frames, against fake bulbs and clouds that record exact requests, and against simulated nights. Treat the first few mornings as a trial, and keep a backup alarm until you trust it.
- Sleep stages from heart rate and movement are estimates, not polysomnography. Sloop is not a medical device.
- On the Mac route, NOOP writes data as it syncs, so Sloop may see the night a few minutes late. When that happens, Sloop falls back to cycle timing and the screen says so.
- Direct Bluetooth supports WHOOP 4.0 only. The WHOOP 5.0/MG protocol is still being mapped by the NOOP project.
- A phone browser can only play the wake sound while Sloop is open with the screen on, which is what bedside mode is for. The ntfy app is the reliable phone alarm.

## Development

```bash
pip install -e '.[dev,bluetooth]'
```

```bash
pytest
```

The layout:

```
sloop/science/     signals, online sleep stager, cycle planner, wake policy (pure, fully tested)
sloop/sources/     NOOP database, NOOP push receiver, Bluetooth, simulator
sloop/actuators/   strap haptics, WHOOP 4.0 codec, light drivers, ntfy, morning routines
sloop/engine/      the nightly state machine, schedule, light curves, wake check
sloop/web/         HTTP API, live event stream, the phone app (no build step)
```

## Credits

Sloop builds on the interoperability work of the [NOOP](https://github.com/ryanbr/noop) project. Its WHOOP protocol, database layout and push-export documentation made this possible. Sloop contains no NOOP source code; its implementation is written from those published documents. Sloop is not affiliated with WHOOP, Amazon, NOOP, Signify, LIFX, Govee or Voice Monkey.
