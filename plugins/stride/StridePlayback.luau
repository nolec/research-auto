-- This script is installed only on the chosen NPC. No root movement.
local rig=script.Parent
local link=script:FindFirstChild("Clip")
local sequence=link and link.Value
local id=script:GetAttribute("AnimationId") or ""
if id=="" and not game:GetService("RunService"):IsStudio() then
 warn("Stride: Studio-only walk. Link a published animation before release.")
 return
end
local function play()
 local asset
 if id=="" then
  assert(sequence and sequence:IsA("KeyframeSequence") and sequence:IsDescendantOf(rig),"Missing local walk")
  asset=game:GetService("KeyframeSequenceProvider"):RegisterKeyframeSequence(sequence)
 else
  assert(id:match("^[1-9]%d*$"),"Invalid animation ID")
  asset="rbxassetid://"..id
 end
 local controller=rig:FindFirstChildOfClass("AnimationController") or rig:FindFirstChildOfClass("Humanoid") or Instance.new("AnimationController",rig)
 local animator=controller:FindFirstChildOfClass("Animator") or Instance.new("Animator",controller)
 local animation=Instance.new("Animation")
 animation.AnimationId=asset
 local track=animator:LoadAnimation(animation)
 track.Priority=Enum.AnimationPriority.Movement
 track.Looped=true
 track:Play(.1)
 task.delay(8,function()
  if script.Parent and track.Length==0 then warn("Stride: Check animation ownership and experience permissions.") end
 end)
end
local ok,err=pcall(play)
if not ok then warn("Stride: "..tostring(err)) end
