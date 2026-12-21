-- Prefer explicit rig metadata. Never break a tie by traversal order.
local function chooseParent(node,links,humanoidRoot,primary)
 local picked,best,tied=nil,0,false
 for _,link in ipairs(links) do
  local p=link.Part0
  local rank=0
  if link.Enabled and p~=node then
   if p==humanoidRoot then rank=4
   elseif p==primary then rank=3
   elseif p==node.AssemblyRootPart then rank=2
   elseif p.Transparency==1 and not p.CanCollide then rank=1 end
  end
  if rank>best then
   picked,best,tied=link,rank,false
  elseif rank==best then tied=true end
 end
 if tied or best==0 then return nil end
 return picked,best
end
-- A near-midline foot needs one unambiguous opposite limb. Both hips
-- must be off centre and agree with the corresponding foot side.
local function counterpart(a,pool)
 if a.hip*a.x<=0 or math.abs(a.hip)<.05*a.span then return nil end
 local match=nil
 for _,b in ipairs(pool) do
  if a.body~=b.body or #a.js~=#b.js or a.x*b.x>=0 then continue end
  if b.hip*b.x<=0 or math.abs(b.hip)<.05*b.span then continue end
  local scale=math.min(a.span,b.span)
  if math.max(a.span,b.span)>1.4*scale then continue end
  if math.abs(a.z-b.z)>.2*scale or math.abs(a.hipZ-b.hipZ)>.2*scale then continue end
  if math.abs(a.hip+b.hip)>.1*scale then continue end
  if match then return nil end
  match=b
 end
 return match
end
local function pairedSupport(l,pool)
 local other=counterpart(l,pool)
 return other and math.abs(other.x)>=.1*other.span and counterpart(other,pool)==l
end
-- A lone rigid appendage may be a head. Require opposed, similarly
-- sized pairs at distinct points along the trunk, with outward reach.
local function rigidSupports(parts,body)
 local best,chosen,axis=0,nil,nil
 for _,v in ipairs({body.CFrame.RightVector,body.CFrame.UpVector,body.CFrame.LookVector}) do
  local u=Vector3.new(v.X,0,v.Z)
  if u.Magnitude<.7 then continue end
  u=u.Unit
  local z=u:Cross(Vector3.yAxis)
  local left,right={},{}
  for _,l in ipairs(parts) do
   local x=l.offset:Dot(u)
   local ext=(l.tip-l.p[1]):Dot(u)
   if math.abs(x)<.1*l.span or x*ext<=0 then continue end
   table.insert(x<0 and left or right,l)
  end
  local function along(l) return (l.p[1]-body.Position):Dot(z) end
  local function before(a,b) return along(a)<along(b) end
  table.sort(left,before) table.sort(right,before)
  local matches,score={},0
  local i,j=1,1
  while i<=#left and j<=#right do
   local l,r=left[i],right[j]
   local diff=along(l)-along(r)
   local size=math.max(l.span,r.span)
   if math.abs(diff)<=size*.5 and math.min(l.span,r.span)>=size*.6 then
    table.insert(matches,l) table.insert(matches,r)
    score+=((r.tip-r.p[1])-(l.tip-l.p[1])):Dot(u)/size
    i+=1 j+=1
   elseif diff<0 then i+=1 else j+=1 end
  end
  if #matches>=4 and along(matches[#matches-1])-along(matches[1])>.1*matches[1].span and score>best then
   best,chosen,axis=score,matches,u
  end
 end
 return chosen,axis
end
local function chooseTorso(children,parents,allowFallback)
 local function shortlist(byLinks)
  local best=byLinks and 3 or -1
  local candidates={}
  for part,out in pairs(children) do
   local score=#out
   if not byLinks then
    score=0
    for _,joint in ipairs(out) do
     if children[joint.Part1] then score+=1 end
    end
   end
   if score>best then
    best=score
    candidates={part}
   elseif score==best and (not byLinks or best>3) then
    table.insert(candidates,part)
   end
  end
  return candidates,best
 end
 local candidates,best=shortlist(false)
 if best<2 and allowFallback then candidates=shortlist(true) end
 if #candidates<2 then return candidates[1],best end

 -- Only ties need graph distances. Visit each part once, including cyclic rigs.
 local function rank(part)
  local queue,depth,total={part},{[part]=0},0
  local head=1
  while head<=#queue do
   local node=queue[head]
   head+=1
   local function visit(other)
    if depth[other] then return end
    depth[other]=depth[node]+1
    total+=depth[other]
    table.insert(queue,other)
   end
   for _,j in ipairs(children[node] or {}) do visit(j.Part1) end
   for _,j in ipairs(parents[node] or {}) do visit(j.Part0) end
  end
  local size=part.Size
  return {-#queue,total,-size.X*size.Y*size.Z,part:GetFullName()}
 end
 local winner,key,ambiguous
 for _,part in ipairs(candidates) do
  local candidate=rank(part)
  local order=0
  if key then
   for i,value in ipairs(candidate) do
    if value~=key[i] then
     order=value<key[i] and -1 or 1
     break
    end
   end
  end
  if not key or order<0 then
   winner,key,ambiguous=part,candidate,false
  elseif order==0 then
   ambiguous=true
  end
 end
 assert(not ambiguous,"ambiguous central branch")
 return winner,best
end
local function infer(m,log)
 local children,parents={},{}
 for _,j in ipairs(m:GetDescendants()) do
  if j:IsA("Motor6D") and j.Part0 and j.Part1 then
   local p=j.Part0
   children[p]=children[p] or {}
   table.insert(children[p],j)
   parents[j.Part1]=parents[j.Part1] or {}
   table.insert(parents[j.Part1],j)
  end
 end
 local torso=chooseTorso(children,parents,true)
 assert(torso,"no central branch")
 local root=torso
 local onSpine={[torso]=true}
 local spine={}
 while parents[root] do
  local incoming=parents[root]
  local selected=incoming[1]
  if #incoming>1 then
   local hum=m:FindFirstChildWhichIsA("Humanoid",true)
   local hr=hum and hum.RootPart
   local choice,rank=chooseParent(root,incoming,hr,m.PrimaryPart)
   local reversed={}
   for i,j in ipairs(incoming) do
    reversed[#incoming+1-i]=j
    local p=j.Part0
    log("PARENT",p.Name,j.Enabled,p==hr,p==m.PrimaryPart,p==root.AssemblyRootPart,p.Transparency,p.CanCollide)
   end
   assert(chooseParent(root,reversed,hr,m.PrimaryPart)==choice,"order dependent")
   assert(choice,"ambiguous spine")
   selected=choice
   log("CHOSEN",selected.Part0.Name,rank)
  end
  assert(not onSpine[selected.Part0] and #spine<32,"cyclic or deep spine")
  table.insert(spine,1,selected)
  root=selected.Part0
  onSpine[root]=true
 end
 log("BODY",root.Name,torso.Name,#children[torso])
 -- Follow the directed trunk from the root. A second trunk segment must
 -- itself fan out into at least two articulated paths.
 local paths={[root]={}}
 local bodies={torso}
 local edges={}
 local queue={root}
 local cursor=1
 while cursor<=#queue do
  local node=queue[cursor]
  cursor+=1
  for _,j in ipairs(children[node] or {}) do
   local p=j.Part1
   if paths[p] then continue end
   local fans=0
   for _,out in ipairs(children[p] or {}) do
    if children[out.Part1] then fans+=1 end
   end
   if fans<2 and not onSpine[p] then continue end
   local path=table.clone(paths[node])
   table.insert(path,j)
   paths[p]=path
   table.insert(queue,p)
   if not onSpine[p] then table.insert(bodies,p) end
  end
 end
 for _,node in ipairs(bodies) do
  log("SEGMENT",node.Name,#paths[node])
  for _,j in ipairs(children[node]) do
   if not paths[j.Part1] then table.insert(edges,j) end
  end
 end
 local singles={}
 local candidates={}
 local flatGroups={}
 local low=0
 for _,edge in ipairs(edges) do
  local js,pts,len={},{},{}
  local j=edge
  local valid=true
  while j do
   if #parents[j.Part1]~=1 or #js>=32 then valid=false break end
   table.insert(js,j)
   table.insert(pts,(j.Part0.CFrame*j.C0).Position)
   local kids=children[j.Part1] or {}
   j=if #kids==1 then kids[1] else nil
  end
  if not valid or #js==0 then continue end
  local last=js[#js].Part1
  local tip=last.Position*2-pts[#pts]
  table.insert(pts,tip)
  local span=0
  for i=1,#js do len[i]=(pts[i+1]-pts[i]).Magnitude span+=len[i] end
  local q=torso.CFrame:PointToObjectSpace(tip)
  local hip=torso.CFrame:PointToObjectSpace(pts[1])
  local h=torso.Position.Y-math.min(last.Position.Y,tip.Y)
  log("PATH",last.Name,#js,string.format("%.3f %.3f %.3f %.3f %.3f %.3f",hip.X,q.X,q.Z,h,span,span-(tip-pts[1]).Magnitude))
  local candidate={js=js,p=pts,len=len,tip=tip,path=paths[edge.Part0],offset=tip-edge.Part0.Position,h=h,span=span}
  if span<=0 then continue end
  if #js==1 then
   log("SINGLE",last.Name,hip,q)
   if not children[last] and h>=-span*.0001 then table.insert(singles,candidate) end
  elseif h>span*.0001 then
   low=math.max(low,h)
   table.insert(candidates,candidate)
  elseif math.abs(h)<=span*.0001 and math.abs(tip.Y-torso.Position.Y)<=span*.0001 then
   local group=flatGroups[#js] or {}
   flatGroups[#js]=group
   table.insert(group,candidate)
  end
 end
 -- Flat rest pose only when no lower chain exists. Require a unique
 -- repeated topology and at least two opposed pairs, not a lone arm pair.
 local rigidAxis
 if #candidates<2 and #singles>=4 then
  local group,axis=rigidSupports(singles,torso)
  if group then
   candidates,rigidAxis,low=group,axis,0
   log("RIGID",#group,axis)
  end
 end
 local planar=#candidates==0
 if planar then
  local tied=false
  for _,group in pairs(flatGroups) do
   if #group>#candidates then candidates=group tied=false
   elseif #group==#candidates then tied=true end
  end
  assert(not tied and #candidates>=4,"no repeatable planar supports")
  log("PLANAR",#candidates)
 end
 -- Prefer the repeated link pattern over unusually long appendages.
 local freq,width={},{}
 local peak=0
 for _,l in ipairs(candidates) do
  if rigidAxis or planar or l.h>=.55*low then
   local n=#l.js
   freq[n]=(freq[n] or 0)+1
   peak=math.max(peak,freq[n])
   table.insert(width,l.span)
  end
 end
 assert(peak>0,"no supporting branches")
 table.sort(width)
 local median=width[math.ceil(#width/2)]
 local pool={}
 for _,l in ipairs(candidates) do
  if not rigidAxis and not planar and l.h<.55*low then continue end
  if freq[#l.js]<peak and l.span>median*1.5 then continue end
  table.insert(pool,l)
 end
 -- Find a lateral axis by outward reach on both sides in the horizontal plane.
 local lateral=nil
 -- For a segmented rig the longitudinal separation can exceed leg spread.
 do
  local bestPair=0
  for _,axis in ipairs({torso.CFrame.RightVector,torso.CFrame.LookVector,torso.CFrame.UpVector}) do
   local flat=Vector3.new(axis.X,0,axis.Z)
   if flat.Magnitude<.7 then continue end
   local paired=0
   for _,body in ipairs(bodies) do
    local a,b=0,0
    for _,l in ipairs(pool) do
     if l.js[1].Part0~=body then continue end
     local x=l.offset:Dot(flat.Unit)/l.span
     a+=math.max(x,0) b+=math.max(-x,0)
    end
    paired+=math.min(a,b)
   end
   if paired>bestPair then bestPair=paired lateral=flat.Unit end
  end
 end
 lateral=rigidAxis or lateral
 assert(lateral,"no opposing limbs")
 local forward=lateral:Cross(Vector3.yAxis)
 log("AXIS",lateral)
 local legs={}
 for _,l in ipairs(pool) do
  l.x=l.offset:Dot(lateral)
  l.z=(l.tip-torso.Position):Dot(forward)
  l.forward=forward
  l.body=l.js[1].Part0
  local joint=l.p[1]-l.body.Position
  l.hip=joint:Dot(lateral)
  l.hipZ=joint:Dot(forward)
 end
 for _,l in ipairs(pool) do
  if math.abs(l.x)>=.1*l.span then
   table.insert(legs,l)
  elseif pairedSupport(l,pool) then
   log("PAIR",l.js[#l.js].Part1.Name,l.x/l.span,l.hip/l.span)
   table.insert(legs,l)
  end
 end
 table.sort(legs,function(a,b) if a.x*b.x<0 then return a.x<b.x end return a.z<b.z end)
 local count={0,0}
 for _,l in ipairs(legs) do
  local side=l.x>0 and 2 or 1
  count[side]+=1
  l.phase=(count[side]+side)%2
 end
 if planar then assert(count[1]==count[2] and count[1]>=2,"unpaired planar supports") end
 return root,torso,spine,legs,count
end
local function solve(l,target)
 local p=table.clone(l.p)
 local n=#p
 for it=1,40 do
  p[n]=target
  for i=n-1,1,-1 do p[i]=p[i+1]+(p[i]-p[i+1]).Unit*l.len[i] end
  p[1]=l.p[1]
  for i=1,n-1 do p[i+1]=p[i]+(p[i+1]-p[i]).Unit*l.len[i] end
  if (p[n]-target).Magnitude<0.00001 then break end
 end
 local parent=l.js[1].Part0.CFrame
 local values={}
 for i,j in ipairs(l.js) do
  local u=(l.p[i+1]-l.p[i]).Unit
  local v=(p[i+1]-p[i]).Unit
  local axis=u:Cross(v)
  local rot=axis.Magnitude>1e-7 and CFrame.fromAxisAngle(axis.Unit,math.atan2(axis.Magnitude,u:Dot(v))) or CFrame.identity
  local child=CFrame.new(p[i])*rot*CFrame.new(-l.p[i])*j.Part1.CFrame
  values[j]=(parent*j.C0):ToObjectSpace(child*j.C1).Rotation
  if l.track then values[j]=values[j]+(parent*j.C0):VectorToObjectSpace(target-p[n]) end
  parent=child
 end
 return values
end
-- Rebuild paths only for explicitly selected ends. Follow existing
-- Motor6D directions. Do not repair disconnected or reversed joints.
local function manual(m,log,endNames)
 local parts,up,down={},{},{}
 for _,j in ipairs(m:GetDescendants()) do
  if j:IsA("Motor6D") and j.Part0 and j.Part1 then
   local a,b=j.Part0,j.Part1
   up[b]=up[b] or {} table.insert(up[b],j)
   down[a]=(down[a] or 0)+1
   if endNames[b.Name] then
    assert(not parts[b.Name],"duplicate endpoint") parts[b.Name]=b
   end
  end
 end
 local root
 local legs={}
 for n,selected in pairs(endNames) do
  if not selected then continue end
  local p=parts[n]
  assert(p,"no inbound motor: "..n)
  local js,path={},{}
  local node=p
  while up[node] do
   assert(#up[node]==1 and #js<32,"ambiguous or cyclic")
   local j=up[node][1] table.insert(js,1,j) node=j.Part0
  end
  assert(not root or root==node,"multiple roots")
  root=node
  while #js>1 and (down[js[1].Part1] or 0)>1 do table.insert(path,table.remove(js,1)) end
  local pts,len={},{}
  for _,j in ipairs(js) do table.insert(pts,(j.Part0.CFrame*j.C0).Position) end
  local tip=p.Position*2-pts[#pts]
  table.insert(pts,tip)
  local span=0
  for i=1,#js do
   len[i]=(pts[i+1]-pts[i]).Magnitude
   assert(len[i]>1e-6,"zero segment")
   span+=len[i]
  end
  log("PATH",n,#js,0,0,0,0,span,0)
  table.insert(legs,{js=js,path=path,tip=tip,len=len,p=pts,span=span})
 end
 assert(#legs>=2,"no legs")
 -- Opposite sides around the centroid. Prefer the largest signed
 -- separation of the limbs from their own pivots, ignoring the trunk.
 local center=Vector3.zero
 for _,l in ipairs(legs) do center+=l.tip end
 center/=#legs
 local axis,best=nil,-1
 for _,v in ipairs({root.CFrame.RightVector,root.CFrame.UpVector,root.CFrame.LookVector}) do
  local flat=Vector3.new(v.X,0,v.Z)
  if flat.Magnitude<.7 then continue end
  local score=0
  for _,l in ipairs(legs) do score+=math.abs((l.tip-l.p[1]):Dot(flat.Unit))/l.span end
  if score>best then axis,best=flat.Unit,score end
 end
 for _,l in ipairs(legs) do
  l.forward=axis:Cross(Vector3.yAxis)
  l.x=(l.tip-center):Dot(axis) l.z=l.tip:Dot(l.forward)
 end
 table.sort(legs,function(a,b) if (a.x>0)~=(b.x>0) then return a.x<b.x end return a.z<b.z end)
 local count={0,0}
 for _,l in ipairs(legs) do
  local side=l.x>0 and 2 or 1
  count[side]+=1 l.phase=(count[side]+side)%2
 end
 return root,root,{},legs,count
end
-- All legs share one half-cycle displacement. Travel is opposite the
-- old stance direction. Match contact velocity at both swing boundaries.
-- Plan in the hip's horizontal plane. Keep the existing motion if projection
-- already lets the foot oppose body travel over the stance interval.
local function fitStride(legs,step,log)
 local cap=step
 for _,l in ipairs(legs) do
  if #l.js~=1 or l.frameDown then continue end
  local b=l.tip-l.p[1]
  local flat=Vector3.new(b.X,0,b.Z)
  local r=flat.Magnitude
  local errorMax=0
  local start
  for i=0,15 do
   local d=step*i/15
   local v=flat+l.forward*(d-step*.5)
   if v.Magnitude<1e-6 then errorMax=math.huge break end
   local world=v.Unit*r-l.forward*d
   start=start or world
   errorMax=math.max(errorMax,(world-start).Magnitude)
  end
  if errorMax<=.018*l.span then continue end
  if r<.08*l.span and b.Y<0 then
   l.frameDown=true
   log("VERTICAL",l.js[1].Part1.Name,r/l.span)
  elseif r>.001*l.span then
   -- Limit arc sagitta to 1% of link length, even at the shortest radius.
   local sag=math.min(.01*l.span,.2*r)
   cap=math.min(cap,2*math.sqrt(sag*(2*r-sag)))
   local side=l.forward:Cross(Vector3.yAxis)
   local dot=b:Dot(side)
   if math.abs(dot)<1e-5*l.span then dot=l.x end
   l.arc={side=dot<0 and -side or side,r=r,base=b}
  end
 end
 for _,l in ipairs(legs) do
  local arc=l.arc
  if not arc then continue end
  -- Retain as much fore/aft splay as the lateral drift budget allows.
  local half=cap*.5
  local lo,hi=0,math.min(math.abs(arc.base:Dot(l.forward)),arc.r-half)
  local function flank(z) return math.sqrt(math.max(0,arc.r*arc.r-z*z)) end
  for i=1,18 do
   local mid=(lo+hi)*.5
   if flank(math.max(0,mid-half))-flank(mid+half)<=.015*l.span then lo=mid else hi=mid end
  end
  arc.center=arc.base:Dot(l.forward)<0 and -lo or lo
 end
 -- A common lateral bias can amplify drift on shorter legs after body
 -- velocity compensation. Reduce splay only on the affected arcs.
 local function delta(l)
  local a=l.arc
  if not a then return Vector3.zero end
  local function flank(z) return math.sqrt(math.max(0,a.r*a.r-z*z)) end
  return a.side*(flank(a.center+cap*.5)-flank(a.center-cap*.5))
 end
 for iteration=1,8 do
  local mean=Vector3.zero
  for _,l in ipairs(legs) do mean+=delta(l) end
  mean/=#legs
  local changed=false
  for _,l in ipairs(legs) do
   if l.arc and (delta(l)-mean).Magnitude>.018*l.span then
    l.arc.center*=.8
    changed=true
   end
  end
  if not changed then break end
 end
 for _,l in ipairs(legs) do
  local arc=l.arc
  if not arc then continue end
  local function flank(z) return math.sqrt(math.max(0,arc.r*arc.r-z*z)) end
  local neutral=l.forward*arc.center+arc.side*flank(arc.center)+Vector3.yAxis*arc.base.Y
  log("ARC",l.js[1].Part1.Name,arc.r,cap,math.deg(math.acos(math.clamp(neutral.Unit:Dot(arc.base.Unit),-1,1))))
 end
 return cap
end

local function arcGoal(l,x,y,step)
 local arc=l.arc
 local h=math.clamp(arc.base.Y+y,-l.span,l.span)
 local r=math.sqrt(math.max(0,l.span*l.span-h*h))
 local z=math.clamp(arc.center+step*x,-r,r)
 return l.p[1]+l.forward*z+arc.side*math.sqrt(math.max(0,r*r-z*z))+Vector3.yAxis*h
end

-- Keep 265 travel and phase. A rotating single link cannot trace a straight line.
-- The small residual is applied in the motor's own frame, never to C0 or C1.
local function plan(legs,requested,log)
 local step=fitStride(legs,requested,log)
 local adjusted=false
 for _,l in ipairs(legs) do
  adjusted=adjusted or l.arc~=nil
  if #l.js~=1 or l.frameDown then return step end
 end
 if not adjusted then return step end
 local up=Vector3.yAxis
 local function sample(pad)
  local paths={}
  local gap,peak=math.huge,0
  for _,l in ipairs(legs) do
   local b=l.tip-l.p[1]
   local flat=b-up*b.Y
   if flat.Magnitude<.08*l.span then return nil end
   local row={}
   for i=0,30 do
    local u=(i%15)/15
    local swing=(i+15*l.phase)%30<15
    local x=swing and (.5+u-6*u*u+4*u*u*u) or (u-.5)
    local w=swing and math.sin(math.pi*u)^2 or 0
    local h=math.clamp(b.Y+w*.105*l.span,-l.span,l.span)
    local v=flat+l.forward*(step*x)
    if v.Magnitude<1e-6 then return nil end
    local circle=v.Unit*math.sqrt(math.max(0,l.span*l.span-h*h))
    local q=circle
    if pad then
     -- Fade back to a rigid swing at peak lift. Use a constant radial
     -- margin across stance so that it cannot introduce foot sliding.
     q=(v+flat.Unit*(pad*l.span)):Lerp(circle,w)
    end
    q+=up*h
    peak=math.max(peak,math.abs(q.Magnitude/l.span-1))
    row[i]=l.p[1]+q
    for _,other in ipairs(paths) do gap=math.min(gap,(row[i]-other[i]).Magnitude) end
   end
   table.insert(paths,row)
  end
  return paths,gap,peak
 end
 local _,reference=sample(nil)
 if not reference then return step end
 for n=0,40 do
  local paths,gap,peak=sample(n*.001)
  if paths and peak<=.065 and gap>=reference-.00001 then
   for k,l in ipairs(legs) do l.arc=nil l.track=paths[k] end
   log("SPREAD",reference,gap,step,peak,n*.001)
   return step
  end
 end
 log("NO_FIT",reference)
 return step
end

local function planted(l,frameNo,step,lift)
 local f=(frameNo+15*l.phase)%30
 local t=(f%15)/15
 local swing=f<15
 local x=swing and (.5+t-6*t*t+4*t*t*t) or (t-.5)
 local y=swing and lift*math.sin(math.pi*t)^2 or 0
 local hip=l.p[1]
 local base=l.tip-hip
 local forward=l.forward
 local up=Vector3.yAxis
 if l.track then return l.track[frameNo] end
 if l.arc then return arcGoal(l,x,y,step) end
 if l.frameDown then
  -- With a vertically hanging link, hold the forward component and
  -- allow a small outward swing instead of a singular flat projection.
  local a=step*x
  local b=(swing and math.sin(math.pi*t)^2 or 0)*l.span*.22*(l.x>0 and 1 or -1)
  local planar=forward*a+up:Cross(forward)*b
  return hip+planar-up*math.sqrt(math.max(0,l.span*l.span-planar:Dot(planar)))
 end
 if #l.js==1 then
  -- A rigid link at constant contact height can only sweep a circle.
  -- Project onto that circle without sliding vertically or scaling bones.
  local h=math.clamp(base.Y+y,-l.span,l.span)
  local radius=math.sqrt(math.max(0,l.span*l.span-h*h))
  local flat=base-up*base.Y+forward*(step*x)
  if flat.Magnitude<1e-6 then flat=forward:Cross(up) end
  return hip+flat.Unit*radius+up*h
 end
 -- Fit the entire stance interval inside the reach sphere. Use the
 -- same correction for the whole cycle, never chase an unreachable end.
 local near=math.max((base+forward*(step*.5)).Magnitude,(base-forward*(step*.5)).Magnitude)
 if near>l.span then
  local margin=math.max(0,near-l.span)
  base=base.Unit*math.max(0,base.Magnitude-margin*1.05)
 end
 local reach=base+forward*(step*x)+up*y
 if reach.Magnitude>l.span then reach=reach.Unit*l.span end
 return hip+reach
end

-- Construct an oriented view of the live joint graph. No writes to C0/C1 or Part0/Part1.
local function recover(m,log,endNames)
 local adj,selected={},{}
 local function add(a,b,j,rev)
  adj[a]=adj[a] or {}
  table.insert(adj[a],{Part0=a,Part1=b,C0=rev and j.C1 or j.C0,C1=rev and j.C0 or j.C1,motor=j,rev=rev})
 end
 for _,j in ipairs(m:GetDescendants()) do
  if j:IsA("Motor6D") and j.Enabled and j.Active and j.Part0 and j.Part1 then
   add(j.Part0,j.Part1,j,false) add(j.Part1,j.Part0,j,true)
  end
 end
 -- Include rigid bridges in path ownership, never as pose controls.
 local seen={}
 for _,part in ipairs(m:GetDescendants()) do
  if not part:IsA("BasePart") then continue end
  for _,joint in ipairs(part:GetJoints()) do
   if seen[joint] then continue end
   seen[joint]=true
   if (joint:IsA("WeldConstraint") or joint:IsA("Weld") or joint:IsA("ManualWeld")) and joint.Active then
    local a,b=joint.Part0,joint.Part1
    if a and b and a:IsDescendantOf(m) and b:IsDescendantOf(m) then
     adj[a]=adj[a] or {} adj[b]=adj[b] or {}
     table.insert(adj[a],{Part0=a,Part1=b,motor=joint,fixed=true})
     table.insert(adj[b],{Part0=b,Part1=a,motor=joint,fixed=true})
     log("BRIDGE",a.Name,b.Name)
    end
   end
  end
 end
 local tips={}
 for p in pairs(adj) do
  if endNames[p.Name] then
   assert(not selected[p.Name],"duplicate terminal")
   selected[p.Name]=p table.insert(tips,p)
  end
 end
 for n,v in pairs(endNames) do if v then assert(selected[n],"missing terminal") end end
 table.sort(tips,function(a,b)return a.Name<b.Name end)
 assert(#tips>=2 and #tips%2==0,"need opposing feet")
 local function bfs(root)
  local back,dist,q={},{[root]=0},{root}
  local i=1
  while i<=#q do
   local p=q[i] i+=1
   for _,j in ipairs(adj[p]) do
    local b=j.Part1
    if not dist[b] then
     back[b]=j dist[b]=dist[p]+1 table.insert(q,b)
    elseif back[p] and back[p].motor~=j.motor and back[b] and back[b].motor~=j.motor then
     error("cycle in motor tree")
    end
   end
  end
  return back,dist
 end
 local routes,roots,usage={},{},{}
 local root
 for _,tip in ipairs(tips) do
  if routes[tip] then continue end
  local _,component=bfs(tip)
  local group={}
  for _,p in ipairs(tips) do if component[p] then table.insert(group,p) end end
  local anchor=tip.AssemblyRootPart
  local chosen,score=nil,-math.huge
  for p in pairs(component) do
   if selected[p.Name] then continue end
   local _,dist=bfs(p)
   local cost=0
   for _,t in ipairs(group) do cost+=dist[t] end
   local weight=(p==anchor and 1e5 or 0)+(#group==1 and cost or -cost)+.01*#adj[p]
   if weight>score then chosen,score=p,weight end
  end
  assert(chosen,"no trunk")
  root=root or chosen
  log("COMPONENT",chosen.Name,#group,anchor and anchor.Name,chosen==anchor)
  local back=bfs(chosen)
  for _,t in ipairs(group) do
   local path={}
   local p=t
   while p~=chosen do
    local edge=back[p]
    table.insert(path,1,edge)
    usage[edge]=(usage[edge] or 0)+1
    p=edge.Part0
   end
   routes[t]=path roots[t]=chosen
  end
 end
 local center,legs=Vector3.zero,{}
 for _,p in ipairs(tips) do
  local js,path=routes[p],{}
  while #js>0 and usage[js[1]]>1 do table.insert(path,table.remove(js,1)) end
  for i=#js,1,-1 do
   if js[i].fixed then
    roots[p]=js[i].Part1
    path={}
    for _=1,i do table.remove(js,1) end
    break
   end
  end
  assert(#js>0,"shared or rigid end")
  local pivots={}
  for _,j in ipairs(js) do table.insert(pivots,(j.Part0.CFrame*j.C0).Position) end
  -- Coincident consecutive pivots: hold the leading joint neutral.
  while #js>1 and (pivots[1]-pivots[2]).Magnitude<1e-5 do
   table.insert(path,table.remove(js,1)) table.remove(pivots,1)
  end
  local localTip=-js[#js].C1.Position
  if localTip.Magnitude<1e-5 then
   local down=p.CFrame:VectorToObjectSpace(-Vector3.yAxis)
   local ratios=down/p.Size
   localTip=down*(.5/math.max(math.abs(ratios.X),math.abs(ratios.Y),math.abs(ratios.Z)))
   log("BOX",p.Name,localTip)
  end
  local tip=p.CFrame:PointToWorldSpace(localTip)
  table.insert(pivots,tip)
  local len,span,rev={},0,0
  for i,j in ipairs(js) do
   len[i]=(pivots[i+1]-pivots[i]).Magnitude
   assert(len[i]>1e-6,"unresolved zero length")
   span+=len[i]
   if j.rev then rev+=1 end
  end
  log("PATH",p.Name,#js,0,0,0,0,span,0)
  log("ORIENT",p.Name,rev,roots[p].Name)
  table.insert(legs,{js=js,path=path,base=roots[p],tip=tip,localTip=localTip,p=pivots,len=len,span=span})
  center+=tip
 end
 center/=#legs
 -- Maximize lateral clearance, rejecting partitions that split unevenly.
 local lateral,best=nil,-1
 for i=0,179 do
  local axis=Vector3.new(math.cos(math.rad(i)),0,math.sin(math.rad(i)))
  local balance,clearance,total=0,math.huge,0
  for _,l in ipairs(legs) do
   local x=(l.tip-center):Dot(axis)
   balance+=x>0 and 1 or -1 total+=math.abs(x)
   clearance=math.min(clearance,math.abs(x)/l.span)
  end
  local rank=clearance>0.03 and clearance/(total*total) or -1
  if balance==0 and rank>best then lateral,best=axis,rank end
 end
 assert(lateral and best>0,"no bilateral split")
 for _,l in ipairs(legs) do
  l.forward=lateral:Cross(Vector3.yAxis)
  l.x=(l.tip-center):Dot(lateral) l.z=l.tip:Dot(l.forward)
  l.frameDown=#l.js==1 and math.abs((l.tip-l.p[1]).Unit.Y)>.99
 end
 table.sort(legs,function(a,b) if (a.x>0)~=(b.x>0) then return a.x<b.x end return a.z<b.z end)
 local count={0,0}
 for _,l in ipairs(legs) do
  local side=l.x>0 and 2 or 1
  count[side]+=1 l.phase=(count[side]+side)%2
 end
 return root,root,{},legs,count
end

-- Single torso, full-cycle foot targets only. Do not move unsupported rigs.
local function balance(m,legs,travel,log)
 local trunk=legs[1].js[1].Part0
 local side=travel.Unit:Cross(Vector3.yAxis)
 local scale=math.huge
 local sum={0,0}
 local num={0,0}
 local used={}
 for _,l in ipairs(legs) do
  if not l.track or l.js[1].Part0~=trunk then return nil end
  used[l.js[1].Part1]=true
  scale=math.min(scale,l.span)
  local k=l.phase+1
  sum[k]+=(l.tip-trunk.Position):Dot(side)
  num[k]+=1
 end
 if math.min(num[1],num[2])<1 then return nil end
 local weight=math.clamp((sum[2]/num[2]-sum[1]/num[1])*.5,-scale*.013,scale*.013)
 local function delta(i)
  local phase=math.pi*2*(i%30)/30
  return side*(weight*math.sin(phase))+Vector3.yAxis*(scale*.018*math.sin(phase)^2)
 end
 -- Keep the previous motor offset budget.
 local gain=1
 for n=10,0,-1 do
  local worst=0
  for _,l in ipairs(legs) do
   for i=0,30 do
    worst=math.max(worst,math.abs((l.track[i]-l.p[1]-delta(i)*(n/10)).Magnitude/l.span-1))
   end
  end
  if worst<=.065 then gain=n/10 break end
 end
 local out={}
 for _,j in ipairs(m:GetDescendants()) do
  if j:IsA("Motor6D") and j.Active and j.Part0 and j.Part1 then
   out[j.Part0]=out[j.Part0] or {}
   table.insert(out[j.Part0],j)
  end
 end
 local options={}
 for _,first in ipairs(out[trunk] or {}) do
  if used[first.Part1] then continue end
  local path={}
  local joint=first
  local valid=true
  while joint do
   local p=joint.Part1
   local list=out[p] or {}
   if #list>1 or #path>=12 or used[p] or math.abs((p.Position-trunk.Position):Dot(side))>.25*scale then valid=false break end
   table.insert(path,joint)
   joint=list[1]
  end
  if valid and #path>=3 then table.insert(options,path) end
 end
 local tail=#options==1 and options[1] or {}
 log("BALANCE",gain,scale,weight,#tail)
 for k,j in ipairs(tail) do log("CHAIN",k,j.Part0.Name,j.Part1.Name) end
 local function bend(j,k,i)
  local lag=1+k
  local phase=math.pi*2*((i-lag)%30)/30
  local joint=j.Part0.CFrame*j.C0
  local axis=joint:VectorToObjectSpace(side)
  local pitch=math.rad(1.7)*math.cos(2*phase)
  local yaw=math.rad(1.3)*math.sin(phase)
  return CFrame.fromAxisAngle(axis,gain*pitch)*CFrame.fromAxisAngle(joint:VectorToObjectSpace(Vector3.yAxis),gain*yaw)
 end
 return {shift=function(i) return delta(i)*gain end,tail=tail,bend=bend,trunk=trunk}
end

-- Reconcile geometric inference with the outermost named supports in
-- the live graph. Pass no model identifiers or annotation records.
local function supportEnds(m,log)
 local graph,counts={},{}
 local function link(a,b)
  graph[a]=graph[a] or {}
  graph[a][b]=true
 end
 for _,j in ipairs(m:GetDescendants()) do
  if j:IsA("Motor6D") and j.Enabled and j.Part0 and j.Part1 then
   link(j.Part0,j.Part1) link(j.Part1,j.Part0)
  end
 end
 local candidates,upper={},{}
 for p,adj in pairs(graph) do
  counts[p.Name]=(counts[p.Name] or 0)+1
  local parent=next(adj)
  if not parent or next(adj,parent) then continue end
  local n=p.Name:lower():gsub("[^a-z]","")
  local bottom=n:find("foot") or n:find("hoof") or n:find("paw") or n:find("leg")
  local other=n:find("arm") or n:find("hand")
  if not bottom and not other then continue end
  if n:find("armor") or n:find("weapon") or n:find("decor") then continue end
  local height=p.Position.Y-p.Size.Y*.5
  local list=bottom and candidates or upper
  table.insert(list,{p=p,height=height})
 end
 if #candidates<2 then return end
 -- Include a pair of forelimbs only at the level of the support feet.
 local floorY,size=0,0
 for _,e in ipairs(candidates) do
  floorY+=e.height size+=e.p.Size.Magnitude
 end
 floorY/=#candidates size/=#candidates
 if #upper==2 and math.max(upper[1].height,upper[2].height)<=floorY+.5*size then
  for _,e in ipairs(upper) do table.insert(candidates,e) end
 end
 if #candidates<4 or #candidates%2~=0 then return end
 local selected={}
 for _,e in ipairs(candidates) do
  if counts[e.p.Name]~=1 then return end
  selected[e.p.Name]=true
 end
 return selected,#candidates
end

-- Find low supports by connectivity and reflection in the horizontal plane.
local function geometricEnds(m,log)
 local up,children,names={},{},{}
 local low,high=math.huge,-math.huge
 for _,j in ipairs(m:GetDescendants()) do
  if not j:IsA("Motor6D") or not j.Enabled or not j.Part0 or not j.Part1 then continue end
  local p=j.Part1
  if up[p] then log("MULTI",p.Name) children[p]=true children[j.Part0]=true continue end
  up[p]=j
  children[j.Part0]=true
  names[p.Name]=(names[p.Name] or 0)+1
  low=math.min(low,p.Position.Y)
  high=math.max(high,p.Position.Y)
 end
 local height=high-low
 if height<=1e-5 then return end
 local band=low+.16*height
 local group={}
 for p in pairs(up) do
  if children[p] or p.Position.Y>band then continue end
  local node=p
  -- Collapse small toe clusters, stopping at a raised joint or trunk.
  for _=1,8 do
   local parent=up[node].Part0
   if not up[parent] or parent.Position.Y>low+.10*height or
      (parent.Position-p.Position).Magnitude>.25*height then break end
   node=parent
  end
  if names[node.Name]==1 then group[node]=true end
 end
 local floor=math.huge
 local y={}
 for p in pairs(group) do
  local joint=up[p]
  y[p]=math.min(p.Position.Y,2*p.Position.Y-(p.CFrame*joint.C1).Position.Y)
  floor=math.min(floor,y[p])
 end
 local center,points=Vector3.zero,{}
 for p in pairs(group) do
  if y[p]<=floor+.18*height then
   center+=p.Position
   table.insert(points,p)
  end
 end
 local n=#points
 log("SUPPORTS",n)
 if n<4 or n%2~=0 then return end
 center/=n
 local best=math.huge
 for angle=0,175,5 do
  local axis=Vector3.new(math.cos(math.rad(angle)),0,math.sin(math.rad(angle)))
  local left,used,worst=0,{},0
  for _,p in ipairs(points) do
   local x=(p.Position-center):Dot(axis)
   if x<=0 then continue end
   left+=1
   local target=p.Position-2*x*axis
   local mate,err=nil,math.huge
   for _,q in ipairs(points) do
    if (q.Position-center):Dot(axis)>=0 then continue end
    local d=(q.Position-target).Magnitude
    if d<err then mate,err=q,d end
   end
   if not mate or used[mate] then worst=math.huge break end
   used[mate]=true
   worst=math.max(worst,err/(p.Position-center).Magnitude)
  end
  if left*2==n then best=math.min(best,worst) end
 end
 log("MIRROR",best)
 if best>.55 then return end
 local selected,descending={},{}
 for _,p in ipairs(points) do
  selected[p.Name]=true
  local reach=p.Position-(p.CFrame*up[p].C1).Position
  descending[p.Name]=reach.Magnitude>1e-5 and reach.Y<-.25*reach.Magnitude
  log("GEOMETRY",p.Name,descending[p.Name])
 end
 return selected,n,descending
end

local function reconcile(m,log,ok,root,torso,spine,legs,count)
 local selected,n=supportEnds(m,log)
 local geometric=not selected
 if not selected then
  local descending
  selected,n,descending=geometricEnds(m,log)
  if not selected then return end
  if ok and #legs>=4 then
   if n<=#legs then return end
   local current={}
   for _,l in ipairs(legs) do
    local name=l.js[#l.js].Part1.Name
    if not selected[name] then return end
    current[name]=true
   end
   -- Do not expand a balanced set with horizontal appendages.
   for name in pairs(selected) do
    if not current[name] and not descending[name] then
     log("KEEP_SUPPORTS",#legs,n)
     return
    end
   end
  end
 end
 local same=ok and #legs==n
 if same then
  for _,l in ipairs(legs) do
   if not selected[l.js[#l.js].Part1.Name] then same=false break end
  end
 end
 if same then return end
 local function test(builder)
  local a,b,c,d,e=builder(m,log,selected)
  assert(#d==n and e[1]==e[2],"invalid support split")
  for _,l in ipairs(d) do assert(l.span>1e-6 and selected[l.js[#l.js].Part1.Name]) end
  return a,b,c,d,e
 end
 for _,builder in ipairs(geometric and {recover,manual} or {manual,recover}) do
  local valid,a,b,c,d,e=pcall(test,builder)
  if valid then
   log("RECONCILE",ok and #legs or 0,n,builder==manual and "direct" or "oriented")
   return a,b,c,d,e
  end
  log("REJECT",a)
 end
end

-- Only operate on the disposable, workspace copy.
-- Retain a stable root for edit-mode stepping. Never change original assets.
local function preparePlayback(m,root,legs,log)
 local blocked=false
 for _,l in ipairs(legs) do
  for _,edge in ipairs(l.js) do
   local j=typeof(edge)=="table" and edge.motor or edge
   if not j.Active and j.Enabled and (j.Part0.Anchored or j.Part1.Anchored) then blocked=true end
  end
 end
 if not blocked then return end
 local pivot=root
 assert(pivot:IsDescendantOf(m),"external root")
 local seen={[pivot]=true}
 local queue={pivot}
 for _,part in ipairs(queue) do
  for _,j in ipairs(part:GetJoints()) do
   if not (j:IsA("Motor6D") or j:IsA("Weld") or j:IsA("WeldConstraint") or j:IsA("ManualWeld")) or not j.Enabled then continue end
   local nextPart=j.Part0==part and j.Part1 or j.Part0
   if nextPart and nextPart:IsDescendantOf(m) and not seen[nextPart] then
    seen[nextPart]=true
    table.insert(queue,nextPart)
   end
  end
 end
 pivot.Anchored=true
 local released=0
 for _,p in ipairs(queue) do
  if p~=pivot and p.Anchored then p.Anchored=false released+=1 end
 end
 task.wait(.1)
 log("PREP",pivot.Name,released,#queue)
end

-- A nested controller may bind an accessory instead of the full rig.
local function rigAnimator(m)
 for _,ctl in ipairs(m:GetChildren()) do
  if ctl:IsA("AnimationController") or ctl:IsA("Humanoid") then
   local animator=ctl:FindFirstChildWhichIsA("Animator")
   if animator then return animator end
  end
 end
 return m:FindFirstChildWhichIsA("Animator",true)
end

-- Refine the existing result only with a complete set of joint paths.
-- The foot drives all of its digits, even if it is not a graph leaf.
local function supportRefinement(m,log,legs)
 local up,down,names={},{},{}
 local low,high=math.huge,-math.huge
 for _,j in ipairs(m:GetDescendants()) do
  if not j:IsA("Motor6D") or not j.Enabled or not j.Part0 or not j.Part1 then continue end
  local p=j.Part1
  if up[p]~=nil then up[p]=false else up[p]=j end
  down[j.Part0]=down[j.Part0] or {}
  table.insert(down[j.Part0],p)
  names[p.Name]=(names[p.Name] or 0)+1
  low=math.min(low,p.Position.Y)
  high=math.max(high,p.Position.Y)
 end
 local height=high-low
 if height<=1e-5 then return end
 local function role(p)
  local s=p.Name:lower():gsub("[^a-z0-9]","")
  if s:match("foot%d*$") or s:match("hand%d*$") or s:match("hoof%d*$") or s:match("paw%d*$") then return "foot" end
  if s:match("leg%d*$") or s:match("leg%d+p%d+$") or s:match("lg%d+pt?%d+$") then return "leg" end
 end
 local function level(p)
  local pivot=(p.CFrame*up[p].C1).Position
  return math.min(p.Position.Y,2*p.Position.Y-pivot.Y)
 end
 local feet,shanks,bends={},{},{}
 for p,j in pairs(up) do
  if not j or names[p.Name]~=1 then continue end
  local kind=role(p)
  local continuation=false
  local rises=down[p] and #down[p]==1
  for _,child in ipairs(down[p] or {}) do
   if role(child) or not up[child] then continuation=true end
   if child.Position.Y<=p.Position.Y+.12*height then rises=false end
  end
  if kind and not continuation then
   table.insert(kind=="foot" and feet or shanks,p)
  elseif not kind and rises and j.Part0.Position.Y>p.Position.Y+.12*height
      and p.Position.Y<=low+.10*height then
   -- A folded limb can bear weight at the low joint before its raised tip.
   table.insert(bends,p)
  end
 end
 local function complete(list)
  return #list>=4 and #list%2==0
 end
 local candidates=feet
 if not complete(feet) then
  candidates=table.clone(feet)
  for _,p in ipairs(shanks) do table.insert(candidates,p) end
 end
 if #candidates==2 and #bends==2 and (not legs or #legs<4) then
  for _,p in ipairs(bends) do table.insert(candidates,p) end
 end
 if not complete(candidates) then return end
 table.sort(candidates,function(a,b)return level(a)<level(b) end)
 -- Drop a clearly separated upper layer only if a full support set remains.
 local floor=level(candidates[1])
 local scale=0
 for _,p in ipairs(candidates) do scale=math.max(scale,up[p].Part0.Position.Y-floor) end
 if scale<=1e-5 then return end
 local n=#candidates
 for i=4,n-2,2 do
  local spread=level(candidates[i])-floor
  if level(candidates[i+1])-level(candidates[i])>math.max(2*spread,.15*scale) then n=i break end
 end
 if level(candidates[n])-floor>.65*scale then return end
 local selected={}
 for i=1,n do selected[candidates[i].Name]=true end
 if legs then
  local common,retainedLength=0,0
  local omitted={}
  for _,l in ipairs(legs) do
   local tip=l.js[#l.js].Part1
   if selected[tip.Name] then
    common+=1
    retainedLength+=l.span
   elseif #legs>=4 then
    -- A distal digit is redundant only when its own support was selected.
    local parent=up[tip] and up[tip].Part0
    if parent and selected[parent.Name] then
     -- A single unique low child can be the real foot after the shin.
     -- Do not collapse that chain solely because the shin has a leg name.
     if role(parent)=="leg" and names[tip.Name]==1 and #down[parent]==1
        and tip.Position.Y<parent.Position.Y then return end
    else
     if not up[tip] then return end
     table.insert(omitted,{gap=level(tip)-level(candidates[n]),span=l.span})
    end
   end
  end
  if common==n and #legs==n then return end
  -- Staggered stances can lift a full-size pair. Only remove an independent
  -- branch far above the floor, or a distinctly shorter secondary appendage.
  for _,part in ipairs(omitted) do
   local short=common>=4 and part.span<.5*retainedLength/common
   if part.gap<=scale*(short and .10 or .45) then return end
  end
 end
 for _,builder in ipairs({recover,manual}) do
  local ok,a,b,c,d,e=pcall(builder,m,log,selected)
  if ok and #d==n and e[1]==e[2] then
   local valid=true
   for _,l in ipairs(d) do
    if l.span<=1e-6 or not selected[l.js[#l.js].Part1.Name] then valid=false end
   end
   if valid then
    log("REFINE",legs and #legs or 0,n,builder==recover and "oriented" or "direct")
    return a,b,c,d,e
   end
  end
 end
end

-- Resolve conflicts left after the existing support selection.
local function resolveSupports(m,log,legs)
 if not legs or #legs<2 then return end
 local parent,children,count,parts={},{},{},{}
 local low,high=math.huge,-math.huge
 for _,j in ipairs(m:GetDescendants()) do
  if not j:IsA("Motor6D") or not j.Enabled or not j.Part0 or not j.Part1 then continue end
  local a,p=j.Part0,j.Part1
  if parent[p]==nil then parent[p]=a table.insert(parts,p) else parent[p]=false end
  children[a]=children[a] or {}
  table.insert(children[a],p)
  count[p.Name]=(count[p.Name] or 0)+1
  low=math.min(low,p.Position.Y)
  high=math.max(high,p.Position.Y)
 end
 local height=high-low
 if height<1e-5 then return end
 local function name(p) return p.Name:lower():gsub("[^a-z0-9]","") end
 local function base(p)
  local s=name(p)
  return s:match("foot%d*$") or s:match("hand%d*$") or s:match("paw%d*$") or s:match("hoof%d*$")
 end
 local chosen,original={},{}
 for _,l in ipairs(legs) do
  local p=l.js[#l.js].Part1
  original[p]=true
  local q=parent[p]
  -- A named toe after a load-bearing segment moves with that segment.
  if q and parent[q] and name(p):match("toes?%d*$") and (base(q) or name(q):match("legp?%d+$")) then
   p=q
  end
  chosen[p]=true
 end
 if #legs>=4 then
  local feet,branches={},{}
  for p in pairs(chosen) do
   if base(p) then table.insert(feet,p) end
   local q=parent[p]
   if q and parent[q] and children[q] and #children[q]>=2 and not children[p] then
    branches[q]=(branches[q] or 0)+1
   end
  end
  -- Require every selected leaf to belong to a complete, low fan.
  local fans,total={},0
  for q,n in pairs(branches) do
   if n==#children[q] and n>=2 and q.Position.Y<parent[q].Position.Y-.12*height then
    local flat=true
    for _,p in ipairs(children[q]) do
     if p.Position.Y>low+.12*height or p.Position.Y>=q.Position.Y then flat=false end
    end
    if flat then fans[q]=true total+=n end
   end
  end
  if total==#legs then chosen=fans end
  -- Reject root-level helper limbs with no vertical displacement.
  if #feet>=4 and #feet<#legs then
   for p in pairs(chosen) do
    local q=parent[p]
    if q and not base(p) and not children[p] and math.abs(q.Position.Y-p.Position.Y)<.01*height
       and p.Position.Y>low+.25*height and name(p):match("leg%d*$") then chosen[p]=nil end
   end
  end
 else
  -- A low ornament can precede the four articulated fans of a flat rig.
  local fans,ground={},{}
  for _,p in ipairs(parts) do
   local q=parent[p]
   if not q or count[p.Name]~=1 then continue end
   if children[p] and #children[p]>=2 and (base(p) or name(p):match("ankle%d*$")) then
    local flat=true
    for _,c in ipairs(children[p]) do
     if children[c] or c.Position.Y>p.Position.Y+.05*height then flat=false end
    end
    if flat then table.insert(fans,p) end
   end
   if not children[p] and p.Position.Y<=low+.06*height and q.Position.Y>p.Position.Y+.10*height then
    table.insert(ground,p)
   end
  end
  if #fans>=4 then
   chosen={}
   for _,p in ipairs(fans) do chosen[p]=true end
  elseif #ground>=4 then
   for _,p in ipairs(ground) do chosen[p]=true end
  else
   for _,p in ipairs(parts) do
    if not children[p] and parent[p] and name(p):match("leg%d*$") and p.Position.Y<=low+.1*height
       and parent[p].Position.Y>p.Position.Y+.12*height then chosen[p]=true end
   end
  end
 end
 local selected,n,changed={},0,false
 for p in pairs(chosen) do
  if count[p.Name]~=1 then return end
  if not original[p] then changed=true end
  selected[p.Name]=true n+=1
 end
 if n<4 or n%2~=0 or (not changed and n==#legs) then return end
 for _,builder in ipairs({recover,manual}) do
  local ok,a,b,c,d,e=pcall(builder,m,log,selected)
  if ok and #d==n and e[1]==e[2] then
   local valid=true
   for _,l in ipairs(d) do
    if l.span<=1e-6 or not selected[l.js[#l.js].Part1.Name] then valid=false end
   end
   if valid then log("RESOLVE",#legs,n) return a,b,c,d,e end
  end
 end
end

-- Cross-check supports against the lower limb chain and the other limbs.
local function refineEndpoints(m, log, legs)
 local parent,kids,names={},{},{}
 local lo,hi=math.huge,-math.huge
 for _,j in ipairs(m:GetDescendants()) do
  if not j:IsA("Motor6D") or not j.Enabled or not j.Part0 or not j.Part1 then continue end
  local a,p=j.Part0,j.Part1
  if p==a then log("SELFJOINT",p.Name) continue end
  if parent[p]==nil then parent[p]=a else parent[p]=false end
  kids[a]=kids[a] or {}
  table.insert(kids[a],p)
  names[p.Name]=(names[p.Name] or 0)+1
  lo=math.min(lo,p.Position.Y) hi=math.max(hi,p.Position.Y)
 end
 local height=hi-lo
 if height<1e-5 then return end
 local function norm(p) return (p.Name:lower():gsub("[^a-z0-9]","")) end
 local function foot(p)
  local n=norm(p):gsub("part$",""):gsub("%d+$","")
  return n:match("foot$") or n:match("paw$") or n:match("hoof$") or n:match("palm$")
 end
 local function low(p) return p.Position.Y<=lo+.18*height end
 local chosen,initial={},{}
 for _,l in ipairs(legs) do
  local p=l.js[#l.js].Part1
  initial[p]=true
  local child
  for _,c in ipairs(kids[p] or {}) do
   if parent[c] and low(c) and foot(c) and c.Position.Y<p.Position.Y-.025*height then
    if child then return end
    child=c
   end
  end
  chosen[child or p]=true
 end
 -- A complete low set of named supports can recover missing or elevated limbs.
 local ground,n,high={},0,0
 for p,q in pairs(parent) do
  if q and low(p) and foot(p) and q.Position.Y>p.Position.Y+.08*height then
   ground[p]=true n+=1
  end
 end
 for p in pairs(chosen) do if not low(p) then high+=1 end end
 if n>=4 and n%2==0 and (#legs==0 or (n==#legs and high>=2)) then chosen=ground end
 -- Sibling controls sometimes represent the same limb at two heights.
 for p in pairs(chosen) do
  local suffix=norm(p):match("^leg(.+)$")
  if suffix and not kids[p] then
   for _,q in ipairs(kids[parent[p]] or {}) do
    if chosen[q] and norm(q)=="foot"..suffix and q.Position.Y<p.Position.Y and low(q) then chosen[p]=nil end
   end
  end
 end
 -- On short encoded chains, use the same terminal depth as the opposite pair.
 local matched,promote=0,{}
 local function pad(p)
  local t=kids[p]
  return low(p) and t and #t==1 and not kids[t[1]] and low(t[1])
   and math.abs(t[1].Position.Y-p.Position.Y)<.035*height
 end
 for p in pairs(chosen) do
  if #norm(p)>3 then continue end
  if pad(p) then matched+=1
  elseif kids[p] and #kids[p]==1 and pad(kids[p][1]) and kids[p][1].Position.Y<p.Position.Y then
   promote[p]=kids[p][1]
  end
 end
 if matched>=2 then for p,c in pairs(promote) do chosen[p]=nil chosen[c]=true end end
 local selected,total,changed={},0,false
 for p in pairs(chosen) do
  if names[p.Name]~=1 then return end
  selected[p.Name]=true total+=1
  if not initial[p] then changed=true end
 end
 if total<4 or total%2~=0 or (not changed and total==#legs) then return end
 for _,builder in ipairs({recover,manual}) do
  local ok,a,b,c,d,e=pcall(builder,m,log,selected)
  if ok and #d==total and e[1]==e[2] then
   local valid=true
   for _,l in ipairs(d) do
    if l.span<=1e-6 or not selected[l.js[#l.js].Part1.Name] then valid=false end
   end
   if valid then log("REFINED",#legs,total) return a,b,c,d,e end
  end
 end
end

local function generate(m)
 local locking=true
 local function log() end
 local function attempt()
  local root,torso,spine,legs,count=infer(m,log)
  assert(count[1]==count[2] and #legs>0,"unbalanced")
  return root,torso,spine,legs,count
 end
 local ok,root,torso,spine,legs,count=pcall(attempt)
 local a,b,c,d,e=reconcile(m,log,ok,root,torso,spine,legs,count)
 if a then root,torso,spine,legs,count=a,b,c,d,e
 end
 local u,v,w,x,y=supportRefinement(m,log,(ok or a) and legs or nil)
 if u then root,torso,spine,legs,count=u,v,w,x,y
 elseif not ok and not a then
  local r,t,s,l,h=refineEndpoints(m,log,{})
  if not r then error(tostring(root)) end
  root,torso,spine,legs,count=r,t,s,l,h
 end
 local r,t,s,l,h=resolveSupports(m,log,legs)
 if r then root,torso,spine,legs,count=r,t,s,l,h end
 local rr,tt,ss,ll,hh=refineEndpoints(m,log,legs)
 if rr then root,torso,spine,legs,count=rr,tt,ss,ll,hh end
 local ids={}
 for _,l in ipairs(legs) do table.insert(ids,l.js[#l.js].Part1.Name) end
 log("PICKS",#legs,table.concat(ids,","))
 assert(count[1]==count[2] and #legs>0,"unbalanced")
 preparePlayback(m,root,legs,log)
 local animator=rigAnimator(m)
 if not animator then
  local ctl=m:FindFirstChildWhichIsA("AnimationController",true) or m:FindFirstChildWhichIsA("Humanoid",true) or Instance.new("AnimationController",m)
  animator=Instance.new("Animator",ctl)
  log("ADD_ANIMATOR")
 end
 local inactive,active,byName={},{},{}
 for _,l in ipairs(legs) do for _,j in ipairs(l.js) do active[typeof(j)=="table" and j.motor or j]=j end end
 for _,j in ipairs(m:GetDescendants()) do
  if j:IsA("Motor6D") then
   if not active[j] then inactive[j]=j.Transform end
   if active[j] then
    local edge=active[j]
    assert(not byName[edge.Part1.Name],"ambiguous pose")
    byName[edge.Part1.Name]=edge
   end
  end
 end
 local seq=Instance.new("KeyframeSequence")
 seq.Name="StrideWalk" seq.Loop=true
 local function pose(parent,p,cf)
  local x=Instance.new("Pose") x.Name=p.Name x.CFrame=cf x.Parent=parent return x
 end
 local t=os.clock()
 local goals={}
 local step=0
 for _,l in ipairs(legs) do step+=l.span end
 step=step/#legs*.13
 if locking then step=plan(legs,step,log) end
 local travel=-legs[1].forward*step
 local motion=balance(m,legs,travel,log)
 if motion then
  for _,j in ipairs(motion.tail) do
   assert(not byName[j.Part1.Name])
   byName[j.Part1.Name]=j
   inactive[j]=nil
  end
 end
 log("STEP",step,travel.X,travel.Z)
 local origin=m:GetPivot()
 local shift=Vector3.zero
 local world={}
 for _,l in ipairs(legs) do log("PHASE",l.js[#l.js].Part1.Name,l.phase,l.span) end
 for f=0,30 do
  local k=Instance.new("Keyframe") k.Time=f/30 k.Parent=seq
  local base=pose(k,root,CFrame.identity)
  local trunk={[root]=base}
  goals[f]={}
  for _,l in ipairs(legs) do
   local phase=2*math.pi*(f%30)/30+l.phase*math.pi
   local goal=l.tip+(Vector3.yAxis*.105*math.max(0,math.sin(phase))^2+l.forward*.065*math.cos(phase))*l.span
   local reach=goal-l.p[1]
   if #l.js==1 then
    -- Rigid links cannot shorten. Preserve swing height and fore-aft
    -- stride whenever the remaining lateral component is feasible.
    local side=l.forward:Cross(Vector3.yAxis)
    local plane=reach-side*reach:Dot(side)
    local remaining=l.span*l.span-plane:Dot(plane)
    local sign=(l.tip-l.p[1]):Dot(side)<0 and -1 or 1
    local fixed=remaining>=0 and plane+side*sign*math.sqrt(remaining) or reach.Unit*l.span
    goal=l.p[1]+fixed
    l.adjust=math.max(l.adjust or 0,(fixed-reach).Magnitude/l.span)
   elseif reach.Magnitude>l.span then
    goal=l.p[1]+reach.Unit*l.span
   end
   if locking then goal=planted(l,f,step,.105*l.span) end
   goals[f][l]=goal
   local result=solve(l,motion and goal-motion.shift(f) or goal)
   local parent=base
   if l.base and l.base~=root then
    trunk[l.base]=trunk[l.base] or pose(k,l.base,CFrame.identity)
    parent=trunk[l.base]
   end
   for _,joint in ipairs(l.path) do
    local part=joint.Part1
    trunk[part]=trunk[part] or pose(parent,part,CFrame.identity)
    parent=trunk[part]
   end
   for _,j in ipairs(l.js) do parent=pose(parent,j.Part1,result[j]) end
  end
  if motion then
   local parent=trunk[motion.trunk] or base
   for k2,j in ipairs(motion.tail) do parent=pose(parent,j.Part1,motion.bend(j,k2,f)) end
  end
 end
 local elapsed=os.clock()-t
 local frames=seq:GetKeyframes()
 table.sort(frames,function(a,b)return a.Time<b.Time end)
 log("CLIP",#frames,elapsed)
 -- Preview exactly the in-place clip. Travel is a separate controller input.
 seq:SetAttribute("StudsPerCycle",travel.Magnitude*2)
 seq:SetAttribute("LegCount",#legs)
 local tracks={}
 for i,key in ipairs(frames) do
  local transforms={}
  for _,p in ipairs(key:GetDescendants()) do
   if p:IsA("Pose") then
    local edge=byName[p.Name]
    if typeof(edge)=="table" then
     assert(not edge.rev,"Reversed joint requires rig repair")
     transforms[edge.motor]=p.CFrame
    elseif edge then transforms[edge]=p.CFrame end
   end
  end
  tracks[i]=transforms
 end
 local function show(i)
  for j,cf in pairs(tracks[i]) do j.Transform=cf end
  animator:StepAnimations(0)
 end
 return seq,show,ids
end
return generate
