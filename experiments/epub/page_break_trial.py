"""Create one isolated page-break diagnostic copy of the synthetic pilot EPUB."""
import hashlib
import json
import re
import sys
from copy import copy
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile


CSS = 'EPUB/styles/stylesheet1.css'
OPF = 'EPUB/content.opf'
NCX = 'EPUB/toc.ncx'
BOOKMARKS = 'META-INF/calibre_bookmarks.txt'
BREAK = b'  page-break-before: always;\n'
TITLE = '작은 기록의 정리'.encode()
TRIAL_TITLE = '작은 기록의 정리 (페이지 나눔 대조)'.encode()


def generate(source, output):
    source, output = Path(source), Path(output)
    assert source.resolve() != output.resolve()
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    with ZipFile(source) as original:
        names = original.namelist()
        assert len(names) == len(set(names))
        assert names[0] == 'mimetype'
        opf = original.read(OPF)
        uid = re.search(rb'<dc:identifier id="epub-id-1">(urn:uuid:[^<]+)</dc:identifier>', opf).group(1)
        new_uid = f'urn:uuid:{uuid4()}'.encode()
        css = original.read(CSS)
        assert css.count(BREAK) == 1 and BREAK in css.split(b'h1 {', 1)[1].split(b'}', 1)[0]
        ncx = original.read(NCX)
        assert opf.count(uid) == ncx.count(uid) == 1
        original_title = b'<dc:title id="epub-title-1">' + TITLE + b'</dc:title>'
        original_ncx_title = b'<docTitle>\n    <text>' + TITLE + b'</text>\n  </docTitle>'
        assert opf.count(original_title) == ncx.count(original_ncx_title) == 1
        changes = {
            CSS: css.replace(BREAK, b'', 1),
            OPF: opf.replace(uid, new_uid).replace(original_title, original_title.replace(TITLE, TRIAL_TITLE)),
            NCX: ncx.replace(uid, new_uid).replace(original_ncx_title, original_ncx_title.replace(TITLE, TRIAL_TITLE)),
        }
        with ZipFile(output, 'x') as variant:
            for info in original.infolist():
                if info.filename != BOOKMARKS:
                    variant.writestr(copy(info), changes.get(info.filename, original.read(info.filename)))
        with ZipFile(output) as variant:
            assert variant.testzip() is None
            assert variant.namelist() == [name for name in names if name != BOOKMARKS]
            assert variant.getinfo('mimetype').compress_type == 0
            actual = {name for name in variant.namelist() if original.read(name) != variant.read(name)}
            assert actual == set(changes)
            for name, data in changes.items():
                assert variant.read(name) == data
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
    return {'status': 'ISOLATED_TRIAL', 'original_sha256': before, 'trial_sha256': hashlib.sha256(output.read_bytes()).hexdigest(), 'changed_members': sorted(actual), 'viewer_bookmark_omitted': BOOKMARKS in names, 'only_rendering_change': 'removed h1 page-break-before: always', 'identity_changes': 'unique UUID in OPF/NCX; distinguishing metadata title in OPF/NCX'}


if __name__ == '__main__':
    print(json.dumps(generate(*sys.argv[1:]), ensure_ascii=False))
