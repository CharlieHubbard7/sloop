"""The evidence behind every Sloop behaviour, graded honestly.

This registry is the single source of truth for both ``docs/SCIENCE.md`` (generated with
``python -m sloop.science.evidence``) and the in-app Science screen, so the two never disagree.

Grades
------
* **Strong**: consistent findings across controlled studies or authoritative reviews.
* **Moderate**: controlled studies support it, with smaller samples or some inconsistency.
* **Limited**: small, self-report or single studies; plausible, not settled.
* **Mixed**: studies disagree.
* **Design choice**: no direct evidence; a product decision made for your stated goal.

Every reference below was checked against PubMed, the publisher, or PMC before inclusion.
"""

from __future__ import annotations

from dataclasses import dataclass, field

STRONG, MODERATE, LIMITED, MIXED, DESIGN = "Strong", "Moderate", "Limited", "Mixed", "Design choice"
GRADES_ORDER = (STRONG, MODERATE, LIMITED, MIXED, DESIGN)


@dataclass(frozen=True)
class Ref:
    cite: str
    url: str


@dataclass(frozen=True)
class Evidence:
    id: str
    title: str
    grade: str
    finding: str
    in_sloop: str
    refs: tuple[Ref, ...] = field(default_factory=tuple)

    def to_json(self) -> dict:
        return {"id": self.id, "title": self.title, "grade": self.grade, "finding": self.finding,
                "inSloop": self.in_sloop, "refs": [{"cite": r.cite, "url": r.url} for r in self.refs]}


TASSI = Ref("Tassi P, Muzet A. Sleep inertia. Sleep Med Rev. 2000;4(4):341-353.",
            "https://pubmed.ncbi.nlm.nih.gov/12531174/")
HILDITCH_19 = Ref("Hilditch CJ, McHill AW. Sleep inertia: current insights. Nat Sci Sleep. 2019;11:155-165.",
                  "https://pmc.ncbi.nlm.nih.gov/articles/PMC6710480/")
HILDITCH_16 = Ref("Hilditch CJ, Dorrian J, Banks S. Time to wake up: reactive countermeasures to sleep inertia. "
                  "Ind Health. 2016;54(6):528-541.", "https://pmc.ncbi.nlm.nih.gov/articles/PMC5136610/")
TRINDER = Ref("Trinder J, et al. Autonomic activity during human sleep as a function of time and sleep stage. "
              "J Sleep Res. 2001;10(4):253-264.", "https://pubmed.ncbi.nlm.nih.gov/11903855/")
SOMERS = Ref("Somers VK, et al. Sympathetic-nerve activity during sleep in normal subjects. "
             "N Engl J Med. 1993;328(5):303-307.", "https://www.nejm.org/doi/full/10.1056/NEJM199302043280502")
WALCH = Ref("Walch O, et al. Sleep stage prediction with raw acceleration and photoplethysmography heart rate data "
            "derived from a consumer wearable device. Sleep. 2019;42(12):zsz180.",
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC6930135/")
MILLER = Ref("Miller DJ, et al. A validation study of the WHOOP strap against polysomnography to assess sleep. "
             "J Sports Sci. 2020;38(22):2631-2636.", "https://pubmed.ncbi.nlm.nih.gov/32713257/")
TASKFORCE = Ref("Task Force of the ESC and NASPE. Heart rate variability: standards of measurement, physiological "
                "interpretation and clinical use. Circulation. 1996;93(5):1043-1065.",
                "https://doi.org/10.1161/01.CIR.93.5.1043")
FEINBERG = Ref("Feinberg I, Floyd TC. Systematic trends across the night in human sleep cycles. "
               "Psychophysiology. 1979;16(3):283-291.", "https://doi.org/10.1111/j.1469-8986.1979.tb02991.x")
GIMENEZ = Ref("Giménez MC, et al. Effects of artificial dawn on subjective ratings of sleep inertia and dim light "
              "melatonin onset. Chronobiol Int. 2010;27(6):1219-1241.", "https://pubmed.ncbi.nlm.nih.gov/20653451/")
VDWERKEN = Ref("van de Werken M, et al. Effects of artificial dawn on sleep inertia, skin temperature, and the "
               "awakening cortisol response. J Sleep Res. 2010;19(3):425-435.",
               "https://pure.rug.nl/ws/portalfiles/portal/6750196/2010JSleepResvdWerken.pdf")
THOMPSON = Ref("Thompson A, et al. Effects of dawn simulation on markers of sleep inertia and post-waking "
               "performance in humans. Eur J Appl Physiol. 2014;114:1049-1056.",
               "https://doi.org/10.1007/s00421-014-3033-4")
SCHEER = Ref("Scheer FA, Buijs RM. Light affects morning salivary cortisol in humans. "
             "J Clin Endocrinol Metab. 1999;84(9):3395-3398.", "https://pubmed.ncbi.nlm.nih.gov/10487717/")
CAMPANELLA = Ref("Campanella C, et al. The efficacy of a multimodal bedroom-based 'smart' alarm system on mitigating "
                 "the effects of sleep inertia. Clocks Sleep. 2024;6(1):183-199.",
                 "https://pmc.ncbi.nlm.nih.gov/articles/PMC10969141/")
GOOLEY = Ref("Gooley JJ, et al. Exposure to room light before bedtime suppresses melatonin onset and shortens "
             "melatonin duration in humans. J Clin Endocrinol Metab. 2011;96(3):E463-E472.",
             "https://pmc.ncbi.nlm.nih.gov/articles/PMC3047226/")
MCFARLANE = Ref("McFarlane SJ, et al. Alarm tones, music and their elements: a mixed-methods analysis of reported "
                "waking sounds for the prevention of sleep inertia. PLoS One. 2020;15(1):e0215788.",
                "https://pmc.ncbi.nlm.nih.gov/articles/PMC6986749/")
OGAWA = Ref("Ogawa K, Kaizuma-Ueyama E, Hayashi M. Effects of using a snooze alarm on sleep inertia after morning "
            "awakening. J Physiol Anthropol. 2022.", "https://pmc.ncbi.nlm.nih.gov/articles/PMC9804954/")
SUNDELIN = Ref("Sundelin T, Landry S, Axelsson J. Is snoozing losing? Why intermittent morning alarms are used and "
               "how they affect sleep, cognition, cortisol, and mood. J Sleep Res. 2023;e14054.",
               "https://doi.org/10.1111/jsr.14054")
WATSON = Ref("Watson NF, et al. Recommended amount of sleep for a healthy adult: a joint consensus statement of the "
             "AASM and SRS. J Clin Sleep Med. 2015;11(6):591-592.", "https://pmc.ncbi.nlm.nih.gov/articles/PMC4434546/")
KITAMURA = Ref("Kitamura S, et al. Estimating individual optimal sleep duration and potential sleep debt. "
               "Sci Rep. 2016;6:35812.", "https://pmc.ncbi.nlm.nih.gov/articles/PMC5075948/")
SFORZA = Ref("Sforza E, Jouny C, Ibanez V. Cardiac activation during arousal in humans: further evidence for "
             "hierarchy in the arousal response. Clin Neurophysiol. 2000;111(9):1611-1619.",
             "https://pubmed.ncbi.nlm.nih.gov/?term=Cardiac+activation+during+arousal+in+humans+hierarchy+Sforza")
OHAYON = Ref("Ohayon MM, et al. Meta-analysis of quantitative sleep parameters from childhood to old age in healthy "
             "individuals. Sleep. 2004;27(7):1255-1273.", "https://doi.org/10.1093/sleep/27.7.1255")

EVIDENCE: tuple[Evidence, ...] = (
    Evidence(
        "deep-sleep-inertia", "Don't wake from deep sleep", STRONG,
        "Waking abruptly out of slow-wave (deep) sleep produces the most grogginess. Waking from light sleep "
        "produces the least, and REM sits in between. Grogginess usually fades over the first 15 to 30 minutes.",
        "This is the core of Sloop. It reads your current sleep state every minute, not a forecast. Inside your "
        "window it waits out deep sleep and wakes you when you stir or hold light sleep, accepting REM only late in "
        "the window. If you're still in deep sleep at your wake time, it gives you up to 10 more minutes (you choose, "
        "or turn it off) to come out of it, then wakes you regardless.",
        (TASSI, HILDITCH_19)),
    Evidence(
        "arousal", "Catch the moment you stir", MODERATE,
        "Brief spontaneous arousals from sleep come with a graded heart-rate surge, even when they are too short "
        "to remember. Movement usually comes with them.",
        "Sloop treats movement plus a heart-rate lift as \"stirring\", the gentlest moment to wake you. Without a "
        "motion sensor (a WHOOP 5.0 on the bond-free stream), it uses a sharp heart-rate surge alone, with a "
        "stricter threshold.",
        (SFORZA,)),
    Evidence(
        "sleep-loss", "Short nights make mornings harder", MODERATE,
        "Sleep inertia is worse after prior sleep loss.",
        "When you're carrying real sleep debt, Sloop uses only the back half of your window, so you get more rest.",
        (HILDITCH_19, KITAMURA)),
    Evidence(
        "autonomic", "Your heart changes with each sleep stage", STRONG,
        "In non-REM sleep, especially deep sleep, the parasympathetic system dominates: heart rate falls to its "
        "trough and beat-to-beat variability is high and regular. In REM, autonomic activity looks much like "
        "wakefulness, with surges and irregular heart rate.",
        "Sloop's stager compares each minute's heart rate, heart-rate variability (RMSSD) and HR irregularity "
        "with your own night.",
        (TRINDER, SOMERS, TASKFORCE)),
    Evidence(
        "wearable-staging", "Wearables estimate stages, imperfectly", MODERATE,
        "Heart rate plus movement from a wrist device separates sleep from wake well and four stages only "
        "moderately. Against lab polysomnography, WHOOP agreed 89% on sleep versus wake, with clearly lower agreement across four stages. "
        "Light versus deep is the weakest distinction.",
        "Sloop treats stages as probabilities, not facts. The deadline never depends on them, and the app says "
        "\"estimate\" wherever it shows one.",
        (WALCH, MILLER)),
    Evidence(
        "cycles", "Sleep runs in ~90-minute cycles", STRONG,
        "A night is a series of non-REM/REM cycles averaging roughly 90 to 100 minutes, with deep sleep "
        "concentrated early and REM growing longer towards morning.",
        "Sloop's model expects deep sleep early and REM late. When live data is stale, it falls back to your "
        "predicted cycle ends. The bedtime plan counts whole cycles, a sensible rule of thumb rather than a proven "
        "method, because real cycles vary from night to night.",
        (FEINBERG,)),
    Evidence(
        "dawn", "A sunrise before your alarm", MODERATE,
        "A light that brightens over the last ~30 minutes of sleep reduced reported grogginess and raised "
        "self-rated alertness in controlled home and lab studies. Effects on objective performance are less "
        "consistent.",
        "Your lights climb on a perceptual curve through your wake window, from deep amber to warm white.",
        (GIMENEZ, VDWERKEN, THOMPSON)),
    Evidence(
        "morning-light", "Bright light once you're up", MODERATE,
        "Bright morning light raises self-rated alertness and boosts the morning cortisol rise. In one lab test of a "
        "combined light, sound and temperature smart alarm, overall effects on grogginess were small and depended "
        "on chronotype and how long the light was on.",
        "During the stay-awake guard your lights hold bright daylight white, and Sloop suggests getting outside.",
        (SCHEER, HILDITCH_16, CAMPANELLA)),
    Evidence(
        "evening-light", "Dim, warm light before bed", STRONG,
        "Ordinary room light in the evening suppressed and delayed melatonin in 99% of people, shortening its "
        "night-time window by about 90 minutes.",
        "Wind-down shifts your lights to dim amber in the 45 minutes before your suggested bedtime.",
        (GOOLEY,)),
    Evidence(
        "melodic", "A melodic wake sound", LIMITED,
        "People who woke to melodic alarms reported less grogginess than those waking to harsh tones. This is "
        "self-report from a small study.",
        "The phone plays a soft pentatonic chime that grows with the alarm level, never a harsh beep.",
        (MCFARLANE,)),
    Evidence(
        "snooze", "Snoozing", MIXED,
        "One small study found snoozing prolonged grogginess. A larger 2023 lab study of habitual snoozers found "
        "30 minutes of snoozing cost about 6 minutes of sleep, avoided waking from deep sleep, and did not worsen "
        "grogginess.",
        "Sloop has no snooze because you asked never to fall back asleep, not because snoozing is proven harmful. "
        "Its gentle start and staged buzz do the useful part of a snooze: they surface you out of light sleep "
        "rather than deep sleep.",
        (OGAWA, SUNDELIN)),
    Evidence(
        "need", "How much sleep you need", STRONG,
        "Adults need 7 or more hours on a regular basis. Under unrestricted conditions, young adults' optimal sleep "
        "averaged about an hour longer than their habitual sleep, so your typical night underestimates your need.",
        "Sloop estimates your need from your longer recent nights (the 75th percentile), never below 7 hours. That "
        "estimator is Sloop's own heuristic, built on these findings.",
        (WATSON, KITAMURA)),
    Evidence(
        "latency", "Time to fall asleep", MODERATE,
        "Healthy adults typically take around 10 to 20 minutes to fall asleep.",
        "Bedtime plans add 15 minutes, and Sloop detects your actual sleep onset from your heart rate and stillness.",
        (OHAYON,)),
    Evidence(
        "hrv", "Clean heart-rate variability", STRONG,
        "RMSSD is the standard short-term marker of parasympathetic (vagal) activity, and it is distorted by "
        "missed or extra beats.",
        "Sloop drops impossible R-R intervals and any beat that differs by more than 20% from its neighbours before "
        "computing RMSSD.",
        (TASKFORCE,)),
    Evidence(
        "wake-check", "The wake check and stay-awake guard", DESIGN,
        "No study has tested whether a wake puzzle or check-ins keep people up. They are behavioural safeguards "
        "against switching an alarm off on autopilot.",
        "You tap four numbers in order to stop the alarm. Then Sloop checks in a few times and restarts the alarm if "
        "you miss a check-in or your strap sees you fall back asleep.",
        ()),
    Evidence(
        "smart-alarm", "What isn't proven yet", LIMITED,
        "No randomized trial has yet tested a wearable alarm that times itself to light sleep. The mechanism (avoid "
        "deep-sleep awakenings) is well supported. The product category is not yet proven.",
        "Sloop records every morning and asks how you feel, so you can see whether light-sleep wake-ups actually "
        "feel better for you.",
        (HILDITCH_19, CAMPANELLA)),
)


def registry() -> list[dict]:
    return [e.to_json() for e in EVIDENCE]


def by_id(eid: str) -> Evidence:
    for e in EVIDENCE:
        if e.id == eid:
            return e
    raise KeyError(eid)


def markdown() -> str:
    lines = [
        "# The science behind Sloop",
        "",
        "Every behaviour in Sloop is listed here with what the research actually shows and how strong that "
        "evidence is. Where the evidence is weak or mixed, this page says so. This file is generated from "
        "`sloop/science/evidence.py`, which also feeds the Science screen in the app.",
        "",
        "| Grade | Meaning |",
        "|---|---|",
        "| Strong | Consistent findings across controlled studies or authoritative reviews |",
        "| Moderate | Controlled studies support it, with smaller samples or some inconsistency |",
        "| Limited | Small, self-report or single studies |",
        "| Mixed | Studies disagree |",
        "| Design choice | No direct evidence; a product decision for your goal |",
        "",
        "Sloop is not a medical device. Sleep stages from a wrist strap are estimates.",
        "",
    ]
    for e in EVIDENCE:
        lines += [f"## {e.title}", "", f"**Evidence: {e.grade}**", "", e.finding, "",
                  f"**In Sloop:** {e.in_sloop}", ""]
        if e.refs:
            lines += [f"- [{r.cite}]({r.url})" for r in e.refs] + [""]
    return "\n".join(lines)


if __name__ == "__main__":  # pragma: no cover
    print(markdown(), end="")
