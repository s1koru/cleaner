const vertex = `
attribute vec3 position;
attribute vec3 normal;
uniform vec2 fit;
uniform vec2 turn;
uniform vec3 pivot;
uniform vec2 partTurn;
uniform float blink;
uniform float hop;
varying vec3 lightNormal;
vec3 rotateZ(vec3 v, vec2 r) {
  return vec3(r.x*v.x-r.y*v.y, r.y*v.x+r.x*v.y, v.z);
}
vec3 rotateY(vec3 v, vec2 r) {
  return vec3(r.x*v.x+r.y*v.z, v.y, r.x*v.z-r.y*v.x);
}
void main() {
  vec3 p = position / .27;
  p.y = 1.173 + (p.y - 1.173) * blink;
  p = rotateY(rotateZ(p - pivot, partTurn) + pivot, turn);
  lightNormal = rotateY(rotateZ(normal, partTurn), turn);
  gl_Position = vec4(p.x * fit.x,
    ((p.y + hop - .87) * .991 - p.z * .135) * fit.y,
    -p.z * .38 - (p.y - .87) * .052, 1.0);
}
`

const fragment = `
precision mediump float;
uniform vec3 color;
varying vec3 lightNormal;
void main() {
  vec3 n = normalize(lightNormal);
  float key = max(0.0, dot(n, normalize(vec3(-.45,.8,.47))));
  float bounce = max(0.0, dot(n, normalize(vec3(.5,.1,.8))));
  vec3 shade = vec3(.49,.46,.43) + key * vec3(.54,.51,.46) + bounce * vec3(.10,.13,.16);
  gl_FragColor = vec4(pow(clamp(color * shade, 0., 1.), vec3(1.0/2.2)), 1.);
}
`

type Glb = {
  bufferViews: { byteOffset: number, byteLength: number }[]
  accessors: { bufferView: number, count: number }[]
  meshes: { name: string, primitives: { indices: number, material: number,
    attributes: { POSITION: number, NORMAL: number } }[] }[]
  materials: { pbrMetallicRoughness: { baseColorFactor: number[] } }[]
}
type Frame = { yaw: number, pose: 'idle' | 'pet' | 'play' | 'cheer', progress: number, blink: number }

export async function loadMel(canvas: HTMLCanvasElement, signal: AbortSignal) {
  const response = await fetch('/mel.glb', { signal })
  if (!response.ok) throw Error('Model unavailable')
  const bytes = await response.arrayBuffer()
  if (signal.aborted) throw DOMException('Aborted', 'AbortError')
  const data = new DataView(bytes)
  const jsonLength = data.getUint32(12, true)
  if (data.getUint32(0, true) !== 0x46546c67 || data.getUint32(4, true) !== 2 ||
      data.getUint32(16, true) !== 0x4e4f534a || data.getUint32(jsonLength + 24, true) !== 0x004e4942) {
    throw Error('Incorrect GLB')
  }
  const model: Glb = JSON.parse(new TextDecoder().decode(new Uint8Array(bytes, 20, jsonLength)))
  const gl = canvas.getContext('webgl', { alpha: true, antialias: true, powerPreference: 'low-power' })
  if (!gl) throw Error('WebGL unavailable')

  function shader(type: number, code: string) {
    const result = gl!.createShader(type)!
    gl!.shaderSource(result, code)
    gl!.compileShader(result)
    if (!gl!.getShaderParameter(result, gl!.COMPILE_STATUS)) throw Error(gl!.getShaderInfoLog(result) || 'Shader error')
    return result
  }

  const program = gl.createProgram()!
  const shaders = [shader(gl.VERTEX_SHADER, vertex), shader(gl.FRAGMENT_SHADER, fragment)]
  shaders.forEach(item => gl.attachShader(program, item))
  gl.linkProgram(program)
  shaders.forEach(item => gl.deleteShader(item))
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error('Shader link error')
  gl.useProgram(program)
  const positions = gl.getAttribLocation(program, 'position')
  const normals = gl.getAttribLocation(program, 'normal')
  gl.enableVertexAttribArray(positions)
  gl.enableVertexAttribArray(normals)
  const uniforms = Object.fromEntries(['fit', 'turn', 'pivot', 'partTurn', 'blink', 'hop', 'color']
    .map(name => [name, gl.getUniformLocation(program, name)]))

  const buffers: WebGLBuffer[] = []
  function upload(accessor: number, target: number) {
    const view = model.bufferViews[model.accessors[accessor].bufferView]
    const buffer = gl!.createBuffer()!
    buffers.push(buffer)
    gl!.bindBuffer(target, buffer)
    gl!.bufferData(target, new Uint8Array(bytes, jsonLength + 28 + view.byteOffset, view.byteLength), gl!.STATIC_DRAW)
    return buffer
  }
  const surfaces = model.meshes.flatMap(mesh => mesh.primitives.map(primitive => ({
    part: mesh.name,
    position: upload(primitive.attributes.POSITION, gl.ARRAY_BUFFER),
    normal: upload(primitive.attributes.NORMAL, gl.ARRAY_BUFFER),
    indices: upload(primitive.indices, gl.ELEMENT_ARRAY_BUFFER),
    length: model.accessors[primitive.indices].count,
    color: model.materials[primitive.material].pbrMetallicRoughness.baseColorFactor.slice(0, 3),
  })))
  gl.enable(gl.DEPTH_TEST)
  gl.clearColor(0, 0, 0, 0)

  return {
    draw({ yaw, pose, progress, blink }: Frame) {
      const pixelRatio = Math.min(window.devicePixelRatio || 1, 2)
      const width = Math.max(1, Math.floor(canvas.clientWidth * pixelRatio))
      const height = Math.max(1, Math.floor(canvas.clientHeight * pixelRatio))
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width
        canvas.height = height
      }
      gl!.viewport(0, 0, width, height)
      gl!.clear(gl!.COLOR_BUFFER_BIT | gl!.DEPTH_BUFFER_BIT)
      const pulse = Math.sin(Math.PI * progress)
      const head = pose === 'pet' ? .19 * pulse : pose === 'play' ? -.17 * pulse : .065 * pulse
      gl!.uniform2f(uniforms.fit, 1.01 * Math.min(1.24, height / width), 1.01)
      gl!.uniform2f(uniforms.turn, Math.cos(yaw), Math.sin(yaw))
      gl!.uniform1f(uniforms.hop, pose === 'cheer' ? .12 * pulse : 0)
      for (const surface of surfaces) {
        const isHead = surface.part === 'head' || surface.part === 'eyes'
        const angle = isHead ? head : surface.part === 'tail' ? -.18 * pulse :
          surface.part === 'paw' && pose === 'play' ? -.55 * pulse : 0
        const pivot = isHead ? [0, 1.10, .13] : surface.part === 'paw' ? [.18, .41, .31] : [.32, .26, -.30]
        gl!.uniform3fv(uniforms.pivot, pivot)
        gl!.uniform2f(uniforms.partTurn, Math.cos(angle), Math.sin(angle))
        gl!.uniform1f(uniforms.blink, surface.part === 'eyes' ? blink : 1)
        gl!.uniform3fv(uniforms.color, surface.color)
        gl!.bindBuffer(gl!.ARRAY_BUFFER, surface.position)
        gl!.vertexAttribPointer(positions, 3, gl!.FLOAT, false, 0, 0)
        gl!.bindBuffer(gl!.ARRAY_BUFFER, surface.normal)
        gl!.vertexAttribPointer(normals, 3, gl!.FLOAT, false, 0, 0)
        gl!.bindBuffer(gl!.ELEMENT_ARRAY_BUFFER, surface.indices)
        gl!.drawElements(gl!.TRIANGLES, surface.length, gl!.UNSIGNED_SHORT, 0)
      }
    },
    destroy() {
      buffers.forEach(buffer => gl.deleteBuffer(buffer))
      gl.deleteProgram(program)
    },
  }
}
