local history=game:GetService("ChangeHistoryService")
local selection=game:GetService("Selection")
local delivery={}
local function check(model,seq)
 assert(model and model:IsDescendantOf(workspace) and seq and seq:IsA("KeyframeSequence")
  and seq.Parent and seq.Parent:IsA("Folder") and seq.Parent.Name=="StrideClips" and seq.Parent.Parent==model,
  "Select the saved clip again")
 assert(seq.Loop and #seq:GetKeyframes()==31,"Choose a Stride loop")
end
function delivery.export(plugin,model,seq,publish)
 check(model,seq)
 selection:Set({seq})
 local list=selection:Get()
 assert(#list==1 and list[1]==seq,"Select only the saved clip")
 if publish then
  plugin:SaveSelectedToRoblox()
  return "Check Studio for publish status."
 end
 local safe=seq.Name:gsub("[^%w_%-]","_")
 return plugin:PromptSaveSelectionAsync(safe) and "File saved" or "Export cancelled"
end
local function controller(model)
 local old=model:FindFirstChild("StridePlayback")
 if old then
  assert(old:IsA("Script") and old:GetAttribute("StrideVersion")==3 and old:FindFirstChild("Clip")
   and old.Clip:IsA("ObjectValue"),"Name conflict: StridePlayback")
 end
 return old
end
function delivery.apply(model,seq,id)
 check(model,seq)
 assert(id=="" or (id:match("^[1-9]%d*$") and #id<=19),"Enter a numeric animation ID")
 local old=controller(model)
 local recording=history:TryBeginRecording("StrideApply","Apply Stride walk")
 assert(recording,"Finish the current edit first")
 local ok,err=pcall(function()
  local runner=old or script.Parent.StridePlayback:Clone()
  if not old then
   runner:SetAttribute("StrideVersion",3)
   local link=Instance.new("ObjectValue")
   link.Name="Clip"
   link.Parent=runner
  end
  runner.Clip.Value=seq
  runner:SetAttribute("AnimationId",id)
  runner.Enabled=true
  if not old then runner.Parent=model end
 end)
 history:FinishRecording(recording,ok and Enum.FinishRecordingOperation.Commit or Enum.FinishRecordingOperation.Cancel)
 if not ok then error(err) end
 return id=="" and "Studio only · Press Play to test" or "ID linked · Test access in Play"
end
return delivery
