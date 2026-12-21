-- Run with chooseTorso from Engine.luau in lexical scope.
local function part(name,width)
 return {Size={X=width or 1,Y=1,Z=1},GetFullName=function() return name end}
end
local function choose(edges, fallback)
 local children,parents={},{}
 for _,edge in ipairs(edges) do
  local a,b=edge[1],edge[2]
  local j={Part0=a,Part1=b}
  children[a]=children[a] or {}
  parents[b]=parents[b] or {}
  table.insert(children[a],j)
  table.insert(parents[b],j)
 end
 return chooseTorso(children,parents,fallback)
end
for i=1,30 do
 local a,b=part("outer",10),part("inner")
 local c,d,e=part("c"),part("d"),part("e")
 local x,y,z=part("x"),part("y"),part("z")
 local edges={{a,b},{a,c},{b,d},{b,e},{c,x},{d,y},{e,z}}
 for n=1,i do table.insert(edges,table.remove(edges,1)) end
 -- Both score two. The inner branch has shorter total path length.
 assert(choose(edges,true)==b)
 table.insert(edges,{a,d})
 assert(choose(edges,true)==a)
 local leaves={{a,c},{a,d},{a,e}}
 assert(choose(leaves,true)==nil)
 table.insert(leaves,{a,x})
 local _,score=choose(leaves,false)
 assert(score<2 and choose(leaves,true)==a)
 local function symmetric(left,right)
  return choose({{left,c},{left,d},{left,e},{left,x},{right,c},{right,d},{right,e},{right,x}},true)
 end
 assert(symmetric(b,a)==a)
 assert(symmetric(y,z)==y)
 local ok,err=pcall(symmetric,y,part("y"))
 assert(not ok and string.find(err,"ambiguous central branch"))
 local cyc=choose({{a,b},{b,a},{a,c},{b,d},{c,x},{d,y}},true)
 assert(cyc==a)
end
