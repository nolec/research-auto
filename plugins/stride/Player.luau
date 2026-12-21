-- Play Stride's local 30 Hz sequences on a private rig without generating a walk.
return function(copy,sequence)
 local frames=sequence:GetKeyframes()
 table.sort(frames,function(a,b) return a.Time<b.Time end)
 assert(#frames==31 and sequence.Loop,"Choose a Stride 1 second loop")
 local motors,duplicates={},{}
 for _,j in ipairs(copy:GetDescendants()) do
  if j:IsA("Motor6D") and j.Part0 and j.Part1 and j.Enabled then
   local name=j.Part1.Name
   if motors[name] then duplicates[name]=true end
   motors[name]=j
  end
 end
 local tracks={}
 local used={}
 for i,key in ipairs(frames) do
  assert(math.abs(key.Time-(i-1)/30)<.0001,"Unsupported frame timing")
  local track={}
  for _,pose in ipairs(key:GetDescendants()) do
   if not pose:IsA("Pose") then continue end
   local joint=motors[pose.Name]
   if not pose.CFrame:FuzzyEq(CFrame.identity,.000001) then
    assert(joint and not duplicates[pose.Name],"Check rig for "..pose.Name)
    used[joint]=true
   end
   if joint then track[joint]=pose.CFrame end
  end
  tracks[i]=track
 end
 assert(next(used),"Clip has no animated joints")
 for _,track in ipairs(tracks) do
  for j in pairs(used) do assert(track[j],"Incomplete pose track") end
 end
 local blocked=false
 for j in pairs(used) do
  if not j.Active and (j.Part0.Anchored or j.Part1.Anchored) then blocked=true end
 end
 if blocked then
  for _,j in pairs(motors) do j.Part1.Anchored=false end
  task.wait(.1)
 end
 local controller=copy:FindFirstChildOfClass("AnimationController") or copy:FindFirstChildOfClass("Humanoid") or Instance.new("AnimationController",copy)
 local animator=controller:FindFirstChildOfClass("Animator") or Instance.new("Animator",controller)
 for j in pairs(used) do assert(j.Active,"Inactive joint: "..j.Part1.Name) end
 return function(index)
  for joint in pairs(used) do joint.Transform=tracks[index][joint] end
  animator:StepAnimations(0)
 end
end
