// One shader for everything that receives light: sails, scrim, fabrics, structure, riser, ground.
// Each fixture is a soft-edged spot (or an all-round tube); each projector throws its tile of the
// video canvas from its lens, blocked by whatever stands between it and the surface (a distance
// map rendered from the projector).

import * as THREE from 'three';

export const MAX_LIGHTS = 64;
export const MAX_PROJ = 3;

export function createSharedUniforms() {
  const arr = (n, f) => Array.from({ length: n }, f);
  return {
    uLightCount: { value: 0 },
    uLightPos: { value: arr(MAX_LIGHTS, () => new THREE.Vector3()) },
    uLightDir: { value: arr(MAX_LIGHTS, () => new THREE.Vector3(0, 1, 0)) },
    uLightCol: { value: arr(MAX_LIGHTS, () => new THREE.Vector3()) },
    uLightCone: { value: arr(MAX_LIGHTS, () => new THREE.Vector2(-1, -1)) },
    uAmbient: { value: new THREE.Vector3(0.012, 0.012, 0.016) },
    uProjCount: { value: 0 },
    uProjVP: { value: arr(MAX_PROJ, () => new THREE.Matrix4()) },
    uProjPos: { value: arr(MAX_PROJ, () => new THREE.Vector3()) },
    uProjTile: { value: arr(MAX_PROJ, () => new THREE.Vector4(0, 0, 1, 1)) },
    uProjGain: { value: [0, 0, 0] },
    uProjTan: { value: arr(MAX_PROJ, () => new THREE.Vector2(1, 1)) },
    uProjDist0: { value: null },
    uProjDist1: { value: null },
    uProjDist2: { value: null },
    uCanvas: { value: null },
    uHasCanvas: { value: 0 },
    uTime: { value: 0 },
  };
}

const vertex = /* glsl */ `
  attribute float edge;
  varying vec3 vWorld;
  varying vec3 vNormal;
  varying float vEdge;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    vNormal = normalize(mat3(modelMatrix) * normal);
    vEdge = edge;
    gl_Position = projectionMatrix * viewMatrix * w;
  }
`;

const fragment = /* glsl */ `
  #define MAX_LIGHTS ${MAX_LIGHTS}
  uniform int uLightCount;
  uniform vec3 uLightPos[MAX_LIGHTS];
  uniform vec3 uLightDir[MAX_LIGHTS];
  uniform vec3 uLightCol[MAX_LIGHTS];
  uniform vec2 uLightCone[MAX_LIGHTS];
  uniform vec3 uAmbient;
  uniform int uProjCount;
  uniform mat4 uProjVP[3];
  uniform vec3 uProjPos[3];
  uniform vec4 uProjTile[3];
  uniform float uProjGain[3];
  uniform vec2 uProjTan[3];
  uniform sampler2D uProjDist0;
  uniform sampler2D uProjDist1;
  uniform sampler2D uProjDist2;
  uniform sampler2D uCanvas;
  uniform float uHasCanvas;

  uniform vec3 uAlbedo;
  uniform vec3 uEmissive;
  uniform vec3 uReceive;      // which projectors this surface takes (1 = yes)
  uniform float uTwoSided;    // fabric: light from either side (spandex and gauze pass light)
  uniform float uMode;        // 0 opaque, 1 additive gauze
  uniform float uEdgeGlow;    // sails: brighter along the curved edge
  uniform float uOpacity;

  varying vec3 vWorld;
  varying vec3 vNormal;
  varying float vEdge;

  float projDist(int i, vec2 uv) {
    if (i == 0) return texture2D(uProjDist0, uv).r;
    if (i == 1) return texture2D(uProjDist1, uv).r;
    return texture2D(uProjDist2, uv).r;
  }

  void main() {
    vec3 N = normalize(vNormal);
    vec3 light = uAmbient;
    for (int i = 0; i < MAX_LIGHTS; i++) {
      if (i >= uLightCount) break;
      vec3 Lv = uLightPos[i] - vWorld;
      float d2 = dot(Lv, Lv);
      vec3 L = Lv * inversesqrt(d2);
      float cd = dot(-L, uLightDir[i]);
      float cone = uLightCone[i].x <= -0.99 ? 1.0 : smoothstep(uLightCone[i].x, uLightCone[i].y, cd);
      if (cone <= 0.0) continue;
      float ndl = dot(N, L);
      ndl = uTwoSided > 0.5 ? abs(ndl) * (ndl > 0.0 ? 1.0 : 0.75) : max(ndl, 0.0);
      light += uLightCol[i] * (cone * ndl / (d2 + 0.25));
    }

    vec3 proj = vec3(0.0);
    if (uHasCanvas > 0.5) {
      for (int i = 0; i < 3; i++) {
        if (i >= uProjCount) break;
        if (uReceive[i] < 0.5 || uProjGain[i] <= 0.0) continue;
        vec4 c = uProjVP[i] * vec4(vWorld, 1.0);
        if (c.w <= 0.0) continue;
        vec3 ndc = c.xyz / c.w;
        if (abs(ndc.x) > 1.0 || abs(ndc.y) > 1.0) continue;
        vec2 uv = ndc.xy * 0.5 + 0.5;
        float dist = distance(vWorld, uProjPos[i]);
        if (dist > projDist(i, uv) + 0.08) continue;           // something is in the way
        vec3 Lp = normalize(uProjPos[i] - vWorld);
        float ndl = abs(dot(N, Lp));
        vec2 tile = uProjTile[i].xy + uv * uProjTile[i].zw;
        vec3 img = texture2D(uCanvas, tile).rgb;
        // image area grows with distance: brightness falls with 1/d^2 for a fixed lens
        float area = 4.0 * dist * dist * uProjTan[i].x * uProjTan[i].y;
        proj += img * uProjGain[i] * ndl * (80.0 / max(area, 1.0));
      }
    }

    float edgeBoost = 1.0 + uEdgeGlow * (1.0 - smoothstep(0.0, 0.12, 1.0 - vEdge));
    vec3 col = uAlbedo * (light + proj) * edgeBoost + uEmissive;
    if (uMode > 0.5) {
      // gauze: what is lit glows; what is dark disappears
      float a = clamp(uOpacity + dot(col, vec3(0.3)), 0.0, 1.0);
      gl_FragColor = vec4(col, a);
    } else {
      gl_FragColor = vec4(col, uOpacity);
    }
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

export function surfaceMaterial(shared, opts = {}) {
  const m = new THREE.ShaderMaterial({
    uniforms: {
      ...shared,
      uAlbedo: { value: new THREE.Color(opts.albedo ?? 0x777777) },
      uEmissive: { value: new THREE.Color(opts.emissive ?? 0x000000) },
      uReceive: { value: new THREE.Vector3(...(opts.receive || [0, 0, 0])) },
      uTwoSided: { value: opts.twoSided ? 1 : 0 },
      uMode: { value: opts.gauze ? 1 : 0 },
      uEdgeGlow: { value: opts.edgeGlow ?? 0 },
      uOpacity: { value: opts.opacity ?? 1 },
    },
    vertexShader: vertex,
    fragmentShader: fragment,
    side: opts.twoSided ? THREE.DoubleSide : THREE.FrontSide,
    transparent: !!opts.gauze || (opts.opacity ?? 1) < 1,
    depthWrite: !opts.gauze,
  });
  m.userData.surface = true;
  return m;
}

// Distance-from-projector pass: R = distance from the lens to the nearest surface.
export function distanceMaterial(projPos) {
  return new THREE.ShaderMaterial({
    uniforms: { uFrom: { value: projPos } },
    vertexShader: `varying vec3 vW; void main(){ vec4 w = modelMatrix*vec4(position,1.0); vW = w.xyz; gl_Position = projectionMatrix*viewMatrix*w; }`,
    fragmentShader: `uniform vec3 uFrom; varying vec3 vW; void main(){ gl_FragColor = vec4(distance(vW,uFrom),0.0,0.0,1.0); }`,
    side: THREE.DoubleSide,
  });
}

// Every geometry the shader uses needs an "edge" attribute; 1 = interior (no edge glow).
export function ensureEdge(geom, value = 1) {
  if (!geom.getAttribute('edge')) {
    const n = geom.getAttribute('position').count;
    geom.setAttribute('edge', new THREE.BufferAttribute(new Float32Array(n).fill(value), 1));
  }
  return geom;
}
