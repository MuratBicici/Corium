#version 440
// The bar's strip filling and emptying: from every capsule outwards, with a restless edge that glows, until the gaps are closed.
// Compiled into strip.qsb by .github/workflows/shader.yml, with Qt's qsb tool:
//   pyside6-qsb --glsl "100 es,120,150" --hlsl 50 --msl 12 -o strip.qsb strip.frag
// The uniforms keep the names of the gallery's first version: t (how full), isik (the light running along the bottom), tohum (seed),
// zemin (ground), vurgu and vurgu2 (accents), boyut (size), dikey (the capsules' top and bottom), k1 and k2 (their left and right edges).

layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float t;
    float isik;
    float tohum;
    vec4 zemin;
    vec4 vurgu;
    vec4 vurgu2;
    vec2 boyut;
    vec2 dikey;
    vec4 k1;
    vec4 k2;
};

// How far a point is from a capsule, and how far the capsule has to reach on this side: half the gap to its neighbour. The gaps are
// seldom equal, so the reach changes gradually along the capsule: when it jumped in the middle, the strip was cut straight through there.
vec2 capsule(vec2 p, vec2 k, float left, float right) {
    float half_height = (dikey.y - dikey.x) * 0.5;
    float r = min(half_height, 17.0);
    vec2 q = abs(p - vec2((k.x + k.y) * 0.5, (dikey.x + dikey.y) * 0.5)) - vec2((k.y - k.x) * 0.5, half_height) + vec2(r);
    float d = length(max(q, vec2(0.0))) + min(max(q.x, q.y), 0.0) - r;
    return vec2(d, mix(left, right, smoothstep(k.x, max(k.y, k.x + 1.0), p.x)));
}

float random(vec2 p) {
    vec3 q = fract(p.xyx * 0.1031);
    q += vec3(dot(q, q.yzx + vec3(33.33)));
    return fract((q.x + q.y) * q.z);
}

float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(random(i), random(i + vec2(1.0, 0.0)), f.x), mix(random(i + vec2(0.0, 1.0)), random(i + vec2(1.0)), f.x), f.y);
}

vec2 nearer(vec2 a, vec2 b) { return b.x < a.x ? b : a; }

void main() {
    vec2 p = qt_TexCoord0 * boyut;
    bool fourth = k2.w > k2.z;
    float gap1 = (k1.z - k1.y) * 0.5, gap2 = (k2.x - k1.w) * 0.5, gap3 = (k2.z - k2.y) * 0.5;
    vec2 e = capsule(p, k1.xy, gap1, gap1);
    e = nearer(e, capsule(p, k1.zw, gap1, gap2));
    e = nearer(e, capsule(p, k2.xy, gap2, fourth ? gap3 : gap2));
    if (fourth)
        e = nearer(e, capsule(p, k2.zw, gap3, gap3));

    // The edge
    float away = smoothstep(0.0, 46.0, e.x);
    float middle = sin(t * 3.14159);   // it is wildest half-way
    float cy = (p.y - (dikey.x + dikey.y) * 0.5) / boyut.y;
    float d = e.x + (cy * cy * 150.0
                     + (noise(vec2(p.x * 0.026 + tohum, p.y * 0.07 + t * 2.0)) - 0.5) * 40.0 * away
                     + (noise(vec2(p.x * 0.07, p.y * 0.11 - t * 3.0) + vec2(tohum)) - 0.5) * 10.0) * middle;
    float u = d - t * (e.y + 14.0);
    float full = max(1.0 - smoothstep(-0.8, 0.8, u), step(0.999, t));

    // The colour: the ground, with the accents along the edge
    float start = smoothstep(0.0, 0.1, t);
    float glow = middle * start;
    float inside = exp(-max(-u, 0.0) / 30.0) * full;
    float outside = exp(-max(u, 0.0) / 11.0) * (1.0 - full);
    float core = exp(-abs(u) / 2.2);
    vec3 accent = mix(vurgu.rgb, vurgu2.rgb, 0.5 + 0.5 * sin(p.x * 0.006 + tohum));
    vec3 c = mix(zemin.rgb, accent, min(1.0, glow * 1.15) * (0.7 * inside + 0.3 * core * full));
    float alpha = full * start;
    vec4 s = vec4(c * alpha, alpha);
    float g = min(1.0, glow * (outside * 0.42 + core * 0.7 * (1.0 - full)));
    s += vec4(accent * g, g) * (1.0 - s.a);

    // The light along the bottom
    if (isik > 0.0 && isik < 1.0) {
        float dx = (p.x - mix(-0.15, 1.15, isik) * boyut.x) / boyut.x;
        float tail = dx < 0.0 ? exp(dx * 8.0) : exp(-dx * 60.0);
        float up = boyut.y - p.y;
        float l = tail * (1.0 - smoothstep(1.4, 2.8, up) + 0.34 * exp(-up / 8.0)) * smoothstep(0.0, 0.08, isik) * (1.0 - smoothstep(0.85, 1.0, isik));
        s.rgb = mix(s.rgb, mix(accent, vec3(1.0), 0.35 * tail), l);
    }
    fragColor = s * qt_Opacity;
}
