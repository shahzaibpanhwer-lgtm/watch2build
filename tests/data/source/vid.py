# scroll + edit + second file, with a known answer for every moment
import json,subprocess,sys
js=open("server.js.txt").read();py=open("app.py.txt").read()
v2=js.replace("const port = process.env.PORT || 3000;","const port = process.env.PORT || 8080;").replace("app.use(cors());","app.use(cors());\napp.use(helmet());").replace('const cors = require("cors");','const cors = require("cors");\nconst helmet = require("helmet");')
B=dict(file="server.js",lang="javascript",size=18,theme="dark",term="$ node server.js\nServer running at http://localhost:3000")
E="$ node server.js\nError: listen EADDRINUSE: address already in use :::3000"
S=[(dict(B,code=js,top=0),4),(dict(B,code=js,top=9),3),(dict(B,code=js,top=20),3),(dict(B,code=js,top=36),4),(dict(B,code=js,top=36,term=E),3),
(dict(B,code=py,file="app.py",lang="python",top=0,font="fira-code"),4),(dict(B,code=py,file="app.py",lang="python",top=30,font="fira-code"),4),
(dict(B,code=v2,top=0),5),(dict(B,code=v2,top=20),3)]
for i,(s,_) in enumerate(S):s["name"]=f"v{i:02d}"
json.dump([s for s,_ in S],open("v.json","w"));subprocess.run(["node","shot.js","vid","v.json"],check=True)
open("vid/l.txt","w").write("".join(f"file 'v{i:02d}.png'\nduration {d}\n" for i,(_,d) in enumerate(S))+f"file 'v{len(S)-1:02d}.png'\n")
subprocess.run("ffmpeg -v error -y -f concat -safe 0 -i vid/l.txt -r 30 -c:v libx264 -preset veryfast -crf 25 -pix_fmt yuv420p t5.mp4",shell=True,check=True)
open("v1.js","w").write(js);open("v2.js","w").write(v2);open("app.py.out","w").write(py)
