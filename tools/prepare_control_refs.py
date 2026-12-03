"""Render checked-in native Illustrator control SVGs into themed references.

Run with the project's Python: python tools/prepare_control_refs.py.
Unlike the older square tool renders, these preserve each control's native size.
"""
from pathlib import Path
import json
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication
from dydact.paths import DATA, REFS, THEME_BACKGROUNDS


def render(source, background, foreground):
    root = ET.fromstring(source)
    # Adobe substitutes the foreground of these classes at runtime.
    style = root.find('.//{http://www.w3.org/2000/svg}style')
    if style is None:
        style = ET.Element('{http://www.w3.org/2000/svg}style')
        root.insert(0, style)
    style.text = (style.text or '') + f'\n.fill, .fillPale {{ fill: {foreground}; }}'
    if 'opacity:' not in style.text:
        style.text += '\n.fill { opacity: 0.65; }'
    width, height = [float(v) for v in root.attrib['viewBox'].split()][2:]
    renderer = QSvgRenderer(ET.tostring(root))
    if not renderer.isValid():
        raise ValueError('Invalid control SVG')
    # Keep @2x coordinates, as for the existing 44x36 tool references, so
    # controls and tools share the matcher's scale calibration.
    width, height = round(width), round(height)
    image = QImage(width, height, QImage.Format_ARGB32)
    image.fill(QColor(background, background, background))
    painter = QPainter(image)
    renderer.render(painter, QRectF(0, 0, width, height))
    painter.end()
    return image


def main():
    app = QApplication.instance() or QApplication([])
    sources = DATA / 'control_sources'
    manifest = json.loads((sources / 'manifest.json').read_text(encoding='utf-8'))
    for name, entry in manifest['controls'].items():
        source = (sources / entry['file']).read_bytes()
        folder = REFS / name
        folder.mkdir(parents=True, exist_ok=True)
        captures = entry.get('captures', {})
        metadata = {'format': 'native', 'pixel_scales': {
            key: capture['pixel_scale'] for key, capture in captures.items()}}
        (folder / 'reference.json').write_text(json.dumps(metadata) + '\n', encoding='utf-8')
        for theme, backgrounds in THEME_BACKGROUNDS.items():
            for state, background in zip(('unselected', 'selected'), backgrounds):
                foreground = '#ffffff' if theme in ('dark', 'medium-dark') else '#000000'
                image = render(source, background, foreground)
                capture = captures.get(theme+'_'+state)
                if capture:
                    image = QImage(str(sources / capture['file']))
                    if image.isNull():
                        raise ValueError(f'Invalid native capture for {name}')
                destination = folder / theme / (state + '.png')
                destination.parent.mkdir(parents=True, exist_ok=True)
                if not image.save(str(destination)):
                    raise OSError(f'Could not save {destination}')
    print(f'Rendered {len(manifest["controls"])} controls in four themes and two states.')


if __name__ == '__main__':
    main()
