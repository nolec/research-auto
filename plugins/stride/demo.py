"""Original, script-free Motor6D practice model for Studio."""
import xml.etree.ElementTree as E
from pathlib import Path
def build(out='StrideDemo.rbxlx',lab=None):
    root=E.Element('roblox',version='4')
    def item(node,kind,key):
        obj=E.SubElement(node,'Item',{'class':kind,'referent':'RBX'+key})
        props=E.SubElement(obj,'Properties')
        E.SubElement(props,'string',name='Name').text=key
        return obj,props
    def vec(props,kind,name,xyz):
        node=E.SubElement(props,kind,name=name)
        for axis,v in zip('XYZ',xyz):
            E.SubElement(node,axis).text=str(v)
        if kind=='CoordinateFrame':
            for i in range(3):
                for j in range(3):
                    E.SubElement(node,f'R{i}{j}').text=str(int(i==j))
    ws,_=item(root,'Workspace','Workspace')
    if lab:item(ws,'Folder',lab)
    model,props=item(ws,'Model','DuneWalker')
    E.SubElement(props,'Ref',name='PrimaryPart').text='RBXBody'
    nodes={}
    def part(key,xyz,size,color,parent=None,joint=None):
        node,p=item(model,'Part',key)
        nodes[key]=(node,xyz)
        vec(p,'CoordinateFrame','CFrame',xyz)
        vec(p,'Vector3','size',size)
        E.SubElement(p,'bool',name='Anchored').text=str(not parent).lower()
        E.SubElement(p,'bool',name='CanCollide').text='false'
        E.SubElement(p,'Color3uint8',name='Color3uint8').text=str(0xff000000+color)
        if parent:
            prev,pt=nodes[parent]
            _,j=item(prev,'Motor6D',key+'Joint')
            for i,(name,at) in enumerate([(parent,pt),(key,xyz)]):
                E.SubElement(j,'Ref',name='Part'+str(i)).text='RBX'+name
                vec(j,'CoordinateFrame','C'+str(i),[a-b for a,b in zip(joint,at)])
    part('Body',(0,5,0),(3,1.45,5),0x2e485f)
    for x in (-1,1):
        for z in (-1,1):
            pre=('Front' if z<0 else 'Back')+('Left' if x<0 else 'Right')
            part(pre+'Leg',(x*1.95,4,z*1.8+.25),(1.24,2.2,1),0x47cdb5,'Body',(x*1.4,5,z*1.8))
            part(pre+'Foot',(x*2.5,2,z*1.8+.25),(.76,2.1,.9),0xe9ae4d,pre+'Leg',(x*2.5,3,z*1.8+.5))
    E.ElementTree(root).write(out)
if __name__=='__main__':build()
