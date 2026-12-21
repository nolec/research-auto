from pathlib import Path
import xml.etree.ElementTree as ET
from tempfile import TemporaryDirectory
from build import build
with TemporaryDirectory() as tmp:
    path=Path(tmp)/'stride.rbxmx'
    build(path)
    root=ET.parse(path)
    script=root.find("./Item/Item[@class='Script']")
    assert script is not None
    assert script.findtext("Properties/bool[@name='Disabled']")=='true'
    assert script.findtext("Properties/ProtectedString")==Path('StridePlayback.luau').read_text()
    assert all('ExecutePlayMode' not in p.text for p in root.iter('ProtectedString'))
    print('disabled runtime, no test runner in package')
