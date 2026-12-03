"""Plain-language recovery advice based on observed facts, never guessed success."""
from .rules import evaluate, popup_closed, rectangles, same_document


def probe_advice(error):
    text = str(error).casefold()
    if 'uuid' in text:
        return "Automatic shape checks are unavailable in this Illustrator version. Use Skip step to continue manually."
    if any(word in text for word in ('timeout', 'timed out', 'exceeded', 'busy', 'rejected', 'retrylater', '-2147418111', '-2147417846')):
        return "Illustrator is not responding to checks yet. Finish the current action, wait a moment, then choose Check again."
    if 'bring illustrator into view' in text:
        return "Open Illustrator and bring your practice document into view, then choose Check again."
    return "I can't read Illustrator right now. Bring your practice document into view and choose Check again. You can also use Skip step to continue manually."


def action_advice(rule, before, current, shortcuts=(), undo_target=None):
    """Describe a blocker only when the current observation supports it."""
    kind = rule.get('kind')
    if not current or not rule or kind == 'shortcut':
        return ''
    if current.get('truncated'):
        return "This document has too many paths to check. Switch to the small practice document, then choose Check again."
    ui = current.get('ui', {})
    if ui.get('known') and ui.get('modal_open'):
        if kind == 'saved':
            return "Finish the save dialog in Illustrator, then choose Check again."
        if kind == 'document_new':
            return "Finish creating the document in Illustrator, then choose Check again."
        return "A dialog is blocking the workspace. Finish or cancel it in Illustrator, then choose Check again."
    if 'document' not in current:
        return ''  # A dialog-only observation did not read the document.
    if not current.get('document'):
        if kind == 'document_new':
            return "Create the new document in Illustrator, then choose Check again."
        return "No document is open. Open your practice document in Illustrator, then choose Check again."
    if before and before.get('document') and not same_document(before, current) and kind != 'document_new':
        return "This is a different document from the start of the step. Switch back to your practice document, then choose Check again."
    if rule.get('require_popup_closed') and not popup_closed(before, current):
        if not ui.get('known') or not (before or {}).get('ui', {}).get('known'):
            return "I can't confirm that the color controls are closed. Bring Illustrator into view and choose Check again."
        return "Close the open menu or color picker by clicking outside it, then choose Check again."
    if evaluate(rule, before, current, shortcuts, undo_target):
        return ''
    path_rule = isinstance(kind,str) and kind.startswith('path_')
    shapes = {p['id']: p for p in current.get('paths', [])} if path_rule else rectangles(current)
    if kind in ('selected', 'fill_changed', 'moved', 'duplicated', 'path_selected', 'path_moved', 'path_fill_changed'):
        if not shapes:
            if path_rule:
                return 'There is no editable path in this document. Draw your practice path, then choose Check again.'
            return "There is no rectangle to use in this document. Draw your practice rectangle, then choose Check again."
        if not any(item.get('selected') for item in shapes.values()):
            if path_rule:
                return 'Select your path first: press V, then click it. Choose Check again when it is selected.'
            return "Select your rectangle first: press V, then click it. Choose Check again when it is selected."
    if kind == 'saved':
        if not current.get('file_exists') or not current.get('path', '').lower().endswith('.ai'):
            return "Save your practice document as an Adobe Illustrator (.ai) file, then choose Check again."
        if current.get('saved') is not True:
            return "Your latest changes have not been saved. Press Ctrl+S, finish any save dialog, then choose Check again."
    return ''
