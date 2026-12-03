# Dydact

Software that teaches Adobe Illustrator from 0 to hero by guiding the learner **on their own screen**.
Query mode finds controls on screen. Course mode guides a three-lesson color-study project:
make a colored tile, arrange copies, then navigate and save the document.

## Run
```
pip install -r requirements.txt
python main.py
```
Windows only (UI Automation, SetWindowPos, display affinity).

The first Course entry opens a tutor picker: Nova (star explorer), Milo (fox),
Pip (sprout), and Atlas (robot). Clicking a card selects it and plays a short voice
sample; **Learn with…** confirms the choice and opens the library without starting
a lesson. The simple 2D avatars are painted in Qt, with gentle movement and blinking.
Bundled MP3 previews in `assets/audio/tutors/` play without a synthesis/network wait.
The chosen tutor is saved in `data/tutor.json`, separately from course progress.
Use **Tutor: name** in the library to choose again. Closing the picker stops previews
and does not save an unconfirmed selection. Smaller screens use a scrollable two-column grid.

Course mode reads each lesson step and its summary aloud using the chosen tutor's
neural voice, through `edge-tts`. The first reading needs internet and sends the lesson text to
Microsoft's speech service; generated MP3s are cached in `data/speech/` for later playback.
Voice identity is part of both the disk cache and in-memory request keys; changing
tutors invalidates playback replies from the previous voice. Lesson wording and
speech rate stay unchanged. Rebuild the previews after editing tutor definitions
with `python tools/prepare_tutor_samples.py`; render the real picker without audio
with `python tools/preview_tutors.py`.

Later Course entries show a quiet course library: the project, estimated time, lesson
outcomes, prerequisites, and completion progress. Select a lesson, then choose **Start**,
**Resume**, or **Review**; browsing never starts narration or detection. **Course overview**
on the lesson card or D menu pauses the lesson and returns to the library.
**Reset progress** offers **Reset lesson** or **Reset course**, with Cancel. It clears
the chosen completion marks and saved checkpoints; Illustrator files are untouched.
Temporary synthesis failures are retried with the same voice. The next three steps,
including their detected-state narration variants, are prepared ahead of time.
Prefetch uses a separate pool; queued clips are promoted when needed for playback,
and completed disk-cache hits bypass the executor. If narration remains unavailable, use Replay to retry or continue with text;
Dydact never substitutes a different voice.
Use **Replay** to hear the current prompt again or **Mute** to turn narration off.
Introductory steps advance after narration, without a Next button. When muted or voice
is unavailable, Next remains available for reading at your own pace. Practice steps keep
automatic completion checks; tool steps advance when clicked or selected by their shortcut. Next/Back interrupt the old prompt;
automatic tool-step progression waits for narration.
Concept (`info`) steps keep their centered visual explanations. Action steps use one
short cue beside the highlighted control, placed at the nearest clear canvas edge
when a panel is crowded. Practice narration keeps the workspace clear throughout
context resolution, audio preparation, playback, and buffering. Its brief
canvas-corner instruction appears after narration finishes, or immediately when
muted or narration fails. Targeted control labels remain visible consistently.
Cues avoid known artwork. The bottom-right dock stays folded to D during these actions;
step details, help, replay, pause, Back and Skip remain in its menu.
Concept narration is cached and played as complete-sentence clips. The displayed sentence
changes when its own clip actually starts playing, after the previous clip finishes;
word counts and estimated time fractions never advance the text. Playback progress only
draws the progress line. Buffering holds the previous sentence until the next clip plays.
Completion saves progress and offers **Next lesson** when another module exists, or **Finish**
to fold the course away. **Restart lesson** is a separate action.
Opening **Step details and help** restores the full instruction, expected result,
and **I'm stuck** help. A detected failure or manual pause also restores the card.
Help now includes advice based on the current observation: select the rectangle,
return to the practice document, finish an open dialog, close a color popup, or
save the latest changes. Unknown connection failures say that Illustrator cannot
be read rather than guessing what went wrong. Connection failures open help
automatically; raw error messages stay in the local logs.
**Check again** retries the current action without restarting narration or replacing
its original document baseline. Old observation replies cannot complete the retry;
document checks still require two fresh stable samples. Tool steps re-find their
target. **Skip step** remains available in practice help. Retry is disabled while
paused, and advice is cleared when the lesson moves to another step.
The cue is click-through and never takes keyboard focus. Preview its actual widgets
with `python tools/preview_course_layout.py`.
Replay reads the full narration. Course mode always reopens the library; Resume continues
from the saved step, including after restarting Dydact. Keep the practice document available
in Illustrator. A changed lesson sequence starts fresh rather than resuming at an unrelated step.
Practice steps detect drawing, selection, translation, duplication, fill changes, Undo,
zoom, pan, fitting the artboard, and a saved editable file. They advance after the result
is stable and narration finishes. Keyboard shortcuts are matched only in Illustrator;
tool letters typed into native text inputs are ignored. No typed-text history is kept.
The document probe reads a running Illustrator through Windows COM/ExtendScript;
it does not change artwork or selection. It runs in a child process with a three-second
timeout so a busy application cannot block the course. Unsupported/unresponsive detection
shows a retrying status; **I'm stuck** exposes an optional **Skip step** escape hatch.
The snapshot is bounded to 200 paths and requires artwork UUIDs (modern Illustrator).
For connection diagnostics with Illustrator open, run `python tools/probe_course.py`.
`python tools/watch_course.py` checks a real Hand-tool pan without running a lesson.
The observer takes its baseline on step entry and reads again after input settles;
it avoids scripting calls during a held mouse gesture or continuous idle polling.
It reuses one worker, COM binding, and OCR engine instead of launching Python for
each read. The concept opening warms OCR in the background. Settled input now
schedules a read directly after the existing 120 ms safety gate, instead of
waiting for the next 100 ms polling tick. A successful sample schedules its own
independent confirmation after 45 ms. New input cancels it; held mouse gestures,
foreground checks, and two-sample completion requirements still apply. Idle
fallback polling and pending-result backoff remain in place.
Modal OCR is cropped to the active dialog. A watchdog kills a stalled worker and
reconnects on the next request; shutdown never waits on a blocked Illustrator call.
Observation and audio-start latency are logged without document contents. For a
read-only timing comparison with Illustrator idle and visible, run:

```powershell
python tools/benchmark_course_latency.py --compare-one-shot --samples 5
python tools/benchmark_course_latency.py --screen-context --samples 5
python tools/benchmark_course_latency.py --accessibility --target file --compare-one-shot --samples 3
python tools/benchmark_course_latency.py --scheduler --samples 3
```

The accessibility comparison uses fresh target lookups, not cached coordinates.
With Illustrator visible on this workstation, the File-menu control lookup took
1,868 ms median with a disposable process versus 92 ms with a warm reusable worker
(three samples per mode; all found the live control). Import/COM startup is paid
once in the background. These timings measure control lookup, not total lesson
step latency. The scheduler comparison uses a
simulated 20 ms read: polling-only confirmation took 336 ms versus 214 ms with
input-driven scheduling. Narration and completion checks remain intact.

When the configured app is minimized, closed, or another app comes to the foreground,
Dydact pauses and hides its lesson controls, highlights, and cursor companion.
Returning to the supported app automatically
restores the current lesson and repeats its current step from the beginning, including
narration and guidance. Clicking Dydact's own controls or the supported app's dialogs
does not pause it. Query guidance is replanned to the same target after a return.
Lesson controls accept clicks without taking keyboard focus from Illustrator.
Starting or resuming through Dydact returns its keyboard focus to the visible app,
so shortcuts such as Ctrl+N work immediately. Query and Settings keep normal input.
Manual Course selection still opens the library; manual folding still ends playback.

Temporary development control: a dashed purple **DEV · Next sentence / Next step**
button sits at the bottom left during an active lesson. It skips the current
narration sentence when another sentence remains, otherwise advances the course
step immediately, bypassing detection. It hides while the lesson is paused or
stopped and preserves Illustrator's keyboard focus. Remove the
`DevelopmentSkipButton` wiring in `main.py` to retire this control.

The first document step reads the visible Illustrator screen before choosing its
instructions. On the Welcome screen it explains the preset tiles and highlights
the detected Common 1366 × 768 px preset. In the workspace it asks for Ctrl+N.
The New Document dialog gets its own Web-category and preset guidance. Narration
and the course card use the same selected variant, with no version notes or lists
of alternate routes. Recognition runs in the bounded observer process after input
settles, not on the Qt thread or continuously while idle. Dialog-only observations
avoid Illustrator scripting and cannot count as document creation. Pause/resume
rechecks the screen; the session rejects results from an earlier step.

Course guidance describes the observed state and gives the next relevant action.
Normal narration and instructions do not ask learners to resolve hypothetical
"if this is already open" branches. Properties routing finishes detection before
narration: an open panel skips directly to Fill, whose wording acknowledges the
open panel. Selection, lesson prerequisites, saving, and picker closure select
authored variants from read-only observations through the session controller.
Save dialogs get instructions only after their visible controls are recognized.
Conditional recovery advice belongs in help when a condition cannot be resolved
reliably from observations. Tests check all shipped normal narration and
instructions for conditional branches, plus state-specific behavior and stale replies.

Use **Pause** on the lesson card, or **Pause lesson** in the D menu during a concept.
**Resume** repeats the paused step. A manual pause remains paused across app switches;
returning to Illustrator resumes automatically only when the pause was caused by the app.
After restarting Dydact, the library's Resume action uses the saved lesson step. If Illustrator has not been
opened yet when Dydact starts, the library remains available for browsing.
This uses native main-window state and foreground process identity, not screenshot
occlusion; a [visible Windows window can still be covered](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-iswindowvisible).

```powershell
python tools/preview_narration.py                 # hear the opening
python tools/preview_narration.py --prepare-all   # cache the whole first lesson
python -m unittest discover -s tests
```

## Map: where does what live?
| Folder / file | What it is | Add here when you want to... |
|---|---|---|
| `main.py` | Builds the Qt app, wires the pieces | rarely - only new top-level windows |
| `data/contexts.json` | Everything Dydact *knows* about Illustrator's UI (tool groups, panels, menus) | add a tool / panel / panel button |
| `data/refs/<icon>/<theme>/{unselected,selected}.png` | Eight SVG renders per icon, used for themed matching | use the exact icon ID from `contexts.json` for the folder name |
| `tools/menu_tree.txt` | Menu hierarchy, human-editable | add / fix a menu command, then run `build_contexts.py` |
| `tools/crawl_menus.py` | Reads the live menus or Properties panel in Illustrator | refresh the menu tree or panel inventory |
| `tools/build_contexts.py` | Imports menu trees and Properties snapshots into `contexts.json` | after editing or crawling the UI |
| `dydact/vision/` | Seeing the screen: `capture`, `find_icon` (icons), `ocr` (menu-bar text), `coords` | better matching, new monitors, DPI |
| `dydact/uigraph/graph.py` | UI graph + BFS: "what must I do to reach X?" | new kinds of "reveal" (dialog tabs, context menus) |
| `dydact/guide/guide.py` | `Guide`: runs one query, step by step, using vision + overlay | step behaviour, retry logic |
| `dydact/guide/menu_nav.py` | Highlights items inside open dropdowns via UI Automation | menu bugs |
| `dydact/guide/clicks.py` | Detects the learner's click / hold | drag / key detection |
| `dydact/overlay/overlay.py` | Transparent click-through drawing layer | **guidance animations** (ghost cursor, ripple, drag path) -> add `animations.py` |
| `dydact/ui/frontend.py` | D button, menu, Query / Settings / Course pages | build `course_page.py`, plug it in |
| `dydact/course/` | shared lesson model, runner, checks, and progress | edit reusable course behavior |
| `curriculum/<app>/<course>/<segment>/` | lesson YAML and local media; see `curriculum/README.md` | add a lesson to its app/course/segment |
| `assets/animations/` | reusable concept explainers (Lottie / video) | share media across lessons |

## Session architecture

### Canvasing

Canvas observation, demonstrations and outcome checks now have an explicit app
adapter boundary. The shared engine supports typed results, capability validation,
composable `all`/`any` conditions, and stable verification. Illustrator rules,
placement and recovery live in `dydact/apps/illustrator/canvas/`. Rectangle and
Hand-tool pan demonstrations use the same display-only vector renderer; the
shipped lessons author their demonstrations separately from completion checks.
Four additional checks support general paths rather than rectangles only.

See [the implemented architecture, current limits and expansion plan](docs/canvasing.md).
Run `python tools/canvas_capabilities.py --app illustrator` for actual capabilities,
or `python tools/preview_canvas.py` to render the demonstration widget without
controlling Illustrator. Blender is not implemented; a test-only scene adapter
checks that a different state model can use the same engine.

### Session execution

The overlay is a small, click-through cursor companion rather than a screen-sized
repainting layer. A 7-logical-pixel purple dot follows beside the system cursor,
while Illustrator is active, including while a lesson is paused. On guidance it travels
to the target and unfolds into a softly glowing rounded outline; clearing guidance
morphs the same surface back to the cursor. It never moves the real pointer or
accepts input/focus. Cursor placement follows the current monitor; highlight bounds
still convert from the configured capture monitor's physical pixels using its DPI.

Cursor tracking uses an 8 ms precise timer, a fixed 40x40 cached sprite, and a
short time-based position filter. Ordinary movement moves the existing surface
without resizing or repainting it. Edge-offset hysteresis prevents the dot from
flipping left/right while the pointer is near a screen boundary.

Highlights use a light purple contour with stronger rounded corner brackets.
The brackets alternate between bright and quieter purple on a two-second cycle;
there is no black backing outline or black off phase. A very light fill preserves
the control underneath. Labels sit outside the target and
show its name without confidence scores. Native menu selection is retained, with
the same purple companion cue for menu/flyout rows. Capture exclusion is applied
to the companion; older Windows systems use the existing brief hide-and-wait
capture fallback. Closing Dydact stops the tracking and animation timers.

Motion is clock-driven and testable in `dydact/overlay/motion.py`. Render its actual
painted states against a sample workspace with:

```powershell
python tools/preview_overlay.py data/shots/overlay-preview.png
```

During `rectangle_created` practice steps, a click-through ghost drag demonstrates
the gesture on the visible active artboard. The read-only probe measures the
verified OWL.Document/Drover viewport in physical pixels and identifies the active
document viewport from focus (or the only visible viewport). The placement planner
maps Illustrator's active view/artboard coordinates into that viewport, accounting
for pan, zoom, monitor origin and DPI. It avoids existing artwork and the lesson
card. Unknown/ambiguous geometry or an obstructing dialog suppresses the demo.

Fresh document-geometry events drive the demonstration separately from completion
evidence. A real mouse press stops the ghost drag immediately, Replay requests
fresh placement (also when muted), and pause/skip/completion/overview clear it.
Resuming the same step starts fresh observation and a new demo. No pointer input
or document edits are generated by the demonstration.

`dydact/course/session.py` owns course execution without importing Qt or using
clocks, threads, files, audio, or Illustrator. `SessionController.dispatch(event)`
stores the result of the pure function `transition(state, event) -> (state, commands)`.
The frozen `SessionState` contains the lesson cursor, phase, narration/action gates,
verification candidate, and monotonically increasing request IDs.

Normal phases are `Narrating`, `AwaitingAction`, `Verifying`, `StepComplete`, and
`LessonComplete`, with `Idle`, `Paused`, `Replanning`, and `Recovering` for lifecycle
and failure handling. A learner can finish an action while narration is playing;
that evidence is retained, and advancement requires both gates plus the completion
delay. Concepts advance only after successful narration, or manually when muted or
unavailable. No timer polls the player's `busy` flag.

`CourseRunner` is the Qt adapter. It translates controls and service signals into
events, commits state, and executes commands such as render, play, highlight,
observe, checkpoint, pause/resume, and schedule an advance. Synchronous replies
wait until the current command batch finishes. Catalog browsing and progress-file
IO remain in this adapter.

Speech replies carry a narration request ID. Guidance and document replies carry
the step generation. Advance timers carry both their own request ID and the step
generation. The reducer rejects obsolete replies centrally, including old replies
for an identical target. Replay invalidates audio/timers while retaining action
evidence. Manual pause and app switching invalidate all asynchronous requests.
Resume starts the same step with fresh narration, guidance, shortcut evidence and
verification samples, retaining the original document baseline for checking work
already performed. Independent manual/app pause reasons prevent an app return from
overriding an explicit manual pause. Stop/restart invalidates outstanding session work.

In a course, `ActivityMonitor` supplies settled, foreground-checked snapshots and
shortcut evidence; the session evaluates rules and owns the two-sample stability
decision. Input, probe errors, and oversized documents invalidate that candidate.
The observer retains probe scheduling, baseline/Undo history, and OS input guards.
Its standalone diagnostic mode uses the same pure `verify_sample` function.
Worker-local cancellation IDs still protect service resources and sentence loading;
they cannot authorize a lesson transition.

Properties opening is idempotent: a visible expanded accessibility pane or OCR
header with visible settings satisfies the request without highlighting its toggle.
Properties and Fill first read the last known panel region and visible right-side
panel strip with OCR. Properties requires section/field evidence to distinguish an
open panel from its tab. Fill requires panel context and an actual square swatch;
low-threshold color-channel edges handle dark borders and equal-luminance colors.
Color-distance components also locate the white/red no-fill swatch when its slash
splits the edge contour. A one-glyph OCR error in a long Properties header is
accepted only alongside panel context; Appearance plus Stroke or Opacity corroborate
Fill. The captured light-panel/no-fill case is a regression fixture.
Exact unchanged crops reuse OCR results across Properties-to-Fill transitions.
Changed pixels or geometry invalidate immediately; eight crops are retained.
The Fill fallback checks all matching accessible panes with a 1.2-second timeout,
skipping hidden/stale duplicates and without a second layout probe. Disabled,
covered, ambiguous or label-only targets are rejected. A missing Fill control gets
one fresh capture after a 200 ms settle delay; changing steps cancels that retry.
Color steps use `require_popup_closed`: the read-only probe inventories native popup
windows, menus, dialogs and custom Drover child surfaces. A changed fill or an Escape
keypress alone cannot satisfy this rule. Unknown UI state holds the step for retry;
clicking outside the picker is also accepted once dismissal is observed.

Course pacing keeps the neural voice and rate, concept explanations, demonstrations,
and purple companion unchanged. Repeated checkpoint narration is shortened and the
post-completion acknowledgement lasts 80 ms for actions; concepts advance without
an extra pause after their audio ends. Active explanations still finish before
automatic progression. Voice speed and lesson content are unchanged by the latency work.

Saved checkpoints remain step/revision based. Restarting Dydact re-enters the saved
step with new requests; it does not restore in-flight workers or audio offsets.
To test the domain alone, without Qt or Illustrator:

```powershell
python -m unittest discover -s tests -p test_session.py -v
```

## Getting the full menu list without screenshots
```
python tools/crawl_menus.py                                   # Illustrator open and in front
python tools/build_contexts.py tools/menu_tree.crawled.txt
python -m dydact.uigraph.graph --check
```
`crawl_menus.py` reads the native popup hierarchy on English Illustrator for Windows,
including installed workspaces, toolbars, and libraries. It omits open and recent
document names and the installed and recent font lists.
After a live build, `menus.unverified_items` lists entries retained from earlier builds.
`--prune` removes commands the crawl did not see. Do NOT use it after a partial crawl (`--only`).
Descriptions and needs_selection flags you wrote are kept.
If the crawler finds no menu bar, try `python tools/crawl_menus.py --probe`. For Illustrator's
English shortcut export, choose **Edit > Keyboard Shortcuts > Export Text** and import it with
the existing tree:

```powershell
python tools/build_contexts.py tools/menu_tree.txt --shortcut-export tools/illustrator-shortcuts.crawled.txt
```

The export is flat. The builder updates shortcuts by top-level menu and unambiguous command
label, using the tree for submenu paths. Existing commands outside the export remain available.

## Capturing the Properties panel

In Query mode, `properties` finds the docked tab through Windows UI Automation.
If Dydact cannot locate the tab, it guides you through **Window > Properties**.

Open an Illustrator document and choose **Window > Properties**. Deselect the artwork for the first capture.

```powershell
python tools/crawl_menus.py --properties --context no_selection
python tools/build_contexts.py --properties tools/properties.crawled.json
```

Select artwork or change tools and repeat with a different `--context` name, such as `shape_selected`.
The default capture file is overwritten on each crawl. Use `--out` to keep separate snapshots.
The raw capture file contains the accessibility tree. The builder matches its controls against
`panels.properties.elements` and stores the matching query IDs in `panels.properties.contexts`.
Importing the same state replaces its list. In Query mode, enter a control ID such as `fill`,
`font_size`, or `document_units`. Dydact uses the control's live accessibility bounds within
Properties, so these targets don't require reference images.

## Menu label that flips with state
`"Hide Edges|Show Edges"` in the tree = either wording matches (Illustrator renames these commands).

## Still unverified / to do
- `menu_tree.txt` is the manually maintained fallback. Use the live crawl to refresh the installed menu catalog.
- All 20 tool-group entries were checked against Illustrator 2026's visible Advanced
  two-column toolbar on 2026-12-02. Objects on Path is standalone. Custom toolbars
  and other Illustrator versions can regroup tools; these are not blanket verified.
- Panel buttons (Pathfinder, Stroke, Align, Swatches, Color, Gradient...) are not in contexts.json yet:
  each needs refs/ crops, then an entry under `panels`.
- Live detection depends on Illustrator's scripting connection. Run `tools/probe_course.py`
  to check connectivity on your installed version before diagnosing a course step.

### Control reference coverage

Every catalogued icon now has a detection method. The former 30 missing entries
are covered by 13 native image references, 13 accessibility targets, and four
dynamic toolbar controls. Layers, Libraries and Comments use their live tab names
and Window-menu routes. Layers buttons and row controls are scoped to
`AdobeLayerPalette`; disabled controls are not accepted. The previously ambiguous
Save control is **Save Selection** in Layers (`save_selection`), separate from
File > Save. Transform More Options is in Properties (`horizontal_more`).
An icon-only collapsed Properties dock is recognized from its sliders icon plus
two neighboring dock icons. The guide highlights that opener directly; it does
not call it an already-expanded panel or fall back to Window > Properties when
the icon dock is recognized. The learner's supplied screenshot is a regression
fixture, including moved/scaled, hidden, and missing-sibling checks.

Native SVG sources and local icon-only captures live in `data/control_sources/`.
Rebuild their four-theme, two-state references with:

```powershell
python tools/prepare_control_refs.py
python -m dydact.uigraph.graph --check
python -m unittest discover -s tests -p test_control_support.py
```

`reference.json` marks native dimensions, avoiding the old assumption that every
square image is a padded 44x36 tool render. Captured references record their
pixel scale so they share the tool matcher's scale calibration. An independent
native 125% screen fixture checks the observed medium-light theme. Other themes
have native SVG renders; their live accuracy has not been checked in this pass.

The changing Fill/Stroke swatches, Color mode and None mode use the independently
matched Default Fill and Stroke and Swap Fill and Stroke controls. Their relative
geometry must agree, and the whole resulting target must be visible and outside
excluded canvas areas. No color value, fixed screen position or previous hit can
authorize a highlight. This geometry is verified for the two-column toolbar;
single-column/custom arrangements return no result rather than guessed bounds.


### Canvas-aware search

The Guide searches the visible configured application, not a left-hand strip.
`data/layouts/<app>.json` configures executable names, accessibility selectors,
canvas inset, refresh interval, and optional manual canvas rectangles. The app
name comes from `data/contexts.json`. Menu routing and icon reference preparation
still have Illustrator-specific assumptions; a layout profile alone is not a
complete Blender integration.

The Illustrator profile recognizes accessible Document controls or the verified
`OWL.Document` / inner `DroverLord - Window Class` viewport relationship. The
viewport must share its container origin, be smaller on both axes, and occupy at
least half its area; this avoids selecting document status controls. Bounds come
from the live windows, not fixed screen coordinates. A 12-pixel inset preserves
canvas-edge controls. Native toolbars and status inputs remain searchable.
These rules were checked against the supplied Illustrator window inventory;
other versions/workspaces may expose different controls. Blender intentionally has no guessed canvas selectors;
it searches its whole visible window until a verified profile is supplied.

Search uses rectangular crops outside excluded regions, retaining a visibility
mask to reject covered pixels. A template may extend across a crop edge but its
center must be searchable. Last-location checks use that same mask. Open flyouts
bypass canvas exclusions and search beside their opener. Theme/scale reuse remains.
Highly fragmented layouts fall back to one bounding crop with an exact mask.

Accessibility targets only the configured app's native windows, then runs UIA in a
reusable process with a two-second runtime timeout, refreshed
at most every three seconds (immediately when visible window bounds change).
Layout changes within those bounds may take up to that interval to be recognized.
The worker warms its imports in the background and reacquires native windows and
controls for every request. A timeout kills the worker; the next lookup starts a
fresh one. Shutdown does not wait on an unresponsive accessibility provider.
Failed probes discard stale exclusions and search the full visible app. This
version does not infer canvas from screenshot colors. Embedded horizontal
toolbars inside a known canvas are conservatively preserved using neutral chrome
components, bar geometry, and distributed content edges. This visual heuristic
can add extra search area for artwork resembling a toolbar; unusual palettes or
layouts may need profile adjustment. It runs on each captured frame so a moved
contextual toolbar does not wait for the accessibility cache. Detection and expanded search have overhead; speed is not yet benchmarked
on a real workspace.

### Icon search performance

The live Guide now learns scale from the requested target instead of first
searching unrelated calibration icons. Search tries the previous location, then
a wider neighborhood, then the layout's searchable regions. Large-region searches
propose candidates at half resolution and refine them with the original masked,
theme-aware full-resolution scoring and look-alike checks. Exact fallback remains
available when coarse proposals fail, including thin or crowded glyphs.

A bounded 64-entry result cache reuses hits and misses only when the relevant
pixels, visibility mask, layout geometry, theme, scale and search options agree.
Positive entries hash the target neighborhood (including the verification halo),
so unrelated artwork edits do not invalidate an unchanged toolbar. Negative entries
hash the whole searchable scope plus its template halo. Returned boxes are copied.
Changing/covering a control, moving a panel, switching scope or changing scale
invalidates the relevant cache entry. Template/scale workers are bounded to four;
superseded Guide requests cancel between search stages, crops and verification batches.

Use the reproducible benchmark to compare the optimized matcher with exhaustive
scoring without the result cache or coarse proposals:

```powershell
python tools/benchmark_icons.py --repeats 3
python tools/benchmark_icons.py --exact --repeats 3
```

It embeds real icon templates into synthetic 1280x800 frames with known positions
at 75%, 100% and 125% scale. It checks target locations and absence while measuring
first lookup with a known scale, unknown-scale lookup, repeated hits/misses, and
layout strips. These are matcher microbenchmarks, not live-workspace accuracy or
end-to-end capture/UIA latency measurements. First-time misses still require the
exhaustive fallback; repeated unchanged misses can reuse the negative cache.

Example medians on this workstation (three repetitions, synthetic frames):

| Scenario | Exhaustive mode | Optimized mode |
|---|---:|---:|
| First target lookup, known 100% scale | 74.9 ms | 15.7 ms |
| First target lookup, unknown 75% scale | 1325.1 ms | 249.4 ms |
| Repeated hit, 100% scale | 2.16 ms | 0.09 ms |
| Repeated miss, 100% scale | 401.7 ms | 1.45 ms |

### Layout diagnostics

With Illustrator visible, run:

```powershell
.venv\Scripts\python.exe -m dydact.vision.layout_preview --app illustrator
```

The diagnostic preview allows 15 seconds (`--timeout` overrides this); the app
keeps its short runtime timeout. Timeout errors are shown explicitly.

This saves `data/shots/layout_preview.png`, its `.json` region report, and
`.nodes.json` accessibility inventory. Red is excluded (including other apps),
green outlines preserved UI. The status explicitly says when no canvas was found.
For offline review, pass `--shot screenshot.png --nodes layout_preview.nodes.json`;
these must use the same monitor coordinates. Offline previews assume every pixel
belongs to the app, since the live visibility mask is unavailable.

Selectors are AND combinations of full-match, case-insensitive regexes on
`control_type`, `name`, `class_name`, and `automation_id`; separate selectors are
OR alternatives. Do not add broad Pane selectors without checking the preview.
`manual_canvas_regions` accepts normalized `[x,y,width,height]` boxes relative to
visible app bounds; these are explicit workspace configuration, not detection.
Multiple canvas regions are supported. Controls in `preserve_selectors` and
floating app windows override exclusions.

Run checks with `.venv\Scripts\python.exe -m unittest discover -s tests -v`.
