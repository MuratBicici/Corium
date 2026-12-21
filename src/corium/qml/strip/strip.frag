// The bar's strip filling and emptying, as GLSL 1.20 taken out of strip.qsb (the gallery's compiled serit.qsb; its
// uniforms keep their first names: t, isik (the light running along the bottom), tohum, zemin, vurgu, vurgu2, boyut,
// dikey (the capsules' top and bottom), k1, k2 (the capsules' left and right edges)). To change it, edit this and compile
// it again with Qt's qsb tool:
//   qsb --glsl "100 es,120,150" --hlsl 50 --msl 12 -o strip.qsb strip.frag   (after turning it back into Vulkan-style GLSL 440)
#version 120

struct buf
{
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

uniform buf _109;

varying vec2 qt_TexCoord0;

vec2 kap(vec2 p, vec2 k, float solYol, float sagYol)
{
    float yr = (_109.dikey.y - _109.dikey.x) * 0.5;
    float r = min(yr, 17.0);
    vec2 q = (abs(p - vec2((k.x + k.y) * 0.5, (_109.dikey.x + _109.dikey.y) * 0.5)) - vec2((k.y - k.x) * 0.5, yr)) + vec2(r);
    float d = (length(max(q, vec2(0.0))) + min(max(q.x, q.y), 0.0)) - r;
    return vec2(d, (p.x < ((k.x + k.y) * 0.5)) ? solYol : sagYol);
}

float h2(vec2 p)
{
    vec3 q = fract(p.xyx * 0.103100001811981201171875);
    q += vec3(dot(q, q.yzx + vec3(33.3300018310546875)));
    return fract((q.x + q.y) * q.z);
}

float gur(vec2 p)
{
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = (f * f) * (vec2(3.0) - (f * 2.0));
    vec2 param = i;
    vec2 param_1 = i + vec2(1.0, 0.0);
    vec2 param_2 = i + vec2(0.0, 1.0);
    vec2 param_3 = i + vec2(1.0);
    return mix(mix(h2(param), h2(param_1), f.x), mix(h2(param_2), h2(param_3), f.x), f.y);
}

void main()
{
    vec2 p = qt_TexCoord0 * _109.boyut;
    float a1 = (_109.k1.z - _109.k1.y) * 0.5;
    float a2 = (_109.k2.x - _109.k1.w) * 0.5;
    float a3 = (_109.k2.z - _109.k2.y) * 0.5;
    vec2 param = p;
    vec2 param_1 = _109.k1.xy;
    float param_2 = a1;
    float param_3 = a1;
    vec2 e = kap(param, param_1, param_2, param_3);
    vec2 param_4 = p;
    vec2 param_5 = _109.k1.zw;
    float param_6 = a1;
    float param_7 = a2;
    vec2 f = kap(param_4, param_5, param_6, param_7);
    if (f.x < e.x)
    {
        e = f;
    }
    vec2 param_8 = p;
    vec2 param_9 = _109.k2.xy;
    float param_10 = a2;
    float param_11 = (_109.k2.w > _109.k2.z) ? a3 : a2;
    f = kap(param_8, param_9, param_10, param_11);
    if (f.x < e.x)
    {
        e = f;
    }
    if (_109.k2.w > _109.k2.z)
    {
        vec2 param_12 = p;
        vec2 param_13 = _109.k2.zw;
        float param_14 = a3;
        float param_15 = a3;
        f = kap(param_12, param_13, param_14, param_15);
        if (f.x < e.x)
        {
            e = f;
        }
    }
    float yan = smoothstep(0.0, 46.0, e.x);
    float ara = sin(_109.t * 3.141590118408203125);
    float cy = (p.y - ((_109.dikey.x + _109.dikey.y) * 0.5)) / _109.boyut.y;
    vec2 param_16 = vec2((p.x * 0.026000000536441802978515625) + _109.tohum, (p.y * 0.070000000298023223876953125) + (_109.t * 2.0));
    vec2 param_17 = vec2(p.x * 0.070000000298023223876953125, (p.y * 0.10999999940395355224609375) - (_109.t * 3.0)) + vec2(_109.tohum);
    float d = e.x + (((((cy * cy) * 150.0) + (((gur(param_16) - 0.5) * 40.0) * yan)) + ((gur(param_17) - 0.5) * 10.0)) * ara);
    float on = (_109.t * (e.y + 14.0)) + 0.0;
    float u = d - on;
    float dolu = 1.0 - smoothstep(-0.800000011920928955078125, 0.800000011920928955078125, u);
    dolu = max(dolu, step(0.999000012874603271484375, _109.t));
    float bas = smoothstep(0.0, 0.100000001490116119384765625, _109.t);
    float par = ara * bas;
    float ic = exp((-max(-u, 0.0)) / 30.0) * dolu;
    float dis = exp((-max(u, 0.0)) / 11.0) * (1.0 - dolu);
    float cekirdek = exp((-abs(u)) / 2.2000000476837158203125);
    vec3 v = mix(_109.vurgu.xyz, _109.vurgu2.xyz, vec3(0.5 + (0.5 * sin((p.x * 0.006000000052154064178466796875) + _109.tohum))));
    vec3 c = mix(_109.zemin.xyz, v, vec3(min(1.0, par * 1.14999997615814208984375) * ((0.699999988079071044921875 * ic) + ((0.300000011920928955078125 * cekirdek) * dolu))));
    float alfa = dolu * bas;
    vec4 s = vec4(c * alfa, alfa);
    float g = min(1.0, par * ((dis * 0.4199999868869781494140625) + ((cekirdek * 0.699999988079071044921875) * (1.0 - dolu))));
    s += (vec4(v * g, g) * (1.0 - s.w));
    bool _533 = _109.isik > 0.0;
    bool _539;
    if (_533)
    {
        _539 = _109.isik < 1.0;
    }
    else
    {
        _539 = _533;
    }
    if (_539)
    {
        float x = mix(-0.1500000059604644775390625, 1.14999997615814208984375, _109.isik) * _109.boyut.x;
        float dx = (p.x - x) / _109.boyut.x;
        float _561;
        if (dx < 0.0)
        {
            _561 = exp(dx * 8.0);
        }
        else
        {
            _561 = exp((-dx) * 60.0);
        }
        float kuy = _561;
        float alt = _109.boyut.y - p.y;
        float l = ((kuy * ((1.0 * (1.0 - smoothstep(1.39999997615814208984375, 2.7999999523162841796875, alt))) + (0.3400000035762786865234375 * exp((-alt) / 8.0)))) * smoothstep(0.0, 0.07999999821186065673828125, _109.isik)) * smoothstep(1.0, 0.85000002384185791015625, _109.isik);
        vec4 _607 = s;
        vec3 _618 = mix(_607.xyz, mix(v, vec3(1.0), vec3(0.3499999940395355224609375 * kuy)), vec3(l));
        s.x = _618.x;
        s.y = _618.y;
        s.z = _618.z;
    }
    gl_FragData[0] = s * _109.qt_Opacity;
}

