from pathlib import Path
import xml.etree.ElementTree as ET
def build(name,extra=''):
    root=ET.Element('roblox',version='4')
    def script(parent,kind,key,source):
        node=ET.SubElement(parent,'Item',{'class':kind,'referent':'RBX'+key})
        props=ET.SubElement(node,'Properties')
        ET.SubElement(props,'string',name='Name').text=key
        ET.SubElement(props,'ProtectedString',name='Source').text=source
        return node
    main=Path('Main.luau').read_text()
    engine=Path('Engine.luau').read_text()
    assert not any(s in main+engine for s in ['GetObjects','rbxassetid://','HttpService','loadstring'])
    node=script(root,'Script','Stride',main+'\n'+extra)
    script(node,'ModuleScript','Engine',engine)
    script(node,'ModuleScript','Player',Path('Player.luau').read_text())
    script(node,'ModuleScript','Delivery',Path('Delivery.luau').read_text())
    template=script(node,'Script','StridePlayback',Path('StridePlayback.luau').read_text())
    ET.SubElement(template.find('Properties'),'bool',name='Disabled').text='true'
    ET.ElementTree(root).write(name,encoding='utf-8')
if __name__=='__main__':
    build('Stride.rbxmx')
