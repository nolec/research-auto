task.wait(1)
widget.Enabled=true
local rig=workspace:WaitForChild("DuneWalker",5)
selection:Set({rig})
task.wait(.4)
assert(target==rig)
create()
assert(clip and #clip:GetKeyframes()==31 and clip.Loop,status.Text)
local draft=clip
local function movement()
 local motor=world:FindFirstChildWhichIsA("Motor6D",true)
 local cf=motor.Part1.CFrame
 task.wait(.36)
 assert(not cf:FuzzyEq(motor.Part1.CFrame,.0001),"static")
 pause()
 task.wait(.1)
 local frozen=motor.Part1.CFrame
 task.wait(.18)
 assert(frozen:FuzzyEq(motor.Part1.CFrame,.0001))
 pause()
end
movement()
selection:Set({})
task.wait(.2)
assert(not playing and clip==draft and not save.Interactable)
selection:Set({rig})
task.wait(.2)
assert(clip==draft and save.Interactable)
local first=store()
assert(source==first and save.Text=="Use" and not store())
create()
local second=store()
assert(first.Name=="Walk_1" and second.Name=="Walk_2")
selection:Set({first})
task.wait(.6)
assert(source==first and save.Interactable and save.Text=="Use")
movement()
assert(#rig.StrideClips:GetChildren()==2)
selection:Set({rig})
task.wait(.2)
local joint=rig:FindFirstChildWhichIsA("Motor6D",true)
local name=joint.Name
joint.Name="Changed"
task.wait(.1)
assert(not clip)
joint.Name=name
widget.Enabled=false
rig.StrideClips:Destroy()
print("STRIDE 0.3 PASS")
