<p align="center"><img src="sloop/web/static/icon.svg" width="88" alt="Sloop"></p>

<h1 align="center">Sloop</h1>
<p align="center"><b>Wake up on the right side of your sleep.</b><br>
A smart wake system for WHOOP 5.0, MG and 4.0, with your lights, built to work alongside <a href="https://github.com/ryanbr/noop">NOOP</a>.</p>

<p align="center">
  <img src="docs/tonight.jpg" width="160" alt="Tonight: wake time and a cycle-aligned bedtime">
  <img src="docs/night.jpg" width="160" alt="Bedside: live, scrubbable sleep stages">
  <img src="docs/rise.jpg" width="160" alt="Rise: sunrise and the wake check">
  <img src="docs/guard.jpg" width="160" alt="Stay-awake check-in">
  <img src="docs/morning.jpg" width="160" alt="Morning brief">
</p>

---

Waking out of deep sleep is what makes mornings miserable, and that is one of the most consistent findings in sleep research. Sloop watches your night through your WHOOP strap and waits out deep sleep inside your wake window. It wakes you when you stir or settle into light sleep, and never later than your deadline. The wake itself is a sunrise on your bedroom lights and a buzz on your wrist that grows firmer. Then Sloop makes sure you stay up. A short wake check stops you silencing the alarm on autopilot, and a stay-awake guard keeps the lights bright and checks in on you. If you miss a check-in, or your strap sees you drift back to sleep, the alarm starts again.

Sloop runs as a small hub next to your bed, on a Raspberry Pi or a Mac. You use it from a phone app that you add to your home screen.

## Try it in one minute

```bash
pip install git+https://github.com/CharlieHubbard7/sloop
```

```bash
sloop demo
```

The demo is a simulated sleeper with a simulated strap and lights, fast-forwarded. Slide to sleep and a whole night plays out in about two minutes, ending in the sunrise, the wake check, the guard and your morning brief.

## Set it up

```bash
pip install 'sloop[bluetooth] @ git+https://github.com/CharlieHubbard7/sloop'
```

```bash
sloop
```

Setup asks one thing per screen: your strap, your lights, a phone backup, and when you need to be up. Then open Sloop on your phone (scan the code in Settings, or run `sloop pair`) and use **Share → Add to Home Screen**. To start Sloop at login, run `sloop install-service`. `sloop doctor` checks every connection.

### Your strap

A WHOOP pairs with one device at a time, so pick one way in:

| Setup | Sleep data | Buzz | Backup alarm on the strap |
|---|---|---|---|
| **WHOOP 5.0 / MG, direct** (recommended) | Live heart rate and R-R over Bluetooth | Yes | Yes, in Sloop's own alarm slot |
| **WHOOP 4.0, direct** | Live heart rate and R-R over Bluetooth | Yes | Yes |
| **NOOP on a Mac** | NOOP's database, read-only | NOOP's **Buzz Strap** shortcut (works on 4.0 and 5.0) | Use NOOP's own alarm |
| **NOOP on Android** | NOOP's push export to `http://<hub>:7878/noop/push` | No, your phone holds the strap | Use NOOP's own alarm |
| **Heart-rate broadcast** | Live heart rate alongside NOOP | Through the NOOP shortcut on a Mac | No |

**Pairing a WHOOP 5.0 or MG directly.** Quit the WHOOP app and NOOP everywhere, or turn their Bluetooth off. Tap the strap firmly until its lights flash blue. Then choose **WHOOP 5.0 / MG** in Sloop. If the strap won't finish pairing, Sloop keeps your live heart rate flowing and tells you, so the night still works and the deadline still fires.

The 5.0 support is written from NOOP's published protocol documentation and tested byte for byte against NOOP's golden frames, several of which were captured from real 5.0 and MG straps. It covers the connection handshake, the live heart-rate record, the buzz, and the firmware alarm. Sloop never uses the strap's "run alarm" command to buzz, because on a 5.0 that clears the stored alarm and would wipe out the backup.

### Your lights

| Lights | How | Sunrise |
|---|---|---|
| Philips Hue | Local bridge, press-the-button pairing | Smooth |
| WiZ | Local Wi-Fi, auto-discovery | Stepped every few seconds |
| LIFX | Cloud token | Smooth |
| Govee | Developer API key | Stepped, within Govee's rate limits |
| Home Assistant | URL and token, covers Kasa, Sengled, Nanoleaf and more | Smooth |
| **Alexa-only lights** | Alexa Routines triggered through [Voice Monkey](https://voicemonkey.io); setup lists the seven routines | Seven steps |

Amazon offers no official way for an app to dim Alexa lights. If your bulbs are Hue, WiZ or LIFX underneath, connect those directly for a smoother sunrise. A morning routine can also start any Alexa Routine (news, coffee, weather) once you're properly up.

## The science, honestly graded

Every behaviour in Sloop is listed in **[docs/SCIENCE.md](docs/SCIENCE.md)** and in the app's Science screen, with what the research shows, a grade, and linked references. The grades are Strong, Moderate, Limited, Mixed, or Design choice. The two are generated from one registry, `sloop/science/evidence.py`, and a test keeps them in sync.

| What Sloop does | Evidence |
|---|---|
| Avoids waking you from deep sleep | Strong (Tassi & Muzet 2000; Hilditch & McHill 2019) |
| Reads stages from heart rate, HRV and movement | Strong physiology (Trinder 2001; Somers 1993), moderate wearable accuracy (Walch 2019; Miller 2020) |
| Wakes you when you stir | Moderate (Sforza 2000) |
| Sunrise before the alarm | Moderate (Giménez 2010; van de Werken 2010; Thompson 2014) |
| Bright light during the guard | Moderate, mostly self-rated alertness (Scheer & Buijs 1999; Campanella 2024) |
| Warm, dim wind-down | Strong (Gooley 2011) |
| Sleep need and debt | Strong for the 7-hour floor (Watson 2015, Kitamura 2016); Sloop's estimator is its own heuristic |
| No snooze | Mixed. Snoozing isn't proven harmful (Ogawa 2022 vs Sundelin 2023); Sloop leaves it out because your goal is to stay up |
| Wake check and guard | Design choice, with no direct study |

No randomized trial has yet tested a wearable alarm that times itself to light sleep. The mechanism is well supported, but the product category isn't proven. That's why Sloop asks how you feel each morning and shows you, in Mornings, whether gentle wake-ups actually feel better for you.

## How it decides

1. It never fires before your window opens, and it always fires at your deadline, even with no data at all.
2. If you're stirring (a heart-rate lift with movement, or a sharp surge alone on straps without motion data), it wakes you then.
3. If you hold light sleep for two minutes while deep sleep is unlikely, it wakes you.
4. If you're finishing REM late in the window, it wakes you.
5. If live data goes stale, it falls back to your predicted cycle end.
6. While deep sleep is likely, it waits.
7. If you're carrying real sleep debt, it uses only the back half of your window.

Staging is a four-state hidden Markov model run as a live filter over one-minute epochs. Every feature is measured against your own night, so it adapts to your physiology rather than a population average.

## Design

Night is true black with ivory type, which is easy on the eyes at 3 AM and on OLED. Morning turns to warm ivory paper. There is one clay accent. Large numbers are set in an editorial serif (Newsreader) and the interface in Inter, both bundled so the app works offline on your home network. The interactions are built for one hand in bed: slide to sleep, a keypad for the wake time, charts you scrub with a finger, hold to cancel, and bottom sheets you swipe away.

## Safety and privacy

- **The deadline always fires**, and tests prove it does so with no data at all. On direct connections the strap's own alarm is armed as an independent backstop, and the phone alarm is a third.
- **One morning, one wake.** Once you're up, any other alarm that day is skipped.
- **Isolation.** A dead bulb, an expired token or a slow cloud never blocks the buzz or the clock.
- **Restart-safe.** A restart at 4 AM resumes the same night.
- **Private.** Everything runs on your network. NOOP's database is opened read-only, and a test checks it is never written. Phones must pair with a QR code before they can see anything.

## Honest limits

- None of this could be tested on a real strap, real bulbs or a real NOOP install while it was being built. It is tested against NOOP's published protocol documents and hardware-captured frames, against fake Bluetooth stacks and fake light APIs that record exact bytes, and against simulated nights. Keep a backup alarm for the first week.
- Sleep stages from a wrist strap are estimates. Sloop is not a medical device.
- On a WHOOP 5.0 Sloop doesn't decode motion yet, so it stages from heart rate and HRV and uses heart-rate surges to spot stirring.
- A phone browser plays the wake sound only while Sloop is open with the screen on, which is what bedside mode is for. The free ntfy app is the reliable phone alarm.

## Development

```bash
pip install -e '.[dev,bluetooth]'
```

```bash
pytest
```

```
sloop/science/     signals, live sleep stager, cycle planner, wake policy, evidence registry
sloop/sources/     NOOP database, NOOP push receiver, Bluetooth, simulator
sloop/actuators/   WHOOP 5.0 and 4.0 codecs and links, haptics, light drivers, ntfy, routines
sloop/engine/      the nightly state machine, schedule, light curves, wake check
sloop/web/         HTTP API, live event stream, the phone app (ES modules, no build step)
```

## Credits

Sloop builds on the interoperability work of the [NOOP](https://github.com/ryanbr/noop) project, whose WHOOP protocol, database and push-export documentation made this possible. Sloop contains no NOOP source code; it is written from those published documents. Fonts are Newsreader and Inter under the SIL Open Font License. Sloop is not affiliated with WHOOP, Amazon, NOOP, Signify, LIFX, Govee or Voice Monkey.
