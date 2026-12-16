"""Load the supported standard-glass rule from the bundled resource pack."""

from pathlib import Path


def pre_init(api):
    rule = Path(api.get_asset_path('glass/glass.properties')).read_text(encoding='utf-8')
    props = dict(line.split('=', 1) for line in rule.splitlines() if '=' in line and not line.startswith('#'))
    if props.get('method') != 'ctm' or props.get('connect') != 'block' or props.get('tiles') != '0-46':
        raise ValueError('Unsupported clear glass CTM rule')
    api.register_face_tiles(props['matchBlocks'], [f'glass/{i}.png' for i in range(47)])
