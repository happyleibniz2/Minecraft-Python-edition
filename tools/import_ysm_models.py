"""Import the main player assets from the four CC0 examples in a local YSM JAR."""

import argparse
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

EXAMPLES = {'default':'default', 'alex':'misc/1_alex', 'steve':'misc/2_steve', 'default_boy':'misc/3_default_boy'}


def build(jar, dest):
    dest.mkdir(parents=True, exist_ok=True)
    with ZipFile(jar) as source:
        for key, directory in EXAMPLES.items():
            root = f'assets/yes_steve_model/builtin/{directory}/'
            data = json.loads(source.read(root+'ysm.json'))
            if data['metadata']['license']['type'] != 'CC 0':
                raise ValueError(f'Unexpected model license in {directory}')
            player = data['files']['player']
            names = {'ysm.json', player['model']['main'], player['animation']['main'], *player['texture']}
            with ZipFile(dest/(key+'.zip'), 'w') as archive:
                for name in sorted(names):
                    archive.writestr(ZipInfo(name),source.read(root+name),compress_type=ZIP_DEFLATED)
            print(f'{key}: {len(names)} files')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('jar',type=Path)
    parser.add_argument('--dest',type=Path,default=Path('mods/yes_steve_model/models'))
    args = parser.parse_args()
    build(args.jar,args.dest)
