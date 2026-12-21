"""Compare the bounded synthetic DOCX with its EPUB, without modifying either."""
import json
import posixpath
import sys
import xml.etree.ElementTree as ET
from urllib.parse import unquote
from zipfile import ZipFile

from docx import Document


def tag(element):
    return element.tag.rsplit('}', 1)[-1]


def text(element):
    return ''.join(element.itertext())


def emphasis(element):
    spans = []
    offset = 0

    def walk(node):
        nonlocal offset
        start = offset
        offset += len(node.text or '')
        for child in node:
            walk(child)
            offset += len(child.tail or '')
        if tag(node) in ('strong', 'em'):
            spans.append((start, offset, tag(node)))

    walk(element)
    return sorted(spans)


def source_record(paragraph):
    offset = 0
    spans = []
    for run in paragraph.runs:
        end = offset + len(run.text)
        if run.bold is True:
            spans.append((offset, end, 'strong'))
        if run.italic is True:
            spans.append((offset, end, 'em'))
        offset = end
    kind = {'Title': 'h1', 'Heading 1': 'h1', 'Heading 2': 'h2', 'Normal': 'p'}[paragraph.style.name]
    return kind, paragraph.text, sorted(spans)


def audit(docx, epub):
    expected = [source_record(p) for p in Document(docx).paragraphs]
    with ZipFile(epub) as archive:
        container = ET.fromstring(archive.read('META-INF/container.xml'))
        opf_path = next(e.attrib['full-path'] for e in container.iter() if tag(e) == 'rootfile')
        opf = ET.fromstring(archive.read(opf_path))
        base = posixpath.dirname(opf_path)
        manifest = {e.attrib['id']: e for e in opf.iter() if tag(e) == 'item'}
        nav_path = posixpath.join(base, next(e.attrib['href'] for e in manifest.values() if 'nav' in e.attrib.get('properties', '').split()))
        actual = []
        headings = {}
        for item in opf.iter():
            if tag(item) != 'itemref':
                continue
            path = posixpath.join(base, manifest[item.attrib['idref']].attrib['href'])
            if path == nav_path:
                continue  # Generated navigation, not manuscript prose.
            root = ET.fromstring(archive.read(path))
            body = next(e for e in root.iter() if tag(e) == 'body')
            for e in body.iter():
                if tag(e) in ('p', 'h1', 'h2'):
                    actual.append((tag(e), text(e), emphasis(e)))
                if 'id' in e.attrib:
                    heading = next((h for h in e if tag(h) in ('h1', 'h2')), None)
                    if heading is not None:
                        headings[(path, e.attrib['id'])] = (tag(heading), text(heading))
            unexpected = [tag(e) for e in body.iter() if tag(e) not in ('body', 'section', 'p', 'h1', 'h2', 'strong', 'em')]
            assert not unexpected, unexpected
        assert len(expected) == len(actual), (len(expected), len(actual))
        for index, (source, output) in enumerate(zip(expected, actual), 1):
            assert source == output, f'Paragraph {index} differs: {source!r} vs {output!r}'
        nav = ET.fromstring(archive.read(nav_path))
        toc = next(e for e in nav.iter() if tag(e) == 'nav' and e.attrib.get('{http://www.idpf.org/2007/ops}type') == 'toc')
        toc_entries = []

        def walk_list(node, depth):
            for li in node:
                assert tag(li) == 'li'
                a = next(e for e in li if tag(e) == 'a')
                href, fragment = a.attrib['href'].split('#', 1)
                target = posixpath.normpath(posixpath.join(posixpath.dirname(nav_path), unquote(href)))
                title = text(a)
                assert headings[(target, unquote(fragment))] == (f'h{depth}', title), a.attrib['href']
                toc_entries.append((f'h{depth}', title))
                for child in li:
                    if tag(child) == 'ol':
                        walk_list(child, depth + 1)

        walk_list(next(e for e in toc if tag(e) == 'ol'), 1)
        assert toc_entries == [(kind, title) for kind, title, _ in expected if kind in ('h1', 'h2')]
        return {'status': 'PASS_SYNTHETIC_STRUCTURE', 'paragraphs_exact': len(actual), 'characters_exact': sum(len(s) for _, s, _ in actual), 'bold_spans_exact': sum(t == 'strong' for _, _, spans in actual for _, _, t in spans), 'italic_spans_exact': sum(t == 'em' for _, _, spans in actual for _, _, t in spans), 'toc_links_and_hierarchy_exact': len(toc_entries)}


if __name__ == '__main__':
    print(json.dumps(audit(*sys.argv[1:]), ensure_ascii=False))
