"""Package the tested plugin and verify its embedded sources."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import xml.etree.ElementTree as ET
def scripts(data):
    return {i.findtext('./Properties/string[@name="Name"]'):i.findtext('./Properties/ProtectedString[@name="Source"]') for i in ET.fromstring(data).iter('Item') if i.get('class') in ('Script','ModuleScript')}
p=Path('Stride.rbxmx').read_bytes()
s=scripts(p)
assert set(s)=={'Stride','Engine','Player','Delivery','StridePlayback'}
for key,src in s.items():
    assert src.strip()==Path(('Main' if key=='Stride' else key)+'.luau').read_text().strip()
assert not scripts(Path('StrideDemo.rbxlx').read_bytes())
with ZipFile('Stride-local.zip','w',ZIP_DEFLATED) as z:
    for f in ['Stride.rbxmx','StrideDemo.rbxlx','README.md']:z.write(f)
with ZipFile('Stride-local.zip') as z:
    assert z.testzip() is None and z.read('Stride.rbxmx')==p
