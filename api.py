import os
import random
import threading
import time
from flask import Flask, jsonify, render_template_string, request

app = Flask(__name__)

# ─── Shared In-Memory 3D World State ─────────────────────────────
MAX_CUBES = 120
lock = threading.Lock()
world_version = 1
cubes = [
    {"id": 1, "x": 0.0, "y": 0.0, "z": 0.0, "size": 1.2, "color": [0.22, 0.74, 0.97]},
    {"id": 2, "x": 2.2, "y": 0.5, "z": -1.2, "size": 0.8, "color": [0.96, 0.36, 0.58]},
    {"id": 3, "x": -2.0, "y": -0.4, "z": 1.4, "size": 0.9, "color": [0.35, 0.92, 0.58]},
]
next_id = 4

PALETTE = [
    [0.22, 0.74, 0.97],
    [0.96, 0.36, 0.58],
    [0.35, 0.92, 0.58],
    [0.98, 0.75, 0.14],
    [0.65, 0.55, 0.98],
    [0.98, 0.45, 0.25],
]

HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Shared 3D WebGL Cubes</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: #050508; color: #f0f0f5; font-family: system-ui, sans-serif; overflow: hidden; }
  canvas { display: block; width: 100vw; height: 100vh; cursor: grab; }
  canvas:active { cursor: grabbing; }
  .hud {
    position: fixed; top: 16px; left: 16px;
    background: rgba(12, 12, 18, 0.8); backdrop-filter: blur(8px);
    border: 1px solid #262633; border-radius: 10px;
    padding: 12px 14px; display: flex; flex-direction: column; gap: 8px;
    max-width: 240px;
  }
  .hud h1 { font-size: 14px; font-weight: 700; letter-spacing: -0.2px; }
  .hud p { font-size: 12px; color: #9a9ab0; }
  .row { display: flex; gap: 8px; }
  button {
    flex: 1; padding: 7px 10px; border-radius: 6px; border: 1px solid #353548;
    background: #ffffff; color: #050508; font-weight: 600; font-size: 12px; cursor: pointer;
  }
  button.secondary { background: transparent; color: #d0d0e0; }
  button:hover { opacity: 0.9; }
</style>
</head>
<body>
<canvas id="glcanvas"></canvas>
<div class="hud">
  <h1>Shared 3D Cube World</h1>
  <p>Drag to orbit &middot; Scroll to zoom &middot; Live synced</p>
  <p id="stats">Cubes: 0</p>
  <div class="row">
    <button onclick="spawnCube()">Spawn Cube</button>
    <button class="secondary" onclick="clearCubes()">Clear</button>
  </div>
</div>

<script>
const canvas = document.getElementById("glcanvas");
const gl = canvas.getContext("webgl");
if (!gl) alert("WebGL is not supported in this browser.");

function resize() {
  canvas.width = window.innerWidth * devicePixelRatio;
  canvas.height = window.innerHeight * devicePixelRatio;
  gl.viewport(0, 0, canvas.width, canvas.height);
}
window.addEventListener("resize", resize);
resize();

const vsSource = `
  attribute vec3 aPos;
  attribute vec3 aNormal;
  uniform mat4 uProj;
  uniform mat4 uView;
  uniform vec3 uOffset;
  uniform float uScale;
  varying vec3 vNormal;
  void main() {
    vec4 worldPos = vec4(aPos * uScale + uOffset, 1.0);
    gl_Position = uProj * uView * worldPos;
    vNormal = aNormal;
  }
`;
const fsSource = `
  precision mediump float;
  uniform vec3 uColor;
  varying vec3 vNormal;
  void main() {
    vec3 lightDir = normalize(vec3(0.6, 0.9, 0.7));
    float diff = max(dot(normalize(vNormal), lightDir), 0.25);
    gl_FragColor = vec4(uColor * diff, 1.0);
  }
`;

function compile(type, src) {
  const s = gl.createShader(type);
  gl.shaderSource(s, src);
  gl.compileShader(s);
  return s;
}
const prog = gl.createProgram();
gl.attachShader(prog, compile(gl.VERTEX_SHADER, vsSource));
gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, fsSource));
gl.linkProgram(prog);
gl.useProgram(prog);

// Unit cube vertices (position + normal)
const verts = new Float32Array([
  // Front
  -0.5,-0.5, 0.5,  0,0,1,   0.5,-0.5, 0.5,  0,0,1,   0.5, 0.5, 0.5,  0,0,1,
  -0.5,-0.5, 0.5,  0,0,1,   0.5, 0.5, 0.5,  0,0,1,  -0.5, 0.5, 0.5,  0,0,1,
  // Back
  -0.5,-0.5,-0.5,  0,0,-1, -0.5, 0.5,-0.5,  0,0,-1,  0.5, 0.5,-0.5,  0,0,-1,
  -0.5,-0.5,-0.5,  0,0,-1,  0.5, 0.5,-0.5,  0,0,-1,  0.5,-0.5,-0.5,  0,0,-1,
  // Top
  -0.5, 0.5,-0.5,  0,1,0,  -0.5, 0.5, 0.5,  0,1,0,   0.5, 0.5, 0.5,  0,1,0,
  -0.5, 0.5,-0.5,  0,1,0,   0.5, 0.5, 0.5,  0,1,0,   0.5, 0.5,-0.5,  0,1,0,
  // Bottom
  -0.5,-0.5,-0.5,  0,-1,0,  0.5,-0.5,-0.5,  0,-1,0,  0.5,-0.5, 0.5,  0,-1,0,
  -0.5,-0.5,-0.5,  0,-1,0,  0.5,-0.5, 0.5,  0,-1,0, -0.5,-0.5, 0.5,  0,-1,0,
  // Right
   0.5,-0.5,-0.5,  1,0,0,   0.5, 0.5,-0.5,  1,0,0,   0.5, 0.5, 0.5,  1,0,0,
   0.5,-0.5,-0.5,  1,0,0,   0.5, 0.5, 0.5,  1,0,0,   0.5,-0.5, 0.5,  1,0,0,
  // Left
  -0.5,-0.5,-0.5, -1,0,0,  -0.5,-0.5, 0.5, -1,0,0,  -0.5, 0.5, 0.5, -1,0,0,
  -0.5,-0.5,-0.5, -1,0,0,  -0.5, 0.5, 0.5, -1,0,0,  -0.5, 0.5,-0.5, -1,0,0,
]);

const buf = gl.createBuffer();
gl.bindBuffer(gl.ARRAY_BUFFER, buf);
gl.bufferData(gl.ARRAY_BUFFER, verts, gl.STATIC_DRAW);

const aPos = gl.getAttribLocation(prog, "aPos");
const aNormal = gl.getAttribLocation(prog, "aNormal");
gl.enableVertexAttribArray(aPos);
gl.vertexAttribPointer(aPos, 3, gl.FLOAT, false, 24, 0);
gl.enableVertexAttribArray(aNormal);
gl.vertexAttribPointer(aNormal, 3, gl.FLOAT, false, 24, 12);

const uProj = gl.getUniformLocation(prog, "uProj");
const uView = gl.getUniformLocation(prog, "uView");
const uOffset = gl.getUniformLocation(prog, "uOffset");
const uScale = gl.getUniformLocation(prog, "uScale");
const uColor = gl.getUniformLocation(prog, "uColor");

function perspective(fov, aspect, near, far) {
  const f = 1 / Math.tan(fov / 2);
  const nf = 1 / (near - far);
  return new Float32Array([
    f / aspect, 0, 0, 0,
    0, f, 0, 0,
    0, 0, (far + near) * nf, -1,
    0, 0, 2 * far * near * nf, 0,
  ]);
}

function lookAt(eye, target, up) {
  const z = normalize([eye[0]-target[0], eye[1]-target[1], eye[2]-target[2]]);
  const x = normalize(cross(up, z));
  const y = cross(z, x);
  return new Float32Array([
    x[0], y[0], z[0], 0,
    x[1], y[1], z[1], 0,
    x[2], y[2], z[2], 0,
    -dot(x,eye), -dot(y,eye), -dot(z,eye), 1,
  ]);
}
const normalize = v => { const l = Math.hypot(...v); return v.map(n => n / l); };
const cross = (a,b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
const dot = (a,b) => a[0]*b[0]+a[1]*b[1]+a[2]*b[2];

let yaw = 0.6, pitch = 0.4, dist = 10, dragging = false, lastX = 0, lastY = 0;
canvas.addEventListener("pointerdown", e => { dragging = true; lastX = e.clientX; lastY = e.clientY; });
window.addEventListener("pointerup", () => dragging = false);
window.addEventListener("pointermove", e => {
  if (!dragging) return;
  yaw -= (e.clientX - lastX) * 0.008;
  pitch = Math.max(-1.4, Math.min(1.4, pitch + (e.clientY - lastY) * 0.008));
  lastX = e.clientX; lastY = e.clientY;
});
canvas.addEventListener("wheel", e => {
  dist = Math.max(3, Math.min(30, dist + e.deltaY * 0.01));
});

let cubeList = [];
let knownVersion = 0;

async function syncWorld() {
  try {
    const res = await fetch("/api/world");
    const data = await res.json();
    if (data.version !== knownVersion) {
      knownVersion = data.version;
      cubeList = data.cubes;
      document.getElementById("stats").innerText = `Cubes: ${cubeList.length}`;
    }
  } catch (e) {}
}
setInterval(syncWorld, 1500);
syncWorld();

async function spawnCube() {
  await fetch("/api/cubes", { method: "POST" });
  syncWorld();
}
async function clearCubes() {
  await fetch("/api/cubes", { method: "DELETE" });
  syncWorld();
}

gl.enable(gl.DEPTH_TEST);
function render(t) {
  gl.clearColor(0.02, 0.02, 0.03, 1.0);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);

  const eye = [
    dist * Math.cos(pitch) * Math.sin(yaw + t * 0.00015),
    dist * Math.sin(pitch),
    dist * Math.cos(pitch) * Math.cos(yaw + t * 0.00015),
  ];
  gl.uniformMatrix4fv(uProj, false, perspective(Math.PI / 3, canvas.width / canvas.height, 0.1, 100));
  gl.uniformMatrix4fv(uView, false, lookAt(eye, [0, 0, 0], [0, 1, 0]));

  for (const c of cubeList) {
    gl.uniform3f(uOffset, c.x, c.y + Math.sin(t * 0.002 + c.id) * 0.15, c.z);
    gl.uniform1f(uScale, c.size);
    gl.uniform3f(uColor, c.color[0], c.color[1], c.color[2]);
    gl.drawArrays(gl.TRIANGLES, 0, 36);
  }
  requestAnimationFrame(render);
}
requestAnimationFrame(render);
</script>
</body>
</html>
"""

@app.route("/")
def index():
    return render_template_string(HTML)

@app.route("/api/world")
def get_world():
    with lock:
        return jsonify({"version": world_version, "cubes": cubes})

@app.route("/api/cubes", methods=["POST"])
def add_cube():
    global next_id, world_version
    with lock:
        if len(cubes) >= MAX_CUBES:
            cubes.pop(0)
        cubes.append({
            "id": next_id,
            "x": round(random.uniform(-4.5, 4.5), 2),
            "y": round(random.uniform(-2.5, 2.5), 2),
            "z": round(random.uniform(-4.5, 4.5), 2),
            "size": round(random.uniform(0.5, 1.3), 2),
            "color": random.choice(PALETTE),
        })
        next_id += 1
        world_version += 1
    return jsonify({"ok": True, "version": world_version})

@app.route("/api/cubes", methods=["DELETE"])
def reset_cubes():
    global world_version
    with lock:
        cubes.clear()
        world_version += 1
    return jsonify({"ok": True, "version": world_version})

if __name__ == "__main__":
    port = int(os.environ.get("SERVER_PORT", os.environ.get("PORT", 9021)))
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
