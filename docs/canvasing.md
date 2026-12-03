# Canvasing: implemented foundation and expansion plan

Dydact has two action domains. Tapping locates and explains interface controls or
shortcuts. Canvasing teaches work inside an active creative surface and checks its
result. A course can alternate between them; they share narration, progress,
pause/resume, recovery, and the session controller.

This change implements the canvas boundary and migrates the existing Illustrator
behavior through it. It does not claim complete Illustrator coverage or ship a
Blender integration.

## How the previous Illustrator implementation worked

1. An input watcher notices a click, key, or release. It does not record typed text.
2. After input settles, a bounded worker reads the running Illustrator document
   through COM/ExtendScript. It does not modify the document.
3. The snapshot contains path UUIDs, bounds, selection, fill, active artboard,
   document view, and native viewport information.
4. The course keeps the snapshot from before the action as its baseline. A check
   compares that baseline with later snapshots. Two identical successful samples
   are required, and the current narration must finish before progression.
5. Separately, the rectangle demonstration maps document/artboard coordinates to
   the verified visible viewport, avoids artwork and lesson controls, and draws
   a click-through ghost drag. It never moves the real pointer or proves success.

The old rectangle check recognizes a closed, axis-aligned, four-corner straight
path. It does not prove a square with equal sides. Pan checks compare view center,
zoom, and viewport size; they do not infer panning from a mouse drag alone.

The main architectural weakness was that Illustrator rule names, geometry and
demonstration selection were spread through the shared course runtime.

## The implemented separation

```mermaid
flowchart TD
    Course[Course: explain, tap, demonstrate, practice] --> Session[Shared session controller]
    Session --> Canvas[Canvas engine: validate, combine, verify]
    Canvas --> Adapter[Selected application adapter]
    Adapter --> Observer[Read-only application observer]
    Observer --> Evidence[Before and after evidence]
    Evidence --> Canvas
    Adapter --> Plan[Verified demonstration plan]
    Plan --> Renderer[Shared click-through vector renderer]
    Canvas --> Result[Waiting / Satisfied / Unavailable / Unsupported]
    Result --> Session
```

| Piece | Responsibility | Location |
|---|---|---|
| Contracts | Evidence, results, surface layout and demonstration plan | `dydact/canvas/contracts.py` |
| Canvas engine | App selection, capability checks, all/any conditions, stable verification | `dydact/canvas/engine.py` |
| Gesture builders | Reusable drag and orbit paths | `dydact/canvas/gestures.py` |
| Illustrator adapter | Supported outcomes, observer factory, geometry, advice and demonstrations | `dydact/apps/illustrator/canvas/adapter.py` |
| Illustrator rules | What document changes mean | `dydact/apps/illustrator/canvas/rules.py` |
| Illustrator geometry | Artboard/view mapping and safe placement | `dydact/apps/illustrator/canvas/geometry.py` |
| Renderer | Paint the plan; generate no application input | `dydact/overlay/drawing.py` |
| Course adapter | Connect Qt controls/services to the session | `dydact/course/runner.py` |

`course/checks.py`, `course/drawing.py` and `course/recovery.py` keep compatibility
imports for existing callers. Production course execution selects the adapter
from the configured app ID. The old Illustrator default remains for legacy
callers; it is not a fallback for unknown apps at runtime.

The existing bounded Illustrator observer and startup/save-dialog recognition
remain in `course/` during this migration. The adapter owns creation of that
observer. Physically packaging these services with an installable app extension,
and making all course visual types app-extensible, are follow-up work.

## Three independent canvas responsibilities

**Demonstrate:** produce a display plan in a verified surface. A rectangle drag,
Hand-tool pan, camera orbit, brush stroke or node connection can use small vector
paths. The application adapter decides where it belongs and whether its placement
is safe. The renderer only draws it.

**Observe:** acquire the application's actual state using the best available
read-only source. Illustrator supplies path and view data today. A 3D app could
supply scene objects and camera orientation; a node editor could supply nodes and
edges. The engine does not require these payloads to look like Illustrator paths.
Observers return JSON-compatible dictionaries and retain the runtime's bounded
execution, request generations and foreground/input guards.

**Judge:** evaluate an authored outcome against before/after evidence. Choosing a
tool or watching an animation is not evidence that canvas work succeeded.
Shortcut confirmation stays in the tapping path and can be immediate; canvas
outcomes keep the independent two-sample requirement.

## Author demonstrations separately from completion

The shipped navigation lesson now contains:

```json
{
  "type": "try",
  "instruction": "Drag on the canvas with the Hand tool.",
  "say": "Drag a little with Hand.",
  "demonstration": {
    "kind": "pan_drag",
    "surface": "active_viewport",
    "caption": "Drag with Hand"
  },
  "completion": {"kind": "pan", "baseline_previous": true}
}
```

The rectangle lesson explicitly requests `rectangle_drag` on `active_artboard`.
Older rectangle lessons retain their inferred demonstration during migration.
The session's demonstration lifecycle now works for any supported plan: real
input stops it, Replay asks for fresh placement, and pause/skip/recovery clears it.

Demonstrations use physical pixels relative to the captured monitor. The Qt
adapter converts both bounds and points to logical screen coordinates once.
Document/world coordinates belong to the application adapter. Unknown or
ambiguous mappings suppress the demonstration rather than guessing a position.
Current pan placement conservatively uses an unobstructed artboard area; a crowded
or offscreen artboard can suppress that demonstration without disabling the check.

## Combine outcomes instead of adding a rule for every exercise

For example, an exercise asking for a new editable path that is selected can use:

```json
{
  "all": [
    {"kind": "path_created"},
    {"kind": "path_selected"}
  ],
  "baseline_previous": true
}
```

`any` expresses acceptable alternative outcomes. Both operate on the same
evidence/baseline and undergo one stable verification decision. Validation checks
each app-specific leaf capability before a course starts. Depth and condition
counts are bounded. Matching app, rule, baseline and current state participate in
verification, so a candidate from another task/baseline cannot be reused.

Result meanings are explicit:

| Result | Meaning |
|---|---|
| Waiting | We observed enough, but the goal is not satisfied yet. |
| Satisfied | This sample satisfies the goal; confirmation is still required. |
| Unavailable | The observation is missing, incomplete or unsuitable. |
| Unsupported | This app cannot check the requested outcome. |

Unavailable/unsupported results cannot complete an exercise. The session exposes
recovery rather than silently treating unsupported work as an ordinary unfinished
action. Old replies after pause, retry or step changes are still rejected.

## Actual Illustrator coverage now

| Area | Implemented |
|---|---|
| Freeform paths | New `path_created`, `path_selected`, `path_moved`, `path_fill_changed` |
| Rectangle exercises | Existing creation, selection, translation, duplication, fill, Undo and composition checks |
| Navigation | Existing zoom, pan and fit-artboard checks |
| Document lifecycle | Existing new/ready/saved checks |
| Demonstrations | Rectangle drag and Hand-tool pan, both used by shipped lessons |
| Shared renderer | Rectangle and arbitrary vector paths; drag and orbit builders |

The four new path checks accept non-rectangle PathItems. `path_created` proves a
new path, not a specific ellipse/star/curve shape. `path_moved` checks translation
of observed bounds, not arbitrary deformation correctness. Legacy composition and
Undo exercises remain rectangle-oriented.

The observer is still bounded to 200 paths and requires artwork UUIDs. Text
content, placed images, group hierarchy, detailed curve editing, stroke/opacity
changes, effects and 3D geometry are not covered by these checks. No screenshot
or keypress fallback pretends to verify those outcomes.

Inspect real capabilities without launching an app:

```powershell
python tools/canvas_capabilities.py --app illustrator
python tools/canvas_capabilities.py --app blender
```

The second command explicitly reports unavailable. The tests use a **test-only
scene adapter** with camera quaternion evidence to prove that a different data
model and orbit demonstration work through the same engine/session. This is not
a production Blender observer.

## Extending this foundation

For another application, implement and register a `CanvasAdapter`: declare its
outcomes, surfaces and demonstrations; supply its observer, predicates, geometry,
and recovery advice. The shared verification and rendering code remain shared.
The app's course author chooses its teaching sequence. This architecture does not
force a Blender course to begin with Illustrator-style shape creation.

For wider Illustrator coverage, add richer observations and predicates by domain:

1. Path geometry: anchors/handles, open/closed paths, shape-specific conditions.
2. Appearance: stroke, opacity, gradients, patterns and effects.
3. Structure: groups, layers, clipping relationships and object order.
4. Typography: text content, ranges and formatting.

Each capability needs representative real documents and negative examples. Prefer
the application's semantic state when available; reserve visual inference for
properties its observer cannot expose, and report uncertainty explicitly.

This does not require a growing canvas icon library. Outcomes are small rules,
demonstrations are vector instructions, and live observations are transient.

## Validation and preview

```powershell
python -m unittest discover -s tests
python -m unittest discover -s tests -p test_canvas_architecture.py
python tools/preview_canvas.py
```

The preview paints the real shared widget: Illustrator rectangle, Illustrator pan,
and an orbit-renderer preview. Display-only demonstration changes preserve existing
lesson checkpoint revisions. No application artwork is edited by these tests or
the preview.
