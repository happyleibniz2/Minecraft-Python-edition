"""Verify an existing decompilation inventory against its actual JARs, without Java."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile


def verify(root, output):
    def load(path):
        return json.loads(path.read_text(encoding='utf-8'))

    rows = {r['archive']: r for r in load(output/'index.json')}
    seen = set()
    classes = sources = 0

    def walk(data, tag, dest):
        nonlocal classes, sources
        row = rows[tag]
        if sha256(data).hexdigest() != row['sha256']:
            raise ValueError(f'Archive changed: {tag}')
        seen.add(tag)
        if 'identical_to' in row:
            if load(output/row['identical_to']/'coverage.json')['sha256'] != row['sha256']:
                raise ValueError(f'Wrong duplicate reference: {tag}')
            return
        with ZipFile(BytesIO(data)) as archive:
            entries = {name for name in archive.namelist() if name.endswith('.class')}
            mapping = load(dest/'classes.json')
            files = {f.relative_to(dest/'src').as_posix() for f in (dest/'src').rglob('*.java') if f.stat().st_size}
            if (entries != set(mapping) or not set(mapping.values()) <= files or
                    len(entries) != row['classes_mapped'] or len(files) != row['source_files'] or
                    row['batch_errors'] or row['unmapped']):
                raise ValueError(f'Class/source coverage mismatch: {tag}')
            classes += len(entries)
            sources += len(files)
            for name in archive.namelist():
                if name.lower().endswith('.jar'):
                    walk(archive.read(name), tag+'!/'+name, dest/'libraries'/Path(name).stem)

    jars = sorted(root.glob('*.jar'))
    for jar in jars: walk(jar.read_bytes(),jar.name,output/jar.stem)
    if not jars or seen != set(rows): raise ValueError('Input JARs and index differ')
    print(f'{len(jars)} top-level JARs; {len(seen)} archive hashes verified; '
          f'{classes} class entries mapped; {sources} primary Java files. Method equivalence is not tested.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path('mods_origin/compiled'))
    parser.add_argument('--output',type=Path)
    args = parser.parse_args()
    verify(args.root,args.output or args.root/'decompiled')
