"""Static source recovery for mods_origin/compiled; never launches a mod.

Usage: python tools/decompile_mods.py --java PATH --vineflower TOOL.jar
Outputs one source tree per input, vendored JARs separately, and a coverage
inventory. Pass --only NAME.jar to limit a run. External tools are not bundled.
"""

import argparse
from collections import defaultdict
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tempfile
from zipfile import ZipFile


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')


def batches(names, limit=500):
    # Keep inner/anonymous classes with the owning class. Separate multi-release
    # versions, too, so classes for a different JDK can't overwrite each other.
    versions = defaultdict(lambda: defaultdict(list)); case_groups=defaultdict(list)
    for name in sorted(names):
        version, local = '', name
        if name.startswith('META-INF/versions/'):
            a,b,c,local = name.split('/',3)
            version = '/'.join((a,b,c))
        family=local.split('$')[0].removesuffix('.class')
        variants=case_groups[version,family.casefold()]
        if family not in variants: variants.append(family)
        variant=variants.index(family)
        if variant: version='/'.join(filter(None,(version,'__case_variant__',str(variant))))
        versions[version][family].append((name,local))
    for version,groups in versions.items():
        group = []
        for entries in groups.values():
            if group and len(entries)+len(group)>limit:
                yield version,group
                group=[]
            group.extend(entries)
        if group: yield version,group


def recover(archive, dest, tag, java, tool, temp, digest):
    dest.mkdir(parents=True,exist_ok=True)
    src = dest/'src'; src.mkdir(exist_ok=True)
    classes = [n for n in archive.namelist() if n.endswith('.class')]
    errors = []; stems={}
    with (dest/'decompiler.log').open('w', encoding='utf-8') as log:
        for i,(version,entries) in enumerate(batches(classes)):
            out = src/version; out.mkdir(parents=True,exist_ok=True)
            for name,local in entries: stems[name]='/'.join(filter(None,(version,local[:-6])))
            shard = temp/'classes.jar'
            with ZipFile(shard,'w') as z:
                for original,local in entries: z.writestr(local,archive.read(original))
            log.write(f'Batch {i}: {len(entries)} class files\n'); log.flush()
            try:
                result = subprocess.run([java,'-Xmx480m','-XX:+UseSerialGC','-XX:ActiveProcessorCount=2',
                    '-Djava.awt.headless=true','-jar',str(tool),'--folder','--thread-count=2',
                    '--log-level=WARN','--skip-extra-files=true','--kt-enable=false',
                    '--include-runtime=0',str(shard),str(out)],stdout=log,stderr=subprocess.STDOUT,
                    timeout=300,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                if result.returncode: errors.append([i,result.returncode])
            except subprocess.TimeoutExpired:
                errors.append([i,'timeout'])
    sources = {p.relative_to(src).as_posix() for p in src.rglob('*.java')}
    missing, mapped = [], {}
    for name in classes:
        stem = stems[name]
        while stem+'.java' not in sources and '$' in stem: stem=stem.rsplit('$',1)[0]
        if stem+'.java' in sources: mapped[name] = stem+'.java'
        else: missing.append(name)
    flagged = [s for s in sorted(sources) if 'couldn\'t be decompiled' in (src/s).read_text(encoding='utf-8',errors='replace').lower()]
    write_json(dest/'classes.json',mapped)
    summary = dict(archive=tag,sha256=digest,classes=len(classes),source_files=len(sources),
                   classes_mapped=len(mapped),unmapped=missing,batch_errors=errors,flagged_sources=flagged)
    write_json(dest/'coverage.json',summary)
    print(f'{tag}: {len(mapped)}/{len(classes)} mapped; {len(sources)} sources; {len(flagged)} with method warnings',flush=True)
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root',type=Path,default=Path('mods_origin/compiled'))
    ap.add_argument('--output',type=Path,help='default: decompiled/ alongside the input JARs')
    ap.add_argument('--java',default='java'); ap.add_argument('--vineflower',type=Path,required=True)
    ap.add_argument('--only',action='append',default=[])
    args = ap.parse_args(); tool=args.vineflower.resolve()
    root = args.root.resolve(); dest=(args.output or root/'decompiled').resolve(); dest.mkdir(exist_ok=True,parents=True)
    jars=sorted(root.glob('*.jar'))
    if args.only: jars=[p for p in jars if p.name in args.only]
    if not jars: ap.error('No matching JARs')
    report, copies = [], {}
    with tempfile.TemporaryDirectory() as tmp:
        def walk(data, path, tag):
            digest=sha256(data).hexdigest()
            if digest in copies:
                path.mkdir(parents=True,exist_ok=True)
                ref=dict(archive=tag,sha256=digest,identical_to=copies[digest])
                write_json(path/'identical.json',ref); report.append(ref);return
            copies[digest]=path.relative_to(dest).as_posix()
            with ZipFile(BytesIO(data)) as archive:
                report.append(recover(archive,path,tag,args.java,tool,Path(tmp),digest))
                for name in archive.namelist():
                    if name.lower().endswith('.jar'):
                        walk(archive.read(name),path/'libraries'/Path(name).stem,tag+'!/'+name)
        for p in jars:
            walk(p.read_bytes(),dest/p.stem,p.name)
    if not args.only: write_json(dest/'index.json',report)


if __name__ == '__main__': main()
