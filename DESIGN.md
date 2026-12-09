# Design

signaldesk is a research desk that shows its working. Every page, in the browser and in the
terminal, should read like a desk note from a careful analyst: what the desk thinks, how sure it
is, where each statement comes from, and what it refused to trust.

## Principles

1. Evidence before decoration. Every number on a page is a real output of the pipeline. Sample
   data is labelled "synthetic example data" wherever it appears.
2. One accent colour, used for one thing: the cited passage and the desk's committed
   probability. Everything else is ink and graphite.
3. Verdicts are written in words, not colours alone. A rejected item says "rejected: rumour,
   no filing corroborates it". Status colours are not used; weight, rules and labels carry state.
4. Same input, same output. Runs are deterministic so a judge can repeat any result.

## Tokens

| Role | Value | Use |
|---|---|---|
| paper | `#F7F6F2` | page background |
| paper-2 | `#EEECE6` | table stripes, quoted passages |
| ink | `#1A1C20` | body text, headings |
| muted | `#5E636E` | secondary text, labels |
| rule | `#D6D3CB` | hairlines, table borders |
| accent | `#1E4E8C` | ledger blue: cited passage underline, committed probability, one rule per section |
| dark paper | `#131519` | dark-mode background |
| dark ink | `#E9E7E2` | dark-mode text |
| dark accent | `#8FB0E0` | accent on dark backgrounds |

## Type

Two families for Latin text.

- **Gabarito** (OFL): page titles, section headings, large probabilities.
- **Atkinson Hyperlegible** (OFL, drawn for low-vision readers): body text, tables, labels,
  commands. It suits a tool whose job is to explain risk to a first-time investor.

Hindi text uses the Devanagari glyphs of **Mukta** (OFL) as a script fallback only; Latin text in
the same paragraph stays in Atkinson Hyperlegible.

Not used: Inter, Roboto, Space Grotesk.

Scale (px): 13 / 15 / 17 / 21 / 28 / 40 / 56. Spacing scale (px): 4 / 8 / 12 / 16 / 24 / 40 / 64.
Line length for prose: 70 characters max.

## Layout

- A single reading column (max 1120 px) with a left rail for navigation: Desk, Debate,
  Forecasts, Portfolio, Manipulation log, Sources, Explain.
- Tables with hairline rules, numbers right-aligned in tabular figures. No card grids.
- Cited passages are shown as block quotes with a left accent rule and a monospace-free
  source line: document id, kind, date.
- The risk disclosure sits at the top of every view as a ruled strip, in plain words.

## Exclusions

No gradients, glows, shadows, emoji, stock imagery or vague taglines. Charts, if any, are
single-colour line or bar charts drawn in ink, with the accent on the one series being discussed.
