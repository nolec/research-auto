from build import *
import sys
lab='RA297'+sys.argv[1]
build(lab+'.rbxmx',Path('test.luau').read_text())
xml=ET.parse(lab+'.rbxmx')
p=xml.find('.//ProtectedString')
p.text='if not workspace:FindFirstChild("'+lab+'") or game.PlaceId~=0 then return end\nprint("'+lab+' LOAD")\n'+p.text
xml.write(lab+'.rbxmx',encoding='utf-8')
import demo
demo.build(lab+'.rbxlx',lab)
