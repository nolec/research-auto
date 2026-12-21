if not game:GetService("RunService"):IsEdit() then return end
local generate=require(script.Engine)
local selection=game:GetService("Selection")
local run=game:GetService("RunService")
local history=game:GetService("ChangeHistoryService")
local bar=plugin:CreateToolbar("Stride")
local toggle=bar:CreateButton("Stride Walk","Open Motor6D walk generator","","Stride")
toggle.ClickableWhenViewportHidden=true
local widget=plugin:CreateDockWidgetPluginGuiAsync("StrideWalkV2",
 DockWidgetPluginGuiInfo.new(Enum.InitialDockState.Right,false,false,380,520,190,220))
widget.Title="Stride  /  Walk studio"
local function element(kind,parent,props)
 local obj=Instance.new(kind)
 for k,v in pairs(props) do obj[k]=v end
 obj.Parent=parent
 return obj
end
local function color(hex) return Color3.fromHex(hex) end
local delivery=require(script.Delivery)
local replay=require(script.Player)
local panel=element("ScrollingFrame",widget,{Size=UDim2.fromScale(1,1),BackgroundColor3=color("101722"),
 BorderSizePixel=0,ScrollBarThickness=3,CanvasSize=UDim2.new()})
local function label(name,value,bg)
 local obj=element(bg and "TextButton" or "TextLabel",panel,{Name=name,Text=value,
  Font=bg and Enum.Font.GothamBold or Enum.Font.GothamMedium,TextSize=13,
  TextColor3=color(bg=="76E5C7" and "12282A" or "E0ECF8"),BackgroundTransparency=bg and 0 or 1,
  BackgroundColor3=color(bg or "101722"),TextTruncate=Enum.TextTruncate.AtEnd})
 if bg then element("UICorner",obj,{CornerRadius=UDim.new(0,6)}) end
 return obj
end
local function button(name,value) return label(name,value,"293C55") end
local title=label("Rig","Select a model")
title.TextXAlignment=Enum.TextXAlignment.Left
local library=button("Library","Clips")
local view=element("ViewportFrame",panel,{BackgroundColor3=color("202F43"),Ambient=color("BAC9DC"),
 LightColor=color("FFF4DF"),LightDirection=Vector3.new(-1,-1,-.5),BorderSizePixel=0})
element("UICorner",view,{CornerRadius=UDim.new(0,9)})
local cam=element("Camera",view,{FieldOfView=40})
view.CurrentCamera=cam
local world=element("WorldModel",view,{})
local hint=label("Hint","Select a Motor6D model\nor a Stride clip")
hint.TextWrapped=true
hint.TextTruncate=Enum.TextTruncate.None
local status=label("Status","")
status.TextWrapped=true
status.TextTruncate=Enum.TextTruncate.None
status.TextColor3=color("B7CDE1")
local left,right=button("RotateLeft","<"),button("RotateRight",">")
local minus,plus=button("ZoomOut","−"),button("ZoomIn","+")
local fit=button("Fit","Fit")
local speed=button("Speed","1×")
local tools={left,right,minus,plus,fit,speed}
local play=button("Playback","Play")
local make=label("Generate","Generate","76E5C7")
local save=button("Save","Save")
local menu=element("ScrollingFrame",panel,{BackgroundColor3=color("172638"),Visible=false,ZIndex=4,
 BorderSizePixel=0,ScrollBarThickness=5,CanvasSize=UDim2.new()})
local focus,radius,yaw,zoom=nil,1,45,1
local function camera()
 if not focus then return end
 local size=view.AbsoluteSize
 local half=math.rad(cam.FieldOfView/2)
 local distance=radius*1.06/math.sin(math.atan(math.tan(half)*math.min(1,size.X/math.max(1,size.Y))))/zoom
 local a=math.rad(yaw)
 cam.CFrame=CFrame.lookAt(focus+Vector3.new(math.sin(a),.42,-math.cos(a)).Unit*distance,focus)
end
view:GetPropertyChangedSignal("AbsoluteSize"):Connect(camera)
local function layout()
 local size=panel.AbsoluteSize
 local compact=size.Y<360 or size.X<270
 local pad,gap,h=compact and 6 or 14,compact and 4 or 8,compact and 24 or 34
 local width=math.max(180,size.X)-2*pad
 local height=math.max(210,size.Y)
 panel.CanvasSize=UDim2.fromOffset(width+2*pad,height)
 local function box(obj,x,y,w,t)
  obj.Position=UDim2.fromOffset(pad+x,y)
  obj.Size=UDim2.fromOffset(w,t)
  if obj:IsA("TextButton") or obj:IsA("TextLabel") then obj.TextSize=compact and 11 or 13 end
 end
 local bottom=height-pad-h
 local info=compact and 33 or 42
 local row=bottom-info-h-gap*2
 local start=pad+h+gap
 local cw=compact and 68 or 88
 box(title,0,pad,width-cw-gap,h)
 box(library,width-cw,pad,cw,h)
 box(view,0,start,width,row-start-gap)
 box(hint,0,start,width,row-start-gap)
 box(menu,0,start,width,height-pad-start)
 local w=(width+gap)/6
 for i,b in ipairs(tools) do box(b,(i-1)*w,row,w-gap,h) end
 box(status,0,row+h+gap,width,info)
 local third=(width+gap)/3
 box(make,0,bottom,third*1.22-gap,h)
 box(play,third*1.22,bottom,third*.94-gap,h)
 box(save,third*2.16,bottom,third*.84-gap,h)
end
panel:GetPropertyChangedSignal("AbsoluteSize"):Connect(layout)
layout()
local function enable(b,on)
 b.Interactable=on
 b.TextTransparency=on and 0 or .55
 b.BackgroundTransparency=on and 0 or .55
end
local target,clip,source,show,playing,busy,attached,elapsed,connection
local version=0
local rate=1
local watchers={}
local function clips()
 local list={}
 local f=target and target:FindFirstChild("StrideClips")
 if f and f:IsA("Folder") then
  for _,item in ipairs(f:GetChildren()) do
   if item:IsA("KeyframeSequence") then table.insert(list,item) end
  end
 end
 table.sort(list,function(a,b)return a.Name<b.Name end)
 return list
end
local function controls()
 local ready=attached and target and not busy and run:IsEdit() or false
 local active=ready and clip~=nil
 title.Text=target and target.Name or "Stride"
 library.Text="Clips ("..#clips()..")"
 enable(library,ready and #clips()>0)
 enable(make,ready)
 enable(play,active)
 save.Text=source and "Use" or "Save"
 enable(save,active)
 for _,b in ipairs(tools) do enable(b,active) end
 play.Text=playing and "Pause" or "Play"
 hint.Visible=not clip
 hint.Text=busy and "Preparing…" or (target and "Generate a walk\nor open a saved clip" or "Select a rigged model\nor a saved clip")
end
local function reset()
 version+=1
 if connection then connection:Disconnect() connection=nil end
 for _,c in ipairs(watchers) do c:Disconnect() end
 table.clear(watchers)
 if clip and not clip.Parent then clip:Destroy() end
 clip,show,source,playing,focus,busy=nil,nil,nil,false,nil,false
 menu.Visible=false
 world:ClearAllChildren()
end
local function watch(model)
 local function changed()
  reset()
  status.Text="Rig changed · Generate again"
  controls()
 end
 local function relevant(obj)
  return obj:IsA("BasePart") or obj:IsA("JointInstance") or obj:IsA("WeldConstraint")
 end
 for _,obj in ipairs(model:GetDescendants()) do
  if relevant(obj) then
   table.insert(watchers,obj.Changed:Connect(function(k)
    if k=="Name" or k=="Part0" or k=="Part1" or k=="C0" or k=="C1" or k=="Enabled" or k=="Size" then changed() end
   end))
  end
 end
 local function structure(obj) if relevant(obj) then changed() end end
 table.insert(watchers,model.DescendantAdded:Connect(structure))
 table.insert(watchers,model.DescendantRemoving:Connect(structure))
end
local function prepare(model)
 for _,obj in ipairs(model:GetDescendants()) do
  if obj:IsA("JointInstance") or obj:IsA("WeldConstraint") then
   assert(obj.Part0 and obj.Part1 and obj.Part0:IsDescendantOf(model) and obj.Part1:IsDescendantOf(model),
    "Select the full rig and check disconnected joints")
  end
 end
 assert(model.Archivable,"Enable Archivable on this model")
 local copy=model:Clone()
 assert(copy and copy~=model and not copy.Parent,"Cannot create preview")
 local n=0
 for _,obj in ipairs(copy:GetDescendants()) do
  if obj:IsA("LuaSourceContainer") or obj:IsA("Sound") then obj:Destroy()
  elseif obj:IsA("JointInstance") or obj:IsA("WeldConstraint") then
   for _,part in ipairs({obj.Part0,obj.Part1}) do assert(part:IsDescendantOf(copy),"External joint") end
   if obj:IsA("Motor6D") then n+=1 end
  end
 end
 assert(n>=4,"Select a model with at least four Motor6D joints")
 copy.Parent=world
 local cf,size=copy:GetBoundingBox()
 focus,radius,yaw,zoom=cf.Position,math.max(.1,size.Magnitude*.5),45,1
 camera()
 task.wait(.2)
 return copy
end
local function start(saved)
 if busy or not attached or not target or not run:IsEdit() then return end
 reset()
 local token=version
 busy=true
 watch(target)
 status.Text=saved and "Loading saved poses…" or "Finding feet…"
 controls()
 local ok,result,render=pcall(function()
  local copy=prepare(target)
  assert(token==version,"Selection changed")
  if saved then
   local render=replay(copy,saved)
   assert(saved.Archivable,"Enable Archivable on the clip")
   return saved:Clone(),render
  end
  return generate(copy)
 end)
 if token~=version then if ok then result:Destroy() end return end
 if not ok then
  reset()
  status.Text=tostring(result):gsub(".*:%d+: ","")
  controls()
  return
 end
 clip,show,source,playing,busy,elapsed=result,render,saved,true,false,0
 status.Text=(saved and saved.Name or "Draft").." · "..tostring(clip:GetAttribute("LegCount") or "?").." feet · 1 s loop"
 controls()
 local last=0
 connection=run.Heartbeat:Connect(function(dt)
  if not playing then return end
  elapsed=(elapsed+dt*rate)%1
  local index=1+math.floor(elapsed*30)
  if index~=last then
   last=index
   local success,err=pcall(show,index)
   if not success then reset() status.Text="Preview failed · Check rig" warn(err) controls() end
  end
 end)
end
local function create() start(nil) end
local function pause()
 if not attached or not clip then return end
 playing=not playing
 controls()
end
local function refresh()
 local items=selection:Get()
 local obj=#items==1 and items[1] or nil
 local saved,model
 if obj and obj:IsDescendantOf(workspace) then
  if obj:IsA("Model") then model=obj
  elseif obj:IsA("Folder") and obj.Name=="StrideClips" and obj.Parent:IsA("Model") then model=obj.Parent
  elseif obj:IsA("KeyframeSequence") and obj.Parent.Name=="StrideClips" and obj.Parent:IsA("Folder") then
   local owner=obj.Parent.Parent
   if owner and owner:IsA("Model") then model,saved=owner,obj end
  end
 end
 menu.Visible=false
 if not model then
  if busy or not clip or not target:IsDescendantOf(workspace) then reset() target=nil end
  attached,playing=false,false
  status.Text=clip and "Paused · Reselect the same model" or "Select one model in Workspace"
 elseif model~=target or (saved and saved~=source) then
  reset()
  target,attached=model,true
  status.Text="Preview uses a private copy"
  if saved then start(saved) return end
 else
  attached=true
  if clip then status.Text=(source and source.Name or "Draft").." · "..(playing and "Playing" or "Ready to resume") end
 end
 controls()
end
local function store()
 if source or not attached or not clip or not target or not target:IsDescendantOf(workspace) or not run:IsEdit() then return end
 local folder=target:FindFirstChild("StrideClips")
 if folder and not folder:IsA("Folder") then status.Text="Rename the existing StrideClips object first." return end
 local id=history:TryBeginRecording("StrideSave","Save Stride walk")
 if not id then status.Text="Finish the current Studio edit and retry." return end
 local ok,result=pcall(function()
  folder=folder or element("Folder",target,{Name="StrideClips"})
  local i=1
  while folder:FindFirstChild("Walk_"..i) do i+=1 end
  local saved=clip:Clone()
  saved.Name="Walk_"..i
  saved.Parent=folder
  return saved
 end)
 history:FinishRecording(id,ok and Enum.FinishRecordingOperation.Commit or Enum.FinishRecordingOperation.Cancel)
 status.Text=ok and ("Saved in StrideClips: "..result.Name.."\nSave your place.") or tostring(result)
 if ok then source=result controls() return result end
end
library.Activated:Connect(function()
 if menu.Visible then menu.Visible=false return end
 menu:ClearAllChildren()
 local list=clips()
 menu.CanvasPosition=Vector2.zero
 menu.CanvasSize=UDim2.fromOffset(0,#list*36+8)
 for i,item in ipairs(list) do
  local b=button("Clip",item.Name)
  b.Parent=menu b.ZIndex=5
  b.Position=UDim2.fromOffset(5,(i-1)*36+4)
  b.Size=UDim2.new(1,-14,0,32)
  b.Activated:Connect(function()
   if item.Parent and item.Parent.Parent==target then start(item) end
  end)
 end
 menu.Visible=true
end)
left.Activated:Connect(function() yaw-=30 camera() end)
right.Activated:Connect(function() yaw+=30 camera() end)
minus.Activated:Connect(function() zoom=math.max(.5,zoom/1.25) camera() end)
plus.Activated:Connect(function() zoom=math.min(3,zoom*1.25) camera() end)
fit.Activated:Connect(function() yaw,zoom=45,1 camera() end)
speed.Activated:Connect(function()
 rate=rate==1 and .5 or rate==.5 and 2 or 1
 speed.Text=(rate==.5 and ".5" or tostring(rate)).."×"
end)
toggle.Click:Connect(function() widget.Enabled=not widget.Enabled end)
local function visibility()
 toggle:SetActive(widget.Enabled)
 if widget.Enabled then refresh()
 else
  if busy then reset() end
  playing=false attached=false controls()
 end
end
widget:GetPropertyChangedSignal("Enabled"):Connect(visibility)
selection.SelectionChanged:Connect(function() if widget.Enabled then refresh() end end)
make.Activated:Connect(create)
play.Activated:Connect(pause)
local function use()
 if not source then store() return end
 if menu.Visible then menu.Visible=false return end
 if busy or not attached or not clip then return end
 local model,seq=target,source
 local function valid()
  return attached and model==target and source==seq and run:IsEdit()
 end
 menu:ClearAllChildren()
 menu.CanvasPosition=Vector2.zero
 menu.CanvasSize=UDim2.fromOffset(0,246)
 local function row(obj,y,h)
  obj.Parent=menu obj.ZIndex=5
  obj.Position=UDim2.fromOffset(5,y)
  obj.Size=UDim2.new(1,-14,0,h)
  obj.TextSize=12
  return obj
 end
 local function action(text,y,fn)
  local b=row(button("Action",text),y,30)
  b.Activated:Connect(function()
   if not valid() then return end
   menu.Visible=false
   local ok,msg=pcall(fn)
   if valid() then status.Text=ok and msg or tostring(msg):gsub(".*:%d+: ","") end
  end)
 end
 row(label("ActiveClip",seq.Name.."  /  "..model.Name),2,22)
 action("Export file…",27,function() return delivery.export(plugin,model,seq,false) end)
 action("Publish dialog…",61,function() return delivery.export(plugin,model,seq,true) end)
 row(label("Note","Set NPC loop · adds script"),96,22)
 action("Apply · Studio only",120,function() return delivery.apply(model,seq,"") end)
 local box=row(element("TextBox",menu,{Text="",PlaceholderText="Published animation ID",
  TextColor3=color("FFFFFF"),BackgroundColor3=color("101722"),ClearTextOnFocus=false,
  Font=Enum.Font.GothamMedium}),156,32)
 action("Apply published ID",194,function()
  local id=box.Text:match("^%s*(%d+)%s*$")
  assert(id,"Enter a numeric animation ID")
  return delivery.apply(model,seq,id)
 end)
 menu.Visible=true
end
save.Activated:Connect(use)
plugin.Unloading:Connect(reset)
visibility()
