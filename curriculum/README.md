# Curriculum catalog

`catalog.json` connects the active creative app to its courses, modules, and lesson files.
The app ID comes from `data/contexts.json` (loaded by `UIGraph`), so Course mode only offers
curriculum for the software Dydact is currently configured to guide.

```text
curriculum/
  catalog.json
  <app-id>/
    <lesson paths listed by that app's modules>
```

Each app entry has a display `title` and a `courses` object. Each course has a display `title`
and an ordered `modules` list. A module has a unique `id`, display `title`, and a `lesson` path
relative to that app's folder. Lesson paths are checked to stay inside that app's curriculum
folder. If a lesson JSON includes an `app` field, it must match the active app ID.

Opening Course mode is always a quiet overview, never a lesson start. Courses can provide
`description`, `level`, `duration` (an estimate), `preparation`, and `preview: "color_study"`.
Modules can provide `duration` and `preparation`; their goals come from the lesson files.
Selection only updates the overview. The learner explicitly starts, resumes, or reviews a
lesson. All lessons remain selectable; prerequisites explain the recommended sequence.
Completion and resume positions are stored locally by app/course/module. Resume positions
include a revision of the step sequence, so a changed lesson does not jump to the wrong step.
Temporary switches to other apps preserve the current lesson step and action baseline.
Returning repeats that step from its first sentence, re-highlights its target, and collects
fresh shortcut/verification evidence. Pause on the lesson card or D menu does the same;
an explicit manual pause requires Resume even after switching away and returning.
Manually opening Course mode still shows the overview.
The overview's Reset progress control lets the learner reset the selected lesson or the
whole current course. It clears matching completion marks, resume positions, and session
caches while preserving other courses and Illustrator artwork. Resetting does not start playback.

Concept (`info`) steps use the centered typography stage. Use these for a short explanation
or an example before work begins. Action (`do`) and practice (`try`) steps stay in the side
card throughout narration and replay. The summary stays beside the artwork with Finish,
Next lesson, and Restart lesson controls. Do not place a new centered concept between
opening a popup and choosing something inside it.
The stage displays whole sentences from `say`, never fixed word-count chunks or pieces
split at colons/semicolons. Legacy `phrases` metadata cannot override these sentence
boundaries. Longer sentences wrap and shrink to fit beside the illustration without
truncation. Each complete sentence is a separately cached audio clip. The speech player
emits its sentence cue only on actual playback; the stage never estimates sentence changes
from word counts or total duration. The whole step completes only after its last clip ends.
Muting narration or a voice error shows
the full `say` text for manual reading instead. Optional `visual` values `color_study` and
`selection` add an illustrated example to concept screens.

Action steps can include `title`, `instruction` (the short card text), `success` (a visible
result to look for), and `help` (shown by the I'm stuck button). Narration and Replay always
read `say`; avoid duplicating a long spoken explanation in `instruction`.

Every shipped practice step has a structured `completion` rule. Practice steps
can also author a separate `demonstration`, such as
`{"kind":"rectangle_drag","surface":"active_artboard"}` or
`{"kind":"pan_drag","surface":"active_viewport"}`. Its animation never proves
completion. `all` and `any` combine supported app-specific conditions against the
same baseline. See [canvasing architecture](../docs/canvasing.md) for examples and
limits. A simple completion rule looks like:

```json
{"kind": "rectangle_created", "baseline_previous": true}
```

Rules cover `document_new`, `document_ready`, `rectangle_created`, `selected`, `moved`,
`undo`, `duplicated`, `fill_changed`, `composition`, `composition_changed`, `zoom_in`,
`zoom_out`, `pan`, `fit_artboard`, `saved`, and `shortcut`. `keys` uses lowercase chords
such as `ctrl+z`, `ctrl+0`, `esc`, or `v`. `require_keys: true` combines a shortcut with
the document result when a particular shortcut is part of the exercise. Menu-driven edits
can satisfy document rules without the shortcut. A `shortcut` rule alone is appropriate
for choosing a tool, not proving that an edit or save succeeded.

Color exercises require `require_popup_closed: true` as well as the changed fill.
The native UI inventory must confirm the picker/menu is no longer present; observing
Escape alone is insufficient. Escape or a click outside can dismiss the picker.
An unavailable UI probe cannot satisfy the rule. Preserve `baseline_previous` for
these steps so the reference snapshot predates opening Fill.

`baseline_previous: true` uses the snapshot from before the preceding tool step. This
allows a quick drawing/color edit immediately after the tool click to be recognized even
while its narration finishes. Relative rules require a baseline; they never infer success
from a drag or screen change alone. `undo` compares against the state before the last
accepted document mutation. Composition rules can require `min_rectangles`, `min_colors`,
and `separate: true`, and verify the shapes are on the active artboard. Saving requires
an existing `.ai` file and a clean document, not just Ctrl+S.

Document rules use read-only Illustrator DOM snapshots, not screenshot guesses. Two stable
samples after mouse release are required. Probes use the active view (not the first
window in the document's views collection), and avoid scripting during mouse gestures.
Composition checks seek the required set of tiles; extra accidental artwork does not
invalidate an otherwise correct set. Stale results, other-app shortcuts, and hidden
course states cannot advance the lesson. Failures retry automatically and optional Skip
is available through help. Detection currently supports Illustrator on Windows with
artwork UUIDs; documents over 200 paths are intentionally not accepted by these beginner checks.

The Basics course builds one color-study document across three lessons. Each lesson has a
specific outcome, guided actions, a learner checkpoint, and recovery instructions. Preserve
the open document between lessons. Returning from Query mode opens the overview; its
Resume action continues the saved step. Restart lesson starts its instructions again without editing artwork.

Illustrator behavior references: [duplicate objects](https://helpx.adobe.com/ie/illustrator/desktop/manage-objects/edit-objects/duplicate-objects.html),
[navigate and zoom](https://helpx.adobe.com/illustrator/desktop/get-started/learn-the-basics/navigate-and-zoom-artwork.html),
and [keyboard shortcuts](https://helpx.adobe.com/illustrator/desktop/get-started/preferences-and-settings/default-keyboard-shortcuts-for-illustrator.html).
Read-only detection references: [document state](https://ai-scripting.docsforadobe.dev/jsobjref/Document/),
[path geometry and fill](https://ai-scripting.docsforadobe.dev/jsobjref/PathItem/),
and [view state](https://ai-scripting.docsforadobe.dev/jsobjref/View/).

```json
{
  "type": "info",
  "visual": "color_study",
  "say": "You will make a small color study. Start with one colored rectangle."
}
```

To add another creative app, add its ID to `catalog.json` and provide matching app-specific
contexts in `data/contexts.json`; then add courses and modules that point to its lesson JSON
files. Adding a catalog entry alone does not switch Dydact's screen capture or icon references
to another app.
